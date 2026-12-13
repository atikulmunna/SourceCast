import uuid
from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, Index, Integer
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class IngestionUsage(Base):
    """One row per source a user adds, for the daily ingestion quota.

    Kept apart from sources and jobs on purpose: deleting a source must not give
    its share of the quota back, or a user could add, transcribe and delete in a
    loop. The row goes only when the user is deleted.
    """

    __tablename__ = "ingestion_usage"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    source_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sources.id", ondelete="SET NULL"),
        nullable=True,
    )
    # The preview's length; the worker replaces it with the length ffprobe
    # reads. None while unknown.
    audio_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    __table_args__ = (Index("ix_ingestion_usage_user_created", "user_id", "created_at"),)

    def __repr__(self) -> str:
        return f"<IngestionUsage user_id={self.user_id} audio_seconds={self.audio_seconds}>"
