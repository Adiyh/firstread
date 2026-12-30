"""Runs the intake agent in the background and saves what it found."""
import logging
from datetime import date

from sqlalchemy import update
from sqlalchemy.orm import Session

from app import documents, intake
from app.db import SessionLocal
from app.decisions import snapshot
from app.models import AgentRun, AuditEvent, Submission, now

log = logging.getLogger("firstread")


def fail_interrupted(db: Session) -> None:
    """A restart kills background work, so nothing marked running can still be running."""
    db.execute(update(AgentRun).where(AgentRun.status == "running").values(
        status="failed", error="The app restarted during the reading. Try again.", finished_at=now()))
    db.commit()


def start(db: Session, sub: Submission) -> int | None:
    # Lock the row (on Postgres) so two clicks can't start two paid runs.
    db.refresh(sub, with_for_update=True)
    if sub.last_run and sub.last_run.status == "running":
        db.rollback()
        return None
    run = AgentRun(submission_id=sub.id, agent="intake")
    db.add(run)
    db.commit()
    return run.id


def run(run_id: int) -> None:
    with SessionLocal() as db:
        reference = db.get(Submission, db.get(AgentRun, run_id).submission_id).reference
    try:
        result, error = intake.read_submission(documents.load(reference)), ""
    except intake.IntakeError as exc:
        log.warning("Intake failed for %s: %s", reference, exc, exc_info=exc.__cause__)
        result, error = None, str(exc)
    except Exception:
        log.exception("Intake crashed for %s", reference)
        result, error = None, "Something went wrong while reading. Try again."

    with SessionLocal() as db:
        agent_run = db.get(AgentRun, run_id)
        sub = db.get(Submission, agent_run.submission_id, with_for_update=True)
        if result and sub.status not in ("open", "referred"):
            result, error = None, "A decision was made before the reading finished, so it was not used."
        agent_run.status = "done" if result else "failed"
        agent_run.result, agent_run.error, agent_run.finished_at = result, error, now()
        if result:
            facts = result["facts"]
            sub.business = (facts["business"] or {}).get("value", "")[:160]
            start_date = facts["start_date"]
            sub.start_date = date.fromisoformat(start_date["value"]) if start_date else None
            sub.insured_value = result["insured_value"]
            sub.missing = result["missing"]
            # New facts make any earlier appetite check out of date.
            sub.appetite = sub.guide_version = None
            db.flush()
            db.add(AuditEvent(submission_id=sub.id, action="read", actor="Intake agent",
                              actor_role="system", snapshot=snapshot(sub)))
        db.commit()
