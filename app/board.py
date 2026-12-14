"""What the screens read: leads, chats, businesses, campaigns, calls, as plain JSON. Nothing secret is ever put in here."""

import json
from collections import Counter

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import crm, finder, jobs, keys, mailer, outreach, voice, whatsapp
from . import stock as K
from .config import settings
from .models import Business, Call, Campaign, Email, Estimate, Event, Lead, Message, Report, TestDrive


def iso(at) -> str:  # noqa: ANN001
    at = crm.aware(at)
    return at.isoformat() if at else ""


def lead(x: Lead) -> dict:
    return {"id": x.id, "kind": x.kind, "name": x.name, "phone": x.phone, "car": x.car, "source": x.source, "stage": x.stage, "heat": x.heat, "reason": x.reason,
            "lang": x.lang, "thread": x.thread, "sample": x.sample, "at": iso(x.created_at)}


def drive(d: TestDrive) -> dict:
    c = K.car(d.ref)
    return {"id": d.id, "code": d.code, "ref": d.ref, "car": c["title"] if c else d.ref, "name": d.name, "phone": d.phone, "day": d.day, "time": d.time,
            "day_words": K.day_words(K.parse_day(d.day)) if K.parse_day(d.day) else d.day, "reminded": d.reminded, "lead_id": d.lead_id, "sample": d.sample}


def call(c: Call) -> dict:
    return {"id": c.id, "lead_id": c.lead_id, "direction": c.direction, "mode": c.mode, "status": c.status, "name": c.name, "phone": c.phone, "seconds": c.duration_sec,
            "transcript": c.transcript, "recording": c.recording_url, "summary": c.summary, "heat": c.heat, "reason": c.reason, "booked": c.booked, "sample": c.sample,
            "at": iso(c.created_at)}


def estimate(e: Estimate) -> dict:
    more = json.loads(e.detail) if e.detail else {}
    return {"id": e.id, "car": f"{e.year} {e.make} {e.model}", "km": e.km, "condition": e.condition, "spec": e.spec, "low": e.low, "mid": e.mid, "high": e.high,
            "confidence": e.confidence, "reason": e.reason, "similar": more.get("similar") or [], "facts": more.get("facts") or {}, "sample": e.sample, "at": iso(e.created_at), "ok": True}


def message(m: Message) -> dict:
    return {"id": m.id, "role": m.role, "kind": m.kind, "text": m.text, "data": json.loads(m.data) if m.data else None, "at": iso(m.created_at)}


def business(b: Business) -> dict:
    return {"id": b.id, "name": b.name, "kind": b.kind, "kind_name": finder.KINDS.get(b.kind, {}).get("name", b.kind), "city": b.city, "area": b.area, "address": b.address,
            "phone": b.phone, "website": b.website, "email": b.email, "lat": b.lat, "lng": b.lng, "source": b.source, "scanned": b.scanned, "note": b.site_note,
            "status": b.status, "reply": b.reply, "sample": b.sample}


def email(e: Email) -> dict:
    return {"id": e.id, "step": e.step, "label": outreach.LABELS[min(e.step, 2)], "subject": e.subject, "body": e.body, "due": iso(e.due_at), "sent": iso(e.sent_at),
            "real": e.real, "opened": iso(e.opened_at), "clicked": iso(e.clicked_at)}


# ------------------------------------------------------------------ pages

def dashboard(db: Session) -> dict:
    n = jobs.numbers(db)
    sources = Counter(db.scalars(select(Lead.source)))
    hot = db.scalars(select(Lead).where(Lead.heat == "hot", Lead.stage.notin_(("won", "lost"))).order_by(Lead.created_at.desc()).limit(6))
    today = K.now().date().isoformat()
    drives = db.scalars(select(TestDrive).where(TestDrive.day >= today).order_by(TestDrive.day, TestDrive.time).limit(6))
    report = db.scalar(select(Report).order_by(Report.day.desc()))
    stages = Counter(db.scalars(select(Lead.stage)))
    return {"numbers": n, "sources": [{"name": k, "count": v} for k, v in sources.most_common()], "hot": [lead(x) for x in hot], "drives": [drive(d) for d in drives],
            "stages": [{"key": s, "name": crm.STAGE_NAMES[s], "count": stages.get(s, 0)} for s in crm.STAGES],
            "report": {"day": report.day, "text": report.text, "sent_to": report.sent_to} if report else None}


def lead_page(db: Session, x: Lead) -> dict:
    return {**lead(x), "history": [{"kind": e.kind, "text": e.text, "at": iso(e.created_at)} for e in db.scalars(select(Event).where(Event.lead_id == x.id).order_by(Event.created_at.desc(), Event.id.desc()))],
            "calls": [call(c) for c in db.scalars(select(Call).where(Call.lead_id == x.id).order_by(Call.id.desc()))],
            "drives": [drive(d) for d in db.scalars(select(TestDrive).where(TestDrive.lead_id == x.id).order_by(TestDrive.id.desc()))]}


def chats(db: Session) -> list[dict]:
    """Every conversation, newest first, with the lead it belongs to."""
    last = dict(db.execute(select(Message.thread, func.max(Message.id)).group_by(Message.thread)).all())
    out = []
    for thread, mid in sorted(last.items(), key=lambda kv: -kv[1]):
        m, x = db.get(Message, mid), crm.by_thread(db, thread)
        words = m.text or {"cars": "Sent car photos", "drive": "Test drive booked", "estimate": "Price estimate"}.get(m.kind, "")
        out.append({"thread": thread, "name": (x.name if x and x.name else "") or ("Test customer" if thread.startswith("test:") else "WhatsApp customer"),
                    "phone": x.phone if x else "", "lead_id": x.id if x else 0, "heat": x.heat if x else "", "last": words[:90], "at": iso(m.created_at),
                    "where": "Test chat" if thread.startswith("test:") else "Sample" if thread.startswith("sample:") else "WhatsApp"})
    return out


def campaigns(db: Session) -> list[dict]:
    return [{"id": c.id, "name": c.name, "status": c.status, "note": c.note, "sample": c.sample, "at": iso(c.created_at), **outreach.stats(db, c.id)}
            for c in db.scalars(select(Campaign).order_by(Campaign.id.desc()))]


def campaign_page(db: Session, c: Campaign) -> dict:
    rows = list(db.scalars(select(Email).where(Email.campaign_id == c.id).order_by(Email.business_id, Email.step)))
    people = {b.id: b for b in db.scalars(select(Business).where(Business.id.in_({e.business_id for e in rows})))} if rows else {}
    out: dict[int, dict] = {}
    for e in rows:
        if e.business_id in people:
            out.setdefault(e.business_id, {**business(people[e.business_id]), "emails": []})["emails"].append(email(e))
    return {"id": c.id, "name": c.name, "status": c.status, "note": c.note, "sample": c.sample, **outreach.stats(db, c.id), "businesses": list(out.values())}


def followups(db: Session) -> dict:
    today = K.now().date().isoformat()
    log = db.execute(select(Event, Lead.name).join(Lead, Lead.id == Event.lead_id).where(Event.kind.in_(("followup", "alert"))).order_by(Event.created_at.desc()).limit(40)).all()
    reports = db.scalars(select(Report).order_by(Report.day.desc()).limit(5))
    s = settings()
    return {"log": [{"kind": e.kind, "text": e.text, "name": name, "lead_id": e.lead_id, "at": iso(e.created_at)} for e, name in log],
            "drives": [drive(d) for d in db.scalars(select(TestDrive).where(TestDrive.day >= today).order_by(TestDrive.day, TestDrive.time).limit(20))],
            "reports": [{"day": r.day, "text": r.text, "sent_to": r.sent_to} for r in reports],
            "hours": list(jobs.AFTER_HOURS), "report_hour": s.report_hour, "template": bool(s.wa_followup_template), "owner_email": bool(s.owner_email), "team": bool(s.team_whatsapp)}


def connections(db: Session) -> dict:
    """The Settings page: connected or not connected, and nothing else. No key, token or password is ever returned."""
    s = settings()
    mail = mailer.status(db)
    use = {k: {"used": finder.used(db, k), "limit": finder.limit(k)} for k in finder.SOURCES}
    return {"items": [
        {"key": "ai", "name": "Claude AI", "what": "WhatsApp answers, call summaries, lead scores, emails", "on": bool(s.anthropic_api_key), "env": "ANTHROPIC_API_KEY"},
        {"key": "whatsapp", "name": "WhatsApp Cloud API", "what": "Real WhatsApp messages in and out", "on": whatsapp.on() and bool(s.wa_app_secret and s.wa_verify_token),
         "env": "WA_PHONE_NUMBER_ID, WA_TOKEN, WA_APP_SECRET, WA_VERIFY_TOKEN"},
        {"key": "voice", "name": "Retell voice", "what": "AI calls in the browser", "on": voice.ready(db), "env": "RETELL_API_KEY, RETELL_PUBLIC_KEY"},
        {"key": "phone", "name": "Business phone number", "what": "Real phone calls in and out", "on": voice.phone_ready(db), "env": "VOICE_PHONE_NUMBER"},
        {"key": "tomtom", "name": "TomTom", "what": "Lead finder map data", "on": bool(s.tomtom_api_key), "env": "TOMTOM_API_KEY"},
        {"key": "geoapify", "name": "Geoapify", "what": "Lead finder map data", "on": bool(s.geoapify_api_key), "env": "GEOAPIFY_API_KEY"},
        {"key": "osm", "name": "OpenStreetMap", "what": "Lead finder map data (free, no key needed)", "on": True, "env": ""},
        {"key": "mail", "name": "Email account", "what": "Sends the emails from your own address", "on": mail["connected"], "env": ""},
    ], "mail": mail, "gmail_ready": mailer.app_ready("gmail"), "outlook_ready": mailer.app_ready("outlook"), "usage": use, "keys": keys.listing(db),
        "webhook": f"{s.public_base_url}/whatsapp/webhook", "team_whatsapp": bool(s.team_whatsapp), "owner_email": bool(s.owner_email)}
