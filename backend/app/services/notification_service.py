from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import func, inspect as sa_inspect, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Notification, Order, OrderItem, PartnerProfile, StaffPartnerAssignment, User

logger = logging.getLogger(__name__)


def _build_notification_body(
    order_number: str,
    partner_name: str,
    item_count: int,
    final_total: Any,
) -> str:
    """Format the in-app notification body with the Indian Rupee symbol."""
    return (
        f"Order: {order_number}\n"
        f"Partner: {partner_name}\n"
        f"Items: {item_count} | Total: ₹{final_total or '0.00'}"
    )


def _get_recipient_ids(notif_db: Session, partner_id: int) -> set[int]:
    """Return user IDs of active assigned staff for the partner and all active admins."""
    assigned_staff_ids = notif_db.scalars(
        select(StaffPartnerAssignment.staff_id)
        .join(User, User.id == StaffPartnerAssignment.staff_id)
        .where(
            StaffPartnerAssignment.partner_id == partner_id,
            StaffPartnerAssignment.is_active.is_(True),
            User.is_active.is_(True),
        )
    ).all()

    admin_ids = notif_db.scalars(
        select(User.id).where(
            User.role == "admin",
            User.is_active.is_(True),
        )
    ).all()

    return set(assigned_staff_ids) | set(admin_ids)


def _insert_notifications_conflict_safe(
    notif_db: Session,
    rows: list[dict[str, Any]],
) -> list[Notification]:
    """Insert notifications idempotently, ignoring (user_id, order_id) conflicts."""
    if not rows:
        return []

    dialect_name = notif_db.get_bind().dialect.name
    if dialect_name == "postgresql":
        stmt = (
            pg_insert(Notification)
            .values(rows)
            .on_conflict_do_nothing(constraint="uq_notifications_user_order")
            .returning(Notification)
        )
        return list(notif_db.scalars(stmt).all())

    if dialect_name == "sqlite":
        stmt = (
            sqlite_insert(Notification)
            .values(rows)
            .on_conflict_do_nothing(index_elements=["user_id", "order_id"])
            .returning(Notification)
        )
        return list(notif_db.scalars(stmt).all())

    # Fallback for other dialects: insert row-by-row inside savepoints so a
    # unique-constraint conflict never aborts the surrounding transaction.
    created: list[Notification] = []
    for row in rows:
        try:
            with notif_db.begin_nested():
                notification = Notification(**row)
                notif_db.add(notification)
                notif_db.flush()
                created.append(notification)
        except IntegrityError:
            continue
    return created


def create_order_notifications(db: Session, order: Order) -> list[Notification]:
    """Create in-app notifications for assigned Staff members and Admin users

    when a new order is received.
    - Assigned Staff: Active staff users with an active assignment to the order's partner (M2M).
    - Admins: All active admin users.
    - Idempotent & concurrency-safe: ignores duplicate (user_id, order_id) inserts.
    - Transaction-isolated: runs in a dedicated short-lived session so failures
      never commit or roll back unrelated work in the caller's session.
    """
    if order is None or order.id is None:
        return []

    order_id = order.id
    order_number = order.order_number
    partner_id = order.partner_id
    final_total = order.final_total
    order_state = sa_inspect(order)
    preloaded_item_count: int | None = (
        len(order.items or []) if "items" not in order_state.unloaded else None
    )

    with Session(
        bind=db.get_bind(),
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    ) as notif_db:
        try:
            item_count = (
                preloaded_item_count
                if preloaded_item_count is not None
                else (
                    notif_db.scalar(
                        select(func.count(OrderItem.id)).where(OrderItem.order_id == order_id)
                    )
                    or 0
                )
            )
            # 1. Fetch partner business name or fallback to user name
            partner_profile = notif_db.scalar(
                select(PartnerProfile).where(PartnerProfile.user_id == partner_id)
            )
            partner_user = notif_db.get(User, partner_id)
            partner_name = (
                (partner_profile.business_name if partner_profile else None)
                or (partner_user.name if partner_user else f"Partner #{partner_id}")
            )

            # 2. Resolve active assigned staff and active admins
            recipient_ids = _get_recipient_ids(notif_db, partner_id)
            if not recipient_ids:
                return []

            title = "New Order Received"
            body = _build_notification_body(
                order_number=order_number,
                partner_name=partner_name,
                item_count=item_count,
                final_total=final_total,
            )

            rows = [
                {
                    "user_id": user_id,
                    "type": "new_order",
                    "title": title,
                    "body": body,
                    "order_id": order_id,
                    "is_read": False,
                }
                for user_id in sorted(recipient_ids)
            ]

            notifications_created = _insert_notifications_conflict_safe(notif_db, rows)
            notif_db.commit()
            return notifications_created
        except Exception as exc:
            notif_db.rollback()
            logger.warning(
                "Could not dispatch order notifications for order_id=%s order_number=%s partner_id=%s (%s): %s",
                order_id,
                order_number,
                partner_id,
                type(exc).__name__,
                exc,
            )
            return []
