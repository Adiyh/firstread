from datetime import date, datetime, timezone

from sqlalchemy import JSON, BigInteger, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


def now() -> datetime:
    return datetime.now(timezone.utc)


class Submission(Base):
    __tablename__ = "submissions"

    id: Mapped[int] = mapped_column(primary_key=True)
    reference: Mapped[str] = mapped_column(String(20), unique=True)
    broker: Mapped[str] = mapped_column(String(120))
    insured: Mapped[str] = mapped_column(String(160))
    business: Mapped[str] = mapped_column(String(160))
    # Whole US dollars. None means the broker has not told us.
    insured_value: Mapped[int | None] = mapped_column(BigInteger)
    start_date: Mapped[date | None]
    missing: Mapped[list] = mapped_column(JSON, default=list)
    # None = not checked yet; otherwise "within", "exception" or "unclear".
    appetite: Mapped[str | None] = mapped_column(String(20))
    guide_version: Mapped[str | None] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20), default="open")
    referred_to: Mapped[str | None] = mapped_column(String(30))
    received_at: Mapped[datetime] = mapped_column(default=now)

    events: Mapped[list["AuditEvent"]] = relationship(order_by="AuditEvent.id")
    runs: Mapped[list["AgentRun"]] = relationship(order_by="AgentRun.id")

    emails: Mapped[list["BrokerEmail"]] = relationship(order_by="BrokerEmail.id")

    @property
    def draft(self) -> "BrokerEmail | None":
        return next((e for e in reversed(self.emails) if e.status == "draft"), None)

    @property
    def sent_email(self) -> "BrokerEmail | None":
        return next((e for e in reversed(self.emails) if e.status == "sent"), None)

    def _runs(self, agent: str) -> list["AgentRun"]:
        return [r for r in self.runs if r.agent == agent]

    @property
    def running(self) -> "AgentRun | None":
        return next((r for r in self.runs if r.status == "running"), None)

    @property
    def failed(self) -> "AgentRun | None":
        """The latest run, if it failed."""
        return self.runs[-1] if self.runs and self.runs[-1].status == "failed" else None

    def _last_reading(self) -> "AgentRun | None":
        return next((r for r in reversed(self._runs("intake")) if r.status == "done"), None)

    @property
    def reading(self) -> dict | None:
        """The latest finished reading by the intake agent."""
        run = self._last_reading()
        return run.result if run else None

    @property
    def assessment(self) -> dict | None:
        """The latest finished appetite check of that reading. Older ones are out of date."""
        reading = self._last_reading()
        return next((r.result for r in reversed(self._runs("appetite"))
                     if r.status == "done" and reading and r.id > reading.id), None)


class AuditEvent(Base):
    """What happened, who did it, and what was known then. Rows are only ever added."""

    __tablename__ = "audit_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    submission_id: Mapped[int] = mapped_column(ForeignKey("submissions.id"), index=True)
    action: Mapped[str] = mapped_column(String(30))
    actor: Mapped[str] = mapped_column(String(80))
    actor_role: Mapped[str] = mapped_column(String(30))
    reason: Mapped[str] = mapped_column(Text, default="")
    snapshot: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(default=now)


class AgentRun(Base):
    __tablename__ = "agent_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    submission_id: Mapped[int] = mapped_column(ForeignKey("submissions.id"), index=True)
    agent: Mapped[str] = mapped_column(String(30))
    status: Mapped[str] = mapped_column(String(20), default="running")  # running, done, failed
    result: Mapped[dict | None] = mapped_column(JSON)
    error: Mapped[str] = mapped_column(Text, default="")
    started_at: Mapped[datetime] = mapped_column(default=now)
    finished_at: Mapped[datetime | None]


class BrokerEmail(Base):
    __tablename__ = "broker_emails"

    id: Mapped[int] = mapped_column(primary_key=True)
    submission_id: Mapped[int] = mapped_column(ForeignKey("submissions.id"), index=True)
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft, sent, replaced
    subject: Mapped[str] = mapped_column(String(250))
    body: Mapped[str] = mapped_column(Text)
    drafted_body: Mapped[str] = mapped_column(Text)  # What the agent wrote, before any edits.
    points: Mapped[list] = mapped_column(JSON, default=list)
    sent_by: Mapped[str | None] = mapped_column(String(80))
    sent_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(default=now)


class PolicyRecord(Base):
    """Storage for the stand-in policy system. Only app/policy_api.py touches it."""

    __tablename__ = "policy_records"

    id: Mapped[int] = mapped_column(primary_key=True)
    reference: Mapped[str] = mapped_column(String(20), unique=True)
    payload: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(default=now)
