from sqlalchemy import update
from sqlalchemy.orm import Session

from app.authority import referral_target, why_blocked
from app.models import AuditEvent, BrokerEmail, Submission, now

STATUS = {"quote": "quoted", "decline": "declined", "refer": "referred"}


class DecisionError(Exception):
    pass


def snapshot(sub: Submission) -> dict:
    """The information we had at this moment, kept with the event."""
    return {
        "insured": sub.insured,
        "business": sub.business,
        "broker": sub.broker,
        "insured_value": sub.insured_value,
        "start_date": sub.start_date.isoformat() if sub.start_date else None,
        "missing": list(sub.missing),
        "appetite": sub.appetite,
        "guide_version": sub.guide_version,
        "reading": sub.reading,
        "assessment": sub.assessment,
    }


def decide(db: Session, sub: Submission, user: dict, action: str, reason: str) -> AuditEvent:
    reason = reason.strip()
    blocked = why_blocked(user["role"], action, sub)
    if blocked:
        raise DecisionError(blocked)
    if not reason:
        raise DecisionError("Write the reason for this decision.")

    target = None
    if action == "refer":
        target = referral_target(user["role"], sub.insured_value, sub.appetite)
    # Conditional update: if someone else decided first, no row matches.
    referred = (
        Submission.referred_to.is_(None)
        if sub.referred_to is None
        else Submission.referred_to == sub.referred_to
    )
    result = db.execute(
        update(Submission)
        .where(Submission.id == sub.id, Submission.status == sub.status, referred)
        .values(status=STATUS[action], referred_to=target)
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        db.rollback()
        raise DecisionError("Someone else just updated this submission. Reload and check it.")
    facts = snapshot(sub)
    if target:
        facts["referred_to"] = target
    event = AuditEvent(
        submission_id=sub.id, action=STATUS[action], actor=user["name"],
        actor_role=user["role"], reason=reason, snapshot=facts,
    )
    db.add(event)
    db.commit()
    db.refresh(sub)
    return event


def approve_email(db: Session, sub: Submission, user: dict, email_id: int, subject: str, body: str) -> None:
    """Records the approved wording. The app never sends email: a person copies it into their own."""
    subject, body = " ".join(subject.split()), body.replace("\r\n", "\n").strip()
    if user["role"] == "compliance":
        raise DecisionError("Compliance can read emails but not approve them.")
    if sub.status not in ("open", "referred"):
        raise DecisionError(f"This submission is already {sub.status}.")
    if not subject or not body:
        raise DecisionError("The email needs a subject and a message.")
    if len(subject) > 250:
        raise DecisionError("The subject is too long.")
    draft = db.get(BrokerEmail, email_id)
    drafted_subject = draft.subject if draft else None
    result = db.execute(
        update(BrokerEmail)
        .where(BrokerEmail.id == email_id, BrokerEmail.submission_id == sub.id, BrokerEmail.status == "draft")
        .values(status="approved", subject=subject, body=body, approved_by=user["name"], approved_at=now())
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        db.rollback()
        raise DecisionError("This draft was already approved or replaced. Reload and check it.")
    email = db.get(BrokerEmail, email_id, populate_existing=True)
    db.add(AuditEvent(
        submission_id=sub.id, action="approved", actor=user["name"], actor_role=user["role"],
        snapshot={**snapshot(sub), "email": {
            "to": sub.broker, "subject": subject, "body": body, "edited": body != email.drafted_body or subject != drafted_subject}},
    ))
    db.commit()
