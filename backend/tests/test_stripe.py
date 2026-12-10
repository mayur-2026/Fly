import hashlib
import hmac
import json
import time
from datetime import timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.config import settings
from app.models import Booking, Payment, utcnow
from tests.conftest import auth
from tests.test_phase3 import _checkout, _hold


def _event(provider_ref: str, amount: int = 450000, event_id: str = "evt_stripe_1") -> dict:
    return {
        "id": event_id,
        "type": "checkout.session.completed",
        "data": {
            "object": {
                "payment_status": "paid",
                "amount_total": amount,
                "currency": "inr",
                "payment_intent": "pi_test_1",
                "client_reference_id": provider_ref,
                "metadata": {"provider_ref": provider_ref},
            }
        },
    }


def _signature(body: bytes, secret: str) -> str:
    timestamp = int(time.time())
    signed = f"{timestamp}.{body.decode()}"
    digest = hmac.new(secret.encode(), signed.encode(), hashlib.sha256).hexdigest()
    return f"t={timestamp},v1={digest}"


def test_checkout_opens_stripe_for_the_held_fare(client: TestClient, db, admin_token: str, monkeypatch):
    monkeypatch.setattr(settings, "stripe_secret_key", "sk_test_example")
    captured: dict = {}

    def fake_create(**kwargs):
        captured.update(kwargs)
        return {"id": "cs_test_123", "url": "https://checkout.stripe.com/c/pay/cs_test_123", "expires_at": kwargs["expires_at"]}

    monkeypatch.setattr("app.services.payments.stripe.checkout.Session.create", fake_create)
    token, hold, _schedule = _hold(client, admin_token, db)
    checkout = _checkout(client, token, hold["id"])
    assert checkout["checkout_url"] == "https://checkout.stripe.com/c/pay/cs_test_123"
    assert checkout["amount"] == "4500.00"
    assert captured["line_items"][0]["price_data"]["unit_amount"] == 450000
    assert captured["line_items"][0]["price_data"]["currency"] == "inr"
    assert captured["metadata"]["provider_ref"] == checkout["provider_ref"]
    assert f"ref={checkout['provider_ref']}" in captured["success_url"]
    payment = db.scalar(select(Payment).where(Payment.provider_ref == checkout["provider_ref"]))
    assert payment is not None
    db.refresh(payment)
    assert payment.stripe_session_id == "cs_test_123"
    booking = db.get(Booking, payment.booking_id)
    assert booking is not None
    db.refresh(booking)
    assert booking.expires_at > utcnow() + timedelta(minutes=20)


def test_stripe_webhook_confirms_matching_paid_session(client: TestClient, db, admin_token: str, monkeypatch):
    secret = "whsec_test"
    monkeypatch.setattr(settings, "stripe_webhook_secret", secret)
    token, hold, _schedule = _hold(client, admin_token, db)
    checkout = _checkout(client, token, hold["id"])
    body = json.dumps(_event(checkout["provider_ref"])).encode()
    forged = client.post("/api/payments/stripe/webhook", content=body, headers={"Stripe-Signature": "t=1,v1=nope"})
    assert forged.status_code == 400

    paid = client.post(
        "/api/payments/stripe/webhook",
        content=body,
        headers={"Stripe-Signature": _signature(body, secret)},
    )
    assert paid.status_code == 200, paid.text
    assert paid.json()["status"] == "succeeded"
    assert paid.json()["ticket"]["booking_code"] == hold["booking_code"]

    again = client.post(
        "/api/payments/stripe/webhook",
        content=body,
        headers={"Stripe-Signature": _signature(body, secret)},
    )
    assert again.status_code == 200
    assert again.json()["ticket"]["booking_code"] == hold["booking_code"]
    payment = db.scalar(select(Payment).where(Payment.provider_ref == checkout["provider_ref"]))
    assert payment is not None
    db.refresh(payment)
    assert payment.stripe_payment_intent_id == "pi_test_1"
    assert payment.status == "succeeded"


def test_stripe_webhook_refunds_a_wrong_amount_or_a_late_payment(client: TestClient, db, admin_token: str, monkeypatch):
    secret = "whsec_test"
    monkeypatch.setattr(settings, "stripe_webhook_secret", secret)
    refunds: list[dict] = []
    monkeypatch.setattr("app.services.payments.stripe.Refund.create", lambda **kwargs: refunds.append(kwargs))

    token, hold, _schedule = _hold(client, admin_token, db)
    checkout = _checkout(client, token, hold["id"])
    monkeypatch.setattr(settings, "stripe_secret_key", "sk_test_example")
    wrong = json.dumps(_event(checkout["provider_ref"], amount=100, event_id="evt_stripe_low")).encode()
    response = client.post(
        "/api/payments/stripe/webhook",
        content=wrong,
        headers={"Stripe-Signature": _signature(wrong, secret)},
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "failed"
    assert refunds and refunds[-1]["payment_intent"] == "pi_test_1"
    assert client.get("/api/tickets", headers=auth(token)).json() == []

    booking = db.scalar(select(Booking).where(Booking.booking_code == hold["booking_code"]))
    assert booking is not None
    booking.expires_at = utcnow() - timedelta(minutes=1)
    booking.status = "pending_payment"
    db.commit()
    late = json.dumps(_event(checkout["provider_ref"], event_id="evt_stripe_late")).encode()
    late_response = client.post(
        "/api/payments/stripe/webhook",
        content=late,
        headers={"Stripe-Signature": _signature(late, secret)},
    )
    assert late_response.status_code == 200, late_response.text
    assert late_response.json()["status"] == "expired"
    db.refresh(booking)
    assert booking.status == "expired"
    assert len(refunds) == 2


def test_return_confirms_when_stripe_reports_the_session_paid(client: TestClient, db, admin_token: str, monkeypatch):
    token, hold, _schedule = _hold(client, admin_token, db)
    checkout = _checkout(client, token, hold["id"])
    payment = db.scalar(select(Payment).where(Payment.provider_ref == checkout["provider_ref"]))
    assert payment is not None
    payment.stripe_session_id = "cs_test_return"
    db.commit()
    monkeypatch.setattr(settings, "stripe_secret_key", "sk_test_example")

    def retrieve(session_id):
        return {
            "id": session_id,
            "payment_status": "paid",
            "amount_total": 450000,
            "currency": "inr",
            "payment_intent": "pi_return",
            "metadata": {"provider_ref": checkout["provider_ref"]},
        }

    monkeypatch.setattr("app.services.payments.stripe.checkout.Session.retrieve", retrieve)
    status = client.get(f"/api/payments/{checkout['provider_ref']}", headers=auth(token))
    assert status.status_code == 200, status.text
    assert status.json()["status"] == "succeeded"
    assert status.json()["booking_status"] == "confirmed"
    ticket = client.get(f"/api/tickets/{hold['booking_code']}", headers=auth(token))
    assert ticket.status_code == 200

    monkeypatch.setattr(settings, "stripe_secret_key", "")
    unpaid_token, unpaid_hold, _schedule = _hold(client, admin_token, db)
    unpaid = _checkout(client, unpaid_token, unpaid_hold["id"])
    monkeypatch.setattr(settings, "stripe_secret_key", "sk_test_example")
    waiting = db.scalar(select(Payment).where(Payment.provider_ref == unpaid["provider_ref"]))
    assert waiting is not None
    waiting.stripe_session_id = "cs_test_open"
    db.commit()

    monkeypatch.setattr(
        "app.services.payments.stripe.checkout.Session.retrieve",
        lambda session_id: {"id": session_id, "payment_status": "unpaid", "status": "open"},
    )
    still = client.get(f"/api/payments/{unpaid['provider_ref']}", headers=auth(unpaid_token))
    assert still.status_code == 200, still.text
    assert still.json()["status"] == "pending"
    assert still.json()["booking_status"] == "pending_payment"


def test_stripe_webhook_requires_a_configured_secret(client: TestClient):
    response = client.post("/api/payments/stripe/webhook", content=b"{}", headers={"Stripe-Signature": "t=1,v1=abc"})
    assert response.status_code == 503
