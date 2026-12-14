"""What runs by itself: WhatsApp follow-ups for leads who stop replying, test drive reminders, and the daily report to the owner.

WhatsApp allows a free message only within 24 hours of the customer's last message. So the first follow-up goes out before that
window closes; the second one (day 3) needs an approved template (WA_FOLLOWUP_TEMPLATE).
"""

import logging
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import crm, mailer, whatsapp
from . import stock as K
from .config import settings
from .crm import aware, utcnow
from .models import Business, Call, Email, Estimate, Lead, Message, Report, TestDrive
from .tools import say

log = logging.getLogger("jobs")
AFTER_HOURS = (20, 72)             # silence before follow-up 1 and follow-up 2
OPEN_STAGES = ("new", "contacted", "hot")
TEXT = {
    "en": ("Hi{name}, this is {agent} from {shop}. Are you still interested{car}? I can book a test drive or answer any question.",
           "Hi{name}, just checking in one last time{car}. Reply any time and I will help you right away."),
    "ar": ("مرحبا{name}، معك {agent} من {shop}. هل ما زلت مهتما{car}؟ يمكنني حجز تجربة قيادة أو الإجابة عن أي سؤال.",
           "مرحبا{name}، أتواصل معك للمرة الأخيرة{car}. راسلني في أي وقت وسأساعدك فورا."),
}
REMINDER = {"en": "Hi {name}, a reminder from {shop}: your test drive of the {car} is {day} at {time}, at our showroom in Dubai. Please bring your driving licence and Emirates ID.",
            "ar": "مرحبا {name}، تذكير من {shop}: موعد تجربة قيادة {car} {day} الساعة {time} في معرضنا في دبي. يرجى إحضار رخصة القيادة والهوية الإماراتية."}


def _message(lead: Lead, n: int) -> str:
    lang = lead.lang if lead.lang in TEXT else "en"
    car = "" if not lead.car else (f" in {'selling your' if lead.kind == 'seller' else 'the'} {lead.car}" if lang == "en" else f" بخصوص {lead.car}")
    name = f" {lead.name.split()[0]}" if lead.name and lead.name.split() else ""
    return TEXT[lang][n].format(name=name, agent=K.AGENT, shop=K.SHORT, car=car)


def _to_lead(db: Session, lead: Lead, text: str, template_values: list[str] | None = None) -> tuple[bool, str]:
    """Write to a lead where the AI talks to them: real WhatsApp, or the test chat in the app."""
    if lead.thread.startswith("test:"):
        say(db, lead.thread, "ai", text)
        return True, "test chat"
    if not lead.thread.startswith("wa:"):
        return False, "no WhatsApp chat"
    last = aware(lead.last_customer_at)
    if last and utcnow() - last < whatsapp.WINDOW:
        ok, why = whatsapp.send_text(lead.thread[3:], text)
    elif settings().wa_followup_template and template_values is not None:
        ok, why = whatsapp.send_template(lead.thread[3:], settings().wa_followup_template, template_values)
    else:
        return False, "outside WhatsApp's 24 hours, and no approved template is set"
    if ok:
        say(db, lead.thread, "ai", text)
    return ok, "WhatsApp" if ok else why


def followups(db: Session, now: datetime | None = None, at_once: bool = False) -> int:
    """Leads whose last word was the AI's and who went quiet. at_once: do not wait for the hours (the Run now button, test chats only)."""
    now, sent = now or utcnow(), 0
    for lead in db.scalars(select(Lead).where(Lead.sample.is_(False), Lead.thread != "", Lead.stage.in_(OPEN_STAGES), Lead.followups < len(AFTER_HOURS))):
        last = db.scalar(select(Message).where(Message.thread == lead.thread, Message.kind == "text").order_by(Message.id.desc()))
        quiet_since = aware(lead.last_customer_at)
        if last is None or last.role != "ai" or quiet_since is None:
            continue
        waited = now - quiet_since >= timedelta(hours=AFTER_HOURS[lead.followups])
        if not waited and not (at_once and lead.thread.startswith("test:")):
            continue
        ok, how = _to_lead(db, lead, _message(lead, lead.followups), [lead.name.split()[0] if lead.name.split() else "there"])
        lead.followups += 1
        crm.log(db, lead, "followup", f"Follow-up {lead.followups} sent ({how})." if ok else f"Follow-up {lead.followups} not sent: {how}.")
        sent += int(ok)
    return sent


def reminders(db: Session, at_once: bool = False) -> int:
    """One reminder for each test drive in the next 24 hours."""
    at, sent = K.now(), 0
    days = [at.date().isoformat(), (at.date() + timedelta(days=1)).isoformat()] + ([(at.date() + timedelta(days=n)).isoformat() for n in range(2, K.DAYS_AHEAD + 1)] if at_once else [])
    for d in db.scalars(select(TestDrive).where(TestDrive.sample.is_(False), TestDrive.reminded.is_(False), TestDrive.day.in_(days))):
        when = datetime.fromisoformat(f"{d.day}T{d.time}").replace(tzinfo=K.TZ)
        if when < at or (when - at > timedelta(hours=24) and not at_once):
            continue
        lead = db.get(Lead, d.lead_id)
        d.reminded = True
        if lead is None:
            continue
        car = K.car(d.ref)
        text = REMINDER[lead.lang if lead.lang in REMINDER else "en"].format(name=d.name.split()[0] if d.name.split() else "there", shop=K.SHORT, car=car["title"] if car else d.ref,
                                                                           day=K.day_words(K.parse_day(d.day)), time=d.time)
        ok, how = _to_lead(db, lead, text)
        crm.log(db, lead, "followup", f"Test drive reminder sent ({how})." if ok else f"Test drive reminder not sent: {how}.")
        sent += int(ok)
    return sent


# ------------------------------------------------------------------ numbers for the dashboard and the daily report

def numbers(db: Session) -> dict:
    start = K.now().replace(hour=0, minute=0, second=0, microsecond=0)

    def count(model, *where) -> int:  # noqa: ANN001, ANN002
        return db.scalar(select(func.count(model.id)).where(*where)) or 0
    emails = list(db.execute(select(Email.business_id, Email.sent_at, Email.opened_at).where(Email.sent_at.is_not(None))).all())
    return {"new_today": count(Lead, Lead.created_at >= start), "hot": count(Lead, Lead.heat == "hot", Lead.stage.notin_(("won", "lost"))),
            "drives": count(TestDrive, TestDrive.day >= start.date().isoformat()), "drives_today": count(TestDrive, TestDrive.created_at >= start),
            "estimates": count(Estimate), "estimates_today": count(Estimate, Estimate.created_at >= start),
            "calls": count(Call), "calls_today": count(Call, Call.created_at >= start),
            "emails_sent": len(emails), "emails_opened": sum(1 for e in emails if e.opened_at), "emails_replied": count(Business, Business.status == "replied"),
            "won": count(Lead, Lead.stage == "won"), "leads": count(Lead)}


def report_text(db: Session) -> str:
    n = numbers(db)
    hot = list(db.scalars(select(Lead).where(Lead.heat == "hot", Lead.stage.notin_(("won", "lost"))).order_by(Lead.id.desc()).limit(5)))
    today, tomorrow = K.now().date().isoformat(), (K.now().date() + timedelta(days=1)).isoformat()
    drives = list(db.scalars(select(TestDrive).where(TestDrive.day == tomorrow).order_by(TestDrive.time)))
    lines = [f"{K.SHORT} daily report, {K.now():%A %d %B}", "",
             f"New leads today: {n['new_today']}", f"Hot leads open: {n['hot']}", f"Test drives booked today: {n['drives_today']}",
             f"Price estimates today: {n['estimates_today']}", f"Calls today: {n['calls_today']}",
             f"Emails: {n['emails_sent']} sent, {n['emails_opened']} opened, {n['emails_replied']} replied", ""]
    lines += ["Hot leads to call first:"] + ([f"- {x.name or 'No name'}, {x.phone or 'no phone'}: {x.car or x.kind}" for x in hot] or ["- none today"])
    lines += ["", "Test drives tomorrow:"] + ([f"- {d.time} {d.name}: {d.ref}" for d in drives] or ["- none booked"])
    return "\n".join(lines) + f"\n\n(day {today})"


def daily_report(db: Session, force: bool = False) -> Report | None:
    """Once a day, after the report hour (Dubai time): keep the report, and send it to the owner by email and WhatsApp when those are connected."""
    at = K.now()
    day = at.date().isoformat()
    old = db.scalar(select(Report).where(Report.day == day))
    if not force and (old is not None or at.hour < settings().report_hour):
        return None
    text, sent = report_text(db), []
    s = settings()
    if s.owner_email and mailer.account(db):
        try:
            mailer.send(db, s.owner_email, f"{K.SHORT} daily report, {at:%d %B}", "<pre style=\"font:14px/1.5 Arial,sans-serif\">" + text.replace("<", "&lt;") + "</pre>", text)
            sent.append("email")
        except Exception:  # noqa: BLE001
            log.exception("daily report email failed")
    if s.team_whatsapp and whatsapp.on() and whatsapp.send_text(s.team_whatsapp, text)[0]:
        sent.append("WhatsApp")
    if old is None:
        old = Report(day=day)
        db.add(old)
    old.text, old.sent_to = text, ", ".join(sent) or "shown in the app"
    db.flush()
    return old
