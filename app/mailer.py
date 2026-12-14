"""The client's own email account: connected by Gmail sign-in, Outlook sign-in, or SMTP with an app password.

What they connect is kept encrypted in the database and never sent back to the browser. Emails go out from their address,
and their inbox is checked for replies so the follow-ups stop.
"""

import base64
import imaplib
import logging
import secrets
import smtplib
import ssl
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import formataddr
from urllib.parse import urlencode

import httpx
from sqlalchemy.orm import Session

from . import crm
from . import stock as K
from .config import settings
from .security import seal, unseal

log = logging.getLogger("mailer")
GOOGLE = {"auth": "https://accounts.google.com/o/oauth2/v2/auth", "token": "https://oauth2.googleapis.com/token",
          "scope": "openid email https://www.googleapis.com/auth/gmail.send https://www.googleapis.com/auth/gmail.readonly"}
MICROSOFT = {"auth": "https://login.microsoftonline.com/common/oauth2/v2.0/authorize", "token": "https://login.microsoftonline.com/common/oauth2/v2.0/token",
             "scope": "offline_access User.Read Mail.Send Mail.Read"}
NAMES = {"gmail": "Gmail", "outlook": "Outlook", "smtp": "Email account"}


def account(db: Session) -> dict:
    return unseal(crm.stored(db, "mail")) if crm.stored(db, "mail") else {}


def status(db: Session) -> dict:
    """What the Settings page may show: which kind and which address. Never a password or a token."""
    a = account(db)
    return {"connected": bool(a), "kind": NAMES.get(a.get("kind", ""), ""), "address": a.get("email", "")}


def disconnect(db: Session) -> None:
    crm.store(db, "mail", "")


def app_ready(kind: str) -> bool:
    s = settings()
    return bool(s.google_client_id and s.google_client_secret) if kind == "gmail" else bool(s.ms_client_id and s.ms_client_secret)


def _app(kind: str) -> tuple[dict, str, str]:
    s = settings()
    return (GOOGLE, s.google_client_id, s.google_client_secret) if kind == "gmail" else (MICROSOFT, s.ms_client_id, s.ms_client_secret)


def _back(kind: str) -> str:
    return f"{settings().public_base_url}/oauth/{kind}/callback"


# ------------------------------------------------------------------ sign-in with Gmail or Outlook

def signin_url(db: Session, kind: str) -> str:
    app, client_id, _ = _app(kind)
    state = secrets.token_urlsafe(24)
    crm.store(db, "oauth_state", f"{kind}:{state}")
    q = {"client_id": client_id, "redirect_uri": _back(kind), "response_type": "code", "scope": app["scope"], "state": state}
    q.update({"access_type": "offline", "prompt": "consent"} if kind == "gmail" else {"response_mode": "query"})
    return f"{app['auth']}?{urlencode(q)}"


def finish_signin(db: Session, kind: str, code: str, state: str, http=httpx) -> str:  # noqa: ANN001
    """Swap the code for a lasting token and remember the address. Returns the address."""
    if not state or crm.stored(db, "oauth_state") != f"{kind}:{state}":
        raise ValueError("This sign-in was not started here. Please try again.")
    crm.store(db, "oauth_state", "")
    app, client_id, secret = _app(kind)
    r = http.post(app["token"], timeout=20, data={"client_id": client_id, "client_secret": secret, "code": code, "grant_type": "authorization_code", "redirect_uri": _back(kind)})
    tokens = r.json() if r.status_code < 400 else {}
    if not tokens.get("refresh_token") or not tokens.get("access_token"):
        raise ValueError("The sign-in did not give permission to send email. Please try again and allow it.")
    head = {"Authorization": f"Bearer {tokens['access_token']}"}
    if kind == "gmail":
        email = http.get("https://gmail.googleapis.com/gmail/v1/users/me/profile", headers=head, timeout=20).json().get("emailAddress", "")
    else:
        me = http.get("https://graph.microsoft.com/v1.0/me", headers=head, timeout=20).json()
        email = me.get("mail") or me.get("userPrincipalName") or ""
    if "@" not in email:
        raise ValueError("We could not read the email address of that account.")
    crm.store(db, "mail", seal({"kind": kind, "email": email, "refresh": tokens["refresh_token"]}))
    return email


def _access(a: dict, http=httpx) -> str:  # noqa: ANN001
    app, client_id, secret = _app(a["kind"])
    r = http.post(app["token"], timeout=20, data={"client_id": client_id, "client_secret": secret, "refresh_token": a["refresh"], "grant_type": "refresh_token"})
    token = (r.json() if r.status_code < 400 else {}).get("access_token")
    if not token:
        raise RuntimeError(f"{NAMES[a['kind']]} did not accept the saved sign-in. Connect the email again in Settings.")
    return token


# ------------------------------------------------------------------ SMTP with an app password

def connect_smtp(db: Session, host: str, port: int, user: str, password: str, imap_host: str = "", login=None) -> str:  # noqa: ANN001
    """Check the login works (nothing is sent), then keep it."""
    host, user = host.strip().lower(), user.strip()
    if not host or "@" not in user or not password:
        raise ValueError("Fill in the server, your email address and the app password.")
    a = {"kind": "smtp", "email": user, "host": host, "port": port if port in {465, 587} else 465, "password": password,
         "imap": imap_host.strip().lower() or (host.replace("smtp.", "imap.", 1) if host.startswith("smtp.") else "")}
    try:
        (login or _smtp)(a).quit()
    except Exception as exc:  # noqa: BLE001
        raise ValueError("The email server did not accept that login. Check the server, the address and the app password.") from exc
    crm.store(db, "mail", seal(a))
    return user


def _smtp(a: dict) -> smtplib.SMTP:
    ctx = ssl.create_default_context()
    if a["port"] == 587:
        smtp = smtplib.SMTP(a["host"], 587, timeout=30)
        smtp.starttls(context=ctx)
    else:
        smtp = smtplib.SMTP_SSL(a["host"], a["port"], context=ctx, timeout=30)
    smtp.login(a["email"], a["password"])
    return smtp


# ------------------------------------------------------------------ sending

def send(db: Session, to: str, subject: str, body_html: str, body_text: str, unsubscribe: str = "") -> None:
    a = account(db)
    if not a:
        raise RuntimeError("No email account is connected.")
    if a["kind"] == "outlook":
        r = httpx.post("https://graph.microsoft.com/v1.0/me/sendMail", timeout=30, headers={"Authorization": f"Bearer {_access(a)}"},
                       json={"message": {"subject": subject, "body": {"contentType": "HTML", "content": body_html}, "toRecipients": [{"emailAddress": {"address": to}}]},
                             "saveToSentItems": True})
        if r.status_code >= 400:
            raise RuntimeError(f"Outlook did not send the email (error {r.status_code}).")
        return
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = formataddr((K.NAME, a["email"])), to, subject
    if unsubscribe:
        msg["List-Unsubscribe"], msg["List-Unsubscribe-Post"] = f"<{unsubscribe}>", "List-Unsubscribe=One-Click"
    msg.set_content(body_text)
    msg.add_alternative(body_html, subtype="html")
    if a["kind"] == "gmail":
        r = httpx.post("https://gmail.googleapis.com/gmail/v1/users/me/messages/send", timeout=30, headers={"Authorization": f"Bearer {_access(a)}"},
                       json={"raw": base64.urlsafe_b64encode(msg.as_bytes()).decode()})
        if r.status_code >= 400:
            raise RuntimeError(f"Gmail did not send the email (error {r.status_code}).")
        return
    with _smtp(a) as smtp:
        smtp.send_message(msg)


# ------------------------------------------------------------------ did they reply?

def reply_from(db: Session, address: str, since: datetime) -> str | None:
    """The start of a reply from this address since we wrote, or None. Never raises: a failed check just means "not yet"."""
    a = account(db)
    if not a or "@" not in address:
        return None
    try:
        if a["kind"] == "gmail":
            head = {"Authorization": f"Bearer {_access(a)}"}
            r = httpx.get("https://gmail.googleapis.com/gmail/v1/users/me/messages", headers=head, timeout=20,
                          params={"q": f"from:{address} after:{int(since.timestamp())}", "maxResults": 1}).json()
            if not r.get("messages"):
                return None
            m = httpx.get(f"https://gmail.googleapis.com/gmail/v1/users/me/messages/{r['messages'][0]['id']}", headers=head, timeout=20, params={"format": "metadata"}).json()
            return str(m.get("snippet") or "Replied")[:400]
        if a["kind"] == "outlook":
            r = httpx.get("https://graph.microsoft.com/v1.0/me/mailFolders/inbox/messages", headers={"Authorization": f"Bearer {_access(a)}"}, timeout=20, params={
                "$filter": f"from/emailAddress/address eq '{address.replace(chr(39), '')}' and receivedDateTime ge {since.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}",
                "$top": 1, "$select": "bodyPreview"}).json()
            return str(r["value"][0].get("bodyPreview") or "Replied")[:400] if r.get("value") else None
        if not a.get("imap"):
            return None
        with imaplib.IMAP4_SSL(a["imap"], 993, timeout=20) as box:
            box.login(a["email"], a["password"])
            box.select("INBOX", readonly=True)
            _, found = box.search(None, "FROM", f'"{address}"', "SINCE", (since - timedelta(days=1)).strftime("%d-%b-%Y"))
            return "Replied by email" if found and found[0].split() else None
    except Exception:  # noqa: BLE001
        log.info("reply check failed for one address")
        return None
