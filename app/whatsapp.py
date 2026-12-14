"""WhatsApp Cloud API: reading what Meta sends us and sending text, photos and templates. Adapted from the Greatodeal CRM."""

import hashlib
import hmac
import logging
from datetime import timedelta

import httpx

from .config import settings

log = logging.getLogger("whatsapp")
WINDOW = timedelta(hours=24)   # free-form messages only within 24 hours of the customer's last message


def on() -> bool:
    s = settings()
    return bool(s.wa_phone_number_id and s.wa_token)


def signature_ok(raw: bytes, header: str | None) -> bool:
    secret = settings().wa_app_secret
    if not secret or not header or not header.startswith("sha256="):
        return False
    want = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return hmac.compare_digest(want, header.removeprefix("sha256="))


def incoming(payload: dict) -> list[dict]:
    """[{from, name, id, text}] from a webhook body, for our number only. Status updates are skipped."""
    out = []
    for entry in payload.get("entry") or []:
        for change in entry.get("changes") or []:
            v = change.get("value") or {}
            if str((v.get("metadata") or {}).get("phone_number_id") or "") != settings().wa_phone_number_id:
                continue
            names = {str(c.get("wa_id") or ""): ((c.get("profile") or {}).get("name") or "") for c in v.get("contacts") or []}
            for m in v.get("messages") or []:
                sender, kind = str(m.get("from") or ""), m.get("type") or ""
                if kind == "text":
                    text = (m.get("text") or {}).get("body") or ""
                elif kind == "button":
                    text = (m.get("button") or {}).get("text") or ""
                elif kind == "interactive":
                    i = m.get("interactive") or {}
                    text = ((i.get("button_reply") or i.get("list_reply") or {}).get("title")) or ""
                else:
                    text = f"[{kind or 'message'}]"
                if sender.isdigit():
                    out.append({"from": sender, "name": names.get(sender, ""), "id": str(m.get("id") or ""), "text": text.strip()})
    return out


def _post(body: dict) -> tuple[bool, str]:
    s = settings()
    if not on():
        return False, "WhatsApp is not connected."
    try:
        r = httpx.post(f"https://graph.facebook.com/{s.wa_api_version}/{s.wa_phone_number_id}/messages", timeout=20,
                       json={"messaging_product": "whatsapp", **body}, headers={"Authorization": f"Bearer {s.wa_token}"})
    except httpx.HTTPError as exc:
        return False, f"WhatsApp did not answer: {exc.__class__.__name__}"
    if r.status_code >= 400:
        try:
            why = (r.json().get("error") or {}).get("message") or f"error {r.status_code}"
        except ValueError:
            why = f"error {r.status_code}"
        log.warning("whatsapp send failed: %s", why[:200])
        return False, why[:200]
    return True, ""


def send_text(to: str, text: str) -> tuple[bool, str]:
    return _post({"to": to, "type": "text", "text": {"body": text[:4000], "preview_url": False}})


def send_image(to: str, link: str, caption: str) -> tuple[bool, str]:
    return _post({"to": to, "type": "image", "image": {"link": link, "caption": caption[:1000]}})


def send_template(to: str, name: str, params: list[str]) -> tuple[bool, str]:
    template = {"name": name, "language": {"code": settings().wa_template_lang}}
    if params:
        template["components"] = [{"type": "body", "parameters": [{"type": "text", "text": p} for p in params]}]
    return _post({"to": to, "type": "template", "template": template})
