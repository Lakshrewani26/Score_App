from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    false,
    text,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(
            "role IN ('customer', 'partner', 'staff', 'admin')",
            name="supported_role",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    mobile: Mapped[str] = mapped_column(String(20), nullable=False, unique=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    # Single-session enforcement: each login generates a new token stored here and
    # embedded in the JWT as the "sid" claim. Requests with a mismatched sid are rejected.
    session_token: Mapped[Optional[str]] = mapped_column(
        String(64), nullable=True, index=True
    )
    deleted_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    is_anonymized: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )

    customer_profile: Mapped[Optional[CustomerProfile]] = relationship(
        back_populates="user", passive_deletes="all"
    )
    partner_profile: Mapped[Optional[PartnerProfile]] = relationship(
        back_populates="user", passive_deletes="all"
    )
    staff_profile: Mapped[Optional[StaffProfile]] = relationship(
        back_populates="user", passive_deletes="all"
    )


class CustomerProfile(Base):
    __tablename__ = "customer_profiles"

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    state: Mapped[Optional[str]] = mapped_column(String(100))
    city: Mapped[Optional[str]] = mapped_column(String(100))
    segment: Mapped[Optional[str]] = mapped_column(String(100))

    user: Mapped[User] = relationship(back_populates="customer_profile")


class Zone(Base):
    __tablename__ = "zones"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    partners: Mapped[list[PartnerProfile]] = relationship(back_populates="zone")


class PartnerProfile(Base):
    __tablename__ = "partner_profiles"
    __table_args__ = (
        CheckConstraint(
            "discount_percentage >= 0 AND discount_percentage <= 100",
            name="valid_partner_discount_percentage",
        ),
    )

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    business_name: Mapped[str] = mapped_column(String(200), nullable=False)
    business_address: Mapped[str] = mapped_column(Text, nullable=False)
    partner_code: Mapped[Optional[str]] = mapped_column(
        String(50), unique=True, nullable=True
    )
    discount_percentage: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), nullable=False, default=Decimal("0.00"), server_default="0.00"
    )
    zone_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("zones.id", ondelete="SET NULL"), nullable=True
    )

    user: Mapped[User] = relationship(back_populates="partner_profile")
    zone: Mapped[Optional[Zone]] = relationship(back_populates="partners")


class StaffProfile(Base):
    __tablename__ = "staff_profiles"

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    staff_id: Mapped[str] = mapped_column(String(50), nullable=False, unique=True)

    user: Mapped[User] = relationship(back_populates="staff_profile")


class OtpVerification(Base):
    __tablename__ = "otp_verifications"
    __table_args__ = (
        CheckConstraint("attempts >= 0", name="nonnegative_attempts"),
        Index("ix_otp_verifications_mobile", "mobile"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    mobile: Mapped[str] = mapped_column(String(20), nullable=False)
    otp_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    verified_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )


class ProductCategory(Base):
    __tablename__ = "product_categories"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False, unique=True)
    description: Mapped[Optional[str]] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )


class Product(Base):
    __tablename__ = "products"
    __table_args__ = (
        CheckConstraint(
            "vehicle_type IN ('2-Wheeler', '3-Wheeler', 'Both')",
            name="supported_vehicle_type",
        ),
        CheckConstraint("price IS NULL OR price >= 0", name="nonnegative_price"),
        CheckConstraint(
            "list_price IS NULL OR list_price >= 0",
            name="nonnegative_list_price",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    category_id: Mapped[int] = mapped_column(
        ForeignKey("product_categories.id", ondelete="RESTRICT"), nullable=False
    )
    product_code: Mapped[str] = mapped_column(String(50), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text)
    package_quantity: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    vehicle_type: Mapped[str] = mapped_column(String(20), nullable=False)
    price: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 2), nullable=True)
    list_price: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 2), nullable=True)
    image_url: Mapped[Optional[str]] = mapped_column(String(2048))
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )

    category: Mapped[ProductCategory] = relationship()


class CatalogueImportAudit(Base):
    __tablename__ = "catalogue_import_audit"
    __table_args__ = (
        Index(
            "ix_catalogue_import_audit_workbook_worksheet_row",
            "workbook_name",
            "worksheet_name",
            "excel_row_number",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    workbook_name: Mapped[str] = mapped_column(String(120), nullable=False)
    worksheet_name: Mapped[str] = mapped_column(String(120), nullable=False)
    excel_row_number: Mapped[int] = mapped_column(Integer, nullable=False)
    product_code: Mapped[str] = mapped_column(String(50), nullable=False)
    product_name: Mapped[str] = mapped_column(String(200), nullable=False)
    source_row_fingerprint: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    imported_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (
        CheckConstraint(
            "status IN "
            "('pending_approval', 'approved_processing', 'dispatched', "
            "'delivered', 'rejected', 'cancelled')",
            name="supported_status",
        ),
        CheckConstraint(
            "subtotal_before_discount IS NULL OR subtotal_before_discount >= 0",
            name="nonnegative_subtotal_before_discount",
        ),
        CheckConstraint(
            "discount_percentage IS NULL OR (discount_percentage >= 0 AND discount_percentage <= 100)",
            name="valid_order_discount_percentage",
        ),
        CheckConstraint(
            "total_discount IS NULL OR total_discount >= 0",
            name="nonnegative_total_discount",
        ),
        CheckConstraint(
            "final_total IS NULL OR final_total >= 0",
            name="nonnegative_final_total",
        ),
        CheckConstraint(
            "staff_attribution_status IN ('assigned', 'unassigned', 'historically_unattributed')",
            name="supported_staff_attribution_status",
        ),
        Index("ix_orders_partner_id", "partner_id"),
        Index("ix_orders_created_by_user_id", "created_by_user_id"),
        Index("ix_orders_assigned_staff_id", "assigned_staff_id"),
        Index("ix_orders_staff_attribution_status", "staff_attribution_status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    order_number: Mapped[str] = mapped_column(String(50), nullable=False, unique=True)
    partner_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    created_by_user_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    assigned_staff_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("staff_profiles.user_id", ondelete="RESTRICT"), nullable=True
    )
    staff_attribution_status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="historically_unattributed",
        server_default="historically_unattributed",
    )
    status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="pending_approval",
        server_default="pending_approval",
    )
    notes: Mapped[Optional[str]] = mapped_column(Text)
    subtotal_before_discount: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(12, 2), nullable=True
    )
    discount_percentage: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(5, 2), nullable=True
    )
    total_discount: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(12, 2), nullable=True
    )
    final_total: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(12, 2), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    approved_by: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT")
    )
    approved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))

    partner: Mapped[User] = relationship(foreign_keys=[partner_id])
    created_by: Mapped[Optional[User]] = relationship(foreign_keys=[created_by_user_id])
    assigned_staff: Mapped[Optional[StaffProfile]] = relationship(
        foreign_keys=[assigned_staff_id]
    )
    approver: Mapped[Optional[User]] = relationship(foreign_keys=[approved_by])
    items: Mapped[list[OrderItem]] = relationship(
        back_populates="order", passive_deletes="all"
    )
    status_history: Mapped[list[OrderStatusHistory]] = relationship(
        back_populates="order", passive_deletes="all"
    )


class OrderItem(Base):
    __tablename__ = "order_items"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="positive_quantity"),
        CheckConstraint("unit_price >= 0", name="nonnegative_unit_price"),
        CheckConstraint(
            "original_price IS NULL OR original_price >= 0",
            name="nonnegative_original_price",
        ),
        CheckConstraint(
            "discount_percentage IS NULL OR (discount_percentage >= 0 AND discount_percentage <= 100)",
            name="valid_item_discount_percentage",
        ),
        CheckConstraint(
            "discount_amount IS NULL OR discount_amount >= 0",
            name="nonnegative_discount_amount",
        ),
        CheckConstraint(
            "discounted_price IS NULL OR discounted_price >= 0",
            name="nonnegative_discounted_price",
        ),
        CheckConstraint(
            "mrp IS NULL OR mrp >= 0",
            name="nonnegative_item_mrp",
        ),
        CheckConstraint(
            "list_price IS NULL OR list_price >= 0",
            name="nonnegative_item_list_price",
        ),
        Index("ix_order_items_order_id", "order_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(
        ForeignKey("orders.id", ondelete="RESTRICT"), nullable=False
    )
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="RESTRICT"), nullable=False
    )
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    original_price: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(12, 2), nullable=True
    )
    mrp: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(12, 2), nullable=True
    )
    list_price: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(12, 2), nullable=True
    )
    discount_percentage: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(5, 2), nullable=True
    )
    discount_amount: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(12, 2), nullable=True
    )
    discounted_price: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(12, 2), nullable=True
    )

    order: Mapped[Order] = relationship(back_populates="items")
    product: Mapped[Product] = relationship()


class OrderStatusHistory(Base):
    __tablename__ = "order_status_history"
    __table_args__ = (
        CheckConstraint(
            "new_status IN "
            "('pending_approval', 'approved_processing', 'dispatched', "
            "'delivered', 'rejected', 'cancelled')",
            name="supported_new_status",
        ),
        CheckConstraint(
            "old_status IS NULL OR old_status IN "
            "('pending_approval', 'approved_processing', 'dispatched', "
            "'delivered', 'rejected', 'cancelled')",
            name="supported_old_status",
        ),
        Index("ix_order_status_history_order_id", "order_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(
        ForeignKey("orders.id", ondelete="RESTRICT"), nullable=False
    )
    old_status: Mapped[Optional[str]] = mapped_column(String(30))
    new_status: Mapped[str] = mapped_column(String(30), nullable=False)
    changed_by: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT")
    )
    changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    remarks: Mapped[Optional[str]] = mapped_column(Text)

    order: Mapped[Order] = relationship(back_populates="status_history")
    actor: Mapped[Optional[User]] = relationship()


class StockRequest(Base):
    __tablename__ = "stock_requests"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending_approval', 'approved', 'rejected')",
            name="supported_status",
        ),
        Index("ix_stock_requests_partner_id", "partner_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    request_number: Mapped[str] = mapped_column(
        String(50), nullable=False, unique=True
    )
    partner_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="pending_approval",
        server_default="pending_approval",
    )
    notes: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    reviewed_by: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT")
    )
    reviewed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))

    partner: Mapped[User] = relationship(foreign_keys=[partner_id])
    reviewer: Mapped[Optional[User]] = relationship(foreign_keys=[reviewed_by])
    items: Mapped[list[StockRequestItem]] = relationship(
        back_populates="stock_request", passive_deletes="all"
    )
    status_history: Mapped[list[StockRequestStatusHistory]] = relationship(
        back_populates="stock_request", passive_deletes="all"
    )


class StockRequestItem(Base):
    __tablename__ = "stock_request_items"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="positive_quantity"),
        Index("ix_stock_request_items_request_id", "stock_request_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    stock_request_id: Mapped[int] = mapped_column(
        ForeignKey("stock_requests.id", ondelete="RESTRICT"), nullable=False
    )
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="RESTRICT"), nullable=False
    )
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)

    stock_request: Mapped[StockRequest] = relationship(back_populates="items")
    product: Mapped[Product] = relationship()


class StockRequestStatusHistory(Base):
    __tablename__ = "stock_request_status_history"
    __table_args__ = (
        CheckConstraint(
            "new_status IN ('pending_approval', 'approved', 'rejected')",
            name="supported_new_status",
        ),
        CheckConstraint(
            "old_status IS NULL OR old_status IN \
('pending_approval', 'approved', 'rejected')",
            name="supported_old_status",
        ),
        Index("ix_stock_request_status_history_request_id", "stock_request_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    stock_request_id: Mapped[int] = mapped_column(
        ForeignKey("stock_requests.id", ondelete="RESTRICT"), nullable=False
    )
    old_status: Mapped[Optional[str]] = mapped_column(String(30))
    new_status: Mapped[str] = mapped_column(String(30), nullable=False)
    changed_by: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT")
    )
    changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    remarks: Mapped[Optional[str]] = mapped_column(Text)

    stock_request: Mapped[StockRequest] = relationship(back_populates="status_history")
    actor: Mapped[Optional[User]] = relationship()


class StaffPartnerAssignment(Base):
    __tablename__ = "staff_partner_assignments"
    __table_args__ = (
        # M2M: one partner can have many staff, one staff can have many partners.
        # Only prevent the exact same (staff_id, partner_id) pair from being active twice.
        Index(
            "uq_staff_partner_assignments_active_pair",
            "staff_id",
            "partner_id",
            unique=True,
            postgresql_where=text("is_active IS TRUE"),
            sqlite_where=text("is_active = 1"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    staff_id: Mapped[int] = mapped_column(
        ForeignKey("staff_profiles.user_id", ondelete="RESTRICT"), nullable=False
    )
    partner_id: Mapped[int] = mapped_column(
        ForeignKey("partner_profiles.user_id", ondelete="RESTRICT"), nullable=False
    )
    assigned_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )
    deactivated_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    deactivated_by: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )

    staff: Mapped[StaffProfile] = relationship()
    partner: Mapped[PartnerProfile] = relationship()
    deactivator: Mapped[Optional[User]] = relationship(foreign_keys=[deactivated_by])


class StaffPaymentRecord(Base):
    __tablename__ = "staff_payment_records"
    __table_args__ = (
        CheckConstraint("amount > 0", name="positive_amount"),
        CheckConstraint(
            "status IN ('recorded', 'approved', 'rejected', 'voided')", name="supported_status"
        ),
        Index("ix_staff_payment_records_partner_id", "partner_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    staff_id: Mapped[int] = mapped_column(
        ForeignKey("staff_profiles.user_id", ondelete="RESTRICT"), nullable=False
    )
    partner_id: Mapped[int] = mapped_column(
        ForeignKey("partner_profiles.user_id", ondelete="RESTRICT"), nullable=False
    )
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    payment_method: Mapped[str] = mapped_column(String(50), nullable=False)
    reference_number: Mapped[Optional[str]] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="recorded", server_default="recorded"
    )
    recorded_by: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    notes: Mapped[Optional[str]] = mapped_column(Text)

    staff: Mapped[StaffProfile] = relationship()
    partner: Mapped[PartnerProfile] = relationship()
    actor: Mapped[User] = relationship()
    status_history: Mapped[list[PaymentStatusHistory]] = relationship(
        back_populates="payment_record",
        passive_deletes="all",
        order_by="PaymentStatusHistory.changed_at.desc(), PaymentStatusHistory.id.desc()",
    )


class PaymentStatusHistory(Base):
    __tablename__ = "payment_status_history"
    __table_args__ = (
        CheckConstraint(
            "new_status IN ('recorded', 'approved', 'rejected', 'voided')", name="supported_new_status"
        ),
        CheckConstraint(
            "old_status IS NULL OR old_status IN ('recorded', 'approved', 'rejected', 'voided')",
            name="supported_old_status",
        ),
        Index("ix_payment_status_history_payment_record_id", "payment_record_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    payment_record_id: Mapped[int] = mapped_column(
        ForeignKey("staff_payment_records.id", ondelete="RESTRICT"), nullable=False
    )
    old_status: Mapped[Optional[str]] = mapped_column(String(20))
    new_status: Mapped[str] = mapped_column(String(20), nullable=False)
    changed_by: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT")
    )
    changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    remarks: Mapped[Optional[str]] = mapped_column(Text)

    payment_record: Mapped[StaffPaymentRecord] = relationship(
        back_populates="status_history"
    )
    actor: Mapped[Optional[User]] = relationship()


class PointsRule(Base):
    __tablename__ = "points_rules"
    __table_args__ = (
        CheckConstraint(
            "category IN ('customer_qr_scan', 'partner_qr_scan', 'product_qr_scan', "
            "'invoice_qr_scan', 'redemption', 'customer_to_partner_transfer', "
            "'partner_to_staff_transfer')",
            name="supported_rule_category",
        ),
        CheckConstraint(
            "points_awarded IS NULL OR points_awarded >= 0",
            name="nonnegative_points_awarded",
        ),
        CheckConstraint(
            "points_required IS NULL OR points_required >= 0",
            name="nonnegative_points_required",
        ),
        CheckConstraint(
            "conversion_rate IS NULL OR conversion_rate >= 0",
            name="nonnegative_conversion_rate",
        ),
        CheckConstraint(
            "point_value IS NULL OR point_value >= 0",
            name="nonnegative_point_value",
        ),
        CheckConstraint("version >= 1", name="positive_rule_version"),
        CheckConstraint(
            "min_transaction_value IS NULL OR min_transaction_value >= 0",
            name="nonnegative_min_transaction_value",
        ),
        CheckConstraint(
            "max_transaction_value IS NULL OR max_transaction_value >= 0",
            name="nonnegative_max_transaction_value",
        ),
        UniqueConstraint("parent_rule_id", "version", name="uq_points_rules_parent_rule_id_version"),
        Index("ix_points_rules_category", "category"),
        Index("ix_points_rules_is_active", "is_active"),
        Index("ix_points_rules_is_current", "is_current"),
        Index("ix_points_rules_parent_rule_id", "parent_rule_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    rule_name: Mapped[str] = mapped_column(String(120), nullable=False)
    rule_description: Mapped[Optional[str]] = mapped_column(Text)
    category: Mapped[str] = mapped_column(String(50), nullable=False)
    points_awarded: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    points_required: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    conversion_rate: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(10, 4), nullable=True
    )
    point_value: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(10, 4), nullable=True
    )
    min_transaction_value: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(12, 2), nullable=True
    )
    max_transaction_value: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(12, 2), nullable=True
    )
    effective_from: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    effective_to: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )
    is_current: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )
    version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )
    parent_rule_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("points_rules.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
    created_by: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    updated_by: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    creator: Mapped[Optional[User]] = relationship(foreign_keys=[created_by])
    updater: Mapped[Optional[User]] = relationship(foreign_keys=[updated_by])
    parent_rule: Mapped[Optional[PointsRule]] = relationship(
        "PointsRule", remote_side="PointsRule.id", foreign_keys=[parent_rule_id], backref="historical_versions"
    )


class QrBatch(Base):
    __tablename__ = "qr_batches"
    __table_args__ = (
        CheckConstraint(
            "qr_type IN ('product', 'invoice', 'staff', 'partner')",
            name="supported_qr_type",
        ),
        CheckConstraint(
            "status IN ('active', 'completed', 'cancelled')",
            name="valid_qr_batch_status",
        ),
        CheckConstraint(
            "quantity > 0 AND quantity <= 1000",
            name="valid_qr_batch_quantity",
        ),
        Index("ix_qr_batches_batch_number", "batch_number", unique=True),
        Index("ix_qr_batches_qr_type", "qr_type"),
        Index("ix_qr_batches_status", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    batch_number: Mapped[str] = mapped_column(String(60), nullable=False, unique=True)
    qr_type: Mapped[str] = mapped_column(String(50), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text)
    points_rule_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("points_rules.id", ondelete="SET NULL"), nullable=True
    )
    product_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("products.id", ondelete="SET NULL"), nullable=True
    )
    target_user_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="completed", server_default="completed"
    )
    metadata_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_by: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    points_rule: Mapped[Optional[PointsRule]] = relationship()
    product: Mapped[Optional[Product]] = relationship()
    target_user: Mapped[Optional[User]] = relationship(foreign_keys=[target_user_id])
    creator: Mapped[Optional[User]] = relationship(foreign_keys=[created_by])
    codes: Mapped[list[QrCode]] = relationship(
        back_populates="batch", cascade="all, delete-orphan"
    )


class QrCode(Base):
    __tablename__ = "qr_codes"
    __table_args__ = (
        CheckConstraint(
            "qr_type IN ('product', 'invoice', 'staff', 'partner')",
            name="supported_code_qr_type",
        ),
        CheckConstraint(
            "status IN ('active', 'redeemed', 'voided', 'expired')",
            name="valid_qr_code_status",
        ),
        Index("ix_qr_codes_token", "token", unique=True),
        Index("ix_qr_codes_batch_id", "batch_id"),
        Index("ix_qr_codes_qr_type", "qr_type"),
        Index("ix_qr_codes_status", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    batch_id: Mapped[int] = mapped_column(
        ForeignKey("qr_batches.id", ondelete="CASCADE"), nullable=False
    )
    qr_type: Mapped[str] = mapped_column(String(50), nullable=False)
    token: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    code_data: Mapped[str] = mapped_column(Text, nullable=False)
    points_awarded: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    product_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("products.id", ondelete="SET NULL"), nullable=True
    )
    target_user_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="active", server_default="active"
    )
    redeemed_by: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    redeemed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    expires_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    batch: Mapped[QrBatch] = relationship(back_populates="codes")
    product: Mapped[Optional[Product]] = relationship()
    target_user: Mapped[Optional[User]] = relationship(foreign_keys=[target_user_id])
    redeemer: Mapped[Optional[User]] = relationship(foreign_keys=[redeemed_by])


class PointTransaction(Base):
    __tablename__ = "point_transactions"
    __table_args__ = (
        CheckConstraint("points_awarded >= 0", name="nonnegative_points_awarded_trans"),
        UniqueConstraint("qr_code_id", name="uq_point_transactions_qr_code_id"),
        Index("ix_point_transactions_user_id", "user_id"),
        Index("ix_point_transactions_qr_code_id", "qr_code_id"),
        Index("ix_point_transactions_qr_token", "qr_token"),
        Index("ix_point_transactions_points_rule_id", "points_rule_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    qr_code_id: Mapped[int] = mapped_column(
        ForeignKey("qr_codes.id", ondelete="RESTRICT"), nullable=False
    )
    qr_token: Mapped[str] = mapped_column(String(64), nullable=False)
    points_rule_id: Mapped[int] = mapped_column(
        ForeignKey("points_rules.id", ondelete="RESTRICT"), nullable=False
    )
    points_awarded: Mapped[int] = mapped_column(Integer, nullable=False)
    qr_type: Mapped[str] = mapped_column(String(50), nullable=False)
    transaction_type: Mapped[str] = mapped_column(
        String(50), nullable=False, default="qr_scan", server_default="qr_scan"
    )
    idempotency_key: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    user: Mapped[User] = relationship()
    qr_code: Mapped[QrCode] = relationship()
    points_rule: Mapped[PointsRule] = relationship()


class PointTransfer(Base):
    __tablename__ = "point_transfers"
    __table_args__ = (
        CheckConstraint("amount > 0", name="positive_transfer_amount"),
        CheckConstraint(
            "sender_id != recipient_id",
            name="distinct_transfer_sender_recipient",
        ),
        UniqueConstraint(
            "idempotency_key",
            name="uq_point_transfers_idempotency_key",
        ),
        Index("ix_point_transfers_sender_id", "sender_id"),
        Index("ix_point_transfers_recipient_id", "recipient_id"),
        Index("ix_point_transfers_points_rule_id", "points_rule_id"),
        Index("ix_point_transfers_qr_code_id", "qr_code_id"),
        Index("ix_point_transfers_created_at", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    sender_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    recipient_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    amount: Mapped[int] = mapped_column(Integer, nullable=False)
    points_rule_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("points_rules.id", ondelete="RESTRICT"), nullable=True
    )
    qr_code_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("qr_codes.id", ondelete="SET NULL"), nullable=True
    )
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    remarks: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    sender: Mapped[User] = relationship(foreign_keys=[sender_id])
    recipient: Mapped[User] = relationship(foreign_keys=[recipient_id])
    points_rule: Mapped[Optional[PointsRule]] = relationship(foreign_keys=[points_rule_id])
    qr_code: Mapped[Optional[QrCode]] = relationship(foreign_keys=[qr_code_id])


class Notification(Base):
    """In-app notification for new orders, dispatched to Staff and Admin users."""
    __tablename__ = "notifications"
    __table_args__ = (
        Index("ix_notifications_user_id", "user_id"),
        Index("ix_notifications_is_read", "is_read"),
        Index("ix_notifications_created_at", "created_at"),
        # Prevent duplicate notifications for the same order+user combination
        UniqueConstraint("user_id", "order_id", name="uq_notifications_user_order"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    type: Mapped[str] = mapped_column(String(50), nullable=False)  # e.g. "new_order"
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    order_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("orders.id", ondelete="SET NULL"), nullable=True
    )
    is_read: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    user: Mapped[User] = relationship(foreign_keys=[user_id])
    order: Mapped[Optional[Order]] = relationship()


class AccountDeletionChallenge(Base):
    """Single-use, short-lived challenge record for external customer account deletion."""

    __tablename__ = "account_deletion_challenges"
    __table_args__ = (
        Index("ix_account_deletion_challenges_user_id", "user_id"),
        Index("ix_account_deletion_challenges_expires_at", "expires_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    jti: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    used_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class AccountDeletionAudit(Base):
    """Non-PII audit log of completed account deletions that survives hard deletion."""

    __tablename__ = "account_deletion_audits"
    __table_args__ = (
        Index("ix_account_deletion_audits_deleted_user_id", "deleted_user_id"),
        Index("ix_account_deletion_audits_created_at", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    deleted_user_id: Mapped[int] = mapped_column(Integer, nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    source: Mapped[str] = mapped_column(String(30), nullable=False)
    action: Mapped[str] = mapped_column(String(20), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class PublicRateLimit(Base):
    """Database-backed rate-limit counter for public endpoints across workers."""

    __tablename__ = "public_rate_limits"
    __table_args__ = (
        UniqueConstraint(
            "scope",
            "identifier_hash",
            name="uq_public_rate_limits_scope_identifier",
        ),
        Index("ix_public_rate_limits_window_start", "window_start"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    scope: Mapped[str] = mapped_column(String(50), nullable=False)
    identifier_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    window_start: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
