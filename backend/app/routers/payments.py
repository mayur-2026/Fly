import stripe
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy.orm import Session

from app.config import settings
from app.deps import BookingActor, get_booking_actor, get_db, get_guest_token
from app.schemas import (
    CardCheckoutIn,
    CheckoutIn,
    CheckoutOut,
    GuestCheckoutIn,
    GuestCheckoutOut,
    PaymentResultOut,
    PaymentStatusOut,
    TicketCheckOut,
    TicketOut,
)
from app.services.payments import (
    apply_stripe_event,
    apply_webhook,
    card_checkout,
    demo_checkout,
    get_ticket,
    guest_checkout,
    list_tickets,
    lookup_ticket,
    payment_status,
    start_checkout,
    verify_ticket,
)
from app.services.schedules import InventoryError

router = APIRouter(tags=["payments"])


def _call(action):
    try:
        return action()
    except InventoryError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.post(
    "/guest/checkout",
    response_model=GuestCheckoutOut,
    status_code=201,
    summary="Book and check out as a guest in one call",
)
def checkout_as_guest(
    payload: GuestCheckoutIn,
    response: Response,
    db: Session = Depends(get_db),
    guest_token: str | None = Depends(get_guest_token),
) -> dict:
    result = _call(
        lambda: guest_checkout(
            db,
            guest_token=guest_token,
            schedule_id=payload.schedule_id,
            seat_ids=payload.seat_ids,
            boarding_point=payload.boarding_point,
            drop_point=payload.drop_point,
            guest_name=payload.guest_name,
            guest_email=payload.guest_email,
            card=payload.card,
            confirm_demo=payload.confirm_demo,
        )
    )
    response.headers["X-Guest-Token"] = result["guest_token"]
    return result


@router.post("/payments", response_model=CheckoutOut, status_code=201)
def checkout(
    payload: CheckoutIn,
    db: Session = Depends(get_db),
    actor: BookingActor = Depends(get_booking_actor),
) -> dict:
    return _call(lambda: start_checkout(db, actor, payload.booking_id, payload.guest_name, payload.guest_email))


@router.post("/payments/{provider_ref}/demo", response_model=PaymentResultOut)
def demo(provider_ref: str, db: Session = Depends(get_db), actor: BookingActor = Depends(get_booking_actor)) -> dict:
    return _call(lambda: demo_checkout(db, actor, provider_ref))


@router.post("/payments/{provider_ref}/card", response_model=PaymentResultOut)
def pay_with_card(
    provider_ref: str,
    payload: CardCheckoutIn,
    db: Session = Depends(get_db),
    actor: BookingActor = Depends(get_booking_actor),
) -> dict:
    return _call(
        lambda: card_checkout(
            db,
            actor,
            provider_ref,
            card_number=payload.card_number,
            exp_month=payload.exp_month,
            exp_year=payload.exp_year,
            cvc=payload.cvc,
        )
    )


@router.get("/payments/{provider_ref}", response_model=PaymentStatusOut)
def status(provider_ref: str, db: Session = Depends(get_db), actor: BookingActor = Depends(get_booking_actor)) -> dict:
    return _call(lambda: payment_status(db, actor, provider_ref))


@router.post("/payments/stripe/webhook")
async def stripe_webhook(request: Request, db: Session = Depends(get_db)) -> dict:
    if not settings.stripe_webhook_secret:
        raise HTTPException(status_code=503, detail="Stripe webhook is not configured")
    body = await request.body()
    signature = request.headers.get("stripe-signature", "")
    try:
        event = stripe.Webhook.construct_event(body, signature, settings.stripe_webhook_secret)
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Payment notification could not be verified") from exc
    return _call(lambda: apply_stripe_event(db, event))


@router.post("/payments/webhook", response_model=PaymentResultOut)
async def webhook(request: Request, db: Session = Depends(get_db)) -> dict:
    body = await request.body()
    signature = request.headers.get("x-fly-signature", "")
    return _call(lambda: apply_webhook(db, body, signature))


@router.get("/tickets", response_model=list[TicketOut])
def mine(db: Session = Depends(get_db), actor: BookingActor = Depends(get_booking_actor)) -> list[dict]:
    return _call(lambda: list_tickets(db, actor))


@router.get("/tickets/lookup", response_model=TicketOut)
def find_ticket(booking_code: str, email: str | None = None, db: Session = Depends(get_db)) -> dict:
    return _call(lambda: lookup_ticket(db, booking_code, email))


@router.get("/tickets/verify", response_model=TicketCheckOut)
def check(token: str, db: Session = Depends(get_db)) -> dict:
    return _call(lambda: verify_ticket(db, token))


@router.get("/tickets/{booking_code}", response_model=TicketOut)
def ticket(
    booking_code: str,
    db: Session = Depends(get_db),
    actor: BookingActor = Depends(get_booking_actor),
) -> dict:
    return _call(lambda: get_ticket(db, actor, booking_code))
