"""Deleting a source with everything that belongs to it."""

from __future__ import annotations

import logging
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.source import Source
from app.services import audio_service, source_vectors

logger = logging.getLogger(__name__)


async def delete_source(db: AsyncSession, source: Source) -> None:
    """Delete the source's audio, vectors and rows. The caller commits.

    Segments, chunks, jobs and space links go with the row. A failure to clean up
    a file or Qdrant is logged and does not block the deletion.
    """
    if source.audio_file_url:
        try:
            await audio_service.delete_audio(Path(source.audio_file_url))
        except Exception as exc:
            logger.warning("Audio cleanup failed for source %s: %s", source.id, exc)
    try:
        await source_vectors.delete_source_vectors(db, source.id)
    except Exception as exc:
        logger.warning("Vector cleanup failed for source %s: %s", source.id, exc)
    await db.delete(source)
    await db.flush()
