"""Email automation: Claude writes a personal first email and two follow-ups (day 3, day 7) for each business; we send them from the
client's own email account, stop when someone replies or unsubscribes, and count who opened and clicked.

Opened = the small picture in the email was loaded. Clicked = the button was pressed. Both are counted for real.
"""

import html as H
import logging
import secrets
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import ai, finder, mailer, prompts
from . import stock as K
from .config import settings
from .crm import aware, utcnow
from .db import session
from .models import Business, Campaign, Email

log = logging.getLogger("outreach")
DAYS = (0, 3, 7)
LABELS = ("First email", "Follow-up, day 3", "Last follow-up, day 7")
RANK = ("new", "emailed", "opened", "clicked", "replied")
STOPPED = ("replied", "unsubscribed")
FORM = {"name": "write_emails", "description": "The three emails, in order: first email, day 3 follow-up, day 7 follow-up.",
        "properties": {"emails": {"type": "array", "minItems": 3, "maxItems": 3,
                                  "items": {"type": "object", "properties": {"subject": {"type": "string"}, "body": {"type": "string"}}, "required": ["subject", "body"]}}},
        "required": ["emails"]}


def emails_of(db: Session, campaign_id: int, business_id: int) -> list[Email]:
    return list(db.scalars(select(Email).where(Email.campaign_id == campaign_id, Email.business_id == business_id).order_by(Email.step)))


def _raise(b: Business, status: str) -> None:
    if b.status not in STOPPED and RANK.index(status) > RANK.index(b.status if b.status in RANK else "new"):
        b.status = status


def sample_address(address: str) -> bool:
    return address.lower().endswith(("example.com", ".example", ".test", ".invalid"))


# ------------------------------------------------------------------ a campaign

def create(db: Session, name: str, business_ids: list[int]) -> Campaign:
    """A campaign for the chosen businesses that have an email and did not unsubscribe. The emails are written afterwards."""
    rows = [b for b in db.scalars(select(Business).where(Business.id.in_(business_ids))) if b.email and b.status != "unsubscribed"]
    if not rows:
        raise ValueError("None of the chosen businesses has an email address yet. Press Read websites first.")
    c = Campaign(name=name.strip()[:120] or f"Campaign {K.now():%d %b}", status="writing", note=f"0 of {len(rows)} written", sample=False)
    db.add(c)
    db.flush()
    for b in rows:
        for step in range(3):
            db.add(Email(campaign_id=c.id, business_id=b.id, step=step, subject="", body="", token=secrets.token_urlsafe(18), real=False))
    db.flush()
    return c


def write_one(db: Session, campaign_id: int, b: Business, model=None) -> None:  # noqa: ANN001
    about = (f"Business: {b.name}\nKind: {finder.KINDS.get(b.kind, {}).get('name', b.kind)}\nCity: {b.city}" + (f"\nArea: {b.area}" if b.area else "")
             + (f"\nWebsite: {b.website}" if b.website else ""))
    out = ai.fill(FORM, prompts.EMAIL_WRITER, about, model, max_tokens=2000)
    texts = [e for e in (out.get("emails") or []) if isinstance(e, dict) and str(e.get("subject") or "").strip() and str(e.get("body") or "").strip()]
    if len(texts) < 3:
        raise ValueError("The AI did not return three emails.")
    for e, t in zip(emails_of(db, campaign_id, b.id), texts):
        e.subject, e.body = str(t["subject"]).strip()[:200], str(t["body"]).strip()[:4000]


def write_all(campaign_id: int, model=None) -> None:  # noqa: ANN001
    """Runs in the background: one business at a time, so the screen can show how far it is."""
    with session() as db:
        ids = list(dict.fromkeys(db.scalars(select(Email.business_id).where(Email.campaign_id == campaign_id, Email.subject == "").order_by(Email.id))))
    done = failed = 0
    for bid in ids:
        try:
            with session() as db:
                write_one(db, campaign_id, db.get(Business, bid), model)
            done += 1
        except Exception:  # noqa: BLE001 - one business must not stop the others
            log.exception("writing failed for business %s", bid)
            failed += 1
        with session() as db:
            db.get(Campaign, campaign_id).note = f"{done} of {len(ids)} written"
    with session() as db:
        c = db.get(Campaign, campaign_id)
        c.status, c.note = "ready", f"{done} written" + (f", {failed} could not be written (press Write again)" if failed else "")


# ------------------------------------------------------------------ sending

def as_html(e: Email) -> str:
    """The email as the business gets it: the words, one button (counted when pressed), an unsubscribe link and a tiny picture (counted when opened)."""
    base = settings().public_base_url
    paragraphs = "".join(f'<p style="margin:0 0 14px">{H.escape(p).replace(chr(10), "<br>")}</p>' for p in e.body.split("\n\n") if p.strip())
    return (f'<!doctype html><html><body style="margin:0;background:#ffffff;font-family:Lato,Arial,sans-serif;color:#3D3D3D">'
            f'<div style="max-width:560px;margin:0 auto;padding:24px 20px;font-size:15px;line-height:1.55">{paragraphs}'
            f'<p style="margin:22px 0"><a href="{base}/t/c/{e.token}" target="_blank" rel="noopener" style="background:#EE2121;color:#ffffff;text-decoration:none;'
            f'font-weight:700;padding:12px 20px;border-radius:6px;display:inline-block">See who we are</a></p>'
            f'<p style="margin:0 0 18px;color:#54595F;font-size:13px">{H.escape(K.NAME)}, Dubai, UAE<br>Reply to this email and a person will answer.</p>'
            f'<p style="margin:0;color:#8a8f94;font-size:12px">You got this email because your business is listed on public maps. '
            f'<a href="{base}/u/{e.token}" style="color:#8a8f94">Unsubscribe</a> and we will not write again.</p>'
            f'<img src="{base}/t/o/{e.token}.gif" width="1" height="1" alt="" style="display:block;border:0"></div></body></html>')


def as_text(e: Email) -> str:
    return f"{e.body}\n\n{K.NAME}, Dubai, UAE\n{K.SITE}\n\nUnsubscribe: {settings().public_base_url}/u/{e.token}"


def send_next(db: Session, campaign_id: int, b: Business, sender=mailer.send) -> Email | None:  # noqa: ANN001
    """Send this business the next email that has not gone out. A real email only when an account is connected and the address is not a sample one."""
    rows = emails_of(db, campaign_id, b.id)
    nxt = next((e for e in rows if e.sent_at is None), None)
    if nxt is None or not nxt.subject or b.status in STOPPED:
        return None
    real = bool(mailer.account(db)) and not b.sample and not sample_address(b.email)
    if real:
        sender(db, b.email, nxt.subject, as_html(nxt), as_text(nxt), f"{settings().public_base_url}/u/{nxt.token}")
    nxt.sent_at, nxt.real = utcnow(), real
    first = aware(rows[0].sent_at)
    for e in rows:
        e.due_at = first + timedelta(days=DAYS[min(e.step, 2)])
    _raise(b, "emailed")
    db.flush()
    return nxt


def start(db: Session, c: Campaign) -> dict:
    """Send the first email to everyone in the campaign."""
    sent = real = failed = 0
    for bid in dict.fromkeys(db.scalars(select(Email.business_id).where(Email.campaign_id == c.id, Email.step == 0, Email.sent_at.is_(None)))):
        try:
            e = send_next(db, c.id, db.get(Business, bid))
        except Exception:  # noqa: BLE001
            log.exception("first email failed for business %s", bid)
            failed += 1
            continue
        if e:
            sent, real = sent + 1, real + int(e.real)
    c.status = "sending"
    return {"sent": sent, "real": real, "failed": failed}


def check_replies(db: Session, most: int = 25) -> int:
    """Look in the connected inbox for answers from businesses we really wrote to."""
    if not mailer.account(db):
        return 0
    found = 0
    rows = db.execute(select(Business, Email.sent_at).join(Email, Email.business_id == Business.id).where(
        Email.step == 0, Email.real.is_(True), Email.sent_at.is_not(None), Business.status.in_(("emailed", "opened", "clicked"))).limit(most)).all()
    for b, sent_at in rows:
        text = mailer.reply_from(db, b.email, aware(sent_at))
        if text:
            replied(b, text)
            found += 1
    return found


def send_due(db: Session, now: datetime | None = None) -> int:
    """The follow-ups whose day has come, for businesses that have not replied or unsubscribed. Runs by itself every few minutes."""
    now, sent = now or utcnow(), 0
    due = db.scalars(select(Email).join(Campaign, Campaign.id == Email.campaign_id).where(
        Campaign.sample.is_(False), Campaign.status == "sending", Email.step > 0, Email.sent_at.is_(None), Email.due_at.is_not(None), Email.due_at <= now).order_by(Email.step))
    done: set[tuple[int, int]] = set()
    for e in list(due):
        if (e.campaign_id, e.business_id) in done:
            continue
        done.add((e.campaign_id, e.business_id))
        try:
            if send_next(db, e.campaign_id, db.get(Business, e.business_id)):
                sent += 1
        except Exception:  # noqa: BLE001 - one bad address must not stop the others
            log.exception("follow-up failed for business %s", e.business_id)
    return sent


# ------------------------------------------------------------------ opened, clicked, replied, unsubscribed

def _sent(db: Session, token: str) -> tuple[Email, Business] | tuple[None, None]:
    e = db.scalar(select(Email).where(Email.token == token)) if token else None
    b = db.get(Business, e.business_id) if e and e.sent_at else None
    return (e, b) if b else (None, None)


def opened(db: Session, token: str) -> None:
    e, b = _sent(db, token)
    if e:
        e.opened_at = e.opened_at or utcnow()
        _raise(b, "opened")


def clicked(db: Session, token: str) -> None:
    e, b = _sent(db, token)
    if e:
        e.opened_at, e.clicked_at = e.opened_at or utcnow(), e.clicked_at or utcnow()
        _raise(b, "clicked")


def replied(b: Business, text: str) -> None:
    b.status, b.reply = "replied", text.strip()[:400]


def unsubscribe(db: Session, token: str) -> bool:
    e = db.scalar(select(Email).where(Email.token == token)) if token else None
    b = db.get(Business, e.business_id) if e else None
    if b is None:
        return False
    b.status = "unsubscribed"
    return True


def stats(db: Session, campaign_id: int) -> dict:
    rows = list(db.scalars(select(Email).where(Email.campaign_id == campaign_id)))
    people = {e.business_id for e in rows}
    status = dict(db.execute(select(Business.id, Business.status).where(Business.id.in_(people))).all()) if people else {}
    return {"businesses": len(people), "sent": sum(1 for e in rows if e.sent_at), "opened": len({e.business_id for e in rows if e.opened_at}),
            "clicked": len({e.business_id for e in rows if e.clicked_at}), "replied": sum(1 for s in status.values() if s == "replied"),
            "unsubscribed": sum(1 for s in status.values() if s == "unsubscribed"), "written": len({e.business_id for e in rows if e.subject})}
