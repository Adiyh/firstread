"""Made-up sample submissions. Delmar's details follow the client brief."""
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.decisions import snapshot
from app.models import AuditEvent, Submission

SAMPLES = [
    ("FR-1001", "Halden Brokerage", "Delmar Print Works", "Commercial printing",
     18_400_000, date(2027, 3, 1), ["Year built"]),
    ("FR-1002", "Pike and Lowe", "Tolland Furniture", "Furniture maker",
     7_900_000, date(2027, 2, 15), []),
    ("FR-1003", "Carrow Partners", "Benning Hotels", "Hotels",
     62_500_000, date(2027, 4, 1), []),
    ("FR-1004", "Orchard Risk", "Kessler Machine Shop", "Metal machining",
     None, date(2027, 2, 1), ["Schedule of values", "Claims history"]),
]


def seed(db: Session) -> None:
    if db.scalar(select(Submission.id).limit(1)):
        return
    for ref, broker, insured, business, value, start, missing in SAMPLES:
        sub = Submission(reference=ref, broker=broker, insured=insured, business=business,
                         insured_value=value, start_date=start, missing=missing)
        db.add(sub)
        db.flush()
        db.add(AuditEvent(submission_id=sub.id, action="received", actor="Sample data",
                          actor_role="system", snapshot=snapshot(sub)))
    db.commit()
