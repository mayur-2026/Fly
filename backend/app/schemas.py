from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, field_validator


class UserOut(BaseModel):
    id: int
    email: str
    full_name: str
    role: Literal["admin", "customer"]

    model_config = {"from_attributes": True}


class RegisterIn(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    full_name: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=8, max_length=128)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        email = value.strip().lower()
        if "@" not in email or email.startswith("@") or email.endswith("@") or " " in email:
            raise ValueError("Enter a valid email address")
        return email

    @field_validator("full_name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        name = value.strip()
        if not name:
            raise ValueError("Enter a name")
        return name


class LoginIn(BaseModel):
    email: str
    password: str

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return value.strip().lower()


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


class CityIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    code: str = Field(min_length=2, max_length=8)
    timezone: str = Field(min_length=1, max_length=64)

    @field_validator("name", "timezone")
    @classmethod
    def strip_text(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("This field is required")
        return text

    @field_validator("code")
    @classmethod
    def normalize_code(cls, value: str) -> str:
        code = value.strip().upper()
        if not code.isalnum():
            raise ValueError("City code must be letters or numbers")
        return code


class CityOut(BaseModel):
    id: int
    name: str
    code: str
    timezone: str

    model_config = {"from_attributes": True}


class StopPointIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    time_local: str | None = None

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        name = value.strip()
        if not name:
            raise ValueError("Enter a stop name")
        return name

    @field_validator("time_local")
    @classmethod
    def check_time(cls, value: str | None) -> str | None:
        if value is None or value.strip() == "":
            return None
        text = value.strip()
        try:
            parsed = datetime.strptime(text, "%H:%M")
        except ValueError as exc:
            raise ValueError("Stop time must be HH:MM") from exc
        return parsed.strftime("%H:%M")


class SectionIn(BaseModel):
    seat_class: str
    from_row: int = Field(ge=1)
    to_row: int = Field(ge=1)


class LayoutIn(BaseModel):
    rows: int = Field(ge=1, le=60)
    columns: list[str] = Field(min_length=1, max_length=10)
    sections: list[SectionIn] = Field(min_length=1)


class ScheduleWrite(BaseModel):
    schedule_type: Literal["flight", "bus"]
    origin_city_id: int
    destination_city_id: int
    departure_local: datetime
    arrival_local: datetime
    flight_number: str | None = None
    airline_name: str | None = None
    operator_name: str | None = None
    bus_type: Literal["seater", "sleeper", "seater_sleeper"] | None = None
    boarding_points: list[StopPointIn] = Field(default_factory=list)
    drop_points: list[StopPointIn] = Field(default_factory=list)
    prices: dict[str, Decimal] = Field(default_factory=dict)
    layout: LayoutIn


class SeatOut(BaseModel):
    id: int
    seat_number: str
    row_number: int
    column_label: str
    column_index: int
    seat_class: str

    model_config = {"from_attributes": True}


class LayoutOut(BaseModel):
    rows: int
    columns: list[str]
    sections: list[SectionIn]


class ScheduleOut(BaseModel):
    id: int
    schedule_type: Literal["flight", "bus"]
    status: Literal["draft", "published", "cancelled"]
    origin_city: CityOut
    destination_city: CityOut
    departure_at: datetime
    arrival_at: datetime
    departure_local: str
    arrival_local: str
    origin_timezone: str
    destination_timezone: str
    flight_number: str | None
    airline_name: str | None
    operator_name: str | None
    bus_type: str | None
    boarding_points: list[StopPointIn]
    drop_points: list[StopPointIn]
    prices: dict[str, str]
    capacity: dict[str, int]
    layout: LayoutOut
    seats: list[SeatOut]


class ScheduleListItem(BaseModel):
    id: int
    schedule_type: Literal["flight", "bus"]
    status: Literal["draft", "published", "cancelled"]
    origin_city: CityOut
    destination_city: CityOut
    departure_at: datetime
    arrival_at: datetime
    departure_local: str
    arrival_local: str
    origin_timezone: str
    destination_timezone: str
    flight_number: str | None
    airline_name: str | None
    operator_name: str | None
    bus_type: str | None
    boarding_points: list[StopPointIn]
    drop_points: list[StopPointIn]
    prices: dict[str, str]
    capacity: dict[str, int]
    seats_available: int = 0


class SummaryOut(BaseModel):
    cities: int
    flights: int
    buses: int
    by_status: dict[str, int]


def _clean_optional_name(value: str | None) -> str | None:
    if value is None:
        return None
    name = value.strip()
    return name or None


def _clean_optional_email(value: str | None) -> str | None:
    if value is None:
        return None
    email = value.strip().lower()
    if not email:
        return None
    if "@" not in email or email.startswith("@") or email.endswith("@") or " " in email:
        raise ValueError("Enter a valid email address")
    return email


class HoldIn(BaseModel):
    schedule_id: int
    seat_ids: list[int] = Field(min_length=1, max_length=6)
    boarding_point: str | None = None
    drop_point: str | None = None
    guest_name: str | None = Field(default=None, max_length=120)
    guest_email: str | None = Field(default=None, max_length=255)

    @field_validator("boarding_point", "drop_point")
    @classmethod
    def strip_stop(cls, value: str | None) -> str | None:
        if value is None:
            return None
        text = value.strip()
        return text or None

    @field_validator("guest_name")
    @classmethod
    def normalize_guest_name(cls, value: str | None) -> str | None:
        return _clean_optional_name(value)

    @field_validator("guest_email")
    @classmethod
    def normalize_guest_email(cls, value: str | None) -> str | None:
        return _clean_optional_email(value)


class HeldSeatOut(BaseModel):
    seat_id: int | None
    seat_number: str
    seat_class: str
    price: str


class HoldTripOut(BaseModel):
    id: int
    schedule_type: Literal["flight", "bus"]
    origin_city: CityOut
    destination_city: CityOut
    departure_local: str
    arrival_local: str
    flight_number: str | None
    airline_name: str | None
    operator_name: str | None
    bus_type: str | None


class HoldOut(BaseModel):
    id: int
    booking_code: str
    status: Literal["hold", "pending_payment", "cancelled", "expired"]
    expires_at: datetime
    boarding_point: str | None
    drop_point: str | None
    guest_token: str | None = None
    total: str
    seats: list[HeldSeatOut]
    trip: HoldTripOut


class CheckoutIn(BaseModel):
    booking_id: int
    guest_name: str | None = Field(default=None, max_length=120)
    guest_email: str | None = Field(default=None, max_length=255)

    @field_validator("guest_name")
    @classmethod
    def normalize_guest_name(cls, value: str | None) -> str | None:
        return _clean_optional_name(value)

    @field_validator("guest_email")
    @classmethod
    def normalize_guest_email(cls, value: str | None) -> str | None:
        return _clean_optional_email(value)


class CheckoutOut(BaseModel):
    provider_ref: str
    amount: str
    currency: str
    booking_code: str
    expires_at: datetime
    checkout_url: str | None = None


class CardCheckoutIn(BaseModel):
    card_number: str = Field(min_length=12, max_length=25)
    exp_month: int = Field(ge=1, le=12)
    exp_year: int = Field(ge=24, le=2099)
    cvc: str = Field(min_length=3, max_length=4)


class GuestCheckoutIn(BaseModel):
    schedule_id: int
    seat_ids: list[int] = Field(min_length=1, max_length=6)
    boarding_point: str | None = None
    drop_point: str | None = None
    guest_name: str | None = Field(default=None, max_length=120)
    guest_email: str | None = Field(default=None, max_length=255)
    card: CardCheckoutIn | None = None
    confirm_demo: bool = False

    @field_validator("boarding_point", "drop_point")
    @classmethod
    def strip_stop(cls, value: str | None) -> str | None:
        if value is None:
            return None
        text = value.strip()
        return text or None

    @field_validator("guest_name")
    @classmethod
    def normalize_guest_name(cls, value: str | None) -> str | None:
        return _clean_optional_name(value)

    @field_validator("guest_email")
    @classmethod
    def normalize_guest_email(cls, value: str | None) -> str | None:
        return _clean_optional_email(value)


class PaymentStatusOut(BaseModel):
    provider_ref: str
    status: Literal["pending", "succeeded", "failed", "expired", "cancelled"]
    booking_code: str
    booking_status: str


class WebhookIn(BaseModel):
    provider_ref: str = Field(min_length=4, max_length=40)
    event_id: str = Field(min_length=4, max_length=80)
    status: Literal["succeeded", "failed"]
    amount: str
    currency: str = "USD"


class TicketOut(BaseModel):
    booking_code: str
    status: Literal["confirmed", "cancelled", "refunded"]
    total: str
    seats: list[HeldSeatOut]
    boarding_point: str | None
    drop_point: str | None
    guest_name: str | None = None
    guest_email: str | None = None
    trip: HoldTripOut
    qr_token: str
    refund_status: Literal["none", "requested", "pending", "succeeded", "failed"] = "none"
    refund_amount: str = "0.00"
    refund_provider_ref: str | None = None


class RefundPolicyOut(BaseModel):
    full_hours: int
    partial_hours: int
    partial_percent: int


class RefundPolicyIn(BaseModel):
    full_hours: int = Field(ge=1, le=8760)
    partial_hours: int = Field(ge=0, le=8759)
    partial_percent: int = Field(ge=0, le=100)


class CancellationQuote(BaseModel):
    allowed: bool
    refund_percent: int
    refund_amount: str
    total: str
    message: str


class CancelResult(BaseModel):
    booking_code: str
    booking_status: Literal["confirmed", "cancelled", "refunded"]
    refund_status: Literal["none", "requested", "pending", "succeeded", "failed"]
    refund_amount: str
    provider_ref: str | None
    message: str


class RefundAmountIn(BaseModel):
    amount: str = Field(min_length=1, max_length=16)


class RefundResultOut(BaseModel):
    status: Literal["succeeded", "failed"]
    booking_code: str
    booking_status: Literal["cancelled", "refunded"]
    refund_amount: str


class AdminBookingOut(BaseModel):
    booking_code: str
    booking_status: str
    customer_name: str
    customer_email: str
    schedule_type: Literal["flight", "bus"]
    origin_code: str
    destination_code: str
    departure_local: str
    seats: str
    total: str
    payment_status: str
    refund_status: str


class AuditOut(BaseModel):
    id: int
    action: str
    actor_name: str
    booking_code: str | None
    summary: str
    created_at: datetime


class NoticeOut(BaseModel):
    id: int
    title: str
    body: str
    created_at: datetime
    read: bool


class NoticeListOut(BaseModel):
    unread: int
    items: list[NoticeOut]


class PaymentResultOut(BaseModel):
    status: Literal["succeeded", "failed"]
    booking_code: str
    ticket: TicketOut | None = None


class GuestCheckoutOut(BaseModel):
    status: Literal["pending", "succeeded"]
    booking_id: int
    booking_code: str
    provider_ref: str
    amount: str
    currency: str
    expires_at: datetime
    guest_token: str
    checkout_url: str | None = None
    ticket: TicketOut | None = None


class TicketCheckOut(BaseModel):
    valid: Literal[True] = True
    booking_code: str
    total: str
    seats: list[str]
    origin_code: str
    destination_code: str
    departure_local: str


class SeatStateOut(SeatOut):
    state: Literal["available", "held", "yours", "booked"]
    price: str


class SeatMapOut(BaseModel):
    schedule_id: int
    seats: list[SeatStateOut]
    your_hold: HoldOut | None
