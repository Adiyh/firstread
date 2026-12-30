"""Stand-in for Tarnfield's policy system: it can create and read records, nothing else.

FirstRead reaches it over HTTP through app/policy_client.py, as it would the real one.
"""
import secrets

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.models import PolicyRecord


def check_key(x_api_key: str = Header(default="")):
    if not secrets.compare_digest(x_api_key.encode(), settings.policy_api_key.encode()):
        raise HTTPException(401, "Bad API key")


policy_app = FastAPI(title="Tarnfield policy system (stand-in)", dependencies=[Depends(check_key)])


class RecordIn(BaseModel):
    reference: str
    payload: dict


def as_json(record: PolicyRecord) -> dict:
    return {"id": record.id, "reference": record.reference, "payload": record.payload}


@policy_app.post("/records", status_code=201)
def create_record(body: RecordIn, db: Session = Depends(get_db)):
    record = PolicyRecord(reference=body.reference, payload=body.payload)
    db.add(record)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "A record with this reference exists")
    return as_json(record)


@policy_app.get("/records/{reference}")
def read_record(reference: str, db: Session = Depends(get_db)):
    record = db.scalar(select(PolicyRecord).where(PolicyRecord.reference == reference))
    if record is None:
        raise HTTPException(404, "No such record")
    return as_json(record)
