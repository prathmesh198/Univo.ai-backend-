"""
Application configuration loader for UNIVO.AI backend.
Reads settings from environment variables with safe local defaults
and normalizes cloud database URLs for Render / MySQL / PostgreSQL.
"""

import logging
import os
import tempfile
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger("univo.config")


def get_env_int(name: str, default: int) -> int:
    """Read an integer environment variable with a safe fallback value."""
    raw_value = os.getenv(name)
    if raw_value is None:
        return default
    try:
        return int(raw_value)
    except ValueError:
        return default


def resolve_database_url() -> str:
    """
    Resolve and normalize DATABASE_URL across local MySQL, cloud MySQL,
    Render PostgreSQL, or an automatic SQLite fallback on Render if unset.
    """
    is_render = bool(os.getenv("RENDER"))
    raw_url = (os.getenv("DATABASE_URL") or "").strip()

    # Guard against an accidentally committed local Backend/.env when running on Render
    if is_render and ("localhost" in raw_url or "127.0.0.1" in raw_url):
        logger.warning("Ignoring localhost DATABASE_URL on Render; set a cloud DATABASE_URL in Render Environment.")
        raw_url = ""

    if not raw_url:
        if is_render or os.getenv("APP_ENV", "").lower() == "production":
            fallback_db = os.path.join(tempfile.gettempdir(), "univo.db").replace("\\", "/")
            logger.warning("DATABASE_URL is not set; falling back to local SQLite (%s).", fallback_db)
            return f"sqlite:///{fallback_db}"
        return "mysql+pymysql://root:123456789@localhost:3306/univo_db"

    # Normalize standard cloud URLs to the installed SQLAlchemy drivers
    if raw_url.startswith("postgres://"):
        return raw_url.replace("postgres://", "postgresql+psycopg2://", 1)
    if raw_url.startswith("postgresql://"):
        return raw_url.replace("postgresql://", "postgresql+psycopg2://", 1)
    if raw_url.startswith("mysql://"):
        return raw_url.replace("mysql://", "mysql+pymysql://", 1)

    return raw_url


# Environment mode ('development' or 'production')
APP_ENV = os.getenv("APP_ENV", "development").lower()
PORT = get_env_int("PORT", 8000)

# Resolved SQLAlchemy database connection string
DATABASE_URL = resolve_database_url()

# JWT authentication settings
JWT_SECRET = os.getenv("JWT_SECRET", "univo-dev-secret-change-in-production")
JWT_ALGORITHM = "HS256"
JWT_EXPIRE_HOURS = get_env_int("JWT_EXPIRE_HOURS", 24)

# Docker MinIO / S3 object storage settings for file uploads
STORAGE_ENDPOINT = os.getenv("STORAGE_ENDPOINT", "")
STORAGE_BUCKET = os.getenv("STORAGE_BUCKET", "univo-files")
STORAGE_ACCESS_KEY = os.getenv("STORAGE_ACCESS_KEY", "univo-minio")
STORAGE_SECRET_KEY = os.getenv("STORAGE_SECRET_KEY", "univo-minio-secret")
STORAGE_SECURE = os.getenv("STORAGE_SECURE", "false").lower() == "true"

# Local fallback folder when MinIO/S3 is not configured
LOCAL_UPLOAD_DIR = os.getenv(
    "LOCAL_UPLOAD_DIR",
    os.path.join(tempfile.gettempdir(), "univo_uploads")
    if os.getenv("RENDER")
    else os.path.join(os.path.dirname(os.path.abspath(__file__)), "uploads"),
)

# File and ZIP upload safety limits
MAX_FILE_SIZE_MB = get_env_int("MAX_FILE_SIZE_MB", 100)
MAX_FILE_SIZE_BYTES = MAX_FILE_SIZE_MB * 1024 * 1024
MAX_ZIP_ENTRIES = get_env_int("MAX_ZIP_ENTRIES", 500)
MAX_EXTRACTED_SIZE_MB = get_env_int("MAX_EXTRACTED_SIZE_MB", 500)
MAX_EXTRACTED_SIZE_BYTES = MAX_EXTRACTED_SIZE_MB * 1024 * 1024
MAX_ZIP_RATIO = get_env_int("MAX_ZIP_RATIO", 100)

# CORS allowed origins
CORS_ORIGINS = [
    origin.strip()
    for origin in os.getenv(
        "CORS_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173,http://localhost:3000,http://localhost:8080,https://univo-ai-9jrp.vercel.app/",
    ).split(",")
    if origin.strip()
]


def validate_production_config() -> None:
    """Log clear warnings if production is started with default development secrets."""
    if APP_ENV == "production" and JWT_SECRET == "univo-dev-secret-change-in-production":
        logger.warning("SECURITY WARNING: Set a strong JWT_SECRET in production environment variables.")
