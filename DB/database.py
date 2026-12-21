"""
Database engine, session factory, startup retry helper, and FastAPI dependency for UNIVO.AI.
Supports MySQL, PostgreSQL, and SQLite cleanly.
"""

import time
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker, declarative_base

from config import DATABASE_URL

# Configure SQLite thread check only when using SQLite fallback
is_sqlite = DATABASE_URL.startswith("sqlite")
engine_kwargs = (
    {"connect_args": {"check_same_thread": False}}
    if is_sqlite
    else {"pool_pre_ping": True, "pool_recycle": 3600}
)

engine = create_engine(DATABASE_URL, **engine_kwargs)

# Session factory bound to the database engine
SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine,
)

# Declarative base class inherited by all ORM models
Base = declarative_base()


def get_db():
    """Provide a database session per request and always close it afterwards."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db_with_retry(max_attempts: int = 10, delay_seconds: float = 2.0) -> None:
    """Wait for the database to become reachable and create all ORM tables on startup."""
    for attempt in range(1, max_attempts + 1):
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            Base.metadata.create_all(bind=engine)
            return
        except Exception:
            if attempt == max_attempts:
                raise
            time.sleep(delay_seconds)
