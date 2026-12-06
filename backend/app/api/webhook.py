import json
import re
from fastapi import APIRouter, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from starlette.concurrency import run_in_threadpool
from app.core.config import settings
from app.api.security import secure_equals
from app.models.database import SessionLocal, Notification, User
from app.services.faceit import participants

router = APIRouter()
EVENTS = {"match_status_ready", "match_status_finished", "match_status_cancelled"}


def persist(service, event, match_id):
    ids = list(participants(service.match_record(match_id)))
    with SessionLocal() as db:
        users = db.scalars(select(User).where(User.faceit_id.in_(ids))).all()
        for user in users:
            try:
                with db.begin_nested():
                    db.add(Notification(user_id=user.id, event_id=f"{event}:{match_id}",
                                        title="FACEIT match " + event.removeprefix("match_status_")))
                    db.flush()
            except IntegrityError:
                continue
        db.commit()


@router.post("/webhooks/faceit")
async def receive(request: Request):
    expected = settings.faceit_webhook_secret
    if not expected or not secure_equals(expected, request.headers.get("x-faceit-secret", "")):
        raise HTTPException(401, "Invalid webhook credentials")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > 65536:
            raise HTTPException(413, "Webhook payload too large")
        data.extend(chunk)
    try:
        body = json.loads(data)
    except (ValueError, UnicodeError):
        raise HTTPException(400, "Invalid JSON") from None
    if not isinstance(body, dict):
        raise HTTPException(422, "Invalid event")
    event = body.get("event")
    if not isinstance(event, str) or event not in EVENTS:
        return {"ignored": True}
    payload = body.get("payload")
    match_id = payload.get("id") if isinstance(payload, dict) else None
    if not isinstance(match_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", match_id):
        raise HTTPException(422, "Invalid match ID")
    await run_in_threadpool(persist, request.app.state.faceit, event, match_id)
    return {"ok": True, "delivery": "in-app"}
