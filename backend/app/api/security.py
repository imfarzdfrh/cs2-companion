import hashlib
import secrets
from datetime import datetime, timezone
from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session as DBSession
from app.core.config import settings
from app.models.database import Session, User, db_session
from app.api.contracts import Profile, Preferences

SESSION_COOKIE = "cs2_v2_session"
STATE_COOKIE = "cs2_v2_login"


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def secure_equals(left: str, right: str) -> bool:
    return secrets.compare_digest(left.encode(), right.encode())


def utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def session_for(request: Request, db: DBSession):
    token = request.cookies.get(SESSION_COOKIE)
    if not token or len(token) > 128:
        return None
    session = db.get(Session, digest(token))
    if not session or utc(session.expires) <= datetime.now(timezone.utc):
        return None
    return session


def require_user(request: Request, db: DBSession = Depends(db_session)):
    session = session_for(request, db)
    user = db.get(User, session.user_id) if session else None
    if not user:
        raise HTTPException(401, "Sign in with Steam")
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        origin = request.headers.get("origin")
        csrf = request.headers.get("x-csrf-token", "")
        if ((origin and origin != settings.app_origin)
                or not secure_equals(session.csrf, csrf)):
            raise HTTPException(403, "Invalid request origin or CSRF token")
    request.state.session = session
    return user


def profile(user: User, session: Session) -> Profile:
    preferences = {k: v for k, v in user.settings.items() if k in {"theme", "sync_alerts"}}
    return Profile(id=user.id, nickname=user.nickname, avatar=user.avatar,
                   steamId=user.steam_id, faceitId=user.faceit_id, csrf=session.csrf,
                   settings=Preferences(**preferences))
