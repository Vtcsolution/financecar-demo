"""The AI calls: two agents on the voice platform (one answers the business number, one calls leads), and what is kept after a call.

    python -m app.voice          # create or update the agents (run once on the server, and after changing prompts or stock)

The agents' ids are kept in the database, so nothing has to be copied into .env.
"""

import logging
import sys
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import ai, crm, prompts
from . import stock as K
from .config import settings
from .crm import store, stored
from .db import session
from .models import Call, Lead, TestDrive
from .retell import Platform
from .tools import alert_team, definitions

log = logging.getLogger("voice")
MAX_CALL_MS = 4 * 60 * 1000        # a demo call ends by itself after four minutes
KINDS = ("inbound", "outbound")


# ------------------------------------------------------------------ what is sent to the platform

def tools() -> list[dict]:
    base = settings().public_base_url
    out = [{"type": "end_call", "name": "end_call", "description": "End the call after the goodbye, when the person needs nothing else."}]
    for t in definitions("call"):
        out.append({
            "type": "custom", "name": t["name"], "description": t["description"], "url": f"{base}/voice/tools/{t['name']}", "method": "POST",
            "parameters": {"type": "object", "properties": t["properties"], "required": t["required"]},
            "speak_during_execution": True, "speak_after_execution": True,
            "execution_message_description": t["waiting"], "timeout_ms": 15000,
        })
    return out


def llm_body(kind: str) -> dict:
    out = kind == "outbound"
    return {
        "model_config": {"type": "cascading", "primary": {"model": settings().retell_model}, "temperature": 0},
        "start_speaker": "agent",
        "begin_message": prompts.voice_begin(out),
        "general_prompt": prompts.voice_prompt(out),
        "general_tools": tools(),
        "default_dynamic_variables": {"lead_name": "there", "car": "your enquiry", "now": "", "today": ""},
    }


def agent_body(kind: str, llm_id: str, voice_id: str) -> dict:
    return {
        "agent_name": f"{K.SHORT} demo: {'calls leads' if kind == 'outbound' else 'answers calls'}",
        "response_engine": {"type": "retell-llm", "llm_id": llm_id},
        "voice_id": voice_id,
        "language": "en-US",
        "timezone": "Asia/Dubai",
        "webhook_url": f"{settings().public_base_url}/voice/webhook",   # the recording and transcript come back here
        "end_call_after_silence_ms": 20000,
        "max_call_duration_ms": MAX_CALL_MS,   # no call can run up a bill
    }


def pick_voice(voices: list[dict]) -> str:
    def score(v: dict) -> int:
        return ((4 if (v.get("gender") or "").lower() == "female" else 0)
                + (2 if any(a in (v.get("accent") or "").lower() for a in ("british", "american")) else 0)
                + (1 if (v.get("provider") or "").lower() == "retell" else 0))
    if not voices:
        raise RuntimeError("The voice platform returned no voices.")
    return max(voices, key=score)["voice_id"]


def setup_agents(api=None) -> dict:  # noqa: ANN001
    """Make or update both agents, and point the business number at them when there is one. Returns their ids."""
    s = settings()
    if not s.retell_api_key:
        raise RuntimeError("RETELL_API_KEY is empty in .env.")
    if not s.public_base_url.startswith("https://"):
        raise RuntimeError("PUBLIC_BASE_URL must be the real https address of this app: the voice platform calls it during a call.")
    api = api or Platform(s.retell_api_key)
    out = {}
    with session() as db:
        voice = stored(db, "voice_id") or pick_voice(api.voices())
        store(db, "voice_id", voice)
        for kind in KINDS:
            llm = api.save_llm(stored(db, f"llm_id_{kind}"), llm_body(kind))
            agent = api.save_agent(stored(db, f"agent_id_{kind}"), agent_body(kind, llm["llm_id"], voice))
            store(db, f"llm_id_{kind}", llm["llm_id"])
            store(db, f"agent_id_{kind}", agent["agent_id"])
            out[kind] = agent["agent_id"]
    if s.voice_phone_number:
        try:
            api.phone_number(s.voice_phone_number, {"inbound_agent_id": out["inbound"], "outbound_agent_id": out["outbound"]})
            out["number"] = "connected"
        except Exception as exc:  # noqa: BLE001 - the agents are ready either way; the number can be set by hand
            out["number"] = f"not connected ({str(exc)[:160]}). On the voice platform, open the number and choose the 'answers calls' agent for inbound."
    return out


# ------------------------------------------------------------------ starting a call

def ready(db: Session) -> bool:
    return bool(settings().retell_public_key and stored(db, "agent_id_inbound") and stored(db, "agent_id_outbound"))


def phone_ready(db: Session) -> bool:
    return bool(settings().retell_api_key and settings().voice_phone_number and stored(db, "agent_id_outbound"))


def calls_today(db: Session) -> int:
    start = K.now().replace(hour=0, minute=0, second=0, microsecond=0)
    return db.scalar(select(func.count(Call.id)).where(Call.sample.is_(False), Call.created_at >= start)) or 0


def _variables(lead: Lead | None) -> dict:
    at = K.now()
    car = (f"the {lead.car} you want to sell" if lead.kind == "seller" else f"the {lead.car}") if lead and lead.car else "your enquiry"
    return {"now": at.strftime("%A %d %B %Y, %H:%M"), "today": at.date().isoformat(), "lead_name": (lead.name.split() or ["there"])[0] if lead else "there", "car": car}


def _metadata(kind: str, lead: Lead | None) -> dict:
    return {"kind": kind, **({"lead_id": lead.id, "lead_name": lead.name} if lead else {})}


def start_call(db: Session, lead: Lead | None = None) -> dict:
    """What the browser needs to start a call, or why it cannot. With a lead, the AI plays the call it would make to that lead."""
    if not ready(db):
        return {"ok": False, "reason": "off"}
    if calls_today(db) >= settings().voice_calls_per_day:
        return {"ok": False, "reason": "limit"}
    kind = "outbound" if lead else "inbound"
    return {"ok": True, "mode": "browser", "public_key": settings().retell_public_key, "agent_id": stored(db, f"agent_id_{kind}"),
            "max_seconds": MAX_CALL_MS // 1000, "variables": _variables(lead), "metadata": _metadata(kind, lead)}


def place_call(db: Session, lead: Lead, api=None) -> dict:  # noqa: ANN001
    """A real phone call to a lead, from the business number on the voice platform."""
    s = settings()
    api = api or Platform(s.retell_api_key)
    r = api.phone_call({"from_number": s.voice_phone_number, "to_number": lead.phone, "override_agent_id": stored(db, "agent_id_outbound"),
                        "metadata": _metadata("outbound", lead), "retell_llm_dynamic_variables": _variables(lead)})
    db.add(Call(call_id=str(r["call_id"]), lead_id=lead.id, direction="outbound", mode="phone", status="calling", name=lead.name, phone=lead.phone, sample=False))
    crm.log(db, lead, "call", "The AI is calling this lead.")
    return {"ok": True, "mode": "phone"}


# ------------------------------------------------------------------ after a call

def lead_of_call(db: Session, call: dict) -> Lead | None:
    meta = call.get("metadata") if isinstance(call.get("metadata"), dict) else {}
    return db.get(Lead, int(meta["lead_id"])) if str(meta.get("lead_id", "")).isdigit() else None


def record(db: Session, event: str, call: dict) -> int:
    """Store what the platform tells us about a call. Returns the row's id when the call is over and waits for its summary, else 0."""
    call_id = str(call.get("call_id") or "")
    if not call_id:
        return 0
    meta = call.get("metadata") if isinstance(call.get("metadata"), dict) else {}
    row = db.scalar(select(Call).where(Call.call_id == call_id))
    if row is None:
        direction = str(meta.get("kind") or call.get("direction") or "inbound")
        lead = lead_of_call(db, call)
        row = Call(call_id=call_id, status="calling", transcript="", recording_url="", summary="", heat="", reason="", phone="", sample=False, booked=False, duration_sec=0,
                   direction=direction if direction in KINDS else "inbound", mode="browser" if call.get("call_type") == "web_call" else "phone",
                   lead_id=lead.id if lead else 0, name=str(meta.get("lead_name") or "")[:120])
        db.add(row)
    if row.mode == "phone":
        row.phone = (call.get("to_number") if row.direction == "outbound" else call.get("from_number")) or row.phone
    if event not in {"call_ended", "call_analyzed"}:
        db.flush()
        return 0
    start, end = call.get("start_timestamp"), call.get("end_timestamp")
    if isinstance(start, (int, float)) and isinstance(end, (int, float)):
        row.duration_sec = max(0, round((end - start) / 1000))
    row.transcript = call.get("transcript") or row.transcript
    row.recording_url = call.get("recording_url") or row.recording_url
    if row.status == "calling":
        row.status = "ended"
    analysis = call.get("call_analysis") if isinstance(call.get("call_analysis"), dict) else {}
    if not row.summary and not ai.on():      # without Claude, keep the platform's own summary
        row.summary = str(analysis.get("call_summary") or "")
    db.flush()
    return row.id if row.status == "ended" else 0


REVIEW = {"name": "call_review", "description": "The review of one call.",
          "properties": {"summary": {"type": "string", "description": "Two or three short sentences."},
                         "heat": {"type": "string", "enum": ["hot", "warm", "cold"]},
                         "reason": {"type": "string", "description": "One short reason for the score."},
                         "name": {"type": "string", "description": "The person's name, or empty."},
                         "phone": {"type": "string", "description": "The person's phone number, or empty."},
                         "kind": {"type": "string", "enum": ["buyer", "seller"]},
                         "car": {"type": "string", "description": "The car they want or want to sell, or empty."}},
          "required": ["summary", "heat", "reason", "name", "phone", "kind", "car"]}


def review(call_row: int, model=None) -> None:  # noqa: ANN001
    """Claude reads the transcript: writes the summary, scores the lead, and updates the lead. Runs after the call, in the background."""
    with session() as db:
        row = db.get(Call, call_row)
        if row is None or row.status == "done":
            return
        if not row.transcript.strip():
            row.summary, row.status = row.summary or "Nobody spoke on this call.", "done"
            return
        if not ai.on() and model is None:
            row.status = "done"
            return
        text = row.transcript[:12000]
    try:
        out = ai.fill(REVIEW, prompts.CALL_REVIEW, text, model)
    except Exception:  # noqa: BLE001 - the call itself is saved; only the summary is missing
        log.exception("call review failed for call row %s", call_row)
        out = {}
    with session() as db:
        row = db.get(Call, call_row)
        heat = str(out.get("heat") or "").lower()
        row.summary = str(out.get("summary") or "")[:1200] or row.summary
        row.heat, row.reason = (heat, str(out.get("reason") or "")[:300]) if heat in crm.HEATS else (row.heat, row.reason)
        row.name = row.name or str(out.get("name") or "")[:120]
        row.status = "done"
        phone = K.clean_phone(str(out.get("phone") or "")) or row.phone
        lead = db.get(Lead, row.lead_id) if row.lead_id else None
        if lead is None and phone:
            lead = db.scalar(select(Lead).where(Lead.phone == phone, Lead.sample.is_(False)).order_by(Lead.id.desc()))
        if lead is None and row.name and phone:
            lead = crm.new_lead(db, name=row.name, phone=phone, source="Phone call", kind=str(out.get("kind") or "buyer"), car=str(out.get("car") or ""))
        if lead is None:
            return
        row.lead_id = lead.id
        row.booked = db.scalar(select(TestDrive.id).where(TestDrive.lead_id == lead.id, TestDrive.created_at >= row.created_at - timedelta(minutes=15))) is not None
        if lead.sample:                 # a sample lead is only played, never changed
            return
        crm.log(db, lead, "call", f"{'AI called the lead' if row.direction == 'outbound' else 'Lead called, AI answered'} ({row.duration_sec} sec). {row.summary}")
        crm.move(db, lead, "contacted", "spoke with the AI on a call", forward_only=True)
        if row.heat and crm.score(db, lead, row.heat, row.reason):
            alert_team(db, lead)


def main() -> int:
    try:
        out = setup_agents()
        print(f"Voice agents ready. Answers calls: {out['inbound']}. Calls leads: {out['outbound']}.")
        if "number" in out:
            print(f"Phone number: {out['number']}")
    except Exception as exc:  # noqa: BLE001
        print(f"Could not set up the voice agents: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
