"""Accepts files and replies from brokers. They are kept in the database, with who added them."""
import io
import re
import secrets
import zipfile
from pathlib import Path

from pypdf import PdfReader
from sqlalchemy.orm import Session

from app import documents
from app.decisions import snapshot
from app.models import AuditEvent, Submission, Upload
from app.seed import SAMPLES

TYPES = {".pdf": "application/pdf", ".txt": "text/plain; charset=utf-8",
         ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}
MAX_BYTES = 5_000_000
MAX_FILES = 12
MAX_PAGES = 50
MAX_TEXT = 200_000


class UploadError(Exception):
    """Safe to show to the user."""


def clean_name(name: str, taken: set[str]) -> str:
    """A plain file name that is not used yet in this submission."""
    path = Path(re.split(r"[\\/]", name)[-1])
    stem = re.sub(r"[^A-Za-z0-9 _.-]+", "_", path.stem).strip(" .")[:80] or "file"
    suffix, number, result = path.suffix.lower(), 2, f"{stem}{path.suffix.lower()}"
    while result.lower() in {t.lower() for t in taken}:
        result, number = f"{stem}-{number}{suffix}", number + 1
    return result


def check(name: str, content: bytes) -> None:
    """Refuses files the agents could not read, before anything is saved or paid for."""
    suffix = Path(name).suffix.lower()
    if suffix not in TYPES:
        raise UploadError(f"{name}: use a PDF, an Excel .xlsx file or a .txt file.")
    if not content:
        raise UploadError(f"{name} is empty.")
    if len(content) > MAX_BYTES:
        raise UploadError(f"{name} is larger than 5 MB.")
    try:
        if suffix == ".xlsx":
            with zipfile.ZipFile(io.BytesIO(content)) as z:
                if sum(i.file_size for i in z.infolist()) > 10 * MAX_BYTES:
                    raise UploadError(f"{name} is too large once opened.")
        if suffix == ".pdf" and len(PdfReader(io.BytesIO(content)).pages) > MAX_PAGES:
            raise UploadError(f"{name} has more than {MAX_PAGES} pages.")
        text = documents.Document(name, content).as_text()
    except UploadError:
        raise
    except Exception as exc:  # The parsers raise many kinds of error on damaged or locked files.
        raise UploadError(f"{name} could not be opened. It may be damaged or password protected.") from exc
    if len(text) > MAX_TEXT:
        raise UploadError(f"{name} has too much text for this demo.")
    if not text and suffix != ".pdf":
        raise UploadError(f"{name} has no text in it.")


def add(db: Session, sub: Submission, user: dict, files: list[tuple[str, bytes]], note: str,
        note_name: str, later: bool = True, reason: str = "") -> None:
    """Saves everything or nothing. The caller commits."""
    files = list(files)
    if note.strip():
        files.append((note_name, note.replace("\r\n", "\n").strip().encode()))
    if not files:
        raise UploadError("Add a message or at least one file.")
    taken = {d.name for d in documents.load(sub.reference, sub.uploads)}
    if len(taken) + len(files) > MAX_FILES:
        raise UploadError(f"A submission can have up to {MAX_FILES} documents.")
    added = []
    for original, content in files:
        name = clean_name(original, taken)
        check(name, content)
        taken.add(name)
        upload = Upload(name=name, content=content, later=later, added_by=user["name"])
        sub.uploads.append(upload)
        added.append({"name": name, "sha256": documents.Document(name, content).sha256})
    db.flush()
    db.add(AuditEvent(submission_id=sub.id, action="added" if later else "received", actor=user["name"],
                      actor_role=user["role"], reason=reason, snapshot={**snapshot(sub), "added": added}))


def add_reply(db: Session, sub: Submission, user: dict, files, note: str) -> None:
    db.refresh(sub, with_for_update=True)
    if user["role"] == "compliance":
        raise UploadError("Compliance can read documents but not add them.")
    if sub.status not in ("open", "referred"):
        raise UploadError(f"This submission is already {sub.status}.")
    if sub.running:
        raise UploadError("The agents are still working. Add this when they finish.")
    add(db, sub, user, files, note, "broker-reply.txt")
    db.commit()


def create(db: Session, user: dict, broker: str, insured: str, files, note: str, reason: str = "") -> Submission:
    broker, insured = " ".join(broker.split()), " ".join(insured.split())
    if user["role"] == "compliance":
        raise UploadError("Compliance can read submissions but not add them.")
    if not broker or not insured:
        raise UploadError("Enter the broker and the insured.")
    if len(broker) > 120 or len(insured) > 160:
        raise UploadError("The broker or insured name is too long.")
    sub = Submission(reference=f"new-{secrets.token_hex(6)}", broker=broker, insured=insured, business="", missing=[])
    db.add(sub)
    db.flush()
    sub.reference = f"FR-{1000 + sub.id}"
    db.flush()
    add(db, sub, user, files, note, "email.txt", later=False, reason=reason)
    db.commit()
    return sub


def copy_sample(db: Session, user: dict, reference: str) -> Submission:
    """A fresh copy of a sample, so one person's decision doesn't close it for everyone."""
    broker, insured = next((b, i) for ref, b, i, _ in SAMPLES if ref == reference)
    files = [(d.name, d.content) for d in documents.load(reference)]
    return create(db, user, broker, insured, files, "", reason=f"Fresh copy of sample {reference}.")
