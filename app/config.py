"""Runtime configuration. Everything sensitive comes from environment variables only.

Never write client secrets, passwords or tokens into source files.
"""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("DSP_DATA_DIR", BASE_DIR / "data"))
UPLOAD_DIR = DATA_DIR / "uploads"
DB_PATH = Path(os.environ.get("DSP_DB_PATH", DATA_DIR / "portal.db"))

BRAND = os.environ.get("BRAND_NAME", "Your Distribution Co.")
DEFAULT_LANGUAGE = os.environ.get("DSP_DEFAULT_LANGUAGE", "en")
PUBLIC_BASE_URL = os.environ.get("DSP_PUBLIC_BASE_URL", "http://127.0.0.1:8090")

# ---- Distribution partner connection ---------------------------------------
# Mode: "mock" (default, sample data) | "sandbox" | "production".
# Sandbox/production only activate when DIST_CLIENT_ID and DIST_CLIENT_SECRET are set.
DIST_MODE = os.environ.get("DIST_MODE", "mock").lower()
DIST_CLIENT_ID = os.environ.get("DIST_CLIENT_ID", "")
DIST_CLIENT_SECRET = os.environ.get("DIST_CLIENT_SECRET", "")
DIST_REDIRECT_URI = os.environ.get("DIST_REDIRECT_URI", PUBLIC_BASE_URL.rstrip("/") + "/auth/partner/callback")
# Partner endpoints live only in the server-side env file (.env, chmod 600) - never in source or UI.
DIST_API_BASE = os.environ.get("DIST_API_BASE", "")
# Path of the OAuth return address on this server (must match the redirect URI registered with the partner).
DIST_CALLBACK_PATH = os.environ.get("DIST_CALLBACK_PATH", "/auth/partner/callback")
DIST_AUTHORIZE_URL = os.environ.get("DIST_AUTHORIZE_URL", "")
DIST_TOKEN_URL = os.environ.get("DIST_TOKEN_URL", "")
DIST_SCOPES = os.environ.get("DIST_SCOPES") or (
    "read:profile read:catalog read:analytics read:releases read:preferences write:releases "
    "write:preferences read:earnings read:audience read:sales read:publishing write:publishing"
)

# ---- Support tickets ("Services") ----------------------------------------
DIST_SUPPORT_EMAIL = os.environ.get("DIST_SUPPORT_EMAIL", "")
# Sending is OFF until a support mailbox is configured.
SMTP_HOST = os.environ.get("DSP_SMTP_HOST", "")
SMTP_PORT = int(os.environ.get("DSP_SMTP_PORT", "587"))
SMTP_USER = os.environ.get("DSP_SMTP_USER", "")
SMTP_PASSWORD = os.environ.get("DSP_SMTP_PASSWORD", "")
SUPPORT_FROM = os.environ.get("DSP_SUPPORT_FROM", "")
MAIL_ENABLED = os.environ.get("DSP_MAIL_ENABLED", "0") == "1" and bool(SMTP_HOST and SUPPORT_FROM)

# ---- Admin bootstrap -----------------------------------------------------
ADMIN_EMAIL = os.environ.get("DSP_ADMIN_EMAIL", "admin@example.com")
ADMIN_NAME = os.environ.get("DSP_ADMIN_NAME", "Admin")
ADMIN_PASSWORD = os.environ.get("DSP_ADMIN_PASSWORD", "")  # if empty a random one is printed once
DEMO_SEED = os.environ.get("DSP_DEMO", "0") == "1"

SESSION_HOURS = int(os.environ.get("DSP_SESSION_HOURS", "12"))
# Mark cookies Secure even if the app sits behind a proxy that hides HTTPS (set 1 in production).
FORCE_SECURE_COOKIES = os.environ.get("DSP_SECURE_COOKIES", "0") == "1"
# Local screenshot helper only: lets the page adopt a bearer token from the URL. Never enable in production.
DEV_TOKEN_LINKS = os.environ.get("DSP_DEV_TOKEN_LINKS", "0") == "1"
MAX_ARTWORK_MB = 36      # partner artwork limit
MAX_AUDIO_MB = 600
CURRENCY = "USD"

TRUST_PROXY = os.environ.get("DSP_TRUST_PROXY", "0") == "1"
