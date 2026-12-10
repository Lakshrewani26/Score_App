"""Add user account deletion fields (deleted_at, is_anonymized).

Revision ID: i3j4k5l6m7n8
Revises: h2i3j4k5l6m7
Create Date: 2026-12-10 12:50:00.000000

"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "i3j4k5l6m7n8"
down_revision: Union[str, Sequence[str], None] = "h2i3j4k5l6m7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "users",
        sa.Column(
            "is_anonymized",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )


def downgrade() -> None:
    """Remove deleted_at and is_anonymized columns from users.

    Note: If any users were anonymized before downgrading, their anonymized
    values (name, mobile, password_hash, is_active, session_token) remain
    in place so historical integrity is preserved.
    """
    op.drop_column("users", "is_anonymized")
    op.drop_column("users", "deleted_at")
