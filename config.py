import os
from pathlib import Path
ROOT = Path(__file__).resolve().parent
class Config:
    SECRET_KEY = os.getenv("SECRET_KEY", "local-development-only-change-me")
    DATABASE = str(ROOT / "instance" / "expense_tracker.db")
    UPLOAD_FOLDER = str(ROOT / "uploads" / "receipts")
    MAX_CONTENT_LENGTH = int(os.getenv("MAX_CONTENT_LENGTH", 10 * 1024 * 1024))
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.getenv("FLASK_HTTPS", "0") == "1"
