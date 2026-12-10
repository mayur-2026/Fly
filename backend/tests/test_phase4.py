import json

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.config import settings
from app.models import Booking, Refund
from app.services.payments import sign_webhook
from tests.conftest import auth
from tests.test_phase1 import _cities, _flight
from tests.test_phase2 import _customer
from tests.test_phase3 import _hold, _checkout


def _sell(client: TestClient, admin_token: str, db):
    token, hold, schedule = _hold(client, admin_token, db)
    checkout = _checkout(client, token, hold["id"])
    paid = client.post(f"/api/payments/{checkout['provider_ref']}/demo", headers=auth(token))
    assert paid.status_code == 200, paid.text
    return token, paid.json()["ticket"], schedule


def _seat_state(client: TestClient, token: str, schedule_id: int, seat_number: str) -> str:
    seat_map = client.get(f"/api/schedules/{schedule_id}/seats", headers=auth(token)).json()
    return next(row["state"] for row in seat_map["seats"] if row["seat_number"] == seat_number)


def test_passenger_can_only_request_a_refund(client: TestClient, db, admin_token: str):
    token, ticket, schedule = _sell(client, admin_token, db)
    code = ticket["booking_code"]
    seat_number = ticket["seats"][0]["seat_number"]
    other = _customer(client)

    hidden = client.post(f"/api/tickets/{code}/cancel", headers=auth(other))
    assert hidden.status_code == 404

    requested = client.post(f"/api/tickets/{code}/cancel", headers=auth(token))
    assert requested.status_code == 200, requested.text
    assert requested.json()["booking_status"] == "confirmed"
    assert requested.json()["refund_status"] == "requested"
    assert requested.json()["provider_ref"] is None
    assert _seat_state(client, other, schedule["id"], seat_number) == "booked"
    assert client.get("/api/tickets/verify", params={"token": ticket["qr_token"]}).status_code == 200
    assert client.post(f"/api/tickets/{code}/cancel", headers=auth(token)).status_code == 400
    assert client.get("/api/admin/bookings", headers=auth(token)).status_code == 403

    listed = client.get("/api/admin/bookings", params={"status": "confirmed"}, headers=auth(admin_token))
    assert any(row["booking_code"] == code and row["refund_status"] == "requested" for row in listed.json())


def test_admin_sends_the_refund_and_releases_the_seat(client: TestClient, db, admin_token: str):
    token, ticket, schedule = _sell(client, admin_token, db)
    code = ticket["booking_code"]
    seat_number = ticket["seats"][0]["seat_number"]
    client.post(f"/api/tickets/{code}/cancel", headers=auth(token))

    too_much = client.post(
        f"/api/admin/bookings/{code}/refund",
        json={"amount": "5000.00"},
        headers=auth(admin_token),
    )
    assert too_much.status_code == 400
    assert _seat_state(client, token, schedule["id"], seat_number) == "booked"

    sent = client.post(
        f"/api/admin/bookings/{code}/refund",
        json={"amount": "2000.00"},
        headers=auth(admin_token),
    )
    assert sent.status_code == 200, sent.text
    assert sent.json()["booking_status"] == "refunded"
    assert sent.json()["refund_amount"] == "2000.00"
    assert client.post(f"/api/refunds/{sent.json()['provider_ref']}/demo", headers=auth(token)).status_code == 404
    assert _seat_state(client, token, schedule["id"], seat_number) == "available"
    assert client.get("/api/tickets/verify", params={"token": ticket["qr_token"]}).status_code == 409

    edited = client.put(
        f"/api/schedules/{schedule['id']}",
        json=_flight(*_cities(db), departure_local="2026-12-20T09:30:00", arrival_local="2026-12-20T11:45:00"),
        headers=auth(admin_token),
    )
    assert edited.status_code == 200, edited.text


def test_refund_webhook_confirms_when_demo_checkout_is_off(client: TestClient, db, admin_token: str, monkeypatch):
    token, ticket, _schedule = _sell(client, admin_token, db)
    monkeypatch.setattr(settings, "payment_demo", False)
    code = ticket["booking_code"]
    sent = client.post(
        f"/api/admin/bookings/{code}/refund",
        json={"amount": "4500.00"},
        headers=auth(admin_token),
    )
    assert sent.status_code == 200, sent.text
    assert sent.json()["booking_status"] == "cancelled"
    assert sent.json()["refund_status"] == "pending"
    refund = db.scalar(select(Refund).where(Refund.provider_ref == sent.json()["provider_ref"]))
    assert refund is not None
    body = json.dumps(
        {
            "amount": "4500.00",
            "currency": "INR",
            "event_id": "evt_admin_refund",
            "provider_ref": refund.provider_ref,
            "status": "succeeded",
        },
        separators=(",", ":"),
        sort_keys=True,
    ).encode()
    paid = client.post("/api/refunds/webhook", content=body, headers={"X-Fly-Signature": sign_webhook(body)})
    assert paid.status_code == 200, paid.text
    assert paid.json()["booking_status"] == "refunded"
    booking = db.scalar(select(Booking).where(Booking.booking_code == code))
    assert booking is not None
    db.refresh(booking)
    assert booking.status == "refunded"
