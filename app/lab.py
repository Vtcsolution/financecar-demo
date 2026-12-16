"""Finance Car AI Call Agent Test Lab: one open page (/lab) to talk to the same sales agent on several voice AI providers and compare them.

No login. Secret keys stay on the server: the browser only ever gets a short-lived call session or token for one call.
Keys are read from .env only and are never printed, logged or returned.
"""

import asyncio
import json
import logging
import re
from pathlib import Path

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from . import ai, lab_checks, lab_guide, lab_prompt, lab_providers, lab_store

log = logging.getLogger("lab")
WEB = Path(__file__).parent / "web"
router = APIRouter()
SECRET = re.compile(r"(sk|pk|key|xi|dg|vapi|Bearer|Token)[-_ ]?[A-Za-z0-9_\-]{16,}", re.I)


def safe(text: str) -> str:
    """An error text that can be shown: anything that looks like a key is taken out."""
    return SECRET.sub("[hidden]", str(text))[:300]


@router.get("/lab")
def page() -> FileResponse:
    return FileResponse(WEB / "lab.html", headers={"Cache-Control": "no-store"})


def shown_check(last: dict | None, no_key: bool) -> dict | None:
    """The last key check, unless it is out of date: a "no key yet" answer from before the key was added is not shown."""
    if no_key or not last or last.get("state") == "missing":
        return None
    return last


def checklist(provider: str, st: dict, no_key: bool) -> dict:
    """The six lines the client ticks for one provider. Four are worked out; two are ticked by hand."""
    mine = [r for r in st["results"] if r.get("provider") == provider]
    ticks = st["ticks"].get(provider) or []
    return {
        "key": not no_key and (st["checks"].get(provider) or {}).get("state") == "ok",
        "english": any(r.get("language", "en") == "en" for r in mine),
        "arabic": any(r.get("language") == "ar" for r in mine),
        "interrupt": "interrupt" in ticks,
        "rated": any(r.get("rating") for r in mine),
        "cost": "cost" in ticks,
    }


@router.get("/lab/setup")
def setup_page() -> FileResponse:
    return FileResponse(WEB / "lab-setup.html", headers={"Cache-Control": "no-store"})


@router.get("/lab/setup/AI-Call-Agent-Setup-Guide.pdf")
def setup_pdf() -> FileResponse:
    return FileResponse(WEB / "assets" / "AI-Call-Agent-Setup-Guide.pdf", media_type="application/pdf", filename="AI-Call-Agent-Setup-Guide.pdf")


@router.get("/lab/api/guide")
def guide() -> dict:
    return {"providers": lab_guide.GUIDE, "checked": lab_guide.CHECKED, "safety": lab_guide.SAFETY}


@router.post("/lab/api/check/{provider}")
def check_key(provider: str) -> dict:
    """Is this provider's key good? One free read-only request from the server. No call is started and no credit is spent."""
    if provider not in lab_providers.IDS:
        raise HTTPException(404, "No such provider.")
    outcome = lab_checks.check(provider)
    lab_store.set_check(provider, outcome)
    return outcome


@router.post("/lab/api/check")
def check_all() -> dict:
    out = {}
    for p in lab_providers.PROVIDERS:
        out[p["id"]] = lab_checks.check(p["id"])
        lab_store.set_check(p["id"], out[p["id"]])
    return out


class Tick(BaseModel):
    provider: str = Field(max_length=40)
    item: str = Field(max_length=20)
    done: bool


@router.post("/lab/api/tick")
def tick(body: Tick) -> dict:
    if body.provider not in lab_providers.IDS or body.item not in lab_store.TICKS:
        raise HTTPException(404, "No such line.")
    lab_store.set_tick(body.provider, body.item, body.done)
    return {"ok": True}


@router.get("/lab/api/state")
def state() -> dict:
    cfg, st = lab_store.config(), lab_store.state()
    providers = []
    for p in lab_providers.PROVIDERS:
        missing = lab_providers.missing(p["id"])
        providers.append({
            "id": p["id"], "name": p["name"], "stack": p["stack"], "ready": not missing, "missing": missing,
            "price": lab_store.price(p["id"]), "credit": float(st["credit"].get(p["id"]) or 0), "used": lab_store.usage(p["id"], st["results"]),
            "check": shown_check(st["checks"].get(p["id"]), bool(missing)), "list": checklist(p["id"], st, bool(missing)),
        })
    return {"providers": providers, "max_call_seconds": lab_store.max_call_seconds(), "prices_checked": cfg.get("prices_checked", ""),
            "persona": lab_prompt.PERSONA, "results": st["results"]}


class Start(BaseModel):
    language: str = Field(default="en", max_length=5)


@router.post("/lab/api/session/{provider}")
def session(provider: str, body: Start) -> dict:
    if provider not in lab_providers.IDS:
        raise HTTPException(404, "No such provider.")
    missing = lab_providers.missing(provider)
    if missing:
        raise HTTPException(400, f"Add {' and '.join(missing)} to the .env file on the server to enable this provider.")
    try:
        return lab_providers.start(provider, lab_store.max_call_seconds(), body.language)
    except lab_providers.ProviderError as e:
        log.warning("lab: %s could not start a call: %s", provider, safe(str(e)))
        raise HTTPException(502, safe(str(e))) from None
    except Exception as e:  # noqa: BLE001 - the tester needs a plain message, and no key may leak through an error
        log.warning("lab: %s could not start a call (%s)", provider, type(e).__name__)
        raise HTTPException(502, "The provider could not be reached. Check the key and try again.") from None


class Credit(BaseModel):
    provider: str = Field(max_length=40)
    dollars: float = Field(ge=0, le=100000)


@router.post("/lab/api/credit")
def credit(body: Credit) -> dict:
    if body.provider not in lab_providers.IDS:
        raise HTTPException(404, "No such provider.")
    lab_store.set_credit(body.provider, body.dollars)
    return {"ok": True}


class Line(BaseModel):
    role: str = Field(max_length=10)
    text: str = Field(max_length=2000)


class Result(BaseModel):
    provider: str = Field(max_length=40)
    seconds: int = Field(ge=1, le=7200)
    reply_ms: int | None = Field(default=None, ge=0, le=60000)
    language: str = Field(default="en", max_length=5)
    transcript: list[Line] = Field(default_factory=list, max_length=400)


def review(lines: list[Line]) -> tuple[dict, str]:
    """The lead summary and score for a finished call. (summary, note when there is none)."""
    said = [l for l in lines if l.role == "user" and l.text.strip()]
    if not said:
        return {}, "The caller's words were not heard, so there is no lead summary."
    if not ai.on():
        return {}, "Add ANTHROPIC_API_KEY to .env to get the lead score after each call."
    text = "\n".join(f"{lab_prompt.PERSONA if l.role == 'agent' else 'Caller'}: {l.text.strip()}" for l in lines if l.text.strip())[:12000]
    try:
        out = ai.fill(lab_prompt.REVIEW_FORM, lab_prompt.REVIEW, text, max_tokens=500)
    except Exception as e:  # noqa: BLE001
        log.warning("lab: the lead summary failed (%s)", type(e).__name__)
        return {}, "The lead summary could not be made this time."
    if not out.get("score"):
        return {}, "The lead summary could not be made this time."
    percent = out.get("percent")
    out["percent"] = max(0, min(int(percent), 100)) if isinstance(percent, (int, float)) else 0
    return {k: (str(v)[:400] if isinstance(v, str) else v) for k, v in out.items()}, ""


@router.post("/lab/api/result")
def result(body: Result) -> dict:
    if body.provider not in lab_providers.IDS:
        raise HTTPException(404, "No such provider.")
    seconds = min(body.seconds, lab_store.max_call_seconds() + 30)
    lead, note = review(body.transcript)
    return lab_store.add_result({
        "provider": body.provider, "language": "ar" if body.language == "ar" else "en", "seconds": seconds, "cost": round(seconds / 60 * lab_store.price(body.provider), 4),
        "reply_ms": body.reply_ms, "rating": None, "lead": lead, "lead_note": note,
    })


class Rate(BaseModel):
    id: int
    stars: int = Field(ge=1, le=5)


@router.post("/lab/api/rate")
def rate(body: Rate) -> dict:
    if not lab_store.rate(body.id, body.stars):
        raise HTTPException(404, "That test call was not found.")
    return {"ok": True}


@router.delete("/lab/api/result/{result_id}")
def remove(result_id: int) -> dict:
    if not lab_store.remove(result_id):
        raise HTTPException(404, "That test call was not found.")
    return {"ok": True}


# ------------------------------------------------------------------ sockets that run through this server, so no key reaches the browser

async def _upstream(url: str, headers: dict):  # noqa: ANN202
    from websockets.asyncio.client import connect

    return await connect(url, additional_headers=headers, open_timeout=15, max_size=4 * 1024 * 1024)


async def _pump_down(up, ws: WebSocket) -> None:  # noqa: ANN001
    async for message in up:
        if isinstance(message, bytes):
            await ws.send_bytes(message)
        else:
            await ws.send_text(message)


@router.websocket("/lab/ws/deepgram")
async def deepgram_socket(ws: WebSocket, lang: str = "en") -> None:
    """Browser <-> this server <-> Deepgram. The server sends the settings (prompt, voices, keys); the browser sends only microphone sound."""
    await ws.accept()
    if lab_providers.missing("deepgram"):
        await ws.close(code=4400, reason="Add DEEPGRAM_API_KEY to .env")
        return
    settings, note = lab_providers.deepgram_settings(lang if lang in lab_providers.LANGS else "en")
    try:
        up = await _upstream(lab_providers.DEEPGRAM_URL, {"Authorization": f"Token {lab_providers.key('DEEPGRAM_API_KEY')}"})
    except Exception as e:  # noqa: BLE001
        log.warning("lab: Deepgram socket did not open (%s)", type(e).__name__)
        await ws.send_text(json.dumps({"type": "Error", "description": "Deepgram could not be reached. Check DEEPGRAM_API_KEY."}))
        await ws.close()
        return
    try:
        await up.send(json.dumps(settings))
        if note:
            await ws.send_text(json.dumps({"type": "LabNote", "description": note}))

        async def up_from_browser() -> None:
            while True:
                message = await ws.receive()
                if message["type"] == "websocket.disconnect":
                    return
                if message.get("bytes") is not None:
                    await up.send(message["bytes"])
                elif message.get("text") == '{"type":"KeepAlive"}':     # the only words the browser may send
                    await up.send(message["text"])

        tasks = [asyncio.create_task(up_from_browser()), asyncio.create_task(_pump_down(up, ws))]
        # no call can run past the longest call time, even if the page is left open
        await asyncio.wait(tasks, timeout=lab_store.max_call_seconds() + 20, return_when=asyncio.FIRST_COMPLETED)
        for t in tasks:
            t.cancel()
    except WebSocketDisconnect:
        pass
    except Exception as e:  # noqa: BLE001
        log.warning("lab: Deepgram socket ended (%s)", type(e).__name__)
    finally:
        await up.close()
        try:
            await ws.close()
        except RuntimeError:
            pass


@router.websocket("/lab/ws/retell/{call_id}")
async def retell_words(ws: WebSocket, call_id: str) -> None:
    """The live words of a Retell web call this server started, read with the secret key and passed on to the page."""
    await ws.accept()
    if call_id not in lab_providers.retell_calls or lab_providers.missing("retell"):
        await ws.close(code=4404, reason="Unknown call")
        return
    try:
        up = await _upstream(f"wss://api.retellai.com/v2/monitor-call/{call_id}", {"Authorization": f"Bearer {lab_providers.key('RETELL_API_KEY')}"})
    except Exception as e:  # noqa: BLE001 - the call still works without the words
        log.warning("lab: Retell words socket did not open (%s)", type(e).__name__)
        await ws.send_text(json.dumps({"type": "lab_note", "description": "The live words are not available for this call; the voice still works."}))
        await ws.close()
        return
    try:
        async def until_closed() -> None:
            while (await ws.receive())["type"] != "websocket.disconnect":
                pass

        tasks = [asyncio.create_task(until_closed()), asyncio.create_task(_pump_down(up, ws))]
        await asyncio.wait(tasks, timeout=lab_store.max_call_seconds() + 60, return_when=asyncio.FIRST_COMPLETED)
        for t in tasks:
            t.cancel()
    except Exception as e:  # noqa: BLE001
        log.warning("lab: Retell words socket ended (%s)", type(e).__name__)
    finally:
        await up.close()
        try:
            await ws.close()
        except RuntimeError:
            pass
