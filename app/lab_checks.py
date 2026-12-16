"""Check key: one free, read-only request per provider that proves its key works. No call is started and no credit is spent.

The key is read from .env on the server, sent only to the provider it belongs to, and never returned, logged or printed.
The answer is one of: ok, wrong, no_credit, missing, unknown. Each comes with the words shown on the card and a one-line fix.
"""

import re

import httpx

from . import lab_providers, lab_store

TIMEOUT = 15


def _ask(url: str, headers: dict, params: dict | None = None) -> tuple[int, dict | list | None, str]:
    """(status, json or None, text). Status 0 when the provider could not be reached. Providers do not always answer in JSON."""
    try:
        r = httpx.get(url, headers=headers, params=params, timeout=TIMEOUT)
    except httpx.HTTPError:
        return 0, None, ""
    try:
        data = r.json()
    except ValueError:
        data = None
    return r.status_code, data, r.text[:400]


def out(state: str, title: str, fix: str = "") -> dict:
    return {"state": state, "title": title, "fix": fix}


def ok(note: str = "") -> dict:
    return out("ok", "Key works.", note)


def wrong(line: str, where: str) -> dict:
    return out("wrong", "Key wrong or expired.", f"Create a new key ({where}) and paste it on the line {line}= in .env, then restart the demo.")


def no_credit(how: str) -> dict:
    return out("no_credit", "No credit on the account.", how)


def unreachable(name: str) -> dict:
    return out("unknown", "Could not check.", f"{name} did not answer just now. Try again in a minute.")


def odd(name: str, status: int) -> dict:
    return out("unknown", "Could not check.", f"{name} answered {status}, which says nothing about the key. Try again later.")


def retell() -> dict:
    status, _, _ = _ask("https://api.retellai.com/list-voices", {"Authorization": f"Bearer {lab_providers.key('RETELL_API_KEY')}"})
    if status == 0:
        return unreachable("Retell")
    if status in (401, 403):
        return wrong("RETELL_API_KEY", "Retell dashboard, Settings, API Keys")
    if status == 402:
        return no_credit("Add credit in the Retell dashboard: Billing, Buy credits (smallest amount $10).")
    if status == 200:
        return ok("Retell does not show the credit to a key check. If credit is missing, the first call says so.")
    return odd("Retell", status)


def _seconds(value) -> float | None:  # noqa: ANN001
    m = re.search(r"-?\d+(\.\d+)?", str(value if value is not None else ""))
    return float(m.group()) if m else None


def ultravox() -> dict:
    status, data, _ = _ask("https://api.ultravox.ai/api/accounts/me", {"X-API-Key": lab_providers.key("ULTRAVOX_API_KEY")})
    if status == 0:
        return unreachable("Ultravox")
    if status in (401, 403):
        return wrong("ULTRAVOX_API_KEY", "app.ultravox.ai, Settings, API Keys")
    if status == 402:
        return no_credit("Set up billing in the Ultravox console.")
    if status != 200 or not isinstance(data, dict):
        return odd("Ultravox", status)
    free = _seconds(data.get("freeTimeRemaining"))
    if data.get("hasActiveSubscription"):
        return ok("The account has an active plan.")
    if free is not None and free <= 0:
        return no_credit("The free minutes are used up. Set up billing in the Ultravox console (Settings), then check again.")
    return ok(f"About {free / 60:.0f} free minutes left." if free is not None else "")


OPENAI_NO_CREDIT = {"insufficient_quota", "credit_balance_exhausted", "organization_spend_limit_exceeded", "project_spend_limit_exceeded",
                    "api_key_spend_limit_exceeded", "organization_usage_limit_exceeded"}


def openai() -> dict:
    status, data, text = _ask("https://api.openai.com/v1/models", {"Authorization": f"Bearer {lab_providers.key('OPENAI_API_KEY')}"})
    if status == 0:
        return unreachable("OpenAI")
    error = (data.get("error") or {}) if isinstance(data, dict) else {}
    code, kind = str(error.get("code") or ""), str(error.get("type") or "")
    if status in (401, 403) and re.search(r"insufficient permissions|missing scopes", text, re.I):
        return out("unknown", "Key is real, but it is a restricted key.", "Create a new secret key with the permissions on All, and paste that one.")
    if status in (401, 403):
        return wrong("OPENAI_API_KEY", "platform.openai.com/api-keys")
    if status == 429 and (code in OPENAI_NO_CREDIT or kind in OPENAI_NO_CREDIT):
        return no_credit("Buy credits at platform.openai.com, Settings, Billing (smallest amount $5).")
    if status == 429:
        return out("unknown", "Could not check.", "OpenAI is limiting requests just now. Try again in a minute.")
    if status != 200 or not isinstance(data, dict):
        return odd("OpenAI", status)
    model = lab_store.option("openai", "model", "gpt-realtime-2.1-mini")
    ids = {m.get("id") for m in data.get("data") or [] if isinstance(m, dict)}
    if ids and model not in ids:
        return out("unknown", "Key works, but the voice model is not on this account.", f"OpenAI gives {model} only to accounts with paid credit. Buy credits (smallest amount $5), then check again.")
    return ok("OpenAI does not show the credit to a key check. If credit is missing, the first call says so.")


def elevenlabs() -> dict:
    headers = {"xi-api-key": lab_providers.key("ELEVENLABS_API_KEY")}
    status, data, text = _ask("https://api.elevenlabs.io/v1/user/subscription", headers)
    if status == 0:
        return unreachable("ElevenLabs")
    if status == 402:
        return no_credit("Add credit at elevenlabs.io: Subscription, Add credits (smallest amount $5).")
    limited = status in (401, 403) and re.search(r"permission|forbidden", text, re.I) and "invalid_api_key" not in text
    if status in (401, 403) and not limited:
        return wrong("ELEVENLABS_API_KEY", "elevenlabs.io/app/developers/api-keys")
    note = ""
    if status == 200 and isinstance(data, dict):
        used, limit = data.get("character_count"), data.get("character_limit")
        if isinstance(used, (int, float)) and isinstance(limit, (int, float)):
            if limit - used <= 0:
                return no_credit("The plan's credits are used up. Add credit at elevenlabs.io: Subscription, Add credits (smallest amount $5).")
            note = f"{int(limit - used):,} credits left on the {data.get('tier') or 'current'} plan."
    elif not limited:
        return odd("ElevenLabs", status)
    # the key is real: can it use Agents?
    agents, _, _ = _ask("https://api.elevenlabs.io/v1/convai/agents", headers, {"page_size": 1})
    if agents in (401, 403):
        return out("unknown", "Key is real, but it may not use Agents.", "Create a new key with Restrict Key turned off (or with Agents read and write allowed), and paste that one.")
    if agents == 200:
        return ok(note)
    return ok(note) if status == 200 else odd("ElevenLabs", agents)


def vapi() -> dict:
    private, public = lab_providers.key("VAPI_API_KEY"), lab_providers.key("VAPI_PUBLIC_KEY")
    if not private:
        return out("unknown", "The public key cannot be checked without a call.", "Add the private key on the line VAPI_API_KEY= as well; the account is checked with that one.")
    status, _, _ = _ask("https://api.vapi.ai/assistant", {"Authorization": f"Bearer {private}"}, {"limit": 1})
    if status == 0:
        return unreachable("Vapi")
    if status in (401, 403):
        return wrong("VAPI_API_KEY", "dashboard.vapi.ai, API Keys, Private API Keys")
    if status == 402:
        return no_credit("Buy credits in the Vapi dashboard, under Billing.")
    if status != 200:
        return odd("Vapi", status)
    if not public:
        return out("missing", "The private key works. The public key is missing.", "Add the public key on the line VAPI_PUBLIC_KEY= in .env, then restart the demo.")
    return ok("This checks the private key. The public key and the credit are checked when the first call starts.")


def deepgram() -> dict:
    headers = {"Authorization": f"Token {lab_providers.key('DEEPGRAM_API_KEY')}"}
    status, data, _ = _ask("https://api.deepgram.com/v1/projects", headers)
    if status == 0:
        return unreachable("Deepgram")
    if status in (401, 403):
        return wrong("DEEPGRAM_API_KEY", "console.deepgram.com, API Keys")
    if status == 402:
        return no_credit("Add credit in the Deepgram console, under Billing.")
    if status != 200 or not isinstance(data, dict):
        return odd("Deepgram", status)
    projects = [p for p in data.get("projects") or [] if isinstance(p, dict) and p.get("project_id")]
    if projects:
        # the balance can be read only by some keys: a refusal here says nothing about the key itself
        got, money, _ = _ask(f"https://api.deepgram.com/v1/projects/{projects[0]['project_id']}/balances", headers)
        if got == 200 and isinstance(money, dict):
            amounts = [b.get("amount") for b in money.get("balances") or [] if isinstance(b, dict) and isinstance(b.get("amount"), (int, float))]
            if amounts and sum(amounts) <= 0:
                return no_credit("Add credit in the Deepgram console, under Billing.")
            if amounts:
                return ok(f"About ${sum(amounts):,.2f} of credit left.")
    return ok()


CHECKS = {"retell": retell, "ultravox": ultravox, "openai": openai, "elevenlabs": elevenlabs, "vapi": vapi, "deepgram": deepgram}


def check(provider: str) -> dict:
    if provider == "vapi":
        if not (lab_providers.key("VAPI_API_KEY") or lab_providers.key("VAPI_PUBLIC_KEY")):
            return out("missing", "No key yet.", "Add VAPI_API_KEY= and VAPI_PUBLIC_KEY= to .env, then restart the demo.")
        return vapi()
    need = lab_providers.missing(provider)
    if need:
        return out("missing", "No key yet.", f"Add {need[0]}= to .env, then restart the demo.")
    try:
        return CHECKS[provider]()
    except Exception:  # noqa: BLE001 - never let an error carry a key to the page or the log
        return out("unknown", "Could not check.", "Something went wrong while checking. Try again.")
