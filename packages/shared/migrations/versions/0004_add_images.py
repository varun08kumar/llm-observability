"""store images as bytes in their own table, not as base64 inside messages

Revision ID: 0004_add_images
Revises: 0003_add_user_is_admin
Create Date: 2026-12-27
"""

import base64
import re
import uuid

import sqlalchemy as sa
from alembic import op

revision = "0004_add_images"
down_revision = "0003_add_user_is_admin"
branch_labels = None
depends_on = None

_INLINE = re.compile(r"data:(image/(?:png|jpeg|gif|webp|avif));base64,([A-Za-z0-9+/=]+)")
_LINK = re.compile(r"/api/images/([0-9a-f]{32})")

messages = sa.table("messages", sa.column("id", sa.String), sa.column("content", sa.Text))
images = sa.table(
    "images",
    sa.column("id", sa.String),
    sa.column("message_id", sa.String),
    sa.column("content_type", sa.String),
    sa.column("data", sa.LargeBinary),
)


def _rows_containing(bind, pattern: str):
    # Ids first, then one row at a time: the contents can be large.
    ids = bind.execute(sa.select(messages.c.id).where(messages.c.content.like(pattern))).scalars().all()
    for message_id in ids:
        yield message_id, bind.execute(sa.select(messages.c.content).where(messages.c.id == message_id)).scalar_one()


def upgrade() -> None:
    op.create_table(
        "images",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("message_id", sa.String(32), sa.ForeignKey("messages.id", ondelete="CASCADE"), nullable=False),
        sa.Column("content_type", sa.String(64), nullable=False),
        sa.Column("data", sa.LargeBinary(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_images_message", "images", ["message_id"])

    bind = op.get_bind()
    for message_id, content in _rows_containing(bind, "%data:image/%"):

        def move(match: re.Match, message_id: str = message_id) -> str:
            image_id = uuid.uuid4().hex
            bind.execute(
                images.insert().values(
                    id=image_id,
                    message_id=message_id,
                    content_type=match.group(1),
                    data=base64.b64decode(match.group(2)),
                )
            )
            return f"/api/images/{image_id}"

        bind.execute(messages.update().where(messages.c.id == message_id).values(content=_INLINE.sub(move, content)))


def downgrade() -> None:
    bind = op.get_bind()
    for message_id, content in _rows_containing(bind, "%/api/images/%"):

        def inline(match: re.Match) -> str:
            row = bind.execute(
                sa.select(images.c.content_type, images.c.data).where(images.c.id == match.group(1))
            ).first()
            if row is None:
                return match.group(0)
            return f"data:{row.content_type};base64,{base64.b64encode(row.data).decode('ascii')}"

        bind.execute(messages.update().where(messages.c.id == message_id).values(content=_LINK.sub(inline, content)))
    op.drop_table("images")
