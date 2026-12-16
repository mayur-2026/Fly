import secrets
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import and_, delete, func, or_, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.deps import BookingActor, as_actor
from app.models import Booking, BookingSeat, Schedule, Seat, SeatLock, User, utcnow
from app.services.schedules import InventoryError, _wall_time

MAX_SEATS = 6


def _money(amount: Decimal) -> str:
    return format(Decimal(amount).quantize(Decimal("0.01")), "f")


def _active_clause(moment):
    return or_(
        Booking.status == "confirmed",
        and_(Booking.status.in_(("hold", "pending_payment")), Booking.expires_at > moment),
    )


def _close_payments(db: Session, booking_ids: list[int], status: str) -> None:
    if not booking_ids:
        return
    from app.models import Payment

    db.execute(
        update(Payment)
        .where(Payment.booking_id.in_(booking_ids), Payment.status == "pending")
        .values(status=status)
    )


def expire_due_holds(db: Session) -> int:
    """Mark elapsed holds and unfinished payments as expired and delete their seat locks."""
    moment = utcnow()
    bookings = db.scalars(
        select(Booking)
        .where(
            Booking.status.in_(("hold", "pending_payment")),
            Booking.expires_at.is_not(None),
            Booking.expires_at <= moment,
        )
        .with_for_update(of=Booking, skip_locked=True)
    ).all()
    if not bookings:
        return 0
    ids = [booking.id for booking in bookings]
    pending_ids = [booking.id for booking in bookings if booking.status == "pending_payment"]
    _close_payments(db, pending_ids, "expired")
    db.execute(delete(SeatLock).where(SeatLock.booking_id.in_(ids)))
    for booking in bookings:
        booking.status = "expired"
    db.flush()
    return len(bookings)


def open_seat_counts(db: Session, schedule_ids: list[int]) -> dict[int, int]:
    if not schedule_ids:
        return {}
    moment = utcnow()
    totals = dict(
        db.execute(
            select(Seat.schedule_id, func.count())
            .where(Seat.schedule_id.in_(schedule_ids))
            .group_by(Seat.schedule_id)
        ).all()
    )
    taken = dict(
        db.execute(
            select(Seat.schedule_id, func.count(func.distinct(BookingSeat.seat_id)))
            .join(BookingSeat, BookingSeat.seat_id == Seat.id)
            .join(Booking, Booking.id == BookingSeat.booking_id)
            .where(Seat.schedule_id.in_(schedule_ids), _active_clause(moment))
            .group_by(Seat.schedule_id)
        ).all()
    )
    return {schedule_id: int(totals.get(schedule_id, 0)) - int(taken.get(schedule_id, 0)) for schedule_id in schedule_ids}


def ensure_editable(db: Session, schedule_id: int) -> None:
    """A live hold keeps the seat map stable until it expires or the trip is cancelled."""
    expire_due_holds(db)
    moment = utcnow()
    holds = db.scalar(
        select(func.count())
        .select_from(Booking)
        .where(Booking.schedule_id == schedule_id, Booking.status == "hold", Booking.expires_at > moment)
    )
    if holds:
        raise InventoryError(
            "This schedule has seats on hold. Wait for those holds to expire before changing it.",
            409,
        )
    pending = db.scalar(
        select(func.count()).select_from(Booking).where(Booking.schedule_id == schedule_id, Booking.status == "pending_payment")
    )
    if pending:
        raise InventoryError(
            "This schedule has a payment in progress. Wait for it to finish before changing it.",
            409,
        )


def release_holds_for_schedule(db: Session, schedule_id: int) -> None:
    holds = db.scalars(
        select(Booking).where(Booking.schedule_id == schedule_id, Booking.status.in_(("hold", "pending_payment")))
    ).all()
    if not holds:
        return
    ids = [hold.id for hold in holds]
    _close_payments(db, ids, "cancelled")
    db.execute(delete(SeatLock).where(SeatLock.booking_id.in_(ids)))
    for hold in holds:
        hold.status = "cancelled"


def _city(city) -> dict:
    return {"id": city.id, "name": city.name, "code": city.code, "timezone": city.timezone}


def booking_snapshot(db: Session, booking: Booking) -> dict:
    schedule = db.get(Schedule, booking.schedule_id)
    if schedule is None:
        raise InventoryError("Schedule not found", 404)
    rows = db.execute(
        select(BookingSeat, Seat)
        .join(Seat, Seat.id == BookingSeat.seat_id, isouter=True)
        .where(BookingSeat.booking_id == booking.id)
    ).all()
    ordered = sorted(
        rows,
        key=lambda pair: (
            pair[1].row_number if pair[1] is not None else 0,
            pair[1].column_index if pair[1] is not None else 0,
            pair[0].seat_number,
        ),
    )
    seats = [
        {
            "seat_id": item.seat_id,
            "seat_number": seat.seat_number if seat is not None else item.seat_number,
            "seat_class": item.seat_class,
            "price": _money(item.price),
        }
        for item, seat in ordered
    ]
    total = sum((item.price for item, _seat in ordered), Decimal("0"))
    return {
        "id": booking.id,
        "booking_code": booking.booking_code,
        "status": booking.status,
        "expires_at": booking.expires_at,
        "boarding_point": booking.boarding_point,
        "drop_point": booking.drop_point,
        "total": _money(total),
        "seats": seats,
        "trip": {
            "id": schedule.id,
            "schedule_type": schedule.schedule_type,
            "origin_city": _city(schedule.origin_city),
            "destination_city": _city(schedule.destination_city),
            "departure_local": _wall_time(schedule.departure_at, schedule.origin_city.timezone),
            "arrival_local": _wall_time(schedule.arrival_at, schedule.destination_city.timezone),
            "flight_number": schedule.flight_number,
            "airline_name": schedule.airline_name,
            "operator_name": schedule.operator_name,
            "bus_type": schedule.bus_type,
        },
    }


def serialize_hold(db: Session, booking: Booking) -> dict:
    payload = booking_snapshot(db, booking)
    if payload["expires_at"] is None:
        raise InventoryError("This hold has no expiry", 500)
    payload["guest_token"] = booking.guest_token if booking.user_id is None else None
    return payload


def _active_hold(db: Session, actor: BookingActor) -> Booking | None:
    moment = utcnow()
    if actor.user is not None:
        owner_filter = Booking.user_id == actor.user.id
    elif actor.guest_token:
        owner_filter = and_(Booking.user_id.is_(None), Booking.guest_token == actor.guest_token)
    else:
        return None
    return db.scalar(
        select(Booking)
        .where(
            owner_filter,
            Booking.expires_at > moment,
            Booking.status.in_(("hold", "pending_payment")),
        )
        .order_by(Booking.id.desc())
    )


def current_hold(db: Session, actor: BookingActor | User) -> dict | None:
    actor = as_actor(actor)
    if expire_due_holds(db):
        db.commit()
    booking = _active_hold(db, actor)
    if booking is None:
        return None
    return serialize_hold(db, booking)


def _stop_name(points: list, chosen: str | None, label: str) -> str:
    if not chosen:
        raise InventoryError(f"Choose a {label}")
    allowed = [point["name"] for point in points or []]
    if chosen not in allowed:
        raise InventoryError(f"Choose a {label} on this departure")
    return chosen


def _taken_seat_ids(db: Session, seat_ids: list[int]) -> set[int]:
    moment = utcnow()
    found = db.scalars(
        select(BookingSeat.seat_id)
        .join(Booking, Booking.id == BookingSeat.booking_id)
        .where(BookingSeat.seat_id.in_(seat_ids), _active_clause(moment))
    ).all()
    return {seat_id for seat_id in found if seat_id is not None}


def create_hold(
    db: Session,
    actor: BookingActor | User,
    schedule_id: int,
    seat_ids: list[int],
    boarding_point: str | None,
    drop_point: str | None,
    guest_name: str | None = None,
    guest_email: str | None = None,
) -> dict:
    actor = as_actor(actor)
    if len(seat_ids) != len(set(seat_ids)):
        raise InventoryError("Each seat can be selected once")
    if len(seat_ids) > MAX_SEATS:
        raise InventoryError(f"You can hold up to {MAX_SEATS} seats")

    if expire_due_holds(db):
        db.commit()

    if actor.user is not None:
        db.execute(select(User).where(User.id == actor.user.id).with_for_update(of=User))
        guest_token = None
        guest_name = None
        guest_email = None
    else:
        guest_token = actor.guest_token or ("gst_" + secrets.token_hex(16))
        actor = BookingActor(guest_token=guest_token)
        if db.bind is not None and db.bind.dialect.name == "postgresql":
            db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:tok))"), {"tok": guest_token})

    schedule = db.scalar(select(Schedule).where(Schedule.id == schedule_id).with_for_update(of=Schedule))
    if schedule is None or schedule.status != "published":
        raise InventoryError("This departure is not available", 404)

    existing = _active_hold(db, actor)
    if existing is not None:
        if existing.status == "pending_payment":
            raise InventoryError(
                "You already have a payment in progress. Finish or release it before choosing different seats.",
                409,
            )
        raise InventoryError(
            "You already have seats on hold. Release that hold before choosing different seats.",
            409,
        )

    if schedule.schedule_type == "bus":
        boarding_point = _stop_name(schedule.boarding_points, boarding_point, "boarding point")
        drop_point = _stop_name(schedule.drop_points, drop_point, "drop point")
    elif boarding_point or drop_point:
        raise InventoryError("Flights do not use boarding or drop points")
    else:
        boarding_point = None
        drop_point = None

    seats = db.scalars(
        select(Seat).where(Seat.schedule_id == schedule.id, Seat.id.in_(seat_ids)).order_by(Seat.id).with_for_update(of=Seat)
    ).all()
    if len(seats) != len(seat_ids):
        raise InventoryError("Choose seats on this departure")

    db.execute(
        delete(SeatLock).where(
            SeatLock.seat_id.in_(seat_ids),
            SeatLock.booking_id.in_(select(Booking.id).where(Booking.status.in_(("expired", "cancelled", "refunded")))),
        )
    )
    db.flush()

    taken = _taken_seat_ids(db, seat_ids)
    if taken:
        raise InventoryError("That seat was just taken. Choose another seat.", 409)

    moment = utcnow()
    booking = Booking(
        user_id=actor.user_id,
        guest_token=guest_token,
        guest_name=guest_name,
        guest_email=guest_email,
        schedule_id=schedule.id,
        status="hold",
        booking_code="FY" + secrets.token_hex(5).upper(),
        expires_at=moment + timedelta(minutes=settings.hold_minutes),
        boarding_point=boarding_point,
        drop_point=drop_point,
    )
    db.add(booking)
    db.flush()
    for seat in seats:
        raw_price = (schedule.prices or {}).get(seat.seat_class)
        if raw_price is None:
            raise InventoryError(f"This departure has no price for {seat.seat_class}", 409)
        price = Decimal(str(raw_price))
        db.add(
            BookingSeat(
                booking_id=booking.id,
                seat_id=seat.id,
                seat_number=seat.seat_number,
                seat_class=seat.seat_class,
                price=price,
            )
        )
        db.add(SeatLock(seat_id=seat.id, booking_id=booking.id, expires_at=booking.expires_at))
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise InventoryError("That seat was just taken. Choose another seat.", 409) from exc
    db.commit()
    db.refresh(booking)
    return serialize_hold(db, booking)


def release_hold(db: Session, actor: BookingActor | User, booking_id: int) -> dict:
    actor = as_actor(actor)
    booking = db.scalar(select(Booking).where(Booking.id == booking_id).with_for_update(of=Booking))
    if booking is None or not actor.owns_booking(booking):
        raise InventoryError("Hold not found", 404)
    moment = utcnow()
    if booking.status not in ("hold", "pending_payment") or booking.expires_at is None or booking.expires_at <= moment:
        if booking.status in ("hold", "pending_payment"):
            _close_payments(db, [booking.id], "expired")
            db.execute(delete(SeatLock).where(SeatLock.booking_id == booking.id))
            booking.status = "expired"
            db.commit()
        raise InventoryError("This hold is no longer active", 400)
    _close_payments(db, [booking.id], "cancelled")
    db.execute(delete(SeatLock).where(SeatLock.booking_id == booking.id))
    booking.status = "cancelled"
    db.commit()
    db.refresh(booking)
    return serialize_hold(db, booking)


def seat_map(db: Session, actor: BookingActor | User, schedule_id: int) -> dict:
    actor = as_actor(actor)
    if expire_due_holds(db):
        db.commit()
    schedule = db.get(Schedule, schedule_id)
    if schedule is None or (not actor.is_admin and schedule.status != "published"):
        raise InventoryError("Schedule not found", 404)
    moment = utcnow()
    occupancy = db.execute(
        select(BookingSeat.seat_id, Booking)
        .join(Booking, Booking.id == BookingSeat.booking_id)
        .join(Seat, Seat.id == BookingSeat.seat_id)
        .where(Seat.schedule_id == schedule.id, _active_clause(moment))
    ).all()
    state_by_seat: dict[int, str] = {}
    for seat_id, booking in occupancy:
        if seat_id is None:
            continue
        if booking.status == "confirmed":
            state_by_seat[seat_id] = "booked"
        elif state_by_seat.get(seat_id) != "booked":
            state_by_seat[seat_id] = "yours" if actor.owns_booking(booking) else "held"
    seats = sorted(schedule.seats, key=lambda seat: (seat.row_number, seat.column_index))
    your_hold = _active_hold(db, actor)
    return {
        "schedule_id": schedule.id,
        "seats": [
            {
                "id": seat.id,
                "seat_number": seat.seat_number,
                "row_number": seat.row_number,
                "column_label": seat.column_label,
                "column_index": seat.column_index,
                "seat_class": seat.seat_class,
                "state": state_by_seat.get(seat.id, "available"),
                "price": _money(Decimal(str((schedule.prices or {}).get(seat.seat_class, "0")))),
            }
            for seat in seats
        ],
        "your_hold": serialize_hold(db, your_hold) if your_hold is not None else None,
    }
