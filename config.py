"""Central configuration for the TranscribeMe Flask app.

All secrets are read from environment variables. Copy `.env.example` to `.env`
(or set real environment variables) before running in production.
"""
import os

from dotenv import load_dotenv

BASE_DIR = os.path.abspath(os.path.dirname(__file__))

# Load variables from a local .env file (if present) into the environment,
# so everything below can read them via os.environ. Real environment variables
# always win over .env values.
load_dotenv(os.path.join(BASE_DIR, ".env"))


def _bool(name, default="false"):
    return os.environ.get(name, default).strip().lower() in {"1", "true", "yes", "on"}


# --- Storage --------------------------------------------------------------
UPLOAD_DIR = os.path.join(BASE_DIR, "storage", "uploads")
TRANSCRIPT_DIR = os.path.join(BASE_DIR, "storage", "transcripts")

# Files (uploads + transcripts) are retained this many days, then auto-deleted.
RETENTION_DAYS = 7

# --- Database -------------------------------------------------------------
# SQLite by default (zero-cost). SQLAlchemy ORM parameterises every query,
# which is our primary defence against SQL injection.
SQLALCHEMY_DATABASE_URI = os.environ.get(
    "DATABASE_URL", "sqlite:///" + os.path.join(BASE_DIR, "storage", "transcribeme.db")
)
SQLALCHEMY_TRACK_MODIFICATIONS = False

# --- Uploads --------------------------------------------------------------
MAX_CONTENT_LENGTH = 500 * 1024 * 1024  # 500 MB

ALLOWED_EXTENSIONS = {
    "mp3", "wav", "m4a", "flac", "ogg", "oga",
    "aac", "wma", "opus", "webm", "mp4",
}

# --- Transcription (faster-whisper) --------------------------------------
WHISPER_MODEL = os.environ.get("WHISPER_MODEL", "base")
WHISPER_DEVICE = os.environ.get("WHISPER_DEVICE", "cpu")
WHISPER_COMPUTE_TYPE = os.environ.get("WHISPER_COMPUTE_TYPE", "int8")

# --- Subscription / quotas ------------------------------------------------
# Free tier: 15 minutes of transcription per calendar month, then reset.
FREE_MONTHLY_SECONDS = int(os.environ.get("FREE_MONTHLY_SECONDS", 15 * 60))

PRO_PRICE_DISPLAY = os.environ.get("PRO_PRICE_DISPLAY", "$19.99")
PRO_CURRENCY = os.environ.get("PRO_CURRENCY", "USD")
# Price in the smallest currency unit (cents/pesewa). Paystack uses minor units;
# Flutterwave uses major units, and its provider divides this by 100.
PRO_PRICE_MINOR = int(os.environ.get("PRO_PRICE_MINOR", 1999))


def pro_price_major():
    """Price as a major-unit float, e.g. 1999 -> 19.99 (for Flutterwave)."""
    return round(PRO_PRICE_MINOR / 100.0, 2)


# --- Payment provider selection ------------------------------------------
# "flutterwave" (multi-currency / USD, worldwide) or "paystack" (GHS / local).
PAYMENT_PROVIDER = os.environ.get("PAYMENT_PROVIDER", "flutterwave").strip().lower()

# --- Ad gate (free tier) --------------------------------------------------
# Seconds a free user must watch the placeholder advert before transcribing.
AD_DURATION_SECONDS = int(os.environ.get("AD_DURATION_SECONDS", 10))
# Lifetime of the single-use ad-completion token.
AD_TOKEN_TTL_SECONDS = int(os.environ.get("AD_TOKEN_TTL_SECONDS", 600))

# --- Google OAuth ---------------------------------------------------------
GOOGLE_CLIENT_ID = os.environ.get("GOOGLE_CLIENT_ID", "")
GOOGLE_CLIENT_SECRET = os.environ.get("GOOGLE_CLIENT_SECRET", "")
GOOGLE_DISCOVERY_URL = "https://accounts.google.com/.well-known/openid-configuration"

# --- Paystack (local GHS / Mobile Money) ---------------------------------
PAYSTACK_SECRET_KEY = os.environ.get("PAYSTACK_SECRET_KEY", "")
PAYSTACK_PUBLIC_KEY = os.environ.get("PAYSTACK_PUBLIC_KEY", "")
# A monthly Plan created in the Paystack dashboard (its plan code, e.g. PLN_xxx).
PAYSTACK_PLAN_CODE = os.environ.get("PAYSTACK_PLAN_CODE", "")
PAYSTACK_API_BASE = "https://api.paystack.co"

# --- Flutterwave (multi-currency / USD, worldwide) -----------------------
FLW_SECRET_KEY = os.environ.get("FLW_SECRET_KEY", "")
FLW_PUBLIC_KEY = os.environ.get("FLW_PUBLIC_KEY", "")
# The secret hash you set in the Flutterwave dashboard for webhook verification.
FLW_SECRET_HASH = os.environ.get("FLW_SECRET_HASH", "")
# A monthly Payment Plan created in the Flutterwave dashboard (its numeric ID).
FLW_PLAN_ID = os.environ.get("FLW_PLAN_ID", "")
FLW_API_BASE = "https://api.flutterwave.com/v3"

# --- Flask / security -----------------------------------------------------
SECRET_KEY = os.environ.get("SECRET_KEY", "dev-only-change-me")

# Public base URL, used to build OAuth & payment callbacks.
BASE_URL = os.environ.get("BASE_URL", "http://127.0.0.1:5000")

# Session cookie hardening. SECURE should be True in production (HTTPS).
SESSION_COOKIE_SECURE = _bool("SESSION_COOKIE_SECURE", "false")
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
PERMANENT_SESSION_LIFETIME = 60 * 60 * 24 * 7  # 7 days

# Enable HSTS + force-HTTPS behaviours when deployed behind TLS.
PRODUCTION = _bool("PRODUCTION", "false")

# Rate-limit backend. In-memory for dev; set REDIS URL in production.
RATELIMIT_STORAGE_URI = os.environ.get("RATELIMIT_STORAGE_URI", "memory://")

# Comma-separated admin emails get the admin role on first login.
ADMIN_EMAILS = {
    e.strip().lower()
    for e in os.environ.get("ADMIN_EMAILS", "").split(",")
    if e.strip()
}
