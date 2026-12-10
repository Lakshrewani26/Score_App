from __future__ import annotations

import os
from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.security import create_access_token, generate_session_token, hash_password
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.models import (
    CustomerProfile,
    Notification,
    Order,
    OrderItem,
    OtpVerification,
    PartnerProfile,
    PointTransaction,
    PointTransfer,
    PointsRule,
    Product,
    ProductCategory,
    QrBatch,
    QrCode,
    StaffPartnerAssignment,
    StaffPaymentRecord,
    StaffProfile,
    User,
)
from app.services import account_deletion_service


@pytest.fixture
def deletion_engine():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    yield engine
    engine.dispose()


@pytest.fixture
def deletion_db(deletion_engine) -> Generator[Session, None, None]:
    with Session(deletion_engine) as session:
        yield session


@pytest.fixture
def deletion_client(deletion_engine) -> Generator[TestClient, None, None]:
    def override_get_db() -> Generator[Session, None, None]:
        with Session(deletion_engine) as session:
            yield session

    previous_overrides = app.dependency_overrides.copy()
    app.dependency_overrides[get_db] = override_get_db

    with TestClient(app) as test_client:
        yield test_client

    app.dependency_overrides.clear()
    app.dependency_overrides.update(previous_overrides)


def _make_auth_header(user: User) -> dict[str, str]:
    token = create_access_token(
        subject=str(user.id),
        role=user.role,
        mobile=user.mobile,
        session_id=user.session_token,
    )
    return {"Authorization": f"Bearer {token}"}


def _create_user(
    db: Session,
    *,
    name: str,
    mobile: str,
    role: str,
    password: str = "Secret123!",
    is_active: bool = True,
    with_session: bool = True,
) -> User:
    user = User(
        name=name,
        mobile=mobile,
        password_hash=hash_password(password),
        role=role,
        is_active=is_active,
        session_token=generate_session_token() if with_session else None,
    )
    db.add(user)
    db.flush()
    return user


# ---------------------------------------------------------------------------
# 1. Hard deletion (no historical references)
# ---------------------------------------------------------------------------


def test_customer_hard_delete_without_history(deletion_db: Session, deletion_client: TestClient) -> None:
    customer = _create_user(deletion_db, name="Clean Customer", mobile="9000000001", role="customer")
    deletion_db.add(CustomerProfile(user_id=customer.id, state="KA", city="BLR", segment="Auto"))
    deletion_db.add(
        OtpVerification(
            mobile=customer.mobile,
            otp_hash="hashed-otp",
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
        )
    )
    deletion_db.add(
        Notification(user_id=customer.id, type="info", title="Welcome", body="Hello")
    )

    other = _create_user(deletion_db, name="Other Customer", mobile="9000000002", role="customer")
    deletion_db.add(CustomerProfile(user_id=other.id, state="MH", city="BOM", segment="Auto"))
    deletion_db.add(
        OtpVerification(
            mobile=other.mobile,
            otp_hash="other-otp",
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
        )
    )
    deletion_db.add(
        Notification(user_id=other.id, type="info", title="Other", body="Stay intact")
    )
    deletion_db.commit()

    customer_id = customer.id
    headers = _make_auth_header(customer)
    res = deletion_client.delete("/api/v1/customer/account", headers=headers)
    assert res.status_code == 200
    body = res.json()
    assert body["action"] == "deleted"
    assert "9000000001" not in body["message"]

    deletion_db.expire_all()
    assert deletion_db.get(User, customer_id) is None
    assert deletion_db.get(CustomerProfile, customer_id) is None
    assert deletion_db.scalar(select(OtpVerification).where(OtpVerification.mobile == "9000000001")) is None
    assert deletion_db.scalar(select(Notification).where(Notification.user_id == customer_id)) is None

    # Unrelated user remains untouched
    assert deletion_db.get(User, other.id) is not None
    assert deletion_db.get(CustomerProfile, other.id) is not None
    assert deletion_db.scalar(select(OtpVerification).where(OtpVerification.mobile == "9000000002")) is not None
    assert deletion_db.scalar(select(Notification).where(Notification.user_id == other.id)) is not None

    # Original mobile can register again
    reg_res = deletion_client.post(
        "/api/v1/auth/customer/register",
        json={
            "name": "Re-registered Customer",
            "mobile": "9000000001",
            "password": "NewPassword123!",
        },
    )
    assert reg_res.status_code == 201
    assert reg_res.json()["user"]["mobile"] == "9000000001"


# ---------------------------------------------------------------------------
# 2. Anonymization (with historical references)
# ---------------------------------------------------------------------------


def test_customer_anonymized_when_history_exists(deletion_db: Session, deletion_client: TestClient) -> None:
    admin = _create_user(deletion_db, name="Admin", mobile="9000000010", role="admin")
    customer = _create_user(deletion_db, name="Loyal Customer", mobile="9000000011", role="customer")
    partner = _create_user(deletion_db, name="Partner P", mobile="9000000012", role="partner")
    deletion_db.add(CustomerProfile(user_id=customer.id, state="KA", city="BLR", segment="Retail"))
    deletion_db.add(PartnerProfile(user_id=partner.id, business_name="P Biz", business_address="Addr"))

    rule = PointsRule(
        rule_name="Scan Rule",
        category="product_qr_scan",
        points_awarded=50,
        created_by=admin.id,
    )
    deletion_db.add(rule)
    deletion_db.flush()

    batch = QrBatch(batch_number="BATCH-DEL-1", qr_type="product", quantity=1, created_by=admin.id)
    deletion_db.add(batch)
    deletion_db.flush()

    qr = QrCode(batch_id=batch.id, qr_type="product", token="tok-del-1", code_data="data-1")
    deletion_db.add(qr)
    deletion_db.flush()

    pt = PointTransaction(
        user_id=customer.id,
        qr_code_id=qr.id,
        qr_token=qr.token,
        points_rule_id=rule.id,
        points_awarded=50,
        qr_type="product",
    )
    transfer = PointTransfer(
        sender_id=customer.id,
        recipient_id=partner.id,
        amount=20,
        idempotency_key="idem-del-1",
    )
    otp = OtpVerification(
        mobile=customer.mobile,
        otp_hash="otp-hash",
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
    )
    deletion_db.add_all([pt, transfer, otp])
    deletion_db.commit()

    old_headers = _make_auth_header(customer)
    res = deletion_client.delete("/api/v1/customer/account", headers=old_headers)
    assert res.status_code == 200
    assert res.json()["action"] == "anonymized"

    deletion_db.expire_all()
    refreshed = deletion_db.get(User, customer.id)
    assert refreshed is not None
    assert refreshed.name == f"Deleted User #{customer.id}"
    assert refreshed.mobile == f"del_{customer.id}"
    assert refreshed.password_hash == "!DELETED"
    assert refreshed.is_active is False
    assert refreshed.session_token == "REVOKED"
    assert refreshed.deleted_at is not None
    assert refreshed.is_anonymized is True
    assert deletion_db.get(CustomerProfile, customer.id) is None
    assert deletion_db.scalar(select(OtpVerification).where(OtpVerification.mobile == "9000000011")) is None

    # Historical records remain intact
    assert deletion_db.get(PointTransaction, pt.id) is not None
    assert deletion_db.get(PointTransfer, transfer.id) is not None

    # Existing JWT is rejected
    bal_res = deletion_client.get("/api/v1/customer/balance", headers=old_headers)
    assert bal_res.status_code in (401, 403)

    # Password authentication fails for both original mobile and anonymized mobile
    for login_mobile in ("9000000011", f"del_{customer.id}"):
        login_res = deletion_client.post(
            "/api/v1/auth/login",
            json={"mobile": login_mobile, "password": "Secret123!"},
        )
        assert login_res.status_code == 401

    # Original mobile can be used for a new registration
    reg_res = deletion_client.post(
        "/api/v1/auth/customer/register",
        json={
            "name": "New Owner",
            "mobile": "9000000011",
            "password": "NewPassword123!",
        },
    )
    assert reg_res.status_code == 201
    assert reg_res.json()["user"]["id"] != customer.id


# ---------------------------------------------------------------------------
# 3. Staff & Partner anonymization + assignment closure + reports/PDFs
# ---------------------------------------------------------------------------


def test_staff_and_partner_anonymization_closes_assignments_and_preserves_reports(
    deletion_db: Session,
    deletion_client: TestClient,
) -> None:
    admin = _create_user(deletion_db, name="Super Admin", mobile="9000000020", role="admin")
    staff = _create_user(deletion_db, name="Staff S", mobile="9000000021", role="staff")
    partner1 = _create_user(deletion_db, name="Partner One", mobile="9000000022", role="partner")
    partner2 = _create_user(deletion_db, name="Partner Two", mobile="9000000023", role="partner")

    deletion_db.add(StaffProfile(user_id=staff.id, staff_id="STF-21"))
    deletion_db.add(
        PartnerProfile(
            user_id=partner1.id,
            business_name="Partner One Motors",
            business_address="123 Main Rd",
            partner_code="PRT-01",
        )
    )
    deletion_db.add(
        PartnerProfile(
            user_id=partner2.id,
            business_name="Partner Two Motors",
            business_address="456 Side Rd",
            partner_code="PRT-02",
        )
    )
    deletion_db.flush()

    asgn1 = StaffPartnerAssignment(staff_id=staff.id, partner_id=partner1.id, is_active=True)
    asgn2 = StaffPartnerAssignment(staff_id=staff.id, partner_id=partner2.id, is_active=True)
    deletion_db.add_all([asgn1, asgn2])

    cat = ProductCategory(name="Brakes")
    deletion_db.add(cat)
    deletion_db.flush()
    prod = Product(
        category_id=cat.id,
        product_code="BRK-1",
        name="Brake Pad",
        vehicle_type="2-Wheeler",
        price=Decimal("500.00"),
    )
    deletion_db.add(prod)
    deletion_db.flush()

    order = Order(
        order_number="ORD-DEL-1",
        partner_id=partner1.id,
        assigned_staff_id=staff.id,
        staff_attribution_status="assigned",
        status="approved_processing",
        final_total=Decimal("500.00"),
    )
    deletion_db.add(order)
    deletion_db.flush()
    deletion_db.add(OrderItem(order_id=order.id, product_id=prod.id, quantity=1, unit_price=Decimal("500.00")))

    payment = StaffPaymentRecord(
        staff_id=staff.id,
        partner_id=partner1.id,
        amount=Decimal("250.00"),
        payment_method="cash",
        status="approved",
        recorded_by=staff.id,
    )
    deletion_db.add(payment)
    deletion_db.commit()

    # Anonymize Staff
    staff_res = account_deletion_service.delete_or_anonymize_user(
        deletion_db, user_id=staff.id, actor_id=admin.id
    )
    assert staff_res.action == "anonymized"

    # Anonymize both Partners (verifies partner_code=None does not collide on UNIQUE)
    p1_res = account_deletion_service.delete_or_anonymize_user(
        deletion_db, user_id=partner1.id, actor_id=admin.id
    )
    p2_res = account_deletion_service.delete_or_anonymize_user(
        deletion_db, user_id=partner2.id, actor_id=admin.id
    )
    assert p1_res.action == "anonymized"
    assert p2_res.action == "anonymized"

    deletion_db.expire_all()
    for a_id in (asgn1.id, asgn2.id):
        asgn = deletion_db.get(StaffPartnerAssignment, a_id)
        assert asgn is not None
        assert asgn.is_active is False
        assert asgn.deactivated_at is not None
        assert asgn.deactivated_by == admin.id

    sp = deletion_db.get(StaffProfile, staff.id)
    assert sp is not None and sp.staff_id == f"del_{staff.id}"

    pp1 = deletion_db.get(PartnerProfile, partner1.id)
    pp2 = deletion_db.get(PartnerProfile, partner2.id)
    assert pp1 is not None and pp1.partner_code is None
    assert pp2 is not None and pp2.partner_code is None
    assert pp1.business_name == f"Deleted Partner #{partner1.id}"

    # Historical records intact
    assert deletion_db.get(Order, order.id) is not None
    assert deletion_db.get(StaffPaymentRecord, payment.id) is not None

    # Admin reports & PDF generation still work with anonymized profiles
    admin_headers = _make_auth_header(admin)
    staff_report = deletion_client.get("/api/v1/admin/reports/staff-wise", headers=admin_headers)
    assert staff_report.status_code == 200
    partner_report = deletion_client.get("/api/v1/admin/reports/partner-wise", headers=admin_headers)
    assert partner_report.status_code == 200
    pdf_res = deletion_client.get(f"/api/v1/admin/orders/{order.id}/pdf", headers=admin_headers)
    assert pdf_res.status_code == 200
    assert pdf_res.headers["content-type"] == "application/pdf"


# ---------------------------------------------------------------------------
# 4. Admin safeguards & last active Admin protection
# ---------------------------------------------------------------------------


def test_admin_cannot_edit_or_reactivate_anonymized_user(
    deletion_db: Session,
    deletion_client: TestClient,
) -> None:
    admin = _create_user(deletion_db, name="Admin", mobile="9000000030", role="admin")
    customer = _create_user(deletion_db, name="Hist Cust", mobile="9000000031", role="customer")
    partner = _create_user(deletion_db, name="Partner", mobile="9000000032", role="partner")
    deletion_db.add(
        PointTransfer(
            sender_id=customer.id,
            recipient_id=partner.id,
            amount=10,
            idempotency_key="idem-admin-guard",
        )
    )
    deletion_db.commit()

    account_deletion_service.delete_or_anonymize_user(
        deletion_db, user_id=customer.id, actor_id=customer.id
    )

    admin_headers = _make_auth_header(admin)
    edit_res = deletion_client.patch(
        f"/api/v1/admin/users/{customer.id}",
        headers=admin_headers,
        json={"name": "Hack Name"},
    )
    assert edit_res.status_code == 409

    status_res = deletion_client.post(
        f"/api/v1/admin/users/{customer.id}/status",
        headers=admin_headers,
        json={"is_active": True},
    )
    assert status_res.status_code == 409


def test_last_active_admin_cannot_be_deleted_but_other_admin_can(deletion_db: Session) -> None:
    admin1 = _create_user(deletion_db, name="Admin 1", mobile="9000000040", role="admin")
    deletion_db.commit()

    with pytest.raises(HTTPException) as exc_info:
        account_deletion_service.delete_or_anonymize_user(
            deletion_db, user_id=admin1.id, actor_id=admin1.id
        )
    assert exc_info.value.status_code == 400
    assert "last active admin" in exc_info.value.detail.lower()

    # Add second active admin -> now admin1 can be deleted
    admin2 = _create_user(deletion_db, name="Admin 2", mobile="9000000041", role="admin")
    deletion_db.commit()

    res = account_deletion_service.delete_or_anonymize_user(
        deletion_db, user_id=admin1.id, actor_id=admin2.id
    )
    assert res.action == "deleted"
    assert deletion_db.get(User, admin1.id) is None
    assert deletion_db.get(User, admin2.id) is not None


# ---------------------------------------------------------------------------
# 5. Security, authorization, and idempotency
# ---------------------------------------------------------------------------


def test_customer_delete_endpoint_security_and_idempotency(
    deletion_db: Session,
    deletion_client: TestClient,
) -> None:
    # Unauthenticated -> 401
    unauth_res = deletion_client.delete("/api/v1/customer/account")
    assert unauth_res.status_code == 401

    # Non-customer roles -> 403
    for idx, role in enumerate(("partner", "staff", "admin")):
        u = _create_user(deletion_db, name=f"User {role}", mobile=f"900000005{idx}", role=role)
        deletion_db.commit()
        res = deletion_client.delete("/api/v1/customer/account", headers=_make_auth_header(u))
        assert res.status_code == 403

    # Idempotency on service layer
    cust = _create_user(deletion_db, name="Idem Cust", mobile="9000000059", role="customer")
    partner = _create_user(deletion_db, name="Idem Partner", mobile="9000000060", role="partner")
    deletion_db.add(
        PointTransfer(
            sender_id=cust.id,
            recipient_id=partner.id,
            amount=5,
            idempotency_key="idem-repeat",
        )
    )
    deletion_db.commit()

    first = account_deletion_service.delete_or_anonymize_user(
        deletion_db, user_id=cust.id, actor_id=cust.id
    )
    assert first.action == "anonymized"
    first_deleted_at = deletion_db.get(User, cust.id).deleted_at

    second = account_deletion_service.delete_or_anonymize_user(
        deletion_db, user_id=cust.id, actor_id=cust.id
    )
    assert second.action == "anonymized"
    assert deletion_db.get(User, cust.id).deleted_at == first_deleted_at


# ---------------------------------------------------------------------------
# 6. Rollback & PostgreSQL row-lock verification
# ---------------------------------------------------------------------------


def test_rollback_on_midway_failure_leaves_no_partial_changes(
    deletion_db: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    staff = _create_user(deletion_db, name="Rollback Staff", mobile="9000000070", role="staff")
    partner = _create_user(deletion_db, name="Rollback Partner", mobile="9000000071", role="partner")
    deletion_db.add(StaffProfile(user_id=staff.id, staff_id="STF-RB-1"))
    deletion_db.add(PartnerProfile(user_id=partner.id, business_name="RB Biz", business_address="Addr"))
    deletion_db.flush()
    asgn = StaffPartnerAssignment(staff_id=staff.id, partner_id=partner.id, is_active=True)
    deletion_db.add(asgn)
    deletion_db.commit()

    def fail_commit():
        raise RuntimeError("Simulated DB failure before commit")

    monkeypatch.setattr(deletion_db, "commit", fail_commit)

    with pytest.raises(RuntimeError, match="Simulated DB failure"):
        account_deletion_service.delete_or_anonymize_user(
            deletion_db, user_id=staff.id, actor_id=staff.id
        )

    deletion_db.expire_all()
    reloaded_staff = deletion_db.get(User, staff.id)
    reloaded_asgn = deletion_db.get(StaffPartnerAssignment, asgn.id)
    assert reloaded_staff is not None
    assert reloaded_staff.is_active is True
    assert reloaded_staff.is_anonymized is False
    assert reloaded_staff.mobile == "9000000070"
    assert reloaded_asgn is not None
    assert reloaded_asgn.is_active is True
    assert reloaded_asgn.deactivated_at is None


def test_postgresql_for_update_locking_emitted(
    deletion_db: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sqlalchemy.dialects import postgresql

    admin1 = _create_user(deletion_db, name="PG Admin 1", mobile="9000000080", role="admin")
    admin2 = _create_user(deletion_db, name="PG Admin 2", mobile="9000000081", role="admin")
    deletion_db.commit()

    compiled_sql: list[str] = []
    orig_scalar = deletion_db.scalar
    orig_scalars = deletion_db.scalars

    def spy_scalar(statement, *args, **kwargs):
        compiled_sql.append(str(statement.compile(dialect=postgresql.dialect())))
        return orig_scalar(statement, *args, **kwargs)

    def spy_scalars(statement, *args, **kwargs):
        compiled_sql.append(str(statement.compile(dialect=postgresql.dialect())))
        return orig_scalars(statement, *args, **kwargs)

    monkeypatch.setattr(account_deletion_service, "is_postgres", lambda db: True)
    monkeypatch.setattr(deletion_db, "scalar", spy_scalar)
    monkeypatch.setattr(deletion_db, "scalars", spy_scalars)

    res = account_deletion_service.delete_or_anonymize_user(
        deletion_db, user_id=admin1.id, actor_id=admin2.id
    )
    assert res.action == "deleted"
    assert any("FOR UPDATE" in sql.upper() for sql in compiled_sql)


def test_live_postgresql_concurrent_deletion_if_configured() -> None:
    pg_url = os.getenv("POSTGRES_TEST_URL")
    if not pg_url:
        pytest.skip("POSTGRES_TEST_URL environment variable is not set; skipping live PostgreSQL concurrency test.")

    pg_engine = create_engine(pg_url)
    Base.metadata.create_all(bind=pg_engine)
    try:
        with Session(pg_engine) as session:
            admin1 = _create_user(session, name="LivePG A1", mobile="9999000001", role="admin")
            admin2 = _create_user(session, name="LivePG A2", mobile="9999000002", role="admin")
            session.commit()
            a1_id, a2_id = admin1.id, admin2.id

        def delete_target(target_id: int, actor_id: int) -> str:
            with Session(pg_engine) as s:
                try:
                    res = account_deletion_service.delete_or_anonymize_user(
                        s, user_id=target_id, actor_id=actor_id
                    )
                    return res.action
                except HTTPException as exc:
                    return f"http_{exc.status_code}"

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(delete_target, a1_id, a2_id)
            f2 = pool.submit(delete_target, a2_id, a1_id)
            outcomes = sorted([f1.result(), f2.result()])

        assert outcomes == ["deleted", "http_400"]
    finally:
        pg_engine.dispose()
