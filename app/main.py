import hashlib
import logging
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

import httpx
from fastapi import BackgroundTasks, Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import select, text
from sqlalchemy.orm import Session
from starlette.datastructures import UploadFile
from starlette.middleware.sessions import SessionMiddleware

from app import broker_email, documents, reading, uploads
from app.appetite import GUIDE, RULES
from app.authority import ROLE_NAMES, required_role, why_blocked
from app.config import settings
from app.db import Base, SessionLocal, engine, get_db
from app.decisions import DecisionError, approve_email, decide, snapshot
from app.models import Submission
from app.policy_api import policy_app
from app.policy_client import PolicyClient, get_policy_client
from app.seed import SAMPLES, seed

log = logging.getLogger("firstread")
HERE = Path(__file__).parent

# Demo sign-ins, one per role. They share the password in DEMO_PASSWORD.
USERS = {
    "assistant": {"name": "Priya Nolan", "role": "assistant"},
    "underwriter": {"name": "Marcus Reed", "role": "underwriter"},
    "senior": {"name": "Elena Voss", "role": "senior_underwriter"},
    "cuo": {"name": "Grace Halloran", "role": "chief_underwriting_officer"},
    "compliance": {"name": "Tom Adeyemi", "role": "compliance"},
}


@asynccontextmanager
async def lifespan(_: FastAPI):
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        seed(db)
        reading.fail_interrupted(db)
    yield


app = FastAPI(title="FirstRead", lifespan=lifespan, docs_url=None, redoc_url=None)
app.add_middleware(SessionMiddleware, secret_key=settings.secret_key, same_site="lax",
                   https_only=settings.is_production, max_age=8 * 3600)
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
app.mount("/policy-api", policy_app)

templates = Jinja2Templates(directory=HERE / "templates")
templates.env.filters["money"] = lambda v: "Missing" if v is None else f"${v:,.0f}"
templates.env.globals["rules"] = RULES
templates.env.globals["samples"] = SAMPLES
# Changes with the files, so browsers never mix an old script with a new page.
templates.env.globals["assets"] = hashlib.sha256(
    b"".join((HERE / "static" / name).read_bytes() for name in ("style.css", "app.js"))).hexdigest()[:10]
templates.env.filters["role"] = lambda r: ROLE_NAMES.get(r, "System")


class SignInNeeded(Exception):
    pass


@app.exception_handler(SignInNeeded)
def go_sign_in(request: Request, _):
    return RedirectResponse("/login", 303)


def current_user(request: Request) -> dict:
    user = USERS.get(request.session.get("user", ""))
    if user is None:
        raise SignInNeeded
    return user


def find(db: Session, reference: str) -> Submission:
    sub = db.scalar(select(Submission).where(Submission.reference == reference))
    if sub is None:
        raise HTTPException(404, "No such submission")
    return sub


@app.get("/healthz")
def healthz(db: Session = Depends(get_db)):
    db.execute(text("select 1"))
    return {"status": "ok"}


@app.get("/login")
def login_page(request: Request):
    return templates.TemplateResponse(request, "login.html", {"users": USERS, "user": None})


@app.post("/login")
def login(request: Request, username: str = Form(""), password: str = Form("")):
    good = secrets.compare_digest(password.encode(), settings.demo_password.encode())
    if username not in USERS or not good:
        return templates.TemplateResponse(
            request, "login.html",
            {"users": USERS, "user": None, "chosen": username, "error": "That password is not right."},
            status_code=401)
    request.session.clear()
    request.session["user"] = username
    return RedirectResponse("/", 303)


@app.post("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login", 303)


@app.get("/")
def queue(request: Request, user: dict = Depends(current_user), db: Session = Depends(get_db)):
    subs = db.scalars(select(Submission).order_by(Submission.id.desc())).all()
    return templates.TemplateResponse(request, "queue.html", {"user": user, "subs": subs})


def render_submission(request, user, sub, policy, error=None, reason="", status_code=200, email=None, reply=None):
    record, policy_down = None, False
    try:
        record = policy.read(sub.reference)
    except httpx.HTTPError:
        log.exception("Could not read %s from the policy system", sub.reference)
        policy_down = True
    return templates.TemplateResponse(request, "submission.html", {
        "user": user, "sub": sub, "error": error, "reason": reason,
        "needed": required_role(sub.insured_value, sub.appetite),
        "blocked": {a: why_blocked(user["role"], a, sub) for a in ("quote", "refer", "decline")},
        "record": record, "policy_down": policy_down, "documents": documents.load(sub.reference, sub.uploads),
        "email_needed": broker_email.needed(sub.reading, sub.assessment), "email": email or {}, "reply": reply or {},
        "can_read": user["role"] != "compliance" and sub.status in ("open", "referred"),
    }, status_code=status_code)


def send_to_policy(sub: Submission, policy: PolicyClient) -> bool:
    """Our record is already saved, so a failure here loses nothing and can be retried."""
    last = [e for e in sub.events if e.action in ("quoted", "declined")][-1]
    try:
        policy.create(sub.reference, {
            **snapshot(sub), "decision": last.action, "decided_by": last.actor,
            "decided_role": last.actor_role, "reason": last.reason,
        })
        return True
    except httpx.HTTPError:
        log.exception("Could not send %s to the policy system", sub.reference)
        return False


@app.get("/submissions/{reference}")
def show(reference: str, request: Request, user: dict = Depends(current_user),
         db: Session = Depends(get_db), policy: PolicyClient = Depends(get_policy_client)):
    return render_submission(request, user, find(db, reference), policy)


@app.get("/submissions/{reference}/progress")
def progress(reference: str, user: dict = Depends(current_user), db: Session = Depends(get_db)):
    """A small answer the page can ask for often. It changes when an agent starts or finishes."""
    return {"state": find(db, reference).run_state}


@app.post("/submissions/{reference}/run/{agent}")
def run_agent(reference: str, agent: Literal["intake", "appetite", "email"], tasks: BackgroundTasks, user: dict = Depends(current_user),
                   db: Session = Depends(get_db)):
    sub = find(db, reference)
    if user["role"] == "compliance" or sub.status not in ("open", "referred"):
        raise HTTPException(403, "The agents can't run on this submission")
    run_id = reading.start(db, sub, agent)
    if run_id:
        tasks.add_task(reading.run, run_id)
    return RedirectResponse(f"/submissions/{reference}", 303)


@app.get("/submissions/{reference}/documents/{name}")
def open_document(reference: str, name: str, user: dict = Depends(current_user),
                  db: Session = Depends(get_db)):
    sub = find(db, reference)
    doc = next((d for d in documents.load(reference, sub.uploads) if d.name == name), None)
    if doc is None:
        raise HTTPException(404, "No such document")
    shown = "attachment" if doc.suffix == ".xlsx" else "inline"
    return Response(doc.content, media_type=uploads.TYPES[doc.suffix], headers={
        "Content-Disposition": f'{shown}; filename="{doc.name}"', "X-Content-Type-Options": "nosniff"})


async def received(request: Request) -> list[tuple[str, bytes]]:
    """Reads the chosen files, a little past the limit so that oversized ones are noticed.

    Browsers send an empty entry when no file is chosen, so those are skipped.
    """
    chosen = (await request.form()).getlist("files")
    return [(f.filename, await f.read(uploads.MAX_BYTES + 1))
            for f in chosen if isinstance(f, UploadFile) and f.filename]


def start_reading(db: Session, sub: Submission, tasks: BackgroundTasks):
    if run_id := reading.start(db, sub):
        tasks.add_task(reading.run, run_id)
    return RedirectResponse(f"/submissions/{sub.reference}", 303)


@app.post("/submissions/{reference}/documents")
def add_documents(reference: str, request: Request, tasks: BackgroundTasks, note: str = Form(""),
                  files: list = Depends(received), user: dict = Depends(current_user),
                  db: Session = Depends(get_db), policy: PolicyClient = Depends(get_policy_client)):
    sub = find(db, reference)
    try:
        uploads.add_reply(db, sub, user, files, note)
    except uploads.UploadError as exc:
        db.rollback()
        return render_submission(request, user, find(db, reference), policy, status_code=422,
                                 reply={"error": str(exc), "note": note})
    return start_reading(db, sub, tasks)


@app.get("/new")
def new_page(request: Request, user: dict = Depends(current_user)):
    return templates.TemplateResponse(request, "new.html", {"user": user, "form": {}})


@app.post("/new")
def new_submission(request: Request, tasks: BackgroundTasks, broker: str = Form(""), insured: str = Form(""),
                   note: str = Form(""), files: list = Depends(received),
                   user: dict = Depends(current_user), db: Session = Depends(get_db)):
    try:
        sub = uploads.create(db, user, broker, insured, files, note)
    except uploads.UploadError as exc:
        db.rollback()
        return templates.TemplateResponse(request, "new.html", {"user": user, "form": {
            "error": str(exc), "broker": broker, "insured": insured, "note": note}}, status_code=422)
    return start_reading(db, sub, tasks)


@app.post("/new/sample")
def new_from_sample(request: Request, tasks: BackgroundTasks, sample: str = Form(""),
                    user: dict = Depends(current_user), db: Session = Depends(get_db)):
    if sample not in [s[0] for s in SAMPLES]:
        raise HTTPException(404, "No such sample")
    try:
        sub = uploads.copy_sample(db, user, sample)
    except uploads.UploadError as exc:
        db.rollback()
        return templates.TemplateResponse(request, "new.html", {"user": user, "form": {"error": str(exc)}}, status_code=422)
    return start_reading(db, sub, tasks)


@app.get("/start")
def demo_guide(request: Request, user: dict = Depends(current_user)):
    return templates.TemplateResponse(request, "start.html", {"user": user})


@app.get("/guide")
def guide(request: Request, user: dict = Depends(current_user)):
    return templates.TemplateResponse(request, "guide.html", {"user": user, "guide": GUIDE})


@app.post("/submissions/{reference}/decision")
def make_decision(reference: str, request: Request, action: str = Form(""), reason: str = Form(""),
                  user: dict = Depends(current_user), db: Session = Depends(get_db),
                  policy: PolicyClient = Depends(get_policy_client)):
    sub = find(db, reference)
    try:
        decide(db, sub, user, action, reason)
    except DecisionError as exc:
        return render_submission(request, user, sub, policy, str(exc), reason, 422)
    if sub.status in ("quoted", "declined"):
        send_to_policy(sub, policy)
    return RedirectResponse(f"/submissions/{reference}", 303)


@app.post("/submissions/{reference}/email/{email_id}")
def send_email(reference: str, email_id: int, request: Request, subject: str = Form(""), body: str = Form(""),
               user: dict = Depends(current_user), db: Session = Depends(get_db),
               policy: PolicyClient = Depends(get_policy_client)):
    sub = find(db, reference)
    try:
        approve_email(db, sub, user, email_id, subject, body)
    except DecisionError as exc:
        return render_submission(request, user, sub, policy, status_code=422,
                                 email={"error": str(exc), "subject": subject, "body": body})
    return RedirectResponse(f"/submissions/{reference}#email", 303)


@app.post("/submissions/{reference}/send")
def resend(reference: str, request: Request, user: dict = Depends(current_user),
           db: Session = Depends(get_db), policy: PolicyClient = Depends(get_policy_client)):
    sub = find(db, reference)
    if user["role"] == "compliance" or sub.status not in ("quoted", "declined"):
        raise HTTPException(403, "This can't be sent to the policy system")
    if not send_to_policy(sub, policy):
        return render_submission(request, user, sub, policy,
                                 "The policy system did not respond. Try again shortly.", "", 502)
    return RedirectResponse(f"/submissions/{reference}", 303)
