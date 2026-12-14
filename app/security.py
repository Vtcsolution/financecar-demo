"""The demo login (a signed cookie) and the encryption of what the client connects (their email account)."""

import base64
import hashlib
import hmac
import json
import time

from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException, Request

from .config import settings

COOKIE = "fc_session"
DAYS = 30


def _key() -> bytes:
    return (settings().secret_key or "local-only-key").encode()


def _sign(text: str) -> str:
    return hmac.new(_key(), text.encode(), hashlib.sha256).hexdigest()


def password_ok(email: str, password: str) -> bool:
    s = settings()
    if not s.demo_password:
        return False
    return hmac.compare_digest(email.strip().lower().encode(), s.demo_email.encode()) and hmac.compare_digest(password.encode(), s.demo_password.encode())


def new_cookie() -> str:
    until = int(time.time()) + DAYS * 86400
    return f"{until}.{_sign(f'login|{until}|{settings().demo_password}')}"


def logged_in(request: Request) -> bool:
    until, _, sig = (request.cookies.get(COOKIE) or "").partition(".")
    return until.isdigit() and int(until) > time.time() and hmac.compare_digest(sig, _sign(f"login|{until}|{settings().demo_password}"))


def need_login(request: Request) -> None:
    if not logged_in(request):
        raise HTTPException(status_code=401, detail="Please sign in.")


def _fernet() -> Fernet:
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(b"store|" + _key()).digest()))


def seal(data: dict) -> str:
    return _fernet().encrypt(json.dumps(data).encode()).decode()


def unseal(text: str) -> dict:
    try:
        return json.loads(_fernet().decrypt((text or "").encode()))
    except (InvalidToken, ValueError):
        return {}
