"""Keys the admin can add on the Settings page, instead of editing .env on the server.

They are kept encrypted in the database and put into the running app. The page can set, change or take away a key; it can never read one back.
"""

import os

from dotenv import dotenv_values
from sqlalchemy.orm import Session

from . import crm
from .config import ROOT
from .security import seal, unseal

# name -> (group, label, hint)
EDITABLE = {
    "TOMTOM_API_KEY": ("Lead finder", "TomTom API key", "From developer.tomtom.com (free plan)"),
    "GEOAPIFY_API_KEY": ("Lead finder", "Geoapify API key", "From myprojects.geoapify.com (free plan)"),
    "WA_PHONE_NUMBER_ID": ("WhatsApp", "WhatsApp phone number ID", "Meta app > WhatsApp > API setup"),
    "WA_TOKEN": ("WhatsApp", "WhatsApp access token", "Meta app > WhatsApp > API setup"),
    "WA_APP_SECRET": ("WhatsApp", "Meta app secret", "Meta app > Settings > Basic"),
    "WA_VERIFY_TOKEN": ("WhatsApp", "Webhook verify token", "Any words you choose; type the same in Meta's webhook form"),
    "TEAM_WHATSAPP": ("Alerts", "Team WhatsApp number", "Hot leads and the daily report go here, e.g. 971501234567"),
    "OWNER_EMAIL": ("Alerts", "Owner email for the daily report", "e.g. owner@company.ae"),
}


def stored(db: Session) -> dict:
    raw = crm.stored(db, "keys")
    return unseal(raw) if raw else {}


def load(db: Session) -> None:
    """At start: put the saved keys into the running app."""
    for name, value in stored(db).items():
        if name in EDITABLE and value:
            os.environ[name] = value


def save(db: Session, name: str, value: str) -> None:
    """Set a key, or take it away with an empty value (then the one in .env, if any, is used again)."""
    if name not in EDITABLE:
        raise ValueError("That key cannot be set here.")
    value = value.strip()
    if len(value) > 600 or "\n" in value or "\r" in value:
        raise ValueError("That does not look like a key.")
    keys = stored(db)
    if value:
        keys[name] = value
        os.environ[name] = value
    else:
        keys.pop(name, None)
        os.environ[name] = (dotenv_values(ROOT / ".env").get(name) or "").strip()
    crm.store(db, "keys", seal(keys))


def listing(db: Session) -> list[dict]:
    """For the page: which keys are set. Never a value."""
    mine = stored(db)
    return [{"name": name, "group": group, "label": label, "hint": hint, "set": bool((os.environ.get(name) or "").strip()), "here": name in mine}
            for name, (group, label, hint) in EDITABLE.items()]
