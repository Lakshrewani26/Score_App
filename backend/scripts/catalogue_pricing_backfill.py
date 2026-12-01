from __future__ import annotations

import argparse
from decimal import Decimal, ROUND_HALF_UP
import sys
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.pricing import calculate_mrp, is_mrp_consistent
from app.models import Product, OrderItem


def analyze_catalogue_pricing(session: Session) -> dict[str, Any]:
    """
    Analyzes products in the database to identify:
    1. Products needing correction (base List Price stored in MRP field).
    2. Products already correctly priced (MRP == List Price * 1.14).
    3. Products with missing prices (NULL).
    4. Duplicate product codes across 2-Wheeler and 3-Wheeler.
    5. Zero or negative prices.
    """
    products = session.scalars(select(Product).order_by(Product.id.asc())).all()

    already_correct = []
    needs_correction_null_lp = []
    needs_correction_equal = []
    needs_correction_mismatched = []
    null_prices = []
    zero_or_negative = []
    duplicate_codes: dict[str, list[int]] = {}

    for p in products:
        # Track duplicate product codes
        code_key = p.product_code.strip().upper()
        duplicate_codes.setdefault(code_key, []).append(p.id)

        # Check for zero or negative
        if (p.price is not None and p.price <= 0) or (p.list_price is not None and p.list_price <= 0):
            zero_or_negative.append(p)

        # Case 1: Both prices are NULL
        if p.price is None and p.list_price is None:
            null_prices.append(p)
            continue

        # Case 2: list_price is NULL, but price (MRP) has the base price
        if p.list_price is None and p.price is not None:
            needs_correction_null_lp.append(p)
            continue

        # Case 3: Both are present
        if p.list_price is not None and p.price is not None:
            if is_mrp_consistent(p.list_price, p.price):
                already_correct.append(p)
            elif p.price == p.list_price:
                needs_correction_equal.append(p)
            else:
                needs_correction_mismatched.append(p)
            continue

        # Case 4: list_price is present, but price is NULL
        if p.list_price is not None and p.price is None:
            needs_correction_mismatched.append(p)

    duplicates_summary = {k: v for k, v in duplicate_codes.items() if len(v) > 1}

    return {
        "total_products": len(products),
        "already_correct": already_correct,
        "needs_correction_null_lp": needs_correction_null_lp,
        "needs_correction_equal": needs_correction_equal,
        "needs_correction_mismatched": needs_correction_mismatched,
        "total_to_update": len(needs_correction_null_lp) + len(needs_correction_equal) + len(needs_correction_mismatched),
        "null_prices": null_prices,
        "zero_or_negative": zero_or_negative,
        "duplicates_count": len(duplicates_summary),
        "duplicate_codes": duplicates_summary,
    }


def preview_report(analysis: dict[str, Any]) -> None:
    print("=" * 70)
    print("SCORE APP - CATALOGUE PRICING AUDIT & DRY-RUN PREVIEW (14% MARGIN)")
    print("=" * 70)
    print(f"Total Products in Database:            {analysis['total_products']}")
    print(f"Already Correct (MRP = LP x 1.14):     {len(analysis['already_correct'])}")
    print(f"Products with NULL prices:             {len(analysis['null_prices'])}")
    print(f"Products with Zero/Negative prices:    {len(analysis['zero_or_negative'])}")
    print(f"Duplicate Product Codes:               {analysis['duplicates_count']}")
    print("-" * 70)
    print(f"Products Requiring Correction:        {analysis['total_to_update']}")
    print(f"  - Case A (list_price NULL, price=base): {len(analysis['needs_correction_null_lp'])}")
    print(f"  - Case B (list_price == price):         {len(analysis['needs_correction_equal'])}")
    print(f"  - Case C (list_price != expected MRP):  {len(analysis['needs_correction_mismatched'])}")
    print("=" * 70)

    # Sample rows to be updated
    sample_to_update = (
        analysis["needs_correction_null_lp"][:5]
        + analysis["needs_correction_equal"][:3]
        + analysis["needs_correction_mismatched"][:2]
    )

    if sample_to_update:
        print("\nSample Preview of Proposed Updates:")
        print(f"{'ID':<6} {'Code':<15} {'Name':<25} {'Current LP':<12} {'Current MRP':<12} {'-> New LP':<12} {'-> New MRP':<12}")
        print("-" * 98)
        for p in sample_to_update:
            if p.list_price is None and p.price is not None:
                new_lp = p.price
                new_mrp = calculate_mrp(new_lp)
            else:
                new_lp = p.list_price
                new_mrp = calculate_mrp(new_lp)
            print(
                f"{p.id:<6} {p.product_code[:14]:<15} {p.name[:24]:<25} "
                f"{str(p.list_price):<12} {str(p.price):<12} "
                f"{str(new_lp):<12} {str(new_mrp):<12}"
            )
        print("-" * 98)


def execute_correction(session: Session, analysis: dict[str, Any], dry_run: bool = True) -> int:
    """
    Executes the idempotent pricing correction in a single transaction.
    If dry_run is True, no changes are committed.
    """
    updated_count = 0

    # 1. Case A: list_price IS NULL and price IS NOT NULL
    # Existing price holds the base List Price.
    # New list_price = price, new price = calculate_mrp(price).
    for p in analysis["needs_correction_null_lp"]:
        base_list_price = p.price
        correct_mrp = calculate_mrp(base_list_price)
        p.list_price = base_list_price
        p.price = correct_mrp
        updated_count += 1

    # 2. Case B: list_price IS NOT NULL and price == list_price
    # Both were set to base price.
    # Keep list_price, update price = calculate_mrp(list_price).
    for p in analysis["needs_correction_equal"]:
        p.price = calculate_mrp(p.list_price)
        updated_count += 1

    # 3. Case C: list_price is present, price needs to match calculate_mrp(list_price)
    for p in analysis["needs_correction_mismatched"]:
        p.price = calculate_mrp(p.list_price)
        updated_count += 1

    if not dry_run:
        session.commit()
        print(f"\nSUCCESS: Successfully committed corrections for {updated_count} products.")
    else:
        session.rollback()
        print(f"\nDRY-RUN COMPLETE: {updated_count} products would be updated. No database changes were made.")

    return updated_count


def main() -> None:
    parser = argparse.ArgumentParser(description="Audit and correct catalogue List Price and MRP pricing (14% margin).")
    parser.add_argument("--dry-run", action="store_true", default=True, help="Preview the backfill without saving changes (default).")
    parser.add_argument("--apply", action="store_true", help="Apply the backfill changes to the configured database.")
    args = parser.parse_args()

    dry_run = not args.apply

    if not settings.database_url:
        print("ERROR: DATABASE_URL is not set.")
        sys.exit(1)

    engine = create_engine(settings.database_url, pool_pre_ping=True)
    with Session(engine) as session:
        analysis = analyze_catalogue_pricing(session)
        preview_report(analysis)
        execute_correction(session, analysis, dry_run=dry_run)


if __name__ == "__main__":
    main()
