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
        if url.endswith("/api/calls"):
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
    assert [p["id"] for p in s["providers"]] == ["vapi", "retell", "ultravox", "elevenlabs", "deepgram", "openai"]
    assert not any(p["ready"] for p in s["providers"])
    assert s["providers"][0]["missing"] == ["VAPI_PUBLIC_KEY"]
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
    assert len(by_url("/create-agent")) == 1 and len(by_url("/v3/create-web-call")) == 2 and len(by_url("/agents/create")) == 1
    agent = by_url("/create-agent")[0]["body"]
    assert agent["voice_id"] == "v-woman" and agent["interruption_sensitivity"] == 1 and agent["max_call_duration_ms"] == 300000
    assert by_url("/v3/create-web-call")[1]["body"]["agent_override"] == {"agent": {"language": "ar-SA"}, "retell_llm": {"begin_message": lab_prompt.OPENING_AR}}
    ultra = by_url("/api/calls")
    assert ultra[0]["body"]["maxDuration"] == "300s" and ultra[0]["body"]["firstSpeakerSettings"] == {"agent": {"text": lab_prompt.OPENING}}
    assert ultra[1]["body"]["languageHint"] == "ar"
    eleven = by_url("/agents/create")[0]["body"]
    assert "interruption" in eleven["conversation_config"]["conversation"]["client_events"]
    assert eleven["platform_settings"]["auth"] == {"enable_auth": True}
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
    for piece in ("Would you prefer we follow up on WhatsApp or by call?", "Never mention market rates", "A sales advisor will confirm that for you",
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
