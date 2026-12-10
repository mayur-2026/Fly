import stripe
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.config import settings
from app.deps import get_current_user, get_db
from app.models import User
from app.schemas import CheckoutIn, CheckoutOut, PaymentResultOut, PaymentStatusOut, TicketCheckOut, TicketOut
from app.services.payments import (
    apply_stripe_event,
    apply_webhook,
    demo_checkout,
    get_ticket,
    list_tickets,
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


@router.post("/payments", response_model=CheckoutOut, status_code=201)
def checkout(payload: CheckoutIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> dict:
    return _call(lambda: start_checkout(db, user, payload.booking_id))


@router.post("/payments/{provider_ref}/demo", response_model=PaymentResultOut)
def demo(provider_ref: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> dict:
    return _call(lambda: demo_checkout(db, user, provider_ref))


@router.get("/payments/{provider_ref}", response_model=PaymentStatusOut)
def status(provider_ref: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> dict:
    return _call(lambda: payment_status(db, user, provider_ref))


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
def mine(db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> list[dict]:
    return _call(lambda: list_tickets(db, user))


@router.get("/tickets/verify", response_model=TicketCheckOut)
def check(token: str, db: Session = Depends(get_db)) -> dict:
    return _call(lambda: verify_ticket(db, token))


@router.get("/tickets/{booking_code}", response_model=TicketOut)
def ticket(booking_code: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> dict:
    return _call(lambda: get_ticket(db, user, booking_code))
