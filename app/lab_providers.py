"""The six voice AI providers of the test lab. Each one gets the same persona, opening line and rules (lab_prompt.py).

For every call the server makes a short-lived session with its secret key and hands the browser only that session.
Written from each provider's public documentation as read on 2026-12-16; the sources are in LAB_README.md.
"""

import hashlib
import json
import os
import threading

import httpx

from . import lab_prompt, lab_store

TIMEOUT = 30
LANGS = ("en", "ar")
_lock = threading.Lock()
retell_calls: set[str] = set()     # web calls this server started: only these may be listened to through the relay


class ProviderError(RuntimeError):
    pass


PROVIDERS = [      # in the order the client tests them; Vapi and Deepgram are optional
    {"id": "retell", "name": "Retell AI", "stack": "Retell voice engine with an OpenAI mini model", "keys": ["RETELL_API_KEY"]},
    {"id": "ultravox", "name": "Ultravox", "stack": "Ultravox speech-to-speech model with a built-in voice", "keys": ["ULTRAVOX_API_KEY"]},
    {"id": "openai", "name": "OpenAI Realtime", "stack": "OpenAI realtime mini model, speech in and speech out", "keys": ["OPENAI_API_KEY"]},
    {"id": "elevenlabs", "name": "ElevenLabs Agents", "stack": "ElevenLabs Conversational AI with a lite model and an ElevenLabs voice", "keys": ["ELEVENLABS_API_KEY"]},
    {"id": "vapi", "name": "Vapi", "stack": "Deepgram speech-to-text, OpenAI mini model, ElevenLabs voice", "keys": ["VAPI_PUBLIC_KEY"]},
    {"id": "deepgram", "name": "Deepgram Voice Agent", "stack": "Deepgram Nova speech-to-text, OpenAI mini model, Aura voice", "keys": ["DEEPGRAM_API_KEY"]},
]
IDS = {p["id"] for p in PROVIDERS}


def key(name: str) -> str:
    """A secret from .env (loaded into the environment by config.py). Only ever passed to the provider it belongs to."""
    return (os.environ.get(name) or "").strip()


def missing(provider: str) -> list[str]:
    return [k for p in PROVIDERS if p["id"] == provider for k in p["keys"] if not key(k)]


def opening(lang: str) -> str:
    return lab_prompt.OPENING_AR if lang == "ar" else lab_prompt.OPENING


def _send(method: str, url: str, headers: dict, body: dict | None = None, params: dict | None = None) -> dict | list:
    try:
        r = httpx.request(method, url, headers=headers, json=body, params=params, timeout=TIMEOUT)
    except httpx.HTTPError as e:
        raise ProviderError(f"The provider could not be reached ({type(e).__name__}).") from None
    if r.status_code >= 400:
        hint = " Check that the key in .env is right." if r.status_code in (401, 403) else ""
        raise ProviderError(f"The provider answered {r.status_code}: {r.text[:200]}.{hint}")
    try:
        return r.json() if r.content else {}
    except ValueError:
        raise ProviderError("The provider sent an answer that could not be read.") from None


def _fingerprint(*parts) -> str:  # noqa: ANN002
    return hashlib.sha256(json.dumps(parts, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


def eleven_voice() -> str:
    return str(lab_store.config().get("elevenlabs_voice_id") or "EXAVITQu4vr4xnSDxMaL")


# ------------------------------------------------------------------ 1. Vapi: the browser starts a one-off assistant with the public key

def vapi(lang: str, max_seconds: int) -> dict:
    opt = lambda name, default: lab_store.option("vapi", name, default)  # noqa: E731
    assistant = {
        "name": "Finance Car test lab",
        "transcriber": {"provider": "deepgram", "model": opt("stt", "nova-3"), "language": "ar" if lang == "ar" else "multi"},
        "model": {"provider": "openai", "model": opt("llm", "gpt-4.1-mini"), "temperature": 0.4,
                  "messages": [{"role": "system", "content": lab_prompt.prompt()}]},
        "voice": {"provider": "11labs", "voiceId": eleven_voice(), "model": opt("tts", "eleven_flash_v2_5")},
        "firstMessage": opening(lang),
        "firstMessageMode": "assistant-speaks-first",
        "maxDurationSeconds": max_seconds,
        "clientMessages": ["transcript", "speech-update", "user-interrupted"],
        # barge-in: the agent stops as soon as the caller's voice is heard
        "stopSpeakingPlan": {"numWords": 0, "voiceSeconds": 0.2, "backoffSeconds": 1},
        # end of turn: answer quickly after a finished sentence, wait longer when the caller is mid-sentence
        "startSpeakingPlan": {"waitSeconds": 0.4, "smartEndpointingPlan": {"provider": "vapi"},
                              "transcriptionEndpointingPlan": {"onPunctuationSeconds": 0.1, "onNoPunctuationSeconds": 1.5, "onNumberSeconds": 0.5}},
    }
    # The Vapi public key is made for the browser; the private key (VAPI_API_KEY) is not needed for a web call and never leaves the server.
    return {"public_key": key("VAPI_PUBLIC_KEY"), "assistant": assistant}


# ------------------------------------------------------------------ 2. Retell: an agent made once, a web call made per test

def _retell(method: str, path: str, body: dict | None = None):  # noqa: ANN202
    return _send(method, f"https://api.retellai.com{path}", {"Authorization": f"Bearer {key('RETELL_API_KEY')}"}, body)


def _retell_voice() -> dict:
    wanted = lab_store.option("retell", "voice_id")
    voices = _retell("GET", "/list-voices")
    voices = voices if isinstance(voices, list) else []
    if wanted:
        return next((v for v in voices if v.get("voice_id") == wanted), {"voice_id": wanted})

    def score(v: dict) -> int:
        return ((4 if (v.get("gender") or "").lower() == "female" else 0) + (3 if (v.get("provider") or "").lower() == "elevenlabs" else 0)
                + (1 if "american" in (v.get("accent") or "").lower() else 0))
    if not voices:
        raise ProviderError("Retell returned no voices.")
    return max(voices, key=score)


def retell_agent(max_seconds: int) -> str:
    """The lab's agent on Retell. Made again only when the prompt, the model or the call length changed."""
    model = lab_store.option("retell", "llm", "gpt-4.1-mini")
    mark = _fingerprint(lab_prompt.prompt(), model, max_seconds, lab_store.option("retell", "voice_id"))
    with _lock:
        made = lab_store.agent("retell")
        if made.get("mark") == mark and made.get("agent_id"):
            return made["agent_id"]
        voice = _retell_voice()
        llm = _retell("POST", "/create-retell-llm", {
            "start_speaker": "agent", "general_prompt": lab_prompt.prompt(), "begin_message": lab_prompt.OPENING,
            "model_config": {"type": "cascading", "primary": {"model": model}, "temperature": 0.4},
        })
        body = {
            "agent_name": "Finance Car test lab",
            "response_engine": {"type": "retell-llm", "llm_id": llm["llm_id"]},
            "voice_id": voice["voice_id"],
            "language": "en-US",
            "interruption_sensitivity": 1,       # barge-in: stop at once when the caller talks
            "responsiveness": 0.9,               # answer fast, without cutting people off
            "enable_backchannel": True,          # small "mm-hm" sounds while the caller talks
            "backchannel_frequency": 0.5,
            "max_call_duration_ms": max(60000, max_seconds * 1000),
            "end_call_after_silence_ms": 30000,
        }
        if (voice.get("provider") or "").lower() == "elevenlabs":
            body["voice_model"] = "eleven_flash_v2_5"    # the ElevenLabs model that also speaks Arabic
        agent = _retell("POST", "/create-agent", body)
        lab_store.set_agent("retell", {"mark": mark, "agent_id": agent["agent_id"], "llm_id": llm["llm_id"]})
        return agent["agent_id"]


def retell(lang: str, max_seconds: int) -> dict:
    call = _retell("POST", "/v3/create-web-call", {
        "agent_id": retell_agent(max_seconds),
        "metadata": {"source": "finance-car-test-lab"},
        "agent_override": {"agent": {"language": "ar-SA" if lang == "ar" else "en-US"}, "retell_llm": {"begin_message": opening(lang)}},
    })
    retell_calls.add(call["call_id"])
    if len(retell_calls) > 500:
        retell_calls.clear()
        retell_calls.add(call["call_id"])
    return {"call_id": call["call_id"], "access_token": call["access_token"], "transport": call.get("transport"), "ice_servers": call.get("ice_servers"),
            "words": f"/lab/ws/retell/{call['call_id']}"}


# ------------------------------------------------------------------ 3. Ultravox: one call made per test, joined with its join address

_ultravox_voices: dict[str, str] = {}


def _ultravox_voice(lang: str) -> str:
    """A voice the account may use. The free plan includes only Inworld voices, so one of those is picked: female, in the call's language.
    Empty when none was found: the call then uses Ultravox's own default voice."""
    wanted = lab_store.option("ultravox", "voice_arabic" if lang == "ar" else "voice")
    if wanted:
        return wanted
    if lang not in _ultravox_voices:
        rows: list[dict] = []
        try:
            url, params = "https://api.ultravox.ai/api/voices", {"primaryLanguage": lang}
            for _ in range(4):      # the list comes in pages
                found = _send("GET", url, {"X-API-Key": key("ULTRAVOX_API_KEY")}, params=params)
                rows += [v for v in (found.get("results", []) if isinstance(found, dict) else found) if isinstance(v, dict) and v.get("voiceId")]
                url, params = (found.get("next") if isinstance(found, dict) else None), None
                if not url:
                    break
        except ProviderError:
            rows = []
        text = lambda v: json.dumps(v).lower()  # noqa: E731
        rows = [v for v in rows if "inworld" in text(v)]
        rows.sort(key=lambda v: 0 if "female" in text(v) or "woman" in text(v) else 1 if "male" not in text(v) else 2)
        _ultravox_voices[lang] = rows[0]["voiceId"] if rows else ""
    return _ultravox_voices[lang]


def ultravox(lang: str, max_seconds: int) -> dict:
    body = {
        "systemPrompt": lab_prompt.prompt(),
        "model": lab_store.option("ultravox", "model", "ultravox-v0.7"),
        "languageHint": lang,
        "temperature": 0.4,
        "maxDuration": f"{max_seconds}s",
        "firstSpeakerSettings": {"agent": {"text": opening(lang)}},
        # end of turn after about 0.4 s of silence; the caller's voice interrupts the agent after 0.09 s
        "vadSettings": {"turnEndpointDelay": "0.416s", "minimumInterruptionDuration": "0.09s"},
    }
    voice = _ultravox_voice(lang)
    headers = {"X-API-Key": key("ULTRAVOX_API_KEY")}
    try:
        call = _send("POST", "https://api.ultravox.ai/api/calls", headers, {**body, **({"voice": voice} if voice else {})})
    except ProviderError as e:
        if not voice or "voice" not in str(e).lower():
            raise
        _ultravox_voices[lang] = ""      # this voice is not in the account's plan: use Ultravox's default voice
        call = _send("POST", "https://api.ultravox.ai/api/calls", headers, body)
    return {"join_url": call["joinUrl"]}


# ------------------------------------------------------------------ 4. ElevenLabs Agents: an agent made once, a WebRTC token per test

def _eleven(method: str, path: str, body: dict | None = None, params: dict | None = None):  # noqa: ANN202
    return _send(method, f"https://api.elevenlabs.io/v1/convai{path}", {"xi-api-key": key("ELEVENLABS_API_KEY")}, body, params)


def eleven_agent(lang: str, max_seconds: int) -> str:
    """One agent per language, made once. ElevenLabs wants the v2 voice model for English agents and the v2.5 one for every other language."""
    llm, voice = lab_store.option("elevenlabs", "llm", "gemini-3.5-flash-lite"), eleven_voice()
    tts = lab_store.option("elevenlabs", "tts_english", "eleven_flash_v2") if lang == "en" else lab_store.option("elevenlabs", "tts", "eleven_flash_v2_5")
    slot = "elevenlabs" if lang == "en" else f"elevenlabs_{lang}"
    mark = _fingerprint(lab_prompt.prompt(), llm, tts, voice, max_seconds, lang)

    def make(model: str) -> dict:
        return _eleven("POST", "/agents/create", {
            "name": f"Finance Car test lab ({lang})",
            "conversation_config": {
                "agent": {"first_message": opening(lang), "language": lang,
                          "prompt": {"prompt": lab_prompt.prompt(), "llm": llm, "temperature": 0.4}},
                "tts": {"voice_id": voice, "model_id": model},
                "turn": {"turn_timeout": 7, "turn_eagerness": "normal"},
                # "interruption" must be on for barge-in to work
                "conversation": {"max_duration_seconds": max(60, max_seconds),
                                 "client_events": ["audio", "interruption", "user_transcript", "agent_response", "agent_response_correction"]},
            },
            "platform_settings": {
                "auth": {"enable_auth": True},      # a call needs a token made by this server
                "overrides": {"conversation_config_override": {"agent": {"first_message": True, "language": True}}},
            },
        })

    with _lock:
        made = lab_store.agent(slot)
        if made.get("mark") == mark and made.get("agent_id"):
            return made["agent_id"]
        try:
            agent = make(tts)
        except ProviderError as e:
            if "turbo or flash" not in str(e).lower():
                raise
            # the provider names the voice model family this language must use: take the other one
            agent = make("eleven_flash_v2" if tts.endswith("_5") else "eleven_flash_v2_5")
        lab_store.set_agent(slot, {"mark": mark, "agent_id": agent["agent_id"]})
        return agent["agent_id"]


def elevenlabs(lang: str, max_seconds: int) -> dict:
    token = _eleven("GET", "/conversation/token", params={"agent_id": eleven_agent(lang, max_seconds)})
    return {"token": token["token"], "language": lang, "first_message": opening(lang)}


# ------------------------------------------------------------------ 5. Deepgram Voice Agent: the socket runs through this server, so no key reaches the browser

DEEPGRAM_URL = "wss://agent.deepgram.com/v1/agent/converse"


def deepgram_settings(lang: str) -> tuple[dict, str]:
    """The Settings message for one call, and a note for the tester when Arabic speech is not possible."""
    opt = lambda name, default: lab_store.option("deepgram", name, default)  # noqa: E731
    speak, note = {"provider": {"type": "deepgram", "model": opt("voice", "aura-2-thalia-en")}}, ""
    if lang == "ar":
        if key("ELEVENLABS_API_KEY"):
            # Deepgram has no Arabic voice: Arabic calls are spoken by an ElevenLabs voice. Its key is sent server to server only.
            speak = {"provider": {"type": "eleven_labs", "model_id": "eleven_flash_v2_5", "language_code": "ar"},
                     "endpoint": {"url": f"wss://api.elevenlabs.io/v1/text-to-speech/{eleven_voice()}/multi-stream-input", "headers": {"xi-api-key": key("ELEVENLABS_API_KEY")}}}
        else:
            note = "Deepgram has no Arabic voice. Add ELEVENLABS_API_KEY to .env and Arabic calls will use an ElevenLabs voice. This call speaks with the English voice."
    return {
        "type": "Settings",
        "audio": {"input": {"encoding": "linear16", "sample_rate": 16000}, "output": {"encoding": "linear16", "sample_rate": 24000, "container": "none"}},
        "agent": {
            "listen": {"provider": {"type": "deepgram", "model": opt("stt", "nova-3"), "language": "multi", "smart_format": True}},
            "think": {"provider": {"type": "open_ai", "model": opt("llm", "gpt-4.1-mini"), "temperature": 0.4}, "prompt": lab_prompt.prompt()},
            "speak": speak,
            "greeting": opening(lang),
        },
    }, note


def deepgram(lang: str, max_seconds: int) -> dict:
    return {"socket": f"/lab/ws/deepgram?lang={lang}", "input_rate": 16000, "output_rate": 24000}


# ------------------------------------------------------------------ 6. OpenAI Realtime: a client secret that lives one minute, then WebRTC from the browser

def openai(lang: str, max_seconds: int) -> dict:
    opt = lambda name, default: lab_store.option("openai", name, default)  # noqa: E731
    transcription = {"model": opt("transcribe", "gpt-4o-mini-transcribe")}
    if lang == "ar":
        transcription["language"] = "ar"
    made = _send("POST", "https://api.openai.com/v1/realtime/client_secrets", {"Authorization": f"Bearer {key('OPENAI_API_KEY')}"}, {
        "expires_after": {"anchor": "created_at", "seconds": 60},
        "session": {
            "type": "realtime", "model": opt("model", "gpt-realtime-2.1-mini"), "instructions": lab_prompt.prompt(), "max_output_tokens": 1024,
            "audio": {
                # semantic turn detection waits for the caller to finish a thought; the caller's voice interrupts the agent
                "input": {"transcription": transcription,
                          "turn_detection": {"type": "semantic_vad", "eagerness": "auto", "create_response": True, "interrupt_response": True}},
                "output": {"voice": opt("voice", "marin")},
            },
        },
    })
    return {"client_secret": made["value"], "url": "https://api.openai.com/v1/realtime/calls", "opening": opening(lang)}


STARTERS = {"vapi": vapi, "retell": retell, "ultravox": ultravox, "elevenlabs": elevenlabs, "deepgram": deepgram, "openai": openai}


def start(provider: str, max_seconds: int, lang: str = "en") -> dict:
    return STARTERS[provider](lang if lang in LANGS else "en", max_seconds)
