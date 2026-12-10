from __future__ import annotations

from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool, StaticPool

from app.core.security import (
    create_access_token,
    create_deletion_token,
    generate_session_token,
    hash_password,
)
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.models import (
    AccountDeletionAudit,
    AccountDeletionChallenge,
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
    PublicRateLimit,
    QrBatch,
    QrCode,
    StaffPartnerAssignment,
    StaffProfile,
    User,
)


@pytest.fixture
def pub_engine():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    yield engine
    engine.dispose()


@pytest.fixture
def pub_db(pub_engine) -> Generator[Session, None, None]:
    with Session(pub_engine) as session:
        yield session


@pytest.fixture
def pub_client(pub_engine) -> Generator[TestClient, None, None]:
    def override_get_db() -> Generator[Session, None, None]:
        with Session(pub_engine) as session:
            yield session

    previous_overrides = app.dependency_overrides.copy()
    app.dependency_overrides[get_db] = override_get_db

    with TestClient(app) as test_client:
        yield test_client

    app.dependency_overrides.clear()
    app.dependency_overrides.update(previous_overrides)


@pytest.fixture
def concurrent_pub_engine(tmp_path):
    db_file = tmp_path / "concurrent_public_deletion.db"
    engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False, "timeout": 30},
        poolclass=NullPool,
    )

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragmas(dbapi_conn, _conn_record) -> None:
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(bind=engine)
    yield engine
    engine.dispose()


@pytest.fixture
def concurrent_pub_client(concurrent_pub_engine) -> Generator[TestClient, None, None]:
    def override_get_db() -> Generator[Session, None, None]:
        with Session(concurrent_pub_engine) as session:
            yield session

    previous_overrides = app.dependency_overrides.copy()
    app.dependency_overrides[get_db] = override_get_db

    with TestClient(app) as test_client:
        yield test_client

    app.dependency_overrides.clear()
    app.dependency_overrides.update(previous_overrides)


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


def _make_auth_header(user: User) -> dict[str, str]:
    token = create_access_token(
        subject=str(user.id),
        role=user.role,
        mobile=user.mobile,
        session_id=user.session_token,
    )
    return {"Authorization": f"Bearer {token}"}


def test_static_account_deletion_page_served_with_security_headers(
    pub_client: TestClient,
) -> None:
    res = pub_client.get("/account-deletion")
    assert res.status_code == 200
    assert "text/html" in res.headers["content-type"]
    assert "no-store" in res.headers["cache-control"]
    assert res.headers["x-frame-options"] == "DENY"
    assert res.headers["x-content-type-options"] == "nosniff"
    assert res.headers["referrer-policy"] == "no-referrer"
    csp = res.headers["content-security-policy"]
    assert "script-src 'self'" in csp
    assert "style-src 'self'" in csp
    assert "unsafe-inline" not in csp
    assert "ScoreOne Account Deletion" in res.text
    assert "sites.google.com/view/scoreone-privacypolicy" in res.text
    assert "/static/account_deletion.css" in res.text
    assert "/static/account_deletion.js" in res.text

    css_res = pub_client.get("/static/account_deletion.css")
    assert css_res.status_code == 200
    assert "text/css" in css_res.headers["content-type"]
    assert css_res.headers["x-content-type-options"] == "nosniff"
    assert "no-store" in css_res.headers["cache-control"]

    js_res = pub_client.get("/static/account_deletion.js")
    assert js_res.status_code == 200
    assert "javascript" in js_res.headers["content-type"]
    assert js_res.headers["x-content-type-options"] == "nosniff"
    assert "no-store" in js_res.headers["cache-control"]
    assert "localStorage" not in js_res.text
    assert "sessionStorage" not in js_res.text


def test_authorize_valid_customer_preserves_existing_mobile_session(
    pub_db: Session, pub_client: TestClient
) -> None:
    customer = _create_user(
        pub_db, name="Alice", mobile="9100000001", role="customer"
    )
    pub_db.add(CustomerProfile(user_id=customer.id, state="KA", city="BLR"))
    pub_db.commit()

    original_session = customer.session_token
    mobile_headers = _make_auth_header(customer)

    res = pub_client.post(
        "/api/v1/public/account-deletion/authorize",
        json={"mobile": " 9100000001 ", "password": "Secret123!"},
        headers={"X-Forwarded-For": "203.0.113.10"},
    )
    assert res.status_code == 200
    assert "no-store" in res.headers["cache-control"]
    body = res.json()
    assert body["deletion_token"]
    assert body["expires_in"] == 300

    pub_db.expire_all()
    refreshed = pub_db.get(User, customer.id)
    assert refreshed is not None
    assert refreshed.session_token == original_session

    # Existing mobile app session remains valid
    me_res = pub_client.get("/api/v1/auth/customer/me", headers=mobile_headers)
    assert me_res.status_code == 200

    # Deletion token is rejected by normal application auth
    bad_me_res = pub_client.get(
        "/api/v1/auth/customer/me",
        headers={"Authorization": f"Bearer {body['deletion_token']}"},
    )
    assert bad_me_res.status_code == 401


def test_authorize_generic_errors_prevent_account_enumeration(
    pub_db: Session, pub_client: TestClient
) -> None:
    _create_user(pub_db, name="ActiveCust", mobile="9100000002", role="customer")
    _create_user(
        pub_db,
        name="InactiveCust",
        mobile="9100000003",
        role="customer",
        is_active=False,
    )
    partner = _create_user(pub_db, name="Partner", mobile="9100000004", role="partner")
    pub_db.add(
        PartnerProfile(
            user_id=partner.id,
            business_name="P Ltd",
            business_address="Addr",
            partner_code="P001",
        )
    )
    staff = _create_user(pub_db, name="Staff", mobile="9100000005", role="staff")
    pub_db.add(StaffProfile(user_id=staff.id, staff_id="STF01"))
    _create_user(pub_db, name="Admin", mobile="9100000006", role="admin")
    pub_db.commit()

    cases = [
        ("9100000002", "WrongPass!"),  # wrong password
        ("9999999999", "Secret123!"),  # unknown mobile
        ("9100000003", "Secret123!"),  # inactive customer
        ("9100000004", "Secret123!"),  # partner role
        ("9100000005", "Secret123!"),  # staff role
        ("9100000006", "Secret123!"),  # admin role
    ]
    details = set()
    for idx, (mobile, password) in enumerate(cases):
        res = pub_client.post(
            "/api/v1/public/account-deletion/authorize",
            json={"mobile": mobile, "password": password},
            headers={"X-Forwarded-For": f"198.51.100.{idx + 1}"},
        )
        assert res.status_code == 401
        details.add(res.json()["detail"])

    assert details == {"Invalid mobile number or password"}


def test_confirm_rejects_normal_access_token_and_unacknowledged(
    pub_db: Session, pub_client: TestClient
) -> None:
    customer = _create_user(pub_db, name="Bob", mobile="9100000007", role="customer")
    pub_db.commit()

    normal_jwt = create_access_token(
        subject=str(customer.id),
        role=customer.role,
        mobile=customer.mobile,
        session_id=customer.session_token,
    )

    res_unack = pub_client.post(
        "/api/v1/public/account-deletion/confirm",
        json={"deletion_token": normal_jwt, "acknowledged": False},
        headers={"X-Forwarded-For": "203.0.113.20"},
    )
    assert res_unack.status_code == 400

    res_normal = pub_client.post(
        "/api/v1/public/account-deletion/confirm",
        json={"deletion_token": normal_jwt, "acknowledged": True},
        headers={"X-Forwarded-For": "203.0.113.21"},
    )
    assert res_normal.status_code == 401


def test_confirm_rejects_expired_reused_and_invalidated_challenges(
    pub_db: Session, pub_client: TestClient
) -> None:
    customer = _create_user(pub_db, name="Carol", mobile="9100000008", role="customer")
    pub_db.commit()

    # First authorization
    res1 = pub_client.post(
        "/api/v1/public/account-deletion/authorize",
        json={"mobile": "9100000008", "password": "Secret123!"},
        headers={"X-Forwarded-For": "203.0.113.30"},
    )
    assert res1.status_code == 200
    token1 = res1.json()["deletion_token"]

    # Second authorization invalidates the first challenge
    res2 = pub_client.post(
        "/api/v1/public/account-deletion/authorize",
        json={"mobile": "9100000008", "password": "Secret123!"},
        headers={"X-Forwarded-For": "203.0.113.31"},
    )
    assert res2.status_code == 200
    token2 = res2.json()["deletion_token"]

    # Token 1 is now invalidated
    r_inv = pub_client.post(
        "/api/v1/public/account-deletion/confirm",
        json={"deletion_token": token1, "acknowledged": True},
        headers={"X-Forwarded-For": "203.0.113.32"},
    )
    assert r_inv.status_code == 401

    # Expired token rejected
    expired_token = create_deletion_token(
        subject=str(customer.id),
        jti=generate_session_token(),
        expires_delta=timedelta(seconds=-10),
    )
    r_exp = pub_client.post(
        "/api/v1/public/account-deletion/confirm",
        json={"deletion_token": expired_token, "acknowledged": True},
        headers={"X-Forwarded-For": "203.0.113.33"},
    )
    assert r_exp.status_code == 401

    # Token 2 succeeds via Authorization header
    r_ok = pub_client.post(
        "/api/v1/public/account-deletion/confirm",
        json={"acknowledged": True},
        headers={
            "Authorization": f"Bearer {token2}",
            "X-Forwarded-For": "203.0.113.34",
        },
    )
    assert r_ok.status_code == 200
    assert r_ok.json()["action"] == "deleted"

    # Reusing Token 2 fails
    r_reuse = pub_client.post(
        "/api/v1/public/account-deletion/confirm",
        json={"deletion_token": token2, "acknowledged": True},
        headers={"X-Forwarded-For": "203.0.113.35"},
    )
    assert r_reuse.status_code == 401


def test_hard_deletion_cleans_challenges_and_creates_audit(
    pub_db: Session, pub_client: TestClient
) -> None:
    customer = _create_user(pub_db, name="CleanUser", mobile="9100000009", role="customer")
    pub_db.add(CustomerProfile(user_id=customer.id, state="MH", city="Pune"))
    pub_db.add(
        OtpVerification(
            mobile=customer.mobile,
            otp_hash="otp-hash",
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
        )
    )
    pub_db.add(Notification(user_id=customer.id, type="info", title="Hi", body="Test"))
    pub_db.commit()
    cid = customer.id

    auth_res = pub_client.post(
        "/api/v1/public/account-deletion/authorize",
        json={"mobile": "9100000009", "password": "Secret123!"},
        headers={"X-Forwarded-For": "203.0.113.40"},
    )
    token = auth_res.json()["deletion_token"]

    conf_res = pub_client.post(
        "/api/v1/public/account-deletion/confirm",
        json={"deletion_token": token, "acknowledged": True},
        headers={"X-Forwarded-For": "203.0.113.41"},
    )
    assert conf_res.status_code == 200
    assert conf_res.json()["action"] == "deleted"

    pub_db.expire_all()
    assert pub_db.get(User, cid) is None
    assert (
        pub_db.scalars(
            select(AccountDeletionChallenge).where(AccountDeletionChallenge.user_id == cid)
        ).all()
        == []
    )
    audits = pub_db.scalars(
        select(AccountDeletionAudit).where(AccountDeletionAudit.deleted_user_id == cid)
    ).all()
    assert len(audits) == 1
    assert audits[0].action == "deleted"
    assert audits[0].source == "external_web"
    assert audits[0].role == "customer"


def test_anonymization_preserves_partner_and_staff_history(
    pub_db: Session, pub_client: TestClient
) -> None:
    admin = _create_user(pub_db, name="Admin", mobile="9100000010", role="admin")
    staff = _create_user(pub_db, name="Staff", mobile="9100000011", role="staff")
    pub_db.add(StaffProfile(user_id=staff.id, staff_id="STF-HIST"))
    partner = _create_user(pub_db, name="Partner", mobile="9100000012", role="partner")
    pub_db.add(
        PartnerProfile(
            user_id=partner.id,
            business_name="Partner Co",
            business_address="Main St",
            partner_code="PRT-HIST",
        )
    )
    customer = _create_user(pub_db, name="HistCust", mobile="9100000013", role="customer")
    pub_db.add(CustomerProfile(user_id=customer.id, state="KA", city="BLR"))

    cat = ProductCategory(name="Brakes")
    pub_db.add(cat)
    pub_db.flush()
    prod = Product(
        category_id=cat.id,
        product_code="BRK-1",
        name="Brake Pad",
        vehicle_type="2-Wheeler",
        price=Decimal("100.00"),
    )
    pub_db.add(prod)
    pub_db.flush()

    pub_db.add(
        StaffPartnerAssignment(staff_id=staff.id, partner_id=partner.id, is_active=True)
    )
    order = Order(
        order_number="ORD-HIST-1",
        partner_id=partner.id,
        assigned_staff_id=staff.id,
        staff_attribution_status="assigned",
        status="approved_processing",
        final_total=Decimal("100.00"),
    )
    pub_db.add(order)
    pub_db.flush()
    pub_db.add(
        OrderItem(
            order_id=order.id,
            product_id=prod.id,
            quantity=1,
            unit_price=Decimal("100.00"),
        )
    )

    rule = PointsRule(
        rule_name="Default Rule",
        category="product_qr_scan",
        points_awarded=10,
        created_by=admin.id,
    )
    pub_db.add(rule)
    pub_db.flush()

    batch = QrBatch(
        batch_number="BATCH-HIST-1",
        qr_type="product",
        quantity=1,
        created_by=admin.id,
    )
    pub_db.add(batch)
    pub_db.flush()
    qr = QrCode(
        batch_id=batch.id,
        qr_type="product",
        token="qr-tok-1",
        code_data="data-1",
    )
    pub_db.add(qr)
    pub_db.flush()

    pub_db.add(
        PointTransaction(
            user_id=customer.id,
            qr_code_id=qr.id,
            qr_token=qr.token,
            points_rule_id=rule.id,
            points_awarded=10,
            qr_type="product",
        )
    )
    pub_db.add(
        PointTransfer(
            sender_id=customer.id,
            recipient_id=partner.id,
            amount=5,
            points_rule_id=rule.id,
            idempotency_key="tx-hist-1",
        )
    )
    pub_db.commit()
    cid = customer.id

    auth_res = pub_client.post(
        "/api/v1/public/account-deletion/authorize",
        json={"mobile": "9100000013", "password": "Secret123!"},
        headers={"X-Forwarded-For": "203.0.113.50"},
    )
    token = auth_res.json()["deletion_token"]

    conf_res = pub_client.post(
        "/api/v1/public/account-deletion/confirm",
        json={"deletion_token": token, "acknowledged": True},
        headers={"X-Forwarded-For": "203.0.113.51"},
    )
    assert conf_res.status_code == 200
    assert conf_res.json()["action"] == "anonymized"

    pub_db.expire_all()
    anon_user = pub_db.get(User, cid)
    assert anon_user is not None
    assert anon_user.is_anonymized is True
    assert anon_user.is_active is False
    assert anon_user.mobile == f"del_{cid}"
    assert anon_user.customer_profile is None

    # Partner and Staff relationships & orders remain intact
    assert pub_db.get(User, partner.id).is_active is True
    assert pub_db.get(User, staff.id).is_active is True
    assert pub_db.get(Order, order.id) is not None

    audits = pub_db.scalars(
        select(AccountDeletionAudit).where(AccountDeletionAudit.deleted_user_id == cid)
    ).all()
    assert len(audits) == 1
    assert audits[0].action == "anonymized"


def test_concurrent_confirm_allows_only_one_success(
    concurrent_pub_engine, concurrent_pub_client: TestClient
) -> None:
    with Session(concurrent_pub_engine) as s:
        customer = _create_user(s, name="Conc", mobile="9100000014", role="customer")
        s.commit()
        cid = customer.id

    auth_res = concurrent_pub_client.post(
        "/api/v1/public/account-deletion/authorize",
        json={"mobile": "9100000014", "password": "Secret123!"},
        headers={"X-Forwarded-For": "203.0.113.60"},
    )
    assert auth_res.status_code == 200
    token = auth_res.json()["deletion_token"]

    def _submit(ip_suffix: int) -> int:
        with TestClient(app) as c:
            r = c.post(
                "/api/v1/public/account-deletion/confirm",
                json={"deletion_token": token, "acknowledged": True},
                headers={"X-Forwarded-For": f"203.0.113.{61 + ip_suffix}"},
            )
            return r.status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(_submit, [0, 1]))

    assert sorted(results) == [200, 401]
    with Session(concurrent_pub_engine) as s:
        assert s.get(User, cid) is None
        audits = s.scalars(
            select(AccountDeletionAudit).where(AccountDeletionAudit.deleted_user_id == cid)
        ).all()
        assert len(audits) == 1


def test_rollback_restores_challenge_and_account_on_failure(
    pub_db: Session, pub_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    customer = _create_user(pub_db, name="Rollback", mobile="9100000015", role="customer")
    pub_db.commit()
    cid = customer.id

    auth_res = pub_client.post(
        "/api/v1/public/account-deletion/authorize",
        json={"mobile": "9100000015", "password": "Secret123!"},
        headers={"X-Forwarded-For": "203.0.113.70"},
    )
    token = auth_res.json()["deletion_token"]

    def _boom(*args, **kwargs):
        raise RuntimeError("Simulated DB failure")

    monkeypatch.setattr(
        "app.routers.public_deletion.delete_or_anonymize_user",
        _boom,
    )

    with pytest.raises(RuntimeError, match="Simulated DB failure"):
        pub_client.post(
            "/api/v1/public/account-deletion/confirm",
            json={"deletion_token": token, "acknowledged": True},
            headers={"X-Forwarded-For": "203.0.113.71"},
        )

    pub_db.expire_all()
    still_user = pub_db.get(User, cid)
    assert still_user is not None
    assert still_user.is_active is True
    challenge = pub_db.scalar(
        select(AccountDeletionChallenge).where(AccountDeletionChallenge.user_id == cid)
    )
    assert challenge is not None
    assert challenge.used_at is None


def test_rate_limiting_across_sessions_for_ip_and_mobile(
    pub_db: Session, pub_client: TestClient
) -> None:
    _create_user(pub_db, name="RLUser", mobile="9100000016", role="customer")
    pub_db.commit()

    # 10 total attempts from different IPs for the same mobile -> 11th returns 429
    for i in range(10):
        res = pub_client.post(
            "/api/v1/public/account-deletion/authorize",
            json={"mobile": "9100000016", "password": "WrongPassword"},
            headers={"X-Forwarded-For": f"192.0.2.{i + 1}"},
        )
        assert res.status_code == 401

    res_blocked = pub_client.post(
        "/api/v1/public/account-deletion/authorize",
        json={"mobile": "9100000016", "password": "Secret123!"},
        headers={"X-Forwarded-For": "192.0.2.99"},
    )
    assert res_blocked.status_code == 429

    # Verify no raw mobile number is stored in public_rate_limits
    rl_rows = pub_db.scalars(select(PublicRateLimit)).all()
    assert len(rl_rows) > 0
    for row in rl_rows:
        assert "9100000016" not in row.identifier_hash

    # IP limit: 10 requests from same IP -> 11th returns 429
    for i in range(10):
        res = pub_client.post(
            "/api/v1/public/account-deletion/authorize",
            json={"mobile": f"98000000{i:02d}", "password": "Wrong"},
            headers={"X-Forwarded-For": "198.51.100.250"},
        )
        assert res.status_code == 401

    res_ip_blocked = pub_client.post(
        "/api/v1/public/account-deletion/authorize",
        json={"mobile": "9800000099", "password": "Wrong"},
        headers={"X-Forwarded-For": "198.51.100.250"},
    )
    assert res_ip_blocked.status_code == 429


def test_successful_authorize_consumes_mobile_attempt_allowance(
    pub_db: Session, pub_client: TestClient
) -> None:
    _create_user(pub_db, name="SuccessRL", mobile="9100000017", role="customer")
    pub_db.commit()

    for i in range(10):
        res = pub_client.post(
            "/api/v1/public/account-deletion/authorize",
            json={"mobile": "9100000017", "password": "Secret123!"},
            headers={"X-Forwarded-For": f"192.0.2.{100 + i}"},
        )
        assert res.status_code == 200

    res_11 = pub_client.post(
        "/api/v1/public/account-deletion/authorize",
        json={"mobile": "9100000017", "password": "Secret123!"},
        headers={"X-Forwarded-For": "192.0.2.150"},
    )
    assert res_11.status_code == 429


def test_concurrent_authorize_attempts_respect_mobile_limit(
    concurrent_pub_engine, concurrent_pub_client: TestClient
) -> None:
    with Session(concurrent_pub_engine) as s:
        _create_user(s, name="ConcAuth", mobile="9100000018", role="customer")
        s.commit()

    def _attempt(idx: int) -> int:
        with TestClient(app) as c:
            r = c.post(
                "/api/v1/public/account-deletion/authorize",
                json={"mobile": "9100000018", "password": "WrongPassword"},
                headers={"X-Forwarded-For": f"198.51.100.{10 + idx}"},
            )
            return r.status_code

    with ThreadPoolExecutor(max_workers=4) as pool:
        statuses = list(pool.map(_attempt, range(12)))

    assert statuses.count(401) == 10
    assert statuses.count(429) == 2


def test_rate_limit_cleanup_deletes_expired_and_retains_active(
    pub_db: Session,
) -> None:
    from app.services.rate_limit_service import cleanup_expired_rate_limits

    now_utc = datetime.now(timezone.utc)
    expired = PublicRateLimit(
        scope="deletion_auth_ip",
        identifier_hash="expired_hash_1",
        window_start=now_utc - timedelta(hours=25),
        attempts=5,
    )
    active = PublicRateLimit(
        scope="deletion_auth_ip",
        identifier_hash="active_hash_1",
        window_start=now_utc - timedelta(minutes=5),
        attempts=3,
    )
    pub_db.add_all([expired, active])
    pub_db.commit()

    deleted_count = cleanup_expired_rate_limits(
        pub_db, older_than_hours=24, now_utc=now_utc
    )
    assert deleted_count == 1

    remaining = pub_db.scalars(select(PublicRateLimit)).all()
    assert len(remaining) == 1
    assert remaining[0].identifier_hash == "active_hash_1"
    assert remaining[0].attempts == 3


def test_anonymized_account_authorize_uses_dummy_hash_and_returns_generic_401(
    pub_db: Session, pub_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    anon = _create_user(
        pub_db,
        name="Deleted User #99",
        mobile="9100000019",
        role="customer",
        is_active=False,
    )
    anon.password_hash = "!DELETED"
    anon.is_anonymized = True
    anon.deleted_at = datetime.now(timezone.utc)
    pub_db.commit()

    seen_hashes: list[str] = []
    from app.core.security import verify_password as real_verify_password

    def _spy_verify(plain: str, hashed: str) -> bool:
        seen_hashes.append(hashed)
        return real_verify_password(plain, hashed)

    monkeypatch.setattr("app.routers.public_deletion.verify_password", _spy_verify)

    res = pub_client.post(
        "/api/v1/public/account-deletion/authorize",
        json={"mobile": "9100000019", "password": "Secret123!"},
        headers={"X-Forwarded-For": "203.0.113.80"},
    )
    assert res.status_code == 401
    assert res.json()["detail"] == "Invalid mobile number or password"
    assert len(seen_hashes) == 1
    assert seen_hashes[0] != "!DELETED"


def test_confirm_when_account_becomes_anonymized_between_auth_and_confirm(
    pub_db: Session, pub_client: TestClient
) -> None:
    customer = _create_user(pub_db, name="RaceAnon", mobile="9100000020", role="customer")
    pub_db.commit()
    cid = customer.id

    auth_res = pub_client.post(
        "/api/v1/public/account-deletion/authorize",
        json={"mobile": "9100000020", "password": "Secret123!"},
        headers={"X-Forwarded-For": "203.0.113.90"},
    )
    assert auth_res.status_code == 200
    token = auth_res.json()["deletion_token"]

    # Simulate account being anonymized by another flow before confirm arrives
    user_row = pub_db.get(User, cid)
    assert user_row is not None
    user_row.is_anonymized = True
    user_row.is_active = False
    user_row.password_hash = "!DELETED"
    user_row.deleted_at = datetime.now(timezone.utc)
    pub_db.commit()

    conf_res = pub_client.post(
        "/api/v1/public/account-deletion/confirm",
        json={"deletion_token": token, "acknowledged": True},
        headers={"X-Forwarded-For": "203.0.113.91"},
    )
    assert conf_res.status_code == 409
    assert "already been deleted and anonymized" in conf_res.json()["detail"]

    # Challenge was consumed and no duplicate audit record was created
    pub_db.expire_all()
    audits = pub_db.scalars(
        select(AccountDeletionAudit).where(AccountDeletionAudit.deleted_user_id == cid)
    ).all()
    assert audits == []
    challenge = pub_db.scalar(
        select(AccountDeletionChallenge).where(AccountDeletionChallenge.user_id == cid)
    )
    assert challenge is not None
    assert challenge.used_at is not None
