"""The WhatsApp AI agent. The same code answers real WhatsApp messages and the "chat as a customer" window in the app.

The loop: read the conversation, let Claude call tools, save the answer. Cards (photos, booking, estimate) are added by the tools, not written by the model.
"""

import json
import logging
import re
from datetime import datetime, time, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import ai, crm, prompts, whatsapp
from . import stock as K
from .config import settings
from .models import Lead, Message, TestDrive
from .tools import Ctx, definitions, run, say

log = logging.getLogger("chat")
HISTORY = 14          # messages the agent reads back
MAX_STEPS = 6         # tool rounds per message
MAX_TEXT = 800        # characters in one message
ARABIC = re.compile(r"[؀-ۿ]")


def _history(db: Session, thread: str) -> list[dict]:
    """The conversation as the model reads it: the customer = user, the agent = assistant, turns merged."""
    rows = list(db.scalars(select(Message).where(Message.thread == thread, Message.kind == "text").order_by(Message.id.desc()).limit(HISTORY)))[::-1]
    out: list[dict] = []
    for m in rows:
        role = "user" if m.role == "customer" else "assistant"
        if out and out[-1]["role"] == role:
            out[-1]["content"] += "\n" + m.text
        else:
            out.append({"role": role, "content": m.text})
    while out and out[0]["role"] != "user":
        out.pop(0)
    return out


def _tools(channel: str) -> list[dict]:
    return [{"name": t["name"], "description": t["description"],
             "input_schema": {"type": "object", "properties": t["properties"], "required": t["required"]}} for t in definitions(channel)]


def _note(db: Session, lead: Lead | None) -> str:
    """What we already know about this person, so the agent does not ask twice."""
    if lead is None:
        return ""
    lines = [f"- Name: {lead.name or 'not known yet'}. Phone: {lead.phone or 'not known yet'}." + (" (They write from this number.)" if lead.thread.startswith("wa:") else ""),
             f"- {lead.kind.title()}. Car: {lead.car or 'not known yet'}."]
    lines += [f"- Test drive {d.code} booked: {d.ref} on {d.day} at {d.time}." for d in db.scalars(select(TestDrive).where(TestDrive.lead_id == lead.id).order_by(TestDrive.id.desc()).limit(3))]
    return "## This person\n" + "\n".join(lines) + "\n"


def think(db: Session, thread: str, ctx: Ctx, model=None, seen: list | None = None) -> str:  # noqa: ANN001
    """The agent's answer to the conversation so far. Tools run inside; what they save is kept. seen collects every tool result."""
    messages = _history(db, thread)
    if not messages:
        return ""
    system = prompts.chat_prompt(K.now().strftime("%A %d %B %Y, %H:%M"), _note(db, db.get(Lead, ctx.lead_id) if ctx.lead_id else None))
    model = model or ai.client()
    words = ""
    for _ in range(MAX_STEPS):
        r = model.messages.create(model=settings().chat_model, max_tokens=500, system=system, tools=_tools(ctx.channel), messages=messages)
        content, calls = [], []
        for block in r.content:
            if block.type == "text":
                content.append({"type": "text", "text": block.text})
                words = block.text.strip() or words
            elif block.type == "tool_use":
                content.append({"type": "tool_use", "id": block.id, "name": block.name, "input": block.input})
                calls.append(block)
        if r.stop_reason != "tool_use" or not calls:
            break
        messages.append({"role": "assistant", "content": content})
        results = []
        for c in calls:
            out = run(db, ctx, c.name, c.input if isinstance(c.input, dict) else {})
            if seen is not None:
                seen.append(out)
            results.append({"type": "tool_result", "tool_use_id": c.id, "content": json.dumps(out, ensure_ascii=False, default=str)})
        messages.append({"role": "user", "content": results})
        words = ""
    return words


def replies_today(db: Session) -> int:
    start = datetime.combine(datetime.now(timezone.utc).date(), time.min, tzinfo=timezone.utc)
    return db.scalar(select(func.count(Message.id)).where(Message.role == "ai", Message.kind == "text", Message.created_at >= start)) or 0


def lead_for(db: Session, thread: str, name: str = "") -> Lead:
    """The lead of a conversation. A first message makes a new lead in the pipeline."""
    lead = crm.by_thread(db, thread)
    if lead is None:
        phone = "+" + thread[3:] if thread.startswith("wa:") else ""
        lead = crm.new_lead(db, name=name, phone=phone, source="WhatsApp", thread=thread)
    return lead


def send(db: Session, thread: str, text: str, model=None, name: str = "", external_id: str = "", seen: list | None = None) -> list[Message]:  # noqa: ANN001
    """Save the customer's message, run the agent, and return every new line (theirs, the answer, any cards)."""
    text = text.strip()[:MAX_TEXT]
    lead = lead_for(db, thread, name)
    lead.last_customer_at, lead.followups = crm.utcnow(), 0
    if ARABIC.search(text):
        lead.lang = "ar"
    out = [say(db, thread, "customer", text, external_id=external_id)]
    if (not ai.on() and model is None) or replies_today(db) >= settings().ai_replies_per_day:
        return out + [say(db, thread, "ai", prompts.OFFLINE, "notice")]
    ctx = Ctx(channel="whatsapp" if thread.startswith("wa:") else "test", thread=thread, lead_id=lead.id)
    try:
        words = think(db, thread, ctx, model, seen)
    except Exception:  # noqa: BLE001 - a model outage must never lose the customer's message
        log.exception("chat agent failed for thread %s", thread[:12])
        words = ""
    out.append(say(db, thread, "ai", words) if words else say(db, thread, "ai", prompts.SORRY, "notice"))
    for card in ctx.cards:   # shown even when the words failed: the booking itself was saved
        out.append(say(db, thread, "system", "", card["kind"], card["data"]))
    if words:
        crm.move(db, lead, "contacted", "the AI answered", forward_only=True)
    return out


def deliver(thread: str, rows: list[Message]) -> None:
    """Send the agent's new lines to the customer's WhatsApp: the words, then each car as a photo with its price."""
    if not thread.startswith("wa:") or not whatsapp.on():
        return
    to = thread[3:]
    for m in rows:
        if m.role == "ai" and m.text:
            whatsapp.send_text(to, m.text)
        elif m.kind == "cars":
            for c in (json.loads(m.data).get("cars") or []):
                whatsapp.send_image(to, c["photo"], f"{c['title']} ({c['ref']})\n{c['price_text']} · {c['km']:,} km · {c['fuel']} · {c['colour']}")
