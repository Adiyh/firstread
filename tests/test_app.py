import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.config import Settings
from app.db import SessionLocal
from app.decisions import DecisionError, decide
from app.main import USERS, app
from app.models import Submission
from app.policy_api import policy_app
from app.policy_client import PolicyClient, get_policy_client


def get_sub(db, ref):
    db.expire_all()
    return db.scalar(select(Submission).where(Submission.reference == ref))


def post(client, ref, action, reason="Because"):
    return client.post(f"/submissions/{ref}/decision", data={"action": action, "reason": reason})


def test_health_and_sign_in(client):
    assert client.get("/healthz").json() == {"status": "ok"}
    assert client.get("/").url.path == "/login"
    assert client.post("/login", data={"username": "cuo", "password": "no"}).status_code == 401


def test_queue_lists_samples(client, sign_in):
    sign_in("assistant")
    assert "Delmar Print Works" in client.get("/").text


def test_decline_is_recorded_and_reaches_policy_system(client, sign_in, db, facts):
    sign_in("underwriter")
    page = post(client, "FR-1002", "decline", "Too much timber")
    assert page.status_code == 200 and "Saved as record" in page.text
    event = get_sub(db, "FR-1002").events[-1]
    assert (event.action, event.actor, event.reason) == ("declined", "Marcus Reed", "Too much timber")
    assert event.snapshot["insured_value"] == 7_900_000
    assert post(client, "FR-1002", "decline").status_code == 422


def test_quote_needs_appetite_check_then_authority(client, sign_in, db, facts):
    sign_in("underwriter")
    assert post(client, "FR-1002", "quote").status_code == 422
    for ref in ("FR-1001", "FR-1002"):
        sub = get_sub(db, ref)
        sub.appetite, sub.guide_version = "within", "test"
        db.commit()
    assert post(client, "FR-1002", "quote").status_code == 200
    assert post(client, "FR-1001", "quote").status_code == 422
    assert get_sub(db, "FR-1001").status == "open"


def test_referral_moves_file_up(client, sign_in, db, facts):
    sign_in("underwriter")
    assert post(client, "FR-1003", "refer").status_code == 200
    assert get_sub(db, "FR-1003").referred_to == "chief_underwriting_officer"
    assert post(client, "FR-1003", "decline").status_code == 422
    sign_in("cuo")
    assert post(client, "FR-1003", "decline").status_code == 200


def test_reason_is_required_and_assistants_cannot_decide(client, sign_in, db):
    sign_in("underwriter")
    assert post(client, "FR-1001", "decline", "  ").status_code == 422
    sign_in("assistant")
    assert post(client, "FR-1001", "decline").status_code == 422
    assert get_sub(db, "FR-1001").status == "open"


def test_two_people_cannot_both_decide(client, db):
    with SessionLocal() as other:
        mine, theirs = get_sub(db, "FR-1001"), get_sub(other, "FR-1001")
        decide(other, theirs, USERS["senior"], "decline", "First")
        with pytest.raises(DecisionError, match="Someone else"):
            decide(db, mine, USERS["underwriter"], "decline", "Second")
    assert [e.action for e in get_sub(db, "FR-1001").events] == ["received", "declined"]


def test_policy_outage_keeps_decision_and_can_be_retried(client, sign_in, db):
    def down(request):
        raise httpx.ConnectError("down", request=request)

    working = app.dependency_overrides[get_policy_client]
    broken = httpx.Client(transport=httpx.MockTransport(down), base_url="http://policy")
    app.dependency_overrides[get_policy_client] = lambda: PolicyClient(broken)
    sign_in("underwriter")
    assert "Not responding" in post(client, "FR-1002", "decline").text
    assert get_sub(db, "FR-1002").status == "declined"
    app.dependency_overrides[get_policy_client] = working
    assert "Send again" in client.get("/submissions/FR-1002").text
    assert "Saved as record" in client.post("/submissions/FR-1002/send").text


def test_policy_api_needs_key(client):
    assert TestClient(policy_app).get("/records/FR-1001").status_code == 401


def test_production_refuses_development_secrets():
    with pytest.raises(ValueError, match="secret_key"):
        Settings(_env_file=None, environment="production", secret_key="local-development-only")


def test_host_database_url_gets_a_driver():
    assert Settings(_env_file=None, database_url="postgres://u:p@h/d").database_url == "postgresql+psycopg://u:p@h/d"
