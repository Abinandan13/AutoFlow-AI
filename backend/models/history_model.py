"""SQLAlchemy ORM model for persistent automation execution history."""

from datetime import datetime, timezone

from sqlalchemy import CheckConstraint, DateTime, Float, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from backend.models.database import Base


def _utc_now() -> datetime:
    """Return the current timezone-aware UTC timestamp."""
    return datetime.now(timezone.utc)


class AutomationHistory(Base):
    """Persistent record of a single automation operation across AutoFlow AI modules.

    Stores only safe, non-sensitive operational metadata—never API keys, tokens,
    full prompts, AI outputs, email contents, or uploaded file contents.
    """

    __tablename__ = "automation_history"
    __table_args__ = (
        CheckConstraint("status IN ('success', 'failed')", name="ck_automation_history_status"),
        Index("ix_automation_history_module_status", "module", "status"),
        Index("ix_automation_history_timestamp", "timestamp"),
    )

    operation_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    module: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    operation_type: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=_utc_now,
    )
    execution_duration_ms: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    resource_id: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    summary: Mapped[str] = mapped_column(String(500), nullable=False, default="")
