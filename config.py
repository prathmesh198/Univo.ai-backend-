"""
Application configuration loader for UNIVO.AI backend.
Reads settings from environment variables with safe local defaults.
"""

import logging
import os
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


# Environment mode ('development' or 'production')
APP_ENV = os.getenv("APP_ENV", "development").lower()
PORT = get_env_int("PORT", 8000)

# Database configuration (defaults to local MySQL from Backend/.env)
DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "mysql+pymysql://root:123456789@localhost:3306/univo_db",
)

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

# Local fallback folder when MinIO Docker container is not running
LOCAL_UPLOAD_DIR = os.getenv(
    "LOCAL_UPLOAD_DIR",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "uploads"),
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
        "http://localhost:5173,http://127.0.0.1:5173,http://localhost:3000,http://localhost:8080",
    ).split(",")
    if origin.strip()
]


def validate_production_config() -> None:
    """Log clear warnings if production is started with default development secrets."""
    if APP_ENV == "production" and JWT_SECRET == "univo-dev-secret-change-in-production":
        logger.warning("SECURITY WARNING: Set a strong JWT_SECRET in production environment variables.")
