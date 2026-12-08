"""One-time Production-to-Staging catalogue transfer script for Score_App.

Transfers the three catalogue tables from Production (read-only) to Staging:
  1. product_categories
  2. products
  3. catalogue_import_audit

Safety guarantees:
- Requires explicit environment variables for both connections and expected hosts:
  `PRODUCTION_CATALOGUE_READONLY_URL`, `STAGING_DATABASE_URL`,
  `PRODUCTION_EXPECTED_HOST`, and `STAGING_EXPECTED_HOST` (plus optional
  `PRODUCTION_EXPECTED_PROJECT_ID` / `STAGING_EXPECTED_PROJECT_ID`). Never falls
  back to `settings.database_url` or `.env`.
- Never writes to Production: uses a dedicated read-only engine with
  `default_transaction_read_only=on`, `SET SESSION CHARACTERISTICS AS
  TRANSACTION READ ONLY`, explicit `SET TRANSACTION READ ONLY`, and verifies
  `current_setting('transaction_read_only') == 'on'` before reading.
- Uses separate read-only and read-write engine configurations for Staging:
  the write engine is created only after Production/Staging identities, schemas,
  and local backups are validated, is dedicated exclusively to the validated
  Staging target, and verifies Staging identity and `transaction_read_only == 'off'`
  on the write connection before any write.
- Never prints, logs, or stores database URLs, credentials, password hashes, or
  session tokens.
- Validates full schema compatibility (columns, defaults, constraints, indexes,
  triggers, and sequence definitions) independent of physical column order,
  and uses explicit column lists for all `SELECT` and `INSERT` statements.
- Writes and validates timestamped local JSON backups (with per-table record
  counts, SHA-256 checksums, and pre-sync sequence states) before opening the
  Staging write transaction.
- Refuses to run if Staging catalogue tables are non-empty unless an explicit
  `--allow-nonempty-staging` override is provided. Never uses TRUNCATE, DROP,
  or DELETE.
- Runs all row, count, FK, and full `users` table validations *before* calling
  `setval()`. Because PostgreSQL `setval()` is non-transactional and is not
  rolled back by `ROLLBACK`, pre-sync sequence states `(last_value, is_called)`
  are snapshotted before writes and restored on a best-effort basis if a failure
  occurs after `setval()` has been invoked.
"""

from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import json
import os
from pathlib import Path
import re
import sys
from typing import Any

# Add backend directory to sys.path so app.* imports work when executed directly
ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from sqlalchemy import Engine, Table, create_engine, event, insert, select, text
from sqlalchemy.engine import Connection, make_url
from sqlalchemy.exc import SQLAlchemyError

from app.models import CatalogueImportAudit, Product, ProductCategory, User


EXPECTED_PROD_DB = "score_app_db"
EXPECTED_PROD_USER = "catalogue_audit_reader"
EXPECTED_STAGING_DB = "neondb"
EXPECTED_STAGING_USER = "neondb_owner"

CATALOGUE_TABLES: tuple[str, ...] = (
    "product_categories",
    "products",
    "catalogue_import_audit",
)

# Expected physical column order in Production information_schema.columns.
EXPECTED_PROD_SCHEMA_COLUMNS: dict[str, tuple[str, ...]] = {
    "product_categories": (
        "id",
        "name",
        "description",
        "is_active",
    ),
    "products": (
        "id",
        "category_id",
        "product_code",
        "name",
        "description",
        "vehicle_type",
        "price",
        "image_url",
        "is_active",
        "package_quantity",
        "list_price",
    ),
    "catalogue_import_audit": (
        "id",
        "workbook_name",
        "worksheet_name",
        "excel_row_number",
        "product_code",
        "product_name",
        "source_row_fingerprint",
        "imported_at",
    ),
}

# Explicit column order used for SELECT, INSERT, and row-by-row comparison,
# decoupled from physical PostgreSQL column order.
TRANSFER_COLUMNS: dict[str, tuple[str, ...]] = {
    "product_categories": (
        "id",
        "name",
        "description",
        "is_active",
    ),
    "products": (
        "id",
        "category_id",
        "product_code",
        "name",
        "description",
        "package_quantity",
        "vehicle_type",
        "price",
        "list_price",
        "image_url",
        "is_active",
    ),
    "catalogue_import_audit": (
        "id",
        "workbook_name",
        "worksheet_name",
        "excel_row_number",
        "product_code",
        "product_name",
        "source_row_fingerprint",
        "imported_at",
    ),
}
TABLE_COLUMNS = TRANSFER_COLUMNS

USER_MODEL_COLUMNS: tuple[str, ...] = tuple(col.name for col in User.__table__.columns)
SENSITIVE_USER_COLUMNS: frozenset[str] = frozenset({"password_hash", "session_token"})

DEPENDENT_TABLES: tuple[str, ...] = (
    "orders",
    "order_items",
    "qr_batches",
    "qr_codes",
    "stock_request_items",
)

EXPECTED_STAGING_USER_COUNT = 4
EXPECTED_PROD_COUNTS: dict[str, int] = {
    "product_categories": 88,
    "products": 920,
    "catalogue_import_audit": 920,
}
EXPECTED_PROD_2W_COUNT = 512
EXPECTED_PROD_3W_COUNT = 408
EXPECTED_PROD_NULL_PRICE_COUNT = 12
EXPECTED_PROD_DUPLICATE_CODE_GROUPS = 33

DEFAULT_BACKUP_BASE_DIR = ROOT_DIR / "backups"
_SAFE_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9_.]+$")


class CatalogueSyncError(RuntimeError):
    """Raised when any pre-flight check, identity check, or validation fails."""


@dataclass(frozen=True)
class DbIdentity:
    database: str
    user: str
    transaction_read_only: str
    neon_project_id: str | None = None


def _is_postgres_url(db_url: str) -> bool:
    try:
        backend = make_url(db_url).get_backend_name()
    except Exception as exc:
        raise CatalogueSyncError("Database URL could not be parsed.") from exc
    return backend.startswith("postgresql")


def _collect_secret_tokens(secrets: tuple[str | None, ...]) -> tuple[str, ...]:
    tokens: list[str] = []
    for secret in secrets:
        if not secret or not secret.strip():
            continue
        stripped = secret.strip()
        tokens.append(stripped)
        try:
            parsed = make_url(stripped)
            if parsed.password:
                tokens.append(parsed.password)
            if parsed.username and parsed.password:
                tokens.append(f"{parsed.username}:{parsed.password}")
        except Exception:
            pass
    return tuple(sorted(set(tokens), key=len, reverse=True))


def _redact_secrets(message: str, secrets: tuple[str | None, ...]) -> str:
    redacted = message
    for token in _collect_secret_tokens(secrets):
        redacted = redacted.replace(token, "<REDACTED_DB_URL>")
    return redacted


def _safe_error_message(
    exc: Exception,
    secrets: tuple[str | None, ...] = (),
) -> str:
    """Return a sanitized error type/message without exposing connection URLs."""
    if isinstance(exc, SQLAlchemyError):
        detail = str(exc.__cause__ or "database operation failed")
        return f"{type(exc).__name__}: {_redact_secrets(detail, secrets)}"
    return f"{type(exc).__name__}: {_redact_secrets(str(exc), secrets)}"


def _validate_connection_urls(
    prod_url: str | None,
    staging_url: str | None,
    expected_prod_host: str | None,
    expected_staging_host: str | None,
) -> tuple[str, str, str, str]:
    if not prod_url or not prod_url.strip():
        raise CatalogueSyncError(
            "PRODUCTION_CATALOGUE_READONLY_URL environment variable is required."
        )
    if not staging_url or not staging_url.strip():
        raise CatalogueSyncError(
            "STAGING_DATABASE_URL environment variable is required."
        )
    if not expected_prod_host or not expected_prod_host.strip():
        raise CatalogueSyncError(
            "PRODUCTION_EXPECTED_HOST environment variable is required."
        )
    if not expected_staging_host or not expected_staging_host.strip():
        raise CatalogueSyncError(
            "STAGING_EXPECTED_HOST environment variable is required."
        )

    clean_prod_url = prod_url.strip()
    clean_staging_url = staging_url.strip()
    clean_prod_host = expected_prod_host.strip().lower()
    clean_staging_host = expected_staging_host.strip().lower()

    if clean_prod_url == clean_staging_url:
        raise CatalogueSyncError(
            "Production and Staging connection URLs must not be identical."
        )
    if clean_prod_host == clean_staging_host:
        raise CatalogueSyncError(
            "Production and Staging expected hosts must not be identical."
        )

    for label, url_str, exp_host, exp_db, exp_user in (
        ("Production", clean_prod_url, clean_prod_host, EXPECTED_PROD_DB, EXPECTED_PROD_USER),
        ("Staging", clean_staging_url, clean_staging_host, EXPECTED_STAGING_DB, EXPECTED_STAGING_USER),
    ):
        try:
            parsed = make_url(url_str)
        except Exception as exc:
            raise CatalogueSyncError(f"{label} database URL could not be parsed.") from exc

        if not parsed.get_backend_name().startswith("postgresql"):
            raise CatalogueSyncError(
                f"{label} database URL must use a PostgreSQL backend "
                f"(got {parsed.get_backend_name()!r})."
            )

        actual_host = (parsed.host or "").strip().lower()
        if not actual_host:
            raise CatalogueSyncError(f"{label} database URL is missing a host.")
        if actual_host in {"localhost", "127.0.0.1", "::1"}:
            raise CatalogueSyncError(
                f"{label} database URL must not target localhost."
            )
        if actual_host != exp_host:
            raise CatalogueSyncError(
                f"{label} host mismatch: URL host {actual_host!r} does not match "
                f"expected host {exp_host!r}."
            )
        if parsed.database != exp_db:
            raise CatalogueSyncError(
                f"{label} URL database mismatch: got {parsed.database!r}, expected {exp_db!r}."
            )
        if parsed.username != exp_user:
            raise CatalogueSyncError(
                f"{label} URL user mismatch: got {parsed.username!r}, expected {exp_user!r}."
            )

    return clean_prod_url, clean_staging_url, clean_prod_host, clean_staging_host


def _build_readonly_engine(db_url: str) -> Engine:
    """Create a SQLAlchemy engine configured strictly for read-only transactions."""
    connect_args: dict[str, Any] = {}
    is_pg = _is_postgres_url(db_url)
    if is_pg:
        connect_args["options"] = "-c default_transaction_read_only=on"

    engine = create_engine(
        db_url,
        pool_pre_ping=True,
        connect_args=connect_args,
    )

    if is_pg:
        @event.listens_for(engine, "connect")
        def _enforce_pg_readonly_on_connect(dbapi_conn: Any, _conn_record: Any) -> None:
            cursor = dbapi_conn.cursor()
            try:
                cursor.execute("SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY")
                cursor.execute("SET default_transaction_read_only = on")
            finally:
                cursor.close()

    return engine


def _build_staging_write_engine(db_url: str) -> Engine:
    """Create a dedicated read-write SQLAlchemy engine for the validated Staging target.

    Must never be used for Production. Does not set `default_transaction_read_only=on`.
    """
    return create_engine(
        db_url,
        pool_pre_ping=True,
    )


def _fetch_pg_identity(conn: Connection) -> DbIdentity:
    row = conn.execute(
        text(
            "SELECT current_database(), current_user, "
            "current_setting('transaction_read_only'), "
            "current_setting('neon.project_id', true)"
        )
    ).one()
    return DbIdentity(
        database=str(row[0]),
        user=str(row[1]),
        transaction_read_only=str(row[2]),
        neon_project_id=str(row[3]) if row[3] is not None else None,
    )


def _assert_readonly_session(conn: Connection, label: str) -> DbIdentity:
    identity = _fetch_pg_identity(conn)
    if identity.transaction_read_only.lower() != "on":
        raise CatalogueSyncError(
            f"{label} connection is not in read-only mode "
            f"(transaction_read_only={identity.transaction_read_only!r}). Aborting."
        )
    return identity


def _validate_single_identity(
    identity: DbIdentity,
    label: str,
    expected_db: str,
    expected_user: str,
    expected_project_id: str | None = None,
) -> None:
    if identity.database != expected_db or identity.user != expected_user:
        raise CatalogueSyncError(
            f"{label} identity mismatch: got database={identity.database!r}, "
            f"user={identity.user!r}; expected database={expected_db!r}, "
            f"user={expected_user!r}."
        )
    if expected_project_id and expected_project_id.strip():
        if identity.neon_project_id != expected_project_id.strip():
            raise CatalogueSyncError(
                f"{label} Neon project mismatch: got {identity.neon_project_id!r}, "
                f"expected {expected_project_id.strip()!r}."
            )


def _validate_identities(
    prod_identity: DbIdentity,
    staging_identity: DbIdentity,
    expected_prod_project_id: str | None = None,
    expected_staging_project_id: str | None = None,
) -> None:
    _validate_single_identity(
        prod_identity,
        label="Production",
        expected_db=EXPECTED_PROD_DB,
        expected_user=EXPECTED_PROD_USER,
        expected_project_id=expected_prod_project_id,
    )
    _validate_single_identity(
        staging_identity,
        label="Staging",
        expected_db=EXPECTED_STAGING_DB,
        expected_user=EXPECTED_STAGING_USER,
        expected_project_id=expected_staging_project_id,
    )


def _assert_staging_write_session(
    conn: Connection,
    expected_staging_project_id: str | None = None,
) -> DbIdentity:
    identity = _fetch_pg_identity(conn)
    _validate_single_identity(
        identity,
        label="Staging write",
        expected_db=EXPECTED_STAGING_DB,
        expected_user=EXPECTED_STAGING_USER,
        expected_project_id=expected_staging_project_id,
    )
    if identity.transaction_read_only.lower() != "off":
        raise CatalogueSyncError(
            "Staging write connection is unexpectedly read-only "
            f"(transaction_read_only={identity.transaction_read_only!r}). Aborting."
        )
    return identity


def _inspect_pg_users_columns(conn: Connection, label: str) -> tuple[str, ...]:
    cols = conn.execute(
        text(
            """
            SELECT column_name
            FROM information_schema.columns
            WHERE table_schema = 'public' AND table_name = 'users'
            ORDER BY ordinal_position
            """
        )
    ).scalars().all()
    actual_cols = tuple(str(c) for c in cols)
    if set(actual_cols) != set(USER_MODEL_COLUMNS) or len(actual_cols) != len(USER_MODEL_COLUMNS):
        raise CatalogueSyncError(
            f"{label} table 'users' columns {actual_cols} do not match "
            f"SQLAlchemy User model columns {USER_MODEL_COLUMNS}."
        )
    return actual_cols


def _inspect_pg_schema(conn: Connection, label: str) -> dict[str, Any]:
    """Inspect PostgreSQL columns, constraints, indexes, triggers, and sequences."""
    schema_info: dict[str, Any] = {}
    for table_name in CATALOGUE_TABLES:
        cols = conn.execute(
            text(
                """
                SELECT column_name, data_type, udt_name, is_nullable, column_default,
                       character_maximum_length, numeric_precision, numeric_scale
                FROM information_schema.columns
                WHERE table_schema = 'public' AND table_name = :table_name
                ORDER BY ordinal_position
                """
            ),
            {"table_name": table_name},
        ).mappings().all()

        actual_col_names = tuple(row["column_name"] for row in cols)
        expected_transfer_cols = TRANSFER_COLUMNS[table_name]
        if (
            set(actual_col_names) != set(expected_transfer_cols)
            or len(actual_col_names) != len(expected_transfer_cols)
        ):
            raise CatalogueSyncError(
                f"{label} table '{table_name}' columns {actual_col_names} do not match "
                f"expected column set {expected_transfer_cols}."
            )

        if label == "Production":
            expected_physical = EXPECTED_PROD_SCHEMA_COLUMNS[table_name]
            if actual_col_names != expected_physical:
                raise CatalogueSyncError(
                    f"Production table '{table_name}' physical column order {actual_col_names} "
                    f"does not match expected {expected_physical}."
                )

        constraints = conn.execute(
            text(
                """
                SELECT conname, contype, pg_get_constraintdef(oid) AS definition
                FROM pg_constraint
                WHERE conrelid = (:table_ref)::regclass
                ORDER BY conname
                """
            ),
            {"table_ref": f"public.{table_name}"},
        ).mappings().all()

        indexes = conn.execute(
            text(
                """
                SELECT indexname, indexdef
                FROM pg_indexes
                WHERE schemaname = 'public' AND tablename = :table_name
                ORDER BY indexname
                """
            ),
            {"table_name": table_name},
        ).mappings().all()

        triggers = conn.execute(
            text(
                """
                SELECT tgname, pg_get_triggerdef(oid) AS definition
                FROM pg_trigger
                WHERE tgrelid = (:table_ref)::regclass AND NOT tgisinternal
                ORDER BY tgname
                """
            ),
            {"table_ref": f"public.{table_name}"},
        ).mappings().all()

        seq_name = conn.execute(
            text("SELECT pg_get_serial_sequence(:table_ref, 'id')"),
            {"table_ref": f"public.{table_name}"},
        ).scalar_one()

        if not seq_name or not _SAFE_IDENTIFIER_RE.match(str(seq_name)):
            raise CatalogueSyncError(
                f"{label} table '{table_name}' has missing or invalid serial/identity sequence for 'id'."
            )

        seq_def_row = conn.execute(
            text(
                """
                SELECT seqtypid::regtype::text AS data_type,
                       seqstart AS start_value,
                       seqmin AS min_value,
                       seqmax AS max_value,
                       seqincrement AS increment_by,
                       seqcycle AS cycle
                FROM pg_sequence
                WHERE seqrelid = (:seq_name)::regclass
                """
            ),
            {"seq_name": str(seq_name)},
        ).mappings().one()

        schema_info[table_name] = {
            "columns": [dict(r) for r in cols],
            "constraints": [dict(r) for r in constraints],
            "indexes": [dict(r) for r in indexes],
            "triggers": [dict(r) for r in triggers],
            "sequence": str(seq_name),
            "sequence_def": dict(seq_def_row),
        }

    return schema_info


def _normalize_column_signature(col: dict[str, Any]) -> tuple[Any, ...]:
    return (
        col.get("column_name"),
        col.get("data_type"),
        col.get("udt_name"),
        col.get("is_nullable"),
        col.get("column_default"),
        col.get("character_maximum_length"),
        col.get("numeric_precision"),
        col.get("numeric_scale"),
    )


def _compare_schemas(
    prod_schema: dict[str, Any],
    staging_schema: dict[str, Any],
) -> None:
    """Verify columns (order-independent), defaults, constraints, indexes, triggers, and sequences."""
    for table_name in CATALOGUE_TABLES:
        prod_cols = sorted(
            (_normalize_column_signature(c) for c in prod_schema[table_name]["columns"]),
            key=lambda item: str(item[0]),
        )
        staging_cols = sorted(
            (_normalize_column_signature(c) for c in staging_schema[table_name]["columns"]),
            key=lambda item: str(item[0]),
        )
        if prod_cols != staging_cols:
            raise CatalogueSyncError(
                f"Column/default schema mismatch on '{table_name}' between Production and Staging.\n"
                f"Production: {prod_cols}\nStaging:    {staging_cols}"
            )

        prod_constraints = sorted(
            (
                c["conname"],
                c["contype"],
                c["definition"],
            )
            for c in prod_schema[table_name].get("constraints", [])
        )
        staging_constraints = sorted(
            (
                c["conname"],
                c["contype"],
                c["definition"],
            )
            for c in staging_schema[table_name].get("constraints", [])
        )
        if prod_constraints != staging_constraints:
            raise CatalogueSyncError(
                f"Constraint mismatch on '{table_name}' between Production and Staging.\n"
                f"Production: {prod_constraints}\nStaging:    {staging_constraints}"
            )

        prod_indexes = sorted(
            (i["indexname"], i["indexdef"])
            for i in prod_schema[table_name].get("indexes", [])
        )
        staging_indexes = sorted(
            (i["indexname"], i["indexdef"])
            for i in staging_schema[table_name].get("indexes", [])
        )
        if prod_indexes != staging_indexes:
            raise CatalogueSyncError(
                f"Index mismatch on '{table_name}' between Production and Staging.\n"
                f"Production: {prod_indexes}\nStaging:    {staging_indexes}"
            )

        prod_triggers = sorted(
            (t["tgname"], t["definition"])
            for t in prod_schema[table_name].get("triggers", [])
        )
        staging_triggers = sorted(
            (t["tgname"], t["definition"])
            for t in staging_schema[table_name].get("triggers", [])
        )
        if prod_triggers != staging_triggers:
            raise CatalogueSyncError(
                f"Trigger mismatch on '{table_name}' between Production and Staging.\n"
                f"Production: {prod_triggers}\nStaging:    {staging_triggers}"
            )

        if prod_schema[table_name].get("sequence") != staging_schema[table_name].get("sequence"):
            raise CatalogueSyncError(
                f"Sequence name mismatch on '{table_name}': "
                f"Production={prod_schema[table_name].get('sequence')!r}, "
                f"Staging={staging_schema[table_name].get('sequence')!r}."
            )

        if prod_schema[table_name].get("sequence_def") != staging_schema[table_name].get("sequence_def"):
            raise CatalogueSyncError(
                f"Sequence definition mismatch on '{table_name}': "
                f"Production={prod_schema[table_name].get('sequence_def')!r}, "
                f"Staging={staging_schema[table_name].get('sequence_def')!r}."
            )


def _get_all_table_map() -> dict[str, Table]:
    return {
        "product_categories": ProductCategory.__table__,
        "products": Product.__table__,
        "catalogue_import_audit": CatalogueImportAudit.__table__,
        "users": User.__table__,
    }


def _fetch_table_rows(
    conn: Connection,
    table_name: str,
    columns: tuple[str, ...],
) -> list[dict[str, Any]]:
    table = _get_all_table_map()[table_name]
    stmt = select(*(table.c[col] for col in columns)).order_by(table.c.id.asc())
    rows = conn.execute(stmt).mappings().all()
    return [dict(row) for row in rows]


def _fetch_table_counts(conn: Connection, table_names: tuple[str, ...]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for table_name in table_names:
        counts[table_name] = int(
            conn.execute(text(f"SELECT COUNT(*) FROM {table_name}")).scalar_one()
        )
    return counts


def _fetch_pg_sequence_states(
    conn: Connection,
    staging_schema: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    states: dict[str, dict[str, Any]] = {}
    for table_name in CATALOGUE_TABLES:
        seq_name = str(staging_schema[table_name]["sequence"])
        if not _SAFE_IDENTIFIER_RE.match(seq_name):
            raise CatalogueSyncError(f"Unsafe sequence identifier: {seq_name!r}")
        row = conn.execute(
            text(f"SELECT last_value, is_called FROM {seq_name}")
        ).mappings().one()
        states[table_name] = {
            "sequence": seq_name,
            "last_value": int(row["last_value"]),
            "is_called": bool(row["is_called"]),
        }
    return states


def _summarize_products(products: list[dict[str, Any]]) -> dict[str, Any]:
    vehicle_counts = Counter(row["vehicle_type"] for row in products)
    null_price_count = sum(1 for row in products if row["price"] is None)
    code_counts = Counter(row["product_code"] for row in products)
    duplicate_groups = sum(1 for count in code_counts.values() if count > 1)
    return {
        "total": len(products),
        "2-Wheeler": vehicle_counts.get("2-Wheeler", 0),
        "3-Wheeler": vehicle_counts.get("3-Wheeler", 0),
        "Both": vehicle_counts.get("Both", 0),
        "null_price_count": null_price_count,
        "duplicate_product_code_groups": duplicate_groups,
        "product_code_histogram": code_counts,
    }


def _verify_production_export_counts(
    prod_data: dict[str, list[dict[str, Any]]],
    skip_expected_count_check: bool = False,
) -> dict[str, Any]:
    summary = _summarize_products(prod_data["products"])
    counts = {name: len(rows) for name, rows in prod_data.items()}

    if not skip_expected_count_check:
        for table_name, expected in EXPECTED_PROD_COUNTS.items():
            if counts[table_name] != expected:
                raise CatalogueSyncError(
                    f"Unexpected Production count for '{table_name}': "
                    f"got {counts[table_name]}, expected {expected}."
                )
        if summary["2-Wheeler"] != EXPECTED_PROD_2W_COUNT:
            raise CatalogueSyncError(
                f"Unexpected 2-Wheeler product count: got {summary['2-Wheeler']}, "
                f"expected {EXPECTED_PROD_2W_COUNT}."
            )
        if summary["3-Wheeler"] != EXPECTED_PROD_3W_COUNT:
            raise CatalogueSyncError(
                f"Unexpected 3-Wheeler product count: got {summary['3-Wheeler']}, "
                f"expected {EXPECTED_PROD_3W_COUNT}."
            )
        if summary["null_price_count"] != EXPECTED_PROD_NULL_PRICE_COUNT:
            raise CatalogueSyncError(
                f"Unexpected NULL price product count: got {summary['null_price_count']}, "
                f"expected {EXPECTED_PROD_NULL_PRICE_COUNT}."
            )
        if summary["duplicate_product_code_groups"] != EXPECTED_PROD_DUPLICATE_CODE_GROUPS:
            raise CatalogueSyncError(
                f"Unexpected duplicate product_code group count: "
                f"got {summary['duplicate_product_code_groups']}, "
                f"expected {EXPECTED_PROD_DUPLICATE_CODE_GROUPS}."
            )

    category_ids = {row["id"] for row in prod_data["product_categories"]}
    orphan_products = [
        row["id"] for row in prod_data["products"] if row["category_id"] not in category_ids
    ]
    if orphan_products:
        raise CatalogueSyncError(
            f"Production export has orphan products with missing category_id: {orphan_products[:10]}"
        )

    return {
        "counts": counts,
        "product_summary": {
            k: v for k, v in summary.items() if k != "product_code_histogram"
        },
    }


def _json_encode_value(value: Any) -> Any:
    if isinstance(value, Decimal):
        return {"__type__": "Decimal", "value": str(value)}
    if isinstance(value, datetime):
        return {"__type__": "datetime", "value": value.isoformat()}
    return value


def _serialize_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{k: _json_encode_value(v) for k, v in row.items()} for row in rows]


def _compute_serialized_table_checksum(serialized_rows: list[dict[str, Any]]) -> str:
    canonical = json.dumps(
        serialized_rows,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _build_table_integrity_metadata(
    serialized_tables: dict[str, list[dict[str, Any]]],
) -> dict[str, dict[str, Any]]:
    return {
        table_name: {
            "record_count": len(rows),
            "sha256": _compute_serialized_table_checksum(rows),
        }
        for table_name, rows in serialized_tables.items()
    }


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    tmp_path = path.with_suffix(".json.tmp")
    content = json.dumps(payload, indent=2)
    with tmp_path.open("w", encoding="utf-8") as fh:
        fh.write(content)
        fh.flush()
        os.fsync(fh.fileno())
    tmp_path.replace(path)


def _write_local_backups(
    backup_dir: Path,
    prod_data: dict[str, list[dict[str, Any]]],
    staging_catalogue_data: dict[str, list[dict[str, Any]]],
    prod_summary: dict[str, Any],
    staging_user_count: int,
    staging_dependent_counts: dict[str, int],
    pre_sync_sequences: dict[str, dict[str, Any]],
) -> Path:
    backup_dir.mkdir(parents=True, exist_ok=True)

    prod_serialized = {
        table_name: _serialize_rows(rows)
        for table_name, rows in prod_data.items()
    }
    prod_payload = {
        "exported_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_database": EXPECTED_PROD_DB,
        "summary": prod_summary,
        "table_integrity": _build_table_integrity_metadata(prod_serialized),
        "tables": prod_serialized,
    }
    _atomic_write_json(backup_dir / "production_export.json", prod_payload)

    staging_serialized = {
        table_name: _serialize_rows(rows)
        for table_name, rows in staging_catalogue_data.items()
    }
    staging_payload = {
        "backed_up_at_utc": datetime.now(timezone.utc).isoformat(),
        "target_database": EXPECTED_STAGING_DB,
        "staging_user_count": staging_user_count,
        "staging_dependent_counts": staging_dependent_counts,
        "pre_sync_sequences": pre_sync_sequences,
        "table_integrity": _build_table_integrity_metadata(staging_serialized),
        "tables": staging_serialized,
    }
    _atomic_write_json(backup_dir / "staging_pre_sync_backup.json", staging_payload)

    return backup_dir


def _validate_local_backups(
    backup_dir: Path,
    prod_data: dict[str, list[dict[str, Any]]],
    staging_catalogue_data: dict[str, list[dict[str, Any]]],
    secrets: tuple[str | None, ...] = (),
) -> None:
    secret_tokens = _collect_secret_tokens(secrets)
    files_to_check = (
        ("production_export.json", prod_data),
        ("staging_pre_sync_backup.json", staging_catalogue_data),
    )

    for filename, expected_data in files_to_check:
        file_path = backup_dir / filename
        if not file_path.is_file() or file_path.stat().st_size == 0:
            raise CatalogueSyncError(
                f"Backup validation failed: '{file_path}' is missing or empty."
            )

        raw_text = file_path.read_text(encoding="utf-8")
        for token in secret_tokens:
            if token in raw_text:
                raise CatalogueSyncError(
                    f"Backup validation failed: sensitive credential or URL found in '{filename}'."
                )
        if "postgresql://" in raw_text or "postgres://" in raw_text:
            raise CatalogueSyncError(
                f"Backup validation failed: database connection URI found in '{filename}'."
            )

        try:
            parsed = json.loads(raw_text)
        except json.JSONDecodeError as exc:
            raise CatalogueSyncError(
                f"Backup validation failed: '{filename}' is not valid JSON."
            ) from exc

        tables = parsed.get("tables")
        integrity = parsed.get("table_integrity")
        if not isinstance(tables, dict) or not isinstance(integrity, dict):
            raise CatalogueSyncError(
                f"Backup validation failed: '{filename}' missing 'tables' or 'table_integrity'."
            )

        for table_name in CATALOGUE_TABLES:
            if table_name not in tables or table_name not in integrity:
                raise CatalogueSyncError(
                    f"Backup validation failed: '{filename}' missing table '{table_name}'."
                )
            rows = tables[table_name]
            meta = integrity[table_name]
            expected_count = len(expected_data[table_name])
            if not isinstance(rows, list) or len(rows) != expected_count:
                raise CatalogueSyncError(
                    f"Backup validation failed: '{filename}' table '{table_name}' count "
                    f"mismatch (expected {expected_count})."
                )
            if meta.get("record_count") != expected_count:
                raise CatalogueSyncError(
                    f"Backup validation failed: '{filename}' table '{table_name}' "
                    "integrity record_count mismatch."
                )
            actual_checksum = _compute_serialized_table_checksum(rows)
            if meta.get("sha256") != actual_checksum:
                raise CatalogueSyncError(
                    f"Backup validation failed: '{filename}' table '{table_name}' "
                    "checksum mismatch."
                )


def _normalize_value_for_comparison(value: Any) -> Any:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
    return value


def _assert_rows_equal(
    expected_rows: list[dict[str, Any]],
    actual_rows: list[dict[str, Any]],
    table_name: str,
    columns: tuple[str, ...],
    redacted_columns: frozenset[str] = frozenset(),
) -> None:
    if len(actual_rows) != len(expected_rows):
        raise CatalogueSyncError(
            f"Row count mismatch after insert for '{table_name}': "
            f"expected {len(expected_rows)}, got {len(actual_rows)}."
        )

    for idx, (exp, act) in enumerate(zip(expected_rows, actual_rows)):
        for col in columns:
            exp_val = _normalize_value_for_comparison(exp[col])
            act_val = _normalize_value_for_comparison(act[col])
            if type(exp_val) is not type(act_val) or exp_val != act_val:
                if col in redacted_columns:
                    raise CatalogueSyncError(
                        f"Field mismatch in '{table_name}' at row index {idx} "
                        f"(id={exp.get('id')}), column '{col}': <REDACTED>."
                    )
                raise CatalogueSyncError(
                    f"Field mismatch in '{table_name}' at row index {idx} "
                    f"(id={exp.get('id')}), column '{col}': "
                    f"expected {exp_val!r} ({type(exp_val).__name__}), "
                    f"got {act_val!r} ({type(act_val).__name__})."
                )


def _get_model_table_map() -> dict[str, Table]:
    return {
        "product_categories": ProductCategory.__table__,
        "products": Product.__table__,
        "catalogue_import_audit": CatalogueImportAudit.__table__,
    }


def _insert_table_rows(
    conn: Connection,
    table: Table,
    rows: list[dict[str, Any]],
    columns: tuple[str, ...],
) -> None:
    if not rows:
        return
    # Insert in dependency order preserving explicit primary key IDs and
    # explicit column names regardless of physical PostgreSQL column order.
    ordered_rows = [{col: row[col] for col in columns} for row in rows]
    conn.execute(insert(table), ordered_rows)


def _update_pg_sequences(
    conn: Connection,
    staging_schema: dict[str, Any],
) -> dict[str, int]:
    """Advance PostgreSQL sequences safely without ever lowering high-water marks.

    Note: PostgreSQL `setval()` is non-transactional and persists even if the
    surrounding transaction rolls back. Call this only after all row/FK/user
    validations pass.
    """
    updated: dict[str, int] = {}
    for table_name in CATALOGUE_TABLES:
        seq_name = str(staging_schema[table_name]["sequence"])
        if not _SAFE_IDENTIFIER_RE.match(seq_name):
            raise CatalogueSyncError(f"Unsafe sequence identifier: {seq_name!r}")

        max_id = int(
            conn.execute(text(f"SELECT COALESCE(MAX(id), 0) FROM {table_name}")).scalar_one()
        )
        cur_row = conn.execute(
            text(f"SELECT last_value, is_called FROM {seq_name}")
        ).mappings().one()
        cur_last_val = int(cur_row["last_value"])
        cur_is_called = bool(cur_row["is_called"])
        increment_by = int(
            staging_schema[table_name].get("sequence_def", {}).get("increment_by", 1)
        )
        next_val = cur_last_val + increment_by if cur_is_called else cur_last_val

        if max_id > 0 and next_val <= max_id:
            conn.execute(
                text("SELECT setval(CAST(:seq_name AS regclass), :max_id, true)"),
                {"seq_name": seq_name, "max_id": max_id},
            )
            expected_last_val = max_id
            expected_is_called = True
            verify_row = conn.execute(
                text(f"SELECT last_value, is_called FROM {seq_name}")
            ).mappings().one()
            last_val = int(verify_row["last_value"])
            is_called = bool(verify_row["is_called"])
            if last_val != expected_last_val or is_called is not expected_is_called:
                raise CatalogueSyncError(
                    f"Sequence '{seq_name}' state mismatch: expected "
                    f"(last_value={expected_last_val}, is_called={expected_is_called}), "
                    f"got (last_value={last_val}, is_called={is_called})."
                )
        else:
            # Either the table is empty or the sequence's next generated value is
            # already strictly greater than MAX(id). Preserve the existing state.
            last_val = cur_last_val

        updated[table_name] = last_val
    return updated


def _restore_pg_sequences(
    conn: Connection,
    pre_sync_sequences: dict[str, dict[str, Any]],
) -> None:
    """Best-effort restoration of pre-sync sequence states after a post-setval failure.

    Never lowers a sequence: if the current sequence's next generated value is
    already greater than or equal to the snapshot's next generated value, it is
    preserved without calling `setval()`.
    """
    for table_name in CATALOGUE_TABLES:
        state = pre_sync_sequences.get(table_name)
        if not state:
            continue
        seq_name = str(state["sequence"])
        if not _SAFE_IDENTIFIER_RE.match(seq_name):
            raise CatalogueSyncError(f"Unsafe sequence identifier: {seq_name!r}")

        expected_last_val = int(state["last_value"])
        expected_is_called = bool(state["is_called"])
        increment_by = int(state.get("increment_by", 1))

        cur_row = conn.execute(
            text(f"SELECT last_value, is_called FROM {seq_name}")
        ).mappings().one()
        cur_last_val = int(cur_row["last_value"])
        cur_is_called = bool(cur_row["is_called"])

        cur_next_val = cur_last_val + increment_by if cur_is_called else cur_last_val
        snap_next_val = (
            expected_last_val + increment_by if expected_is_called else expected_last_val
        )

        if cur_next_val >= snap_next_val:
            continue

        conn.execute(
            text("SELECT setval(CAST(:seq_name AS regclass), :last_value, :is_called)"),
            {
                "seq_name": seq_name,
                "last_value": expected_last_val,
                "is_called": expected_is_called,
            },
        )
        seq_row = conn.execute(
            text(f"SELECT last_value, is_called FROM {seq_name}")
        ).mappings().one()
        actual_last_val = int(seq_row["last_value"])
        actual_is_called = bool(seq_row["is_called"])
        if actual_last_val != expected_last_val or actual_is_called is not expected_is_called:
            raise CatalogueSyncError(
                f"Sequence '{seq_name}' restoration mismatch: expected "
                f"(last_value={expected_last_val}, is_called={expected_is_called}), "
                f"got (last_value={actual_last_val}, is_called={actual_is_called})."
            )


def _validate_post_insert(
    conn: Connection,
    prod_data: dict[str, list[dict[str, Any]]],
    pre_sync_users: list[dict[str, Any]],
    user_columns: tuple[str, ...],
) -> None:
    # 1. Exact row count & field-by-field equality for all three catalogue tables
    for table_name in CATALOGUE_TABLES:
        actual_rows = _fetch_table_rows(conn, table_name, TRANSFER_COLUMNS[table_name])
        _assert_rows_equal(
            expected_rows=prod_data[table_name],
            actual_rows=actual_rows,
            table_name=table_name,
            columns=TRANSFER_COLUMNS[table_name],
        )

    # 2. Duplicate product_code groups, NULL prices, vehicle types, FK consistency
    staging_products = _fetch_table_rows(conn, "products", TRANSFER_COLUMNS["products"])
    prod_summary = _summarize_products(prod_data["products"])
    staging_summary = _summarize_products(staging_products)

    if staging_summary["product_code_histogram"] != prod_summary["product_code_histogram"]:
        raise CatalogueSyncError("Duplicate product_code distribution mismatch after insert.")
    if staging_summary["null_price_count"] != prod_summary["null_price_count"]:
        raise CatalogueSyncError("NULL price product count mismatch after insert.")
    if (
        staging_summary["2-Wheeler"] != prod_summary["2-Wheeler"]
        or staging_summary["3-Wheeler"] != prod_summary["3-Wheeler"]
    ):
        raise CatalogueSyncError("Vehicle type breakdown mismatch after insert.")

    orphan_count = int(
        conn.execute(
            text(
                """
                SELECT COUNT(*)
                FROM products p
                LEFT JOIN product_categories c ON c.id = p.category_id
                WHERE c.id IS NULL
                """
            )
        ).scalar_one()
    )
    if orphan_count != 0:
        raise CatalogueSyncError(
            f"Foreign-key consistency check failed: {orphan_count} orphan products found."
        )

    # 3. Verify all Staging users and all User columns remain completely unchanged
    post_sync_users = _fetch_table_rows(conn, User.__tablename__, user_columns)
    _assert_rows_equal(
        expected_rows=pre_sync_users,
        actual_rows=post_sync_users,
        table_name=User.__tablename__,
        columns=user_columns,
        redacted_columns=SENSITIVE_USER_COLUMNS,
    )


def _print_preflight_report(report: dict[str, Any]) -> None:
    prod_id: DbIdentity = report["prod_identity"]
    staging_id: DbIdentity = report["staging_identity"]
    lines = [
        "Preflight checks completed.",
        (
            f"  Production identity verified : database={prod_id.database}, "
            f"user={prod_id.user}, transaction_read_only={prod_id.transaction_read_only}"
            + (
                f", neon_project_id={prod_id.neon_project_id}"
                if prod_id.neon_project_id
                else ""
            )
        ),
        (
            f"  Staging identity verified    : database={staging_id.database}, "
            f"user={staging_id.user}, transaction_read_only={staging_id.transaction_read_only}"
            + (
                f", neon_project_id={staging_id.neon_project_id}"
                if staging_id.neon_project_id
                else ""
            )
        ),
        f"  Production catalogue counts  : {report['prod_counts']}",
        f"  Staging catalogue counts     : {report['staging_counts']}",
        f"  Staging dependent counts     : {report['staging_dependent_counts']}",
        f"  Staging existing user count  : {report['staging_user_count']}",
        (
            f"  Schema comparison            : {report['schema_comparison']} "
            "(Production and Staging schemas match)"
        ),
        "  Expected sequences & states  :",
    ]
    for table_name in CATALOGUE_TABLES:
        seq_info = report["sequences"][table_name]
        lines.append(
            f"    - {table_name}: {seq_info['sequence']} "
            f"(last_value={seq_info['last_value']}, is_called={seq_info['is_called']})"
        )
    lines.extend(
        [
            "  Local backup requirement     : acknowledged, NOT performed in --preflight-only mode",
            "  Database writes/sequence mods: NONE (no database writes or sequence modifications occurred)",
            f"  Status                       : {report['status']}",
        ]
    )
    print("\n".join(lines))


def run_sync(
    prod_url: str | None,
    staging_url: str | None,
    expected_prod_host: str | None,
    expected_staging_host: str | None,
    expected_prod_project_id: str | None = None,
    expected_staging_project_id: str | None = None,
    backup_base_dir: Path = DEFAULT_BACKUP_BASE_DIR,
    allow_nonempty_staging: bool = False,
    skip_expected_count_check: bool = False,
    preflight_only: bool = False,
) -> Path | dict[str, Any]:
    """Execute the Production-to-Staging catalogue transfer (or read-only preflight)."""
    if preflight_only and skip_expected_count_check:
        raise CatalogueSyncError(
            "--preflight-only cannot be combined with --skip-expected-count-check; "
            "preflight must always validate Production baseline counts."
        )

    clean_prod_url, clean_staging_url, _, _ = _validate_connection_urls(
        prod_url=prod_url,
        staging_url=staging_url,
        expected_prod_host=expected_prod_host,
        expected_staging_host=expected_staging_host,
    )

    prod_engine = _build_readonly_engine(clean_prod_url)
    staging_ro_engine = _build_readonly_engine(clean_staging_url)
    staging_write_engine: Engine | None = None

    try:
        # Step 1: Read-only inspection & export from Production
        with prod_engine.connect() as prod_conn:
            prod_trans = prod_conn.begin()
            try:
                prod_conn.execute(text("SET TRANSACTION READ ONLY"))
                prod_identity = _assert_readonly_session(prod_conn, "Production")
                prod_schema = _inspect_pg_schema(prod_conn, "Production")
                prod_data = {
                    table_name: _fetch_table_rows(
                        prod_conn, table_name, TRANSFER_COLUMNS[table_name]
                    )
                    for table_name in CATALOGUE_TABLES
                }
            finally:
                prod_trans.rollback()

        prod_summary = _verify_production_export_counts(
            prod_data,
            skip_expected_count_check=False if preflight_only else skip_expected_count_check,
        )

        # Step 2: Read-only inspection & pre-sync backup of Staging
        with staging_ro_engine.connect() as staging_ro_conn:
            staging_ro_trans = staging_ro_conn.begin()
            try:
                staging_ro_conn.execute(text("SET TRANSACTION READ ONLY"))
                staging_identity = _assert_readonly_session(staging_ro_conn, "Staging")
                _validate_identities(
                    prod_identity,
                    staging_identity,
                    expected_prod_project_id=expected_prod_project_id,
                    expected_staging_project_id=expected_staging_project_id,
                )
                staging_schema = _inspect_pg_schema(staging_ro_conn, "Staging")
                _compare_schemas(prod_schema, staging_schema)
                staging_user_columns = _inspect_pg_users_columns(staging_ro_conn, "Staging")

                staging_catalogue_data = {
                    table_name: _fetch_table_rows(
                        staging_ro_conn, table_name, TRANSFER_COLUMNS[table_name]
                    )
                    for table_name in CATALOGUE_TABLES
                }
                staging_counts = {
                    name: len(rows) for name, rows in staging_catalogue_data.items()
                }
                staging_dependent_counts = _fetch_table_counts(
                    staging_ro_conn, DEPENDENT_TABLES
                )
                pre_sync_users = _fetch_table_rows(
                    staging_ro_conn, User.__tablename__, staging_user_columns
                )
                pre_sync_sequences = _fetch_pg_sequence_states(
                    staging_ro_conn, staging_schema
                )
            finally:
                staging_ro_trans.rollback()

        if len(pre_sync_users) != EXPECTED_STAGING_USER_COUNT:
            raise CatalogueSyncError(
                f"Expected {EXPECTED_STAGING_USER_COUNT} Staging users before sync, "
                f"found {len(pre_sync_users)}."
            )

        nonempty_tables = {k: v for k, v in staging_counts.items() if v > 0}
        if nonempty_tables and (preflight_only or not allow_nonempty_staging):
            if preflight_only:
                raise CatalogueSyncError(
                    f"Staging catalogue tables are not empty ({nonempty_tables}). "
                    "Preflight requires empty Staging catalogue tables."
                )
            raise CatalogueSyncError(
                f"Staging catalogue tables are not empty ({nonempty_tables}). "
                "Pass --allow-nonempty-staging to override. Existing rows are never overwritten."
            )

        if preflight_only:
            preflight_report: dict[str, Any] = {
                "status": "PREFLIGHT PASSED — READY FOR MANUAL TRANSFER AUTHORIZATION",
                "prod_identity": prod_identity,
                "staging_identity": staging_identity,
                "prod_counts": prod_summary["counts"],
                "prod_product_summary": prod_summary["product_summary"],
                "staging_counts": staging_counts,
                "staging_dependent_counts": staging_dependent_counts,
                "staging_user_count": len(pre_sync_users),
                "schema_comparison": "PASSED",
                "sequences": pre_sync_sequences,
                "backup_performed": False,
                "writes_performed": False,
            }
            _print_preflight_report(preflight_report)
            return preflight_report

        # Step 3: Save and validate timestamped local backups before any write
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        backup_dir = _write_local_backups(
            backup_dir=backup_base_dir / f"catalogue_sync_{timestamp}",
            prod_data=prod_data,
            staging_catalogue_data=staging_catalogue_data,
            prod_summary=prod_summary,
            staging_user_count=len(pre_sync_users),
            staging_dependent_counts=staging_dependent_counts,
            pre_sync_sequences=pre_sync_sequences,
        )
        _validate_local_backups(
            backup_dir=backup_dir,
            prod_data=prod_data,
            staging_catalogue_data=staging_catalogue_data,
            secrets=(clean_prod_url, clean_staging_url),
        )

        # Step 4: Dedicated Staging write transaction (only after backups & identities pass)
        staging_write_engine = _build_staging_write_engine(clean_staging_url)
        table_map = _get_model_table_map()
        sequences_touched = False
        commit_attempted = False
        with staging_write_engine.connect() as write_conn:
            trans = write_conn.begin()
            try:
                _assert_staging_write_session(
                    write_conn,
                    expected_staging_project_id=expected_staging_project_id,
                )

                for table_name in CATALOGUE_TABLES:
                    _insert_table_rows(
                        write_conn,
                        table_map[table_name],
                        prod_data[table_name],
                        TRANSFER_COLUMNS[table_name],
                    )

                # Validate all rows, counts, FKs, and users BEFORE touching sequences
                _validate_post_insert(
                    write_conn,
                    prod_data,
                    pre_sync_users,
                    staging_user_columns,
                )

                sequences_touched = True
                updated_sequences = _update_pg_sequences(write_conn, staging_schema)

                commit_attempted = True
                trans.commit()
            except Exception as exc:
                if commit_attempted:
                    # Commit outcome is uncertain (e.g. connection lost after PostgreSQL
                    # committed). Leave sequences at their updated high-water marks;
                    # restoring pre-sync values could cause PK collisions if committed.
                    try:
                        if trans.is_active:
                            trans.rollback()
                    except Exception:
                        pass
                    raise CatalogueSyncError(
                        "Staging commit failed with an uncertain outcome: "
                        f"{_safe_error_message(exc, secrets=(clean_prod_url, clean_staging_url))}. "
                        "PostgreSQL may have already committed the catalogue inserts; "
                        "sequences were intentionally left at their updated high-water marks "
                        "and no automatic retry was performed. Inspect Staging catalogue row "
                        "counts and sequence states before attempting another transfer."
                    ) from None

                rollback_error_msg: str | None = None
                try:
                    trans.rollback()
                except Exception as rb_exc:
                    rollback_error_msg = _safe_error_message(
                        rb_exc, secrets=(clean_prod_url, clean_staging_url)
                    )

                restore_error_msg: str | None = None
                if sequences_touched:
                    try:
                        with staging_write_engine.begin() as restore_conn:
                            _restore_pg_sequences(restore_conn, pre_sync_sequences)
                    except Exception as restore_exc:
                        restore_error_msg = _safe_error_message(
                            restore_exc, secrets=(clean_prod_url, clean_staging_url)
                        )

                if rollback_error_msg or restore_error_msg:
                    details: list[str] = []
                    if rollback_error_msg:
                        details.append(f"rollback failed: {rollback_error_msg}")
                    if restore_error_msg:
                        details.append(
                            f"sequence restoration failed: {restore_error_msg}; "
                            f"restore manually from {backup_dir / 'staging_pre_sync_backup.json'}"
                        )
                    raise CatalogueSyncError(
                        f"{_safe_error_message(exc, secrets=(clean_prod_url, clean_staging_url))} "
                        f"(WARNING: {'; '.join(details)})"
                    ) from None
                raise

        print(
            "Catalogue sync completed successfully.\n"
            f"  Backup directory : {backup_dir}\n"
            f"  Imported counts  : {prod_summary['counts']}\n"
            f"  Updated sequences: {updated_sequences}\n"
            f"  Staging users    : {len(pre_sync_users)} (verified unchanged)"
        )
        return backup_dir

    except CatalogueSyncError:
        raise
    except Exception as exc:
        raise CatalogueSyncError(
            _safe_error_message(exc, secrets=(clean_prod_url, clean_staging_url))
        ) from None
    finally:
        prod_engine.dispose()
        staging_ro_engine.dispose()
        if staging_write_engine is not None:
            staging_write_engine.dispose()


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "One-time Production-to-Staging catalogue transfer for Score_App "
            "(product_categories, products, catalogue_import_audit)."
        )
    )
    parser.add_argument(
        "--allow-nonempty-staging",
        action="store_true",
        default=False,
        help=(
            "Allow proceeding when Staging catalogue tables already contain rows. "
            "Never truncates, deletes, or overwrites existing data."
        ),
    )
    parser.add_argument(
        "--skip-expected-count-check",
        action="store_true",
        default=False,
        help="Skip assertion against the verified baseline Production counts.",
    )
    parser.add_argument(
        "--backup-dir",
        type=Path,
        default=DEFAULT_BACKUP_BASE_DIR,
        help=f"Base directory for local JSON backups (default: {DEFAULT_BACKUP_BASE_DIR}).",
    )
    parser.add_argument(
        "--preflight-only",
        action="store_true",
        default=False,
        help=(
            "Run all connection, identity, schema, count, and safety checks in "
            "strictly read-only mode without creating backups or modifying any database."
        ),
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    prod_url = os.environ.get("PRODUCTION_CATALOGUE_READONLY_URL")
    staging_url = os.environ.get("STAGING_DATABASE_URL")
    expected_prod_host = os.environ.get("PRODUCTION_EXPECTED_HOST")
    expected_staging_host = os.environ.get("STAGING_EXPECTED_HOST")
    expected_prod_project_id = os.environ.get("PRODUCTION_EXPECTED_PROJECT_ID")
    expected_staging_project_id = os.environ.get("STAGING_EXPECTED_PROJECT_ID")
    try:
        run_sync(
            prod_url=prod_url,
            staging_url=staging_url,
            expected_prod_host=expected_prod_host,
            expected_staging_host=expected_staging_host,
            expected_prod_project_id=expected_prod_project_id,
            expected_staging_project_id=expected_staging_project_id,
            backup_base_dir=args.backup_dir,
            allow_nonempty_staging=args.allow_nonempty_staging,
            skip_expected_count_check=args.skip_expected_count_check,
            preflight_only=args.preflight_only,
        )
        return 0
    except CatalogueSyncError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
