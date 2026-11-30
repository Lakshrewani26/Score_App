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
    # Revert products backfill: restore base price to price and clear list_price where appropriate
    op.execute(
        sa.text(
            """
            UPDATE products
            SET price = list_price
            WHERE list_price IS NOT NULL
              AND price = ROUND(list_price * 1.14, 2);
            """
        )
    )
