from types import SimpleNamespace

import pytest

from app.authority import CUO, SENIOR, UNDERWRITER, referral_target, required_role, why_blocked


@pytest.mark.parametrize("value,appetite,role", [
    (10_000_000, "within", UNDERWRITER),
    (10_000_001, "within", SENIOR),
    (50_000_000, "within", SENIOR),
    (50_000_001, "within", CUO),
    (1, "exception", SENIOR),
    (1, "unclear", SENIOR),
    (60_000_000, "exception", CUO),
    (None, "within", None),
])
def test_required_role(value, appetite, role):
    assert required_role(value, appetite) == role


def test_referral_skips_levels_when_the_value_needs_it():
    assert referral_target(UNDERWRITER, 1_000_000, "within") == SENIOR
    assert referral_target(UNDERWRITER, 60_000_000, "within") == CUO
    assert referral_target(SENIOR, None, None) == CUO
    assert referral_target(CUO, 1, "within") is None


def file(**kw):
    return SimpleNamespace(**{"status": "open", "referred_to": None, "appetite": "within",
                              "insured_value": 5_000_000, **kw})


def test_quote_rules():
    assert why_blocked(UNDERWRITER, "quote", file()) is None
    assert why_blocked(UNDERWRITER, "quote", file(appetite=None))
    assert why_blocked(UNDERWRITER, "quote", file(insured_value=None))
    assert why_blocked(UNDERWRITER, "quote", file(appetite="exception"))
    assert why_blocked(SENIOR, "quote", file(appetite="exception")) is None


@pytest.mark.parametrize("role", ["assistant", "compliance"])
@pytest.mark.parametrize("action", ["quote", "decline", "refer"])
def test_only_underwriters_decide(role, action):
    assert why_blocked(role, action, file())
