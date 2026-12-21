"""
Database engine, session factory, startup retry helper, and FastAPI dependency for UNIVO.AI.
"""

import time
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker, declarative_base

from config import DATABASE_URL

# Create SQLAlchemy engine with pool_pre_ping and pool_recycle for production stability
engine = create_engine(
    DATABASE_URL,
    pool_pre_ping=True,
    pool_recycle=3600,
)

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
