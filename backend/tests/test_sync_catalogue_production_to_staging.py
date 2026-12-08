from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection

from app.db.base import Base
from app.models import (
    CatalogueImportAudit,
    Order,
    OrderItem,
    Product,
    ProductCategory,
    QrBatch,
    QrCode,
    StockRequestItem,
    User,
)
from scripts import sync_catalogue_production_to_staging as sync_script


PROD_HOST = "ep-prod-123.us-east-2.aws.neon.tech"
STAGING_HOST = "ep-staging-456.us-east-2.aws.neon.tech"
PROD_URL = f"postgresql://catalogue_audit_reader:test_prod_secret_pw@{PROD_HOST}/score_app_db"
STAGING_URL = f"postgresql://neondb_owner:test_staging_secret_pw@{STAGING_HOST}/neondb"


def _create_sqlite_engine(db_path: Path, products_prod_physical_order: bool = False):
    engine = create_engine(
        f"sqlite:///{db_path}",
        connect_args={"check_same_thread": False},
    )
    tables = [
        User.__table__,
        ProductCategory.__table__,
        CatalogueImportAudit.__table__,
        Order.__table__,
        OrderItem.__table__,
        QrBatch.__table__,
        QrCode.__table__,
        StockRequestItem.__table__,
    ]
    if not products_prod_physical_order:
        tables.insert(2, Product.__table__)
    Base.metadata.create_all(bind=engine, tables=tables)

    if products_prod_physical_order:
        # Create products with Production's physical column order:
        # id, category_id, product_code, name, description, vehicle_type,
        # price, image_url, is_active, package_quantity, list_price
        with engine.begin() as conn:
            conn.execute(
                text(
                    """
                    CREATE TABLE products (
                        id INTEGER NOT NULL PRIMARY KEY,
                        category_id INTEGER NOT NULL REFERENCES product_categories(id),
                        product_code VARCHAR(50) NOT NULL,
                        name VARCHAR(200) NOT NULL,
                        description TEXT,
                        vehicle_type VARCHAR(20) NOT NULL,
                        price NUMERIC(12, 2),
                        image_url VARCHAR(2048),
                        is_active BOOLEAN NOT NULL DEFAULT 1,
                        package_quantity VARCHAR(100),
                        list_price NUMERIC(12, 2)
                    )
                    """
                )
            )
    return engine


def _sample_schema(products_order: tuple[str, ...] | None = None) -> dict[str, dict]:
    orders = {
        "product_categories": sync_script.EXPECTED_PROD_SCHEMA_COLUMNS["product_categories"],
        "products": products_order or sync_script.EXPECTED_PROD_SCHEMA_COLUMNS["products"],
        "catalogue_import_audit": sync_script.EXPECTED_PROD_SCHEMA_COLUMNS["catalogue_import_audit"],
    }
    schema: dict[str, dict] = {}
    for table_name in sync_script.CATALOGUE_TABLES:
        schema[table_name] = {
            "columns": [
                {
                    "column_name": c,
                    "data_type": "x",
                    "udt_name": "x",
                    "is_nullable": "YES",
                    "column_default": None,
                    "character_maximum_length": None,
                    "numeric_precision": None,
                    "numeric_scale": None,
                }
                for c in orders[table_name]
            ],
            "constraints": [
                {"conname": f"{table_name}_pkey", "contype": "p", "definition": "PRIMARY KEY (id)"}
            ],
            "indexes": [
                {
                    "indexname": f"{table_name}_pkey",
                    "indexdef": f"CREATE UNIQUE INDEX {table_name}_pkey ON public.{table_name} USING btree (id)",
                }
            ],
            "triggers": [],
            "sequence": f"public.{table_name}_id_seq",
            "sequence_def": {
                "data_type": "integer",
                "start_value": 1,
                "min_value": 1,
                "max_value": 2147483647,
                "increment_by": 1,
                "cycle": False,
            },
        }
    return schema


def _sample_pre_sync_sequences() -> dict[str, dict]:
    return {
        table_name: {
            "sequence": f"public.{table_name}_id_seq",
            "last_value": 1,
            "is_called": False,
        }
        for table_name in sync_script.CATALOGUE_TABLES
    }


def _seed_staging_users(engine) -> None:
    with engine.begin() as conn:
        for i in range(1, 5):
            conn.execute(
                User.__table__.insert().values(
                    id=i,
                    name=f"User {i}",
                    mobile=f"999999990{i}",
                    password_hash=f"secret_hash_{i}",
                    role="admin" if i == 1 else "customer",
                    is_active=True,
                    created_at=datetime(2026, 1, 1, 10, 0, tzinfo=timezone.utc),
                    session_token=f"secret_token_{i}" if i == 1 else None,
                )
            )


def _seed_prod_catalogue(engine) -> None:
    ts = datetime(2026, 5, 1, 12, 30, 0, tzinfo=timezone.utc)
    with engine.begin() as conn:
        conn.execute(
            ProductCategory.__table__.insert(),
            [
                {"id": 10, "name": "Brakes", "description": "Brake parts", "is_active": True},
                {"id": 20, "name": "Filters", "description": None, "is_active": False},
            ],
        )
        conn.execute(
            Product.__table__.insert(),
            [
                {
                    "id": 101,
                    "category_id": 10,
                    "product_code": "DUP-01",
                    "name": "Brake Shoe A",
                    "description": "Desc A",
                    "package_quantity": "1 Set",
                    "vehicle_type": "2-Wheeler",
                    "price": Decimal("125.50"),
                    "list_price": Decimal("140.00"),
                    "image_url": None,
                    "is_active": True,
                },
                {
                    "id": 102,
                    "category_id": 20,
                    "product_code": "DUP-01",
                    "name": "Brake Shoe B",
                    "description": None,
                    "package_quantity": None,
                    "vehicle_type": "3-Wheeler",
                    "price": None,
                    "list_price": None,
                    "image_url": "https://example.com/img.png",
                    "is_active": True,
                },
            ],
        )
        conn.execute(
            CatalogueImportAudit.__table__.insert(),
            [
                {
                    "id": 201,
                    "workbook_name": "wb.xlsx",
                    "worksheet_name": "2W",
                    "excel_row_number": 5,
                    "product_code": "DUP-01",
                    "product_name": "Brake Shoe A",
                    "source_row_fingerprint": "fp-1",
                    "imported_at": ts,
                },
                {
                    "id": 202,
                    "workbook_name": "wb.xlsx",
                    "worksheet_name": "3W",
                    "excel_row_number": 6,
                    "product_code": "DUP-01",
                    "product_name": "Brake Shoe B",
                    "source_row_fingerprint": "fp-2",
                    "imported_at": ts,
                },
            ],
        )


def _sqlite_safe_execute_factory():
    orig_execute = Connection.execute

    def sqlite_safe_execute(self, statement, *args, **kwargs):
        sql_str = str(statement)
        if sql_str.startswith("SET TRANSACTION "):
            return orig_execute(self, text("SELECT 1"), *args, **kwargs)
        if "current_setting('transaction_read_only')" in sql_str:
            return orig_execute(self, text("SELECT 'off'"), *args, **kwargs)
        return orig_execute(self, statement, *args, **kwargs)

    return sqlite_safe_execute


def test_connection_safety_rejects_missing_identical_or_wrong_urls(tmp_path: Path) -> None:
    with pytest.raises(sync_script.CatalogueSyncError, match="PRODUCTION_CATALOGUE_READONLY_URL"):
        sync_script.run_sync(
            None,
            f"postgresql://neondb_owner:p@{STAGING_HOST}/neondb",
            expected_prod_host=PROD_HOST,
            expected_staging_host=STAGING_HOST,
            backup_base_dir=tmp_path,
        )

    with pytest.raises(sync_script.CatalogueSyncError, match="STAGING_DATABASE_URL"):
        sync_script.run_sync(
            f"postgresql://catalogue_audit_reader:p@{PROD_HOST}/score_app_db",
            "",
            expected_prod_host=PROD_HOST,
            expected_staging_host=STAGING_HOST,
            backup_base_dir=tmp_path,
        )

    with pytest.raises(sync_script.CatalogueSyncError, match="PRODUCTION_EXPECTED_HOST"):
        sync_script.run_sync(
            f"postgresql://catalogue_audit_reader:p@{PROD_HOST}/score_app_db",
            f"postgresql://neondb_owner:p@{STAGING_HOST}/neondb",
            expected_prod_host="",
            expected_staging_host=STAGING_HOST,
            backup_base_dir=tmp_path,
        )

    with pytest.raises(sync_script.CatalogueSyncError, match="must not be identical"):
        sync_script.run_sync(
            f"postgresql://u:p@{PROD_HOST}/db",
            f"postgresql://u:p@{PROD_HOST}/db",
            expected_prod_host=PROD_HOST,
            expected_staging_host=STAGING_HOST,
            backup_base_dir=tmp_path,
        )

    with pytest.raises(sync_script.CatalogueSyncError, match="Production host mismatch"):
        sync_script.run_sync(
            f"postgresql://catalogue_audit_reader:p@{STAGING_HOST}/score_app_db",
            f"postgresql://neondb_owner:p@{STAGING_HOST}/neondb",
            expected_prod_host=PROD_HOST,
            expected_staging_host=STAGING_HOST,
            backup_base_dir=tmp_path,
        )

    with pytest.raises(sync_script.CatalogueSyncError, match="Production URL database mismatch"):
        sync_script.run_sync(
            f"postgresql://catalogue_audit_reader:p@{PROD_HOST}/wrong_db",
            f"postgresql://neondb_owner:p@{STAGING_HOST}/neondb",
            expected_prod_host=PROD_HOST,
            expected_staging_host=STAGING_HOST,
            backup_base_dir=tmp_path,
        )

    with pytest.raises(sync_script.CatalogueSyncError, match="Production URL user mismatch"):
        sync_script.run_sync(
            f"postgresql://postgres:p@{PROD_HOST}/score_app_db",
            f"postgresql://neondb_owner:p@{STAGING_HOST}/neondb",
            expected_prod_host=PROD_HOST,
            expected_staging_host=STAGING_HOST,
            backup_base_dir=tmp_path,
        )


def test_main_requires_explicit_staging_env_var_not_settings(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv(
        "PRODUCTION_CATALOGUE_READONLY_URL",
        f"postgresql://catalogue_audit_reader:p@{PROD_HOST}/score_app_db",
    )
    monkeypatch.delenv("STAGING_DATABASE_URL", raising=False)
    monkeypatch.setenv("PRODUCTION_EXPECTED_HOST", PROD_HOST)
    monkeypatch.setenv("STAGING_EXPECTED_HOST", STAGING_HOST)

    code = sync_script.main(["--backup-dir", str(tmp_path)])
    assert code == 1
    assert "STAGING_DATABASE_URL" in capsys.readouterr().err


def test_identity_validation_rejects_mismatch_and_project_id() -> None:
    prod_ok = sync_script.DbIdentity("score_app_db", "catalogue_audit_reader", "on", "proj-prod")
    staging_bad = sync_script.DbIdentity("wrong_db", "neondb_owner", "on", "proj-stg")
    with pytest.raises(sync_script.CatalogueSyncError, match="Staging identity mismatch"):
        sync_script._validate_identities(prod_ok, staging_bad)

    prod_bad = sync_script.DbIdentity("score_app_db", "postgres", "on", "proj-prod")
    staging_ok = sync_script.DbIdentity("neondb", "neondb_owner", "on", "proj-stg")
    with pytest.raises(sync_script.CatalogueSyncError, match="Production identity mismatch"):
        sync_script._validate_identities(prod_bad, staging_ok)

    with pytest.raises(sync_script.CatalogueSyncError, match="Production Neon project mismatch"):
        sync_script._validate_identities(
            prod_ok, staging_ok, expected_prod_project_id="proj-other"
        )


def test_redact_secrets_strips_urls_and_passwords() -> None:
    secret_url = f"postgresql://catalogue_audit_reader:supersecret@{PROD_HOST}/score_app_db"
    msg = sync_script._safe_error_message(
        RuntimeError(f"Connection failed for {secret_url} with password supersecret"),
        secrets=(secret_url,),
    )
    assert "supersecret" not in msg
    assert PROD_HOST not in msg
    assert "<REDACTED_DB_URL>" in msg


def test_pg_readonly_and_write_engine_configurations() -> None:
    with patch.object(
        sync_script, "create_engine", wraps=sync_script.create_engine
    ) as mock_create_engine:
        ro_engine = sync_script._build_readonly_engine(
            f"postgresql://catalogue_audit_reader:p@{PROD_HOST}/score_app_db"
        )
        write_engine = sync_script._build_staging_write_engine(
            f"postgresql://neondb_owner:p@{STAGING_HOST}/neondb"
        )
    try:
        ro_call_kwargs = mock_create_engine.call_args_list[0].kwargs
        write_call_kwargs = mock_create_engine.call_args_list[1].kwargs
        assert ro_call_kwargs["connect_args"] == {
            "options": "-c default_transaction_read_only=on"
        }
        assert "connect_args" not in write_call_kwargs

        # Verify readonly engine registers an extra connect listener beyond SQLAlchemy's first_connect
        ro_listeners = list(ro_engine.pool.dispatch.connect.listeners)
        write_listeners = list(write_engine.pool.dispatch.connect.listeners)
        assert len(ro_listeners) == len(write_listeners) + 1

        fake_cursor = MagicMock()
        fake_dbapi_conn = MagicMock()
        fake_dbapi_conn.cursor.return_value = fake_cursor
        ro_listeners[-1](fake_dbapi_conn, None)
        executed_sql = [call.args[0] for call in fake_cursor.execute.call_args_list]
        assert "SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY" in executed_sql
        assert "SET default_transaction_read_only = on" in executed_sql
    finally:
        ro_engine.dispose()
        write_engine.dispose()


def test_assert_staging_write_session_rejects_readonly_or_wrong_identity() -> None:
    mock_conn = MagicMock()
    mock_conn.execute.return_value.one.return_value = ("score_app_db", "catalogue_audit_reader", "off", None)
    with pytest.raises(sync_script.CatalogueSyncError, match="Staging write identity mismatch"):
        sync_script._assert_staging_write_session(mock_conn)

    mock_conn.execute.return_value.one.return_value = ("neondb", "neondb_owner", "on", None)
    with pytest.raises(sync_script.CatalogueSyncError, match="unexpectedly read-only"):
        sync_script._assert_staging_write_session(mock_conn)


def test_physical_column_order_differences_accepted_and_synced(tmp_path: Path) -> None:
    # Prod has physical column order:
    # id, category_id, product_code, name, description, vehicle_type,
    # price, image_url, is_active, package_quantity, list_price
    prod_engine = _create_sqlite_engine(tmp_path / "prod.db", products_prod_physical_order=True)
    # Staging has model column order (package_quantity, list_price in different positions)
    staging_engine = _create_sqlite_engine(tmp_path / "staging.db", products_prod_physical_order=False)
    _seed_prod_catalogue(prod_engine)
    _seed_staging_users(staging_engine)

    prod_schema = _sample_schema(sync_script.EXPECTED_PROD_SCHEMA_COLUMNS["products"])
    staging_schema = _sample_schema(sync_script.TRANSFER_COLUMNS["products"])
    # _compare_schemas must accept different physical column order when definitions match
    sync_script._compare_schemas(prod_schema, staging_schema)

    prod_id = sync_script.DbIdentity("score_app_db", "catalogue_audit_reader", "on")
    staging_id = sync_script.DbIdentity("neondb", "neondb_owner", "on")

    def fake_inspect(_conn, label: str):
        return prod_schema if label == "Production" else staging_schema

    with (
        patch.object(
            sync_script,
            "_build_readonly_engine",
            side_effect=lambda u: prod_engine if "prod" in u else staging_engine,
        ),
        patch.object(sync_script, "_build_staging_write_engine", return_value=staging_engine),
        patch.object(
            sync_script,
            "_assert_readonly_session",
            side_effect=lambda _c, lbl: prod_id if lbl == "Production" else staging_id,
        ),
        patch.object(
            sync_script,
            "_assert_staging_write_session",
            return_value=sync_script.DbIdentity("neondb", "neondb_owner", "off"),
        ),
        patch.object(sync_script, "_inspect_pg_schema", side_effect=fake_inspect),
        patch.object(
            sync_script,
            "_inspect_pg_users_columns",
            return_value=sync_script.USER_MODEL_COLUMNS,
        ),
        patch.object(
            sync_script,
            "_fetch_pg_sequence_states",
            return_value=_sample_pre_sync_sequences(),
        ),
        patch.object(
            sync_script,
            "_update_pg_sequences",
            return_value={"product_categories": 20, "products": 102, "catalogue_import_audit": 202},
        ),
        patch.object(Connection, "execute", _sqlite_safe_execute_factory()),
    ):
        backup_dir = sync_script.run_sync(
            prod_url=PROD_URL,
            staging_url=STAGING_URL,
            expected_prod_host=PROD_HOST,
            expected_staging_host=STAGING_HOST,
            backup_base_dir=tmp_path,
            skip_expected_count_check=True,
        )

    assert (backup_dir / "production_export.json").exists()
    assert (backup_dir / "staging_pre_sync_backup.json").exists()

    with staging_engine.connect() as conn:
        prods = sync_script._fetch_table_rows(
            conn, "products", sync_script.TRANSFER_COLUMNS["products"]
        )
    assert prods[0]["package_quantity"] == "1 Set"
    assert prods[0]["vehicle_type"] == "2-Wheeler"
    assert prods[0]["price"] == Decimal("125.50")
    assert prods[0]["list_price"] == Decimal("140.00")
    assert prods[1]["image_url"] == "https://example.com/img.png"


def test_schema_mismatch_rejection() -> None:
    base_prod = _sample_schema()
    base_stg = _sample_schema()

    # 1. Column default mismatch
    bad = _sample_schema()
    bad["products"]["columns"][0]["column_default"] = "nextval('other_seq'::regclass)"
    with pytest.raises(sync_script.CatalogueSyncError, match="Column/default schema mismatch"):
        sync_script._compare_schemas(base_prod, bad)

    # 2. Constraint mismatch
    bad = _sample_schema()
    bad["products"]["constraints"].append(
        {"conname": "extra_chk", "contype": "c", "definition": "CHECK (price > 0)"}
    )
    with pytest.raises(sync_script.CatalogueSyncError, match="Constraint mismatch"):
        sync_script._compare_schemas(base_prod, bad)

    # 3. Index mismatch
    bad = _sample_schema()
    bad["products"]["indexes"].append(
        {"indexname": "ix_extra", "indexdef": "CREATE INDEX ix_extra ON public.products (name)"}
    )
    with pytest.raises(sync_script.CatalogueSyncError, match="Index mismatch"):
        sync_script._compare_schemas(base_prod, bad)

    # 4. Trigger mismatch
    bad = _sample_schema()
    bad["products"]["triggers"].append(
        {"tgname": "trg_audit", "definition": "CREATE TRIGGER trg_audit ..."}
    )
    with pytest.raises(sync_script.CatalogueSyncError, match="Trigger mismatch"):
        sync_script._compare_schemas(base_prod, bad)

    # 5. Sequence definition mismatch
    bad = _sample_schema()
    bad["products"]["sequence_def"]["increment_by"] = 5
    with pytest.raises(sync_script.CatalogueSyncError, match="Sequence definition mismatch"):
        sync_script._compare_schemas(base_prod, bad)

    sync_script._compare_schemas(base_prod, base_stg)


def test_backup_integrity_checksums_and_tamper_rejection(tmp_path: Path) -> None:
    prod_engine = _create_sqlite_engine(tmp_path / "prod.db")
    _seed_prod_catalogue(prod_engine)
    with prod_engine.connect() as conn:
        prod_data = {
            t: sync_script._fetch_table_rows(conn, t, sync_script.TRANSFER_COLUMNS[t])
            for t in sync_script.CATALOGUE_TABLES
        }
    staging_data = {t: [] for t in sync_script.CATALOGUE_TABLES}
    summary = sync_script._verify_production_export_counts(
        prod_data, skip_expected_count_check=True
    )

    backup_dir = sync_script._write_local_backups(
        backup_dir=tmp_path / "bkp",
        prod_data=prod_data,
        staging_catalogue_data=staging_data,
        prod_summary=summary,
        staging_user_count=4,
        staging_dependent_counts={t: 0 for t in sync_script.DEPENDENT_TABLES},
        pre_sync_sequences=_sample_pre_sync_sequences(),
    )
    sync_script._validate_local_backups(
        backup_dir, prod_data, staging_data, secrets=("postgresql://u:pw@h/db",)
    )

    prod_json = json.loads((backup_dir / "production_export.json").read_text(encoding="utf-8"))
    assert prod_json["table_integrity"]["products"]["record_count"] == 2
    assert len(prod_json["table_integrity"]["products"]["sha256"]) == 64

    # Tamper with exported row -> checksum mismatch
    prod_json["tables"]["products"][0]["name"] = "TAMPERED"
    (backup_dir / "production_export.json").write_text(json.dumps(prod_json), encoding="utf-8")
    with pytest.raises(sync_script.CatalogueSyncError, match="checksum mismatch"):
        sync_script._validate_local_backups(backup_dir, prod_data, staging_data)


def test_backup_failure_aborts_before_write_engine(tmp_path: Path) -> None:
    prod_engine = _create_sqlite_engine(tmp_path / "prod.db")
    staging_engine = _create_sqlite_engine(tmp_path / "staging.db")
    _seed_prod_catalogue(prod_engine)
    _seed_staging_users(staging_engine)

    prod_id = sync_script.DbIdentity("score_app_db", "catalogue_audit_reader", "on")
    staging_id = sync_script.DbIdentity("neondb", "neondb_owner", "on")
    schema = _sample_schema()

    with (
        patch.object(
            sync_script,
            "_build_readonly_engine",
            side_effect=lambda u: prod_engine if "prod" in u else staging_engine,
        ),
        patch.object(sync_script, "_build_staging_write_engine") as mock_write_engine,
        patch.object(
            sync_script,
            "_assert_readonly_session",
            side_effect=lambda _c, lbl: prod_id if lbl == "Production" else staging_id,
        ),
        patch.object(sync_script, "_inspect_pg_schema", return_value=schema),
        patch.object(
            sync_script,
            "_inspect_pg_users_columns",
            return_value=sync_script.USER_MODEL_COLUMNS,
        ),
        patch.object(
            sync_script,
            "_fetch_pg_sequence_states",
            return_value=_sample_pre_sync_sequences(),
        ),
        patch.object(
            sync_script,
            "_validate_local_backups",
            side_effect=sync_script.CatalogueSyncError("Backup validation failed"),
        ),
        patch.object(Connection, "execute", _sqlite_safe_execute_factory()),
    ):
        with pytest.raises(sync_script.CatalogueSyncError, match="Backup validation failed"):
            sync_script.run_sync(
                prod_url=PROD_URL,
                staging_url=STAGING_URL,
                expected_prod_host=PROD_HOST,
                expected_staging_host=STAGING_HOST,
                backup_base_dir=tmp_path,
                skip_expected_count_check=True,
            )

    mock_write_engine.assert_not_called()


def test_full_user_preservation_and_sensitive_field_redaction(tmp_path: Path) -> None:
    # Ensure USER_MODEL_COLUMNS dynamically covers all User.__table__ columns
    assert set(sync_script.USER_MODEL_COLUMNS) == {c.name for c in User.__table__.columns}

    staging_engine = _create_sqlite_engine(tmp_path / "staging.db")
    _seed_staging_users(staging_engine)
    with staging_engine.connect() as conn:
        pre_users = sync_script._fetch_table_rows(
            conn, "users", sync_script.USER_MODEL_COLUMNS
        )

    # Simulate a password_hash or session_token mutation
    mutated_users = [dict(u) for u in pre_users]
    mutated_users[0]["password_hash"] = "NEW_LEAKED_HASH"
    with pytest.raises(sync_script.CatalogueSyncError) as exc_info:
        sync_script._assert_rows_equal(
            pre_users,
            mutated_users,
            table_name="users",
            columns=sync_script.USER_MODEL_COLUMNS,
            redacted_columns=sync_script.SENSITIVE_USER_COLUMNS,
        )
    assert "NEW_LEAKED_HASH" not in str(exc_info.value)
    assert "secret_hash_1" not in str(exc_info.value)
    assert "<REDACTED>" in str(exc_info.value)


def test_refuses_nonempty_staging_without_override(tmp_path: Path) -> None:
    prod_engine = _create_sqlite_engine(tmp_path / "prod.db")
    staging_engine = _create_sqlite_engine(tmp_path / "staging.db")
    _seed_prod_catalogue(prod_engine)
    _seed_staging_users(staging_engine)
    with staging_engine.begin() as conn:
        conn.execute(
            ProductCategory.__table__.insert().values(
                id=1, name="Existing", description=None, is_active=True
            )
        )

    prod_id = sync_script.DbIdentity("score_app_db", "catalogue_audit_reader", "on")
    staging_id = sync_script.DbIdentity("neondb", "neondb_owner", "on")
    schema = _sample_schema()

    with (
        patch.object(
            sync_script,
            "_build_readonly_engine",
            side_effect=lambda u: prod_engine if "prod" in u else staging_engine,
        ),
        patch.object(sync_script, "_build_staging_write_engine", return_value=staging_engine),
        patch.object(
            sync_script,
            "_assert_readonly_session",
            side_effect=lambda _c, lbl: prod_id if lbl == "Production" else staging_id,
        ),
        patch.object(sync_script, "_inspect_pg_schema", return_value=schema),
        patch.object(
            sync_script,
            "_inspect_pg_users_columns",
            return_value=sync_script.USER_MODEL_COLUMNS,
        ),
        patch.object(
            sync_script,
            "_fetch_pg_sequence_states",
            return_value=_sample_pre_sync_sequences(),
        ),
        patch.object(Connection, "execute", _sqlite_safe_execute_factory()),
    ):
        with pytest.raises(sync_script.CatalogueSyncError, match="not empty"):
            sync_script.run_sync(
                prod_url=PROD_URL,
                staging_url=STAGING_URL,
                expected_prod_host=PROD_HOST,
                expected_staging_host=STAGING_HOST,
                backup_base_dir=tmp_path,
                skip_expected_count_check=True,
            )


def test_rolls_back_staging_on_validation_failure_without_touching_sequences(tmp_path: Path) -> None:
    prod_engine = _create_sqlite_engine(tmp_path / "prod.db")
    staging_engine = _create_sqlite_engine(tmp_path / "staging.db")
    _seed_prod_catalogue(prod_engine)
    _seed_staging_users(staging_engine)

    prod_id = sync_script.DbIdentity("score_app_db", "catalogue_audit_reader", "on")
    staging_id = sync_script.DbIdentity("neondb", "neondb_owner", "on")
    schema = _sample_schema()

    with (
        patch.object(
            sync_script,
            "_build_readonly_engine",
            side_effect=lambda u: prod_engine if "prod" in u else staging_engine,
        ),
        patch.object(sync_script, "_build_staging_write_engine", return_value=staging_engine),
        patch.object(
            sync_script,
            "_assert_readonly_session",
            side_effect=lambda _c, lbl: prod_id if lbl == "Production" else staging_id,
        ),
        patch.object(
            sync_script,
            "_assert_staging_write_session",
            return_value=sync_script.DbIdentity("neondb", "neondb_owner", "off"),
        ),
        patch.object(sync_script, "_inspect_pg_schema", return_value=schema),
        patch.object(
            sync_script,
            "_inspect_pg_users_columns",
            return_value=sync_script.USER_MODEL_COLUMNS,
        ),
        patch.object(
            sync_script,
            "_fetch_pg_sequence_states",
            return_value=_sample_pre_sync_sequences(),
        ),
        patch.object(sync_script, "_update_pg_sequences") as mock_update_seq,
        patch.object(
            sync_script,
            "_validate_post_insert",
            side_effect=sync_script.CatalogueSyncError("Simulated validation failure"),
        ),
        patch.object(Connection, "execute", _sqlite_safe_execute_factory()),
    ):
        with pytest.raises(sync_script.CatalogueSyncError, match="Simulated validation failure"):
            sync_script.run_sync(
                prod_url=PROD_URL,
                staging_url=STAGING_URL,
                expected_prod_host=PROD_HOST,
                expected_staging_host=STAGING_HOST,
                backup_base_dir=tmp_path,
                skip_expected_count_check=True,
            )

    # Validation happens BEFORE _update_pg_sequences, so setval is never called
    mock_update_seq.assert_not_called()

    with staging_engine.connect() as conn:
        counts = sync_script._fetch_table_counts(conn, sync_script.CATALOGUE_TABLES)
    assert counts == {
        "product_categories": 0,
        "products": 0,
        "catalogue_import_audit": 0,
    }


def test_sequence_restoration_on_partial_sequence_update_before_commit(tmp_path: Path) -> None:
    prod_engine = _create_sqlite_engine(tmp_path / "prod.db")
    staging_engine = _create_sqlite_engine(tmp_path / "staging.db")
    _seed_prod_catalogue(prod_engine)
    _seed_staging_users(staging_engine)

    prod_id = sync_script.DbIdentity("score_app_db", "catalogue_audit_reader", "on")
    staging_id = sync_script.DbIdentity("neondb", "neondb_owner", "on")
    schema = _sample_schema()
    pre_seq = _sample_pre_sync_sequences()

    orig_execute = Connection.execute
    setval_seqs_seen: list[str] = []

    def partial_setval_execute(self, statement, *args, **kwargs):
        sql_str = str(statement)
        if sql_str.startswith("SET TRANSACTION "):
            return orig_execute(self, text("SELECT 1"), *args, **kwargs)
        if "current_setting('transaction_read_only')" in sql_str:
            return orig_execute(self, text("SELECT 'off'"), *args, **kwargs)
        if "SELECT setval(" in sql_str:
            params = args[0] if args else kwargs.get("parameters", {})
            seq_name = params.get("seq_name", "")
            setval_seqs_seen.append(seq_name)
            if "products_id_seq" in seq_name:
                raise RuntimeError("Simulated mid-sequence failure on products_id_seq")
            return orig_execute(self, text("SELECT 1"), *args, **kwargs)
        if "SELECT last_value, is_called FROM" in sql_str:
            res = MagicMock()
            if "product_categories_id_seq" in sql_str and "public.product_categories_id_seq" in setval_seqs_seen:
                res.mappings.return_value.one.return_value = {"last_value": 20, "is_called": True}
            else:
                res.mappings.return_value.one.return_value = {"last_value": 1, "is_called": False}
            return res
        return orig_execute(self, statement, *args, **kwargs)

    with (
        patch.object(
            sync_script,
            "_build_readonly_engine",
            side_effect=lambda u: prod_engine if "prod" in u else staging_engine,
        ),
        patch.object(sync_script, "_build_staging_write_engine", return_value=staging_engine),
        patch.object(
            sync_script,
            "_assert_readonly_session",
            side_effect=lambda _c, lbl: prod_id if lbl == "Production" else staging_id,
        ),
        patch.object(
            sync_script,
            "_assert_staging_write_session",
            return_value=sync_script.DbIdentity("neondb", "neondb_owner", "off"),
        ),
        patch.object(sync_script, "_inspect_pg_schema", return_value=schema),
        patch.object(
            sync_script,
            "_inspect_pg_users_columns",
            return_value=sync_script.USER_MODEL_COLUMNS,
        ),
        patch.object(
            sync_script,
            "_fetch_pg_sequence_states",
            return_value=pre_seq,
        ),
        patch.object(sync_script, "_restore_pg_sequences") as mock_restore_seq,
        patch.object(Connection, "execute", partial_setval_execute),
    ):
        with pytest.raises(
            sync_script.CatalogueSyncError,
            match="Simulated mid-sequence failure on products_id_seq",
        ):
            sync_script.run_sync(
                prod_url=PROD_URL,
                staging_url=STAGING_URL,
                expected_prod_host=PROD_HOST,
                expected_staging_host=STAGING_HOST,
                backup_base_dir=tmp_path,
                skip_expected_count_check=True,
            )

    # First sequence succeeded before second failed
    assert setval_seqs_seen == [
        "public.product_categories_id_seq",
        "public.products_id_seq",
    ]
    # Because failure occurred before commit_attempted, restoration is called
    mock_restore_seq.assert_called_once()
    assert mock_restore_seq.call_args.args[1] == pre_seq

    with staging_engine.connect() as conn:
        counts = sync_script._fetch_table_counts(conn, sync_script.CATALOGUE_TABLES)
    assert counts == {
        "product_categories": 0,
        "products": 0,
        "catalogue_import_audit": 0,
    }


def test_ambiguous_commit_failure_does_not_restore_sequences_or_retry(tmp_path: Path) -> None:
    prod_engine = _create_sqlite_engine(tmp_path / "prod.db")
    staging_engine = _create_sqlite_engine(tmp_path / "staging.db")
    _seed_prod_catalogue(prod_engine)
    _seed_staging_users(staging_engine)

    prod_id = sync_script.DbIdentity("score_app_db", "catalogue_audit_reader", "on")
    staging_id = sync_script.DbIdentity("neondb", "neondb_owner", "on")
    schema = _sample_schema()
    pre_seq = _sample_pre_sync_sequences()

    from sqlalchemy.engine import RootTransaction

    with (
        patch.object(
            sync_script,
            "_build_readonly_engine",
            side_effect=lambda u: prod_engine if "prod" in u else staging_engine,
        ),
        patch.object(sync_script, "_build_staging_write_engine", return_value=staging_engine),
        patch.object(
            sync_script,
            "_assert_readonly_session",
            side_effect=lambda _c, lbl: prod_id if lbl == "Production" else staging_id,
        ),
        patch.object(
            sync_script,
            "_assert_staging_write_session",
            return_value=sync_script.DbIdentity("neondb", "neondb_owner", "off"),
        ),
        patch.object(sync_script, "_inspect_pg_schema", return_value=schema),
        patch.object(
            sync_script,
            "_inspect_pg_users_columns",
            return_value=sync_script.USER_MODEL_COLUMNS,
        ),
        patch.object(
            sync_script,
            "_fetch_pg_sequence_states",
            return_value=pre_seq,
        ),
        patch.object(
            sync_script,
            "_update_pg_sequences",
            return_value={"product_categories": 20, "products": 102, "catalogue_import_audit": 202},
        ) as mock_update_seq,
        patch.object(sync_script, "_restore_pg_sequences") as mock_restore_seq,
        patch.object(
            sync_script,
            "_insert_table_rows",
            wraps=sync_script._insert_table_rows,
        ) as mock_insert_rows,
        patch.object(
            RootTransaction,
            "commit",
            side_effect=RuntimeError("connection lost during commit"),
        ),
        patch.object(Connection, "execute", _sqlite_safe_execute_factory()),
    ):
        with pytest.raises(sync_script.CatalogueSyncError) as exc_info:
            sync_script.run_sync(
                prod_url=PROD_URL,
                staging_url=STAGING_URL,
                expected_prod_host=PROD_HOST,
                expected_staging_host=STAGING_HOST,
                backup_base_dir=tmp_path,
                skip_expected_count_check=True,
            )

    msg = str(exc_info.value)
    assert "uncertain outcome" in msg
    assert "connection lost during commit" in msg
    assert "Inspect Staging catalogue row counts and sequence states" in msg
    assert "no automatic retry" in msg

    mock_update_seq.assert_called_once()
    mock_restore_seq.assert_not_called()
    # Exactly 3 table inserts (one per catalogue table), proving no automatic retry
    assert mock_insert_rows.call_count == 3


def test_non_postgresql_urls_rejected(tmp_path: Path) -> None:
    for bad_prod in (
        "sqlite:///prod.db",
        f"mysql+pymysql://catalogue_audit_reader:p@{PROD_HOST}/score_app_db",
        f"mssql+pyodbc://catalogue_audit_reader:p@{PROD_HOST}/score_app_db",
    ):
        with pytest.raises(
            sync_script.CatalogueSyncError,
            match="Production database URL must use a PostgreSQL backend",
        ):
            sync_script.run_sync(
                prod_url=bad_prod,
                staging_url=STAGING_URL,
                expected_prod_host=PROD_HOST,
                expected_staging_host=STAGING_HOST,
                backup_base_dir=tmp_path,
            )

    for bad_staging in (
        "sqlite:///staging.db",
        f"mysql+pymysql://neondb_owner:p@{STAGING_HOST}/neondb",
    ):
        with pytest.raises(
            sync_script.CatalogueSyncError,
            match="Staging database URL must use a PostgreSQL backend",
        ):
            sync_script.run_sync(
                prod_url=PROD_URL,
                staging_url=bad_staging,
                expected_prod_host=PROD_HOST,
                expected_staging_host=STAGING_HOST,
                backup_base_dir=tmp_path,
            )


def test_update_pg_sequences_sql_cast_and_state_verification() -> None:
    schema = _sample_schema()
    executed_calls: list[tuple[str, dict | None]] = []
    seq_states = {
        "public.product_categories_id_seq": {"last_value": 1, "is_called": False},
        "public.products_id_seq": {"last_value": 10, "is_called": True},
        "public.catalogue_import_audit_id_seq": {"last_value": 1, "is_called": False},
    }

    def fake_execute(statement, params=None):
        sql = str(statement)
        executed_calls.append((sql, params))
        res = MagicMock()
        if "SELECT COALESCE(MAX(id), 0)" in sql:
            if "product_categories" in sql:
                res.scalar_one.return_value = 88
            elif "catalogue_import_audit" in sql:
                res.scalar_one.return_value = 0
            else:
                res.scalar_one.return_value = 920
        elif "SELECT setval(" in sql:
            seq_name = params["seq_name"]
            seq_states[seq_name] = {"last_value": params["max_id"], "is_called": True}
        elif "SELECT last_value, is_called FROM" in sql:
            for seq_name, state in seq_states.items():
                if seq_name in sql:
                    res.mappings.return_value.one.return_value = dict(state)
                    break
        return res

    mock_conn = MagicMock()
    mock_conn.execute.side_effect = fake_execute

    updated = sync_script._update_pg_sequences(mock_conn, schema)
    assert updated == {
        "product_categories": 88,
        "products": 920,
        "catalogue_import_audit": 1,
    }

    setval_calls = [(sql, p) for sql, p in executed_calls if "setval(" in sql]
    assert setval_calls == [
        (
            "SELECT setval(CAST(:seq_name AS regclass), :max_id, true)",
            {"seq_name": "public.product_categories_id_seq", "max_id": 88},
        ),
        (
            "SELECT setval(CAST(:seq_name AS regclass), :max_id, true)",
            {"seq_name": "public.products_id_seq", "max_id": 920},
        ),
    ]

    # Verify mismatch on is_called after setval is caught
    def fake_execute_bad_is_called(statement, params=None):
        sql = str(statement)
        res = MagicMock()
        if "SELECT COALESCE(MAX(id), 0)" in sql:
            res.scalar_one.return_value = 88
        elif "SELECT last_value, is_called FROM" in sql:
            res.mappings.return_value.one.return_value = {"last_value": 88, "is_called": False}
        return res

    mock_conn_bad = MagicMock()
    mock_conn_bad.execute.side_effect = fake_execute_bad_is_called
    with pytest.raises(sync_script.CatalogueSyncError, match="state mismatch"):
        sync_script._update_pg_sequences(mock_conn_bad, schema)


def test_sequence_ahead_of_max_id_never_lowered() -> None:
    schema = _sample_schema()
    executed_calls: list[tuple[str, dict | None]] = []
    # All three sequences are already ahead of MAX(id)
    seq_states = {
        "public.product_categories_id_seq": {"last_value": 200, "is_called": True},
        "public.products_id_seq": {"last_value": 1500, "is_called": True},
        "public.catalogue_import_audit_id_seq": {"last_value": 921, "is_called": False},
    }

    def fake_execute(statement, params=None):
        sql = str(statement)
        executed_calls.append((sql, params))
        res = MagicMock()
        if "SELECT COALESCE(MAX(id), 0)" in sql:
            if "product_categories" in sql:
                res.scalar_one.return_value = 88
            elif "products" in sql:
                res.scalar_one.return_value = 920
            else:
                res.scalar_one.return_value = 920
        elif "SELECT last_value, is_called FROM" in sql:
            for seq_name, state in seq_states.items():
                if seq_name in sql:
                    res.mappings.return_value.one.return_value = dict(state)
                    break
        return res

    mock_conn = MagicMock()
    mock_conn.execute.side_effect = fake_execute

    updated = sync_script._update_pg_sequences(mock_conn, schema)
    assert updated == {
        "product_categories": 200,
        "products": 1500,
        "catalogue_import_audit": 921,
    }
    assert [sql for sql, _ in executed_calls if "setval(" in sql] == []


def test_sequence_is_called_false_boundary() -> None:
    schema = _sample_schema()
    executed_calls: list[tuple[str, dict | None]] = []
    # product_categories: last_value=88, is_called=False -> next_val=88 == MAX(id), MUST advance
    # products: last_value=921, is_called=False -> next_val=921 > MAX(id)=920, MUST NOT advance
    # catalogue_import_audit: last_value=10, is_called=False -> empty table, MUST NOT reset
    seq_states = {
        "public.product_categories_id_seq": {"last_value": 88, "is_called": False},
        "public.products_id_seq": {"last_value": 921, "is_called": False},
        "public.catalogue_import_audit_id_seq": {"last_value": 10, "is_called": False},
    }

    def fake_execute(statement, params=None):
        sql = str(statement)
        executed_calls.append((sql, params))
        res = MagicMock()
        if "SELECT COALESCE(MAX(id), 0)" in sql:
            if "product_categories" in sql:
                res.scalar_one.return_value = 88
            elif "products" in sql:
                res.scalar_one.return_value = 920
            else:
                res.scalar_one.return_value = 0
        elif "SELECT setval(" in sql:
            seq_states[params["seq_name"]] = {"last_value": params["max_id"], "is_called": True}
        elif "SELECT last_value, is_called FROM" in sql:
            for seq_name, state in seq_states.items():
                if seq_name in sql:
                    res.mappings.return_value.one.return_value = dict(state)
                    break
        return res

    mock_conn = MagicMock()
    mock_conn.execute.side_effect = fake_execute

    updated = sync_script._update_pg_sequences(mock_conn, schema)
    assert updated == {
        "product_categories": 88,
        "products": 921,
        "catalogue_import_audit": 10,
    }
    setval_calls = [(sql, p) for sql, p in executed_calls if "setval(" in sql]
    assert setval_calls == [
        (
            "SELECT setval(CAST(:seq_name AS regclass), :max_id, true)",
            {"seq_name": "public.product_categories_id_seq", "max_id": 88},
        )
    ]


def test_empty_table_preserves_advanced_sequence() -> None:
    schema = _sample_schema()
    executed_calls: list[tuple[str, dict | None]] = []
    seq_states = {
        "public.product_categories_id_seq": {"last_value": 250, "is_called": True},
        "public.products_id_seq": {"last_value": 500, "is_called": False},
        "public.catalogue_import_audit_id_seq": {"last_value": 1, "is_called": False},
    }

    def fake_execute(statement, params=None):
        sql = str(statement)
        executed_calls.append((sql, params))
        res = MagicMock()
        if "SELECT COALESCE(MAX(id), 0)" in sql:
            res.scalar_one.return_value = 0
        elif "SELECT last_value, is_called FROM" in sql:
            for seq_name, state in seq_states.items():
                if seq_name in sql:
                    res.mappings.return_value.one.return_value = dict(state)
                    break
        return res

    mock_conn = MagicMock()
    mock_conn.execute.side_effect = fake_execute

    updated = sync_script._update_pg_sequences(mock_conn, schema)
    assert updated == {
        "product_categories": 250,
        "products": 500,
        "catalogue_import_audit": 1,
    }
    assert [sql for sql, _ in executed_calls if "setval(" in sql] == []


def test_nonempty_staging_with_advanced_sequence_preserves_high_water_mark(
    tmp_path: Path,
) -> None:
    prod_engine = _create_sqlite_engine(tmp_path / "prod.db")
    staging_engine = _create_sqlite_engine(tmp_path / "staging.db")
    _seed_prod_catalogue(prod_engine)
    _seed_staging_users(staging_engine)
    # Seed a pre-existing row in Staging with id=50 (non-empty Staging)
    with staging_engine.begin() as conn:
        conn.execute(
            ProductCategory.__table__.insert().values(
                id=50, name="Existing Staging Cat", description=None, is_active=True
            )
        )

    prod_id = sync_script.DbIdentity("score_app_db", "catalogue_audit_reader", "on")
    staging_id = sync_script.DbIdentity("neondb", "neondb_owner", "on")
    schema = _sample_schema()
    # Sequences in Staging are already ahead of MAX(id)
    seq_states = {
        "public.product_categories_id_seq": {"last_value": 999, "is_called": True},
        "public.products_id_seq": {"last_value": 888, "is_called": True},
        "public.catalogue_import_audit_id_seq": {"last_value": 777, "is_called": True},
    }
    setval_calls: list[str] = []
    orig_execute = Connection.execute

    def nonempty_seq_execute(self, statement, *args, **kwargs):
        sql_str = str(statement)
        if sql_str.startswith("SET TRANSACTION "):
            return orig_execute(self, text("SELECT 1"), *args, **kwargs)
        if "current_setting('transaction_read_only')" in sql_str:
            return orig_execute(self, text("SELECT 'off'"), *args, **kwargs)
        if "SELECT setval(" in sql_str:
            setval_calls.append(sql_str)
            return orig_execute(self, text("SELECT 1"), *args, **kwargs)
        if "SELECT last_value, is_called FROM" in sql_str:
            for seq_name, state in seq_states.items():
                if seq_name in sql_str:
                    res = MagicMock()
                    res.mappings.return_value.one.return_value = dict(state)
                    return res
        return orig_execute(self, statement, *args, **kwargs)

    with (
        patch.object(
            sync_script,
            "_build_readonly_engine",
            side_effect=lambda u: prod_engine if "prod" in u else staging_engine,
        ),
        patch.object(sync_script, "_build_staging_write_engine", return_value=staging_engine),
        patch.object(
            sync_script,
            "_assert_readonly_session",
            side_effect=lambda _c, lbl: prod_id if lbl == "Production" else staging_id,
        ),
        patch.object(
            sync_script,
            "_assert_staging_write_session",
            return_value=sync_script.DbIdentity("neondb", "neondb_owner", "off"),
        ),
        patch.object(sync_script, "_inspect_pg_schema", return_value=schema),
        patch.object(
            sync_script,
            "_inspect_pg_users_columns",
            return_value=sync_script.USER_MODEL_COLUMNS,
        ),
        # Skip row-by-row equality assertion since Staging had an extra pre-existing row
        patch.object(sync_script, "_validate_post_insert"),
        patch.object(Connection, "execute", nonempty_seq_execute),
    ):
        sync_script.run_sync(
            prod_url=PROD_URL,
            staging_url=STAGING_URL,
            expected_prod_host=PROD_HOST,
            expected_staging_host=STAGING_HOST,
            backup_base_dir=tmp_path,
            allow_nonempty_staging=True,
            skip_expected_count_check=True,
        )

    # None of the sequences were lowered
    assert setval_calls == []


def test_rollback_exception_still_attempts_sequence_restoration(tmp_path: Path) -> None:
    prod_engine = _create_sqlite_engine(tmp_path / "prod.db")
    staging_engine = _create_sqlite_engine(tmp_path / "staging.db")
    _seed_prod_catalogue(prod_engine)
    _seed_staging_users(staging_engine)

    prod_id = sync_script.DbIdentity("score_app_db", "catalogue_audit_reader", "on")
    staging_id = sync_script.DbIdentity("neondb", "neondb_owner", "on")
    schema = _sample_schema()
    pre_seq = _sample_pre_sync_sequences()

    from sqlalchemy.engine import RootTransaction

    orig_rollback = RootTransaction.rollback
    update_seq_called = False

    def fail_on_write_rollback(self):
        if update_seq_called:
            raise RuntimeError("rollback connection lost")
        return orig_rollback(self)

    def fail_update_seq(_conn, _schema):
        nonlocal update_seq_called
        update_seq_called = True
        raise sync_script.CatalogueSyncError("Simulated pre-commit sequence failure")

    with (
        patch.object(
            sync_script,
            "_build_readonly_engine",
            side_effect=lambda u: prod_engine if "prod" in u else staging_engine,
        ),
        patch.object(sync_script, "_build_staging_write_engine", return_value=staging_engine),
        patch.object(
            sync_script,
            "_assert_readonly_session",
            side_effect=lambda _c, lbl: prod_id if lbl == "Production" else staging_id,
        ),
        patch.object(
            sync_script,
            "_assert_staging_write_session",
            return_value=sync_script.DbIdentity("neondb", "neondb_owner", "off"),
        ),
        patch.object(sync_script, "_inspect_pg_schema", return_value=schema),
        patch.object(
            sync_script,
            "_inspect_pg_users_columns",
            return_value=sync_script.USER_MODEL_COLUMNS,
        ),
        patch.object(
            sync_script,
            "_fetch_pg_sequence_states",
            return_value=pre_seq,
        ),
        patch.object(
            sync_script,
            "_update_pg_sequences",
            side_effect=fail_update_seq,
        ),
        patch.object(
            RootTransaction,
            "rollback",
            fail_on_write_rollback,
        ),
        patch.object(sync_script, "_restore_pg_sequences") as mock_restore_seq,
        patch.object(Connection, "execute", _sqlite_safe_execute_factory()),
    ):
        with pytest.raises(sync_script.CatalogueSyncError) as exc_info:
            sync_script.run_sync(
                prod_url=PROD_URL,
                staging_url=STAGING_URL,
                expected_prod_host=PROD_HOST,
                expected_staging_host=STAGING_HOST,
                backup_base_dir=tmp_path,
                skip_expected_count_check=True,
            )

    msg = str(exc_info.value)
    assert "Simulated pre-commit sequence failure" in msg
    assert "rollback failed" in msg
    assert "test_prod_secret_pw" not in msg
    assert "test_staging_secret_pw" not in msg
    # Even though trans.rollback() raised, sequence restoration was still attempted
    mock_restore_seq.assert_called_once()
    assert mock_restore_seq.call_args.args[1] == pre_seq


def test_restore_pg_sequences_sql_cast_and_state_verification() -> None:
    pre_seq = {
        "product_categories": {
            "sequence": "public.product_categories_id_seq",
            "last_value": 5,
            "is_called": True,
        },
        "products": {
            "sequence": "public.products_id_seq",
            "last_value": 50,
            "is_called": True,
        },
        "catalogue_import_audit": {
            "sequence": "public.catalogue_import_audit_id_seq",
            "last_value": 2,
            "is_called": False,
        },
    }
    # Current states are genuinely behind the snapshot
    seq_states = {
        "public.product_categories_id_seq": {"last_value": 1, "is_called": False},
        "public.products_id_seq": {"last_value": 10, "is_called": True},
        "public.catalogue_import_audit_id_seq": {"last_value": 1, "is_called": False},
    }
    executed_calls: list[tuple[str, dict | None]] = []

    def fake_execute(statement, params=None):
        sql = str(statement)
        executed_calls.append((sql, params))
        res = MagicMock()
        if "SELECT setval(" in sql:
            seq_states[params["seq_name"]] = {
                "last_value": params["last_value"],
                "is_called": params["is_called"],
            }
        elif "SELECT last_value, is_called FROM" in sql:
            for seq_name, state in seq_states.items():
                if seq_name in sql:
                    res.mappings.return_value.one.return_value = dict(state)
                    break
        return res

    mock_conn = MagicMock()
    mock_conn.execute.side_effect = fake_execute
    sync_script._restore_pg_sequences(mock_conn, pre_seq)

    setval_calls = [(sql, p) for sql, p in executed_calls if "setval(" in sql]
    assert len(setval_calls) == 3
    for sql, _ in setval_calls:
        assert sql == "SELECT setval(CAST(:seq_name AS regclass), :last_value, :is_called)"
    assert setval_calls[1][1] == {
        "seq_name": "public.products_id_seq",
        "last_value": 50,
        "is_called": True,
    }

    # Verify mismatch on restored last_value or is_called raises CatalogueSyncError
    read_count = 0

    def fake_execute_bad_restore(statement, params=None):
        nonlocal read_count
        sql = str(statement)
        res = MagicMock()
        if "SELECT last_value, is_called FROM" in sql:
            read_count += 1
            if read_count == 1:
                res.mappings.return_value.one.return_value = {"last_value": 1, "is_called": False}
            else:
                res.mappings.return_value.one.return_value = {"last_value": 999, "is_called": True}
        return res

    mock_conn_bad = MagicMock()
    mock_conn_bad.execute.side_effect = fake_execute_bad_restore
    with pytest.raises(sync_script.CatalogueSyncError, match="restoration mismatch"):
        sync_script._restore_pg_sequences(mock_conn_bad, pre_seq)


def test_restore_pg_sequences_ahead_of_snapshot_never_lowered() -> None:
    pre_seq = {
        "product_categories": {
            "sequence": "public.product_categories_id_seq",
            "last_value": 10,
            "is_called": True,
        },
        "products": {
            "sequence": "public.products_id_seq",
            "last_value": 50,
            "is_called": True,
        },
        "catalogue_import_audit": {
            "sequence": "public.catalogue_import_audit_id_seq",
            "last_value": 20,
            "is_called": False,
        },
    }
    # All current sequences are ahead of the pre-sync snapshot
    seq_states = {
        "public.product_categories_id_seq": {"last_value": 88, "is_called": True},
        "public.products_id_seq": {"last_value": 920, "is_called": True},
        "public.catalogue_import_audit_id_seq": {"last_value": 25, "is_called": False},
    }
    executed_calls: list[str] = []

    def fake_execute(statement, _params=None):
        sql = str(statement)
        executed_calls.append(sql)
        res = MagicMock()
        if "SELECT last_value, is_called FROM" in sql:
            for seq_name, state in seq_states.items():
                if seq_name in sql:
                    res.mappings.return_value.one.return_value = dict(state)
                    break
        return res

    mock_conn = MagicMock()
    mock_conn.execute.side_effect = fake_execute
    sync_script._restore_pg_sequences(mock_conn, pre_seq)

    assert [sql for sql in executed_calls if "setval(" in sql] == []


def test_restore_pg_sequences_equal_state_unchanged() -> None:
    pre_seq = {
        "product_categories": {
            "sequence": "public.product_categories_id_seq",
            "last_value": 1,
            "is_called": False,
        },
        "products": {
            "sequence": "public.products_id_seq",
            "last_value": 50,
            "is_called": True,
        },
        "catalogue_import_audit": {
            "sequence": "public.catalogue_import_audit_id_seq",
            "last_value": 1,
            "is_called": False,
        },
    }
    seq_states = {
        "public.product_categories_id_seq": {"last_value": 1, "is_called": False},
        "public.products_id_seq": {"last_value": 50, "is_called": True},
        "public.catalogue_import_audit_id_seq": {"last_value": 1, "is_called": False},
    }
    executed_calls: list[str] = []

    def fake_execute(statement, _params=None):
        sql = str(statement)
        executed_calls.append(sql)
        res = MagicMock()
        if "SELECT last_value, is_called FROM" in sql:
            for seq_name, state in seq_states.items():
                if seq_name in sql:
                    res.mappings.return_value.one.return_value = dict(state)
                    break
        return res

    mock_conn = MagicMock()
    mock_conn.execute.side_effect = fake_execute
    sync_script._restore_pg_sequences(mock_conn, pre_seq)

    assert [sql for sql in executed_calls if "setval(" in sql] == []


def test_restore_pg_sequences_is_called_boundary_cases() -> None:
    # product_categories: snap=(50, True) -> next=51; cur=(50, False) -> next=50 < 51 (MUST restore)
    # products: snap=(50, True) -> next=51; cur=(51, False) -> next=51 == 51 (MUST NOT call setval)
    # catalogue_import_audit: snap=(50, False) -> next=50; cur=(49, True) -> next=50 == 50 (MUST NOT call setval)
    pre_seq = {
        "product_categories": {
            "sequence": "public.product_categories_id_seq",
            "last_value": 50,
            "is_called": True,
        },
        "products": {
            "sequence": "public.products_id_seq",
            "last_value": 50,
            "is_called": True,
        },
        "catalogue_import_audit": {
            "sequence": "public.catalogue_import_audit_id_seq",
            "last_value": 50,
            "is_called": False,
        },
    }
    seq_states = {
        "public.product_categories_id_seq": {"last_value": 50, "is_called": False},
        "public.products_id_seq": {"last_value": 51, "is_called": False},
        "public.catalogue_import_audit_id_seq": {"last_value": 49, "is_called": True},
    }
    executed_calls: list[tuple[str, dict | None]] = []

    def fake_execute(statement, params=None):
        sql = str(statement)
        executed_calls.append((sql, params))
        res = MagicMock()
        if "SELECT setval(" in sql:
            seq_states[params["seq_name"]] = {
                "last_value": params["last_value"],
                "is_called": params["is_called"],
            }
        elif "SELECT last_value, is_called FROM" in sql:
            for seq_name, state in seq_states.items():
                if seq_name in sql:
                    res.mappings.return_value.one.return_value = dict(state)
                    break
        return res

    mock_conn = MagicMock()
    mock_conn.execute.side_effect = fake_execute
    sync_script._restore_pg_sequences(mock_conn, pre_seq)

    setval_calls = [(sql, p) for sql, p in executed_calls if "setval(" in sql]
    assert setval_calls == [
        (
            "SELECT setval(CAST(:seq_name AS regclass), :last_value, :is_called)",
            {
                "seq_name": "public.product_categories_id_seq",
                "last_value": 50,
                "is_called": True,
            },
        )
    ]


# ---------------------------------------------------------------------------
# Preflight-only mode tests (--preflight-only / preflight_only=True)
# ---------------------------------------------------------------------------


def _seed_prod_baseline_catalogue(engine) -> None:
    ts = datetime(2026, 5, 1, 12, 30, 0, tzinfo=timezone.utc)
    categories = [
        {"id": i, "name": f"Category {i}", "description": None, "is_active": True}
        for i in range(1, sync_script.EXPECTED_PROD_COUNTS["product_categories"] + 1)
    ]
    products = []
    total_products = sync_script.EXPECTED_PROD_COUNTS["products"]
    for idx in range(total_products):
        if idx < sync_script.EXPECTED_PROD_DUPLICATE_CODE_GROUPS * 2:
            product_code = f"DUP-{idx // 2:02d}"
        else:
            product_code = f"UNIQ-{idx:04d}"
        vehicle_type = (
            "2-Wheeler" if idx < sync_script.EXPECTED_PROD_2W_COUNT else "3-Wheeler"
        )
        price = (
            None
            if idx < sync_script.EXPECTED_PROD_NULL_PRICE_COUNT
            else Decimal("100.00")
        )
        products.append(
            {
                "id": idx + 1,
                "category_id": (idx % len(categories)) + 1,
                "product_code": product_code,
                "name": f"Product {idx + 1}",
                "description": None,
                "package_quantity": "1 Set",
                "vehicle_type": vehicle_type,
                "price": price,
                "list_price": Decimal("120.00") if price is not None else None,
                "image_url": None,
                "is_active": True,
            }
        )
    audits = [
        {
            "id": idx + 1,
            "workbook_name": "wb.xlsx",
            "worksheet_name": "2W" if idx < sync_script.EXPECTED_PROD_2W_COUNT else "3W",
            "excel_row_number": idx + 2,
            "product_code": products[idx]["product_code"],
            "product_name": products[idx]["name"],
            "source_row_fingerprint": f"fp-{idx + 1}",
            "imported_at": ts,
        }
        for idx in range(sync_script.EXPECTED_PROD_COUNTS["catalogue_import_audit"])
    ]
    with engine.begin() as conn:
        conn.execute(ProductCategory.__table__.insert(), categories)
        conn.execute(Product.__table__.insert(), products)
        conn.execute(CatalogueImportAudit.__table__.insert(), audits)


def _run_preflight_with_sqlite_mocks(
    tmp_path: Path,
    prod_engine,
    staging_engine,
    *,
    prod_identity: sync_script.DbIdentity | None = None,
    staging_identity: sync_script.DbIdentity | None = None,
    prod_schema: dict | None = None,
    staging_schema: dict | None = None,
    pre_seq: dict | None = None,
    skip_expected_count_check: bool = False,
    allow_nonempty_staging: bool = False,
):
    from sqlalchemy.engine import RootTransaction

    p_id = prod_identity or sync_script.DbIdentity("score_app_db", "catalogue_audit_reader", "on")
    s_id = staging_identity or sync_script.DbIdentity("neondb", "neondb_owner", "on")
    p_schema = prod_schema or _sample_schema()
    s_schema = staging_schema or _sample_schema()
    seq_states = pre_seq or _sample_pre_sync_sequences()

    executed_sql: list[str] = []
    orig_execute = Connection.execute

    def tracking_execute(self, statement, *args, **kwargs):
        sql_str = str(statement)
        executed_sql.append(sql_str)
        if sql_str.startswith("SET TRANSACTION "):
            return orig_execute(self, text("SELECT 1"), *args, **kwargs)
        if "current_setting('transaction_read_only')" in sql_str:
            return orig_execute(self, text("SELECT 'on'"), *args, **kwargs)
        return orig_execute(self, statement, *args, **kwargs)

    with (
        patch.object(
            sync_script,
            "_build_readonly_engine",
            side_effect=lambda u: prod_engine if "prod" in u else staging_engine,
        ),
        patch.object(sync_script, "_build_staging_write_engine") as mock_write_engine,
        patch.object(
            sync_script,
            "_assert_readonly_session",
            side_effect=lambda _c, lbl: p_id if lbl == "Production" else s_id,
        ) as mock_assert_ro,
        patch.object(
            sync_script,
            "_inspect_pg_schema",
            side_effect=lambda _c, lbl: p_schema if lbl == "Production" else s_schema,
        ),
        patch.object(
            sync_script,
            "_inspect_pg_users_columns",
            return_value=sync_script.USER_MODEL_COLUMNS,
        ),
        patch.object(
            sync_script,
            "_fetch_pg_sequence_states",
            return_value=seq_states,
        ) as mock_fetch_seq,
        patch.object(sync_script, "_write_local_backups") as mock_write_bkp,
        patch.object(sync_script, "_validate_local_backups") as mock_val_bkp,
        patch.object(sync_script, "_insert_table_rows") as mock_insert,
        patch.object(sync_script, "_update_pg_sequences") as mock_update_seq,
        patch.object(sync_script, "_restore_pg_sequences") as mock_restore_seq,
        patch.object(RootTransaction, "commit") as mock_commit,
        patch.object(
            RootTransaction,
            "rollback",
            autospec=True,
            side_effect=RootTransaction.rollback,
        ) as mock_rollback,
        patch.object(Connection, "execute", tracking_execute),
    ):
        result = sync_script.run_sync(
            prod_url=PROD_URL,
            staging_url=STAGING_URL,
            expected_prod_host=PROD_HOST,
            expected_staging_host=STAGING_HOST,
            backup_base_dir=tmp_path / "backups",
            allow_nonempty_staging=allow_nonempty_staging,
            skip_expected_count_check=skip_expected_count_check,
            preflight_only=True,
        )

    return {
        "result": result,
        "executed_sql": executed_sql,
        "mock_write_engine": mock_write_engine,
        "mock_assert_ro": mock_assert_ro,
        "mock_fetch_seq": mock_fetch_seq,
        "mock_write_bkp": mock_write_bkp,
        "mock_val_bkp": mock_val_bkp,
        "mock_insert": mock_insert,
        "mock_update_seq": mock_update_seq,
        "mock_restore_seq": mock_restore_seq,
        "mock_commit": mock_commit,
        "mock_rollback": mock_rollback,
    }


def test_preflight_success_report_and_no_writes_or_backups(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    prod_engine = _create_sqlite_engine(tmp_path / "prod.db", products_prod_physical_order=True)
    staging_engine = _create_sqlite_engine(tmp_path / "staging.db", products_prod_physical_order=False)
    _seed_prod_baseline_catalogue(prod_engine)
    _seed_staging_users(staging_engine)

    # Seed one dependent row in Staging orders to verify dependent-table inspection
    with staging_engine.begin() as conn:
        conn.execute(
            Order.__table__.insert().values(
                id=1,
                order_number="ORD-PREFLIGHT-1",
                partner_id=1,
                status="pending_approval",
                final_total=Decimal("100.00"),
                created_at=datetime(2026, 1, 1, 10, 0, tzinfo=timezone.utc),
            )
        )

    info = _run_preflight_with_sqlite_mocks(
        tmp_path,
        prod_engine,
        staging_engine,
        prod_schema=_sample_schema(sync_script.EXPECTED_PROD_SCHEMA_COLUMNS["products"]),
        staging_schema=_sample_schema(sync_script.TRANSFER_COLUMNS["products"]),
    )

    result = info["result"]
    assert isinstance(result, dict)
    assert result["status"] == "PREFLIGHT PASSED — READY FOR MANUAL TRANSFER AUTHORIZATION"
    assert result["prod_counts"] == sync_script.EXPECTED_PROD_COUNTS
    assert result["staging_counts"] == {
        "product_categories": 0,
        "products": 0,
        "catalogue_import_audit": 0,
    }
    assert result["staging_dependent_counts"]["orders"] == 1
    assert set(result["staging_dependent_counts"].keys()) == set(sync_script.DEPENDENT_TABLES)
    assert result["staging_user_count"] == 4
    assert result["schema_comparison"] == "PASSED"
    assert result["backup_performed"] is False
    assert result["writes_performed"] is False
    assert set(result["sequences"].keys()) == set(sync_script.CATALOGUE_TABLES)

    # Read-only transactions explicitly enforced and rolled back; zero commits
    set_ro_count = sum(1 for s in info["executed_sql"] if s == "SET TRANSACTION READ ONLY")
    assert set_ro_count == 2
    assert info["mock_assert_ro"].call_count == 2
    assert info["mock_rollback"].call_count == 2
    info["mock_commit"].assert_not_called()

    # Sequences inspected, never modified
    info["mock_fetch_seq"].assert_called_once()
    assert not any("setval(" in s for s in info["executed_sql"])

    # Backup and write helpers never called, backup directory never created
    info["mock_write_bkp"].assert_not_called()
    info["mock_val_bkp"].assert_not_called()
    info["mock_write_engine"].assert_not_called()
    info["mock_insert"].assert_not_called()
    info["mock_update_seq"].assert_not_called()
    info["mock_restore_seq"].assert_not_called()
    assert not (tmp_path / "backups").exists()

    # Verify printed readiness report contents
    out = capsys.readouterr().out
    assert "Production identity verified" in out
    assert "Staging identity verified" in out
    assert "Production catalogue counts" in out
    assert "Staging catalogue counts" in out
    assert "Staging dependent counts" in out
    assert "Staging existing user count" in out
    assert "Schema comparison" in out
    assert "Expected sequences & states" in out
    assert "NOT performed in --preflight-only mode" in out
    assert "no database writes or sequence modifications occurred" in out
    assert "PREFLIGHT PASSED — READY FOR MANUAL TRANSFER AUTHORIZATION" in out


def test_preflight_cli_flag_and_main_exit_codes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    parsed = sync_script.parse_args(["--preflight-only"])
    assert parsed.preflight_only is True
    assert sync_script.parse_args([]).preflight_only is False

    monkeypatch.setenv("PRODUCTION_CATALOGUE_READONLY_URL", PROD_URL)
    monkeypatch.setenv("STAGING_DATABASE_URL", STAGING_URL)
    monkeypatch.setenv("PRODUCTION_EXPECTED_HOST", PROD_HOST)
    monkeypatch.setenv("STAGING_EXPECTED_HOST", STAGING_HOST)

    with patch.object(
        sync_script,
        "run_sync",
        return_value={"status": "PREFLIGHT PASSED — READY FOR MANUAL TRANSFER AUTHORIZATION"},
    ) as mock_run:
        code = sync_script.main(["--preflight-only", "--backup-dir", str(tmp_path)])
    assert code == 0
    assert mock_run.call_args.kwargs["preflight_only"] is True

    with patch.object(
        sync_script,
        "run_sync",
        side_effect=sync_script.CatalogueSyncError("Preflight check failed"),
    ):
        err_code = sync_script.main(["--preflight-only"])
    assert err_code == 1
    assert "Preflight check failed" in capsys.readouterr().err


def test_preflight_connection_url_and_host_db_role_validations(tmp_path: Path) -> None:
    cases = [
        (
            "missing prod url",
            dict(prod_url=None, staging_url=STAGING_URL, expected_prod_host=PROD_HOST, expected_staging_host=STAGING_HOST),
            "PRODUCTION_CATALOGUE_READONLY_URL",
        ),
        (
            "missing staging url",
            dict(prod_url=PROD_URL, staging_url="", expected_prod_host=PROD_HOST, expected_staging_host=STAGING_HOST),
            "STAGING_DATABASE_URL",
        ),
        (
            "wrong prod host",
            dict(
                prod_url=f"postgresql://catalogue_audit_reader:p@{STAGING_HOST}/score_app_db",
                staging_url=STAGING_URL,
                expected_prod_host=PROD_HOST,
                expected_staging_host=STAGING_HOST,
            ),
            "Production host mismatch",
        ),
        (
            "wrong staging host",
            dict(
                prod_url=PROD_URL,
                staging_url=f"postgresql://neondb_owner:p@{PROD_HOST}/neondb",
                expected_prod_host=PROD_HOST,
                expected_staging_host=STAGING_HOST,
            ),
            "Staging host mismatch",
        ),
        (
            "identical prod and staging hosts",
            dict(
                prod_url=PROD_URL,
                staging_url=STAGING_URL,
                expected_prod_host=PROD_HOST,
                expected_staging_host=PROD_HOST,
            ),
            "must not be identical",
        ),
        (
            "wrong prod db",
            dict(
                prod_url=f"postgresql://catalogue_audit_reader:p@{PROD_HOST}/wrong_db",
                staging_url=STAGING_URL,
                expected_prod_host=PROD_HOST,
                expected_staging_host=STAGING_HOST,
            ),
            "Production URL database mismatch",
        ),
        (
            "wrong prod role",
            dict(
                prod_url=f"postgresql://postgres:p@{PROD_HOST}/score_app_db",
                staging_url=STAGING_URL,
                expected_prod_host=PROD_HOST,
                expected_staging_host=STAGING_HOST,
            ),
            "Production URL user mismatch",
        ),
        (
            "wrong staging db",
            dict(
                prod_url=PROD_URL,
                staging_url=f"postgresql://neondb_owner:p@{STAGING_HOST}/wrong_staging_db",
                expected_prod_host=PROD_HOST,
                expected_staging_host=STAGING_HOST,
            ),
            "Staging URL database mismatch",
        ),
        (
            "wrong staging role",
            dict(
                prod_url=PROD_URL,
                staging_url=f"postgresql://wrong_user:p@{STAGING_HOST}/neondb",
                expected_prod_host=PROD_HOST,
                expected_staging_host=STAGING_HOST,
            ),
            "Staging URL user mismatch",
        ),
    ]
    for _desc, kwargs, expected_msg in cases:
        with pytest.raises(sync_script.CatalogueSyncError, match=expected_msg):
            sync_script.run_sync(
                **kwargs,
                backup_base_dir=tmp_path,
                preflight_only=True,
            )


def test_preflight_rejects_non_readonly_sessions(tmp_path: Path) -> None:
    mock_conn = MagicMock()
    mock_conn.execute.return_value.one.return_value = ("score_app_db", "catalogue_audit_reader", "off", None)
    with pytest.raises(sync_script.CatalogueSyncError, match="Production connection is not in read-only mode"):
        sync_script._assert_readonly_session(mock_conn, "Production")

    mock_conn.execute.return_value.one.return_value = ("neondb", "neondb_owner", "off", None)
    with pytest.raises(sync_script.CatalogueSyncError, match="Staging connection is not in read-only mode"):
        sync_script._assert_readonly_session(mock_conn, "Staging")


def test_preflight_rejects_prod_expected_count_mismatch(tmp_path: Path) -> None:
    prod_engine = _create_sqlite_engine(tmp_path / "prod.db")
    staging_engine = _create_sqlite_engine(tmp_path / "staging.db")
    _seed_prod_catalogue(prod_engine)
    _seed_staging_users(staging_engine)

    with pytest.raises(sync_script.CatalogueSyncError, match="Unexpected Production count"):
        _run_preflight_with_sqlite_mocks(
            tmp_path,
            prod_engine,
            staging_engine,
            skip_expected_count_check=False,
        )


def test_preflight_rejects_skip_expected_count_check_combination(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    prod_engine = _create_sqlite_engine(tmp_path / "prod.db")
    staging_engine = _create_sqlite_engine(tmp_path / "staging.db")
    _seed_prod_catalogue(prod_engine)
    _seed_staging_users(staging_engine)

    with (
        patch.object(sync_script, "_build_readonly_engine") as mock_ro_engine,
        patch.object(sync_script, "_build_staging_write_engine") as mock_write_engine,
    ):
        with pytest.raises(
            sync_script.CatalogueSyncError,
            match="--preflight-only cannot be combined with --skip-expected-count-check",
        ):
            sync_script.run_sync(
                prod_url=PROD_URL,
                staging_url=STAGING_URL,
                expected_prod_host=PROD_HOST,
                expected_staging_host=STAGING_HOST,
                backup_base_dir=tmp_path,
                skip_expected_count_check=True,
                preflight_only=True,
            )
        mock_ro_engine.assert_not_called()
        mock_write_engine.assert_not_called()

        monkeypatch.setenv("PRODUCTION_CATALOGUE_READONLY_URL", PROD_URL)
        monkeypatch.setenv("STAGING_DATABASE_URL", STAGING_URL)
        monkeypatch.setenv("PRODUCTION_EXPECTED_HOST", PROD_HOST)
        monkeypatch.setenv("STAGING_EXPECTED_HOST", STAGING_HOST)
        code = sync_script.main(["--preflight-only", "--skip-expected-count-check"])
        assert code == 1
        assert "--preflight-only cannot be combined with --skip-expected-count-check" in capsys.readouterr().err
        mock_ro_engine.assert_not_called()
        mock_write_engine.assert_not_called()


def test_preflight_rejects_schema_mismatch(tmp_path: Path) -> None:
    prod_engine = _create_sqlite_engine(tmp_path / "prod.db")
    staging_engine = _create_sqlite_engine(tmp_path / "staging.db")
    _seed_prod_baseline_catalogue(prod_engine)
    _seed_staging_users(staging_engine)

    bad_staging_schema = _sample_schema()
    bad_staging_schema["products"]["constraints"].append(
        {"conname": "extra_chk", "contype": "c", "definition": "CHECK (price > 0)"}
    )

    with pytest.raises(sync_script.CatalogueSyncError, match="Constraint mismatch"):
        _run_preflight_with_sqlite_mocks(
            tmp_path,
            prod_engine,
            staging_engine,
            staging_schema=bad_staging_schema,
        )


def test_preflight_rejects_nonempty_staging_even_if_override_flag_set(tmp_path: Path) -> None:
    prod_engine = _create_sqlite_engine(tmp_path / "prod.db")
    staging_engine = _create_sqlite_engine(tmp_path / "staging.db")
    _seed_prod_baseline_catalogue(prod_engine)
    _seed_staging_users(staging_engine)

    with staging_engine.begin() as conn:
        conn.execute(
            ProductCategory.__table__.insert().values(
                id=1, name="Existing", description=None, is_active=True
            )
        )

    for allow_flag in (False, True):
        with pytest.raises(sync_script.CatalogueSyncError, match="not empty"):
            _run_preflight_with_sqlite_mocks(
                tmp_path,
                prod_engine,
                staging_engine,
                allow_nonempty_staging=allow_flag,
            )


def test_preflight_rejects_unexpected_staging_user_count(tmp_path: Path) -> None:
    prod_engine = _create_sqlite_engine(tmp_path / "prod.db")
    staging_engine = _create_sqlite_engine(tmp_path / "staging.db")
    _seed_prod_baseline_catalogue(prod_engine)
    # Only 0 users in Staging instead of EXPECTED_STAGING_USER_COUNT (4)

    with pytest.raises(sync_script.CatalogueSyncError, match="Expected 4 Staging users"):
        _run_preflight_with_sqlite_mocks(
            tmp_path,
            prod_engine,
            staging_engine,
        )
