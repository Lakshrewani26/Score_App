from __future__ import annotations

from decimal import Decimal
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.config import settings
from app.core.pricing import calculate_mrp, is_mrp_consistent
from app.core.security import create_access_token, hash_password
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.models import (
    CustomerProfile,
    Order,
    OrderItem,
    OrderStatusHistory,
    PartnerProfile,
    Product,
    ProductCategory,
    StaffPartnerAssignment,
    StaffProfile,
    User,
)

TEST_SECRET_KEY = "test-secret-key-score-app-admin-panel-minimum-32-chars-long"


@pytest.fixture(autouse=True)
def configure_test_jwt_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "jwt_secret_key", TEST_SECRET_KEY)
    monkeypatch.setattr(settings, "jwt_algorithm", "HS256")
    monkeypatch.setattr(settings, "jwt_access_token_expire_minutes", 60)


@pytest.fixture
def test_engine():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(
        bind=engine,
        tables=[
            User.__table__,
            CustomerProfile.__table__,
            PartnerProfile.__table__,
            StaffProfile.__table__,
            ProductCategory.__table__,
            Product.__table__,
            Order.__table__,
            OrderItem.__table__,
            OrderStatusHistory.__table__,
            StaffPartnerAssignment.__table__,
        ],
    )
    yield engine
    engine.dispose()


@pytest.fixture
def db_session(test_engine):
    with Session(test_engine, expire_on_commit=False) as session:
        yield session


@pytest.fixture
def client(test_engine):
    def override_get_db():
        with Session(test_engine, expire_on_commit=False) as session:
            yield session

    previous_overrides = app.dependency_overrides.copy()
    app.dependency_overrides[get_db] = override_get_db

    with TestClient(app) as test_client:
        yield test_client

    app.dependency_overrides.clear()
    app.dependency_overrides.update(previous_overrides)


def _create_user(db: Session, *, name: str, mobile: str, role: str) -> User:
    user = User(
        name=name,
        mobile=mobile,
        password_hash=hash_password("Secret123!"),
        role=role,
        is_active=True,
    )
    db.add(user)
    db.flush()
    if role == "partner":
        db.add(PartnerProfile(user_id=user.id, business_name=f"{name} Shop", business_address="Pune", discount_percentage=Decimal("10.00")))
    elif role == "staff":
        db.add(StaffProfile(user_id=user.id, staff_id=f"STF-{user.id:04d}"))
    elif role == "customer":
        db.add(CustomerProfile(user_id=user.id, state="Maharashtra", city="Pune"))
    db.commit()
    db.refresh(user)
    return user


def _auth_headers(user: User) -> dict[str, str]:
    token = create_access_token(subject=str(user.id), role=user.role, mobile=user.mobile)
    return {"Authorization": f"Bearer {token}"}


# ==============================================================================
# 1. Authoritative Calculation Tests (14% Rule)
# ==============================================================================

def test_calculation_rule_examples() -> None:
    # 100 -> 114
    assert calculate_mrp(Decimal("100.00")) == Decimal("114.00")
    # 200 -> 228
    assert calculate_mrp(Decimal("200.00")) == Decimal("228.00")
    # 500 -> 570
    assert calculate_mrp(Decimal("500.00")) == Decimal("570.00")
    # 1,000 -> 1,140
    assert calculate_mrp(Decimal("1000.00")) == Decimal("1140.00")
    # 1,250 -> 1,425
    assert calculate_mrp(Decimal("1250.00")) == Decimal("1425.00")
    # 2,500 -> 2,850
    assert calculate_mrp(Decimal("2500.00")) == Decimal("2850.00")


def test_calculation_decimals_and_rounding() -> None:
    # 105.50 * 1.14 = 120.27
    assert calculate_mrp(Decimal("105.50")) == Decimal("120.27")
    # 99.99 * 1.14 = 113.9886 -> 113.99
    assert calculate_mrp(Decimal("99.99")) == Decimal("113.99")
    # 0.01 * 1.14 = 0.0114 -> 0.01
    assert calculate_mrp(Decimal("0.01")) == Decimal("0.01")
    # Integer inputs
    assert calculate_mrp(100) == Decimal("114.00")
    assert calculate_mrp(500) == Decimal("570.00")


def test_zero_and_missing_prices() -> None:
    assert calculate_mrp(Decimal("0.00")) == Decimal("0.00")
    assert calculate_mrp(0) == Decimal("0.00")
    assert calculate_mrp(None) is None


def test_negative_price_validation() -> None:
    with pytest.raises(ValueError, match="Price cannot be negative"):
        calculate_mrp(Decimal("-10.00"))


def test_is_mrp_consistent_helper() -> None:
    assert is_mrp_consistent(Decimal("100.00"), Decimal("114.00")) is True
    assert is_mrp_consistent(Decimal("500.00"), Decimal("570.00")) is True
    assert is_mrp_consistent(Decimal("100.00"), Decimal("120.00")) is False
    assert is_mrp_consistent(Decimal("100.00"), Decimal("100.00")) is False
    assert is_mrp_consistent(None, None) is True


# ==============================================================================
# 2. Backend Admin Catalogue Pricing Tests
# ==============================================================================

def test_admin_create_product_auto_computes_mrp(client: TestClient, db_session: Session) -> None:
    admin = _create_user(db_session, name="Admin Price", mobile="9888800001", role="admin")
    cat = ProductCategory(name="Filters", is_active=True)
    db_session.add(cat)
    db_session.commit()

    headers = _auth_headers(admin)

    # 1. Providing only list_price: MRP is automatically calculated (100 -> 114)
    payload1 = {
        "product_code": "FIL-100",
        "name": "Oil Filter 100",
        "category_id": cat.id,
        "vehicle_type": "2-Wheeler",
        "list_price": 100.00,
    }
    resp1 = client.post("/api/v1/admin/catalogue/products", json=payload1, headers=headers)
    assert resp1.status_code == 201
    data1 = resp1.json()
    assert Decimal(str(data1["list_price"])) == Decimal("100.00")
    assert Decimal(str(data1["price"])) == Decimal("114.00")

    # 2. Providing list_price and consistent MRP (500 -> 570)
    payload2 = {
        "product_code": "FIL-500",
        "name": "Air Filter 500",
        "category_id": cat.id,
        "vehicle_type": "3-Wheeler",
        "list_price": 500.00,
        "price": 570.00,
    }
    resp2 = client.post("/api/v1/admin/catalogue/products", json=payload2, headers=headers)
    assert resp2.status_code == 201
    data2 = resp2.json()
    assert Decimal(str(data2["list_price"])) == Decimal("500.00")
    assert Decimal(str(data2["price"])) == Decimal("570.00")

    # 3. Providing inconsistent MRP (e.g. list_price 500, price 500 or 600) -> 422
    payload3 = {
        "product_code": "FIL-INCONSISTENT",
        "name": "Inconsistent Filter",
        "category_id": cat.id,
        "vehicle_type": "2-Wheeler",
        "list_price": 500.00,
        "price": 500.00,  # Old behavior: list_price passed as MRP
    }
    resp3 = client.post("/api/v1/admin/catalogue/products", json=payload3, headers=headers)
    assert resp3.status_code == 422
    assert "MRP must be List Price + 14%" in resp3.text


def test_admin_update_product_recalculates_mrp(client: TestClient, db_session: Session) -> None:
    admin = _create_user(db_session, name="Admin Updater", mobile="9888800002", role="admin")
    cat = ProductCategory(name="Clutch", is_active=True)
    db_session.add(cat)
    db_session.commit()

    headers = _auth_headers(admin)

    # Create product with list_price = 1000.00 -> MRP = 1140.00
    create_payload = {
        "product_code": "CLT-1000",
        "name": "Clutch Plate 1000",
        "category_id": cat.id,
        "vehicle_type": "2-Wheeler",
        "list_price": 1000.00,
    }
    create_resp = client.post("/api/v1/admin/catalogue/products", json=create_payload, headers=headers)
    assert create_resp.status_code == 201
    prod_id = create_resp.json()["id"]

    # Update list_price to 1250.00 -> MRP must automatically become 1425.00
    update_resp = client.post(
        f"/api/v1/admin/catalogue/products/{prod_id}/update",
        json={"list_price": 1250.00},
        headers=headers,
    )
    assert update_resp.status_code == 200
    updated_data = update_resp.json()
    assert Decimal(str(updated_data["list_price"])) == Decimal("1250.00")
    assert Decimal(str(updated_data["price"])) == Decimal("1425.00")


def test_admin_update_product_null_list_price_blocks_independent_mrp(
    client: TestClient, db_session: Session
) -> None:
    admin = _create_user(db_session, name="Admin Null LP", mobile="9888800003", role="admin")
    cat = ProductCategory(name="Gaskets", is_active=True)
    db_session.add(cat)
    db_session.flush()

    prod = Product(
        category_id=cat.id,
        product_code="GSK-NULL-01",
        name="Cylinder Head Gasket",
        vehicle_type="2-Wheeler",
        price=None,
        list_price=None,
        is_active=True,
    )
    db_session.add(prod)
    db_session.commit()
    db_session.refresh(prod)

    headers = _auth_headers(admin)

    # 1. Direct MRP update when list_price is NULL must be rejected (422)
    direct_mrp_resp = client.post(
        f"/api/v1/admin/catalogue/products/{prod.id}/update",
        json={"price": 500.00},
        headers=headers,
    )
    assert direct_mrp_resp.status_code == 422
    assert "Cannot set MRP when List Price is NULL" in direct_mrp_resp.text

    db_session.refresh(prod)
    assert prod.list_price is None
    assert prod.price is None

    # 2. Explicitly setting list_price=None and non-null price in same payload must be rejected (422)
    schema_loophole_resp = client.post(
        f"/api/v1/admin/catalogue/products/{prod.id}/update",
        json={"list_price": None, "price": 500.00},
        headers=headers,
    )
    assert schema_loophole_resp.status_code == 422
    assert "Cannot set MRP when List Price is NULL" in schema_loophole_resp.text

    # 3. Updating non-price fields or explicitly passing price=None preserves both NULL
    non_price_resp = client.post(
        f"/api/v1/admin/catalogue/products/{prod.id}/update",
        json={"name": "Updated Gasket", "price": None},
        headers=headers,
    )
    assert non_price_resp.status_code == 200
    assert non_price_resp.json()["name"] == "Updated Gasket"
    assert non_price_resp.json()["list_price"] is None
    assert non_price_resp.json()["price"] is None

    # 4. Setting list_price recalculates MRP automatically (200 -> 228)
    set_lp_resp = client.post(
        f"/api/v1/admin/catalogue/products/{prod.id}/update",
        json={"list_price": 200.00},
        headers=headers,
    )
    assert set_lp_resp.status_code == 200
    assert Decimal(str(set_lp_resp.json()["list_price"])) == Decimal("200.00")
    assert Decimal(str(set_lp_resp.json()["price"])) == Decimal("228.00")

    # 5. Direct MRP update when list_price exists: inconsistent rejected (422), consistent accepted (200)
    bad_mrp_resp = client.post(
        f"/api/v1/admin/catalogue/products/{prod.id}/update",
        json={"price": 250.00},
        headers=headers,
    )
    assert bad_mrp_resp.status_code == 422
    assert "MRP must be List Price + 14%" in bad_mrp_resp.text

    good_mrp_resp = client.post(
        f"/api/v1/admin/catalogue/products/{prod.id}/update",
        json={"price": 228.00},
        headers=headers,
    )
    assert good_mrp_resp.status_code == 200
    assert Decimal(str(good_mrp_resp.json()["price"])) == Decimal("228.00")

    # 6. Clearing list_price to None clears both list_price and price to None
    clear_resp = client.post(
        f"/api/v1/admin/catalogue/products/{prod.id}/update",
        json={"list_price": None},
        headers=headers,
    )
    assert clear_resp.status_code == 200
    assert clear_resp.json()["list_price"] is None
    assert clear_resp.json()["price"] is None


# ==============================================================================
# 3. Role-Based Catalogue Visibility Tests
# ==============================================================================

def test_strict_role_based_catalogue_visibility(client: TestClient, db_session: Session) -> None:
    admin = _create_user(db_session, name="Admin", mobile="9888800010", role="admin")
    partner = _create_user(db_session, name="Partner", mobile="9888800011", role="partner")
    staff = _create_user(db_session, name="Staff", mobile="9888800012", role="staff")
    customer = _create_user(db_session, name="Customer", mobile="9888800013", role="customer")

    cat = ProductCategory(name="Electricals", is_active=True)
    db_session.add(cat)
    db_session.flush()

    p = Product(
        category_id=cat.id,
        product_code="ELE-100",
        name="Ignition Switch",
        vehicle_type="2-Wheeler",
        price=Decimal("114.00"),  # MRP
        list_price=Decimal("100.00"),  # List Price
        is_active=True,
    )
    db_session.add(p)
    db_session.commit()

    # 1. Customer: sees MRP only, list_price is NEVER exposed
    cust_resp = client.get("/api/v1/products", headers=_auth_headers(customer))
    assert cust_resp.status_code == 200
    cust_item = cust_resp.json()["items"][0]
    assert Decimal(str(cust_item["price"])) == Decimal("114.00")
    assert "list_price" not in cust_item

    # 2. Public / unauthenticated: sees MRP only
    public_resp = client.get("/api/v1/products")
    assert public_resp.status_code == 200
    pub_item = public_resp.json()["items"][0]
    assert Decimal(str(pub_item["price"])) == Decimal("114.00")
    assert "list_price" not in pub_item

    # 3. Partner: sees both List Price and MRP
    prt_resp = client.get("/api/v1/products", headers=_auth_headers(partner))
    assert prt_resp.status_code == 200
    prt_item = prt_resp.json()["items"][0]
    assert Decimal(str(prt_item["price"])) == Decimal("114.00")
    assert Decimal(str(prt_item["list_price"])) == Decimal("100.00")

    # 4. Staff: sees both List Price and MRP
    stf_resp = client.get("/api/v1/products", headers=_auth_headers(staff))
    assert stf_resp.status_code == 200
    stf_item = stf_resp.json()["items"][0]
    assert Decimal(str(stf_item["price"])) == Decimal("114.00")
    assert Decimal(str(stf_item["list_price"])) == Decimal("100.00")

    # 5. Admin: sees both List Price and MRP
    adm_resp = client.get("/api/v1/admin/catalogue/products", headers=_auth_headers(admin))
    assert adm_resp.status_code == 200
    adm_item = adm_resp.json()["items"][0]
    assert Decimal(str(adm_item["price"])) == Decimal("114.00")
    assert Decimal(str(adm_item["list_price"])) == Decimal("100.00")


# ==============================================================================
# 4. Historical Order Safety Tests
# ==============================================================================

def test_historical_orders_unaltered_by_catalogue_price_changes(client: TestClient, db_session: Session) -> None:
    partner = _create_user(db_session, name="Safe Partner", mobile="9888800021", role="partner")
    admin = _create_user(db_session, name="Safe Admin", mobile="9888800022", role="admin")

    cat = ProductCategory(name="Brake Parts", is_active=True)
    db_session.add(cat)
    db_session.flush()

    p = Product(
        category_id=cat.id,
        product_code="BRK-SAFE-01",
        name="Safe Brake Shoe",
        vehicle_type="2-Wheeler",
        price=Decimal("114.00"),  # MRP
        list_price=Decimal("100.00"),  # List Price
        is_active=True,
    )
    db_session.add(p)
    db_session.commit()

    # Partner creates order: calculation base is List Price 100.00, partner discount 10% = 10.00 -> final total 90.00
    partner_headers = _auth_headers(partner)
    order_resp = client.post(
        "/api/v1/orders",
        json={"items": [{"product_id": p.id, "quantity": 1}]},
        headers=partner_headers,
    )
    assert order_resp.status_code == 201
    order_id = order_resp.json()["id"]
    saved_item = order_resp.json()["items"][0]
    assert Decimal(str(saved_item["mrp"])) == Decimal("114.00")
    assert Decimal(str(saved_item["list_price"])) == Decimal("100.00")
    assert Decimal(str(saved_item["original_price"])) == Decimal("100.00")
    assert Decimal(str(saved_item["unit_price"])) == Decimal("90.00")
    assert Decimal(str(order_resp.json()["final_total"])) == Decimal("90.00")

    # Admin modifies catalogue price drastically (List Price 500.00 -> MRP 570.00)
    admin_headers = _auth_headers(admin)
    update_resp = client.post(
        f"/api/v1/admin/catalogue/products/{p.id}/update",
        json={"list_price": 500.00},
        headers=admin_headers,
    )
    assert update_resp.status_code == 200

    # Retrieve existing historical order: must be COMPLETELY UNCHANGED
    order_detail_resp = client.get(f"/api/v1/orders/{order_id}", headers=partner_headers)
    assert order_detail_resp.status_code == 200
    detail_data = order_detail_resp.json()
    detail_item = detail_data["items"][0]
    assert Decimal(str(detail_item["mrp"])) == Decimal("114.00")
    assert Decimal(str(detail_item["list_price"])) == Decimal("100.00")
    assert Decimal(str(detail_item["original_price"])) == Decimal("100.00")
    assert Decimal(str(detail_item["unit_price"])) == Decimal("90.00")
    assert Decimal(str(detail_data["final_total"])) == Decimal("90.00")
