import hmac
import json
import secrets
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.deps import BookingActor, as_actor
from app.models import AuditEvent, Booking, Notice, Payment, Refund, RefundPolicy, Schedule, SeatLock, User, utcnow
from app.schemas import WebhookIn
from app.services.holds import booking_snapshot
from app.services.payments import sign_webhook
from app.services.schedules import InventoryError


def audit(db: Session, *, actor_id: int | None, action: str, summary: str, booking_code: str | None = None) -> None:
    db.add(AuditEvent(actor_user_id=actor_id, action=action, booking_code=booking_code, summary=summary[:300]))


def notify(db: Session, *, user_id: int, title: str, body: str) -> None:
    db.add(Notice(user_id=user_id, title=title[:120], body=body[:400]))


def policy_row(db: Session) -> RefundPolicy:
    policy = db.get(RefundPolicy, 1)
    if policy is None:
        policy = RefundPolicy(id=1, full_hours=24, partial_hours=2, partial_percent=50, updated_at=utcnow())
        db.add(policy)
        db.flush()
    return policy


def policy_out(policy: RefundPolicy) -> dict:
    return {
        "full_hours": policy.full_hours,
        "partial_hours": policy.partial_hours,
        "partial_percent": policy.partial_percent,
    }


def update_policy(db: Session, actor: User, full_hours: int, partial_hours: int, partial_percent: int) -> dict:
    if partial_hours >= full_hours:
        raise InventoryError("The partial-refund window must close before the full-refund window")
    policy = policy_row(db)
    policy.full_hours = full_hours
    policy.partial_hours = partial_hours
    policy.partial_percent = partial_percent
    policy.updated_at = utcnow()
    audit(
        db,
        actor_id=actor.id,
        action="policy_updated",
        summary=f"Refund policy is now {full_hours}h full, {partial_hours}h at {partial_percent}%.",
    )
    db.commit()
    db.refresh(policy)
    return policy_out(policy)


def _money(amount: Decimal) -> str:
    return format(amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP), "f")


def _hours_until(departure_at: datetime) -> float:
    moment = departure_at if departure_at.tzinfo else departure_at.replace(tzinfo=timezone.utc)
    return (moment - utcnow()).total_seconds() / 3600


def quote_cancellation(db: Session, booking: Booking, *, operator: bool) -> dict:
    snapshot = booking_snapshot(db, booking)
    total = Decimal(snapshot["total"])
    policy = policy_row(db)
    if operator:
        return {
            "allowed": True,
            "refund_percent": 100,
            "refund_amount": _money(total),
            "total": _money(total),
            "message": "Operator cancellation refunds the full fare.",
        }
    hours = _hours_until(_departure(db, booking))
    if hours >= policy.full_hours:
        percent = 100
        message = f"Full refund. The departure is at least {policy.full_hours} hours away."
    elif hours >= policy.partial_hours:
        percent = policy.partial_percent
        if percent == 0:
            message = "The ticket can be cancelled. No refund is due this close to departure."
        else:
            message = (
                f"{percent}% refund. The departure is inside {policy.full_hours} hours "
                f"and at least {policy.partial_hours} hours away."
            )
    else:
        return {
            "allowed": False,
            "refund_percent": 0,
            "refund_amount": "0.00",
            "total": _money(total),
            "message": f"This ticket can no longer be cancelled. Cancellation closes {policy.partial_hours} hours before departure.",
        }
    amount = (total * Decimal(percent) / Decimal(100)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return {
        "allowed": True,
        "refund_percent": percent,
        "refund_amount": _money(amount),
        "total": _money(total),
        "message": message,
    }


def _departure(db: Session, booking: Booking):
    schedule = db.get(Schedule, booking.schedule_id)
    if schedule is None:
        raise InventoryError("Schedule not found", 404)
    return schedule.departure_at


def _load_ticket(db: Session, actor: BookingActor | User, booking_code: str, *, operator: bool, lock: bool) -> Booking:
    actor = as_actor(actor)
    stmt = select(Booking).where(Booking.booking_code == booking_code)
    if lock:
        stmt = stmt.with_for_update(of=Booking)
    booking = db.scalar(stmt)
    if booking is None:
        raise InventoryError("Ticket not found", 404)
    if operator:
        if not actor.is_admin:
            raise InventoryError("Admin access is required", 403)
    elif not actor.owns_booking(booking):
        raise InventoryError("Ticket not found", 404)
    return booking


def cancellation_quote(db: Session, actor: BookingActor | User, booking_code: str, *, operator: bool) -> dict:
    booking = _load_ticket(db, actor, booking_code, operator=operator, lock=False)
    if booking.status != "confirmed":
        raise InventoryError("This ticket is not active", 400)
    return quote_cancellation(db, booking, operator=operator)


def request_refund(db: Session, actor: BookingActor | User, booking_code: str) -> dict:
    """A passenger asks for money back. The ticket stays valid until an admin sends the refund."""
    actor = as_actor(actor)
    booking = _load_ticket(db, actor, booking_code, operator=False, lock=True)
    if booking.status != "confirmed":
        raise InventoryError("This ticket is not active", 400)
    existing = db.scalar(select(Refund).where(Refund.booking_id == booking.id, Refund.status.in_(("requested", "pending", "succeeded"))))
    if existing is not None:
        raise InventoryError("A refund is already open for this ticket", 400)
    snapshot = booking_snapshot(db, booking)
    refund = Refund(
        booking_id=booking.id,
        payment_id=None,
        user_id=booking.user_id,
        amount=Decimal(snapshot["total"]),
        currency="USD",
        status="requested",
        provider_ref="RFD" + secrets.token_hex(6).upper(),
    )
    db.add(refund)
    audit(
        db,
        actor_id=actor.user_id,
        action="refund_requested",
        booking_code=booking.booking_code,
        summary=f"The passenger requested a refund for {booking.booking_code}.",
    )
    if booking.user_id is not None:
        notify(
            db,
            user_id=booking.user_id,
            title="Refund requested",
            body=f"Your refund request for {booking.booking_code} is with Fly. The ticket stays valid until the refund is sent.",
        )
    db.commit()
    return {
        "booking_code": booking.booking_code,
        "booking_status": "confirmed",
        "refund_status": "requested",
        "refund_amount": snapshot["total"],
        "provider_ref": None,
        "message": "Your refund request was sent. The ticket stays valid until Fly sends the money.",
    }


def initiate_refund(db: Session, admin: User, booking_code: str, amount_text: str) -> dict:
    """An admin chooses the amount and sends the money. That is what releases the seat."""
    if admin.role != "admin":
        raise InventoryError("Admin access is required", 403)
    booking = _load_ticket(db, admin, booking_code, operator=True, lock=True)
    if booking.status != "confirmed":
        raise InventoryError("This ticket is not active", 400)
    snapshot = booking_snapshot(db, booking)
    total = Decimal(snapshot["total"])
    try:
        amount = Decimal(amount_text)
    except Exception as exc:
        raise InventoryError("Enter the refund amount", 400) from exc
    amount = amount.quantize(Decimal("0.01"))
    if amount <= 0 or amount > total:
        raise InventoryError("The refund must be greater than zero and no more than the fare", 400)
    refund = db.scalar(
        select(Refund).where(Refund.booking_id == booking.id).order_by(Refund.id.desc()).with_for_update(of=Refund)
    )
    if refund is not None and refund.status in ("pending", "succeeded"):
        raise InventoryError("A refund is already in progress for this ticket", 400)
    payment = db.scalar(
        select(Payment).where(Payment.booking_id == booking.id, Payment.status == "succeeded").order_by(Payment.id.desc())
    )
    if refund is None or refund.status == "failed":
        refund = Refund(
            booking_id=booking.id,
            payment_id=payment.id if payment is not None else None,
            user_id=booking.user_id,
            amount=amount,
            currency="USD",
            status="requested",
            provider_ref="RFD" + secrets.token_hex(6).upper(),
        )
        db.add(refund)
        db.flush()
    refund.amount = amount
    refund.payment_id = payment.id if payment is not None else refund.payment_id
    used_card = payment is not None and payment.stripe_payment_intent_id and settings.stripe_secret_key
    if used_card:
        from app.services.payments import send_card_refund

        send_card_refund(payment.stripe_payment_intent_id, amount, f"admin-{refund.provider_ref}")
    db.execute(delete(SeatLock).where(SeatLock.booking_id == booking.id))
    booking.status = "cancelled"
    refund.status = "pending"
    audit(
        db,
        actor_id=admin.id,
        action="refund_sent",
        booking_code=booking.booking_code,
        summary=f"An operator sent a refund of USD {_money(amount)} for {booking.booking_code}.",
    )
    if booking.user_id is not None:
        notify(
            db,
            user_id=booking.user_id,
            title="Refund sent",
            body=f"USD {_money(amount)} is being refunded for booking {booking.booking_code}.",
        )
    if used_card:
        refund.status = "succeeded"
        refund.confirmed_at = utcnow()
        booking.status = "refunded"
        db.commit()
        return {
            "booking_code": booking.booking_code,
            "booking_status": "refunded",
            "refund_status": "succeeded",
            "refund_amount": _money(amount),
            "provider_ref": refund.provider_ref,
            "message": "The card refund was sent.",
        }
    db.commit()
    if settings.payment_demo:
        demo_refund(db, admin, refund.provider_ref)
        db.refresh(booking)
        db.refresh(refund)
    return {
        "booking_code": booking.booking_code,
        "booking_status": "refunded" if booking.status == "refunded" else "cancelled",
        "refund_status": refund.status if refund.status in ("requested", "pending", "succeeded", "failed") else "pending",
        "refund_amount": _money(amount),
        "provider_ref": refund.provider_ref,
        "message": "The refund was sent.",
    }


def cancel_ticket(db: Session, actor: BookingActor | User, booking_code: str, *, operator: bool) -> dict:
    actor = as_actor(actor)
    booking = _load_ticket(db, actor, booking_code, operator=operator, lock=True)
    if booking.status != "confirmed":
        raise InventoryError("This ticket is not active", 400)
    quote = quote_cancellation(db, booking, operator=operator)
    if not quote["allowed"]:
        raise InventoryError(quote["message"], 400)
    amount = Decimal(quote["refund_amount"])
    db.execute(delete(SeatLock).where(SeatLock.booking_id == booking.id))
    booking.status = "cancelled"
    provider_ref = None
    refund_status = "none"
    if amount > 0:
        payment = db.scalar(
            select(Payment).where(Payment.booking_id == booking.id, Payment.status == "succeeded").order_by(Payment.id.desc())
        )
        refund = Refund(
            booking_id=booking.id,
            payment_id=payment.id if payment is not None else None,
            user_id=booking.user_id,
            amount=amount,
            currency="USD",
            status="pending",
            provider_ref="RFD" + secrets.token_hex(6).upper(),
        )
        db.add(refund)
        provider_ref = refund.provider_ref
        refund_status = "pending"
    who = "An operator cancelled" if operator else "The passenger cancelled"
    audit(
        db,
        actor_id=actor.user_id,
        action="cancellation_requested",
        booking_code=booking.booking_code,
        summary=f"{who} {booking.booking_code}. Refund due USD {quote['refund_amount']}.",
    )
    if booking.user_id is not None:
        notify(
            db,
            user_id=booking.user_id,
            title="Ticket cancelled",
            body=f"Booking {booking.booking_code} is cancelled. Refund due USD {quote['refund_amount']}.",
        )
    db.commit()
    return {
        "booking_code": booking.booking_code,
        "booking_status": "cancelled",
        "refund_status": refund_status,
        "refund_amount": quote["refund_amount"],
        "provider_ref": provider_ref,
        "message": quote["message"],
    }


def apply_refund_webhook(db: Session, body: bytes, signature: str) -> dict:
    expected = sign_webhook(body)
    if not signature or not hmac.compare_digest(expected, signature.strip()):
        raise InventoryError("Refund notification could not be verified", 401)
    try:
        data = WebhookIn.model_validate(json.loads(body))
    except Exception as exc:
        raise InventoryError("Refund notification could not be read", 400) from exc
    if data.currency.upper() != "USD":
        raise InventoryError("Refunds are in USD", 400)
    refund = db.scalar(select(Refund).where(Refund.provider_ref == data.provider_ref).with_for_update(of=Refund))
    if refund is None:
        raise InventoryError("Refund not found", 404)
    booking = db.scalar(select(Booking).where(Booking.id == refund.booking_id).with_for_update(of=Booking))
    if booking is None:
        raise InventoryError("Refund not found", 404)
    if refund.status == "succeeded":
        return _refund_result(refund, booking)
    if refund.gateway_event_id == data.event_id and refund.status == data.status:
        return _refund_result(refund, booking)
    try:
        paid = Decimal(data.amount)
    except Exception as exc:
        raise InventoryError("The refund amount does not match the cancellation", 400) from exc
    if paid.quantize(Decimal("0.01")) != Decimal(refund.amount).quantize(Decimal("0.01")):
        raise InventoryError("The refund amount does not match the cancellation", 400)
    if booking.status not in ("cancelled", "refunded"):
        raise InventoryError("This refund is no longer open", 409)
    if data.status == "failed":
        refund.status = "failed"
        refund.gateway_event_id = data.event_id
        audit(
            db,
            actor_id=None,
            action="refund_failed",
            booking_code=booking.booking_code,
            summary=f"Refund notification failed for {booking.booking_code}.",
        )
        if booking.user_id is not None:
            notify(db, user_id=booking.user_id, title="Refund not completed", body=f"The refund for {booking.booking_code} was not completed.")
        db.commit()
        return _refund_result(refund, booking)
    refund.status = "succeeded"
    refund.gateway_event_id = data.event_id
    refund.confirmed_at = utcnow()
    booking.status = "refunded"
    audit(
        db,
        actor_id=None,
        action="refund_confirmed",
        booking_code=booking.booking_code,
        summary=f"Refund of USD {_money(refund.amount)} confirmed for {booking.booking_code}.",
    )
    if booking.user_id is not None:
        notify(
            db,
            user_id=booking.user_id,
            title="Refund completed",
            body=f"USD {_money(refund.amount)} was refunded for booking {booking.booking_code}.",
        )
    db.commit()
    db.refresh(booking)
    db.refresh(refund)
    return _refund_result(refund, booking)


def _refund_result(refund: Refund, booking: Booking) -> dict:
    status = "succeeded" if refund.status == "succeeded" else "failed"
    booking_status = "refunded" if booking.status == "refunded" else "cancelled"
    return {
        "status": status,
        "booking_code": booking.booking_code,
        "booking_status": booking_status,
        "refund_amount": _money(Decimal(refund.amount)),
    }


def demo_refund(db: Session, user: User, provider_ref: str) -> dict:
    if not settings.payment_demo:
        raise InventoryError("Demo checkout is turned off", 404)
    refund = db.scalar(select(Refund).where(Refund.provider_ref == provider_ref))
    if refund is None:
        raise InventoryError("Refund not found", 404)
    if user.role != "admin":
        raise InventoryError("Refund not found", 404)
    if refund.status == "succeeded":
        booking = db.get(Booking, refund.booking_id)
        if booking is None:
            raise InventoryError("Refund not found", 404)
        return _refund_result(refund, booking)
    body = json.dumps(
        {
            "amount": _money(Decimal(refund.amount)),
            "currency": refund.currency,
            "event_id": "evt_" + secrets.token_hex(8),
            "provider_ref": refund.provider_ref,
            "status": "succeeded",
        },
        separators=(",", ":"),
        sort_keys=True,
    ).encode()
    return apply_refund_webhook(db, body, sign_webhook(body))


def list_bookings(db: Session, status: str | None) -> list[dict]:
    stmt = select(Booking).order_by(Booking.id.desc()).limit(200)
    if status:
        stmt = stmt.where(Booking.status == status)
    bookings = db.scalars(stmt).all()
    if not bookings:
        return []
    user_ids = {booking.user_id for booking in bookings if booking.user_id is not None}
    users = {user.id: user for user in db.scalars(select(User).where(User.id.in_(user_ids))).all()} if user_ids else {}
    booking_ids = [booking.id for booking in bookings]
    payments = db.scalars(select(Payment).where(Payment.booking_id.in_(booking_ids)).order_by(Payment.id.asc())).all()
    refunds = db.scalars(select(Refund).where(Refund.booking_id.in_(booking_ids)).order_by(Refund.id.asc())).all()
    payment_by_booking = {payment.booking_id: payment.status for payment in payments}
    refund_by_booking = {refund.booking_id: refund.status for refund in refunds}
    rows = []
    for booking in bookings:
        snapshot = booking_snapshot(db, booking)
        customer = users.get(booking.user_id) if booking.user_id is not None else None
        rows.append(
            {
                "booking_code": booking.booking_code,
                "booking_status": booking.status,
                "customer_name": customer.full_name if customer is not None else (booking.guest_name or "Guest"),
                "customer_email": customer.email if customer is not None else (booking.guest_email or "Guest checkout"),
                "schedule_type": snapshot["trip"]["schedule_type"],
                "origin_code": snapshot["trip"]["origin_city"]["code"],
                "destination_code": snapshot["trip"]["destination_city"]["code"],
                "departure_local": snapshot["trip"]["departure_local"],
                "seats": ", ".join(seat["seat_number"] for seat in snapshot["seats"]) or "—",
                "total": snapshot["total"],
                "payment_status": payment_by_booking.get(booking.id, "none"),
                "refund_status": refund_by_booking.get(booking.id, "none"),
            }
        )
    return rows


def list_audit(db: Session) -> list[dict]:
    events = db.scalars(select(AuditEvent).order_by(AuditEvent.id.desc()).limit(40)).all()
    actor_ids = {event.actor_user_id for event in events if event.actor_user_id is not None}
    actors = {user.id: user.full_name for user in db.scalars(select(User).where(User.id.in_(actor_ids))).all()} if actor_ids else {}
    return [
        {
            "id": event.id,
            "action": event.action,
            "actor_name": (
                actors.get(event.actor_user_id, "Payment service")
                if event.actor_user_id is not None
                else ("Guest" if event.action in ("refund_requested", "cancellation_requested") else "Payment service")
            ),
            "booking_code": event.booking_code,
            "summary": event.summary,
            "created_at": event.created_at,
        }
        for event in events
    ]


def list_notices(db: Session, user: User) -> dict:
    items = db.scalars(select(Notice).where(Notice.user_id == user.id).order_by(Notice.id.desc()).limit(30)).all()
    unread = db.scalar(select(func.count()).select_from(Notice).where(Notice.user_id == user.id, Notice.read_at.is_(None))) or 0
    return {
        "unread": int(unread),
        "items": [
            {
                "id": item.id,
                "title": item.title,
                "body": item.body,
                "created_at": item.created_at,
                "read": item.read_at is not None,
            }
            for item in items
        ],
    }


def mark_notices_read(db: Session, user: User) -> dict:
    items = db.scalars(select(Notice).where(Notice.user_id == user.id, Notice.read_at.is_(None))).all()
    moment = utcnow()
    for item in items:
        item.read_at = moment
    db.commit()
    return list_notices(db, user)
