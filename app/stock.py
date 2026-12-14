"""The dealer, the 12 sample cars in stock, and test drive times. Every agent answer about a car comes from here."""

import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

NAME = "Finance Car Vehicle Trading"
SHORT = "Finance Car"
APP = "Finance Car AI CRM"
AGENT = "Noor"
SITE = "https://financecarvehicletrading.com/"
PLACE = "the Finance Car showroom in Dubai"
TZ = ZoneInfo("Asia/Dubai")
FIRST_HOUR, LAST_HOUR, DAYS_AHEAD = 10, 20, 14      # test drives every day, on the hour


def _photo(pid: str) -> str:
    return f"https://images.unsplash.com/photo-{pid}?w=900&h=600&fit=crop&q=75"


def _car(ref, make, model, trim, year, km, price, fuel, body, colour, pid, extra="", status="available"):  # noqa: ANN001
    return {"ref": ref, "make": make, "model": model, "trim": trim, "year": year, "km": km, "price": price, "fuel": fuel, "body": body,
            "colour": colour, "spec": "GCC", "extra": extra, "status": status, "photo": _photo(pid), "title": f"{year} {make} {model} {trim}".strip()}


CARS = [
    _car("FC-101", "Tesla", "Model 3", "Long Range", 2022, 38000, 119000, "Electric", "Sedan", "White", "1560958089-b8a1929cea89", "Dual motor, autopilot, about 600 km range"),
    _car("FC-102", "Tesla", "Model Y", "Long Range", 2023, 21000, 159000, "Electric", "SUV", "White", "1561580125-028ee3bd62eb", "Dual motor, panoramic roof, 5 seats"),
    _car("FC-103", "Tesla", "Model 3", "Rear-Wheel Drive", 2021, 61000, 92000, "Electric", "Sedan", "Grey", "1571987502227-9231b837d92a", "One owner, full service history"),
    _car("FC-104", "Tesla", "Model S", "Long Range", 2021, 47000, 215000, "Electric", "Sedan", "Blue", "1617704548623-340376564e68", "Air suspension, premium sound"),
    _car("FC-105", "Tesla", "Model S", "Plaid", 2022, 26000, 289000, "Electric", "Sedan", "Black", "1536700503339-1e4b06520771", "Tri motor, yoke steering, 21 inch wheels"),
    _car("FC-106", "BMW", "i4", "eDrive40", 2022, 29000, 172000, "Electric", "Sedan", "Black", "1556189250-72ba954cfc2b", "M Sport package, about 590 km range"),
    _car("FC-107", "BMW", "5 Series", "530i", 2021, 54000, 149000, "Petrol", "Sedan", "Light blue", "1555215695-3004980ad54e", "Agency service, leather, sunroof"),
    _car("FC-108", "BMW", "4 Series", "430i Coupe", 2020, 67000, 135000, "Petrol", "Coupe", "Grey", "1580273916550-e323be2ae537", "M Sport, two doors", "reserved"),
    _car("FC-109", "Audi", "e-tron", "55 quattro", 2021, 52000, 139000, "Electric", "SUV", "Silver", "1593941707882-a5bba14938c7", "All-wheel drive, fast charging"),
    _car("FC-110", "Audi", "A7", "55 TFSI quattro", 2021, 44000, 198000, "Petrol", "Sedan", "White", "1616422285623-13ff0162193c", "S line, matrix lights"),
    _car("FC-111", "Audi", "A6", "45 TFSI", 2021, 58000, 125000, "Petrol", "Sedan", "Black", "1606664515524-ed2f786a0bd6", "S line, agency service"),
    _car("FC-112", "Nissan", "Juke", "SL", 2022, 33000, 58000, "Petrol", "SUV", "Grey", "1609521263047-f8f205293f24", "Small SUV, low running cost"),
]
WARRANTY = "Every car is inspected before sale. Warranty and service history are shown to the buyer at the showroom."
PAYMENT = "Cash or bank finance. The bank decides the finance terms, so we never quote a monthly payment."
BUYING = "We buy used cars. The final offer is made after our team inspects the car."


def now() -> datetime:
    return datetime.now(TZ)


def car(ref: str) -> dict | None:
    ref = re.sub(r"[^A-Z0-9]", "", (ref or "").upper())
    return next((c for c in CARS if c["ref"].replace("-", "") == ref), None)


def money(n: int) -> str:
    return f"AED {n:,}"


def line(c: dict) -> str:
    state = "RESERVED, not for sale now" if c["status"] != "available" else "available"
    return (f"- {c['ref']}: {c['title']}, {c['fuel']}, {c['body']}, {c['colour']}, {c['km']:,} km, {c['spec']} specs, "
            f"price {money(c['price'])}, {state}. {c['extra']}.")


def public(c: dict) -> dict:
    return {**c, "price_text": money(c["price"])}


def find(make: str = "", fuel: str = "", body: str = "", max_price=None, words: str = "") -> list[dict]:  # noqa: ANN001
    def has(want: str, got: str) -> bool:
        return not want.strip() or want.strip().lower() in got.lower()
    out = [c for c in CARS if c["status"] == "available" and has(make, c["make"]) and has(fuel, c["fuel"]) and has(body, c["body"])
           and has(words, f"{c['title']} {c['colour']} {c['extra']}")]
    if isinstance(max_price, (int, float)) and max_price > 0:
        out = [c for c in out if c["price"] <= max_price]
    return sorted(out, key=lambda c: c["price"])


# ------------------------------------------------------------------ days, times, phones

def parse_day(text: str) -> date | None:
    text = (text or "").strip().lower()
    today = now().date()
    if text in {"today", "اليوم"}:
        return today
    if text in {"tomorrow", "غدا", "غداً", "بكرة"}:
        return today + timedelta(days=1)
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def day_error(d: date | None) -> str:
    today = now().date()
    if d is None:
        return "Give the day as YYYY-MM-DD, today or tomorrow."
    if d < today:
        return "That day has passed."
    if d > today + timedelta(days=DAYS_AHEAD):
        return f"Test drives can be booked up to {DAYS_AHEAD} days ahead."
    return ""


def day_words(d: date) -> str:
    today = now().date()
    return "today" if d == today else "tomorrow" if d == today + timedelta(days=1) else d.strftime("%A %d %B")


def times(d: date, taken: set[str]) -> list[str]:
    at = now()
    out = []
    for h in range(FIRST_HOUR, LAST_HOUR + 1):
        t = f"{h:02d}:00"
        if t in taken or (d == at.date() and h <= at.hour):
            continue
        out.append(t)
    return out


def clean_time(text: str) -> str:
    m = re.search(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", (text or "").lower())
    if not m:
        return ""
    h = int(m.group(1))
    if m.group(3) == "pm" and h < 12:
        h += 12
    if m.group(3) == "am" and h == 12:
        h = 0
    return f"{h:02d}:00" if 0 <= h <= 23 else ""


ARABIC = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")


def clean_phone(text: str) -> str:
    """+9715xxxxxxxx from what a person types. Empty when it is not a full number."""
    digits = re.sub(r"\D", "", (text or "").translate(ARABIC))
    if digits.startswith("00"):
        digits = digits[2:]
    if digits.startswith("0") and len(digits) == 10:
        digits = "971" + digits[1:]
    if len(digits) == 9 and digits.startswith("5"):
        digits = "971" + digits
    return "+" + digits if 10 <= len(digits) <= 15 else ""
