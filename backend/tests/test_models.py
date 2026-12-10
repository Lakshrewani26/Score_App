import ast
import importlib.util
from pathlib import Path
import pytest

from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import Numeric, String, UniqueConstraint, create_engine, inspect
from sqlalchemy.orm import configure_mappers

from app.db.base import Base
from app.models import OrderItem, Product, StaffPartnerAssignment


EXPECTED_TABLES = {
    "users",
    "customer_profiles",
    "partner_profiles",
    "staff_profiles",
    "otp_verifications",
    "product_categories",
    "products",
    "catalogue_import_audit",
    "orders",
    "order_items",
    "order_status_history",
    "stock_requests",
    "stock_request_items",
    "stock_request_status_history",
    "staff_partner_assignments",
    "staff_payment_records",
    "payment_status_history",
    "points_rules",
    "qr_batches",
    "qr_codes",
    "zones",
    "point_transactions",
    "point_transfers",
    "notifications",
    "account_deletion_challenges",
    "account_deletion_audits",
    "public_rate_limits",
}

INITIAL_EXPECTED_TABLES = EXPECTED_TABLES - {
    "catalogue_import_audit",
    "points_rules",
    "qr_batches",
    "qr_codes",
    "zones",
    "point_transactions",
    "point_transfers",
    "notifications",
    "account_deletion_challenges",
    "account_deletion_audits",
    "public_rate_limits",
}


def test_all_models_are_registered_in_shared_metadata() -> None:
    assert set(Base.metadata.tables) == EXPECTED_TABLES
    configure_mappers()


def test_required_unique_constraints_and_foreign_keys_exist() -> None:
    users = Base.metadata.tables["users"]
    orders = Base.metadata.tables["orders"]
    assignments = Base.metadata.tables["staff_partner_assignments"]

    assert any(
        isinstance(constraint, UniqueConstraint)
        and {column.name for column in constraint.columns} == {"mobile"}
        for constraint in users.constraints
    )
    assert any(
        foreign_key.target_fullname == "users.id"
        for foreign_key in orders.c.partner_id.foreign_keys
    )
    assert {
        foreign_key.target_fullname
        for foreign_key in Base.metadata.tables["order_items"].c.product_id.foreign_keys
    } == {"products.id"}
    assert {
        foreign_key.target_fullname
        for foreign_key in Base.metadata.tables["order_items"].c.order_id.foreign_keys
    } == {"orders.id"}
    assert {
        foreign_key.target_fullname
        for foreign_key in Base.metadata.tables["customer_profiles"].c.user_id.foreign_keys
    } == {"users.id"}
    assert any(
        index.unique
        and index.name == "uq_staff_partner_assignments_active_pair"
        and "is_active" in str(index.dialect_options["postgresql"]["where"])
        for index in assignments.indexes
    )
    assert any(
        foreign_key.target_fullname == "users.id"
        for foreign_key in orders.c.created_by_user_id.foreign_keys
    )
    assert any(
        foreign_key.target_fullname == "staff_profiles.user_id"
        for foreign_key in orders.c.assigned_staff_id.foreign_keys
    )
    notifications = Base.metadata.tables["notifications"]
    assert any(
        isinstance(constraint, UniqueConstraint)
        and {column.name for column in constraint.columns} == {"user_id", "order_id"}
        and constraint.name == "uq_notifications_user_order"
        for constraint in notifications.constraints
    )


def test_money_columns_use_fixed_precision_numeric_types() -> None:
    assert isinstance(Product.__table__.c.price.type, Numeric)
    assert (Product.__table__.c.price.type.precision, Product.__table__.c.price.type.scale) == (
        12,
        2,
    )
    assert isinstance(OrderItem.__table__.c.unit_price.type, Numeric)
    assert (
        OrderItem.__table__.c.unit_price.type.precision,
        OrderItem.__table__.c.unit_price.type.scale,
    ) == (12, 2)


def test_product_package_quantity_is_nullable_string() -> None:
    package_quantity = Product.__table__.c.package_quantity

    assert isinstance(package_quantity.type, String)
    assert package_quantity.type.length == 100
    assert package_quantity.nullable


def test_supported_vehicle_types_and_price_checks_are_declared() -> None:
    constraints = {
        constraint.name: str(constraint.sqltext)
        for constraint in Product.__table__.constraints
        if hasattr(constraint, "sqltext")
    }

    assert "ck_products_supported_vehicle_type" in constraints
    assert "'2-Wheeler'" in constraints["ck_products_supported_vehicle_type"]
    assert "'3-Wheeler'" in constraints["ck_products_supported_vehicle_type"]
    assert "'Both'" in constraints["ck_products_supported_vehicle_type"]
    assert "ck_products_nonnegative_price" in constraints


def test_single_initial_alembic_revision_is_available() -> None:
    backend_dir = Path(__file__).resolve().parents[1]
    config = Config(str(backend_dir / "alembic.ini"))
    config.set_main_option("script_location", str(backend_dir / "migrations"))
    scripts = ScriptDirectory.from_config(config)

    assert len(scripts.get_heads()) == 1
    assert len(list(scripts.walk_revisions())) == 16
    head_revision = scripts.get_revision("j4k5l6m7n8o9")
    assert head_revision is not None
    assert head_revision.down_revision == "i3j4k5l6m7n8"
    assert scripts.get_heads() == ["j4k5l6m7n8o9"]
    latest_revision = scripts.get_revision("i3j4k5l6m7n8")
    assert latest_revision is not None
    assert latest_revision.down_revision == "h2i3j4k5l6m7"
    merge_revision = scripts.get_revision("h2i3j4k5l6m7")
    assert merge_revision is not None
    assert isinstance(merge_revision.down_revision, tuple)
    assert set(merge_revision.down_revision) == {"f7a8b9c0d1e2", "g1h2i3j4k5l6"}
    pricing_revision = scripts.get_revision("f7a8b9c0d1e2")
    assert pricing_revision is not None
    assert pricing_revision.down_revision == "e6f7a8b9c0d1"
    feature_revision = scripts.get_revision("g1h2i3j4k5l6")
    assert feature_revision is not None
    assert feature_revision.down_revision == "e6f7a8b9c0d1"
    prev_head = scripts.get_revision("e6f7a8b9c0d1")
    assert prev_head is not None
    assert prev_head.down_revision == "d5e6f7a8b9c0"
    previous_revision = scripts.get_revision("d5e6f7a8b9c0")
    assert previous_revision is not None
    assert previous_revision.down_revision == "c4d5e6f7a8b9"
    previous_revision = scripts.get_revision("c4d5e6f7a8b9")
    assert previous_revision is not None
    assert previous_revision.down_revision == "b3c4d5e6f7a8"
    previous_revision = scripts.get_revision("b3c4d5e6f7a8")
    assert previous_revision is not None
    assert previous_revision.down_revision == "a1b2c3d4e5f6"
    revision = scripts.get_revision("56ecec28acb3")
    assert revision is not None
    assert revision.down_revision is None
    migration_tree = ast.parse(Path(revision.path).read_text(encoding="utf-8"))
    created_tables = {
        node.args[0].value
        for node in ast.walk(migration_tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "op"
        and node.func.attr == "create_table"
        and node.args
        and isinstance(node.args[0], ast.Constant)
    }
    assert created_tables == INITIAL_EXPECTED_TABLES


def test_package_quantity_migration_upgrade_and_downgrade() -> None:
    backend_dir = Path(__file__).resolve().parents[1]
    migration_path = (
        backend_dir
        / "migrations"
        / "versions"
        / "c9a4f0e2b713_add_package_quantity_to_products.py"
    )
    spec = importlib.util.spec_from_file_location(
        "package_quantity_migration", migration_path
    )
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        connection.exec_driver_sql("CREATE TABLE products (id INTEGER PRIMARY KEY)")
        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()

        column = next(
            column
            for column in inspect(connection).get_columns("products")
            if column["name"] == "package_quantity"
        )
        assert isinstance(column["type"], String)
        assert column["type"].length == 100
        assert column["nullable"]

        with Operations.context(MigrationContext.configure(connection)):
            migration.downgrade()

        assert "package_quantity" not in {
            column["name"] for column in inspect(connection).get_columns("products")
        }
    engine.dispose()


def test_zones_migration_upgrade_and_downgrade() -> None:
    backend_dir = Path(__file__).resolve().parents[1]
    migration_path = (
        backend_dir
        / "migrations"
        / "versions"
        / "f3b2c1d4e5a6_create_zones_and_partner_zone_fk.py"
    )
    spec = importlib.util.spec_from_file_location(
        "zones_migration", migration_path
    )
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "CREATE TABLE partner_profiles (id INTEGER PRIMARY KEY, business_name VARCHAR(200))"
        )
        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()

        tables = set(inspect(connection).get_table_names())
        assert "zones" in tables

        column = next(
            column
            for column in inspect(connection).get_columns("partner_profiles")
            if column["name"] == "zone_id"
        )
        assert column["nullable"] is True

        with Operations.context(MigrationContext.configure(connection)):
            migration.downgrade()

        tables_after = set(inspect(connection).get_table_names())
        assert "zones" not in tables_after
        assert "zone_id" not in {
            column["name"]
            for column in inspect(connection).get_columns("partner_profiles")
        }
    engine.dispose()


def test_loyalty_and_discounts_migration_upgrade_and_downgrade() -> None:
    backend_dir = Path(__file__).resolve().parents[1]
    migration_path = (
        backend_dir
        / "migrations"
        / "versions"
        / "a1b2c3d4e5f6_features_g_and_h_loyalty_and_discounts.py"
    )
    spec = importlib.util.spec_from_file_location(
        "loyalty_and_discounts_migration", migration_path
    )
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "CREATE TABLE users (id INTEGER PRIMARY KEY, name VARCHAR(150))"
        )
        connection.exec_driver_sql(
            "CREATE TABLE qr_codes (id INTEGER PRIMARY KEY, token VARCHAR(64))"
        )
        connection.exec_driver_sql(
            "CREATE TABLE points_rules (id INTEGER PRIMARY KEY, rule_name VARCHAR(120), category VARCHAR(50))"
        )
        connection.exec_driver_sql(
            "CREATE TABLE partner_profiles (user_id INTEGER PRIMARY KEY, business_name VARCHAR(200))"
        )
        connection.exec_driver_sql(
            "CREATE TABLE orders (id INTEGER PRIMARY KEY, order_number VARCHAR(50))"
        )
        connection.exec_driver_sql(
            "CREATE TABLE order_items (id INTEGER PRIMARY KEY, quantity INTEGER, unit_price NUMERIC)"
        )
        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()

        tables = set(inspect(connection).get_table_names())
        assert "point_transactions" in tables

        pr_cols = {c["name"] for c in inspect(connection).get_columns("points_rules")}
        assert "conversion_rate" in pr_cols
        assert "point_value" in pr_cols
        assert "version" in pr_cols
        assert "parent_rule_id" in pr_cols
        assert "is_current" in pr_cols

        partner_cols = {c["name"] for c in inspect(connection).get_columns("partner_profiles")}
        assert "discount_percentage" in partner_cols

        order_cols = {c["name"] for c in inspect(connection).get_columns("orders")}
        assert "subtotal_before_discount" in order_cols
        assert "discount_percentage" in order_cols
        assert "total_discount" in order_cols
        assert "final_total" in order_cols

        order_item_cols = {c["name"] for c in inspect(connection).get_columns("order_items")}
        assert "original_price" in order_item_cols
        assert "discount_percentage" in order_item_cols
        assert "discount_amount" in order_item_cols
        assert "discounted_price" in order_item_cols

        with Operations.context(MigrationContext.configure(connection)):
            migration.downgrade()

        tables_after = set(inspect(connection).get_table_names())
        assert "point_transactions" not in tables_after
        pr_cols_after = {c["name"] for c in inspect(connection).get_columns("points_rules")}
        assert "conversion_rate" not in pr_cols_after
        assert "point_value" not in pr_cols_after
        assert "version" not in pr_cols_after
        assert "parent_rule_id" not in pr_cols_after
        assert "is_current" not in pr_cols_after

    engine.dispose()


def test_point_transfers_migration_upgrade_and_downgrade() -> None:
    backend_dir = Path(__file__).resolve().parents[1]
    migration_path = (
        backend_dir
        / "migrations"
        / "versions"
        / "b3c4d5e6f7a8_create_point_transfers_table.py"
    )
    spec = importlib.util.spec_from_file_location(
        "point_transfers_migration", migration_path
    )
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "CREATE TABLE users (id INTEGER PRIMARY KEY, name VARCHAR(150))"
        )
        connection.exec_driver_sql(
            "CREATE TABLE points_rules (id INTEGER PRIMARY KEY, rule_name VARCHAR(120), category VARCHAR(50))"
        )
        connection.exec_driver_sql(
            "CREATE TABLE qr_codes (id INTEGER PRIMARY KEY, token VARCHAR(64))"
        )
        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()

        tables = set(inspect(connection).get_table_names())
        assert "point_transfers" in tables

        columns = {c["name"]: c for c in inspect(connection).get_columns("point_transfers")}
        assert "id" in columns
        assert "sender_id" in columns
        assert "recipient_id" in columns
        assert "amount" in columns
        assert "points_rule_id" in columns
        assert "qr_code_id" in columns
        assert "idempotency_key" in columns
        assert "remarks" in columns
        assert "created_at" in columns

        assert columns["sender_id"]["nullable"] is False
        assert columns["recipient_id"]["nullable"] is False
        assert columns["amount"]["nullable"] is False
        assert columns["points_rule_id"]["nullable"] is True
        assert columns["qr_code_id"]["nullable"] is True
        assert columns["idempotency_key"]["nullable"] is False

        indexes = {idx["name"]: idx for idx in inspect(connection).get_indexes("point_transfers")}
        assert "ix_point_transfers_sender_id" in indexes
        assert "ix_point_transfers_recipient_id" in indexes
        assert "ix_point_transfers_points_rule_id" in indexes
        assert "ix_point_transfers_qr_code_id" in indexes
        assert "ix_point_transfers_created_at" in indexes

        with Operations.context(MigrationContext.configure(connection)):
            migration.downgrade()

        tables_after = set(inspect(connection).get_table_names())
        assert "point_transfers" not in tables_after

    engine.dispose()


def test_payment_status_lifecycle_migration_upgrade_and_downgrade() -> None:
    backend_dir = Path(__file__).resolve().parents[1]
    migration_path = (
        backend_dir
        / "migrations"
        / "versions"
        / "c4d5e6f7a8b9_expand_payment_status_lifecycle.py"
    )
    spec = importlib.util.spec_from_file_location(
        "payment_status_lifecycle_migration", migration_path
    )
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "CREATE TABLE staff_payment_records (id INTEGER PRIMARY KEY, status VARCHAR(20) DEFAULT 'recorded')"
        )
        connection.exec_driver_sql(
            "CREATE TABLE payment_status_history (id INTEGER PRIMARY KEY, old_status VARCHAR(20), new_status VARCHAR(20))"
        )
        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()

        columns = {c["name"]: c for c in inspect(connection).get_columns("payment_status_history")}
        assert "remarks" in columns

        with Operations.context(MigrationContext.configure(connection)):
            migration.downgrade()

        columns_after = {c["name"]: c for c in inspect(connection).get_columns("payment_status_history")}
        assert "remarks" not in columns_after

    engine.dispose()


def test_m2m_staff_partner_session_notifications_migration_upgrade_and_downgrade() -> None:
    backend_dir = Path(__file__).resolve().parents[1]
    migration_path = (
        backend_dir
        / "migrations"
        / "versions"
        / "g1h2i3j4k5l6_m2m_staff_partner_session_notifications.py"
    )
    spec = importlib.util.spec_from_file_location(
        "m2m_staff_partner_session_notifications_migration", migration_path
    )
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        # 1. Setup pre-migration schema matching state after e6f7a8b9c0d1
        connection.exec_driver_sql(
            "CREATE TABLE users ("
            "    id INTEGER PRIMARY KEY,"
            "    name VARCHAR(150) NOT NULL,"
            "    mobile VARCHAR(20) NOT NULL UNIQUE,"
            "    password_hash VARCHAR(255) NOT NULL,"
            "    role VARCHAR(20) NOT NULL,"
            "    is_active BOOLEAN NOT NULL DEFAULT 1,"
            "    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP"
            ")"
        )
        connection.exec_driver_sql(
            "CREATE TABLE partner_profiles ("
            "    user_id INTEGER PRIMARY KEY,"
            "    business_name VARCHAR(200) NOT NULL,"
            "    business_address TEXT NOT NULL"
            ")"
        )
        connection.exec_driver_sql(
            "CREATE TABLE staff_profiles ("
            "    user_id INTEGER PRIMARY KEY,"
            "    staff_id VARCHAR(50) NOT NULL UNIQUE"
            ")"
        )
        connection.exec_driver_sql(
            "CREATE TABLE orders ("
            "    id INTEGER PRIMARY KEY,"
            "    order_number VARCHAR(50) NOT NULL"
            ")"
        )
        connection.exec_driver_sql(
            "CREATE TABLE staff_partner_assignments ("
            "    id INTEGER PRIMARY KEY,"
            "    staff_id INTEGER NOT NULL REFERENCES staff_profiles(user_id),"
            "    partner_id INTEGER NOT NULL REFERENCES partner_profiles(user_id),"
            "    assigned_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,"
            "    is_active BOOLEAN NOT NULL DEFAULT 1,"
            "    deactivated_at TIMESTAMP,"
            "    deactivated_by INTEGER REFERENCES users(id)"
            ")"
        )
        # Prior 1:1 active index created in d5e6f7a8b9c0
        connection.exec_driver_sql(
            "CREATE UNIQUE INDEX uq_staff_partner_assignments_active_partner "
            "ON staff_partner_assignments (partner_id) "
            "WHERE is_active = 1"
        )

        # Seed data: Admin, Staff1, Staff2, Partner1, Partner2, Orders
        connection.exec_driver_sql(
            "INSERT INTO users (id, name, mobile, password_hash, role) VALUES "
            "(1, 'Admin', '9000000001', 'hash', 'admin'), "
            "(2, 'Staff 1', '9000000002', 'hash', 'staff'), "
            "(3, 'Staff 2', '9000000003', 'hash', 'staff'), "
            "(4, 'Partner 1', '9000000004', 'hash', 'partner'), "
            "(5, 'Partner 2', '9000000005', 'hash', 'partner')"
        )
        connection.exec_driver_sql(
            "INSERT INTO staff_profiles (user_id, staff_id) VALUES (2, 'STF-01'), (3, 'STF-02')"
        )
        connection.exec_driver_sql(
            "INSERT INTO partner_profiles (user_id, business_name, business_address) VALUES "
            "(4, 'Partner Store 1', 'City A'), (5, 'Partner Store 2', 'City B')"
        )
        connection.exec_driver_sql(
            "INSERT INTO orders (id, order_number) VALUES (101, 'ORD-101'), (102, 'ORD-102')"
        )

        # Under the old index, only 1 active staff can be assigned to Partner 4
        connection.exec_driver_sql(
            "INSERT INTO staff_partner_assignments (id, staff_id, partner_id, is_active) VALUES (1, 2, 4, 1)"
        )
        with pytest.raises(Exception):
            connection.exec_driver_sql(
                "INSERT INTO staff_partner_assignments (id, staff_id, partner_id, is_active) VALUES (2, 3, 4, 1)"
            )

        # =====================================================================
        # 2. UPGRADE
        # =====================================================================
        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()

        # A. Old assignment index is replaced with correct pair-level index
        inspector = inspect(connection)
        spa_indexes = {idx["name"]: idx for idx in inspector.get_indexes("staff_partner_assignments")}
        assert "uq_staff_partner_assignments_active_partner" not in spa_indexes
        assert "uq_staff_partner_assignments_active_pair" in spa_indexes
        assert spa_indexes["uq_staff_partner_assignments_active_pair"]["unique"] == 1

        # B. Multiple staff can be active for one partner
        connection.exec_driver_sql(
            "INSERT INTO staff_partner_assignments (id, staff_id, partner_id, is_active) VALUES (2, 3, 4, 1)"
        )

        # C. Multiple partners can be assigned to one staff
        connection.exec_driver_sql(
            "INSERT INTO staff_partner_assignments (id, staff_id, partner_id, is_active) VALUES (3, 2, 5, 1)"
        )

        # D. Duplicate active pairs are rejected by the database
        with pytest.raises(Exception):
            connection.exec_driver_sql(
                "INSERT INTO staff_partner_assignments (id, staff_id, partner_id, is_active) VALUES (4, 2, 4, 1)"
            )

        # Inactive duplicate pairs are allowed
        connection.exec_driver_sql(
            "INSERT INTO staff_partner_assignments (id, staff_id, partner_id, is_active) VALUES (5, 2, 4, 0)"
        )

        # E. session_token column and index are created
        user_cols = {c["name"]: c for c in inspector.get_columns("users")}
        assert "session_token" in user_cols
        assert user_cols["session_token"]["nullable"] is True
        user_indexes = {idx["name"] for idx in inspector.get_indexes("users")}
        assert "ix_users_session_token" in user_indexes

        # F. Notifications table, columns, foreign keys, indexes, and unique constraint
        tables = set(inspector.get_table_names())
        assert "notifications" in tables

        notif_cols = {c["name"]: c for c in inspector.get_columns("notifications")}
        assert {"id", "user_id", "type", "title", "body", "order_id", "is_read", "created_at"}.issubset(notif_cols)

        notif_indexes = {idx["name"] for idx in inspector.get_indexes("notifications")}
        assert {"ix_notifications_user_id", "ix_notifications_is_read", "ix_notifications_created_at"}.issubset(
            notif_indexes
        )

        notif_uqs = inspector.get_unique_constraints("notifications")
        user_order_uq = [uq for uq in notif_uqs if set(uq["column_names"]) == {"user_id", "order_id"}]
        assert len(user_order_uq) == 1
        assert user_order_uq[0]["name"] == "uq_notifications_user_order"

        # Unique user/order constraint is enforced by the database
        connection.exec_driver_sql(
            "INSERT INTO notifications (id, user_id, type, title, body, order_id, is_read) "
            "VALUES (1, 2, 'new_order', 'Order 101', 'Details', 101, 0)"
        )
        with pytest.raises(Exception):
            connection.exec_driver_sql(
                "INSERT INTO notifications (id, user_id, type, title, body, order_id, is_read) "
                "VALUES (2, 2, 'new_order', 'Duplicate', 'Details', 101, 0)"
            )

        # =====================================================================
        # 3. DOWNGRADE SAFETY
        # Multiple active staff (Staff 1 and Staff 2) exist for Partner 4.
        # Downgrade must fail safely before making any schema or data changes.
        # =====================================================================
        with Operations.context(MigrationContext.configure(connection)):
            with pytest.raises(RuntimeError) as exc_info:
                migration.downgrade()
            assert "multiple active staff" in str(exc_info.value)
            assert "4" in str(exc_info.value)

        # Verify failed downgrade does NOT leave the database partially downgraded:
        inspector_after_failed = inspect(connection)
        assert "notifications" in set(inspector_after_failed.get_table_names())
        assert "session_token" in {c["name"] for c in inspector_after_failed.get_columns("users")}
        assert "uq_staff_partner_assignments_active_pair" in {
            idx["name"] for idx in inspector_after_failed.get_indexes("staff_partner_assignments")
        }

        # Verify no assignment data was deleted
        row_count = connection.exec_driver_sql("SELECT COUNT(*) FROM staff_partner_assignments").scalar()
        assert row_count == 4

        # =====================================================================
        # 4. NORMAL DOWNGRADE
        # Resolve the conflict by deactivating the second staff for Partner 4.
        # =====================================================================
        connection.exec_driver_sql(
            "UPDATE staff_partner_assignments SET is_active = 0 WHERE id = 2"
        )

        with Operations.context(MigrationContext.configure(connection)):
            migration.downgrade()

        # Verify normal downgrade succeeds and restores old index
        inspector_downgraded = inspect(connection)
        assert "notifications" not in set(inspector_downgraded.get_table_names())
        assert "session_token" not in {c["name"] for c in inspector_downgraded.get_columns("users")}

        downgraded_spa_indexes = {
            idx["name"]: idx for idx in inspector_downgraded.get_indexes("staff_partner_assignments")
        }
        assert "uq_staff_partner_assignments_active_pair" not in downgraded_spa_indexes
        assert "uq_staff_partner_assignments_active_partner" in downgraded_spa_indexes
        assert downgraded_spa_indexes["uq_staff_partner_assignments_active_partner"]["unique"] == 1

        # Restored index prevents multiple active staff for Partner 4 again
        with pytest.raises(Exception):
            connection.exec_driver_sql(
                "INSERT INTO staff_partner_assignments (id, staff_id, partner_id, is_active) VALUES (6, 3, 4, 1)"
            )

    engine.dispose()
