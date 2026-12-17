import base64
import hashlib
import hmac
import json
import secrets
import time
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal

import stripe
from pydantic import ValidationError
from sqlalchemy import and_, delete, exists, or_, select, update
from sqlalchemy.orm import Session

from app.config import settings
from app.deps import BookingActor, as_actor
from app.models import Booking, Payment, Refund, SeatLock, User, utcnow
from app.schemas import CardCheckoutIn, WebhookIn
from app.services.holds import booking_snapshot, create_hold, expire_due_holds, release_hold
from app.services.schedules import InventoryError


def sign_webhook(body: bytes) -> str:
    return hmac.new(settings.payment_webhook_secret.encode(), body, hashlib.sha256).hexdigest()


def _money(amount: Decimal) -> str:
    return format(Decimal(amount).quantize(Decimal("0.01")), "f")


STRIPE_SESSION_SECONDS = 31 * 60


def _checkout(payment: Payment, booking: Booking, checkout_url: str | None = None) -> dict:
    if booking.expires_at is None:
        raise InventoryError("This hold has no expiry", 500)
    return {
        "provider_ref": payment.provider_ref,
        "amount": _money(payment.amount),
        "currency": payment.currency,
        "booking_code": booking.booking_code,
        "expires_at": booking.expires_at,
        "checkout_url": checkout_url,
    }


def _cents(amount: Decimal) -> int:
    return int((Decimal(amount) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _public_origin() -> str:
    origin = settings.cors_origins.split(",")[0].strip().rstrip("/")
    return origin or "http://localhost:5173"


def _extend_hold(db: Session, booking: Booking, expires_at_unix: int) -> None:
    hold_until = datetime.fromtimestamp(expires_at_unix, tz=timezone.utc)
    if booking.expires_at is None or booking.expires_at < hold_until:
        booking.expires_at = hold_until
        db.execute(update(SeatLock).where(SeatLock.booking_id == booking.id).values(expires_at=hold_until))


def send_card_refund(payment_intent: str, amount: Decimal, idempotency_key: str) -> None:
    """Send a refund through Stripe. The caller decides what happens if this raises."""
    if not settings.stripe_secret_key:
        raise InventoryError("Card refunds are not configured", 503)
    stripe.api_key = settings.stripe_secret_key
    try:
        stripe.Refund.create(payment_intent=payment_intent, amount=_cents(amount), idempotency_key=idempotency_key)
    except stripe.StripeError as exc:
        raise InventoryError("The refund could not be sent to the card", 502) from exc


def _stripe_refund(payment_intent: str | None, event_id: str) -> None:
    if not payment_intent or not settings.stripe_secret_key:
        return
    stripe.api_key = settings.stripe_secret_key
    try:
        stripe.Refund.create(payment_intent=payment_intent, idempotency_key=f"late-{event_id}")
    except stripe.InvalidRequestError:
        return


def _attach_stripe_session(db: Session, payment: Payment, booking: Booking) -> str | None:
    if not settings.stripe_secret_key:
        return None
    if payment.currency.upper() != "USD":
        raise InventoryError("Card checkout is available for USD fares", 400)
    stripe.api_key = settings.stripe_secret_key
    if payment.stripe_session_id:
        current = stripe.checkout.Session.retrieve(payment.stripe_session_id)
        if current.get("status") == "open" and current.get("url"):
            _extend_hold(db, booking, int(current["expires_at"]))
            db.commit()
            return current["url"]
    expires_at_unix = int(time.time()) + STRIPE_SESSION_SECONDS
    try:
        session = stripe.checkout.Session.create(
            mode="payment",
            client_reference_id=payment.provider_ref,
            metadata={"provider_ref": payment.provider_ref, "booking_code": booking.booking_code},
            line_items=[
                {
                    "quantity": 1,
                    "price_data": {
                        "currency": "usd",
                        "unit_amount": _cents(payment.amount),
                        "product_data": {"name": f"Fly ticket {booking.booking_code}"},
                    },
                }
            ],
            success_url=f"{_public_origin()}/app/payments/return?ref={payment.provider_ref}",
            cancel_url=f"{_public_origin()}/app/trips/{booking.schedule_id}",
            expires_at=expires_at_unix,
        )
    except stripe.StripeError as exc:
        raise InventoryError("Card checkout could not be started", 502) from exc
    payment.stripe_session_id = session["id"]
    _extend_hold(db, booking, expires_at_unix)
    db.commit()
    return session["url"]


def ticket_token(snapshot: dict) -> str:
    payload = {
        "code": snapshot["booking_code"],
        "seats": [seat["seat_number"] for seat in snapshot["seats"]],
        "total": snapshot["total"],
        "v": 1,
    }
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode()
    body = base64.urlsafe_b64encode(raw).decode().rstrip("=")
    signature = hmac.new(settings.ticket_secret.encode(), body.encode(), hashlib.sha256).hexdigest()
    return f"{body}.{signature}"


def ticket_for(db: Session, booking: Booking) -> dict:
    snapshot = booking_snapshot(db, booking)
    confirmed = booking.status == "confirmed"
    refund = db.scalar(select(Refund).where(Refund.booking_id == booking.id).order_by(Refund.id.desc()))
    return {
        "booking_code": snapshot["booking_code"],
        "status": booking.status if booking.status in ("confirmed", "cancelled", "refunded") else "confirmed",
        "total": snapshot["total"],
        "seats": snapshot["seats"],
        "boarding_point": snapshot["boarding_point"],
        "drop_point": snapshot["drop_point"],
        "guest_name": booking.guest_name,
        "guest_email": booking.guest_email,
        "trip": snapshot["trip"],
        "qr_token": ticket_token(snapshot) if confirmed else "",
        "refund_status": refund.status if refund is not None else "none",
        "refund_amount": _money(refund.amount) if refund is not None else "0.00",
        "refund_provider_ref": None,
    }


def start_checkout(
    db: Session,
    actor: BookingActor | User,
    booking_id: int,
    guest_name: str | None = None,
    guest_email: str | None = None,
    *,
    attach_session: bool = True,
) -> dict:
    actor = as_actor(actor)
    if expire_due_holds(db):
        db.commit()
    booking = db.scalar(select(Booking).where(Booking.id == booking_id).with_for_update(of=Booking))
    if booking is None or not actor.owns_booking(booking):
        raise InventoryError("Hold not found", 404)
    moment = utcnow()
    if booking.expires_at is None or booking.expires_at <= moment or booking.status not in ("hold", "pending_payment"):
        raise InventoryError("This hold is no longer active", 400)
    if actor.user is None:
        if guest_name is not None:
            booking.guest_name = guest_name
        if guest_email is not None:
            booking.guest_email = guest_email
    existing = db.scalar(
        select(Payment)
        .where(Payment.booking_id == booking.id, Payment.status == "pending")
        .order_by(Payment.id.desc())
    )
    if booking.status == "pending_payment" and existing is not None:
        checkout_url = _attach_stripe_session(db, existing, booking) if attach_session else None
        return _checkout(existing, booking, checkout_url)
    if booking.status != "hold":
        raise InventoryError("This hold is no longer active", 400)
    snapshot = booking_snapshot(db, booking)
    payment = Payment(
        booking_id=booking.id,
        user_id=actor.user_id,
        amount=Decimal(snapshot["total"]),
        currency="USD",
        status="pending",
        provider_ref="PAY" + secrets.token_hex(6).upper(),
    )
    booking.status = "pending_payment"
    db.add(payment)
    db.commit()
    db.refresh(payment)
    checkout_url = _attach_stripe_session(db, payment, booking) if attach_session else None
    return _checkout(payment, booking, checkout_url)


def _confirm_paid(db: Session, payment: Payment, booking: Booking, event_id: str) -> dict:
    payment.status = "succeeded"
    payment.gateway_event_id = event_id
    payment.confirmed_at = utcnow()
    booking.status = "confirmed"
    db.execute(update(SeatLock).where(SeatLock.booking_id == booking.id).values(expires_at=None))
    from app.services.aftersales import audit, notify

    audit(
        db,
        actor_id=booking.user_id,
        action="payment_confirmed",
        booking_code=booking.booking_code,
        summary=f"Payment confirmed for {booking.booking_code}.",
    )
    if booking.user_id is not None:
        notify(
            db,
            user_id=booking.user_id,
            title="Ticket confirmed",
            body=f"Booking {booking.booking_code} is confirmed for USD {_money(payment.amount)}.",
        )
    db.commit()
    db.refresh(booking)
    return {"status": "succeeded", "booking_code": booking.booking_code, "ticket": ticket_for(db, booking)}


def apply_webhook(db: Session, body: bytes, signature: str) -> dict:
    expected = sign_webhook(body)
    if not signature or not hmac.compare_digest(expected, signature.strip()):
        raise InventoryError("Payment notification could not be verified", 401)
    try:
        data = WebhookIn.model_validate(json.loads(body))
    except (json.JSONDecodeError, ValidationError, UnicodeError) as exc:
        raise InventoryError("Payment notification could not be read", 400) from exc
    if data.currency.upper() != "USD":
        raise InventoryError("Payments are in USD", 400)

    payment = db.scalar(select(Payment).where(Payment.provider_ref == data.provider_ref).with_for_update(of=Payment))
    if payment is None:
        raise InventoryError("Payment not found", 404)
    booking = db.scalar(select(Booking).where(Booking.id == payment.booking_id).with_for_update(of=Booking))
    if booking is None:
        raise InventoryError("Payment not found", 404)

    if payment.gateway_event_id == data.event_id:
        if payment.status == "succeeded" and data.status == "succeeded" and booking.status == "confirmed":
            return {"status": "succeeded", "booking_code": booking.booking_code, "ticket": ticket_for(db, booking)}
        if payment.status == "failed" and data.status == "failed":
            return {"status": "failed", "booking_code": booking.booking_code, "ticket": None}
        raise InventoryError("This payment notification was already processed", 409)

    if payment.status == "succeeded" and booking.status == "confirmed" and data.status == "succeeded":
        return {"status": "succeeded", "booking_code": booking.booking_code, "ticket": ticket_for(db, booking)}

    try:
        paid = Decimal(data.amount)
    except Exception as exc:
        raise InventoryError("The payment amount does not match the held fare", 400) from exc
    if paid.quantize(Decimal("0.01")) != Decimal(payment.amount).quantize(Decimal("0.01")):
        raise InventoryError("The payment amount does not match the held fare", 400)

    moment = utcnow()
    if booking.status != "pending_payment" or booking.expires_at is None or booking.expires_at <= moment:
        if booking.status == "pending_payment":
            booking.status = "expired"
            payment.status = "expired"
            db.execute(delete(SeatLock).where(SeatLock.booking_id == booking.id))
            db.commit()
        raise InventoryError("This payment is no longer open", 409)

    if data.status == "failed":
        payment.status = "failed"
        payment.gateway_event_id = data.event_id
        booking.status = "hold"
        db.commit()
        return {"status": "failed", "booking_code": booking.booking_code, "ticket": None}

    return _confirm_paid(db, payment, booking, data.event_id)


def demo_checkout(db: Session, actor: BookingActor | User, provider_ref: str) -> dict:
    actor = as_actor(actor)
    if not settings.payment_demo:
        raise InventoryError("Demo checkout is turned off", 404)
    payment = db.scalar(select(Payment).where(Payment.provider_ref == provider_ref))
    if payment is None:
        raise InventoryError("Payment not found", 404)
    booking = db.get(Booking, payment.booking_id)
    if booking is None or not actor.owns_booking(booking):
        raise InventoryError("Payment not found", 404)
    if payment.status == "succeeded" and booking.status == "confirmed":
        return {"status": "succeeded", "booking_code": booking.booking_code, "ticket": ticket_for(db, booking)}
    body = json.dumps(
        {
            "amount": _money(payment.amount),
            "currency": payment.currency,
            "event_id": "evt_" + secrets.token_hex(8),
            "provider_ref": payment.provider_ref,
            "status": "succeeded",
        },
        separators=(",", ":"),
        sort_keys=True,
    ).encode()
    return apply_webhook(db, body, sign_webhook(body))


def _luhn_ok(digits: str) -> bool:
    if not (12 <= len(digits) <= 19) or not digits.isdigit():
        return False
    total = 0
    for idx, ch in enumerate(reversed(digits)):
        num = int(ch)
        if idx % 2 == 1:
            num *= 2
            if num > 9:
                num -= 9
        total += num
    return total % 10 == 0


def card_checkout(
    db: Session,
    actor: BookingActor | User,
    provider_ref: str,
    *,
    card_number: str,
    exp_month: int,
    exp_year: int,
    cvc: str,
) -> dict:
    """Confirm a pending booking directly with a card (Stripe PaymentIntent in test/live or demo mode)."""
    actor = as_actor(actor)
    digits = "".join(ch for ch in card_number if ch.isdigit())
    if not _luhn_ok(digits):
        raise InventoryError("Enter a valid card number.", 400)
    if not cvc.isdigit() or len(cvc) not in (3, 4):
        raise InventoryError("Enter a valid card security code.", 400)
    full_year = 2000 + exp_year if exp_year < 100 else exp_year
    now_dt = utcnow()
    if (full_year, exp_month) < (now_dt.year, now_dt.month):
        raise InventoryError("This card is expired.", 400)

    payment, booking = _load_open_payment(db, provider_ref)
    if not actor.owns_booking(booking):
        raise InventoryError("Payment not found", 404)
    if payment.status == "succeeded" and booking.status == "confirmed":
        return {"status": "succeeded", "booking_code": booking.booking_code, "ticket": ticket_for(db, booking)}
    if booking.status != "pending_payment" or booking.expires_at is None or booking.expires_at <= now_dt:
        raise InventoryError("This hold is no longer active.", 409)

    if settings.stripe_secret_key:
        stripe.api_key = settings.stripe_secret_key
        try:
            if settings.stripe_secret_key.startswith("sk_test_") and digits.startswith(("424242", "400005", "555555")):
                pm_token = "pm_card_mastercard" if digits.startswith("5") else "pm_card_visa"
            else:
                pm = stripe.PaymentMethod.create(
                    type="card",
                    card={
                        "number": digits,
                        "exp_month": exp_month,
                        "exp_year": full_year,
                        "cvc": cvc,
                    },
                )
                pm_token = pm["id"]
            intent = stripe.PaymentIntent.create(
                amount=_cents(Decimal(payment.amount)),
                currency=(payment.currency or "USD").lower(),
                payment_method=pm_token,
                confirm=True,
                automatic_payment_methods={"enabled": True, "allow_redirects": "never"},
                metadata={"provider_ref": payment.provider_ref, "booking_code": booking.booking_code},
            )
        except stripe.StripeError as exc:
            raise InventoryError(str(getattr(exc, "user_message", None) or exc), 402) from exc

        if intent.get("status") != "succeeded":
            raise InventoryError("The card payment could not be confirmed.", 402)
        payment.stripe_payment_intent_id = intent["id"]
        return _confirm_paid(db, payment, booking, f"pi_{intent['id']}")

    if settings.payment_demo:
        return demo_checkout(db, actor, provider_ref)

    raise InventoryError("Card checkout is not configured.", 503)


def guest_checkout(
    db: Session,
    *,
    guest_token: str | None,
    schedule_id: int,
    seat_ids: list[int],
    boarding_point: str | None = None,
    drop_point: str | None = None,
    guest_name: str | None = None,
    guest_email: str | None = None,
    card: CardCheckoutIn | None = None,
    confirm_demo: bool = False,
) -> dict:
    """Hold seats and start or complete guest checkout in a single API call."""
    hold = create_hold(
        db,
        BookingActor(guest_token=guest_token),
        schedule_id,
        seat_ids,
        boarding_point,
        drop_point,
        guest_name,
        guest_email,
    )
    resolved_token = hold["guest_token"]
    if not resolved_token:
        raise InventoryError("Guest session could not be created", 500)
    guest_actor = BookingActor(guest_token=resolved_token)
    attach_session = card is None and bool(settings.stripe_secret_key)
    try:
        checkout = start_checkout(
            db,
            guest_actor,
            hold["id"],
            guest_name,
            guest_email,
            attach_session=attach_session,
        )
        ticket = None
        status = "pending"
        if card is not None:
            result = card_checkout(
                db,
                guest_actor,
                checkout["provider_ref"],
                card_number=card.card_number,
                exp_month=card.exp_month,
                exp_year=card.exp_year,
                cvc=card.cvc,
            )
            status = result["status"]
            ticket = result["ticket"]
        elif confirm_demo and not settings.stripe_secret_key:
            result = demo_checkout(db, guest_actor, checkout["provider_ref"])
            status = result["status"]
            ticket = result["ticket"]
    except Exception:
        try:
            release_hold(db, guest_actor, hold["id"])
        except Exception:
            db.rollback()
        raise

    return {
        "status": status,
        "booking_id": hold["id"],
        "booking_code": checkout["booking_code"],
        "provider_ref": checkout["provider_ref"],
        "amount": checkout["amount"],
        "currency": checkout["currency"],
        "expires_at": checkout["expires_at"],
        "guest_token": resolved_token,
        "checkout_url": checkout["checkout_url"],
        "ticket": ticket,
    }


def _payment_view(payment: Payment, booking: Booking) -> dict:
    return {
        "provider_ref": payment.provider_ref,
        "status": payment.status,
        "booking_code": booking.booking_code,
        "booking_status": booking.status,
    }


def _load_open_payment(db: Session, provider_ref: str) -> tuple[Payment, Booking]:
    payment = db.scalar(select(Payment).where(Payment.provider_ref == provider_ref).with_for_update(of=Payment))
    if payment is None:
        raise InventoryError("Payment not found", 404)
    booking = db.scalar(select(Booking).where(Booking.id == payment.booking_id).with_for_update(of=Booking))
    if booking is None:
        raise InventoryError("Payment not found", 404)
    return payment, booking


def payment_status(db: Session, actor: BookingActor | User, provider_ref: str) -> dict:
    actor = as_actor(actor)
    payment, booking = _load_open_payment(db, provider_ref)
    if not actor.owns_booking(booking):
        raise InventoryError("Payment not found", 404)
    if (
        payment.status == "pending"
        and payment.stripe_session_id
        and settings.stripe_secret_key
    ):
        stripe.api_key = settings.stripe_secret_key
        try:
            session = stripe.checkout.Session.retrieve(payment.stripe_session_id)
        except stripe.StripeError:
            session = None
        if session is not None and session.get("payment_status") == "paid":
            ref = _session_ref(session)
            if ref in (None, payment.provider_ref):
                result = _settle_paid_session(db, payment, booking, session, f"return_{session.get('id') or payment.stripe_session_id}")
                return {
                    "provider_ref": payment.provider_ref,
                    "status": result["status"],
                    "booking_code": booking.booking_code,
                    "booking_status": booking.status,
                }
    return _payment_view(payment, booking)


def _session_ref(session) -> str | None:
    metadata = session.get("metadata") or {}
    return metadata.get("provider_ref") or session.get("client_reference_id")


def _intent_id(session) -> str | None:
    intent = session.get("payment_intent")
    if isinstance(intent, str):
        return intent
    if isinstance(intent, dict):
        return intent.get("id")
    return None


def _settle_paid_session(db: Session, payment: Payment, booking: Booking, session, event_id: str) -> dict:
    """Confirm a session Stripe says is paid, or refund it when the fare or hold does not match."""
    intent = _intent_id(session)
    if intent and payment.stripe_payment_intent_id is None:
        payment.stripe_payment_intent_id = intent
    if payment.gateway_event_id == event_id or (payment.status == "succeeded" and booking.status == "confirmed"):
        if payment.status == "succeeded" and booking.status == "confirmed":
            return {
                "received": True,
                "status": "succeeded",
                "booking_code": booking.booking_code,
                "ticket": ticket_for(db, booking),
            }
        return {"received": True, "status": payment.status, "booking_code": booking.booking_code}

    expected = _cents(Decimal(payment.amount))
    currency = str(session.get("currency") or "").lower()
    mismatch = session.get("amount_total") != expected or currency != "usd"
    moment = utcnow()
    late = booking.status != "pending_payment" or booking.expires_at is None or booking.expires_at <= moment
    if mismatch or late:
        _stripe_refund(intent, event_id)
        payment.gateway_event_id = event_id
        if mismatch and booking.status == "pending_payment" and booking.expires_at and booking.expires_at > moment:
            payment.status = "failed"
            booking.status = "hold"
        elif booking.status == "pending_payment":
            payment.status = "expired" if late else "failed"
            if late:
                booking.status = "expired"
                db.execute(delete(SeatLock).where(SeatLock.booking_id == booking.id))
        from app.services.aftersales import audit, notify

        summary = (
            f"Stripe payment for {booking.booking_code} was refunded because the amount did not match the held fare."
            if mismatch
            else f"Stripe payment for {booking.booking_code} was refunded because the hold had expired."
        )
        audit(db, actor_id=None, action="payment_refunded", booking_code=booking.booking_code, summary=summary)
        if booking.user_id is not None:
            notify(db, user_id=booking.user_id, title="Payment refunded", body=summary)
        db.commit()
        return {"received": True, "status": payment.status, "booking_code": booking.booking_code}
    if intent:
        payment.stripe_payment_intent_id = intent
    result = _confirm_paid(db, payment, booking, event_id)
    result["received"] = True
    return result


def apply_stripe_event(db: Session, event) -> dict:
    """Confirm a paid Checkout Session, or refund it when the hold can no longer be ticketed."""
    session = event["data"]["object"]
    if event["type"] != "checkout.session.completed" or session.get("payment_status") != "paid":
        return {"received": True}
    provider_ref = _session_ref(session)
    if not provider_ref:
        raise InventoryError("Payment not found", 404)
    payment, booking = _load_open_payment(db, provider_ref)
    result = _settle_paid_session(db, payment, booking, session, str(event["id"]))
    return result


def _ticket_clause():
    paid_before = exists().where(Payment.booking_id == Booking.id, Payment.status == "succeeded")
    return or_(
        Booking.status.in_(("confirmed", "refunded")),
        and_(Booking.status == "cancelled", paid_before),
    )


def list_tickets(db: Session, actor: BookingActor | User) -> list[dict]:
    actor = as_actor(actor)
    if actor.user is not None:
        owner_filter = Booking.user_id == actor.user.id
    elif actor.guest_token:
        owner_filter = (Booking.user_id.is_(None)) & (Booking.guest_token == actor.guest_token)
    else:
        return []
    bookings = db.scalars(
        select(Booking)
        .where(owner_filter, _ticket_clause())
        .order_by(Booking.id.desc())
    ).all()
    return [ticket_for(db, booking) for booking in bookings]


def get_ticket(db: Session, actor: BookingActor | User, booking_code: str) -> dict:
    actor = as_actor(actor)
    booking = db.scalar(select(Booking).where(Booking.booking_code == booking_code, _ticket_clause()))
    if booking is None or not actor.owns_booking(booking):
        raise InventoryError("Ticket not found", 404)
    return ticket_for(db, booking)


def lookup_ticket(db: Session, booking_code: str, email: str | None = None) -> dict:
    code = booking_code.strip().upper()
    clean_email = email.strip().lower() if email and email.strip() else None
    booking = db.scalar(select(Booking).where(Booking.booking_code == code, _ticket_clause()))
    if booking is None:
        raise InventoryError("Ticket not found", 404)
    if booking.user_id is not None:
        owner = db.get(User, booking.user_id)
        if owner is None or not clean_email or owner.email.lower() != clean_email:
            raise InventoryError("Ticket not found", 404)
    elif booking.guest_email:
        if not clean_email or booking.guest_email.lower() != clean_email:
            raise InventoryError("Ticket not found", 404)
    return ticket_for(db, booking)


def verify_ticket(db: Session, token: str) -> dict:
    if "." not in token:
        raise InventoryError("This ticket could not be verified", 401)
    body, signature = token.rsplit(".", 1)
    expected = hmac.new(settings.ticket_secret.encode(), body.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature):
        raise InventoryError("This ticket could not be verified", 401)
    padded = body + "=" * (-len(body) % 4)
    try:
        payload = json.loads(base64.urlsafe_b64decode(padded.encode()))
    except (json.JSONDecodeError, ValueError, UnicodeError) as exc:
        raise InventoryError("This ticket could not be verified", 401) from exc
    code = payload.get("code") if isinstance(payload, dict) else None
    booking = db.scalar(select(Booking).where(Booking.booking_code == code)) if isinstance(code, str) else None
    if booking is None or booking.status != "confirmed":
        raise InventoryError("This ticket is not active", 409)
    ticket = ticket_for(db, booking)
    seat_numbers = [seat["seat_number"] for seat in ticket["seats"]]
    if payload.get("total") != ticket["total"] or payload.get("seats") != seat_numbers:
        raise InventoryError("This ticket could not be verified", 401)
    return {
        "valid": True,
        "booking_code": ticket["booking_code"],
        "total": ticket["total"],
        "seats": seat_numbers,
        "origin_code": ticket["trip"]["origin_city"]["code"],
        "destination_code": ticket["trip"]["destination_city"]["code"],
        "departure_local": ticket["trip"]["departure_local"],
    }
