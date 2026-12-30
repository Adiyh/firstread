import pytest

from app import llm
from app.seed import SAMPLES
from tests.test_intake import DELMAR, FakeModel, get_sub


def test_a_sample_copy_is_read_and_leaves_the_original_alone(client, sign_in, db, monkeypatch):
    monkeypatch.setattr(llm, "make_http", lambda: FakeModel(DELMAR))
    sign_in("assistant")
    page = client.post("/new/sample", data={"sample": "FR-1001"})
    assert page.url.path == "/submissions/FR-1005"
    copy, original = get_sub(db, "FR-1005"), get_sub(db)
    assert copy.reading["problems"] == {} and copy.missing == ["Year built for 1200 Summit Road, Akron"]
    assert copy.events[0].reason == "Fresh copy of sample FR-1001." and copy.events[0].actor == "Priya Nolan"
    assert original.reading is None and original.uploads == []
    sign_in("underwriter")
    client.post("/submissions/FR-1005/decision", data={"action": "decline", "reason": "Test"})
    assert get_sub(db, "FR-1005").status == "declined" and get_sub(db).status == "open"


@pytest.mark.parametrize("sample", SAMPLES, ids=lambda s: s[0])
def test_every_sample_can_be_copied(client, sign_in, db, monkeypatch, sample):
    monkeypatch.setattr(llm, "make_http", lambda: FakeModel(status=402))
    sign_in("underwriter")
    client.post("/new/sample", data={"sample": sample[0]})
    copy = get_sub(db, "FR-1005")
    assert (copy.broker, copy.insured) == sample[1:3] and copy.uploads


def test_who_can_copy_and_what(client, sign_in, db):
    assert client.post("/new/sample", data={"sample": "FR-1001"}).url.path == "/login"
    sign_in("compliance")
    assert client.post("/new/sample", data={"sample": "FR-1001"}).status_code == 422
    sign_in("assistant")
    assert client.post("/new/sample", data={"sample": "../app"}).status_code == 404
    assert get_sub(db, "FR-1005") is None


def test_the_steps_show_before_and_after_sign_in(client, sign_in):
    assert "Prepare a submission" in client.get("/login").text
    sign_in("compliance")
    assert "Prepare a submission" in client.get("/start").text
