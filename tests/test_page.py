"""The page script swaps parts by id, so every state must serve the same parts."""
import re

import pytest

from app import llm, reading
from app.models import BrokerEmail, now
from tests.test_email import approve
from tests.test_intake import DELMAR, FakeModel, get_sub


@pytest.fixture
def prepared(db, monkeypatch):
    monkeypatch.setattr(llm, "make_http", lambda: FakeModel(DELMAR))
    reading.run(reading.start(db, get_sub(db)))
    return get_sub(db).draft


def parts(html):
    found = re.findall(r'<\w+ id="([\w-]+)"[^>]*? data-part', html)
    assert len(found) == html.count("data-part")
    return found


def test_every_state_serves_the_same_parts(client, sign_in, db, monkeypatch):
    sign_in("assistant")
    url = "/submissions/FR-1001"
    unread = client.get(url).text
    run_id = reading.start(db, get_sub(db))
    running = client.get(url).text
    assert 'data-running="intake"' in running and 'aria-current="step">Reading documents' in running
    monkeypatch.setattr(llm, "make_http", lambda: FakeModel(DELMAR))
    reading.run(run_id)
    ready = client.get(url).text
    assert 'data-running=""' in ready and "Approve draft" in ready
    refused = approve(client, get_sub(db).draft, subject=" ").text
    sign_in("compliance")
    readonly = client.get(url).text
    assert parts(unread) == parts(running) == parts(ready) == parts(refused) == parts(readonly)
    assert len(set(parts(unread))) == len(parts(unread)) > 10


def test_progress_changes_when_an_agent_starts_and_finishes(client, sign_in, db):
    url = "/submissions/FR-1001/progress"
    assert client.get(url).url.path == "/login"
    sign_in("assistant")
    states = [client.get(url).json()["state"]]
    reading.start(db, get_sub(db))
    states.append(client.get(url).json()["state"])
    reading.fail_interrupted(db)
    states.append(client.get(url).json()["state"])
    assert states[0] == "none" and len(set(states)) == 3
    assert f'data-state="{states[2]}"' in client.get("/submissions/FR-1001").text


def test_changing_only_the_subject_counts_as_an_edit(client, sign_in, db, prepared):
    sign_in("assistant")
    approve(client, prepared, subject="One question")
    assert get_sub(db).events[-1].snapshot["email"]["edited"] is True


def test_approving_unchanged_text_is_not_an_edit_and_can_be_copied(client, sign_in, db, prepared):
    sign_in("assistant")
    page = approve(client, prepared).text
    assert get_sub(db).events[-1].snapshot["email"]["edited"] is False
    assert 'data-copy="approved-text"' in page and "Subject: Delmar Print Works" in page


def test_emails_approved_under_the_old_name_still_show(client, sign_in, db, prepared):
    email = db.get(BrokerEmail, prepared.id)
    email.status, email.approved_by, email.approved_at = "sent", "Priya Nolan", now()
    db.commit()
    sign_in("assistant")
    assert "Approved by Priya Nolan" in client.get("/submissions/FR-1001").text


def test_forms_the_script_sends_have_an_address_and_it_is_read_safely(client, sign_in, db, prepared):
    """Buttons named "action" hide form.action, which once broke every decision in the browser."""
    script = client.get("/static/app.js").text.replace("Not form.action", "")
    assert not re.search(r"form\??\.action", script)
    sign_in("underwriter")
    for url in ("/submissions/FR-1001", "/new"):
        forms = re.findall(r"<form data-live[^>]*>", client.get(url).text)
        assert forms and all('action="/' in f for f in forms)
