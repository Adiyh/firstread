"""Who may decide what. Plain code on purpose: these rules never go to a model."""

UNDERWRITER = "underwriter"
SENIOR = "senior_underwriter"
CUO = "chief_underwriting_officer"

LADDER = [UNDERWRITER, SENIOR, CUO]
QUOTE_LIMITS = {UNDERWRITER: 10_000_000, SENIOR: 50_000_000, CUO: None}
ROLE_NAMES = {
    "assistant": "Underwriting assistant",
    UNDERWRITER: "Underwriter",
    SENIOR: "Senior underwriter",
    CUO: "Chief Underwriting Officer",
    "compliance": "Compliance lead",
}


def role_for_value(insured_value: int) -> str:
    for role in LADDER:
        limit = QUOTE_LIMITS[role]
        if limit is None or insured_value <= limit:
            return role
    raise AssertionError("the last role has no limit")


def required_role(insured_value: int | None, appetite: str | None) -> str | None:
    """Lowest role that may quote, or None while the value is unknown."""
    if insured_value is None:
        return None
    role = role_for_value(insured_value)
    # Assumption: an exception, or a file we can't show fits the guide, needs a senior underwriter.
    if appetite in ("exception", "unclear") and role == UNDERWRITER:
        return SENIOR
    return role


def referral_target(role: str, insured_value: int | None, appetite: str | None) -> str | None:
    """Next role up, or higher if the file needs it. None at the top of the ladder."""
    step = LADDER.index(role) + 1
    if step >= len(LADDER):
        return None
    needed = required_role(insured_value, appetite)
    return LADDER[max(step, LADDER.index(needed) if needed else 0)]


def why_blocked(role: str, action: str, sub) -> str | None:
    """The reason this person can't take this action, or None if they can."""
    if action not in ("quote", "decline", "refer"):
        return "Unknown decision."
    if role not in LADDER:
        return "Only underwriters can decide on a submission."
    if sub.status not in ("open", "referred"):
        return f"This submission is already {sub.status}."
    if sub.referred_to and LADDER.index(role) < LADDER.index(sub.referred_to):
        return f"This was referred to the {ROLE_NAMES[sub.referred_to]}."
    if action == "refer" and role == CUO:
        return "There is no higher authority to refer to."
    if action == "quote":
        if sub.insured_value is None:
            return "The insured value is missing."
        if sub.appetite is None:
            return "The appetite check has not been done."
        needed = required_role(sub.insured_value, sub.appetite)
        if LADDER.index(role) < LADDER.index(needed):
            return f"This needs the {ROLE_NAMES[needed]}. Refer it instead."
    return None
