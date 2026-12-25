"""SQLAlchemy database configuration, initialization, and session management."""

import logging
import os
import threading
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

# Ensure .env is loaded through the existing configuration module
import backend.config  # noqa: F401

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent.parent.parent
DEFAULT_DB_PATH = BASE_DIR / "autoflow.db"


class Base(DeclarativeBase):
    """Base class for all SQLAlchemy ORM models."""


_db_lock = threading.Lock()
_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None


def _normalize_database_url(raw_url: str | None) -> str:
    """Resolve DATABASE_URL with a safe SQLite fallback anchored to the project root."""
    url = (raw_url or "").strip()
    if not url:
        return f"sqlite:///{DEFAULT_DB_PATH.resolve().as_posix()}"

    # Resolve relative SQLite paths against BASE_DIR for consistent behavior from any cwd
    if url.startswith("sqlite:///") and not url.startswith("sqlite:////") and url != "sqlite:///:memory:":
        rel_path = url.removeprefix("sqlite:///")
        path_obj = Path(rel_path)
        if not path_obj.is_absolute():
            resolved = (BASE_DIR / path_obj).resolve()
            resolved.parent.mkdir(parents=True, exist_ok=True)
            return f"sqlite:///{resolved.as_posix()}"
    return url


def get_database_url() -> str:
    """Return the configured DATABASE_URL or the default local SQLite path."""
    return _normalize_database_url(os.getenv("DATABASE_URL"))


def configure_database(database_url: str | None = None) -> Engine:
    """Configure or reconfigure the global SQLAlchemy engine and session factory."""
    global _engine, _session_factory

    resolved_url = _normalize_database_url(database_url) if database_url is not None else get_database_url()
    connect_args = {"check_same_thread": False} if resolved_url.startswith("sqlite") else {}

    with _db_lock:
        if _engine is not None:
            _engine.dispose()

        engine = create_engine(
            resolved_url,
            connect_args=connect_args,
            future=True,
        )
        _engine = engine
        _session_factory = sessionmaker(
            bind=engine,
            autoflush=False,
            autocommit=False,
            expire_on_commit=False,
        )
        return engine


def get_engine() -> Engine:
    """Return the active SQLAlchemy engine, creating it lazily if needed."""
    if _engine is None:
        return configure_database()
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    """Return the active sessionmaker factory, initializing it lazily if needed."""
    if _session_factory is None:
        configure_database()
    assert _session_factory is not None
    return _session_factory


def init_db() -> None:
    """Create database tables safely without overwriting or removing existing records."""
    # Import models so SQLAlchemy registers their tables on Base.metadata
    from backend.models import history_model  # noqa: F401

    engine = get_engine()
    Base.metadata.create_all(bind=engine)


@contextmanager
def db_session() -> Generator[Session, None, None]:
    """Provide a transactional SQLAlchemy session with rollback on error and safe cleanup."""
    session = get_session_factory()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a database session with rollback and safe cleanup."""
    session = get_session_factory()()
    try:
        yield session
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
