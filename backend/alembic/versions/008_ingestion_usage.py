"""Ingestion usage for the daily quota

One row per source a user adds, with its audio length. Sources and jobs are
deleted with the source, so they cannot hold the quota: deleting a source would
give its share back. Existing sources are not backfilled; the quota starts
counting from this migration.

Revision ID: 008_ingestion_usage
Revises: 007_drop_embedding_models
Create Date: 2026-12-13
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "008_ingestion_usage"
down_revision: str | None = "007_drop_embedding_models"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.create_table(
        "ingestion_usage",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("source_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("audio_seconds", sa.Integer, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["source_id"], ["sources.id"], ondelete="SET NULL"),
    )
    op.create_index(
        "ix_ingestion_usage_user_created", "ingestion_usage", ["user_id", "created_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_ingestion_usage_user_created", table_name="ingestion_usage")
    op.drop_table("ingestion_usage")
