"""Made-up sample submissions. The facts come from the intake agent, not from here."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.decisions import snapshot
from app.models import AuditEvent, Submission

# Reference (also the folder in samples/), broker, insured, and what the sample shows.
SAMPLES = [
    ("FR-1001", "Halden Brokerage", "Delmar Print Works",
     "A missing detail and an exception to the guide. Start here."),
    ("FR-1002", "Pike and Lowe", "Tolland Furniture",
     "A complete submission that fits the guide."),
    ("FR-1003", "Carrow Partners", "Benning Hotels",
     "Two documents that disagree on the insured value."),
    ("FR-1004", "Orchard Risk", "Kessler Machine Shop",
     "An email with most of the paperwork missing."),
]


def seed(db: Session) -> None:
    if db.scalar(select(Submission.id).limit(1)):
        return
    for ref, broker, insured, _ in SAMPLES:
        sub = Submission(reference=ref, broker=broker, insured=insured, business="", missing=[])
        db.add(sub)
        db.flush()
        db.add(AuditEvent(submission_id=sub.id, action="received", actor="Sample data",
                          actor_role="system", snapshot=snapshot(sub)))
    db.commit()
