"""Runs the agents in the background and saves what they found."""
import logging
from datetime import date

from sqlalchemy import update
from sqlalchemy.orm import Session

from app import appetite, documents, intake
from app.db import SessionLocal
from app.decisions import snapshot
from app.models import AgentRun, AuditEvent, Submission, now

log = logging.getLogger("firstread")


def fail_interrupted(db: Session) -> None:
    """A restart kills background work, so nothing marked running can still be running."""
    db.execute(update(AgentRun).where(AgentRun.status == "running").values(
        status="failed", error="The app restarted before this finished. Try again.", finished_at=now()))
    db.commit()


def start(db: Session, sub: Submission, agent: str = "intake") -> int | None:
    # Lock the row (on Postgres) so two clicks can't start two paid runs.
    db.refresh(sub, with_for_update=True)
    if sub.running or (agent == "appetite" and sub.reading is None):
        db.rollback()
        return None
    run = AgentRun(submission_id=sub.id, agent=agent)
    db.add(run)
    db.commit()
    return run.id


def _save_reading(sub: Submission, result: dict) -> None:
    facts = result["facts"]
    sub.business = (facts["business"] or {}).get("value", "")[:160]
    start_date = facts["start_date"]
    sub.start_date = date.fromisoformat(start_date["value"]) if start_date else None
    sub.insured_value = result["insured_value"]
    sub.missing = result["missing"]
    # New facts make any earlier appetite check out of date.
    sub.appetite = sub.guide_version = None


def _save_assessment(sub: Submission, result: dict) -> None:
    sub.appetite = result["recommendation"]["appetite"]
    sub.guide_version = result["guide_version"]


def run(run_id: int) -> None:
    """Runs one agent. A finished reading goes straight on to the appetite check."""
    with SessionLocal() as db:
        agent_run = db.get(AgentRun, run_id)
        sub = db.get(Submission, agent_run.submission_id)
        agent, reference, reading = agent_run.agent, sub.reference, sub.reading
    try:
        result, error = (intake.read_submission(documents.load(reference)) if agent == "intake"
                         else appetite.assess(reading)), ""
    except (intake.IntakeError, appetite.AppetiteError) as exc:
        log.warning("%s failed for %s: %s", agent, reference, exc, exc_info=exc.__cause__)
        result, error = None, str(exc)
    except Exception:
        log.exception("%s crashed for %s", agent, reference)
        result, error = None, "Something went wrong. Try again."

    next_id = None
    with SessionLocal() as db:
        agent_run = db.get(AgentRun, run_id)
        sub = db.get(Submission, agent_run.submission_id, with_for_update=True)
        if result and sub.status not in ("open", "referred"):
            result, error = None, "A decision was made before this finished, so it was not used."
        agent_run.status = "done" if result else "failed"
        agent_run.result, agent_run.error, agent_run.finished_at = result, error, now()
        if result:
            (_save_reading if agent == "intake" else _save_assessment)(sub, result)
            db.flush()
            db.add(AuditEvent(
                submission_id=sub.id, action="read" if agent == "intake" else "checked",
                actor=f"{agent.capitalize()} agent", actor_role="system", snapshot=snapshot(sub)))
            if agent == "intake":
                follow_up = AgentRun(submission_id=sub.id, agent="appetite")
                db.add(follow_up)
                db.flush()
                next_id = follow_up.id
        db.commit()
    if next_id:
        run(next_id)
