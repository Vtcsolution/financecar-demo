"""Leads, their stages and their history. Everything that touches a lead goes through here, so the history is always complete."""

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Event, Lead, Setting

STAGES = ("new", "contacted", "hot", "test_drive", "offer", "won", "lost")
STAGE_NAMES = {"new": "New", "contacted": "Contacted", "hot": "Hot", "test_drive": "Test drive", "offer": "Offer", "won": "Won", "lost": "Lost"}
SOURCES = ("WhatsApp", "Phone call", "Website", "Instagram", "Facebook ad", "Walk-in", "Referral")
HEATS = ("hot", "warm", "cold")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def aware(at: datetime | None) -> datetime | None:
    return at if at is None or at.tzinfo else at.replace(tzinfo=timezone.utc)


def stored(db: Session, key: str) -> str:
    row = db.get(Setting, key)
    return row.value if row else ""


def store(db: Session, key: str, value: str) -> None:
    row = db.get(Setting, key)
    if row is None:
        db.add(Setting(key=key, value=value))
    else:
        row.value = value
    db.flush()


def log(db: Session, lead: Lead | int, kind: str, text: str) -> None:
    lead_id = lead if isinstance(lead, int) else lead.id
    if lead_id:
        db.add(Event(lead_id=lead_id, kind=kind, text=text[:1500]))


def new_lead(db: Session, *, kind: str = "buyer", name: str = "", phone: str = "", car: str = "", source: str = "Website", thread: str = "", lang: str = "en") -> Lead:
    row = Lead(kind=kind if kind in {"buyer", "seller"} else "buyer", name=name[:120], phone=phone[:40], car=car[:200], source=source[:30], stage="new",
               heat="", reason="", lang=lang, thread=thread, followups=0, sample=False)
    db.add(row)
    db.flush()
    log(db, row, "note", f"New lead from {source}.")
    return row


def by_thread(db: Session, thread: str) -> Lead | None:
    return db.scalar(select(Lead).where(Lead.thread == thread).order_by(Lead.id.desc())) if thread else None


def move(db: Session, lead: Lead, stage: str, why: str = "", forward_only: bool = False) -> bool:
    """Change a lead's stage. forward_only: the AI never moves a lead back, and never out of Won or Lost."""
    if stage not in STAGES or stage == lead.stage:
        return False
    if forward_only and (lead.stage in {"won", "lost"} or STAGES.index(stage) < STAGES.index(lead.stage if lead.stage in STAGES else "new")):
        return False
    lead.stage = stage
    log(db, lead, "stage", f"Moved to {STAGE_NAMES[stage]}" + (f": {why}" if why else "."))
    return True


def score(db: Session, lead: Lead, heat: str, reason: str) -> bool:
    """Set the lead's score. Returns True when the lead just became hot (so the team is told once)."""
    heat = (heat or "").lower()
    if heat not in HEATS:
        return False
    was = lead.heat
    lead.heat, lead.reason = heat, (reason or "")[:300]
    if heat != was:
        log(db, lead, "note", f"Scored {heat}: {lead.reason}")
    if heat == "hot":
        move(db, lead, "hot", lead.reason, forward_only=True)
    return heat == "hot" and was != "hot"
