"""The voice platform: checking that a request really came from it, and its REST calls."""

import hashlib
import hmac
import re
import time

import httpx

API = "https://api.retellai.com"
FRESH_MS = 5 * 60 * 1000


def sign(body: str, api_key: str, at_ms: int | None = None) -> str:
    """The X-Retell-Signature header for a body: v=<ms>,d=<hmac sha256 of body + ms>."""
    at_ms = at_ms or int(time.time() * 1000)
    digest = hmac.new(api_key.encode(), f"{body}{at_ms}".encode(), hashlib.sha256).hexdigest()
    return f"v={at_ms},d={digest}"


def verified(body: str, api_key: str, signature: str | None) -> bool:
    """True only for the exact body the platform signed with our key in the last five minutes."""
    if not api_key or not signature:
        return False
    m = re.fullmatch(r"v=(\d+),d=([0-9a-f]+)", signature.strip())
    if not m or abs(int(time.time() * 1000) - int(m.group(1))) > FRESH_MS:
        return False
    return hmac.compare_digest(sign(body, api_key, int(m.group(1))), signature.strip())


class Platform:
    def __init__(self, api_key: str):
        self.http = httpx.Client(base_url=API, headers={"Authorization": f"Bearer {api_key}"}, timeout=30)

    def _send(self, method: str, path: str, body: dict | None = None):
        r = self.http.request(method, path, json=body)
        if r.status_code >= 400:
            raise RuntimeError(f"{method} {path} -> {r.status_code}: {r.text[:500]}")
        return r.json() if r.content else None

    def voices(self) -> list[dict]:
        return self._send("GET", "/list-voices") or []

    def save_llm(self, llm_id: str, body: dict) -> dict:
        return self._send("PATCH", f"/update-retell-llm/{llm_id}", body) if llm_id else self._send("POST", "/create-retell-llm", body)

    def save_agent(self, agent_id: str, body: dict) -> dict:
        return self._send("PATCH", f"/update-agent/{agent_id}", body) if agent_id else self._send("POST", "/create-agent", body)

    def phone_call(self, body: dict) -> dict:
        return self._send("POST", "/v2/create-phone-call", body)

    def phone_number(self, number: str, body: dict) -> dict:
        return self._send("PATCH", f"/update-phone-number/{number}", body)
