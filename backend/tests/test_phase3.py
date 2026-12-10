import json
import uuid
from datetime import timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.models import Booking, utcnow
from app.services.payments import sign_webhook
from tests.conftest import auth
from tests.test_phase1 import _cities, _flight
from tests.test_phase2 import _customer, _publish


def _hold(client: TestClient, admin_token: str, db) -> tuple[str, dict, dict]:
    origin, destination = _cities(db)
    schedule = _publish(client, admin_token, _flight(origin, destination))
    token = _customer(client)
    seat = next(seat for seat in schedule["seats"] if seat["seat_class"] == "economy")
    held = client.post(
        "/api/holds",
        json={"schedule_id": schedule["id"], "seat_ids": [seat["id"]]},
        headers=auth(token),
    )
    assert held.status_code == 201, held.text
    return token, held.json(), schedule


def _checkout(client: TestClient, token: str, booking_id: int) -> dict:
    response = client.post("/api/payments", json={"booking_id": booking_id}, headers=auth(token))
    assert response.status_code == 201, response.text
    return response.json()


def _notify(client: TestClient, payload: dict, signature: str | None = None):
    body = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode()
    headers = {"X-Fly-Signature": signature if signature is not None else sign_webhook(body)}
    return client.post("/api/payments/webhook", content=body, headers=headers)


def test_webhook_confirms_the_held_fare_and_issues_a_signed_ticket(client: TestClient, db, admin_token: str):
    token, hold, schedule = _hold(client, admin_token, db)
    checkout = _checkout(client, token, hold["id"])
    assert checkout["amount"] == hold["total"] == "4500.00"

    other = _customer(client)
    stolen = client.post(f"/api/payments/{checkout['provider_ref']}/demo", headers=auth(other))
    assert stolen.status_code == 404

    forged = _notify(
        client,
        {
            "amount": checkout["amount"],
            "currency": "USD",
            "event_id": "evt_forged",
            "provider_ref": checkout["provider_ref"],
            "status": "succeeded",
        },
        signature="0" * 64,
    )
    assert forged.status_code == 401
    assert client.get("/api/holds/current", headers=auth(token)).json()["status"] == "pending_payment"

    mismatch = _notify(
        client,
        {
            "amount": "1.00",
            "currency": "USD",
            "event_id": "evt_low",
            "provider_ref": checkout["provider_ref"],
            "status": "succeeded",
        },
    )
    assert mismatch.status_code == 400
    assert "held fare" in mismatch.json()["detail"].lower()

    paid = client.post(
        f"/api/payments/{checkout['provider_ref']}/demo",
        json={"amount": "1.00"},
        headers=auth(token),
    )
    assert paid.status_code == 200, paid.text
    ticket = paid.json()["ticket"]
    assert paid.json()["status"] == "succeeded"
    assert ticket["booking_code"] == hold["booking_code"]
    assert ticket["total"] == "4500.00"
    assert ticket["seats"][0]["price"] == "4500.00"
    assert ticket["qr_token"]

    listed = client.get("/api/tickets", headers=auth(token))
    assert listed.status_code == 200
    assert listed.json()[0]["booking_code"] == ticket["booking_code"]
    fetched = client.get(f"/api/tickets/{ticket['booking_code']}", headers=auth(other))
    assert fetched.status_code == 404

    check = client.get("/api/tickets/verify", params={"token": ticket["qr_token"]})
    assert check.status_code == 200, check.text
    assert check.json()["booking_code"] == ticket["booking_code"]
    assert check.json()["seats"] == [ticket["seats"][0]["seat_number"]]
    tampered = ticket["qr_token"][:-1] + ("a" if ticket["qr_token"][-1] != "a" else "b")
    assert client.get("/api/tickets/verify", params={"token": tampered}).status_code == 401

    seat_map = client.get(f"/api/schedules/{schedule['id']}/seats", headers=auth(other)).json()
    state = next(row for row in seat_map["seats"] if row["seat_number"] == ticket["seats"][0]["seat_number"])
    assert state["state"] == "booked"

    again = client.post(f"/api/payments/{checkout['provider_ref']}/demo", headers=auth(token))
    assert again.status_code == 200
    assert again.json()["ticket"]["booking_code"] == ticket["booking_code"]
    assert len(client.get("/api/tickets", headers=auth(token)).json()) == 1


def test_failed_webhook_returns_the_booking_to_the_hold(client: TestClient, db, admin_token: str):
    token, hold, _schedule = _hold(client, admin_token, db)
    checkout = _checkout(client, token, hold["id"])
    failed = _notify(
        client,
        {
            "amount": checkout["amount"],
            "currency": "USD",
            "event_id": "evt_fail",
            "provider_ref": checkout["provider_ref"],
            "status": "failed",
        },
    )
    assert failed.status_code == 200, failed.text
    assert failed.json()["status"] == "failed"
    assert failed.json()["ticket"] is None
    current = client.get("/api/holds/current", headers=auth(token)).json()
    assert current["status"] == "hold"
    assert current["booking_code"] == hold["booking_code"]


def test_webhook_after_expiry_does_not_confirm(client: TestClient, db, admin_token: str):
    token, hold, schedule = _hold(client, admin_token, db)
    checkout = _checkout(client, token, hold["id"])
    booking = db.scalar(select(Booking).where(Booking.booking_code == hold["booking_code"]))
    assert booking is not None
    booking.expires_at = utcnow() - timedelta(seconds=5)
    db.commit()

    late = _notify(
        client,
        {
            "amount": checkout["amount"],
            "currency": "USD",
            "event_id": "evt_late",
            "provider_ref": checkout["provider_ref"],
            "status": "succeeded",
        },
    )
    assert late.status_code == 409
    assert client.get("/api/tickets", headers=auth(token)).json() == []
    seat_map = client.get(f"/api/schedules/{schedule['id']}/seats", headers=auth(token)).json()
    seat = next(row for row in seat_map["seats"] if row["id"] == hold["seats"][0]["seat_id"])
    assert seat["state"] == "available"


def test_same_webhook_event_is_idempotent(client: TestClient, db, admin_token: str):
    token, hold, _schedule = _hold(client, admin_token, db)
    checkout = _checkout(client, token, hold["id"])
    payload = {
        "amount": checkout["amount"],
        "currency": "USD",
        "event_id": f"evt_{uuid.uuid4().hex[:8]}",
        "provider_ref": checkout["provider_ref"],
        "status": "succeeded",
    }
    first = _notify(client, payload)
    second = _notify(client, payload)
    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text
    assert first.json()["ticket"]["booking_code"] == second.json()["ticket"]["booking_code"]
    assert len(client.get("/api/tickets", headers=auth(token)).json()) == 1
