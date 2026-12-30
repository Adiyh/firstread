import pytest

from app import broker_email, llm, reading
from tests.test_intake import DELMAR, FakeModel, get_sub

READING = {"missing": ["Year built for 1200 Summit Road, Akron"],
           "conflicts": ["The application states $62,500,000 in total, but the schedule adds up to $65,500,000."]}


def answer(**changes):
    return {"opening": "Thank you for the Benning Hotels submission.", "closing": "Thank you.", "other_questions": [],
            "requests": [{"point": 2, "question": "Is the total $62,500,000 or $65,500,000?"},
                         {"point": 1, "question": "When was 1200 Summit Road, Akron built?"}], **changes}


def draft(*answers, assessment=None, data=READING):
    fake = FakeModel(*answers)
    return broker_email.draft_email("FR-1", "Carrow Partners", "Benning Hotels", data, assessment, fake), fake


def test_email_is_put_together_in_order():
    result, _ = draft(answer(other_questions=["Do the roofs have solar panels?"]))
    assert result["subject"] == "Benning Hotels: details needed (FR-1)"
    assert result["body"].startswith("Hello Carrow Partners,\n\nThank you")
    assert "1. When was 1200" in result["body"] and "2. Is the total" in result["body"] and "3. Do the roofs" in result["body"]
    assert result["body"].endswith("Tarnfield Commercial Insurance")


@pytest.mark.parametrize("bad,complaint", [
    (answer(requests=[{"point": 1, "question": "When was it built?"}]), "Point 2 must be asked once"),
    (answer(requests=answer()["requests"] + [{"point": 7, "question": "?"}]), "no point 7"),
    (answer(requests=[{"point": 1, "question": "Built when?"}, {"point": 2, "question": "Which total?"}]), "must include $62,500,000"),
    (answer(closing="This is outside our appetite."), "internal words: appetite"),
    (answer(opening="We may refer to rule BLD-3."), "bld-3"),
])
def test_bad_drafts_are_sent_back_then_dropped(bad, complaint):
    result, fake = draft(bad, answer())
    assert result["attempts"] == 2 and complaint in fake.calls[1]["messages"][-1]["content"]
    with pytest.raises(broker_email.EmailError, match="twice"):
        draft(bad, bad)


def test_nothing_to_ask():
    with pytest.raises(broker_email.EmailError, match="nothing to ask"):
        draft(data={"missing": [], "conflicts": []})


@pytest.fixture
def prepared(client, db, monkeypatch):
    monkeypatch.setattr(llm, "make_http", lambda: FakeModel(DELMAR))
    reading.run(reading.start(db, get_sub(db)))
    return get_sub(db).draft


def approve(client, email, **changes):
    data = {"subject": email.subject, "body": email.body, **changes}
    return client.post(f"/submissions/FR-1001/email/{email.id}", data=data)


def test_assistant_edits_and_approves_once(client, sign_in, db, prepared):
    sign_in("assistant")
    assert "Email ready to approve" in client.get("/").text
    page = approve(client, prepared, body="Hello,\r\nWhen was Akron built?")
    assert "Recorded as sent by Priya Nolan" in page.text and "Edited before sending" in page.text
    assert "Broker asked" in client.get("/").text
    event = get_sub(db).events[-1]
    assert event.action == "emailed" and event.snapshot["email"]["body"] == "Hello,\nWhen was Akron built?"
    assert approve(client, prepared).status_code == 422
    assert [e.action for e in get_sub(db).events].count("emailed") == 1


def test_unedited_email_is_recorded_as_drafted(client, sign_in, db, prepared):
    sign_in("underwriter")
    approve(client, prepared, body=prepared.body.replace("\n", "\r\n"))  # Browsers send CRLF.
    assert get_sub(db).events[-1].snapshot["email"]["edited"] is False


def test_blank_email_and_compliance_are_refused(client, sign_in, db, prepared):
    sign_in("assistant")
    assert approve(client, prepared, body="  ").status_code == 422
    sign_in("compliance")
    assert approve(client, prepared).status_code == 422
    page = client.get("/submissions/FR-1001").text
    assert "waiting for approval" in page and "Approve and record" not in page
    assert get_sub(db).draft


def test_email_belongs_to_its_submission_and_stops_after_a_decision(client, sign_in, db, prepared):
    sign_in("underwriter")
    data = {"subject": "x", "body": "x"}
    assert client.post(f"/submissions/FR-1002/email/{prepared.id}", data=data).status_code == 422
    client.post("/submissions/FR-1001/decision", data={"action": "decline", "reason": "Test"})
    assert approve(client, prepared).status_code == 422


def test_reading_again_replaces_the_draft_but_does_not_ask_twice(client, sign_in, db, prepared):
    reading.run(reading.start(db, get_sub(db)))
    assert [e.status for e in get_sub(db).emails] == ["replaced", "draft"]
    sign_in("assistant")
    approve(client, get_sub(db).draft)
    reading.run(reading.start(db, get_sub(db)))
    assert get_sub(db).draft is None and len(get_sub(db).emails) == 2
