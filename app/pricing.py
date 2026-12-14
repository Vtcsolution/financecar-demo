"""The price estimate for a car someone wants to sell, in AED.

1. Car facts from two free sources (NHTSA vPIC and CarQuery): is this a real make, model and year; body and fuel.
2. Similar cars: asking prices read from other dealers' websites (found by the lead finder) and this dealer's own past sales.
3. Each similar car's price is moved to the seller's year and km; asking prices lose a small discount; odd prices are removed.
4. The middle price is moved for condition and for GCC or import specs. The answer is a range, a confidence level and a short reason.

The maths is plain code, so the same car always gets the same answer and no price is invented.
"""

import json
import logging
import re
import statistics

import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import crm, web
from .models import Business, Estimate, Listing, Sale  # noqa: F401

log = logging.getLogger("pricing")
ASKING = 0.94            # dealers ask more than cars sell for: 6% comes off an asking price
PER_YEAR = 0.07          # one model year newer or older
PER_10K = 0.012          # every 10,000 km more or less
IMPORT = 0.88            # import specs sell for less than GCC specs
CONDITION = {"excellent": 1.03, "good": 1.0, "fair": 0.93, "poor": 0.85}
MAKES = ("Tesla", "BMW", "Audi", "Nissan", "Toyota", "Lexus", "Mercedes-Benz", "Mercedes", "Porsche", "Volkswagen", "Honda", "Hyundai", "Kia",
         "Ford", "Chevrolet", "Land Rover", "Range Rover", "Jeep", "Mitsubishi", "Mazda", "Volvo", "BYD", "MG", "Infiniti", "GMC", "Dodge")


def norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


def same_model(a: str, b: str) -> bool:
    na, nb = norm(a), norm(b)
    return len(na) >= 2 and len(nb) >= 2 and (na.startswith(nb) or nb.startswith(na))


def r500(n: float) -> int:
    return int(round(n / 500.0)) * 500


# ------------------------------------------------------------------ 1. car facts from the free sources

def _vpic(make: str, model: str, year: int) -> dict:
    r = httpx.get(f"https://vpic.nhtsa.dot.gov/api/vehicles/GetModelsForMakeYear/make/{make}/modelyear/{year}", params={"format": "json"}, timeout=8)
    names = [str(x.get("Model_Name") or "") for x in (r.json().get("Results") or [])]
    hit = next((n for n in names if same_model(n, model)), "")
    return {"found": bool(hit), "name": f"{make.title() if len(make) > 3 else make.upper()} {hit}".strip() if hit else ""}


def _carquery(make: str, model: str, year: int) -> dict:
    r = httpx.get("https://www.carqueryapi.com/api/0.3/", params={"cmd": "getTrims", "make": make.lower(), "model": model, "year": year}, timeout=8,
                  headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36"})
    text = r.text.strip()
    trims = (json.loads(text[text.index("{"): text.rindex("}") + 1]).get("Trims") or []) if "{" in text else []
    if not trims:
        return {}
    t = trims[0]
    return {k: v for k, v in {"body": t.get("model_body"), "fuel": t.get("model_engine_fuel") or t.get("model_engine_type"), "drive": t.get("model_drive"),
                              "seats": t.get("model_seats")}.items() if v}


def details(db: Session, make: str, model: str, year: int) -> dict:
    """What the free sources know about this car. Kept, so each car is asked only once. Never stops an estimate."""
    key = f"car:{norm(make)}:{norm(model)}:{year}"[:120]
    old = crm.stored(db, key)
    if old:
        return json.loads(old)
    out: dict = {"sources": []}
    try:
        out.update(_vpic(make, model, year))
        out["sources"].append("NHTSA vPIC")
    except Exception:  # noqa: BLE001
        log.info("vPIC did not answer for %s %s %s", make, model, year)
    try:
        more = _carquery(make, model, year)
        if more:
            out.update(more)
            out["sources"].append("CarQuery")
    except Exception:  # noqa: BLE001
        log.info("CarQuery did not answer for %s %s %s", make, model, year)
    if out["sources"]:
        crm.store(db, key, json.dumps(out))
    return out


# ------------------------------------------------------------------ 2. similar cars

def similar(db: Session, make: str, model: str, year: int) -> list[dict]:
    out = []
    for x in db.scalars(select(Listing).where(func.lower(Listing.make) == make.lower(), Listing.price > 0)):
        if same_model(x.model, model) and abs(x.year - year) <= 2:
            out.append({"from": "listing", "who": x.dealer or "Dealer website", "car": f"{x.year} {x.make} {x.model}", "year": x.year, "km": x.km, "price": x.price, "spec": "gcc"})
    for x in db.scalars(select(Sale).where(func.lower(Sale.make) == make.lower(), Sale.price > 0)):
        if same_model(x.model, model) and abs(x.year - year) <= 2:
            out.append({"from": "sale", "who": "Our past sale", "car": f"{x.year} {x.make} {x.model}", "year": x.year, "km": x.km, "price": x.price, "spec": x.spec or "gcc"})
    return out


def adjusted(c: dict, year: int, km: int) -> int:
    """This similar car's price, as if it were a GCC car of the seller's year and km, sold (not asked)."""
    p = float(c["price"])
    if c["from"] == "listing":
        p *= ASKING
    if c["spec"] == "import":
        p /= IMPORT
    p *= 1 + PER_YEAR * (year - c["year"])
    if c["km"] and km:
        p *= min(1.15, max(0.85, 1 - PER_10K * (km - c["km"]) / 10000))
    return int(p)


def mark_outliers(rows: list[dict]) -> None:
    prices = [r["adjusted"] for r in rows]
    if not prices:
        return
    mid = statistics.median(prices)
    low, high = 0.6 * mid, 1.6 * mid
    if len(prices) >= 4:
        q1, _, q3 = statistics.quantiles(prices, n=4)
        low, high = max(low, q1 - 1.5 * (q3 - q1)), min(high, q3 + 1.5 * (q3 - q1))
    for r in rows:
        r["used"] = low <= r["adjusted"] <= high


# ------------------------------------------------------------------ 3 and 4. the estimate

def estimate(db: Session, make: str, model: str, year: int, km: int, condition: str = "good", spec: str = "gcc", lead_id: int = 0, save: bool = True, lookup: bool = True) -> dict:
    make, model = " ".join(make.split())[:40], " ".join(model.split())[:60]
    condition = condition.lower() if condition.lower() in CONDITION else "good"
    spec = "import" if "import" in spec.lower() or "american" in spec.lower() or "us" == spec.lower() else "gcc"
    facts = details(db, make, model, year) if lookup else {"sources": []}
    rows = similar(db, make, model, year)
    for r in rows:
        r["adjusted"] = adjusted(r, year, km)
    mark_outliers(rows)
    kept = sorted(r["adjusted"] for r in rows if r["used"])
    car = f"{year} {make} {model}"
    out = {"ok": False, "car": car, "km": km, "condition": condition, "spec": spec, "facts": facts,
           "similar": sorted(rows, key=lambda r: (not r["used"], r["from"], -r["adjusted"])), "count": len(kept)}
    if len(kept) < 2:
        out["reason"] = (f"We found {len(kept)} similar {make} {model} from {year - 2} to {year + 2}, which is not enough for a fair estimate. "
                         "Our team will inspect the car and give the price.")
        return out
    mid = statistics.median(kept) * CONDITION[condition] * (IMPORT if spec == "import" else 1)
    middle = statistics.median(kept)
    if len(kept) >= 4:
        q1, _, q3 = statistics.quantiles(kept, n=4)
        rel = (q3 - q1) / (2 * middle)
    else:
        rel = (kept[-1] - kept[0]) / (2 * middle)
    rel = min(0.12, max(0.04, rel)) + (0.02 if len(kept) < 5 else 0)
    listings, sales, dropped = sum(r["used"] and r["from"] == "listing" for r in rows), sum(r["used"] and r["from"] == "sale" for r in rows), sum(not r["used"] for r in rows)
    confidence = "high" if len(kept) >= 8 and rel <= 0.07 else "medium" if len(kept) >= 4 else "low"
    parts = [f"Based on {len(kept)} similar cars ({listings} on other dealers' websites, {sales} from our own past sales)."]
    if dropped:
        parts.append(f"{dropped} with a price far from the others {'was' if dropped == 1 else 'were'} left out.")
    parts.append(f"Prices were moved to {year} and {km:,} km." + (" 6% was taken off asking prices, because cars sell for less than dealers ask." if listings else ""))
    if condition != "good":
        parts.append(f"{'Added' if CONDITION[condition] > 1 else 'Taken off'} {abs(round((CONDITION[condition] - 1) * 100))}% for {condition} condition.")
    if spec == "import":
        parts.append("Taken off 12% for import specs.")
    out.update(ok=True, low=r500(mid * (1 - rel)), mid=r500(mid), high=r500(mid * (1 + rel)), confidence=confidence, reason=" ".join(parts))
    if save:
        db.add(Estimate(lead_id=lead_id, make=make, model=model, year=year, km=km, condition=condition, spec=spec, low=out["low"], mid=out["mid"], high=out["high"],
                        confidence=confidence, reason=out["reason"], detail=json.dumps({"similar": out["similar"], "facts": facts}), sample=False))
        db.flush()
    return out


# ------------------------------------------------------------------ reading other dealers' websites for asking prices

PRICE = re.compile(r"(?:AED|Dhs?\.?|د\.إ)\s*([\d,]{5,9})|([\d,]{5,9})\s*(?:AED|Dhs?\b|د\.إ)", re.I)
YEAR = re.compile(r"\b(20[0-2]\d)\b")
KM = re.compile(r"([\d,]{3,7})\s*(?:km|kms|kilomet)", re.I)
CAR = re.compile(r"\b(" + "|".join(re.escape(m) for m in MAKES) + r")\b\s+([A-Za-z0-9][\w-]*(?:\s+[A-Za-z0-9][\w-]*)?)", re.I)
PAGES = ("stock", "inventory", "cars", "used", "vehicle", "showroom", "listing", "buy")


def _num(text: str) -> int:
    digits = re.sub(r"\D", "", text or "")
    return int(digits) if digits else 0


def cars_in(text: str) -> list[dict]:
    """Cars with a year and an AED price in a page's text. A simple reader: it only keeps what is clearly a car for sale."""
    out, seen, found = [], set(), list(CAR.finditer(text))
    for i, m in enumerate(found):
        # what belongs to this car: the year just before its name, and the words after it up to the next car
        window = text[m.end(): min(m.end() + 220, found[i + 1].start() if i + 1 < len(found) else len(text))]
        price, km = PRICE.search(window), KM.search(window)
        year = YEAR.search(text[max(0, m.start() - 6): m.start()]) or YEAR.search(m.group(2)) or YEAR.search(window)
        if not price or not year:
            continue
        model = " ".join(w for w in m.group(2).split() if not YEAR.fullmatch(w) and w.upper() not in {"AED", "FOR", "IN", "GCC"})
        amount = _num(price.group(1) or price.group(2))
        row = {"make": next(k for k in MAKES if k.lower() == m.group(1).lower()), "model": model[:60], "year": int(year.group(1)), "km": _num(km.group(1)) if km else 0, "price": amount}
        key = (row["make"], norm(model), row["year"], amount)
        if model and 15_000 <= amount <= 2_000_000 and key not in seen:
            seen.add(key)
            out.append(row)
    return out[:60]


def read_dealer(db: Session, b: Business, fetch=web.fetch) -> int:  # noqa: ANN001
    """Read one dealer's website for cars and asking prices. Returns how many were kept."""
    if not b.website:
        return 0
    try:
        home = fetch(b.website)
    except Exception:  # noqa: BLE001
        return 0
    found = cars_in(web.to_text(home))
    for url in web.links(home, b.website, PAGES, most=2):
        try:
            found += cars_in(web.to_text(fetch(url)))
        except Exception:  # noqa: BLE001
            continue
    for old in list(db.scalars(select(Listing).where(Listing.business_id == b.id))):
        db.delete(old)
    for c in found[:60]:
        db.add(Listing(business_id=b.id, dealer=b.name, url=b.website, sample=False, **c))
    db.flush()
    return len(found[:60])
