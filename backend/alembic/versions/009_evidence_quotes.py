"""Verified quotes on chat evidence

The model quotes the words behind each citation; the server checks the quote
against the transcript and finds when it is spoken. Existing evidence has none.

Revision ID: 009_evidence_quotes
Revises: 008_ingestion_usage
Create Date: 2026-12-22
"""

import sqlalchemy as sa

from alembic import op

revision: str = "009_evidence_quotes"
down_revision: str | None = "008_ingestion_usage"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column("evidence_items", sa.Column("quote", sa.Text, nullable=True))
    op.add_column("evidence_items", sa.Column("quote_verified", sa.Boolean, nullable=True))
    op.add_column("evidence_items", sa.Column("quote_start_sec", sa.Numeric(10, 3), nullable=True))


def downgrade() -> None:
    op.drop_column("evidence_items", "quote_start_sec")
    op.drop_column("evidence_items", "quote_verified")
    op.drop_column("evidence_items", "quote")
