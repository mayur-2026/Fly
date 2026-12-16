import json
import uuid

from fastapi.testclient import TestClient

from app.config import settings
from tests.conftest import auth
from tests.test_phase1 import _cities, _flight
from tests.test_phase2 import _publish


def _guest(token: str) -> dict[str, str]:
    return {"X-Guest-Token": token}


def test_guest_can_browse_published_trips_without_auth(client: TestClient, db, admin_token: str):
    origin, destination = _cities(db)
    draft = client.post("/api/schedules", json=_flight(origin, destination), headers=auth(admin_token))
    assert draft.status_code == 201
    published = _publish(client, admin_token, _flight(origin, destination))

    cities = client.get("/api/cities")
    assert cities.status_code == 200
    assert any(city["code"] == "NYC" for city in cities.json())

    catalog = client.get("/api/schedules/published")
    assert catalog.status_code == 200
    ids = {item["id"] for item in catalog.json()}
    assert published["id"] in ids
    assert draft.json()["id"] not in ids

    assert client.get(f"/api/schedules/{draft.json()['id']}").status_code == 404
    assert client.get(f"/api/schedules/{draft.json()['id']}/seats").status_code == 404

    detail = client.get(f"/api/schedules/{published['id']}")
    assert detail.status_code == 200
    seat_map = client.get(f"/api/schedules/{published['id']}/seats")
    assert seat_map.status_code == 200
    assert seat_map.json()["your_hold"] is None


def test_guest_hold_checkout_ticket_and_refund_flow(client: TestClient, db, admin_token: str):
    origin, destination = _cities(db)
    schedule = _publish(client, admin_token, _flight(origin, destination))
    seat = next(s for s in schedule["seats"] if s["seat_class"] == "economy")

    guest_a = f"gst_{uuid.uuid4().hex}"
    guest_b = f"gst_{uuid.uuid4().hex}"

    held = client.post(
        "/api/holds",
        json={"schedule_id": schedule["id"], "seat_ids": [seat["id"]]},
        headers=_guest(guest_a),
    )
    assert held.status_code == 201, held.text
    hold = held.json()
    assert hold["guest_token"] == guest_a
    assert held.headers["X-Guest-Token"] == guest_a

    # Guest A sees seat as "yours", Guest B sees it as "held"
    map_a = client.get(f"/api/schedules/{schedule['id']}/seats", headers=_guest(guest_a)).json()
    assert next(r for r in map_a["seats"] if r["id"] == seat["id"])["state"] == "yours"
    assert map_a["your_hold"]["booking_code"] == hold["booking_code"]

    map_b = client.get(f"/api/schedules/{schedule['id']}/seats", headers=_guest(guest_b)).json()
    assert next(r for r in map_b["seats"] if r["id"] == seat["id"])["state"] == "held"
    assert map_b["your_hold"] is None

    # Guest B cannot steal, release, or pay for Guest A's hold
    assert client.delete(f"/api/holds/{hold['id']}", headers=_guest(guest_b)).status_code == 404
    assert client.post("/api/payments", json={"booking_id": hold["id"]}, headers=_guest(guest_b)).status_code == 404
    assert client.post("/api/payments", json={"booking_id": hold["id"]}).status_code == 404

    # Guest A can release and re-hold
    released = client.delete(f"/api/holds/{hold['id']}", headers=_guest(guest_a))
    assert released.status_code == 200
    assert released.json()["status"] == "cancelled"

    held_again = client.post(
        "/api/holds",
        json={"schedule_id": schedule["id"], "seat_ids": [seat["id"]]},
        headers=_guest(guest_a),
    )
    assert held_again.status_code == 201
    hold = held_again.json()

    # Guest A checks out with optional passenger name and email
    checkout = client.post(
        "/api/payments",
        json={
            "booking_id": hold["id"],
            "guest_name": "Maya Guest",
            "guest_email": "maya@example.com",
        },
        headers=_guest(guest_a),
    )
    assert checkout.status_code == 201, checkout.text
    ref = checkout.json()["provider_ref"]

    # Guest B cannot demo-pay Guest A's payment
    assert client.post(f"/api/payments/{ref}/demo", headers=_guest(guest_b)).status_code == 404

    paid = client.post(f"/api/payments/{ref}/demo", headers=_guest(guest_a))
    assert paid.status_code == 200, paid.text
    ticket = paid.json()["ticket"]
    assert ticket["booking_code"] == hold["booking_code"]
    assert ticket["guest_name"] == "Maya Guest"
    assert ticket["guest_email"] == "maya@example.com"
    assert ticket["qr_token"]

    # Guest A lists and retrieves their ticket; Guest B does not see it
    assert len(client.get("/api/tickets", headers=_guest(guest_a)).json()) == 1
    assert client.get("/api/tickets", headers=_guest(guest_b)).json() == []
    assert client.get("/api/tickets").json() == []
    assert client.get(f"/api/tickets/{ticket['booking_code']}", headers=_guest(guest_a)).status_code == 200
    assert client.get(f"/api/tickets/{ticket['booking_code']}", headers=_guest(guest_b)).status_code == 404

    # Lookup requires matching email when guest_email was provided
    assert client.get("/api/tickets/lookup", params={"booking_code": ticket["booking_code"]}).status_code == 404
    assert (
        client.get(
            "/api/tickets/lookup",
            params={"booking_code": ticket["booking_code"], "email": "wrong@example.com"},
        ).status_code
        == 404
    )
    found = client.get(
        "/api/tickets/lookup",
        params={"booking_code": ticket["booking_code"], "email": "MAYA@EXAMPLE.COM"},
    )
    assert found.status_code == 200
    assert found.json()["booking_code"] == ticket["booking_code"]

    # QR verifies publicly
    assert client.get("/api/tickets/verify", params={"token": ticket["qr_token"]}).status_code == 200

    # Guest A requests refund; Admin sees guest info and processes refund
    cancel_req = client.post(f"/api/tickets/{ticket['booking_code']}/cancel", headers=_guest(guest_a))
    assert cancel_req.status_code == 200
    assert cancel_req.json()["refund_status"] == "requested"

    admin_rows = client.get("/api/admin/bookings", headers=auth(admin_token)).json()
    row = next(r for r in admin_rows if r["booking_code"] == ticket["booking_code"])
    assert row["customer_name"] == "Maya Guest"
    assert row["customer_email"] == "maya@example.com"
    assert row["refund_status"] == "requested"

    refunded = client.post(
        f"/api/admin/bookings/{ticket['booking_code']}/refund",
        json={"amount": "4500.00"},
        headers=auth(admin_token),
    )
    assert refunded.status_code == 200
    assert refunded.json()["booking_status"] == "refunded"


def test_guest_stripe_checkout_and_return_without_auth(client: TestClient, db, admin_token: str, monkeypatch):
    origin, destination = _cities(db)
    schedule = _publish(client, admin_token, _flight(origin, destination))
    seat = next(s for s in schedule["seats"] if s["seat_class"] == "economy")

    monkeypatch.setattr(settings, "stripe_secret_key", "sk_test_guest")
    monkeypatch.setattr(
        "app.services.payments.stripe.checkout.Session.create",
        lambda **kwargs: {"id": "cs_guest_1", "url": "https://checkout.stripe.com/c/pay/cs_guest_1", "expires_at": kwargs["expires_at"]},
    )

    held = client.post("/api/holds", json={"schedule_id": schedule["id"], "seat_ids": [seat["id"]]})
    assert held.status_code == 201, held.text
    guest_token = held.json()["guest_token"]
    assert guest_token

    checkout = client.post(
        "/api/payments",
        json={"booking_id": held.json()["id"]},
        headers=_guest(guest_token),
    )
    assert checkout.status_code == 201, checkout.text
    ref = checkout.json()["provider_ref"]

    monkeypatch.setattr(
        "app.services.payments.stripe.checkout.Session.retrieve",
        lambda session_id: {
            "id": session_id,
            "payment_status": "paid",
            "amount_total": 450000,
            "currency": "usd",
            "payment_intent": "pi_guest_1",
            "metadata": {"provider_ref": ref},
        },
    )
    status = client.get(f"/api/payments/{ref}", headers=_guest(guest_token))
    assert status.status_code == 200, status.text
    assert status.json()["status"] == "succeeded"
    assert status.json()["booking_status"] == "confirmed"

    # Anonymous lookup works by booking_code when no email was given
    found = client.get("/api/tickets/lookup", params={"booking_code": held.json()["booking_code"]})
    assert found.status_code == 200
    assert found.json()["booking_code"] == held.json()["booking_code"]
