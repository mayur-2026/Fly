from datetime import datetime, timezone

from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.types import JSON


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


# JSONB on PostgreSQL, plain JSON if the dialect differs.
JsonColumn = JSON().with_variant(JSONB, "postgresql")


class User(Base):
    __tablename__ = "users"
    __table_args__ = (CheckConstraint("role IN ('admin', 'customer')", name="ck_user_role"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(120))
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(20), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class City(Base):
    __tablename__ = "cities"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80), unique=True)
    code: Mapped[str] = mapped_column(String(8), unique=True, index=True)
    timezone: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Schedule(Base):
    __tablename__ = "schedules"
    __table_args__ = (
        CheckConstraint("schedule_type IN ('flight', 'bus')", name="ck_schedule_type"),
        CheckConstraint("status IN ('draft', 'published', 'cancelled')", name="ck_schedule_status"),
        CheckConstraint("origin_city_id <> destination_city_id", name="ck_schedule_cities"),
        CheckConstraint("arrival_at > departure_at", name="ck_schedule_times"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    schedule_type: Mapped[str] = mapped_column(String(16), index=True)
    status: Mapped[str] = mapped_column(String(16), default="draft", index=True)
    origin_city_id: Mapped[int] = mapped_column(ForeignKey("cities.id", ondelete="RESTRICT"), index=True)
    destination_city_id: Mapped[int] = mapped_column(ForeignKey("cities.id", ondelete="RESTRICT"), index=True)
    departure_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    arrival_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    flight_number: Mapped[str | None] = mapped_column(String(16))
    airline_name: Mapped[str | None] = mapped_column(String(80))
    operator_name: Mapped[str | None] = mapped_column(String(80))
    bus_type: Mapped[str | None] = mapped_column(String(32))
    boarding_points: Mapped[list] = mapped_column(JsonColumn, default=list)
    drop_points: Mapped[list] = mapped_column(JsonColumn, default=list)
    prices: Mapped[dict] = mapped_column(JsonColumn, default=dict)
    capacity: Mapped[dict] = mapped_column(JsonColumn, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    origin_city: Mapped[City] = relationship(foreign_keys=[origin_city_id], lazy="joined")
    destination_city: Mapped[City] = relationship(foreign_keys=[destination_city_id], lazy="joined")
    seats: Mapped[list["Seat"]] = relationship(
        back_populates="schedule",
        cascade="all, delete-orphan",
        lazy="selectin",
    )


class Seat(Base):
    __tablename__ = "seats"
    __table_args__ = (
        UniqueConstraint("schedule_id", "seat_number", name="uq_schedule_seat"),
        CheckConstraint(
            "seat_class IN ('economy', 'business', 'seater', 'sleeper')",
            name="ck_seat_class",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    schedule_id: Mapped[int] = mapped_column(ForeignKey("schedules.id", ondelete="CASCADE"), index=True)
    row_number: Mapped[int] = mapped_column()
    column_label: Mapped[str] = mapped_column(String(4))
    column_index: Mapped[int] = mapped_column()
    seat_number: Mapped[str] = mapped_column(String(8))
    seat_class: Mapped[str] = mapped_column(String(16))

    schedule: Mapped[Schedule] = relationship(back_populates="seats")


class Booking(Base):
    """A customer hold or, later, a paid ticket for one departure.

    status=hold expires at expires_at. Confirmed rows block inventory edits.
    """

    __tablename__ = "bookings"
    __table_args__ = (
        CheckConstraint(
            "status IN ('hold', 'pending_payment', 'confirmed', 'cancelled', 'refunded', 'expired')",
            name="ck_booking_status",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), index=True)
    guest_token: Mapped[str | None] = mapped_column(String(80), index=True)
    guest_name: Mapped[str | None] = mapped_column(String(120))
    guest_email: Mapped[str | None] = mapped_column(String(255))
    schedule_id: Mapped[int] = mapped_column(ForeignKey("schedules.id", ondelete="RESTRICT"), index=True)
    status: Mapped[str] = mapped_column(String(32), index=True)
    booking_code: Mapped[str] = mapped_column(String(40), unique=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    boarding_point: Mapped[str | None] = mapped_column(String(80))
    drop_point: Mapped[str | None] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    items: Mapped[list["BookingSeat"]] = relationship(back_populates="booking", cascade="all, delete-orphan")


class BookingSeat(Base):
    """Fare snapshot for one seat on a hold or ticket. seat_id clears if the layout is rebuilt."""

    __tablename__ = "booking_seats"
    __table_args__ = (UniqueConstraint("booking_id", "seat_id", name="uq_booking_seat"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    booking_id: Mapped[int] = mapped_column(ForeignKey("bookings.id", ondelete="CASCADE"), index=True)
    seat_id: Mapped[int | None] = mapped_column(ForeignKey("seats.id", ondelete="SET NULL"), index=True)
    seat_number: Mapped[str] = mapped_column(String(8))
    seat_class: Mapped[str] = mapped_column(String(16))
    price: Mapped[Decimal] = mapped_column(Numeric(12, 2))

    booking: Mapped[Booking] = relationship(back_populates="items")
    seat: Mapped[Seat | None] = relationship()


class SeatLock(Base):
    """One live lock per seat. The primary key is what stops a double hold."""

    __tablename__ = "seat_locks"

    seat_id: Mapped[int] = mapped_column(ForeignKey("seats.id", ondelete="CASCADE"), primary_key=True)
    booking_id: Mapped[int] = mapped_column(ForeignKey("bookings.id", ondelete="CASCADE"), index=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Payment(Base):
    """A gateway attempt for one hold. Confirmation comes from a signed webhook."""

    __tablename__ = "payments"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'succeeded', 'failed', 'expired', 'cancelled')",
            name="ck_payment_status",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    booking_id: Mapped[int] = mapped_column(ForeignKey("bookings.id", ondelete="RESTRICT"), index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), index=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    currency: Mapped[str] = mapped_column(String(3), default="USD")
    status: Mapped[str] = mapped_column(String(16), index=True)
    provider_ref: Mapped[str] = mapped_column(String(40), unique=True)
    gateway_event_id: Mapped[str | None] = mapped_column(String(255), unique=True)
    stripe_session_id: Mapped[str | None] = mapped_column(String(255))
    stripe_payment_intent_id: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RefundPolicy(Base):
    """One row. Hours are measured before departure."""

    __tablename__ = "refund_policies"

    id: Mapped[int] = mapped_column(primary_key=True)
    full_hours: Mapped[int] = mapped_column()
    partial_hours: Mapped[int] = mapped_column()
    partial_percent: Mapped[int] = mapped_column()
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Refund(Base):
    """A refund attempt. The gateway webhook is what marks it paid back."""

    __tablename__ = "refunds"
    __table_args__ = (
        CheckConstraint("status IN ('requested', 'pending', 'succeeded', 'failed')", name="ck_refund_status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    booking_id: Mapped[int] = mapped_column(ForeignKey("bookings.id", ondelete="RESTRICT"), index=True)
    payment_id: Mapped[int | None] = mapped_column(ForeignKey("payments.id", ondelete="RESTRICT"))
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), index=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    currency: Mapped[str] = mapped_column(String(3), default="USD")
    status: Mapped[str] = mapped_column(String(16), index=True)
    provider_ref: Mapped[str] = mapped_column(String(40), unique=True)
    gateway_event_id: Mapped[str | None] = mapped_column(String(80), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AuditEvent(Base):
    __tablename__ = "audit_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    actor_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(String(40), index=True)
    booking_code: Mapped[str | None] = mapped_column(String(40))
    summary: Mapped[str] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Notice(Base):
    __tablename__ = "notices"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    title: Mapped[str] = mapped_column(String(120))
    body: Mapped[str] = mapped_column(String(400))
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
