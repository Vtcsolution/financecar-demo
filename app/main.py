"""Finance Car AI CRM: the web app. Everything under /api needs the demo login; outside services call the hooks at the bottom."""

import asyncio
import json
import logging
import re
import secrets
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import select

from . import ai, board, chat, crm, finder, jobs, keys, lab, mailer, outreach, pricing, prompts, seed, voice, whatsapp
from . import stock as K
from .config import settings
from .db import session
from .limits import Limiter, client_ip
from .models import Business, Call, Campaign, Email, Estimate, Lead, Message
from .retell import verified
from .security import COOKIE, DAYS, logged_in, need_login, new_cookie, password_ok
from .tools import Ctx, run

log = logging.getLogger("main")
WEB = Path(__file__).parent / "web"
GIF = bytes.fromhex("47494638396101000100800000000000ffffff21f90401000000002c00000000010001000002024401003b")
login_limit, chat_limit, hook_limit = Limiter(10, 600), Limiter(40, 60), Limiter(600, 60)
LIMITERS = (login_limit, chat_limit, hook_limit)
TICK_SECONDS = 300


def tick() -> None:
    """Every five minutes: new sample day, due follow-up emails, replies, WhatsApp follow-ups, test drive reminders, the daily report."""
    for job in (seed.seed, outreach.check_replies, outreach.send_due, jobs.followups, jobs.reminders, jobs.daily_report):
        try:
            with session() as db:
                job(db)
        except Exception:  # noqa: BLE001 - one job must not stop the others
            log.exception("background job %s failed", job.__name__)


async def clock() -> None:
    while True:
        await asyncio.sleep(TICK_SECONDS)
        await asyncio.to_thread(tick)


@asynccontextmanager
async def lifespan(_: FastAPI):
    with session() as db:
        keys.load(db)
        seed.seed(db)
    task = asyncio.create_task(clock())
    yield
    task.cancel()


app = FastAPI(title=K.APP, docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)


class Fresh(StaticFiles):
    """The browser asks each time whether a script or style changed, so an update shows at once."""

    async def get_response(self, path, scope):  # noqa: ANN001
        r = await super().get_response(path, scope)
        r.headers["Cache-Control"] = "no-cache"
        return r


app.mount("/assets", Fresh(directory=WEB / "assets"), name="assets")
app.include_router(lab.router)      # the AI call agent test lab: /lab, open without login
api = Depends(need_login)


def no_store(path: Path) -> FileResponse:
    return FileResponse(path, headers={"Cache-Control": "no-store"})


@app.get("/")
def home() -> FileResponse:
    return no_store(WEB / "index.html")


@app.get("/health")
def health() -> dict:
    return {"ok": True}


@app.get("/robots.txt")
def robots() -> PlainTextResponse:
    return PlainTextResponse("User-agent: *\nDisallow: /\n")


# ------------------------------------------------------------------ login

class Login(BaseModel):
    email: str = Field(max_length=200)
    password: str = Field(max_length=200)


@app.post("/api/login")
def login(body: Login, request: Request) -> JSONResponse:
    if not login_limit.ok(client_ip(request)):
        raise HTTPException(429, "Too many tries. Please wait ten minutes.")
    if not password_ok(body.email, body.password):
        raise HTTPException(401, "That email or password is not right.")
    r = JSONResponse({"ok": True})
    r.set_cookie(COOKIE, new_cookie(), max_age=DAYS * 86400, httponly=True, samesite="lax", secure=settings().public_base_url.startswith("https://"))
    return r


@app.post("/api/logout")
def logout() -> JSONResponse:
    r = JSONResponse({"ok": True})
    r.delete_cookie(COOKIE)
    return r


@app.get("/api/me")
def me(request: Request) -> dict:
    s = settings()
    return {"in": logged_in(request), "app": K.APP, "shop": K.NAME, "agent": K.AGENT, "greeting": prompts.GREETING,
            "greatodeal_whatsapp": s.greatodeal_whatsapp, "greatodeal_url": s.greatodeal_url}


# ------------------------------------------------------------------ dashboard, pipeline, stock

@app.get("/api/dashboard", dependencies=[api])
def dashboard() -> dict:
    with session() as db:
        return board.dashboard(db)


@app.get("/api/stock", dependencies=[api])
def stock() -> dict:
    return {"cars": [K.public(c) for c in K.CARS]}


@app.get("/api/leads", dependencies=[api])
def leads() -> dict:
    with session() as db:
        return {"leads": [board.lead(x) for x in db.scalars(select(Lead).order_by(Lead.created_at.desc()))],
                "stages": [{"key": s, "name": crm.STAGE_NAMES[s]} for s in crm.STAGES], "sources": list(crm.SOURCES)}


class NewLead(BaseModel):
    kind: str = "buyer"
    name: str = Field(min_length=1, max_length=120)
    phone: str = Field(default="", max_length=40)
    car: str = Field(default="", max_length=200)
    source: str = Field(default="Walk-in", max_length=30)


@app.post("/api/leads", dependencies=[api])
def add_lead(body: NewLead) -> dict:
    with session() as db:
        x = crm.new_lead(db, kind=body.kind, name=body.name.strip(), phone=K.clean_phone(body.phone) or body.phone.strip(), car=body.car.strip(),
                         source=body.source if body.source in crm.SOURCES else "Walk-in")
        return board.lead(x)


def _lead(db, lead_id: int) -> Lead:  # noqa: ANN001
    x = db.get(Lead, lead_id)
    if x is None:
        raise HTTPException(404, "That lead is not here any more.")
    return x


@app.get("/api/leads/{lead_id}", dependencies=[api])
def one_lead(lead_id: int) -> dict:
    with session() as db:
        return board.lead_page(db, _lead(db, lead_id))


class LeadChange(BaseModel):
    stage: str | None = None
    heat: str | None = None
    note: str | None = Field(default=None, max_length=1000)


@app.post("/api/leads/{lead_id}", dependencies=[api])
def change_lead(lead_id: int, body: LeadChange) -> dict:
    with session() as db:
        x = _lead(db, lead_id)
        if body.stage:
            crm.move(db, x, body.stage, "by the team")
        if body.heat in crm.HEATS and body.heat != x.heat:
            x.heat, x.reason = body.heat, "Set by the team"
            crm.log(db, x, "note", f"Scored {body.heat} by the team.")
        if body.note and body.note.strip():
            crm.log(db, x, "note", body.note.strip())
        db.flush()
        return board.lead_page(db, x)


# ------------------------------------------------------------------ WhatsApp agent: the inbox and the test window

@app.get("/api/chats", dependencies=[api])
def chats() -> dict:
    with session() as db:
        return {"chats": board.chats(db), "whatsapp_on": whatsapp.on(), "ai_on": ai.on()}


@app.get("/api/chats/{thread}", dependencies=[api])
def one_chat(thread: str) -> dict:
    with session() as db:
        rows = db.scalars(select(Message).where(Message.thread == thread).order_by(Message.id))
        x = crm.by_thread(db, thread)
        return {"messages": [board.message(m) for m in rows], "lead": board.lead(x) if x else None}


class Say(BaseModel):
    thread: str = Field(pattern=r"^test:[A-Za-z0-9_-]{8,40}$")
    text: str = Field(min_length=1, max_length=800)


@app.post("/api/chat/send", dependencies=[api])
def chat_send(body: Say, request: Request) -> dict:
    """The "chat as a customer" window: the same agent that answers WhatsApp."""
    if not chat_limit.ok(client_ip(request)):
        raise HTTPException(429, "You are sending messages very fast. Please wait a minute.")
    with session() as db:
        rows = chat.send(db, body.thread, body.text)
        x = crm.by_thread(db, body.thread)
        return {"messages": [board.message(m) for m in rows], "lead": board.lead(x) if x else None}


# ------------------------------------------------------------------ price estimate

class Car(BaseModel):
    make: str = Field(min_length=2, max_length=40)
    model: str = Field(min_length=1, max_length=60)
    year: int = Field(ge=1995, le=2035)
    km: int = Field(ge=0, le=900000)
    condition: str = "good"
    spec: str = "gcc"


@app.post("/api/estimate", dependencies=[api])
def estimate(body: Car) -> dict:
    with session() as db:
        return pricing.estimate(db, body.make, body.model, body.year, body.km, body.condition, body.spec)


@app.get("/api/estimates", dependencies=[api])
def estimates() -> dict:
    with session() as db:
        makes = sorted({m for m, in db.execute(select(pricing.Listing.make).distinct())} | {m for m, in db.execute(select(pricing.Sale.make).distinct())})
        return {"estimates": [board.estimate(e) for e in db.scalars(select(Estimate).order_by(Estimate.created_at.desc()).limit(30))], "makes": makes,
                "rules": {"asking": round((1 - pricing.ASKING) * 100), "year": round(pricing.PER_YEAR * 100), "km": round(pricing.PER_10K * 1000) / 10, "import": round((1 - pricing.IMPORT) * 100)}}


# ------------------------------------------------------------------ lead finder

@app.get("/api/businesses", dependencies=[api])
def businesses() -> dict:
    with session() as db:
        return {"businesses": [board.business(b) for b in db.scalars(select(Business).order_by(Business.sample, Business.id.desc()))],
                "cities": {k: list(v) for k, v in finder.CITIES.items()}, "kinds": {k: v["name"] for k, v in finder.KINDS.items()},
                "sources": [{"key": k, "name": v, "on": finder.ready()[k], "used": finder.used(db, k), "limit": finder.limit(k)} for k, v in finder.SOURCES.items()]}


class Search(BaseModel):
    city: str
    kind: str
    source: str = "all"


@app.post("/api/finder/search", dependencies=[api])
def finder_search(body: Search) -> dict:
    try:
        with session() as db:
            return finder.search(db, body.city, body.kind, body.source)
    except finder.SourceError as exc:
        raise HTTPException(400, str(exc)) from exc


def _business(db, business_id: int) -> Business:  # noqa: ANN001
    b = db.get(Business, business_id)
    if b is None:
        raise HTTPException(404, "That business is not here any more.")
    return b


@app.post("/api/finder/scan/{business_id}", dependencies=[api])
def finder_scan(business_id: int) -> dict:
    """Read one business's public website for a contact email (and, for a dealer, the cars and prices it shows)."""
    with session() as db:
        b = _business(db, business_id)
        cars = 0
        if not b.sample:
            finder.scan(b)
            if b.kind == "dealer" and b.website:
                cars = pricing.read_dealer(db, b)
        return {**board.business(b), "cars_read": cars}


# ------------------------------------------------------------------ email automation

@app.get("/api/campaigns", dependencies=[api])
def campaigns() -> dict:
    with session() as db:
        return {"campaigns": board.campaigns(db), "mail": mailer.status(db), "ai_on": ai.on()}


class NewCampaign(BaseModel):
    name: str = Field(default="", max_length=120)
    ids: list[int] = Field(min_length=1, max_length=500)


@app.post("/api/campaigns", dependencies=[api])
def new_campaign(body: NewCampaign, later: BackgroundTasks) -> dict:
    if not ai.on():
        raise HTTPException(400, "The AI is not connected yet, so it cannot write the emails.")
    try:
        with session() as db:
            c = outreach.create(db, body.name, body.ids)
            cid = c.id
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    later.add_task(outreach.write_all, cid)
    return {"id": cid}


def _campaign(db, campaign_id: int) -> Campaign:  # noqa: ANN001
    c = db.get(Campaign, campaign_id)
    if c is None:
        raise HTTPException(404, "That campaign is not here any more.")
    return c


@app.get("/api/campaigns/{campaign_id}", dependencies=[api])
def one_campaign(campaign_id: int) -> dict:
    with session() as db:
        return board.campaign_page(db, _campaign(db, campaign_id))


@app.post("/api/campaigns/{campaign_id}/write", dependencies=[api])
def write_campaign(campaign_id: int, later: BackgroundTasks) -> dict:
    with session() as db:
        c = _campaign(db, campaign_id)
        if c.sample or c.status == "writing" or not ai.on():
            raise HTTPException(400, "Nothing to write for this campaign right now.")
        c.status = "writing"
    later.add_task(outreach.write_all, campaign_id)
    return {"ok": True}


@app.post("/api/campaigns/{campaign_id}/send", dependencies=[api])
def send_campaign(campaign_id: int) -> dict:
    with session() as db:
        c = _campaign(db, campaign_id)
        if c.sample or c.status == "writing":
            raise HTTPException(400, "This campaign cannot be sent right now.")
        return outreach.start(db, c)


class Reply(BaseModel):
    text: str = Field(default="Replied by email", max_length=400)


@app.post("/api/businesses/{business_id}/reply", dependencies=[api])
def mark_reply(business_id: int, body: Reply) -> dict:
    """Mark a business as replied by hand: its follow-ups stop."""
    with session() as db:
        b = _business(db, business_id)
        outreach.replied(b, body.text or "Replied by email")
        return board.business(b)


@app.get("/t/o/{token}.gif")
def track_open(token: str) -> Response:
    with session() as db:
        outreach.opened(db, token)
    return Response(GIF, media_type="image/gif", headers={"Cache-Control": "no-store"})


@app.get("/t/c/{token}")
def track_click(token: str) -> RedirectResponse:
    with session() as db:
        outreach.clicked(db, token)
    return RedirectResponse(K.SITE, status_code=302)


def _page(title: str, body: str) -> HTMLResponse:
    return HTMLResponse(f'<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{title}</title>'
                        f'<body style="font-family:Lato,Arial,sans-serif;color:#3D3D3D;max-width:460px;margin:12vh auto;padding:0 20px;text-align:center">'
                        f'<img src="/assets/fc-logo.png" alt="{K.SHORT}" width="180"><h1 style="font-size:22px">{title}</h1>{body}</body></html>')


@app.get("/u/{token}")
def unsubscribe_page(token: str) -> HTMLResponse:
    """The link in every email. A person presses the button; a mail scanner that only opens links changes nothing."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{10,40}", token):
        raise HTTPException(404)
    return _page("Unsubscribe", f'<p>Press the button and {K.NAME} will not email you again.</p><form method="post"><button style="background:#EE2121;color:#fff;border:0;'
                                'border-radius:6px;padding:12px 22px;font-size:16px;font-weight:700;cursor:pointer">Unsubscribe</button></form>')


@app.post("/u/{token}")
def unsubscribe(token: str) -> HTMLResponse:
    with session() as db:
        ok = outreach.unsubscribe(db, token)
    return _page("You are unsubscribed" if ok else "Link not found", "<p>We will not email you again.</p>" if ok else "<p>This link is not valid any more.</p>")


# ------------------------------------------------------------------ calls

@app.get("/api/calls", dependencies=[api])
def calls() -> dict:
    with session() as db:
        return {"calls": [board.call(c) for c in db.scalars(select(Call).order_by(Call.created_at.desc()).limit(60))], "voice_on": voice.ready(db),
                "phone_on": voice.phone_ready(db), "number": settings().voice_phone_number if voice.phone_ready(db) else ""}


class StartCall(BaseModel):
    lead_id: int = 0
    phone: bool = False        # a real phone call to the lead, when the business number is connected


@app.post("/api/voice/start", dependencies=[api])
def voice_start(body: StartCall) -> dict:
    with session() as db:
        x = _lead(db, body.lead_id) if body.lead_id else None
        if body.phone:
            if x is None or x.sample or not x.phone or not voice.phone_ready(db):
                raise HTTPException(400, "A real phone call needs the business number connected and a real lead with a phone number.")
            try:
                return voice.place_call(db, x)
            except Exception as exc:  # noqa: BLE001
                log.exception("phone call failed")
                raise HTTPException(502, "The voice platform could not place the call.") from exc
        return voice.start_call(db, x)


async def from_voice_platform(request: Request) -> dict:
    """The JSON of a request, only if the voice platform signed it with our key."""
    raw = (await request.body()).decode("utf-8")
    if not verified(raw, settings().retell_api_key, request.headers.get("x-retell-signature")):
        raise HTTPException(status_code=401, detail="Unauthorized")
    try:
        return json.loads(raw or "{}")
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail="Bad JSON") from exc


@app.post("/voice/tools/{name}")
async def voice_tool(name: str, request: Request) -> JSONResponse:
    body = await from_voice_platform(request)
    call = body.get("call") if isinstance(body.get("call"), dict) else {}
    args = body.get("args") if isinstance(body.get("args"), dict) else {}

    def work() -> dict:
        with session() as db:
            x = voice.lead_of_call(db, call)
            return run(db, Ctx(channel="call", lead_id=x.id if x else 0), name, args)
    return JSONResponse(await asyncio.to_thread(work))


@app.post("/voice/webhook")
async def voice_webhook(request: Request, later: BackgroundTasks) -> Response:
    body = await from_voice_platform(request)
    event, call = body.get("event"), body.get("call") or {}
    if not call.get("call_id") or event not in {"call_started", "call_ended", "call_analyzed"}:
        return Response(status_code=204)
    with session() as db:
        row = voice.record(db, event, call)
    if row:
        later.add_task(voice.review, row)
    return Response(status_code=204)


# ------------------------------------------------------------------ WhatsApp Cloud API hooks

@app.get("/whatsapp/webhook")
def whatsapp_verify(request: Request) -> Response:
    q, token = request.query_params, settings().wa_verify_token
    if q.get("hub.mode") == "subscribe" and token and secrets.compare_digest(q.get("hub.verify_token", ""), token):
        return PlainTextResponse(q.get("hub.challenge", ""))
    return Response(status_code=403)


def answer_whatsapp(m: dict) -> None:
    thread = f"wa:{m['from']}"
    with session() as db:
        if m["id"] and db.scalar(select(Message.id).where(Message.external_id == m["id"])):
            return                      # Meta sent it twice
        rows = chat.send(db, thread, m["text"] or "[empty message]", name=m["name"], external_id=m["id"])
        out = [Message(role=r.role, kind=r.kind, text=r.text, data=r.data) for r in rows[1:]]
    chat.deliver(thread, out)


@app.post("/whatsapp/webhook")
async def whatsapp_in(request: Request, later: BackgroundTasks) -> Response:
    raw = await request.body()
    if not hook_limit.ok(client_ip(request)) or not whatsapp.signature_ok(raw, request.headers.get("x-hub-signature-256")):
        return Response(status_code=401)
    try:
        payload = json.loads(raw or b"{}")
    except json.JSONDecodeError:
        return Response(status_code=400)
    for m in whatsapp.incoming(payload):
        later.add_task(answer_whatsapp, m)
    return Response(status_code=200)   # answer at once: Meta sends again if we are slow


# ------------------------------------------------------------------ follow-ups, reminders, daily report

@app.get("/api/followups", dependencies=[api])
def followups() -> dict:
    with session() as db:
        return board.followups(db)


@app.post("/api/followups/run", dependencies=[api])
def followups_run() -> dict:
    with session() as db:
        return {"followups": jobs.followups(db, at_once=True), "reminders": jobs.reminders(db, at_once=True)}


@app.post("/api/report/run", dependencies=[api])
def report_run() -> dict:
    with session() as db:
        r = jobs.daily_report(db, force=True)
        return {"day": r.day, "text": r.text, "sent_to": r.sent_to}


# ------------------------------------------------------------------ settings: connected or not connected, never a key

@app.get("/api/settings", dependencies=[api])
def get_settings() -> dict:
    with session() as db:
        return board.connections(db)


class Key(BaseModel):
    name: str = Field(max_length=40)
    value: str = Field(default="", max_length=600)


@app.post("/api/settings/key", dependencies=[api])
def save_key(body: Key) -> dict:
    """Add, change or take away a key from the Settings page. The key is kept encrypted and is never sent back."""
    try:
        with session() as db:
            keys.save(db, body.name, body.value)
            return board.connections(db)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


class Smtp(BaseModel):
    host: str = Field(max_length=120)
    port: int = 465
    user: str = Field(max_length=200)
    password: str = Field(max_length=200)
    imap: str = Field(default="", max_length=120)


@app.post("/api/settings/smtp", dependencies=[api])
def connect_smtp(body: Smtp) -> dict:
    try:
        with session() as db:
            mailer.connect_smtp(db, body.host, body.port, body.user, body.password, body.imap)
            return mailer.status(db)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post("/api/settings/mail/disconnect", dependencies=[api])
def disconnect_mail() -> dict:
    with session() as db:
        mailer.disconnect(db)
        return mailer.status(db)


@app.post("/api/settings/samples", dependencies=[api])
def remake_samples() -> dict:
    with session() as db:
        seed.seed(db, force=True)
    return {"ok": True}


@app.get("/oauth/{kind}/start", dependencies=[api])
def oauth_start(kind: str) -> RedirectResponse:
    if kind not in {"gmail", "outlook"} or not mailer.app_ready(kind):
        raise HTTPException(400, "This sign-in is not set up on the server yet.")
    with session() as db:
        return RedirectResponse(mailer.signin_url(db, kind), status_code=302)


@app.get("/oauth/{kind}/callback", dependencies=[api])
def oauth_back(kind: str, code: str = "", state: str = "") -> RedirectResponse:
    ok = "0"
    if kind in {"gmail", "outlook"} and code:
        try:
            with session() as db:
                mailer.finish_signin(db, kind, code, state)
            ok = "1"
        except Exception:  # noqa: BLE001
            log.exception("email sign-in failed")
    return RedirectResponse(f"/?page=settings&mail={ok}", status_code=302)
