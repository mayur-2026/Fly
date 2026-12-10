import os

os.environ["DATABASE_URL"] = "postgresql+psycopg://fly:fly@localhost:5432/fly_test"
os.environ["JWT_SECRET"] = "test-secret"
os.environ["HOLD_SWEEPER"] = "false"
os.environ["STRIPE_SECRET_KEY"] = ""
os.environ["STRIPE_WEBHOOK_SECRET"] = ""

import pytest
from fastapi.testclient import TestClient

from app.database import SessionLocal, engine
from app.main import app
from app.models import Base


@pytest.fixture(scope="session", autouse=True)
def _schema():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield
    Base.metadata.drop_all(bind=engine)


@pytest.fixture(scope="session")
def client(_schema):
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def db(_schema):
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture(scope="session")
def admin_token(client: TestClient) -> str:
    response = client.post("/api/auth/login", json={"email": "admin@fly.local", "password": "Admin@12345"})
    assert response.status_code == 200, response.text
    return response.json()["access_token"]


@pytest.fixture(scope="session")
def customer_token(client: TestClient) -> str:
    response = client.post(
        "/api/auth/register",
        json={"email": "customer@fly.local", "full_name": "Asha Customer", "password": "Customer@123"},
    )
    assert response.status_code == 201, response.text
    return response.json()["access_token"]


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}
