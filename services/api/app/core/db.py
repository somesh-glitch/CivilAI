"""Database session management and honest PostgreSQL/PostGIS health probing."""

from collections.abc import Generator
from typing import Any

from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import get_settings


class Base(DeclarativeBase):
    """SQLAlchemy declarative base for all CivilAI modules."""


def _make_engine():
    settings = get_settings()
    return create_engine(
        settings.database_url,
        pool_pre_ping=True,
        connect_args={"connect_timeout": 2},
    )


engine = _make_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def probe_database() -> dict[str, Any]:
    """Honestly probe PostgreSQL and PostGIS availability without raising."""
    try:
        with engine.connect() as conn:
            pg_version = conn.execute(text("SELECT version()")).scalar_one()
            postgis_version = conn.execute(
                text(
                    "SELECT CASE WHEN EXISTS ("
                    "SELECT 1 FROM pg_extension WHERE extname = 'postgis'"
                    ") THEN PostGIS_Full_Version() ELSE NULL END"
                )
            ).scalar_one_or_none()
        return {
            "status": "CONNECTED",
            "postgres_version": str(pg_version),
            "postgis": "ENABLED" if postgis_version else "EXTENSION_MISSING",
            "postgis_version": str(postgis_version) if postgis_version else None,
        }
    except Exception as exc:  # noqa: BLE001 — intentionally report connectivity status
        return {
            "status": "UNAVAILABLE",
            "postgres_version": None,
            "postgis": "UNAVAILABLE",
            "postgis_version": None,
            "detail": type(exc).__name__,
        }
