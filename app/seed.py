"""Made-up sample submissions. The facts come from the intake agent, not from here."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.decisions import snapshot
from app.models import AuditEvent, Submission

SAMPLES = [
    ("FR-1001", "Halden Brokerage", "Delmar Print Works"),
    ("FR-1002", "Pike and Lowe", "Tolland Furniture"),
    ("FR-1003", "Carrow Partners", "Benning Hotels"),
    ("FR-1004", "Orchard Risk", "Kessler Machine Shop"),
]


def seed(db: Session) -> None:
    if db.scalar(select(Submission.id).limit(1)):
        return
    for ref, broker, insured in SAMPLES:
        sub = Submission(reference=ref, broker=broker, insured=insured, business="", missing=[])
        db.add(sub)
        db.flush()
        db.add(AuditEvent(submission_id=sub.id, action="received", actor="Sample data",
                          actor_role="system", snapshot=snapshot(sub)))
    db.commit()
