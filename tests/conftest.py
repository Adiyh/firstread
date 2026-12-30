import os
import tempfile

# Set before app is imported, so tests never touch the local database or .env values.
# TEST_DATABASE_URL must point at a throwaway database: its tables are dropped.
_dir = tempfile.mkdtemp(prefix="firstread-test-")
os.environ.update(
    ENVIRONMENT="development", DATABASE_URL=os.environ.get("TEST_DATABASE_URL", f"sqlite:///{_dir}/test.db"), SECRET_KEY="test",
    DEMO_PASSWORD="test-password", POLICY_API_KEY="test-key",
)

import pytest
from fastapi.testclient import TestClient

from app.db import Base, SessionLocal, engine
from app.main import app
from app.policy_api import policy_app
from app.policy_client import PolicyClient, get_policy_client


@pytest.fixture
def client():
    Base.metadata.drop_all(engine)
    policy_http = TestClient(policy_app, headers={"X-API-Key": "test-key"})
    app.dependency_overrides[get_policy_client] = lambda: PolicyClient(policy_http)
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture
def db(client):
    with SessionLocal() as session:
        yield session


@pytest.fixture
def sign_in(client):
    def _sign_in(username):
        r = client.post("/login", data={"username": username, "password": "test-password"})
        assert r.status_code == 200 and r.url.path == "/"
    return _sign_in
