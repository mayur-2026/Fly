import uuid

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.models import Booking, City
from tests.conftest import auth


def _cities(db) -> tuple[int, int]:
    new_york = db.scalar(select(City).where(City.code == "NYC"))
    los_angeles = db.scalar(select(City).where(City.code == "LAX"))
    assert new_york is not None and los_angeles is not None
    return new_york.id, los_angeles.id


def _flight(origin: int, destination: int, **overrides) -> dict:
    number = "T" + uuid.uuid4().hex[:6].upper()
    body = {
        "schedule_type": "flight",
        "origin_city_id": origin,
        "destination_city_id": destination,
        "departure_local": "2026-12-20T09:30:00",
        "arrival_local": "2026-12-20T11:45:00",
        "flight_number": number,
        "airline_name": "Fly Express",
        "prices": {"economy": "4500.00", "business": "12000.00"},
        "layout": {
            "rows": 4,
            "columns": ["A", "B"],
            "sections": [
                {"seat_class": "business", "from_row": 1, "to_row": 1},
                {"seat_class": "economy", "from_row": 2, "to_row": 4},
            ],
        },
    }
    body.update(overrides)
    return body


def _bus(origin: int, destination: int, **overrides) -> dict:
    body = {
        "schedule_type": "bus",
        "origin_city_id": origin,
        "destination_city_id": destination,
        "departure_local": "2026-12-21T21:00:00",
        "arrival_local": "2026-12-22T06:30:00",
        "operator_name": "Fly Roadways",
        "bus_type": "seater_sleeper",
        "boarding_points": [{"name": "City Center", "time_local": "21:00"}],
        "drop_points": [{"name": "Station Road", "time_local": "06:30"}],
        "prices": {"seater": "900.00", "sleeper": "1400.00"},
        "layout": {
            "rows": 4,
            "columns": ["A", "B"],
            "sections": [
                {"seat_class": "seater", "from_row": 1, "to_row": 2},
                {"seat_class": "sleeper", "from_row": 3, "to_row": 4},
            ],
        },
    }
    body.update(overrides)
    return body


def test_customer_cannot_create_inventory(client: TestClient, db, customer_token: str):
    origin, destination = _cities(db)
    response = client.post("/api/schedules", json=_flight(origin, destination), headers=auth(customer_token))
    assert response.status_code == 403


def test_register_cannot_become_admin(client: TestClient):
    email = f"user-{uuid.uuid4().hex[:8]}@fly.local"
    response = client.post(
        "/api/auth/register",
        json={"email": email, "full_name": "New User", "password": "Customer@123", "role": "admin"},
    )
    assert response.status_code == 201
    assert response.json()["user"]["role"] == "customer"


def test_publish_flight_and_hide_drafts(client: TestClient, db, admin_token: str, customer_token: str):
    origin, destination = _cities(db)
    headers = auth(admin_token)
    created = client.post("/api/schedules", json=_flight(origin, destination), headers=headers)
    assert created.status_code == 201, created.text
    schedule = created.json()
    assert schedule["status"] == "draft"
    assert schedule["capacity"] == {"business": 2, "economy": 6}
    assert schedule["departure_at"].startswith("2026-12-20T14:30:00")
    assert len(schedule["seats"]) == 8

    hidden = client.get("/api/schedules/published", headers=auth(customer_token))
    assert hidden.status_code == 200
    assert schedule["id"] not in {item["id"] for item in hidden.json()}

    customer_detail = client.get(f"/api/schedules/{schedule['id']}", headers=auth(customer_token))
    assert customer_detail.status_code == 404

    published = client.post(f"/api/schedules/{schedule['id']}/publish", headers=headers)
    assert published.status_code == 200
    assert published.json()["status"] == "published"

    visible = client.get(
        "/api/schedules/published",
        params={"journey_date": "2026-12-20", "schedule_type": "flight"},
        headers=auth(customer_token),
    )
    assert schedule["id"] in {item["id"] for item in visible.json()}

    other_day = client.get(
        "/api/schedules/published",
        params={"journey_date": "2026-12-19"},
        headers=auth(customer_token),
    )
    assert schedule["id"] not in {item["id"] for item in other_day.json()}


def test_local_departure_date_is_not_utc_date(client: TestClient, db, admin_token: str, customer_token: str):
    origin, destination = _cities(db)
    headers = auth(admin_token)
    created = client.post(
        "/api/schedules",
        json=_flight(
            origin,
            destination,
            departure_local="2026-12-20T22:30:00",
            arrival_local="2026-12-21T01:00:00",
        ),
        headers=headers,
    )
    assert created.status_code == 201, created.text
    schedule_id = created.json()["id"]
    assert created.json()["departure_at"].startswith("2026-12-21T03:30:00")
    assert client.post(f"/api/schedules/{schedule_id}/publish", headers=headers).status_code == 200

    local_day = client.get(
        "/api/schedules/published",
        params={"journey_date": "2026-12-20"},
        headers=auth(customer_token),
    )
    utc_day = client.get(
        "/api/schedules/published",
        params={"journey_date": "2026-12-21"},
        headers=auth(customer_token),
    )
    assert schedule_id in {item["id"] for item in local_day.json()}
    assert schedule_id not in {item["id"] for item in utc_day.json()}


def test_publish_bus_and_reject_incomplete_bus(client: TestClient, db, admin_token: str, customer_token: str):
    origin, destination = _cities(db)
    headers = auth(admin_token)
    missing_stop = _bus(origin, destination, boarding_points=[])
    rejected = client.post("/api/schedules", json=missing_stop, headers=headers)
    assert rejected.status_code == 400
    assert "boarding" in rejected.json()["detail"].lower()

    created = client.post("/api/schedules", json=_bus(origin, destination), headers=headers)
    assert created.status_code == 201, created.text
    schedule_id = created.json()["id"]
    assert created.json()["capacity"] == {"seater": 4, "sleeper": 4}
    assert client.post(f"/api/schedules/{schedule_id}/publish", headers=headers).status_code == 200

    visible = client.get("/api/schedules/published", params={"schedule_type": "bus"}, headers=auth(customer_token))
    assert schedule_id in {item["id"] for item in visible.json()}


def test_invalid_layout_and_price_are_rejected(client: TestClient, db, admin_token: str):
    origin, destination = _cities(db)
    headers = auth(admin_token)
    overlap = _flight(origin, destination)
    overlap["layout"]["sections"] = [
        {"seat_class": "business", "from_row": 1, "to_row": 2},
        {"seat_class": "economy", "from_row": 2, "to_row": 4},
    ]
    response = client.post("/api/schedules", json=overlap, headers=headers)
    assert response.status_code == 400

    missing_price = _flight(origin, destination, prices={"economy": "4500"})
    response = client.post("/api/schedules", json=missing_price, headers=headers)
    assert response.status_code == 400
    assert "business" in response.json()["detail"].lower()

    same_city = _flight(origin, origin)
    response = client.post("/api/schedules", json=same_city, headers=headers)
    assert response.status_code == 400


def test_cancel_removes_schedule_from_customer_results(client: TestClient, db, admin_token: str, customer_token: str):
    origin, destination = _cities(db)
    headers = auth(admin_token)
    created = client.post("/api/schedules", json=_flight(origin, destination), headers=headers)
    schedule_id = created.json()["id"]
    assert client.post(f"/api/schedules/{schedule_id}/publish", headers=headers).status_code == 200
    cancelled = client.post(f"/api/schedules/{schedule_id}/cancel", headers=headers)
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"

    visible = client.get("/api/schedules/published", headers=auth(customer_token))
    assert schedule_id not in {item["id"] for item in visible.json()}

    again = client.post(f"/api/schedules/{schedule_id}/cancel", headers=headers)
    assert again.status_code == 400


def test_schedules_are_never_deleted(client: TestClient, db, admin_token: str):
    origin, destination = _cities(db)
    headers = auth(admin_token)
    created = client.post("/api/schedules", json=_flight(origin, destination), headers=headers)
    schedule_id = created.json()["id"]
    response = client.delete(f"/api/schedules/{schedule_id}", headers=headers)
    assert response.status_code == 409
    assert "cancelled, not deleted" in response.json()["detail"].lower() or "cannot be deleted" in response.json()["detail"].lower()
    assert client.get(f"/api/schedules/{schedule_id}", headers=headers).status_code == 200


def test_confirmed_booking_blocks_change_cancel_and_delete(client: TestClient, db, admin_token: str):
    origin, destination = _cities(db)
    headers = auth(admin_token)
    created = client.post("/api/schedules", json=_flight(origin, destination), headers=headers)
    schedule_id = created.json()["id"]
    assert client.post(f"/api/schedules/{schedule_id}/publish", headers=headers).status_code == 200
    db.add(Booking(schedule_id=schedule_id, status="confirmed", booking_code=f"BK{uuid.uuid4().hex[:10].upper()}"))
    db.commit()

    updated = client.put(f"/api/schedules/{schedule_id}", json=_flight(origin, destination), headers=headers)
    cancelled = client.post(f"/api/schedules/{schedule_id}/cancel", headers=headers)
    deleted = client.delete(f"/api/schedules/{schedule_id}", headers=headers)
    assert updated.status_code == 409
    assert cancelled.status_code == 409
    assert deleted.status_code == 409
    assert "confirmed bookings" in deleted.json()["detail"].lower()

    still = client.get(f"/api/schedules/{schedule_id}", headers=headers)
    assert still.json()["status"] == "published"


def test_customer_cannot_list_admin_inventory(client: TestClient, customer_token: str):
    response = client.get("/api/schedules", headers=auth(customer_token))
    assert response.status_code == 403
