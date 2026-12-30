import copy
import io

import pytest
from openpyxl import Workbook

from app import documents, intake, llm, reading, uploads
from tests.test_email import approve
from tests.test_intake import DELMAR, FakeModel, get_sub, judged, src

REPLY = "Hello,\nThe Akron warehouse at 1200 Summit Road was built in 1988.\nHalden Brokerage"


def answered():
    facts = copy.deepcopy(DELMAR)
    facts["locations"][2] |= {"year_built": 1988, "other_sources": [
        src("broker-reply.txt", "1200 Summit Road was built in 1988")]}
    return facts


def add(client, note="", files=(), ref="FR-1001"):
    return client.post(f"/submissions/{ref}/documents", data={"note": note},
                       files=[("files", f) for f in files] or [("files", ("", b""))])


def sheet(rows=(("a", 1),)):
    book, out = Workbook(), io.BytesIO()
    for row in rows:
        book.active.append(row)
    book.save(out)
    return out.getvalue()


def test_reply_answers_the_question_and_the_recommendation_updates(client, sign_in, db, monkeypatch):
    monkeypatch.setattr(llm, "make_http", lambda: FakeModel(DELMAR))
    reading.run(reading.start(db, get_sub(db)))
    sign_in("assistant")
    approve(client, get_sub(db).draft)
    seen = []

    def after_reply():
        seen.append(FakeModel(answered(), judged(BLD_3=("meets", []))))
        return seen[-1]

    monkeypatch.setattr(llm, "make_http", after_reply)
    page = add(client, REPLY.replace("\n", "\r\n")).text
    page = client.get("/submissions/FR-1001").text
    assert "broker-reply.txt, line 2" in page and "locations.xlsx, Locations row 4" in page
    sub = get_sub(db)
    assert sub.missing == [] and sub.reading["problems"] == {} and sub.draft is None
    assert [e.action for e in sub.events][-3:] == ["added", "read", "checked"]
    assert sub.reading["documents"][-1]["name"] == "broker-reply.txt"
    prompt = " ".join(b.get("text", "") for b in seen[0].calls[0]["messages"][1]["content"])
    assert "Document: broker-reply.txt\nReceived later" in prompt
    assert "Broker replied" in client.get("/").text


def test_a_detail_from_a_reply_must_really_be_there():
    docs = documents.load("FR-1001") + [documents.Document("broker-reply.txt", REPLY.encode(), True)]
    wrong = answered()
    wrong["locations"][2]["year_built"] = 1998
    _, problems = intake.check_sources(intake.Intake.model_validate(wrong), docs)
    assert list(problems) == ["locations[2]"]


def test_new_submission_with_files(client, sign_in, db, monkeypatch):
    monkeypatch.setattr(llm, "make_http", lambda: FakeModel(status=402))
    sign_in("assistant")
    pdf = (documents.SAMPLES / "FR-1001" / "application.pdf").read_bytes()
    page = client.post("/new", data={"broker": "Acme <b>", "insured": "Test Co", "note": "Please quote"},
                       files=[("files", ("../../My form.PDF", pdf)), ("files", ("My form.pdf", pdf))])
    assert page.url.path == "/submissions/FR-1005" and "Acme &lt;b&gt;" in page.text
    names = [u.name for u in get_sub(db, "FR-1005").uploads]
    assert names == ["My form.pdf", "My form-2.pdf", "email.txt"]
    shown = client.get("/submissions/FR-1005/documents/My form.pdf")
    assert shown.content == pdf and shown.headers["x-content-type-options"] == "nosniff"
    assert client.get("/submissions/FR-1001/documents/My form.pdf").status_code == 404


@pytest.mark.parametrize("name,content,message", [
    ("run.exe", b"MZ", "use a PDF"),
    ("page.html", b"<script>", "use a PDF"),
    ("empty.txt", b"", "is empty"),
    ("blank.txt", b" \n ", "no text"),
    ("broken.pdf", b"not a pdf", "could not be opened"),
    ("broken.xlsx", b"not a sheet", "could not be opened"),
    ("big.txt", b"x" * 5_000_001, "larger than 5 MB"),
    ("long.txt", b"word " * 50_000, "too much text"),
])
def test_unusable_files_are_refused_and_nothing_is_saved(client, sign_in, db, name, content, message):
    sign_in("assistant")
    page = add(client, "Good message", [("good.xlsx", sheet()), (name, content)])
    assert page.status_code == 422 and message in page.text and "Good message" in page.text
    assert get_sub(db).uploads == [] and get_sub(db).runs == []


def test_empty_reply_and_bad_new_submission(client, sign_in, db):
    sign_in("assistant")
    assert "Add a message or at least one file" in add(client).text
    page = client.post("/new", data={"broker": "A", "insured": "B", "note": ""})
    assert page.status_code == 422 and get_sub(db, "FR-1005") is None
    assert client.post("/new", data={"broker": " ", "insured": "B", "note": "x"}).status_code == 422


def test_who_can_add_and_when(client, sign_in, db):
    sign_in("compliance")
    assert add(client, "Hi").status_code == 422
    assert client.post("/new", data={"broker": "A", "insured": "B", "note": "x"}).status_code == 422
    sign_in("underwriter")
    run_id = reading.start(db, get_sub(db))
    assert "still working" in add(client, "Hi").text
    reading.fail_interrupted(db)
    client.post("/submissions/FR-1001/decision", data={"action": "decline", "reason": "Test"})
    assert "already declined" in add(client, "Hi").text
    assert run_id and get_sub(db).uploads == []


def test_file_limit_and_names():
    assert uploads.clean_name("C:\\x\\Schedule <1>.XLSX", {"Schedule _1_.xlsx"}) == "Schedule _1_-2.xlsx"
    assert uploads.clean_name("...pdf", set()).endswith("pdf")


def test_spreadsheet_rows_drop_trailing_blanks():
    doc = documents.Document("s.xlsx", sheet([("a", None, 2, None), (None, None), (0, None)]))
    assert list(doc.places.values()) == ["a | (blank) | 2", "0"]
