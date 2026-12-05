from __future__ import annotations

import logging

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Session

from app.core.security import create_access_token, hash_password
from app.models import (
    CustomerProfile,
    Notification,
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
from app.services import notification_service
from app.services.notification_service import create_order_notifications


def _create_user(
    db: Session,
    *,
    name: str,
    mobile: str,
    role: str,
    is_active: bool = True,
) -> User:
    user = User(
        name=name,
        mobile=mobile,
        role=role,
        is_active=is_active,
        password_hash=hash_password("SecurePass123!"),
    )
    db.add(user)
    db.flush()
    return user


def _auth(user: User) -> dict[str, str]:
    token = create_access_token(subject=str(user.id), role=user.role)
    return {"Authorization": f"Bearer {token}"}


def test_order_creation_notifies_staff_and_admin(client: TestClient, db_session: Session) -> None:
    # 1. Setup Admin
    admin = _create_user(db_session, name="Admin Notif", mobile="9700000001", role="admin")

    # 2. Setup 2 Staff members
    staff1 = _create_user(db_session, name="Staff Assigned 1", mobile="9700000002", role="staff")
    db_session.add(StaffProfile(user_id=staff1.id, staff_id="STF-N-01"))
    staff2 = _create_user(db_session, name="Staff Assigned 2", mobile="9700000003", role="staff")
    db_session.add(StaffProfile(user_id=staff2.id, staff_id="STF-N-02"))
    staff_unrelated = _create_user(db_session, name="Staff Other", mobile="9700000004", role="staff")
    db_session.add(StaffProfile(user_id=staff_unrelated.id, staff_id="STF-N-03"))

    # 3. Setup Partner
    partner = _create_user(db_session, name="Partner Buyer", mobile="9700000005", role="partner")
    db_session.add(PartnerProfile(user_id=partner.id, business_name="Buyer Enterprise", business_address="Delhi"))
    db_session.commit()

    # 4. Assign staff1 and staff2 to partner (M2M)
    db_session.add_all([
        StaffPartnerAssignment(staff_id=staff1.id, partner_id=partner.id, is_active=True),
        StaffPartnerAssignment(staff_id=staff2.id, partner_id=partner.id, is_active=True),
    ])
    db_session.commit()

    # 5. Create an order
    order = Order(
        order_number="ORD-TEST-NOTIF-01",
        partner_id=partner.id,
        status="pending_approval",
        final_total=5000.00,
    )
    db_session.add(order)
    db_session.commit()
    db_session.refresh(order)

    # 6. Trigger notifications
    created = create_order_notifications(db_session, order)
    assert len(created) == 3  # staff1, staff2, and admin

    # 7. Check staff 1 notifications
    res1 = client.get("/api/v1/notifications", headers=_auth(staff1))
    assert res1.status_code == 200
    data1 = res1.json()
    assert data1["unread_count"] == 1
    assert len(data1["notifications"]) == 1
    assert data1["notifications"][0]["order_number"] == "ORD-TEST-NOTIF-01"
    assert "Buyer Enterprise" in data1["notifications"][0]["body"] or "Buyer Enterprise" in (data1["notifications"][0]["partner_name"] or "")

    # 8. Check staff 2 notifications
    res2 = client.get("/api/v1/notifications", headers=_auth(staff2))
    assert res2.status_code == 200
    assert res2.json()["unread_count"] == 1

    # 9. Check admin notifications
    res_admin = client.get("/api/v1/notifications", headers=_auth(admin))
    assert res_admin.status_code == 200
    assert res_admin.json()["unread_count"] >= 1

    # 10. Check unrelated staff receives NO notification
    res_other = client.get("/api/v1/notifications", headers=_auth(staff_unrelated))
    assert res_other.status_code == 200
    assert res_other.json()["unread_count"] == 0

    # 11. Deduplication check: calling create_order_notifications again does NOT create duplicates
    created_again = create_order_notifications(db_session, order)
    assert len(created_again) == 0


def test_mark_notification_as_read(client: TestClient, db_session: Session) -> None:
    staff = _create_user(db_session, name="Staff Reader", mobile="9700000011", role="staff")
    db_session.add(StaffProfile(user_id=staff.id, staff_id="STF-N-11"))
    db_session.commit()

    notif = Notification(
        user_id=staff.id,
        type="new_order",
        title="New Order Received",
        body="Order ORD-99999",
        is_read=False,
    )
    db_session.add(notif)
    db_session.commit()
    db_session.refresh(notif)

    headers = _auth(staff)

    # Mark as read
    read_res = client.post(f"/api/v1/notifications/{notif.id}/read", headers=headers)
    assert read_res.status_code == 200
    assert read_res.json()["is_read"] is True

    # Unread count now 0
    list_res = client.get("/api/v1/notifications", headers=headers)
    assert list_res.json()["unread_count"] == 0


def test_customer_and_partner_cannot_access_notifications(client: TestClient, db_session: Session) -> None:
    customer = _create_user(db_session, name="Cust", mobile="9700000021", role="customer")
    partner = _create_user(db_session, name="Part", mobile="9700000022", role="partner")
    db_session.commit()

    # Customer forbidden
    c_res = client.get("/api/v1/notifications", headers=_auth(customer))
    assert c_res.status_code == 403

    # Partner forbidden
    p_res = client.get("/api/v1/notifications", headers=_auth(partner))
    assert p_res.status_code == 403


def test_notification_body_uses_rupee_symbol(db_session: Session) -> None:
    admin = _create_user(db_session, name="Admin Rupee", mobile="9700000031", role="admin")
    partner = _create_user(db_session, name="Partner Rupee", mobile="9700000032", role="partner")
    db_session.add(PartnerProfile(user_id=partner.id, business_name="Rupee Traders", business_address="Mumbai"))
    db_session.commit()

    order = Order(
        order_number="ORD-TEST-RUPEE-01",
        partner_id=partner.id,
        status="pending_approval",
        final_total=1250.50,
    )
    db_session.add(order)
    db_session.commit()
    db_session.refresh(order)

    created = create_order_notifications(db_session, order)
    assert len(created) == 1
    assert created[0].user_id == admin.id
    assert "\u20b9" in created[0].body
    assert "Total: ₹1250.5" in created[0].body
    assert "â‚¹" not in created[0].body


def test_recipient_filtering_excludes_inactive_staff_and_inactive_admin(db_session: Session) -> None:
    active_admin = _create_user(db_session, name="Active Admin", mobile="9700000041", role="admin", is_active=True)
    inactive_admin = _create_user(db_session, name="Inactive Admin", mobile="9700000042", role="admin", is_active=False)

    active_assigned_staff = _create_user(db_session, name="Active Staff", mobile="9700000043", role="staff", is_active=True)
    db_session.add(StaffProfile(user_id=active_assigned_staff.id, staff_id="STF-N-43"))

    inactive_assigned_staff = _create_user(db_session, name="Inactive Staff", mobile="9700000044", role="staff", is_active=False)
    db_session.add(StaffProfile(user_id=inactive_assigned_staff.id, staff_id="STF-N-44"))

    inactive_assignment_staff = _create_user(db_session, name="Inactive Assign Staff", mobile="9700000045", role="staff", is_active=True)
    db_session.add(StaffProfile(user_id=inactive_assignment_staff.id, staff_id="STF-N-45"))

    unassigned_staff = _create_user(db_session, name="Unassigned Staff", mobile="9700000046", role="staff", is_active=True)
    db_session.add(StaffProfile(user_id=unassigned_staff.id, staff_id="STF-N-46"))

    partner = _create_user(db_session, name="Partner Filter", mobile="9700000047", role="partner", is_active=True)
    db_session.add(PartnerProfile(user_id=partner.id, business_name="Filter Corp", business_address="Pune"))
    db_session.commit()

    db_session.add_all([
        StaffPartnerAssignment(staff_id=active_assigned_staff.id, partner_id=partner.id, is_active=True),
        StaffPartnerAssignment(staff_id=inactive_assigned_staff.id, partner_id=partner.id, is_active=True),
        StaffPartnerAssignment(staff_id=inactive_assignment_staff.id, partner_id=partner.id, is_active=False),
    ])
    db_session.commit()

    order = Order(
        order_number="ORD-TEST-FILTER-01",
        partner_id=partner.id,
        status="pending_approval",
        final_total=900.00,
    )
    db_session.add(order)
    db_session.commit()
    db_session.refresh(order)

    created = create_order_notifications(db_session, order)
    notified_ids = {n.user_id for n in created}

    assert notified_ids == {active_admin.id, active_assigned_staff.id}
    assert inactive_admin.id not in notified_ids
    assert inactive_assigned_staff.id not in notified_ids
    assert inactive_assignment_staff.id not in notified_ids
    assert unassigned_staff.id not in notified_ids


def test_conflict_safe_idempotent_insertion_and_postgresql_sql(db_session: Session) -> None:
    admin1 = _create_user(db_session, name="Admin One", mobile="9700000051", role="admin")
    admin2 = _create_user(db_session, name="Admin Two", mobile="9700000052", role="admin")
    partner = _create_user(db_session, name="Partner Idemp", mobile="9700000053", role="partner")
    db_session.add(PartnerProfile(user_id=partner.id, business_name="Idemp Co", business_address="Jaipur"))
    db_session.commit()

    order = Order(
        order_number="ORD-TEST-IDEMP-01",
        partner_id=partner.id,
        status="pending_approval",
        final_total=2500.00,
    )
    db_session.add(order)
    db_session.commit()
    db_session.refresh(order)

    # Simulate a concurrent writer already inserting admin1's notification
    db_session.add(
        Notification(
            user_id=admin1.id,
            type="new_order",
            title="New Order Received",
            body="Existing",
            order_id=order.id,
            is_read=False,
        )
    )
    db_session.commit()

    # Conflict-safe insert should skip admin1 without error and still insert admin2
    created = create_order_notifications(db_session, order)
    assert [n.user_id for n in created] == [admin2.id]

    # Repeated call creates no duplicates
    created_again = create_order_notifications(db_session, order)
    assert created_again == []

    all_rows = db_session.scalars(
        select(Notification).where(Notification.order_id == order.id)
    ).all()
    assert len(all_rows) == 2
    assert {r.user_id for r in all_rows} == {admin1.id, admin2.id}

    # Verify PostgreSQL ON CONFLICT DO NOTHING compiles with the named unique constraint
    pg_stmt = (
        postgresql.insert(Notification)
        .values(
            [
                {
                    "user_id": admin1.id,
                    "type": "new_order",
                    "title": "New Order Received",
                    "body": "Body",
                    "order_id": order.id,
                    "is_read": False,
                }
            ]
        )
        .on_conflict_do_nothing(constraint="uq_notifications_user_order")
        .returning(Notification)
    )
    compiled_sql = str(pg_stmt.compile(dialect=postgresql.dialect()))
    assert "ON CONFLICT ON CONSTRAINT uq_notifications_user_order DO NOTHING" in compiled_sql


def test_notification_failure_does_not_rollback_order_or_caller_session(
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    _create_user(db_session, name="Admin Fail", mobile="9700000061", role="admin")
    partner = _create_user(db_session, name="Partner Fail", mobile="9700000062", role="partner")
    db_session.add(PartnerProfile(user_id=partner.id, business_name="FailSafe Ltd", business_address="Surat"))
    db_session.commit()

    order = Order(
        order_number="ORD-TEST-FAIL-01",
        partner_id=partner.id,
        status="pending_approval",
        final_total=750.00,
    )
    db_session.add(order)
    db_session.commit()
    db_session.refresh(order)
    db_session.refresh(partner)

    # Stage an unrelated uncommitted change on the caller's session
    partner.name = "Pending Uncommitted Rename"

    def _boom(*args, **kwargs):
        raise RuntimeError("simulated notification insert failure")

    monkeypatch.setattr(notification_service, "_insert_notifications_conflict_safe", _boom)

    with caplog.at_level(logging.WARNING):
        created = create_order_notifications(db_session, order)

    assert created == []
    assert "ORD-TEST-FAIL-01" in caplog.text

    # Unrelated pending change in caller's session was neither committed nor rolled back
    assert partner.name == "Pending Uncommitted Rename"
    with Session(bind=db_session.get_bind()) as check_db:
        persisted_partner = check_db.get(User, partner.id)
        assert persisted_partner is not None
        assert persisted_partner.name == "Partner Fail"

    # Order remains committed in the database
    db_session.rollback()
    persisted_order = db_session.scalar(
        select(Order).where(Order.order_number == "ORD-TEST-FAIL-01")
    )
    assert persisted_order is not None
    assert persisted_order.id == order.id


def test_notification_success_does_not_commit_unrelated_pending_changes(db_session: Session) -> None:
    _create_user(db_session, name="Admin Iso", mobile="9700000071", role="admin")
    partner = _create_user(db_session, name="Partner Iso", mobile="9700000072", role="partner")
    db_session.add(PartnerProfile(user_id=partner.id, business_name="Iso Co", business_address="Kochi"))
    db_session.commit()

    order = Order(
        order_number="ORD-TEST-ISO-01",
        partner_id=partner.id,
        status="pending_approval",
        final_total=300.00,
    )
    db_session.add(order)
    db_session.commit()
    db_session.refresh(order)
    db_session.refresh(partner)

    # Stage an unrelated uncommitted change on caller's session
    partner.name = "Should Stay Uncommitted"

    created = create_order_notifications(db_session, order)
    assert len(created) == 1

    # Caller's pending change must remain uncommitted (invisible to a separate session, reverted on rollback)
    assert partner.name == "Should Stay Uncommitted"
    with Session(bind=db_session.get_bind()) as check_db:
        persisted_partner = check_db.get(User, partner.id)
        assert persisted_partner is not None
        assert persisted_partner.name == "Partner Iso"

    db_session.rollback()
    refreshed_partner = db_session.get(User, partner.id)
    assert refreshed_partner is not None
    assert refreshed_partner.name == "Partner Iso"
