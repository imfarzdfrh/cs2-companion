import secrets
from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse, JSONResponse
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DBSession
from app.models.database import LoginState, Session, User, db_session
from app.core.config import settings
from app.api.security import digest, session_for, require_user, profile, utc, secure_equals, SESSION_COOKIE, STATE_COOKIE
from app.api.contracts import SessionInfo
from app.services import steam

router = APIRouter()


def callback_url(state):
    return settings.app_origin + "/api/v2/auth/steam/callback?state=" + state


@router.get("/auth/steam")
def login(db: DBSession = Depends(db_session)):
    now = datetime.now(timezone.utc)
    state = secrets.token_urlsafe(32)
    db.execute(delete(LoginState).where(LoginState.expires <= now))
    db.add(LoginState(token_hash=digest(state), expires=now + timedelta(minutes=5)))
    db.commit()
    response = RedirectResponse(steam.login_url(callback_url(state)), status_code=303)
    response.set_cookie(STATE_COOKIE, state, max_age=300, httponly=True,
                        secure=settings.secure_cookies, samesite="lax", path="/api/v2/auth")
    return response


@router.get("/auth/steam/callback")
def callback(request: Request, db: DBSession = Depends(db_session)):
    params = dict(request.query_params)
    state = params.get("state", "")
    saved = db.get(LoginState, digest(state)) if 0 < len(state) <= 128 else None
    if (not saved or utc(saved.expires) <= datetime.now(timezone.utc)
            or not secure_equals(state, request.cookies.get(STATE_COOKIE, ""))):
        raise HTTPException(400, "Login expired; start again")
    count = db.execute(delete(LoginState).where(LoginState.token_hash == digest(state))).rowcount
    db.commit()
    if count != 1:
        raise HTTPException(400, "Login already used")
    steam_id = steam.verify(params, callback_url(state))
    nickname, avatar = steam.display_profile(steam_id)
    user = db.scalar(select(User).where(User.steam_id == steam_id))
    if not user:
        user = User(steam_id=steam_id, nickname=nickname, avatar=avatar)
        db.add(user)
        try:
            db.flush()
        except IntegrityError:
            db.rollback()
            user = db.scalar(select(User).where(User.steam_id == steam_id))
            if not user:
                raise HTTPException(409, "Account changed; retry login") from None
    previous = session_for(request, db)
    if previous:
        db.delete(previous)
    token = secrets.token_urlsafe(40)
    db.add(Session(token_hash=digest(token), user_id=user.id, csrf=secrets.token_urlsafe(32),
                   expires=datetime.now(timezone.utc) + timedelta(days=7)))
    db.commit()
    response = RedirectResponse(settings.app_origin + "/?login=complete", status_code=303)
    response.delete_cookie(STATE_COOKIE, path="/api/v2/auth")
    response.set_cookie(SESSION_COOKIE, token, max_age=604800, httponly=True,
                        secure=settings.secure_cookies, samesite="lax", path="/api/v2")
    return response


@router.get("/session", response_model=SessionInfo)
def session(request: Request, db: DBSession = Depends(db_session)):
    current = session_for(request, db)
    user = db.get(User, current.user_id) if current else None
    return SessionInfo(user=profile(user, current) if user else None)


@router.post("/auth/logout")
def logout(request: Request, user: User = Depends(require_user), db: DBSession = Depends(db_session)):
    db.execute(delete(Session).where(Session.token_hash == request.state.session.token_hash))
    db.commit()
    response = JSONResponse({"ok": True})
    response.delete_cookie(SESSION_COOKIE, path="/api/v2")
    return response
