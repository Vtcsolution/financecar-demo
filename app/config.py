"""Settings, read from the environment (and from .env when it is there). Keys are never printed, logged or sent to the browser."""

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


def _get(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


def _int(name: str, default: int) -> int:
    value = _get(name)
    return int(value) if value.isdigit() else default


def _digits(name: str, default: str = "") -> str:
    return "".join(ch for ch in _get(name, default) if ch.isdigit())


@dataclass(frozen=True)
class Settings:
    database_url: str
    public_base_url: str
    secret_key: str                    # signs the login cookie and encrypts the stored email connection
    demo_email: str
    demo_password: str
    # AI: Claude only
    anthropic_api_key: str
    chat_model: str
    ai_replies_per_day: int
    # voice platform
    retell_api_key: str
    retell_public_key: str
    retell_model: str
    voice_phone_number: str            # the business number on the voice platform: the AI answers it and calls leads from it
    voice_calls_per_day: int
    # WhatsApp Cloud API
    wa_phone_number_id: str
    wa_token: str
    wa_app_secret: str
    wa_verify_token: str
    wa_api_version: str
    wa_followup_template: str          # approved template for messages after the 24 hour window (one value: first name)
    wa_template_lang: str
    team_whatsapp: str                 # hot leads and the daily report go to this number
    # map data for the lead finder, with our own daily stop below each free limit
    tomtom_api_key: str
    geoapify_api_key: str
    tomtom_per_day: int
    geoapify_per_day: int
    overpass_per_day: int
    # sign-in apps, so the client can connect Gmail or Outlook with one press
    google_client_id: str
    google_client_secret: str
    ms_client_id: str
    ms_client_secret: str
    owner_email: str                   # the daily report goes here
    report_hour: int                   # Dubai time
    greatodeal_whatsapp: str
    greatodeal_url: str


def settings() -> Settings:
    """Read fresh each time, so tests and the setup script see changes."""
    return Settings(
        database_url=_get("DATABASE_URL", f"sqlite:///{(ROOT / 'data' / 'demo.db').as_posix()}"),
        public_base_url=_get("PUBLIC_BASE_URL").rstrip("/"),
        secret_key=_get("SECRET_KEY"),
        demo_email=_get("DEMO_EMAIL", "demo@financecar.ae").lower(),
        demo_password=_get("DEMO_PASSWORD"),
        anthropic_api_key=_get("ANTHROPIC_API_KEY"),
        chat_model=_get("CHAT_MODEL", "claude-haiku-5-5"),
        ai_replies_per_day=_int("AI_REPLIES_PER_DAY", 3000),
        retell_api_key=_get("RETELL_API_KEY"),
        retell_public_key=_get("RETELL_PUBLIC_KEY"),
        retell_model=_get("RETELL_MODEL", "gpt-4.1"),
        voice_phone_number=_get("VOICE_PHONE_NUMBER").replace(" ", ""),
        voice_calls_per_day=_int("VOICE_CALLS_PER_DAY", 100),
        wa_phone_number_id=_get("WA_PHONE_NUMBER_ID"),
        wa_token=_get("WA_TOKEN"),
        wa_app_secret=_get("WA_APP_SECRET"),
        wa_verify_token=_get("WA_VERIFY_TOKEN"),
        wa_api_version=_get("WA_API_VERSION", "v21.0"),
        wa_followup_template=_get("WA_FOLLOWUP_TEMPLATE"),
        wa_template_lang=_get("WA_TEMPLATE_LANG", "en"),
        team_whatsapp=_digits("TEAM_WHATSAPP"),
        tomtom_api_key=_get("TOMTOM_API_KEY"),
        geoapify_api_key=_get("GEOAPIFY_API_KEY"),
        tomtom_per_day=_int("TOMTOM_PER_DAY", 2000),        # free plan: 2,500 requests a day
        geoapify_per_day=_int("GEOAPIFY_PER_DAY", 2500),    # free plan: 3,000 credits a day
        overpass_per_day=_int("OVERPASS_PER_DAY", 200),     # free public servers: keep it light
        google_client_id=_get("GOOGLE_CLIENT_ID"),
        google_client_secret=_get("GOOGLE_CLIENT_SECRET"),
        ms_client_id=_get("MS_CLIENT_ID"),
        ms_client_secret=_get("MS_CLIENT_SECRET"),
        owner_email=_get("OWNER_EMAIL"),
        report_hour=_int("REPORT_HOUR", 20),
        greatodeal_whatsapp=_digits("GREATODEAL_WHATSAPP", "923011060841"),
        greatodeal_url=_get("GREATODEAL_URL", "https://greatodeal.tech"),
    )
