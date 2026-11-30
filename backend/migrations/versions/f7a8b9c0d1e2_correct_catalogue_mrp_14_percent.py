"""Correct catalogue List Price and MRP pricing logic (14% margin).

Revision ID: f7a8b9c0d1e2
Revises: e6f7a8b9c0d1
Create Date: 2026-11-30 05:40:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "f7a8b9c0d1e2"
down_revision: Union[str, None] = "e6f7a8b9c0d1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Backfill products where list_price is NULL and price holds the original base catalogue price:
    # List Price = original base price (previously in price column)
    # MRP (price) = ROUND(price * 1.14, 2)
    op.execute(
        sa.text(
            """
            UPDATE products
            SET list_price = price,
                price = ROUND(price * 1.14, 2)
            WHERE list_price IS NULL
              AND price IS NOT NULL;
            """
        )
    )

    # 2. Backfill products where both were set to base price (price == list_price):
    # MRP (price) = ROUND(list_price * 1.14, 2)
    op.execute(
        sa.text(
            """
            UPDATE products
            SET price = ROUND(list_price * 1.14, 2)
            WHERE list_price IS NOT NULL
              AND price IS NOT NULL
              AND price = list_price;
            """
        )
    )

    # Note: Products already having price == ROUND(list_price * 1.14, 2) are not touched (idempotent).
    # Historical order_items are strictly untouched to preserve immutable snapshots.


def downgrade() -> None:
    # Irreversible data migration:
    # This migration backfills products.list_price from products.price (Case A) and
    # computes 14% MRP (price = ROUND(list_price * 1.14, 2)) without storing per-row
    # pre-migration state. Attempting an automatic SQL rollback cannot distinguish
    # migrated rows from newly created/updated products and would corrupt pricing.
    raise NotImplementedError(
        "Migration f7a8b9c0d1e2 (14% MRP & List Price backfill) is irreversible. "
        "Restore from a database backup rather than running an automatic downgrade."
    )
