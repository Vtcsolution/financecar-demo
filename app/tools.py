"""What the agents can do: find cars, send photos, book a test drive, value a seller's car, save a lead.

The WhatsApp agent and the voice agents share these. Every tool returns plain JSON the model reads.
"""

import json
import random
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import crm, pricing, whatsapp
from . import stock as K
from .config import settings
from .models import Lead, Message, TestDrive

HEAT = {"type": "string", "enum": ["hot", "warm", "cold"], "description": "Your score for this lead."}
REASON = {"type": "string", "description": "One short reason for the score."}
REF = {"type": "string", "description": "The stock reference, like FC-101."}
SOURCE = {"whatsapp": "WhatsApp", "test": "WhatsApp", "call": "Phone call"}


@dataclass
class Ctx:
    channel: str = "test"            # whatsapp, test (the chat window in the app) or call
    thread: str = ""
    lead_id: int = 0
    cards: list[dict] = field(default_factory=list)   # shown in the chat after this turn (photos, booking, estimate)


def definitions(channel: str = "whatsapp") -> list[dict]:
    out = [
        {"name": "find_cars", "waiting": "Let me check our stock.",
         "description": "Cars in stock now, cheapest first. Every filter is optional.",
         "properties": {"make": {"type": "string", "description": "Tesla, BMW, Audi or Nissan."},
                        "fuel": {"type": "string", "description": "Electric or Petrol."},
                        "body": {"type": "string", "description": "Sedan, SUV or Coupe."},
                        "max_price": {"type": "integer", "description": "The most the buyer will pay, in AED."}}, "required": []},
        {"name": "show_cars", "waiting": "",
         "description": "Send the customer the photo and price of one to three cars. Call it whenever you recommend a car.",
         "properties": {"refs": {"type": "array", "items": REF, "maxItems": 3}}, "required": ["refs"]},
        {"name": "test_drive_slots", "waiting": "Let me check the times.",
         "description": "The test drive times still open for a car on a day.",
         "properties": {"ref": REF, "day": {"type": "string", "description": "YYYY-MM-DD, or today, or tomorrow."}}, "required": ["ref", "day"]},
        {"name": "book_test_drive", "waiting": "One moment, I am booking that.",
         "description": "Book a test drive once you have the car, day, time, name and phone. Also saves the person as a lead.",
         "properties": {"ref": REF, "day": {"type": "string", "description": "YYYY-MM-DD, or today, or tomorrow."},
                        "time": {"type": "string", "description": "A start time like 16:00."},
                        "name": {"type": "string"}, "phone": {"type": "string"}, "heat": HEAT, "reason": REASON},
         "required": ["ref", "day", "time", "name", "phone", "heat", "reason"]},
        {"name": "value_my_car", "waiting": "Let me work out an estimate.",
         "description": "An early price estimate for a car someone wants to sell. Call it only when you have all six facts.",
         "properties": {"make": {"type": "string"}, "model": {"type": "string"}, "year": {"type": "integer"}, "km": {"type": "integer", "description": "Kilometres driven."},
                        "condition": {"type": "string", "enum": ["excellent", "good", "fair", "poor"]},
                        "spec": {"type": "string", "enum": ["gcc", "import"], "description": "GCC specs or imported."}},
         "required": ["make", "model", "year", "km", "condition", "spec"]},
        {"name": "save_lead", "waiting": "I am saving your details.",
         "description": "Save what you learned about this person, so the sales team can follow up. Call it again when you learn more.",
         "properties": {"name": {"type": "string"}, "phone": {"type": "string"},
                        "kind": {"type": "string", "enum": ["buyer", "seller"]},
                        "car": {"type": "string", "description": "The car they want, or the car they want to sell, in a few words."},
                        "heat": HEAT, "reason": REASON},
         "required": ["kind", "heat", "reason"]},
    ]
    return [t for t in out if not (channel == "call" and t["name"] == "show_cars")]


# ------------------------------------------------------------------ helpers

def _lead(db: Session, ctx: Ctx, name: str = "", phone: str = "") -> Lead | None:
    """This person's lead: the one in this chat or call, the one with this phone, or a new one once we have a name and phone."""
    row = db.get(Lead, ctx.lead_id) if ctx.lead_id else None
    if row is None and phone:
        row = db.scalar(select(Lead).where(Lead.phone == phone, Lead.sample.is_(False)).order_by(Lead.id.desc()))
    if row is None and name and phone:
        row = crm.new_lead(db, name=name, phone=phone, source=SOURCE.get(ctx.channel, "Website"))
    if row is not None:
        ctx.lead_id = row.id
        if not row.sample:               # a sample lead is only played, never changed
            row.name = name[:120] or row.name
            row.phone = phone or row.phone
    return row


def alert_team(db: Session, lead: Lead) -> None:
    """A lead just became hot: put it in the lead's history and, when WhatsApp is connected, message the team."""
    text = f"Hot lead: {lead.name or 'No name yet'}, {lead.phone or 'no phone yet'}. {lead.kind.title()}: {lead.car or 'car not known yet'}. {lead.reason}"
    sent = False
    if settings().team_whatsapp and whatsapp.on():
        sent, _ = whatsapp.send_text(settings().team_whatsapp, text)
    crm.log(db, lead, "alert", "Hot lead sent to the team" + (" by WhatsApp." if sent else " (shown in the app)."))


def _score(db: Session, lead: Lead | None, args: dict) -> None:
    if lead is not None and not lead.sample and crm.score(db, lead, str(args.get("heat") or ""), str(args.get("reason") or "")):
        alert_team(db, lead)


def _taken(db: Session, ref: str, day: str) -> set[str]:
    return set(db.scalars(select(TestDrive.time).where(TestDrive.ref == ref, TestDrive.day == day)))


def _code(db: Session) -> str:
    while True:
        code = f"TD-{random.randint(1000, 9999)}"
        if db.scalar(select(TestDrive.id).where(TestDrive.code == code)) is None:
            return code


def _for_sale(ref: str) -> tuple[dict | None, str]:
    c = K.car(ref)
    if c is None:
        return None, "No car has that reference. Use find_cars."
    if c["status"] != "available":
        return None, f"{c['ref']} is reserved. Offer another car."
    return c, ""


# ------------------------------------------------------------------ the tools

def find_cars(db: Session, ctx: Ctx, args: dict) -> dict:
    rows = K.find(str(args.get("make") or ""), str(args.get("fuel") or ""), str(args.get("body") or ""), args.get("max_price"))
    if rows:
        return {"cars": [K.line(c) for c in rows]}
    return {"cars": [], "note": "Nothing in stock fits that. Say so, offer the closest car in stock, and save what they want with save_lead."}


def show_cars(db: Session, ctx: Ctx, args: dict) -> dict:
    cars = [c for c in (K.car(str(r)) for r in (args.get("refs") or [])[:3]) if c]
    if not cars:
        return {"error": "No car has those references."}
    ctx.cards.append({"kind": "cars", "data": {"cars": [K.public(c) for c in cars]}})
    return {"sent": [c["ref"] for c in cars], "note": "The photos and prices are sent. Do not repeat every detail in words."}


def test_drive_slots(db: Session, ctx: Ctx, args: dict) -> dict:
    c, problem = _for_sale(str(args.get("ref") or ""))
    if c is None:
        return {"error": problem}
    d = K.parse_day(str(args.get("day") or ""))
    if K.day_error(d):
        return {"error": K.day_error(d)}
    open_times = K.times(d, _taken(db, c["ref"], d.isoformat()))
    if not open_times:
        return {"error": f"No times left on {K.day_words(d)}. Offer the next day."}
    return {"ref": c["ref"], "day": d.isoformat(), "day_words": K.day_words(d), "open_times": open_times}


def book_test_drive(db: Session, ctx: Ctx, args: dict) -> dict:
    c, problem = _for_sale(str(args.get("ref") or ""))
    if c is None:
        return {"error": problem}
    name, phone = str(args.get("name") or "").strip(), K.clean_phone(str(args.get("phone") or ""))
    if not name or not phone:
        return {"error": "A name and a full phone number are needed. Ask for what is missing."}
    d, t = K.parse_day(str(args.get("day") or "")), K.clean_time(str(args.get("time") or ""))
    if K.day_error(d):
        return {"error": K.day_error(d)}
    open_times = K.times(d, _taken(db, c["ref"], d.isoformat()))
    if t not in open_times:
        return {"error": f"{t or 'That time'} is not open on {K.day_words(d)}.", "open_times": open_times}
    lead = _lead(db, ctx, name, phone)
    row = TestDrive(code=_code(db), lead_id=lead.id, ref=c["ref"], name=name[:120], phone=phone, day=d.isoformat(), time=t, source=SOURCE.get(ctx.channel, "Website"),
                    reminded=False, sample=False)
    db.add(row)
    if not lead.sample:
        lead.car = lead.car or c["title"]
        crm.log(db, lead, "drive", f"Test drive {row.code} booked: {c['title']} ({c['ref']}), {K.day_words(d)} at {t}.")
        _score(db, lead, args)
        crm.move(db, lead, "test_drive", "test drive booked", forward_only=True)
    card = {"code": row.code, "ref": c["ref"], "title": c["title"], "day": K.day_words(d), "time": t, "name": name, "place": K.PLACE}
    ctx.cards.append({"kind": "drive", "data": card})
    return {"booked": True, **card, "bring": "A valid UAE driving licence and Emirates ID."}


def value_my_car(db: Session, ctx: Ctx, args: dict) -> dict:
    try:
        year, km = int(args.get("year") or 0), int(args.get("km") or 0)
    except (TypeError, ValueError):
        year = km = 0
    make, model = str(args.get("make") or "").strip(), str(args.get("model") or "").strip()
    if not make or not model or not 1995 <= year <= K.now().year + 1 or not 0 <= km <= 900_000:
        return {"error": "The make, model, year and km are needed. Ask for what is missing."}
    lead = _lead(db, ctx)
    real = lead is not None and not lead.sample
    out = pricing.estimate(db, make, model, year, km, str(args.get("condition") or "good"), str(args.get("spec") or "gcc"), lead_id=lead.id if real else 0)
    car = f"{out['car']}, {km:,} km, {out['condition']}, {'import' if out['spec'] == 'import' else 'GCC'}"
    if real:
        lead.kind, lead.car = "seller", car[:200]
    if not out["ok"]:
        if real:
            crm.log(db, lead, "estimate", f"Wants to sell: {car}. Not enough similar cars for an estimate; the team will inspect it.")
        return {"estimate": None, "note": "There is not enough data for a fair estimate. Do NOT say any price. Say the team will inspect the car and give an offer, and ask for a name and phone."}
    words = f"{K.money(out['low'])} to {K.money(out['high'])}"
    if real:
        crm.log(db, lead, "estimate", f"Wants to sell: {car}. Estimate {words} ({out['confidence']} confidence).")
    ctx.cards.append({"kind": "estimate", "data": {"car": car, "range": words, "confidence": out["confidence"]}})
    return {"estimate": words, "confidence": out["confidence"],
            "note": "Say this range exactly as written. It is an early estimate; the final offer comes after our team inspects the car. Then ask for a name and phone, or offer an inspection visit."}


def save_lead(db: Session, ctx: Ctx, args: dict) -> dict:
    name, phone = str(args.get("name") or "").strip(), K.clean_phone(str(args.get("phone") or ""))
    lead = _lead(db, ctx, name, phone)
    if lead is None:
        return {"error": "A name and a full phone number are needed first. Ask for what is missing."}
    if not lead.sample:
        lead.kind = args.get("kind") if args.get("kind") in {"buyer", "seller"} else lead.kind
        lead.car = str(args.get("car") or "")[:200] or lead.car
        _score(db, lead, args)
    missing = [w for w, v in (("name", lead.name), ("phone", lead.phone)) if not v]
    return {"saved": True, "note": (f"Still missing: {' and '.join(missing)}. Ask for it when it fits. " if missing else "") + "The sales team will follow up. Do not promise a time."}


RUN = {"find_cars": find_cars, "show_cars": show_cars, "test_drive_slots": test_drive_slots, "book_test_drive": book_test_drive,
       "value_my_car": value_my_car, "save_lead": save_lead}


def run(db: Session, ctx: Ctx, name: str, args: dict) -> dict:
    fn = RUN.get(name)
    if fn is None:
        return {"error": f"No tool is called {name}."}
    out = fn(db, ctx, args if isinstance(args, dict) else {})
    db.flush()
    return out


def say(db: Session, thread: str, role: str, text: str, kind: str = "text", data: dict | None = None, external_id: str = "") -> Message:
    row = Message(thread=thread, role=role, kind=kind, text=text, data=json.dumps(data, ensure_ascii=False) if data else "", external_id=external_id)
    db.add(row)
    db.flush()
    return row
