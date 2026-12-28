"""keep a summary of older turns on each conversation

Revision ID: 0005_add_conversation_summary
Revises: 0004_add_images
Create Date: 2026-12-27
"""

import sqlalchemy as sa
from alembic import op

revision = "0005_add_conversation_summary"
down_revision = "0004_add_images"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("conversations", sa.Column("summary", sa.Text(), nullable=True))
    op.add_column("conversations", sa.Column("summary_through_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("conversations", sa.Column("summary_through_id", sa.String(32), nullable=True))


def downgrade() -> None:
    op.drop_column("conversations", "summary_through_id")
    op.drop_column("conversations", "summary_through_at")
    op.drop_column("conversations", "summary")
