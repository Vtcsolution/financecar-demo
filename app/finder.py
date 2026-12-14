"""The lead finder: businesses in Dubai, Abu Dhabi and Sharjah that could buy from or sell to a car dealer.

Three map sources: OpenStreetMap (Overpass: free, no key), TomTom and Geoapify (free keys in .env). Adapted from the Greatodeal CRM.
Every request is counted per day and stops below each source's free limit. Website reading is one page a second at most.
"""

import logging
import re
import threading
import time
from urllib.parse import quote, urlparse

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import crm, web
from . import stock as K
from .config import settings
from .models import Business

log = logging.getLogger("finder")
AGENT = "FinanceCarCRM/1.0 (business finder)"
CITIES = {"Dubai": (25.2048, 55.2708), "Abu Dhabi": (24.4539, 54.3773), "Sharjah": (25.3463, 55.4209)}
RADIUS_KM = 15
SOURCES = {"osm": "OpenStreetMap", "tomtom": "TomTom", "geoapify": "Geoapify"}
KINDS = {
    "rental": {"name": "Car rental", "osm": '"amenity"="car_rental"', "tomtom": "car rental", "geoapify": "rental.car"},
    "leasing": {"name": "Car leasing", "osm": '"amenity"="car_rental"]["name"~"leas",i', "tomtom": "car leasing", "geoapify": ""},
    "office": {"name": "Corporate office", "osm": '"office"~"^(company|corporate|financial|insurance|logistics|consulting|it)$"', "tomtom": "corporate office",
               "geoapify": "office.company"},
    "garage": {"name": "Garage", "osm": '"shop"="car_repair"', "tomtom": "car repair", "geoapify": "service.vehicle.repair"},
    "dealer": {"name": "Car dealer", "osm": '"shop"="car"', "tomtom": "car dealer", "geoapify": "commercial.vehicle"},
}
OVERPASS = ("https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter", "https://overpass.private.coffee/api/interpreter")
TOMTOM_URL = "https://api.tomtom.com/search/2/poiSearch/{q}.json"
GEOAPIFY_URL = "https://api.geoapify.com/v2/places"
_slow = threading.Lock()
_last = {"osm": 0.0, "site": 0.0}


class SourceError(Exception):
    """A source could not answer; the words are for the screen."""


# ------------------------------------------------------------------ free limits

def limit(source: str) -> int:
    s = settings()
    return {"osm": s.overpass_per_day, "tomtom": s.tomtom_per_day, "geoapify": s.geoapify_per_day}[source]


def used(db: Session, source: str) -> int:
    return int(crm.stored(db, f"use:{source}:{K.now().date().isoformat()}") or 0)


def spend(db: Session, source: str, n: int = 1) -> None:
    if used(db, source) + n > limit(source):
        raise SourceError(f"{SOURCES[source]}: today's free limit is reached. It starts again tomorrow.")
    crm.store(db, f"use:{source}:{K.now().date().isoformat()}", str(used(db, source) + n))


def ready() -> dict[str, bool]:
    s = settings()
    return {"osm": True, "tomtom": bool(s.tomtom_api_key), "geoapify": bool(s.geoapify_api_key)}


def _wait(what: str, seconds: float) -> None:
    """Never faster than one request every few seconds to the free servers."""
    with _slow:
        gap = time.monotonic() - _last[what]
        if gap < seconds:
            time.sleep(seconds - gap)
        _last[what] = time.monotonic()


# ------------------------------------------------------------------ talking to the sources

def _json(method: str, url: str, who: str, **kw):  # noqa: ANN003, ANN202
    try:
        r = httpx.request(method, url, timeout=25, **kw)
    except httpx.HTTPError as exc:
        raise SourceError(f"{who} did not answer. Try again in a minute.") from exc
    try:
        data = r.json() if r.content else {}
    except ValueError:
        data = {}
    if r.status_code >= 400:
        raise SourceError(f"{who} answered with error {r.status_code}." + (" Check the key." if r.status_code in {401, 403} else ""))
    return data


def _site(url: str | None) -> str:
    url = (url or "").strip()
    if not url:
        return ""
    if "://" not in url:
        url = "https://" + url
    host = (urlparse(url).hostname or "").lower()
    if not host or "." not in host or any(x in host for x in ("facebook.com", "instagram.com", "linktr.ee", "wa.me", "google.", "tiktok.com")):
        return ""
    return f"https://{host}"


def _row(source: str, name: str, **more) -> dict:  # noqa: ANN003
    return {"source": source, "name": (name or "").strip()[:160], "phone": "", "email": "", "website": "", "address": "", "area": "", "lat": 0.0, "lng": 0.0,
            **{k: v for k, v in more.items() if v}}


def osm(kind: str, here: tuple[float, float]) -> list[dict]:
    query = f"[out:json][timeout:20];(nwr[{KINDS[kind]['osm']}][name](around:{RADIUS_KM * 1000},{here[0]},{here[1]}););out center tags 300;"
    data = None
    for server in OVERPASS:   # the free servers are often busy: try each in turn
        _wait("osm", 3)
        try:
            got = _json("POST", server, "OpenStreetMap", data={"data": query}, headers={"User-Agent": AGENT})
        except SourceError:
            continue
        if isinstance(got, dict) and isinstance(got.get("elements"), list):
            data = got
            break
    if data is None:
        raise SourceError("OpenStreetMap is busy right now. Try again in a minute, or use another source.")
    out = []
    for e in data["elements"]:
        t, c = e.get("tags") or {}, e.get("center") or e
        street = " ".join(y for y in (t.get("addr:housenumber"), t.get("addr:street")) if y)
        out.append(_row("osm", t.get("name:en") or t.get("name") or "", phone=t.get("phone") or t.get("contact:phone") or t.get("contact:mobile"),
                        email=t.get("email") or t.get("contact:email"), website=_site(t.get("website") or t.get("contact:website")),
                        address=", ".join(x for x in (street, t.get("addr:city")) if x), area=t.get("addr:suburb") or t.get("addr:neighbourhood") or t.get("addr:district"),
                        lat=c.get("lat"), lng=c.get("lon")))
    return out


def tomtom(kind: str, here: tuple[float, float]) -> list[dict]:
    data = _json("GET", TOMTOM_URL.format(q=quote(KINDS[kind]["tomtom"])), "TomTom", params={
        "key": settings().tomtom_api_key, "lat": here[0], "lon": here[1], "radius": RADIUS_KM * 1000, "limit": 100, "countrySet": "AE"})
    out = []
    for r in data.get("results") or []:
        poi, a, p = r.get("poi") or {}, r.get("address") or {}, r.get("position") or {}
        out.append(_row("tomtom", poi.get("name") or "", phone=poi.get("phone"), website=_site(poi.get("url")), address=a.get("freeformAddress"),
                        area=a.get("municipalitySubdivision") or a.get("municipalitySecondarySubdivision"), lat=p.get("lat"), lng=p.get("lon")))
    return out


def geoapify(kind: str, here: tuple[float, float]) -> list[dict]:
    data = _json("GET", GEOAPIFY_URL, "Geoapify", params={"categories": KINDS[kind]["geoapify"], "filter": f"circle:{here[1]},{here[0]},{RADIUS_KM * 1000}",
                                                         "limit": 100, "apiKey": settings().geoapify_api_key})
    out = []
    for f in data.get("features") or []:
        p = f.get("properties") or {}
        raw, contact = (p.get("datasource") or {}).get("raw") or {}, p.get("contact") or {}
        out.append(_row("geoapify", p.get("name") or "", phone=contact.get("phone") or raw.get("phone") or raw.get("contact:phone"),
                        email=contact.get("email") or raw.get("email") or raw.get("contact:email"),
                        website=_site(p.get("website") or raw.get("website") or raw.get("contact:website")), address=p.get("formatted"),
                        area=p.get("suburb") or p.get("district"), lat=p.get("lat"), lng=p.get("lon")))
    return out


FETCH = {"osm": osm, "tomtom": tomtom, "geoapify": geoapify}
COST = {"osm": 1, "tomtom": 1, "geoapify": 5}      # Geoapify counts one credit for every 20 places asked for


# ------------------------------------------------------------------ one search

def digits(phone: str) -> str:
    """A UAE number without its country code or leading zero, so +971 4 333 4444 and 04 333 4444 are the same."""
    d = re.sub(r"\D", "", phone or "").removeprefix("00")
    return (d.removeprefix("971") if len(d) > 9 else d).lstrip("0")


def key_for(row: dict, city: str) -> str:
    """What makes two finds the same business: its website, else its phone, else its name in that city."""
    if row.get("website"):
        return "w:" + (urlparse(row["website"]).hostname or "").removeprefix("www.")
    if len(digits(row.get("phone") or "")) >= 8:
        return "p:" + digits(row["phone"])
    return "n:" + re.sub(r"[^a-z0-9]+", "", f"{row['name']}{city}".lower())[:150]


def search(db: Session, city: str, kind: str, source: str = "all", fetchers: dict | None = None) -> dict:
    """Find businesses and keep the new ones. Returns how many were found and added, and what each source said."""
    if city not in CITIES or kind not in KINDS:
        raise SourceError("Pick a city and a kind of business.")
    have, fetchers = ready(), fetchers or FETCH
    wanted = [s for s in SOURCES if have[s]] if source == "all" else [source]
    if source != "all" and (source not in SOURCES or not have[source]):
        raise SourceError(f"{SOURCES.get(source, 'That source')} is not connected. Add its key on the server.")
    found, said = [], {}
    for s in wanted:
        if s == "geoapify" and not KINDS[kind]["geoapify"]:
            said[s] = "has no list for this kind"
            continue
        try:
            spend(db, s, COST[s])
            rows = [r for r in fetchers[s](kind, CITIES[city]) if r["name"]]
            said[s] = f"{len(rows)} found"
            found += rows
        except SourceError as exc:
            said[s] = str(exc)
    added, seen = 0, {}
    for r in found:
        k = key_for(r, city)
        b = seen.get(k) or db.scalar(select(Business).where(Business.key == k))
        if b is None:
            b = Business(key=k, name=r["name"], kind=kind, city=city, source=r["source"], status="new", sample=False, phone="", email="", website="", address="",
                         area="", lat=0.0, lng=0.0, scanned=False, site_note="", reply="")
            db.add(b)
            added += 1
        seen[k] = b
        # a second source fills what the first did not know
        b.phone, b.email, b.website = b.phone or r["phone"][:40], b.email or r["email"][:200], b.website or r["website"][:300]
        b.address, b.area = b.address or r["address"][:300], b.area or r["area"][:120]
        if not b.lat and r["lat"]:
            b.lat, b.lng = float(r["lat"]), float(r["lng"])
        if r["source"] not in b.source.split(","):
            b.source = f"{b.source},{r['source']}"[:60]
    db.flush()
    return {"found": len(found), "added": added, "same": len(found) - added, "sources": {SOURCES[s]: said[s] for s in said}}


# ------------------------------------------------------------------ reading their website for a contact email

MAIL = re.compile(r"[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,180}\.[A-Za-z]{2,12}")
BAD_MAIL = ("sentry", "wixpress", "example.", "yourdomain", "noreply", "no-reply", ".png", ".jpg", ".webp", ".svg", ".gif", "godaddy", "domain.com")
FIRST = ("info", "hello", "contact", "sales", "enquir", "inquir", "fleet", "admin")


def emails_in(page: str, host: str) -> list[str]:
    mails = [m for m in dict.fromkeys(MAIL.findall(page)) if not any(b in m.lower() for b in BAD_MAIL)]
    return sorted(mails, key=lambda m: (not m.lower().endswith(host), not m.lower().startswith(FIRST)))


def scan(b: Business, fetch=web.fetch) -> None:  # noqa: ANN001
    """Read the home page, and the contact page when the home page has no email."""
    if not b.website:
        b.scanned, b.site_note = True, "No website"
        return
    host = (urlparse(b.website).hostname or "").removeprefix("www.")
    try:
        _wait("site", 1)
        page = fetch(b.website)
        mails = emails_in(page, host)
        if not mails:
            for url in web.links(page, b.website, ("contact",), most=1):
                _wait("site", 1)
                mails = emails_in(fetch(url), host)
    except Exception as exc:  # noqa: BLE001
        b.scanned, b.site_note = True, f"Website did not open: {str(exc)[:80]}"
        return
    if mails and not b.email:
        b.email = mails[0][:200]
    b.scanned, b.site_note = True, "" if b.email else "No email on the website"
