"""Merge pricing MRP correction and manual-testing backend heads.

Revision ID: h2i3j4k5l6m7
Revises: f7a8b9c0d1e2, g1h2i3j4k5l6
Create Date: 2026-12-06 00:50:00.000000

"""

from __future__ import annotations

from typing import Sequence, Union


revision: str = "h2i3j4k5l6m7"
down_revision: Union[str, Sequence[str], None] = ("f7a8b9c0d1e2", "g1h2i3j4k5l6")
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
