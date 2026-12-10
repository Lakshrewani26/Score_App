"""Add external account deletion challenge, audit, and rate limit tables.

Revision ID: j4k5l6m7n8o9
Revises: i3j4k5l6m7n8
Create Date: 2026-12-10 14:05:00.000000

"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "j4k5l6m7n8o9"
down_revision: Union[str, Sequence[str], None] = "i3j4k5l6m7n8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "account_deletion_challenges",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("jti", sa.String(length=64), nullable=False, unique=True),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_account_deletion_challenges_user_id",
        "account_deletion_challenges",
        ["user_id"],
    )
    op.create_index(
        "ix_account_deletion_challenges_expires_at",
        "account_deletion_challenges",
        ["expires_at"],
    )

    op.create_table(
        "account_deletion_audits",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("deleted_user_id", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(length=20), nullable=False),
        sa.Column("source", sa.String(length=30), nullable=False),
        sa.Column("action", sa.String(length=20), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index(
        "ix_account_deletion_audits_deleted_user_id",
        "account_deletion_audits",
        ["deleted_user_id"],
    )
    op.create_index(
        "ix_account_deletion_audits_created_at",
        "account_deletion_audits",
        ["created_at"],
    )

    op.create_table(
        "public_rate_limits",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("scope", sa.String(length=50), nullable=False),
        sa.Column("identifier_hash", sa.String(length=64), nullable=False),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "attempts",
            sa.Integer(),
            nullable=False,
            server_default="1",
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint(
            "scope",
            "identifier_hash",
            name="uq_public_rate_limits_scope_identifier",
        ),
    )
    op.create_index(
        "ix_public_rate_limits_window_start",
        "public_rate_limits",
        ["window_start"],
    )


def downgrade() -> None:
    op.drop_index("ix_public_rate_limits_window_start", table_name="public_rate_limits")
    op.drop_table("public_rate_limits")

    op.drop_index(
        "ix_account_deletion_audits_created_at", table_name="account_deletion_audits"
    )
    op.drop_index(
        "ix_account_deletion_audits_deleted_user_id",
        table_name="account_deletion_audits",
    )
    op.drop_table("account_deletion_audits")

    op.drop_index(
        "ix_account_deletion_challenges_expires_at",
        table_name="account_deletion_challenges",
    )
    op.drop_index(
        "ix_account_deletion_challenges_user_id",
        table_name="account_deletion_challenges",
    )
    op.drop_table("account_deletion_challenges")
