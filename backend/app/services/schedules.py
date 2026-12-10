from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import Date, cast, func, select
from sqlalchemy.orm import Session, aliased

from app.models import Booking, City, Schedule, Seat
from app.schemas import LayoutOut, ScheduleListItem, ScheduleOut, ScheduleWrite, SectionIn

FLIGHT_CLASSES = ("economy", "business")
BUS_CLASSES = ("seater", "sleeper")


class InventoryError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        self.message = message
        self.status_code = status_code
        super().__init__(message)


@dataclass
class NormalizedSchedule:
    schedule_type: str
    origin_city_id: int
    destination_city_id: int
    departure_at: datetime
    arrival_at: datetime
    flight_number: str | None
    airline_name: str | None
    operator_name: str | None
    bus_type: str | None
    boarding_points: list[dict]
    drop_points: list[dict]
    prices: dict[str, str]
    capacity: dict[str, int]
    seats: list[dict]


def _as_utc(moment: datetime) -> datetime:
    if moment.tzinfo is None:
        return moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def _wall_time(moment: datetime, tz_name: str) -> str:
    local = _as_utc(moment).astimezone(ZoneInfo(tz_name))
    return local.strftime("%Y-%m-%dT%H:%M:%S")


def _to_utc(value: datetime, tz_name: str) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=ZoneInfo(tz_name)).astimezone(timezone.utc)
    return value.astimezone(timezone.utc)


def _city(db: Session, city_id: int, label: str) -> City:
    city = db.get(City, city_id)
    if city is None:
        raise InventoryError(f"Choose a {label} city that exists", 404)
    return city


def _confirmed_count(db: Session, schedule_id: int) -> int:
    return int(
        db.scalar(
            select(func.count())
            .select_from(Booking)
            .where(Booking.schedule_id == schedule_id, Booking.status == "confirmed")
        )
        or 0
    )


def ensure_mutable(db: Session, schedule_id: int) -> None:
    if _confirmed_count(db, schedule_id):
        raise InventoryError(
            "This schedule has confirmed bookings. Cancel those tickets from Bookings before changing or cancelling it.",
            409,
        )


def build_seats(layout, allowed: set[str]) -> list[dict]:
    columns: list[str] = []
    for raw in layout.columns:
        label = raw.strip().upper()
        if not label or not label.isalnum() or len(label) > 2:
            raise InventoryError("Each seat column must be 1 or 2 letters or numbers")
        if label in columns:
            raise InventoryError("Seat columns must be unique")
        columns.append(label)

    covered = [False] * (layout.rows + 1)
    for section in layout.sections:
        if section.seat_class not in allowed:
            names = ", ".join(sorted(allowed))
            raise InventoryError(f"Seat class must be one of: {names}")
        if section.from_row > section.to_row or section.to_row > layout.rows:
            raise InventoryError("Each seat section must sit inside the row range without reversing")
        for row in range(section.from_row, section.to_row + 1):
            if covered[row]:
                raise InventoryError(f"Row {row} is assigned to more than one seat class")
            covered[row] = True

    missing = [row for row in range(1, layout.rows + 1) if not covered[row]]
    if missing:
        preview = ", ".join(str(row) for row in missing[:8])
        raise InventoryError(f"Assign every row to a seat class. Missing rows: {preview}")

    seats: list[dict] = []
    for section in layout.sections:
        for row in range(section.from_row, section.to_row + 1):
            for index, label in enumerate(columns):
                seats.append(
                    {
                        "row_number": row,
                        "column_label": label,
                        "column_index": index,
                        "seat_number": f"{row}{label}",
                        "seat_class": section.seat_class,
                    }
                )
    return seats


def _money(prices: dict[str, Decimal], used_classes: set[str], allowed: set[str]) -> dict[str, str]:
    unknown = sorted(set(prices) - allowed)
    if unknown:
        raise InventoryError(f"Unknown price: {', '.join(unknown)}")
    extra = sorted(set(prices) - used_classes)
    if extra:
        raise InventoryError(f"Remove the price for {extra[0]} or add seats in that class")
    stored: dict[str, str] = {}
    for seat_class in sorted(used_classes):
        amount = prices.get(seat_class)
        if amount is None:
            raise InventoryError(f"Set a price for {seat_class}")
        if amount != amount.quantize(Decimal("0.01")):
            raise InventoryError("Prices can have at most 2 decimal places")
        if amount <= 0:
            raise InventoryError(f"The {seat_class} price must be greater than 0")
        if amount > Decimal("1000000"):
            raise InventoryError("A price cannot be higher than 1000000")
        stored[seat_class] = format(amount.quantize(Decimal("0.01")), "f")
    return stored


def _points(points) -> list[dict]:
    return [{"name": point.name, "time_local": point.time_local} for point in points]


def normalize(payload: ScheduleWrite, origin: City, destination: City) -> NormalizedSchedule:
    if origin.id == destination.id:
        raise InventoryError("Departure and destination must be different cities")

    departure_at = _to_utc(payload.departure_local, origin.timezone)
    arrival_at = _to_utc(payload.arrival_local, destination.timezone)
    if arrival_at <= departure_at:
        raise InventoryError("Arrival must be after departure")

    if payload.schedule_type == "flight":
        allowed = set(FLIGHT_CLASSES)
        flight_number = (payload.flight_number or "").strip().upper()
        airline_name = (payload.airline_name or "").strip()
        if not flight_number:
            raise InventoryError("Enter a flight number")
        if not airline_name:
            raise InventoryError("Enter an airline name")
        if payload.operator_name or payload.bus_type or payload.boarding_points or payload.drop_points:
            raise InventoryError("Flights do not use a bus operator, bus type, or boarding points")
        operator_name = None
        bus_type = None
        boarding_points: list[dict] = []
        drop_points: list[dict] = []
    else:
        allowed = set(BUS_CLASSES)
        operator_name = (payload.operator_name or "").strip()
        if not operator_name:
            raise InventoryError("Enter a bus operator")
        if payload.bus_type is None:
            raise InventoryError("Choose a bus type")
        if payload.flight_number or payload.airline_name:
            raise InventoryError("Buses do not use a flight number or airline name")
        if len(payload.boarding_points) < 1:
            raise InventoryError("Add at least one boarding point")
        if len(payload.drop_points) < 1:
            raise InventoryError("Add at least one drop point")
        flight_number = None
        airline_name = None
        bus_type = payload.bus_type
        boarding_points = _points(payload.boarding_points)
        drop_points = _points(payload.drop_points)

    seats = build_seats(payload.layout, allowed)
    used = {seat["seat_class"] for seat in seats}
    if payload.schedule_type == "bus":
        if bus_type == "seater" and used != {"seater"}:
            raise InventoryError("A seater bus can only contain seater seats")
        if bus_type == "sleeper" and used != {"sleeper"}:
            raise InventoryError("A sleeper bus can only contain sleeper seats")
        if bus_type == "seater_sleeper" and used != {"seater", "sleeper"}:
            raise InventoryError("A seater and sleeper bus needs both seat types")

    capacity = {seat_class: sum(1 for seat in seats if seat["seat_class"] == seat_class) for seat_class in used}
    prices = _money(payload.prices, used, allowed)

    return NormalizedSchedule(
        schedule_type=payload.schedule_type,
        origin_city_id=origin.id,
        destination_city_id=destination.id,
        departure_at=departure_at,
        arrival_at=arrival_at,
        flight_number=flight_number,
        airline_name=airline_name,
        operator_name=operator_name,
        bus_type=bus_type,
        boarding_points=boarding_points,
        drop_points=drop_points,
        prices=prices,
        capacity=capacity,
        seats=seats,
    )


def _apply(schedule: Schedule, normalized: NormalizedSchedule) -> None:
    schedule.schedule_type = normalized.schedule_type
    schedule.origin_city_id = normalized.origin_city_id
    schedule.destination_city_id = normalized.destination_city_id
    schedule.departure_at = normalized.departure_at
    schedule.arrival_at = normalized.arrival_at
    schedule.flight_number = normalized.flight_number
    schedule.airline_name = normalized.airline_name
    schedule.operator_name = normalized.operator_name
    schedule.bus_type = normalized.bus_type
    schedule.boarding_points = normalized.boarding_points
    schedule.drop_points = normalized.drop_points
    schedule.prices = normalized.prices
    schedule.capacity = normalized.capacity
    schedule.updated_at = datetime.now(timezone.utc)


def _replace_seats(db: Session, schedule: Schedule, seats: list[dict]) -> None:
    schedule.seats.clear()
    db.flush()
    for seat in seats:
        schedule.seats.append(Seat(**seat))


def derive_layout(seats: list[Seat]) -> LayoutOut:
    ordered = sorted(seats, key=lambda seat: (seat.row_number, seat.column_index))
    rows = max(seat.row_number for seat in ordered)
    columns: list[str] = []
    row_class: dict[int, str] = {}
    for seat in ordered:
        if seat.column_label not in columns:
            columns.append(seat.column_label)
        row_class[seat.row_number] = seat.seat_class
    sections: list[SectionIn] = []
    start = 1
    current = row_class[1]
    for row in range(2, rows + 1):
        if row_class[row] != current:
            sections.append(SectionIn(seat_class=current, from_row=start, to_row=row - 1))
            start = row
            current = row_class[row]
    sections.append(SectionIn(seat_class=current, from_row=start, to_row=rows))
    return LayoutOut(rows=rows, columns=columns, sections=sections)


def _city_dict(city: City) -> dict:
    return {"id": city.id, "name": city.name, "code": city.code, "timezone": city.timezone}


def _seat_dict(seat: Seat) -> dict:
    return {
        "id": seat.id,
        "seat_number": seat.seat_number,
        "row_number": seat.row_number,
        "column_label": seat.column_label,
        "column_index": seat.column_index,
        "seat_class": seat.seat_class,
    }


def serialize(schedule: Schedule, include_seats: bool) -> ScheduleOut | ScheduleListItem:
    origin = schedule.origin_city
    destination = schedule.destination_city
    seats = sorted(schedule.seats, key=lambda seat: (seat.row_number, seat.column_index))
    payload = {
        "id": schedule.id,
        "schedule_type": schedule.schedule_type,
        "status": schedule.status,
        "origin_city": _city_dict(origin),
        "destination_city": _city_dict(destination),
        "departure_at": _as_utc(schedule.departure_at),
        "arrival_at": _as_utc(schedule.arrival_at),
        "departure_local": _wall_time(schedule.departure_at, origin.timezone),
        "arrival_local": _wall_time(schedule.arrival_at, destination.timezone),
        "origin_timezone": origin.timezone,
        "destination_timezone": destination.timezone,
        "flight_number": schedule.flight_number,
        "airline_name": schedule.airline_name,
        "operator_name": schedule.operator_name,
        "bus_type": schedule.bus_type,
        "boarding_points": schedule.boarding_points or [],
        "drop_points": schedule.drop_points or [],
        "prices": {key: str(value) for key, value in (schedule.prices or {}).items()},
        "capacity": {key: int(value) for key, value in (schedule.capacity or {}).items()},
    }
    if include_seats:
        payload["layout"] = derive_layout(seats).model_dump()
        payload["seats"] = [_seat_dict(seat) for seat in seats]
        return ScheduleOut.model_validate(payload)
    return ScheduleListItem.model_validate(payload)


def create_schedule(db: Session, payload: ScheduleWrite) -> dict:
    origin = _city(db, payload.origin_city_id, "departure")
    destination = _city(db, payload.destination_city_id, "destination")
    normalized = normalize(payload, origin, destination)
    schedule = Schedule(status="draft")
    _apply(schedule, normalized)
    db.add(schedule)
    db.flush()
    _replace_seats(db, schedule, normalized.seats)
    db.commit()
    db.refresh(schedule)
    return serialize(schedule, include_seats=True)


def update_schedule(db: Session, schedule_id: int, payload: ScheduleWrite) -> dict:
    from app.services.holds import ensure_editable

    schedule = db.scalar(select(Schedule).where(Schedule.id == schedule_id).with_for_update(of=Schedule))
    if schedule is None:
        raise InventoryError("Schedule not found", 404)
    ensure_mutable(db, schedule.id)
    ensure_editable(db, schedule.id)
    if payload.schedule_type != schedule.schedule_type:
        raise InventoryError("A flight cannot be changed into a bus, or the other way around")
    origin = _city(db, payload.origin_city_id, "departure")
    destination = _city(db, payload.destination_city_id, "destination")
    normalized = normalize(payload, origin, destination)
    _apply(schedule, normalized)
    _replace_seats(db, schedule, normalized.seats)
    db.commit()
    db.refresh(schedule)
    return serialize(schedule, include_seats=True)


def publish_schedule(db: Session, schedule_id: int) -> dict:
    schedule = db.get(Schedule, schedule_id)
    if schedule is None:
        raise InventoryError("Schedule not found", 404)
    ensure_mutable(db, schedule.id)
    if schedule.status == "published":
        return serialize(schedule, include_seats=True)
    if not schedule.seats or not schedule.prices:
        raise InventoryError("Add a seat layout and prices before publishing")
    schedule.status = "published"
    schedule.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(schedule)
    return serialize(schedule, include_seats=True)


def cancel_schedule(db: Session, schedule_id: int) -> dict:
    from app.services.holds import release_holds_for_schedule

    schedule = db.scalar(select(Schedule).where(Schedule.id == schedule_id).with_for_update(of=Schedule))
    if schedule is None:
        raise InventoryError("Schedule not found", 404)
    if schedule.status == "cancelled":
        raise InventoryError("This schedule is already cancelled")
    ensure_mutable(db, schedule.id)
    release_holds_for_schedule(db, schedule.id)
    schedule.status = "cancelled"
    schedule.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(schedule)
    return serialize(schedule, include_seats=True)


def refuse_delete(db: Session, schedule_id: int) -> None:
    schedule = db.get(Schedule, schedule_id)
    if schedule is None:
        raise InventoryError("Schedule not found", 404)
    if _confirmed_count(db, schedule.id):
        raise InventoryError(
            "This schedule has confirmed bookings. Handle those bookings before it can be removed. Schedules are cancelled, not deleted.",
            409,
        )
    raise InventoryError("Schedules cannot be deleted. Cancel the schedule instead.", 409)


def get_schedule(db: Session, schedule_id: int, *, admin: bool) -> dict:
    schedule = db.get(Schedule, schedule_id)
    if schedule is None or (not admin and schedule.status != "published"):
        raise InventoryError("Schedule not found", 404)
    return serialize(schedule, include_seats=True)


def list_schedules(
    db: Session,
    *,
    admin: bool,
    schedule_type: str | None = None,
    status: str | None = None,
    origin_city_id: int | None = None,
    destination_city_id: int | None = None,
    journey_date: date | None = None,
) -> list[dict]:
    origin = aliased(City)
    stmt = select(Schedule).join(origin, Schedule.origin_city_id == origin.id)
    if admin:
        if status:
            stmt = stmt.where(Schedule.status == status)
    else:
        stmt = stmt.where(Schedule.status == "published")
    if schedule_type:
        stmt = stmt.where(Schedule.schedule_type == schedule_type)
    if origin_city_id:
        stmt = stmt.where(Schedule.origin_city_id == origin_city_id)
    if destination_city_id:
        stmt = stmt.where(Schedule.destination_city_id == destination_city_id)
    if journey_date is not None:
        local_date = cast(func.timezone(origin.timezone, Schedule.departure_at), Date)
        stmt = stmt.where(local_date == journey_date)
    stmt = stmt.order_by(Schedule.departure_at.asc(), Schedule.id.asc())
    schedules = db.scalars(stmt).unique().all()
    from app.services.holds import open_seat_counts

    counts = open_seat_counts(db, [schedule.id for schedule in schedules])
    items = []
    for schedule in schedules:
        item = serialize(schedule, include_seats=False)
        available = counts.get(schedule.id)
        if available is None:
            available = sum(int(value) for value in (schedule.capacity or {}).values())
        items.append(item.model_copy(update={"seats_available": available}))
    return items


def validate_timezone(name: str) -> None:
    try:
        ZoneInfo(name)
    except ZoneInfoNotFoundError as exc:
        raise InventoryError("Enter a valid IANA timezone, such as America/New_York") from exc
