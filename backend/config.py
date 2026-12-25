"""Application configuration loaded from environment variables."""

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

# Resolve project root directory (one level above backend/) and load .env if present
BASE_DIR = Path(__file__).resolve().parent.parent
ENV_FILE = BASE_DIR / ".env"
load_dotenv(dotenv_path=ENV_FILE)

DEFAULT_ALLOWED_ORIGINS = ",".join(
    [
        "http://127.0.0.1:8000",
        "http://localhost:8000",
        "http://127.0.0.1:5500",
        "http://localhost:5500",
        "http://127.0.0.1:3000",
        "http://localhost:3000",
        "http://127.0.0.1:5173",
        "http://localhost:5173",
    ]
)


def _parse_bool(value: str | None, default: bool = False) -> bool:
    """Convert an environment string into a boolean."""
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _parse_int(value: str | None, default: int) -> int:
    """Convert an environment string into an integer with a safe fallback."""
    if value is None:
        return default
    try:
        return int(value.strip())
    except ValueError:
        return default


REQUIRED_FRONTEND_ORIGINS = (
    "http://127.0.0.1:5500",
    "http://localhost:5500",
)


def _parse_origins(raw_origins: str | None) -> list[str]:
    """Parse comma-separated CORS origins and ensure local frontend origins are allowed."""
    source = raw_origins if raw_origins and raw_origins.strip() else DEFAULT_ALLOWED_ORIGINS
    origins: list[str] = []
    for origin in source.split(","):
        cleaned = origin.strip().rstrip("/")
        if cleaned and cleaned not in origins:
            origins.append(cleaned)

    # Never combine wildcard with explicit credentials logic; only append defaults for explicit lists
    if "*" not in origins:
        for required in REQUIRED_FRONTEND_ORIGINS:
            if required not in origins:
                origins.append(required)

    return origins


@dataclass(frozen=True)
class Settings:
    """Centralized configuration values for AutoFlow AI."""

    app_name: str = field(default_factory=lambda: os.getenv("APP_NAME", "AutoFlow AI").strip() or "AutoFlow AI")
    app_env: str = field(default_factory=lambda: os.getenv("APP_ENV", "development").strip() or "development")
    debug: bool = field(default_factory=lambda: _parse_bool(os.getenv("DEBUG"), default=True))
    host: str = field(default_factory=lambda: os.getenv("HOST", "127.0.0.1").strip() or "127.0.0.1")
    port: int = field(default_factory=lambda: _parse_int(os.getenv("PORT"), default=8000))
    allowed_origins: list[str] = field(default_factory=lambda: _parse_origins(os.getenv("ALLOWED_ORIGINS")))


settings = Settings()
