"""
Database engine, session factory, and table creation.
Connects to PostgreSQL via SQLAlchemy when DATABASE_URL is configured.
Falls back gracefully when no database is available.
"""

import logging
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base, Session
from typing import Generator, Optional

from app.config import get_settings

logger = logging.getLogger(__name__)

settings = get_settings()

Base = declarative_base()

# Only create engine if DATABASE_URL is provided
engine = None
SessionLocal = None

if settings.DATABASE_URL:
    try:
        engine = create_engine(
            settings.DATABASE_URL,
            pool_pre_ping=True,
            pool_size=5,
            max_overflow=10,
        )
        SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
        logger.info("Database engine created successfully.")
    except Exception as e:
        logger.warning("Failed to create database engine: %s. Running without DB.", e)
        engine = None
        SessionLocal = None
else:
    logger.info("No DATABASE_URL configured. Running without database persistence.")


def get_db() -> Generator[Optional[Session], None, None]:
    """FastAPI dependency that yields a DB session (or None if no DB)."""
    if SessionLocal is None:
        yield None
        return
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def create_tables():
    """Create all tables defined by SQLAlchemy models (no-op if no DB)."""
    if engine is None:
        logger.info("Skipping table creation — no database configured.")
        return
    from app.models.database import DraftTask  # noqa: F401
    Base.metadata.create_all(bind=engine)
