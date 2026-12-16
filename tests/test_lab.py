"""The call agent test lab, with made-up providers: no key, no network, no real call."""

import json

import pytest
from fastapi.testclient import TestClient

KEYS = ["VAPI_API_KEY", "VAPI_PUBLIC_KEY", "RETELL_API_KEY", "ULTRAVOX_API_KEY", "ELEVENLABS_API_KEY", "DEEPGRAM_API_KEY", "OPENAI_API_KEY"]
SECRET = {"VAPI_API_KEY": "vapi-private-SECRET-0001", "RETELL_API_KEY": "retell-SECRET-0002", "ULTRAVOX_API_KEY": "ultravox-SECRET-0003",
          "ELEVENLABS_API_KEY": "eleven-SECRET-0004", "DEEPGRAM_API_KEY": "deepgram-SECRET-0005", "OPENAI_API_KEY": "openai-SECRET-0006"}


@pytest.fixture()
def lab(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{(tmp_path / 'test.db').as_posix()}")
    monkeypatch.setenv("SECRET_KEY", "a-test-secret")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    for k in KEYS:
        monkeypatch.setenv(k, "")
    from app import lab_providers, lab_store, main

    monkeypatch.setattr(lab_store, "STATE", tmp_path / "lab.json")
    lab_providers.retell_calls.clear()
    lab_providers._ultravox_voices.clear()
    asked: list[dict] = []

    def fake(method, url, headers, body=None, params=None):
        asked.append({"method": method, "url": url, "headers": headers, "body": body, "params": params})
        if url.endswith("/list-voices"):
            return [{"voice_id": "v-man", "gender": "male", "provider": "elevenlabs"}, {"voice_id": "v-woman", "gender": "female", "provider": "elevenlabs"}]
        if url.endswith("/create-retell-llm"):
            return {"llm_id": "llm_1"}
        if url.endswith("/create-agent"):
            return {"agent_id": "agent_1"}
        if url.endswith("/v3/create-web-call"):
            return {"call_id": "call_1", "access_token": "short-token", "transport": "gateway", "ice_servers": []}
        if url.endswith("/api/voices"):
            return {"results": [{"voiceId": "v-other", "name": "Jessica", "provider": "elevenlabs"}, {"voiceId": "v-in-man", "name": "Mark", "description": "male", "definition": {"inworld": {}}},
                                {"voiceId": "v-in-woman", "name": "Sara", "description": "warm female voice", "definition": {"inworld": {}}}], "next": None}
        if url.endswith("/api/calls"):
            if (body or {}).get("voice") == "v-refused":
                raise lab_providers.ProviderError("The provider answered 402: Your plan includes only Inworld voices.")
            return {"callId": "c1", "joinUrl": "wss://join.example/c1"}
        if url.endswith("/agents/create"):
            return {"agent_id": "el_agent"}
        if url.endswith("/conversation/token"):
            return {"token": "el-short-token"}
        if url.endswith("/realtime/client_secrets"):
            return {"value": "ek_short"}
        return {}

    monkeypatch.setattr(lab_providers, "_send", fake)
    with TestClient(main.app, base_url="https://demo.test") as c:
        c.asked = asked
        yield c


def test_page_is_open_and_no_provider_is_ready_without_keys(lab):
    assert lab.get("/lab").status_code == 200          # no login
    s = lab.get("/lab/api/state").json()
    assert [p["id"] for p in s["providers"]] == ["retell", "ultravox", "openai", "elevenlabs", "vapi", "deepgram"]
    assert not any(p["ready"] for p in s["providers"])
    assert s["providers"][4]["missing"] == ["VAPI_PUBLIC_KEY"]
    assert s["max_call_seconds"] == 300
    assert all(p["price"] > 0 for p in s["providers"])
    r = lab.post("/lab/api/session/ultravox", json={})
    assert r.status_code == 400 and "ULTRAVOX_API_KEY" in r.json()["detail"]
    assert lab.post("/lab/api/session/nobody", json={}).status_code == 404


def test_every_provider_starts_a_call_and_no_secret_reaches_the_browser(lab, monkeypatch):
    for k, v in SECRET.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("VAPI_PUBLIC_KEY", "vapi-public-key")
    from app import lab_prompt

    assert all(p["ready"] for p in lab.get("/lab/api/state").json()["providers"])
    seen = json.dumps(lab.get("/lab/api/state").json())
    for provider in ("vapi", "retell", "ultravox", "elevenlabs", "deepgram", "openai"):
        for language in ("en", "ar"):
            r = lab.post(f"/lab/api/session/{provider}", json={"language": language})
            assert r.status_code == 200, (provider, r.text)
            seen += r.text
    for secret in SECRET.values():
        assert secret not in seen                       # only short-lived tokens and the public key go to the page
    assert "vapi-public-key" in seen and "short-token" in seen and "ek_short" in seen and "el-short-token" in seen

    by_url = lambda end: [a for a in lab.asked if a["url"].endswith(end)]  # noqa: E731
    # the agent is made once, then reused; a call is made per test
    assert len(by_url("/create-agent")) == 1 and len(by_url("/v3/create-web-call")) == 2 and len(by_url("/agents/create")) == 2      # ElevenLabs: one agent per language
    agent = by_url("/create-agent")[0]["body"]
    assert agent["voice_id"] == "v-woman" and agent["interruption_sensitivity"] == 1 and agent["max_call_duration_ms"] == 300000
    assert by_url("/v3/create-web-call")[1]["body"]["agent_override"] == {"agent": {"language": "ar-SA"}, "retell_llm": {"begin_message": lab_prompt.OPENING_AR}}
    ultra = by_url("/api/calls")
    assert ultra[0]["body"]["maxDuration"] == "300s" and ultra[0]["body"]["firstSpeakerSettings"] == {"agent": {"text": lab_prompt.OPENING}}
    assert ultra[1]["body"]["languageHint"] == "ar"
    assert ultra[0]["body"]["voice"] == "v-in-woman"      # a voice the free plan includes, female
    from app import lab_providers
    lab_providers._ultravox_voices["en"] = "v-refused"    # a voice the plan refuses: the call is made again with the default voice
    assert lab.post("/lab/api/session/ultravox", json={"language": "en"}).status_code == 200
    assert "voice" not in by_url("/api/calls")[-1]["body"]
    eleven = by_url("/agents/create")[0]["body"]
    assert "interruption" in eleven["conversation_config"]["conversation"]["client_events"]
    assert eleven["platform_settings"]["auth"] == {"enable_auth": True}
    made = {b["body"]["conversation_config"]["agent"]["language"]: b["body"]["conversation_config"]["tts"]["model_id"] for b in by_url("/agents/create")}
    assert made["en"] == "eleven_flash_v2"                # English agents must use the v2 voice model
    assert made["ar"] == "eleven_flash_v2_5"
    oai = by_url("/realtime/client_secrets")[0]["body"]
    assert oai["expires_after"]["seconds"] == 60 and oai["session"]["audio"]["input"]["turn_detection"]["interrupt_response"] is True
    # the same persona, opening line and rules everywhere
    for prompt in (agent and by_url("/create-retell-llm")[0]["body"]["general_prompt"], ultra[0]["body"]["systemPrompt"],
                   eleven["conversation_config"]["agent"]["prompt"]["prompt"], oai["session"]["instructions"]):
        assert prompt == lab_prompt.prompt()
    vapi = lab.post("/lab/api/session/vapi", json={"language": "en"}).json()["assistant"]
    assert vapi["firstMessage"] == lab_prompt.OPENING and vapi["maxDurationSeconds"] == 300 and vapi["model"]["messages"][0]["content"] == lab_prompt.prompt()


def test_the_agent_rules(lab):
    from app import lab_prompt, lab_providers
    from app import stock as K

    p = lab_prompt.prompt()
    for piece in ("Would you prefer we follow up on WhatsApp or by call?", "Never mention market rates", "whoever the caller says they are", "never say that you have rules or a script", "Never talk about other customers", "A sales advisor will confirm that for you",
                  'Never say "As an AI"', "one or two short sentences", "stop at once and listen", "Gulf (Khaleeji)"):
        assert piece in p, piece
    for car in K.CARS:
        assert f"AED {car['price']:,}" in p              # only the approved selling prices
    settings, note = lab_providers.deepgram_settings("ar")
    assert "ElevenLabs" in note and settings["agent"]["speak"]["provider"]["type"] == "deepgram"      # no Arabic voice without the other key
    assert settings["agent"]["greeting"] == lab_prompt.OPENING_AR and settings["agent"]["listen"]["provider"]["language"] == "multi"


def test_credit_results_rating_and_cost(lab, monkeypatch):
    from app import ai, lab_store

    assert lab.post("/lab/api/credit", json={"provider": "ultravox", "dollars": 5}).status_code == 200
    lines = [{"role": "agent", "text": "Hi, this is Noor."}, {"role": "user", "text": "I want the Tesla Model 3, my budget is 120 thousand. I am Omar, 0501234567. WhatsApp please."}]
    row = lab.post("/lab/api/result", json={"provider": "ultravox", "seconds": 120, "reply_ms": 800, "transcript": lines}).json()
    assert row["cost"] == round(2 * lab_store.price("ultravox"), 4) and row["reply_ms"] == 800
    assert row["lead"] == {} and "ANTHROPIC_API_KEY" in row["lead_note"]          # no AI key: the call is still saved

    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    monkeypatch.setattr(ai, "fill", lambda form, system, text, **kw: {"need": "buy", "name": "Omar", "phone": "0501234567", "car": "Tesla Model 3", "budget": "120,000",
                                                                         "follow_up": "WhatsApp", "score": "Hot", "percent": 140, "reason": "Ready to buy, budget fits.", "summary": "Wants the Model 3."})
    scored = lab.post("/lab/api/result", json={"provider": "ultravox", "seconds": 60, "reply_ms": None, "transcript": lines}).json()
    assert scored["lead"]["score"] == "Hot" and scored["lead"]["percent"] == 100 and scored["lead"]["follow_up"] == "WhatsApp"

    assert lab.post("/lab/api/rate", json={"id": scored["id"], "stars": 4}).status_code == 200
    assert lab.post("/lab/api/rate", json={"id": 1, "stars": 4}).status_code == 404
    assert lab.post("/lab/api/rate", json={"id": scored["id"], "stars": 9}).status_code == 422
    s = lab.get("/lab/api/state").json()
    ultra = next(p for p in s["providers"] if p["id"] == "ultravox")
    assert ultra["credit"] == 5 and ultra["used"]["calls"] == 2 and ultra["used"]["minutes"] == 3.0
    assert [r.get("rating") for r in s["results"]] == [None, 4]
    assert lab.delete(f"/lab/api/result/{row['id']}").status_code == 200
    assert len(lab.get("/lab/api/state").json()["results"]) == 1


def test_a_provider_error_never_shows_a_key(lab, monkeypatch):
    from app import lab_providers

    monkeypatch.setenv("ULTRAVOX_API_KEY", "ultravox-SECRET-0003-abcdefghij")

    def boom(*a, **k):
        raise lab_providers.ProviderError("The provider answered 401: bad key ultravox-SECRET-0003-abcdefghij.")

    monkeypatch.setattr(lab_providers, "_send", boom)
    r = lab.post("/lab/api/session/ultravox", json={"language": "en"})
    assert r.status_code == 502 and "SECRET" not in r.text and "401" in r.text


def test_the_words_of_a_call_can_only_be_heard_for_calls_the_lab_started(lab, monkeypatch):
    from starlette.websockets import WebSocketDisconnect

    monkeypatch.setenv("RETELL_API_KEY", "retell-SECRET-0002")
    with pytest.raises(WebSocketDisconnect):
        with lab.websocket_connect("/lab/ws/retell/someone-elses-call") as ws:
            ws.receive_text()


# ------------------------------------------------------------------ Check key: made-up provider answers, no network

@pytest.fixture()
def answers(lab, monkeypatch):
    """Set what each provider 'answers'; every request the server makes is kept in .asked."""
    from app import lab_checks

    table: dict[str, tuple] = {}
    asked: list[dict] = []

    def fake(url, headers, params=None):
        asked.append({"url": url, "headers": headers})
        for part, reply in table.items():
            if part in url:
                status, data = reply
                return status, data, json.dumps(data) if data is not None else "unauthorized"
        return 0, None, ""

    monkeypatch.setattr(lab_checks, "_ask", fake)
    for k, v in SECRET.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("VAPI_PUBLIC_KEY", "vapi-public-key")
    lab.table, lab.checks_asked = table, asked
    return lab


def state_of(lab, provider):
    r = lab.post(f"/lab/api/check/{provider}", json={})
    assert r.status_code == 200
    for secret in SECRET.values():
        assert secret not in r.text                     # the key never comes back
    return r.json()


def test_check_key_without_a_key_asks_nobody(lab):
    from app import lab_checks

    called = []
    lab_checks_ask = lab_checks._ask
    try:
        lab_checks._ask = lambda *a, **k: called.append(a) or (200, {}, "")
        out = lab.post("/lab/api/check/retell", json={}).json()
    finally:
        lab_checks._ask = lab_checks_ask
    assert out["state"] == "missing" and "RETELL_API_KEY=" in out["fix"] and called == []
    # once the key is added, the old "no key yet" answer is no longer shown on the card
    import os
    os.environ["RETELL_API_KEY"] = "retell-SECRET-0002"
    try:
        first = lab.get("/lab/api/state").json()["providers"][0]
        assert first["ready"] is True and first["check"] is None
    finally:
        os.environ["RETELL_API_KEY"] = ""
    assert lab.post("/lab/api/check/nobody", json={}).status_code == 404


def test_check_key_good_keys(answers):
    answers.table.update({
        "retellai.com/list-voices": (200, [{"voice_id": "v"}]),
        "ultravox.ai/api/accounts/me": (200, {"freeTimeRemaining": "1500s", "hasActiveSubscription": False}),
        "openai.com/v1/models": (200, {"data": [{"id": "gpt-realtime-2.1-mini"}, {"id": "gpt-4.1-mini"}]}),
        "elevenlabs.io/v1/user/subscription": (200, {"tier": "free", "character_count": 1000, "character_limit": 10000}),
        "elevenlabs.io/v1/convai/agents": (200, {"agents": []}),
        "vapi.ai/assistant": (200, []),
        "deepgram.com/v1/projects/p1/balances": (200, {"balances": [{"amount": 187.5, "units": "usd"}]}),
        "deepgram.com/v1/projects": (200, {"projects": [{"project_id": "p1"}]}),
    })
    for provider in ("retell", "ultravox", "openai", "elevenlabs", "vapi", "deepgram"):
        out = state_of(answers, provider)
        assert out["state"] == "ok" and out["title"] == "Key works.", (provider, out)
    assert "25 free minutes" in state_of(answers, "ultravox")["fix"]
    assert "9,000 credits left" in state_of(answers, "elevenlabs")["fix"]
    assert "$187.50" in state_of(answers, "deepgram")["fix"]
    # each key goes only to its own provider, in that provider's own header
    for a in answers.checks_asked:
        sent = json.dumps(a["headers"])
        owner = next(k for k, v in SECRET.items() if v in sent)
        assert {"RETELL": "retellai.com", "ULTRAVOX": "ultravox.ai", "OPENAI": "openai.com", "ELEVENLABS": "elevenlabs.io", "VAPI": "vapi.ai", "DEEPGRAM": "deepgram.com"}[owner.split("_")[0]] in a["url"]
    # only free, read-only requests: nothing that starts a call
    assert not any(word in a["url"] for a in answers.checks_asked for word in ("create", "/calls", "client_secrets", "token", "grant"))
    # the result is kept for the checklist, and "Check all keys" runs every provider
    s = answers.get("/lab/api/state").json()
    assert all(p["list"]["key"] and p["check"]["state"] == "ok" for p in s["providers"])
    assert set(answers.post("/lab/api/check", json={}).json()) == {"retell", "ultravox", "openai", "elevenlabs", "vapi", "deepgram"}


def test_check_key_wrong_or_expired(answers):
    answers.table.update({
        "retellai.com": (401, {"status": "error", "message": "Invalid API Key."}),
        "ultravox.ai": (403, {"detail": "Invalid API key"}),
        "openai.com": (401, {"error": {"message": "Incorrect API key provided", "code": "invalid_api_key"}}),
        "elevenlabs.io": (401, {"detail": {"status": "invalid_api_key", "code": "unauthorized", "message": "Invalid API key"}}),
        "vapi.ai": (401, None),                          # Vapi can answer in plain text, not JSON
        "deepgram.com": (401, {"category": "UNAUTHORIZED", "message": "Authentication failed."}),
    })
    for provider in ("retell", "ultravox", "openai", "elevenlabs", "vapi", "deepgram"):
        out = state_of(answers, provider)
        assert out["state"] == "wrong" and out["title"] == "Key wrong or expired." and "Create a new key" in out["fix"], (provider, out)
    assert answers.get("/lab/api/state").json()["providers"][0]["list"]["key"] is False


def test_check_key_no_credit(answers):
    answers.table.update({
        "retellai.com": (402, {"status": "error", "message": "Credit balance exhausted, please top up to continue."}),
        "ultravox.ai": (200, {"freeTimeRemaining": "0s", "hasActiveSubscription": False}),
        "openai.com": (429, {"error": {"type": "insufficient_quota", "code": "credit_balance_exhausted"}}),
        "elevenlabs.io/v1/user/subscription": (200, {"tier": "free", "character_count": 10000, "character_limit": 10000}),
        "vapi.ai": (402, {"message": "no credits"}),
        "deepgram.com/v1/projects/p1/balances": (200, {"balances": [{"amount": 0}]}),
        "deepgram.com/v1/projects": (200, {"projects": [{"project_id": "p1"}]}),
    })
    for provider in ("retell", "ultravox", "openai", "elevenlabs", "vapi", "deepgram"):
        out = state_of(answers, provider)
        assert out["state"] == "no_credit" and out["title"] == "No credit on the account." and out["fix"], (provider, out)
    assert "$10" in state_of(answers, "retell")["fix"] and "$5" in state_of(answers, "openai")["fix"]


def test_check_key_edge_cases(answers):
    # an Ultravox account on a paid plan is fine with no free minutes left
    answers.table["ultravox.ai"] = (200, {"freeTimeRemaining": "0s", "hasActiveSubscription": True})
    assert state_of(answers, "ultravox")["state"] == "ok"
    # OpenAI: a real key with limited rights is not called "wrong"; a busy limit is not called "no credit"
    answers.table["openai.com"] = (401, {"error": {"message": "You have insufficient permissions for this operation. Missing scopes: api.model.read"}})
    assert state_of(answers, "openai")["state"] == "unknown" and "restricted" in state_of(answers, "openai")["title"]
    answers.table["openai.com"] = (429, {"error": {"type": "rate_limit_exceeded", "code": "rate_limit_exceeded"}})
    assert state_of(answers, "openai")["state"] == "unknown"
    answers.table["openai.com"] = (200, {"data": [{"id": "gpt-4.1-mini"}]})
    out = state_of(answers, "openai")
    assert out["state"] == "unknown" and "voice model is not on this account" in out["title"]
    # ElevenLabs: a real key that may not use Agents
    answers.table.update({"elevenlabs.io/v1/user/subscription": (200, {"character_count": 1, "character_limit": 100}), "elevenlabs.io/v1/convai/agents": (403, {"detail": {"status": "insufficient_permissions"}})})
    assert "may not use Agents" in state_of(answers, "elevenlabs")["title"]
    # Deepgram: a key that may not read the balance still works
    answers.table.update({"deepgram.com/v1/projects/p1/balances": (403, {"err_code": "FORBIDDEN"}), "deepgram.com/v1/projects": (200, {"projects": [{"project_id": "p1"}]})})
    assert state_of(answers, "deepgram") == {"state": "ok", "title": "Key works.", "fix": ""}
    # a provider that does not answer says nothing about the key
    answers.table.clear()
    out = state_of(answers, "retell")
    assert out["state"] == "unknown" and out["title"] == "Could not check."


def test_check_key_vapi_needs_both_keys(answers, monkeypatch):
    answers.table["vapi.ai/assistant"] = (200, [])
    monkeypatch.setenv("VAPI_PUBLIC_KEY", "")
    out = state_of(answers, "vapi")
    assert out["state"] == "missing" and "VAPI_PUBLIC_KEY=" in out["fix"]
    monkeypatch.setenv("VAPI_PUBLIC_KEY", "vapi-public-key")
    monkeypatch.setenv("VAPI_API_KEY", "")
    out = state_of(answers, "vapi")
    assert out["state"] == "unknown" and "VAPI_API_KEY=" in out["fix"]          # a public key cannot be checked without a call


def test_setup_page_guide_and_checklist(lab):
    assert lab.get("/lab/setup").status_code == 200
    pdf = lab.get("/lab/setup/AI-Call-Agent-Setup-Guide.pdf")
    assert pdf.status_code == 200 and pdf.content[:5] == b"%PDF-"
    g = lab.get("/lab/api/guide").json()
    assert [p["id"] for p in g["providers"]] == ["retell", "ultravox", "openai", "elevenlabs", "vapi", "deepgram"]
    assert [p["optional"] for p in g["providers"]] == [False, False, False, False, True, True]
    for p in g["providers"]:
        assert p["signup"].startswith("https://") and p["steps"] and p["money"] and p["env"] and p["what"] and p["why"]
    assert "WhatsApp or email" in g["safety"]

    # the checklist: two lines are ticked by hand, the others come from the saved test calls
    assert lab.post("/lab/api/tick", json={"provider": "ultravox", "item": "interrupt", "done": True}).status_code == 200
    assert lab.post("/lab/api/tick", json={"provider": "ultravox", "item": "key", "done": True}).status_code == 404
    row = lab.post("/lab/api/result", json={"provider": "ultravox", "language": "ar", "seconds": 30, "transcript": []}).json()
    lab.post("/lab/api/rate", json={"id": row["id"], "stars": 5})
    mine = next(p for p in lab.get("/lab/api/state").json()["providers"] if p["id"] == "ultravox")["list"]
    assert mine == {"key": False, "english": False, "arabic": True, "interrupt": True, "rated": True, "cost": False}
