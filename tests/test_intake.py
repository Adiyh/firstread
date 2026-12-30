import copy
import json
import re

import httpx
import pytest
from sqlalchemy import select

from app import appetite, documents, intake, llm, reading
from app.models import AgentRun, Submission


def src(document, quote):
    return {"document": document, "quote": quote}


def loc(address, city, use, construction, built, sprinklers, value):
    cells = [address, city, "OH", use, construction, built or "(blank)", "Yes" if sprinklers else "No", value]
    return {"address": address, "city": city, "state": "OH", "use": use, "construction": construction,
            "year_built": built, "sprinklers": sprinklers, "insured_value": value,
            "source": src("locations.xlsx", " | ".join(map(str, cells))), "other_sources": []}


DELMAR = {
    "insured_name": {"value": "Delmar Print Works", "source": src("application.pdf", "Delmar Print Works")},
    "business": {"value": "Commercial printing", "source": src("application.pdf", "Commercial printing of brochures")},
    "start_date": {"value": "2027-03-01", "source": src("application.pdf", "March 1, 2027")},
    "cover_requested": {"value": "Property and general liability",
                        "source": src("application.pdf", "Property and general liability")},
    "stated_total_value": {"value": 18400000, "source": src("application.pdf", "$18,400,000")},
    "locations": [
        loc("410 Foundry Street", "Dayton", "Print plant", "Masonry non-combustible", 1994, True, 7200000),
        loc("88 Harbor Avenue", "Toledo", "Print plant", "Masonry non-combustible", 2001, True, 6100000),
        loc("1200 Summit Road", "Akron", "Paper warehouse", "Joisted masonry", None, False, 5100000)],
    "claims_history_provided": True,
    "claims_period": {"value": "January 2022 to December 2026",
                      "source": src("claims-history.pdf", "January 2022 to December 2026")},
    "claims": [{"loss_date": "2024-06-14", "cause": "Water damage", "amount_paid": 84500, "status": "Closed",
                "source": src("claims-history.pdf", "$84,500")}],
}


def judged(**changes):
    """A good appetite answer for Delmar. Changes are rule=(result, facts)."""
    results = {"BLD_3": ("unknown", ["locations[2]"]), "BLD_4": ("exception", ["locations[2]"]), **changes}
    rules = []
    for rule in appetite.RULES:
        result, facts = results.get(rule.replace("-", "_"), ("meets", []))
        rules.append({"rule": rule, "result": result, "explanation": f"About {rule}.", "facts": facts})
    return {"rules": rules}


def written(sent, **changes):
    """An acceptable email answer for whatever points were asked."""
    points = re.findall(r"^(\d+)\. (.+)$", sent["messages"][1]["content"], re.M)
    return {"opening": "Thank you for sending this.", "closing": "Thank you.", "other_questions": [],
            "requests": [{"point": int(n), "question": f"Please help with: {p}"} for n, p in points], **changes}


class FakeModel(httpx.Client):
    """Answers like OpenRouter, without a network."""

    def __init__(self, *answers, finish_reason="stop", status=200, body=None):
        self.answers, self.calls = list(answers), []

        def handle(request):
            self.calls.append(json.loads(request.content))
            if status != 200 or body is not None:
                return httpx.Response(status, json=body or {"error": {"code": status}})
            wanted = self.calls[-1]["response_format"]["json_schema"]["name"]
            key = {"assessment": "rules", "email": "requests", "submission": "locations"}[wanted]
            if self.answers and key in self.answers[0]:
                answer = self.answers.pop(0)
            else:
                answer = judged() if wanted == "assessment" else written(self.calls[-1])
            return httpx.Response(200, json={
                "id": "gen-1", "model": "fake",
                "choices": [{"finish_reason": finish_reason, "message": {"content": json.dumps(answer)}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5, "cost": 0.001}})

        super().__init__(base_url="http://fake/api/v1", transport=httpx.MockTransport(handle))


@pytest.fixture
def docs():
    return documents.load("FR-1001")


def changed(**updates):
    return {**copy.deepcopy(DELMAR), **updates}


def test_every_sample_can_be_read():
    for ref in ("FR-1001", "FR-1002", "FR-1003", "FR-1004"):
        loaded = documents.load(ref)
        assert loaded and all(any(d.places.values()) for d in loaded)


def test_good_reading_is_confirmed_with_places(docs):
    fake = FakeModel(DELMAR)
    result = intake.read_submission(docs, fake)
    assert result["problems"] == {} and len(fake.calls) == 1
    assert result["places"]["locations[2]"] == "Locations row 4"
    assert result["places"]["stated_total_value"] == "page 1"
    assert result["missing"] == ["Year built for 1200 Summit Road, Akron"]
    assert result["conflicts"] == [] and result["insured_value"] == 18_400_000


def test_invented_quote_is_sent_back_and_corrected(docs):
    bad = changed(business={"value": "Bakery", "source": src("application.pdf", "Artisan bakery")})
    fake = FakeModel(bad, DELMAR)
    result = intake.read_submission(docs, fake)
    assert result["attempts"] == 2 and result["problems"] == {}
    assert result["tokens"] == {"input": 20, "output": 10}
    assert result["cost_usd"] == pytest.approx(0.002)
    assert "business" in fake.calls[1]["messages"][-1]["content"]


def test_wrong_number_beside_a_real_quote_is_flagged(docs):
    bad = changed(stated_total_value={"value": 81400000, "source": src("application.pdf", "$18,400,000")})
    result = intake.read_submission(docs, FakeModel(bad, bad))
    assert list(result["problems"]) == ["stated_total_value"]


def test_conflicting_totals_use_the_higher_value(docs):
    facts = intake.Intake.model_validate(
        changed(stated_total_value={"value": 10_000_000, "source": src("application.pdf", "x")}))
    assert "adds up to $18,400,000" in intake.find_conflicts(facts)[0]
    assert intake.insured_value(facts) == 18_400_000


def test_empty_submission_lists_what_is_missing():
    facts = intake.Intake.model_validate(changed(
        start_date=None, stated_total_value=None, locations=[], claims_history_provided=False, claims=[]))
    assert intake.find_missing(facts) == [
        "Start date", "Total insured value on the application", "Schedule of locations and values", "Claims history"]
    assert intake.insured_value(facts) is None


@pytest.mark.parametrize("reason", ["length", "content_filter", "error"])
def test_unfinished_answers_are_not_used(docs, reason):
    with pytest.raises(intake.IntakeError, match=reason):
        intake.read_submission(docs, FakeModel(DELMAR, finish_reason=reason))


@pytest.mark.parametrize("fake,message", [
    (dict(status=401), "rejected the API key"),
    (dict(status=402), "out of credit"),
    (dict(status=429), "busy"),
    (dict(body={"error": {"code": 502}}), "502"),
    (dict(body={"choices": [{"error": {"code": 503}, "message": {}}]}), "no provider available"),
])
def test_openrouter_errors_are_explained(docs, monkeypatch, fake, message):
    monkeypatch.setattr(llm.time, "sleep", lambda _: None)
    with pytest.raises(intake.IntakeError, match=message):
        intake.read_submission(docs, FakeModel(**fake))


def test_request_asks_for_strict_output_and_sends_pdfs(docs):
    fake = FakeModel(DELMAR)
    intake.read_submission(docs, fake, model="some/model")
    sent = fake.calls[0]
    schema = sent["response_format"]["json_schema"]
    assert sent["model"] == "some/model" and schema["strict"]
    assert schema["schema"]["additionalProperties"] is False
    files = [b["file"]["filename"] for b in sent["messages"][1]["content"] if b["type"] == "file"]
    assert files == ["application.pdf", "claims-history.pdf"]
    texts = " ".join(b["text"] for b in sent["messages"][1]["content"] if b["type"] == "text")
    assert "Document: application.pdf" in texts and "$18,400,000" in texts


def test_overlooked_application_is_reported(docs):
    """What the first live reading did: it took everything from the email."""
    email = {k: {"value": v, "source": src("email.txt", q)} for k, v, q in (
        ("insured_name", "Delmar Print Works", "Delmar Print Works"), ("business", "Commercial printer", "commercial printer"),
        ("start_date", "2027-03-01", "March 1, 2027"))}
    result = intake.read_submission(docs, FakeModel(changed(**email, cover_requested=None, stated_total_value=None)))
    assert result["unused"] == ["application.pdf"]
    assert result["missing"][:2] == ["Cover requested", "Total insured value on the application"]


def get_sub(db, ref="FR-1001"):
    db.expire_all()
    return db.scalar(select(Submission).where(Submission.reference == ref))


def test_reading_from_the_page_saves_facts_and_audit(client, sign_in, db, monkeypatch):
    monkeypatch.setattr(llm, "make_http", lambda: FakeModel(DELMAR))
    sign_in("assistant")
    assert "Nobody has read" in client.get("/submissions/FR-1001").text
    page = client.post("/submissions/FR-1001/run/intake").text
    page = client.get("/submissions/FR-1001").text
    assert "locations.xlsx, Locations row 4" in page and "Year built for 1200 Summit Road" in page
    sub = get_sub(db)
    assert sub.insured_value == 18_400_000 and sub.start_date.isoformat() == "2027-03-01"
    event = sub.events[-3]
    assert (event.action, event.actor) == ("read", "Intake agent")
    assert (sub.events[-2].action, sub.appetite) == ("checked", "exception")
    assert "Refer" in page and "About BLD-4." in page and "Checked by" in page and "Please help with: Missing: Year built" in page
    assert len(event.snapshot["reading"]["documents"]) == 4
    sign_in("underwriter")
    client.post("/submissions/FR-1001/decision", data={"action": "decline", "reason": "Test"})
    assert "differs from the agents' recommendation, which was to refer" in client.get("/submissions/FR-1001").text
    assert get_sub(db).events[-1].snapshot["assessment"]["guide_version"] == appetite.GUIDE["version"]
    assert get_sub(db).events[-1].snapshot["reading"]["facts"]["claims"][0]["amount_paid"] == 84500


def test_failed_reading_is_shown_and_changes_nothing(client, sign_in, db, monkeypatch):
    monkeypatch.setattr(llm, "make_http", lambda: FakeModel(DELMAR, finish_reason="content_filter"))
    sign_in("assistant")
    client.post("/submissions/FR-1001/run/intake")
    assert "The last reading failed" in client.get("/submissions/FR-1001").text
    assert get_sub(db).insured_value is None


def test_second_click_does_not_start_a_second_run(client, db):
    sub = get_sub(db)
    assert reading.start(db, sub)
    assert reading.start(db, get_sub(db)) is None
    reading.fail_interrupted(db)
    assert db.scalars(select(AgentRun.status)).all() == ["failed"]


def test_late_reading_does_not_change_a_decided_file(client, sign_in, db, monkeypatch):
    monkeypatch.setattr(llm, "make_http", lambda: FakeModel(DELMAR))
    run_id = reading.start(db, get_sub(db))
    sign_in("underwriter")
    client.post("/submissions/FR-1001/decision", data={"action": "decline", "reason": "Test"})
    reading.run(run_id)
    sub = get_sub(db)
    assert sub.insured_value is None and sub.failed


def test_documents_need_sign_in_and_known_names(client, sign_in):
    url = "/submissions/FR-1001/documents/"
    assert client.get(url + "application.pdf").url.path == "/login"
    sign_in("compliance")
    assert client.get(url + "application.pdf").headers["content-type"] == "application/pdf"
    assert client.get(url + "..%5C..%5C..%5C.env").status_code == 404
    assert client.post("/submissions/FR-1001/run/intake").status_code == 403


def test_guide_page(client, sign_in):
    sign_in("compliance")
    assert "BLD-2" in client.get("/guide").text
