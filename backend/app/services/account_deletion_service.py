from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Literal

from fastapi import HTTPException, status
from sqlalchemy import delete, func, inspect as sa_inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.models import (
    AccountDeletionChallenge,
    Notification,
    Order,
    OrderStatusHistory,
    OtpVerification,
    PaymentStatusHistory,
    PointTransaction,
    PointTransfer,
    PointsRule,
    QrBatch,
    QrCode,
    StaffPartnerAssignment,
    StaffPaymentRecord,
    StockRequest,
    StockRequestStatusHistory,
    User,
)


@dataclass(frozen=True)
class AccountDeletionResult:
    """Outcome of a user account deletion or anonymization operation."""

    user_id: int
    action: Literal["deleted", "anonymized"]
    message: str


def is_postgres(db: Session) -> bool:
    """Return True when the active SQLAlchemy session is backed by PostgreSQL."""
    return db.get_bind().dialect.name == "postgresql"


def user_has_historical_references(db: Session, user_id: int) -> bool:
    """Return True if any of the 12 historical/audit tables reference user_id."""
    checks = (
        select(Order.id).where(
            (Order.partner_id == user_id)
            | (Order.approved_by == user_id)
            | (Order.assigned_staff_id == user_id)
            | (Order.created_by_user_id == user_id)
        ),
        select(OrderStatusHistory.id).where(OrderStatusHistory.changed_by == user_id),
        select(StockRequest.id).where(
            (StockRequest.partner_id == user_id) | (StockRequest.reviewed_by == user_id)
        ),
        select(StockRequestStatusHistory.id).where(
            StockRequestStatusHistory.changed_by == user_id
        ),
        select(StaffPartnerAssignment.id).where(
            (StaffPartnerAssignment.staff_id == user_id)
            | (StaffPartnerAssignment.partner_id == user_id)
            | (StaffPartnerAssignment.deactivated_by == user_id)
        ),
        select(StaffPaymentRecord.id).where(
            (StaffPaymentRecord.staff_id == user_id)
            | (StaffPaymentRecord.partner_id == user_id)
            | (StaffPaymentRecord.recorded_by == user_id)
        ),
        select(PaymentStatusHistory.id).where(PaymentStatusHistory.changed_by == user_id),
        select(QrBatch.id).where(
            (QrBatch.target_user_id == user_id) | (QrBatch.created_by == user_id)
        ),
        select(QrCode.id).where(
            (QrCode.target_user_id == user_id) | (QrCode.redeemed_by == user_id)
        ),
        select(PointTransaction.id).where(PointTransaction.user_id == user_id),
        select(PointTransfer.id).where(
            (PointTransfer.sender_id == user_id) | (PointTransfer.recipient_id == user_id)
        ),
        select(PointsRule.id).where(
            (PointsRule.created_by == user_id) | (PointsRule.updated_by == user_id)
        ),
    )
    return any(db.scalar(stmt.limit(1)) is not None for stmt in checks)


def ensure_not_last_active_admin(
    db: Session,
    target_user: User,
    *,
    detail: str = "Cannot delete the last active admin account",
) -> None:
    """Lock active admin rows on PostgreSQL and reject if target is the last active admin."""
    if target_user.role != "admin" or not target_user.is_active:
        return

    if is_postgres(db):
        active_admin_ids = db.scalars(
            select(User.id)
            .where(User.role == "admin", User.is_active.is_(True))
            .order_by(User.id)
            .with_for_update()
        ).all()
        active_admin_count = len(active_admin_ids)
    else:
        active_admin_count = (
            db.scalar(
                select(func.count())
                .select_from(User)
                .where(User.role == "admin", User.is_active.is_(True))
            )
            or 0
        )

    if active_admin_count <= 1:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=detail,
        )


def close_active_assignments_for_user(
    db: Session,
    *,
    user_id: int,
    role: str,
    actor_id: int | None,
    now_utc: datetime,
) -> None:
    """Close all active StaffPartnerAssignment records for a Staff or Partner user."""
    if role == "staff":
        condition = StaffPartnerAssignment.staff_id == user_id
    elif role == "partner":
        condition = StaffPartnerAssignment.partner_id == user_id
    else:
        return

    active_assignments = db.scalars(
        select(StaffPartnerAssignment).where(
            condition,
            StaffPartnerAssignment.is_active.is_(True),
        )
    ).all()
    for assignment in active_assignments:
        assignment.is_active = False
        assignment.deactivated_at = now_utc
        assignment.deactivated_by = actor_id


def _delete_otp_records(db: Session, mobile: str) -> None:
    """Delete OTP verification records for the given mobile if table exists."""
    if sa_inspect(db.connection()).has_table(OtpVerification.__tablename__):
        db.execute(delete(OtpVerification).where(OtpVerification.mobile == mobile))


def hard_delete_user_and_dependents(
    db: Session,
    target_user: User,
    *,
    original_mobile: str,
) -> None:
    """Hard-delete a user without historical references and clean up dependent rows."""
    _delete_otp_records(db, original_mobile)
    if sa_inspect(db.connection()).has_table(Notification.__tablename__):
        db.execute(delete(Notification).where(Notification.user_id == target_user.id))
    if sa_inspect(db.connection()).has_table(AccountDeletionChallenge.__tablename__):
        db.execute(
            delete(AccountDeletionChallenge).where(
                AccountDeletionChallenge.user_id == target_user.id
            )
        )

    if target_user.customer_profile is not None:
        db.delete(target_user.customer_profile)
    if target_user.partner_profile is not None:
        db.delete(target_user.partner_profile)
    if target_user.staff_profile is not None:
        db.delete(target_user.staff_profile)

    db.delete(target_user)


def _load_locked_user(db: Session, user_id: int) -> User | None:
    """Load target user with profiles, acquiring FOR UPDATE on PostgreSQL."""
    stmt = (
        select(User)
        .options(
            selectinload(User.customer_profile),
            selectinload(User.partner_profile),
            selectinload(User.staff_profile),
        )
        .where(User.id == user_id)
        .execution_options(populate_existing=True)
    )
    if is_postgres(db):
        stmt = stmt.with_for_update()
    return db.scalar(stmt)


def delete_or_anonymize_user(
    db: Session,
    *,
    user_id: int,
    actor_id: int | None = None,
    commit: bool = True,
) -> AccountDeletionResult:
    """Atomically hard-delete or anonymize a user account.

    - Acquires row locks in deterministic order (active admins first if applicable,
      then the target user row).
    - Idempotent: if the user is already anonymized, returns without modifying records.
    - Hard-deletes when none of the 12 historical tables reference the user.
    - Anonymizes User (and redacts/retains StaffProfile/PartnerProfile, deletes
      CustomerProfile, closes active StaffPartnerAssignments, removes OTPs) when
      historical references exist.
    """
    try:
        preliminary = db.get(User, user_id)
        if preliminary is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="User not found",
            )

        # Lock active admins in deterministic User.id order before locking target
        # when the target is an active admin, preventing concurrent last-admin deletion.
        if preliminary.role == "admin" and preliminary.is_active:
            ensure_not_last_active_admin(db, preliminary)

        target_user = _load_locked_user(db, user_id)
        if target_user is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="User not found",
            )

        # Re-check last active admin under lock in case role/status changed concurrently.
        if target_user.role == "admin" and target_user.is_active:
            ensure_not_last_active_admin(db, target_user)

        # Idempotency guard under row lock.
        if target_user.is_anonymized:
            return AccountDeletionResult(
                user_id=target_user.id,
                action="anonymized",
                message="Account has already been deleted and anonymized.",
            )

        original_mobile = target_user.mobile
        has_history = user_has_historical_references(db, target_user.id)

        if not has_history:
            hard_delete_user_and_dependents(
                db,
                target_user,
                original_mobile=original_mobile,
            )
            if commit:
                db.commit()
            else:
                db.flush()
            return AccountDeletionResult(
                user_id=user_id,
                action="deleted",
                message="Account deleted successfully.",
            )

        now_utc = datetime.now(timezone.utc)
        deactivator_id = actor_id if actor_id is not None else target_user.id

        close_active_assignments_for_user(
            db,
            user_id=target_user.id,
            role=target_user.role,
            actor_id=deactivator_id,
            now_utc=now_utc,
        )

        target_user.name = f"Deleted User #{target_user.id}"
        target_user.mobile = f"del_{target_user.id}"
        target_user.password_hash = "!DELETED"
        target_user.is_active = False
        target_user.session_token = "REVOKED"
        target_user.deleted_at = now_utc
        target_user.is_anonymized = True

        if target_user.customer_profile is not None:
            db.delete(target_user.customer_profile)

        if target_user.partner_profile is not None:
            target_user.partner_profile.business_name = f"Deleted Partner #{target_user.id}"
            target_user.partner_profile.business_address = "Deleted"
            target_user.partner_profile.partner_code = None

        if target_user.staff_profile is not None:
            target_user.staff_profile.staff_id = f"del_{target_user.id}"

        _delete_otp_records(db, original_mobile)
        if sa_inspect(db.connection()).has_table(AccountDeletionChallenge.__tablename__):
            db.execute(
                delete(AccountDeletionChallenge).where(
                    AccountDeletionChallenge.user_id == target_user.id,
                    AccountDeletionChallenge.used_at.is_(None),
                )
            )

        if commit:
            db.commit()
        else:
            db.flush()
        return AccountDeletionResult(
            user_id=user_id,
            action="anonymized",
            message="Account has associated historical records and has been anonymized.",
        )
    except HTTPException:
        db.rollback()
        raise
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot delete account due to database constraint violation",
        ) from exc
    except Exception:
        db.rollback()
        raise
