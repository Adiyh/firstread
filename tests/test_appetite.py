import copy

import pytest

from app import appetite, documents, intake, llm, reading
from tests.test_intake import DELMAR, FakeModel, get_sub, judged


def read(**changes):
    facts = {**copy.deepcopy(DELMAR), **changes}
    return intake.read_submission(documents.load("FR-1001"), FakeModel(facts, facts))


def sites(**changes):
    return [{**loc, **changes} for loc in copy.deepcopy(DELMAR["locations"])]


def by_rule(result):
    return {r["rule"]: r for r in result["rules"]}


def test_delmar_is_referred_with_the_open_question():
    result = appetite.assess(read(), FakeModel(judged()))
    rec = result["recommendation"]
    assert (rec["action"], rec["appetite"], rec["role"]) == ("refer", "exception", "senior_underwriter")
    assert rec["reasons"] == ["BLD-4: About BLD-4."]
    assert rec["open_points"] == ["Missing: Year built for 1200 Summit Road, Akron"]


def test_code_wins_when_the_agent_misses_an_exception():
    wrong = judged(BLD_4=("meets", []))
    fake = FakeModel(wrong, wrong)
    row = by_rule(appetite.assess(read(), fake))["BLD-4"]
    assert len(fake.calls) == 2 and "BLD-4" in fake.calls[1]["messages"][-1]["content"]
    assert (row["result"], row["by"]) == ("exception", "code") and "1200 Summit Road" in row["explanation"]


def test_skipped_and_invented_answers_never_count_as_met():
    bad = judged(IND_1=("exception", []), IND_2=("meets", ["locations[9]"]))
    bad["rules"] = [r for r in bad["rules"] if r["rule"] != "CLM-1"]
    bad["rules"].append({"rule": "XYZ-1", "result": "meets", "explanation": "", "facts": []})
    result = appetite.assess(read(), FakeModel(bad, bad))
    assert {by_rule(result)[r]["result"] for r in ("IND-1", "IND-2", "CLM-1")} == {"unknown"}
    assert set(by_rule(result)) == set(appetite.RULES)


def rows(**results):
    return [{"rule": r, "result": results.get(r.replace("-", "_"), "meets"), "explanation": "x"} for r in appetite.RULES]


CLEAN = {"missing": [], "conflicts": [], "problems": {}, "insured_value": 5_000_000}


@pytest.mark.parametrize("results,facts,action,fit", [
    ({}, {}, "quote", "within"),
    ({"STA_1": "exception"}, {}, "decline", "exception"),
    ({"BLD_2": "exception"}, {}, "refer", "exception"),
    ({"CLM_1": "unknown"}, {}, "hold", "unclear"),
    ({}, {"conflicts": ["Totals differ."]}, "hold", "within"),
    ({}, {"problems": {"business": "?"}}, "hold", "within"),
])
def test_recommendations(results, facts, action, fit):
    rec = appetite.recommend(rows(**results), {**CLEAN, **facts})
    assert (rec["action"], rec["appetite"]) == (action, fit)


@pytest.mark.parametrize("facts,rule,result", [
    ({"locations": sites(state="TX")}, "STA-1", "exception"),
    ({"locations": sites(year_built=1969)}, "BLD-3", "exception"),
    ({"locations": sites(year_built=1970)}, "BLD-3", "meets"),
    ({"locations": []}, "BLD-3", "unknown"),
    ({"locations": sites(insured_value=5_000_000, construction="Joisted masonry", sprinklers=False)}, "BLD-4", "meets"),
    ({"locations": sites(insured_value=5_000_001, construction="Joisted masonry", sprinklers=None)}, "BLD-4", "unknown"),
    ({"claims_history_provided": False}, "CLM-1", "unknown"),
    ({"claims_history_provided": False}, "CLM-2", "unknown"),
    ({"claims": DELMAR["claims"] * 4}, "CLM-2", "exception"),
    ({"claims": [{**DELMAR["claims"][0], "amount_paid": 250_001}]}, "CLM-2", "exception"),
    ({"claims": []}, "CLM-2", "meets"),
])
def test_fixed_checks(facts, rule, result):
    assert appetite.checked_by_code({**DELMAR, **facts})[rule][0] == result


def test_claims_history_not_sent_is_a_gap_not_a_broken_rule():
    wrong = judged(BLD_3=("meets", []), BLD_4=("meets", []), CLM_1=("exception", ["claims_history_provided"]))
    facts = read(claims=[], claims_history_provided=False, locations=sites(construction="Fire resistive", year_built=2001))
    result = appetite.assess(facts, FakeModel(wrong, wrong))
    assert (by_rule(result)["CLM-1"]["result"], result["recommendation"]["action"]) == ("unknown", "hold")


def test_failed_check_keeps_the_reading_and_can_be_retried(client, sign_in, db, monkeypatch):
    fakes = [FakeModel(DELMAR), FakeModel(status=402), FakeModel(judged())]
    monkeypatch.setattr(llm, "make_http", lambda: fakes.pop(0))
    sign_in("assistant")
    client.post("/submissions/FR-1001/run/intake")
    page = client.get("/submissions/FR-1001").text
    assert "appetite check failed" in page and "Check appetite" in page
    assert get_sub(db).reading and get_sub(db).appetite is None
    client.post("/submissions/FR-1001/run/appetite")
    assert get_sub(db).appetite == "exception"


def test_senior_can_quote_an_exception_but_underwriter_cannot(client, sign_in, db, monkeypatch):
    monkeypatch.setattr(llm, "make_http", lambda: FakeModel(judged()) if get_sub(db).reading else FakeModel(DELMAR))
    sign_in("assistant")
    client.post("/submissions/FR-1001/run/intake")
    quote = {"action": "quote", "reason": "Sprinklers agreed"}
    sign_in("underwriter")
    assert client.post("/submissions/FR-1001/decision", data=quote).status_code == 422
    sign_in("senior")
    assert "Saved as record" in client.post("/submissions/FR-1001/decision", data=quote).text


def test_new_reading_makes_the_old_check_out_of_date(client, db, monkeypatch):
    monkeypatch.setattr(llm, "make_http", lambda: FakeModel(DELMAR))
    assert reading.start(db, get_sub(db), "appetite") is None  # Nothing has been read yet.
    reading.run(reading.start(db, get_sub(db)))
    monkeypatch.setattr(llm, "make_http", lambda: FakeModel(judged()))
    reading.run(reading.start(db, get_sub(db), "appetite"))
    assert get_sub(db).assessment
    fakes = [FakeModel(DELMAR), FakeModel(status=402)]
    monkeypatch.setattr(llm, "make_http", lambda: fakes.pop(0))
    reading.run(reading.start(db, get_sub(db)))
    assert get_sub(db).assessment is None and get_sub(db).appetite is None
