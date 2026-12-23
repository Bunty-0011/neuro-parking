import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-only-secret-change-me")
    DATABASE_PATH = os.environ.get("DATABASE_PATH", str(BASE_DIR / "data" / "neuro.db"))
    APP_TZ = os.environ.get("APP_TZ", "Asia/Kolkata")
    CURRENCY = os.environ.get("CURRENCY_SYMBOL", "₹")
    BOOKING_FEE = float(os.environ.get("BOOKING_FEE", "10"))

    ADMIN_EMAIL = os.environ.get("ADMIN_EMAIL", "admin@neuroparking.app")
    ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "Admin@12345")
    DEMO_EMAIL = "demo@neuroparking.app"
    DEMO_PASSWORD = "Demo@12345"

    ENABLE_SIMULATOR = os.environ.get("ENABLE_SIMULATOR", "1") == "1"
    SIM_INTERVAL = int(os.environ.get("SIM_INTERVAL", "20"))
    SEED_DEMO_DATA = os.environ.get("SEED_DEMO_DATA", "1") == "1"

    TRUST_PROXY = os.environ.get("TRUST_PROXY", "0") == "1"   # set to 1 behind Render/Railway/nginx
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.environ.get("SESSION_COOKIE_SECURE", "0") == "1"
    PERMANENT_SESSION_LIFETIME = 60 * 60 * 24 * 14
    MAX_CONTENT_LENGTH = 64 * 1024
