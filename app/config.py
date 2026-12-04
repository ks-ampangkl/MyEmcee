"""Configuration, environment loading, and Supabase clients."""

import os

from dotenv import load_dotenv
from supabase import Client, create_client

load_dotenv()


def _clean(value: str | None) -> str:
    if not value:
        return ""
    return value.strip().strip('"').strip("'")


SUPABASE_URL = _clean(os.getenv("SUPABASE_URL"))
SUPABASE_ANON_KEY = _clean(os.getenv("SUPABASE_ANON_KEY"))
SUPABASE_SERVICE_ROLE_KEY = _clean(os.getenv("SUPABASE_SERVICE_ROLE_KEY"))
ILMU_API_KEY = _clean(os.getenv("ILMU_API_KEY"))
ILMU_BASE_URL = _clean(os.getenv("ILMU_BASE_URL")) or "https://api.ilmu.ai/v1"

ILMU_TEXT_MODEL = "ilmu-v3.1"
ILMU_ASR_MODEL = "ilmu-asr-v4.2"


def config_error() -> str | None:
    """Return a human-readable message if required secrets are missing."""
    if not SUPABASE_URL or "xxxx" in SUPABASE_URL:
        return "SUPABASE_URL is not configured in .env"
    if not SUPABASE_SERVICE_ROLE_KEY or "your-" in SUPABASE_SERVICE_ROLE_KEY:
        return "SUPABASE_SERVICE_ROLE_KEY is not configured in .env"
    if not ILMU_API_KEY or "your-" in ILMU_API_KEY:
        return "ILMU_API_KEY is not configured in .env"
    return None


def service_client() -> Client:
    return create_client(SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY)
