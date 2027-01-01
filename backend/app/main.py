import asyncio
import gzip
import json
import logging
import secrets
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode
from fastapi import FastAPI, Depends, HTTPException, Request, Query
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse, JSONResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import select, text, delete
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session as DBSession
from app.core.config import settings
from app.models.database import (
    User,
    Session,
    SessionLocal,
    LoginState,
    Favorite,
    Snapshot,
    Notification,
    db_session,
)
from app.api.detector_events import router as detector_events_router
from app.api.devices import router as devices_router
from app.api.market import router as market_router
from app.api.security import current_user, digest, utc
from app.services.steam import auth, inventory, profiles
from app.services.steam.inventory_client import InventoryError
from app.services.steam.schemas import InventoryErrorResponse, InventoryResponse
from app.services.faceit import players, statistics, matches, matchmaking
from app.services.faceit.webhooks import verify_header, SUPPORTED_EVENTS
from app.services.elo import record_snapshot
from app.api.body_limit import RequestBodyLimitMiddleware
from app.services.pricing.errors import MarketError

class AuthAccessLogFilter(logging.Filter):
    """Redact the Steam callback query string from uvicorn access logs.

    The access log records the full request path including the query, which
    for the Steam callback carries the single-use login state and OpenID
    parameters. Strip everything after ``?`` for that route only; all other
    log lines pass through unchanged.
    """

    def filter(self, record):
        args = record.args
        if (
            isinstance(args, tuple)
            and len(args) >= 3
            and isinstance(args[2], str)
            and "/v1/auth/steam/callback" in args[2]
            and "?" in args[2]
        ):
            record.args = (
                args[0],
                args[1],
                args[2].split("?", 1)[0] + "?[redacted]",
                *args[3:],
            )
        return True


logging.getLogger("uvicorn.access").addFilter(AuthAccessLogFilter())
# httpx/httpcore log full request URLs at INFO/DEBUG. Steam profile request
# URLs carry the API key as a query parameter, so keep these loggers at
# WARNING regardless of the operator's root logging level.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

app = FastAPI(title="CS2 Companion", version="0.1.0")


@app.exception_handler(SQLAlchemyError)
async def database_error_handler(request, exc):
    """Return a generic 500 for database failures without leaking SQL text.

    SQLAlchemy exception messages embed the failing statement and its bound
    parameters (session/CSRF-adjacent values among them). Letting them reach
    the default error path would put those parameters into logs (via the
    formatted traceback) even though the response body stays generic. Log
    only the exception class name here; the exception is fully handled, so
    no traceback of it is emitted anywhere.
    """
    logging.getLogger("app.database").warning(
        "Database operation failed (%s)", type(exc).__name__
    )
    return JSONResponse(status_code=500, content={"detail": "Database error"})


@app.exception_handler(InventoryError)
async def inventory_error_handler(request, exc):
    """Expected inventory failures: a stable code plus a readable message."""
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.message, "code": exc.code, "retryAfter": exc.retry_after},
        headers={"Retry-After": str(exc.retry_after)} if exc.retry_after else None,
    )


@app.exception_handler(MarketError)
async def market_error_handler(request, exc):
    """Expected market failures: one typed shape for every failure mode."""
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail, "code": exc.code, "retryAfter": exc.retry_after},
        headers={"Retry-After": str(exc.retry_after)} if exc.retry_after else None,
    )


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request, exc):
    """Market routes answer malformed input in the typed error shape.

    Other routes keep FastAPI's default 422 body, so existing clients are
    unaffected. Only the prefix is special-cased.
    """
    if request.url.path.startswith("/v1/market"):
        return JSONResponse(
            status_code=422,
            content={
                "detail": "Invalid request parameters.",
                "code": "invalid_request",
                "retryAfter": None,
            },
        )
    return await request_validation_exception_handler(request, exc)


# CORS for the local mobile origin (Vite dev server on Nuxt).
# NOTE: "https://localhost" is intentional and required — not a leftover dev
# allowance. The Capacitor Android build packages the app into the WebView and
# serves it from the WebView's built-in secure local origin (no server.url is
# configured in apps/mobile/capacitor.config.ts; see docs/ANDROID.md), so
# native-side API requests carry Origin: https://localhost. Removing this
# entry would break the installed mobile app while web/dev stay unaffected.
# Byte-accurate body limit for market writes. Registered before CORS so a
# rejected chunked body still carries CORS headers, and inside the per-IP
# guard so oversized attempts are still rate limited.
app.add_middleware(
    RequestBodyLimitMiddleware,
    max_bytes=settings.market_pricing_max_batch_body_bytes,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.mobile_url, "https://localhost"],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["Content-Type", "X-CSRF-Token"],
)
buckets = defaultdict(deque)


@app.middleware("http")
async def guards(request, call_next):
    key = request.client.host if request.client else "unknown"
    now = time.monotonic()
    if len(buckets) > 10000:
        buckets.clear()
    q = buckets[key]
    while q and q[0] < now - 60:
        q.popleft()
    if len(q) >= 120:
        return JSONResponse(
            {"detail": "Rate limit exceeded"},
            status_code=429,
            headers={"Retry-After": "60"},
        )
    q.append(now)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cache-Control"] = "no-store"
    return response


app.include_router(devices_router)
app.include_router(detector_events_router)
app.include_router(market_router)


@app.get("/health")
def health(db: DBSession = Depends(db_session)):
    db.execute(text("SELECT 1"))
    return {"status": "ok"}


@app.get("/v1/capabilities")
def capabilities():
    return {
        "steam": True,
        "faceit": bool(settings.faceit_api_key),
        "inventory": settings.inventory_provider_state(),
        "push": False,
        "detectorDevices": settings.detector_devices_enabled,
        "detectorIngestion": settings.detector_ingestion_enabled,
        "matchCompanion": matchmaking.capability(),
    }


def _app_origin(value: str) -> str:
    return value.rstrip("/")


def _steam_callback_url(state: str) -> str:
    query = urlencode({"state": state})
    return f"{_app_origin(settings.app_base_url)}/v1/auth/steam/callback?{query}"


def _steam_login_failure(
    error_code: str, clear_login_cookie: bool = False
) -> RedirectResponse:
    """Return to the Steam login screen with an allowlisted, non-sensitive code.

    Browser OpenID callbacks arrive through top-level navigation, so failures
    belong on the login page rather than on a raw JSON error document. Only a
    fixed reason code is placed in the URL; state, cookies and OpenID parameters
    are never echoed. The pre-existing session cookie is intentionally left
    untouched here so an unsolicited forged callback cannot force a logout.
    """
    url = f"{_app_origin(settings.mobile_url)}/welcome?{urlencode({'auth_error': error_code})}"
    response = RedirectResponse(url)
    if clear_login_cookie:
        response.delete_cookie("cs2_login", path="/")
    return response


@app.get("/v1/auth/steam")
def steam_login(db: DBSession = Depends(db_session)):
    return _begin_login(db)


@app.post("/v1/accounts/steam/add")
def add_steam(request: Request, user: User = Depends(current_user), db: DBSession = Depends(db_session)):
    return _begin_login(db, request.state.session.token_hash)


def _begin_login(db, add_to_session=None):
    now = datetime.now(timezone.utc)
    # Opportunistically remove expired login states while issuing a fresh one.
    db.execute(delete(LoginState).where(LoginState.expires <= now))
    state = secrets.token_urlsafe(32)
    db.add(
        LoginState(
            token_hash=digest(state),
            add_to_session=add_to_session,
            expires=now + timedelta(minutes=5),
        )
    )
    db.commit()
    callback = _steam_callback_url(state)
    realm = f"{_app_origin(settings.app_base_url)}/"
    url = auth.login_url(callback, realm)
    response = JSONResponse({"url": url}) if add_to_session else RedirectResponse(url)
    response.set_cookie(
        "cs2_login",
        state,
        httponly=True,
        secure=settings.secure_cookies,
        samesite="lax",
        max_age=300,
        path="/",
    )
    return response


@app.get("/v1/auth/steam/callback")
async def steam_callback(request: Request, db: DBSession = Depends(db_session)):
    params = dict(request.query_params)
    state = params.get("state", "")
    saved = db.get(LoginState, digest(state)) if state and len(state) <= 256 else None
    cookie_state = request.cookies.get("cs2_login", "")
    now = datetime.now(timezone.utc)
    if not saved:
        return _steam_login_failure("invalid")
    if utc(saved.expires) <= now:
        # Expired states can never be used; clean up this user's stale row.
        db.delete(saved)
        db.commit()
        return _steam_login_failure("expired", clear_login_cookie=True)
    # Hash before constant-time comparison so arbitrary non-ASCII query input
    # cannot raise TypeError (and state comparisons never short-circuit early).
    if not secrets.compare_digest(digest(state), digest(cookie_state)):
        # Do not consume someone else's state on a cookie mismatch.
        return _steam_login_failure("invalid")
    add_to_session = saved.add_to_session
    # Consume atomically and before network verification: a callback may only
    # be used once, even when two identical callbacks race concurrently.
    result = db.execute(
        delete(LoginState).where(LoginState.token_hash == digest(state))
    )
    db.commit()
    if result.rowcount != 1:
        return _steam_login_failure("invalid", clear_login_cookie=True)

    if params.get("openid.mode") == "cancel":
        return _steam_login_failure("cancelled", clear_login_cookie=True)

    try:
        steam_id = await auth.verify(params, _steam_callback_url(state))
    except HTTPException as error:
        if error.status_code == 401:
            code = "failed"
        elif error.status_code in {502, 503}:
            code = "unavailable"
        else:
            code = "invalid"
        return _steam_login_failure(code, clear_login_cookie=True)

    user = db.scalar(select(User).where(User.steam_id == steam_id))
    if not user:
        user = User(steam_id=steam_id)
        db.add(user)
    # Store the real Steam persona name/avatar for the verified SteamID64,
    # keeping any previously verified values when Steam is unavailable.
    await _apply_steam_profile(db, user)
    db.flush()

    previous_hash = digest(request.cookies.get("cs2_session", ""))
    previous = db.get(Session, previous_hash)
    accounts = [steam_id]
    expires = now + timedelta(days=7)
    destination = "/"
    if add_to_session:
        if not previous or previous_hash != add_to_session:
            db.rollback()
            return _steam_login_failure("expired", clear_login_cookie=True)
        if utc(previous.expires) <= now:
            # The session that began the add has since expired (the 5-minute
            # login-state window straddled the original expiry). Fail like
            # every other expired callback instead of rotating into a
            # session that is already dead.
            db.rollback()
            return _steam_login_failure("expired", clear_login_cookie=True)
        owner = db.get(User, previous.user_id)
        accounts = _accounts(previous, owner)
        duplicate = steam_id in accounts
        if not duplicate and len(accounts) >= settings.steam_accounts_max_per_session:
            # Refuse to remember a new identity beyond the bound. The
            # existing session is left completely untouched (no rotation,
            # no consumption): only the verified profile sync flushed above
            # is persisted, and the browser returns to the still-active
            # account with an explicit limit outcome.
            db.commit()
            response = RedirectResponse(
                f"{_app_origin(settings.mobile_url)}/profile?account=limit"
            )
            response.delete_cookie("cs2_login", path="/")
            return response
        if not duplicate:
            accounts.append(steam_id)
        expires = utc(previous.expires)
        destination = "/profile?account=" + ("existing" if duplicate else "added")
        # The collection being extended belongs to the session that began
        # the add; a concurrent switch/logout must win exactly once.
        if not _consume_session(db, previous):
            db.rollback()
            return _steam_login_failure("expired", clear_login_cookie=True)
    elif previous:
        # Plain sign-in revokes the superseded session when it is still
        # present. If a concurrent rotation already removed it, this login
        # still proceeds: the login state was consumed atomically above, so
        # exactly one callback can reach this point for a given sign-in.
        db.execute(
            delete(Session).where(Session.token_hash == previous.token_hash)
        )

    response = RedirectResponse(f"{_app_origin(settings.mobile_url)}{destination}")
    response.delete_cookie("cs2_login", path="/")
    return _issue_session(db, response, user, accounts, expires)


def _accounts(session, user):
    """The session's remembered SteamIDs, de-duplicated in insertion order.

    The active identity is always a member: legacy sessions predating
    migration 0009 (NULL collection) and any defensively repaired rows get
    the session's own user prepended, so the active account can never be
    missing from (or duplicated in) its own collection.
    """
    result = list(dict.fromkeys(session.steam_accounts or []))
    if user.steam_id not in result:
        result.insert(0, user.steam_id)
    return result


def _consume_session(db, session):
    # A concurrent switch or logout must win at most once.
    result = db.execute(delete(Session).where(Session.token_hash == session.token_hash))
    return result.rowcount == 1


def _issue_session(db, response, user, accounts, expires):
    remaining = (expires - datetime.now(timezone.utc)).total_seconds()
    if remaining <= 0:
        db.rollback()
        raise HTTPException(401, "Session expired")
    token = secrets.token_urlsafe(40)
    db.add(
        Session(
            token_hash=digest(token),
            user_id=user.id,
            csrf=secrets.token_urlsafe(32),
            expires=expires,
            steam_accounts=accounts,
        )
    )
    db.commit()
    response.set_cookie(
        "cs2_session",
        token,
        httponly=True,
        secure=settings.secure_cookies,
        samesite="lax",
        max_age=int(remaining) + 1,
        path="/",
    )
    return response


@app.get("/v1/accounts/steam")
def steam_accounts(request: Request, user: User = Depends(current_user), db: DBSession = Depends(db_session)):
    """Remembered identities in collection order, plus the configured bound.

    ``maxAccounts`` is the server-enforced limit for this deployment so the
    client never hardcodes (and can never drift from) the bound that the
    add callback actually applies. Rows whose user record no longer exists
    are omitted; the active identity is always present (see ``_accounts``).
    """
    ids = _accounts(request.state.session, user)
    rows = {
        row.steam_id: row
        for row in db.scalars(select(User).where(User.steam_id.in_(ids)))
    } if ids else {}
    return {
        "accounts": [
            {"steamId": rows[steam_id].steam_id, "nickname": rows[steam_id].nickname,
             "avatar": rows[steam_id].avatar}
            for steam_id in ids
            if steam_id in rows
        ],
        "maxAccounts": settings.steam_accounts_max_per_session,
    }


@app.post("/v1/accounts/steam/{steam_id}/switch")
def switch_steam(steam_id: str, request: Request, user: User = Depends(current_user),
                 db: DBSession = Depends(db_session)):
    session = request.state.session
    ids = _accounts(session, user)
    target = db.scalar(select(User).where(User.steam_id == steam_id)) if steam_id in ids else None
    if not target:
        raise HTTPException(404, "Account unavailable")
    expires = utc(session.expires)
    if not _consume_session(db, session):
        raise HTTPException(409, "Session changed")
    return _issue_session(db, JSONResponse({"ok": True}), target, ids, expires)


@app.delete("/v1/accounts/steam/{steam_id}")
def remove_steam(
    steam_id: str,
    request: Request,
    user: User = Depends(current_user),
    db: DBSession = Depends(db_session),
):
    """Forget one remembered identity, rotating the session like a switch.

    Removing an inactive account keeps the active identity. Removing the
    active account deterministically activates the first remaining
    remembered account (collection order), or — when none remains — ends
    the session exactly like logout. Every path consumes the presented
    session exactly once and preserves its original expiry, so a racing
    switch, removal or logout in another tab wins at most once and stale
    cookies/CSRF tokens stop working immediately.
    """
    session = request.state.session
    ids = _accounts(session, user)
    if steam_id not in ids:
        raise HTTPException(404, "Account unavailable")
    remaining = [candidate for candidate in ids if candidate != steam_id]
    expires = utc(session.expires)
    if not _consume_session(db, session):
        raise HTTPException(409, "Session changed")
    if steam_id != user.steam_id:
        return _issue_session(
            db,
            JSONResponse(
                {"ok": True, "loggedOut": False, "activeSteamId": user.steam_id}
            ),
            user,
            remaining,
            expires,
        )
    rows = {
        row.steam_id: row
        for row in db.scalars(
            select(User).where(User.steam_id.in_(remaining))
        )
    } if remaining else {}
    ordered = [candidate for candidate in remaining if candidate in rows]
    if not ordered:
        db.commit()
        response = JSONResponse({"ok": True, "loggedOut": True})
        response.delete_cookie("cs2_session", path="/")
        return response
    target = rows[ordered[0]]
    return _issue_session(
        db,
        JSONResponse(
            {"ok": True, "loggedOut": False, "activeSteamId": target.steam_id}
        ),
        target,
        ordered,
        expires,
    )


def _profile_payload(user, csrf):
    """Serialize the authenticated account's identity and profile state.

    ``nickname``/``avatar`` are the last valid Steam profile values stored for
    this SteamID64. ``profileAvailable`` is false when no valid persona name
    has ever been observed for the account (the app then shows an explicit
    error/retry state instead of a fabricated name).
    """
    nickname = (user.nickname or "").strip()
    return {
        "id": user.id,
        "nickname": nickname,
        "avatar": user.avatar or "",
        "steamId": user.steam_id,
        "faceitId": user.faceit_id,
        "settings": user.settings,
        "csrf": csrf,
        "profileAvailable": bool(nickname),
        "profileSyncedAt": (
            utc(user.profile_synced_at).isoformat() if user.profile_synced_at else None
        ),
    }


# In-flight Steam profile fetches per SteamID64, bound to the event loop that
# started them. Overlapping refreshes for the SAME account (double submit, two
# open tabs) share ONE Steam Web API request; different loops (tests, worker
# processes) never share a task.
_steam_profile_tasks = {}


async def _fetch_steam_profile(steam_id):
    """Fetch a Steam profile, coalescing concurrent identical requests."""
    loop = asyncio.get_running_loop()
    entry = _steam_profile_tasks.get(steam_id)
    if entry and entry[0] is loop and not entry[1].done():
        return await asyncio.shield(entry[1])
    task = loop.create_task(profiles.profile(steam_id))
    _steam_profile_tasks[steam_id] = (loop, task)

    def _cleanup(done, _steam_id=steam_id):
        current = _steam_profile_tasks.get(_steam_id)
        if current and current[1] is done:
            _steam_profile_tasks.pop(_steam_id, None)
        if not done.cancelled():
            # Mark any exception retrieved so an abandoned shared task can
            # never surface as an unhandled-task warning.
            done.exception()

    task.add_done_callback(_cleanup)
    return await asyncio.shield(task)


async def _apply_steam_profile(db, user):
    """Refresh ``user`` from the Steam Web API, keeping the last valid values.

    Never substitutes a placeholder name. Returns True when fresh profile data
    was applied; on any Steam failure the previously stored profile stays
    untouched so a verified identity is never downgraded.
    """
    try:
        info = await _fetch_steam_profile(user.steam_id)
    except Exception:
        # Profile availability must not change a verified identity.
        return False
    name = profiles.clean_name(info.get("personaname"))
    if not name:
        return False
    user.nickname = name
    user.avatar = profiles.clean_avatar(info.get("avatarfull"))
    user.profile_synced_at = datetime.now(timezone.utc)
    db.add(user)
    return True


@app.get("/v1/me")
def me(request: Request, user: User = Depends(current_user)):
    return _profile_payload(user, request.state.session.csrf)


@app.post("/v1/me/profile/refresh")
async def refresh_steam_profile(
    request: Request,
    user: User = Depends(current_user),
    db: DBSession = Depends(db_session),
):
    """Re-read the Steam persona name/avatar for the verified SteamID64.

    Used on app startup, session recovery and explicit retries so a Steam name
    change is reflected without signing in again. A Steam failure returns 502
    and leaves the last valid stored profile untouched; a client that already
    holds that name keeps displaying it, and an account with no valid name
    shows an error state with retry.
    """
    steam_id = user.steam_id
    user_id = user.id
    csrf = request.state.session.csrf
    token_hash = request.state.session.token_hash
    # Release the auth dependency's request-scoped connection before awaiting
    # the Steam network call (same connection-starvation concern as /v1/stats).
    db.rollback()
    try:
        info = await _fetch_steam_profile(steam_id)
    except Exception:
        # Never surface Steam/provider details; the key is in the request URL.
        raise HTTPException(502, "Steam profile unavailable; try again") from None
    name = profiles.clean_name(info.get("personaname")) if isinstance(info, dict) else None
    if not name:
        raise HTTPException(502, "Steam profile unavailable; try again")
    # The Steam call awaited outside the auth check: re-verify the session was
    # not revoked (logout) while it was in flight before persisting or
    # returning any profile data. rollback() above expired cached objects, so
    # this get() issues a fresh SELECT in a new transaction.
    db.expire_all()
    if db.get(Session, token_hash) is None:
        raise HTTPException(401, "Sign in with Steam")
    row = db.get(User, user_id)
    if row is None:
        raise HTTPException(401, "Sign in with Steam")
    row.nickname = name
    row.avatar = profiles.clean_avatar(info.get("avatarfull"))
    row.profile_synced_at = datetime.now(timezone.utc)
    db.add(row)
    db.commit()
    return _profile_payload(row, csrf)


INVENTORY_ERRORS = {
    code: {"model": InventoryErrorResponse, "description": text}
    for code, text in {
        409: "The inventory is not public",
        429: "Refreshed too recently",
        502: "Steam sent an unusable response",
        503: "Steam is limiting requests or unavailable",
    }.items()
}


_inventory_render_slots = None
_inventory_render_loop = None


def _inventory_render_semaphore():
    """Bound concurrent response renders (loop-aware, like other slots)."""
    global _inventory_render_slots, _inventory_render_loop
    loop = asyncio.get_running_loop()
    if _inventory_render_loop is not loop:
        _inventory_render_slots = asyncio.Semaphore(2)
        _inventory_render_loop = loop
    return _inventory_render_slots


async def _inventory_response(request, db, user, read):
    """Run ``read`` for the session's own account and serialize the result."""
    steam_id = user.steam_id
    token_hash = request.state.session.token_hash
    # Same pattern as the profile refresh: no DB connection is held while
    # Steam answers, and a session revoked meanwhile receives nothing.
    db.rollback()
    result = await read(steam_id)
    db.expire_all()
    if db.get(Session, token_hash) is None:
        raise HTTPException(401, "Sign in with Steam")
    # Thousands of items repeat the same descriptions, so compression matters
    # on a phone. The body holds no secret and echoes no request input.
    # The items segment itself was serialized once per retrieval (see
    # InventoryService.render_json); what remains here — splicing the
    # dynamic fields and gzip — is bounded to a few concurrent renders
    # in worker threads, however many callers shared the retrieval.
    zipped = "gzip" in request.headers.get("accept-encoding", "")

    def encode():
        body = inventory.service.render_json(result, steam_id)
        return gzip.compress(body, 5) if zipped else body

    async def encode_bounded():
        async with _inventory_render_semaphore():
            return await asyncio.to_thread(encode)

    headers = {"Vary": "Accept-Encoding"}
    if zipped:
        headers["Content-Encoding"] = "gzip"
    return Response(
        await encode_bounded(), media_type="application/json", headers=headers
    )


@app.get(
    "/v1/me/inventory", response_model=InventoryResponse, responses=INVENTORY_ERRORS
)
async def steam_inventory(
    request: Request,
    user: User = Depends(current_user),
    db: DBSession = Depends(db_session),
):
    """The signed-in account's public CS2 inventory, cached when possible."""
    return await _inventory_response(request, db, user, inventory.service.get)


@app.post(
    "/v1/me/inventory/refresh",
    response_model=InventoryResponse,
    responses=INVENTORY_ERRORS,
)
async def refresh_steam_inventory(
    request: Request,
    user: User = Depends(current_user),
    db: DBSession = Depends(db_session),
):
    """Read the inventory from Steam again.

    When Steam fails and older data exists, that data is returned with
    ``lastError`` set instead of an error status.
    """
    return await _inventory_response(request, db, user, inventory.service.refresh)


@app.post("/v1/auth/logout")
def logout(
    request: Request,
    user: User = Depends(current_user),
    db: DBSession = Depends(db_session),
):
    if not _consume_session(db, request.state.session):
        raise HTTPException(409, "Session changed")
    db.commit()
    response = JSONResponse({"ok": True})
    response.delete_cookie("cs2_session", path="/")
    return response


@app.post("/v1/accounts/faceit")
async def link_faceit(
    user: User = Depends(current_user), db: DBSession = Depends(db_session)
):
    found = await players.by_steam(user.steam_id)
    if not found.get("player_id"):
        raise HTTPException(502, "Invalid player response")
    user.faceit_id = found["player_id"]
    db.add(user)
    db.commit()
    return {
        "faceitId": user.faceit_id,
        "method": "public SteamID association; not OAuth authorization",
    }


@app.delete("/v1/accounts/faceit")
def unlink_faceit(
    user: User = Depends(current_user), db: DBSession = Depends(db_session)
):
    user.faceit_id = None
    db.add(user)
    db.commit()
    return {"ok": True}


def faceit_id(user):
    if not user.faceit_id:
        raise HTTPException(409, "Connect FACEIT in Profile")
    return user.faceit_id


def _record_stats_snapshot(user_id, faceit_id, elo):
    """Best-effort snapshot recording on a worker thread with its own session.

    Runs detached from the request session: synchronous DB work (including
    possible row-lock waits) must never block the event loop, and ORM
    sessions must never be shared across threads. The ``with`` block closes
    the session (rolling back any still-open transaction) on every path, so
    locks are always released. Failures are swallowed by design: recording
    must never break the stats response.
    """
    try:
        with SessionLocal() as db:
            record_snapshot(db, user_id, faceit_id, elo)
    except Exception:
        pass


@app.get("/v1/stats")
async def stats(
    user: User = Depends(current_user), db: DBSession = Depends(db_session)
):
    # Capture immutable primitives, then release the request-scoped DB
    # connection back to the pool BEFORE any network awaits or the
    # recording worker thread. The auth dependency (same cached session
    # as `db` here) checked out a connection for its reads; holding it
    # across this handler's awaits while the recording thread needs a
    # second connection from the same pool can starve the pool under
    # concurrent stats requests (each holding one connection, each
    # recording thread waiting for another). Rollback ends the auth read
    # transaction — nothing was written — and returns the connection to
    # the pool; it also expires ORM attributes, which is why only the
    # captured int/str values are used below. Dependency teardown still
    # closes the session normally at response end.
    user_id = user.id
    pid = faceit_id(user)
    db.rollback()
    profile = await players.player(pid)
    try:
        data = await statistics.statistics(pid)
    except HTTPException as error:
        if error.status_code != 404:
            raise
        # A player can have a CS2 profile but no lifetime stats yet.
        data = {
            "source": "faceit", "kd": None, "winRate": None, "hs": None,
            "matches": None, "streak": None, "maps": [],
        }
    game = profile.get("games", {}).get("cs2", {})
    elo = game.get("faceit_elo")
    if isinstance(elo, int) and not isinstance(elo, bool):
        # Best effort and race-safe: recording re-validates that `pid` is
        # still the linked account (it may have changed while the FACEIT
        # calls above were in flight) and deduplicates concurrent calls.
        # It runs in a worker thread with a fresh, properly scoped session
        # so lock waits cannot block the event loop; the wait is bounded
        # so a stalled recording cannot stall this response either (the
        # thread finishes or fails safely in the background). A
        # chart-recording failure must never break the stats response.
        try:
            await asyncio.wait_for(
                asyncio.to_thread(_record_stats_snapshot, user_id, pid, elo),
                timeout=10,
            )
        except Exception:
            pass
    return {
        **data,
        "elo": game.get("faceit_elo"),
        "level": game.get("skill_level"),
        "nickname": profile.get("nickname"),
    }


@app.get("/v1/snapshots")
def snapshots(
    days: int = Query(30, ge=0, le=36500),
    user: User = Depends(current_user),
    db: DBSession = Depends(db_session),
):
    # Only rows explicitly attributed to the currently linked account are
    # attributable to the user-facing chart. With no linked account there
    # is nothing to show; attributed rows for a previously linked account
    # reappear if it is relinked. Pre-migration rows (faceit_id NULL) have
    # unknown owners: they are preserved in the database but never shown
    # for any account — attribution is never guessed.
    if not user.faceit_id:
        return []
    query = select(Snapshot).where(
        Snapshot.user_id == user.id,
        Snapshot.faceit_id == user.faceit_id,
    )
    if days:
        query = query.where(
            Snapshot.recorded_at >= datetime.now(timezone.utc) - timedelta(days=days)
        )
    rows = db.scalars(query.order_by(Snapshot.recorded_at)).all()
    return [{"elo": s.elo, "date": utc(s.recorded_at).isoformat()} for s in rows]


@app.get("/v1/matches")
async def match_history(
    offset: int = Query(0, ge=0, le=1000),
    limit: int = Query(20, ge=1, le=100),
    user: User = Depends(current_user),
):
    pid = faceit_id(user)
    raw = await matches.history(pid, offset, limit)
    map_names = await matches.history_maps(raw.get("items", []))
    return {
        "source": "faceit",
        "items": [
            {
                "id": m["match_id"],
                "map": map_names.get(m["match_id"]),
                "result": matches.history_result(m, pid),
                "date": m.get("finished_at"),
                "status": m.get("status"),
                "score": m.get("results", {}).get("score"),
                "url": "https://www.faceit.com/en/cs2/room/" + m["match_id"],
            }
            for m in raw.get("items", [])
        ],
        "offset": offset,
        "limit": limit,
    }


@app.get("/v1/matches/{match_id}")
async def match_detail(match_id: str, user: User = Depends(current_user)):
    pid = faceit_id(user)
    if len(match_id) > 100:
        raise HTTPException(422, "Invalid match ID")
    record, stats = await matches.detail_bundle(match_id)
    return matches.normalize_details(record, stats, pid)


CATALOG = [
    {
        "id": "ak47-redline",
        "name": "AK-47 | Redline",
        "weapon": "Rifle",
        "rarity": "Skin",
        "exterior": "Not specified",
        "image": "/skins/ak47-redline.png",
        "owned": False,
        "price": None,
    },
    {
        "id": "awp-asiimov",
        "name": "AWP | Asiimov",
        "weapon": "Sniper",
        "rarity": "Skin",
        "exterior": "Not specified",
        "image": "/skins/awp-asiimov.png",
        "owned": False,
        "price": None,
    },
    {
        "id": "m4a1s-printstream",
        "name": "M4A1-S | Printstream",
        "weapon": "Rifle",
        "rarity": "Skin",
        "exterior": "Not specified",
        "image": "/skins/m4a1s-printstream.png",
        "owned": False,
        "price": None,
    },
]


@app.get("/v1/catalog")
def catalog(_user: User = Depends(current_user)):
    return {
        "source": "curated CS2 skin renders; not personal inventory or live prices",
        "items": CATALOG,
    }


@app.get("/v1/favorites")
def favorites(user: User = Depends(current_user), db: DBSession = Depends(db_session)):
    return list(db.scalars(select(Favorite.item_id).where(Favorite.user_id == user.id)))


@app.put("/v1/favorites/{item_id}")
def favorite(
    item_id: str,
    user: User = Depends(current_user),
    db: DBSession = Depends(db_session),
):
    if item_id not in [i["id"] for i in CATALOG]:
        raise HTTPException(404, "Item not found")
    if not db.get(Favorite, (user.id, item_id)):
        db.add(Favorite(user_id=user.id, item_id=item_id))
        db.commit()
    return {"ok": True}


@app.delete("/v1/favorites/{item_id}")
def unfavorite(
    item_id: str,
    user: User = Depends(current_user),
    db: DBSession = Depends(db_session),
):
    row = db.get(Favorite, (user.id, item_id))
    if row:
        db.delete(row)
        db.commit()
    return {"ok": True}


class Preferences(BaseModel):
    sound: bool = True
    vibration: bool = True
    sync_alerts: bool = True
    theme: str = Field("system", pattern="^(system|dark|light)$")


@app.put("/v1/settings")
def preferences(
    body: Preferences,
    user: User = Depends(current_user),
    db: DBSession = Depends(db_session),
):
    user.settings = body.model_dump()
    db.add(user)
    db.commit()
    return user.settings


@app.get("/v1/notifications")
def notifications(
    user: User = Depends(current_user), db: DBSession = Depends(db_session)
):
    rows = db.scalars(
        select(Notification)
        .where(Notification.user_id == user.id)
        .order_by(Notification.created_at.desc())
        .limit(100)
    ).all()
    return [
        {"id": n.id, "title": n.title, "read": n.read, "date": n.created_at.isoformat()}
        for n in rows
    ]


@app.post("/v1/notifications/{notification_id}/read")
def read_notification(
    notification_id: int,
    user: User = Depends(current_user),
    db: DBSession = Depends(db_session),
):
    row = db.get(Notification, notification_id)
    if not row or row.user_id != user.id:
        raise HTTPException(404, "Notification not found")
    row.read = True
    db.commit()
    return {"ok": True}


@app.post("/v1/webhooks/faceit")
async def webhook(request: Request, db: DBSession = Depends(db_session)):
    expected = settings.faceit_webhook_secret
    verify_header(expected, request.headers.get("x-faceit-secret", ""))
    body = await request.body()
    if len(body) > 65536:
        raise HTTPException(413, "Payload too large")
    try:
        event = json.loads(body)
    except ValueError:
        raise HTTPException(400, "Invalid JSON") from None
    if not isinstance(event, dict):
        raise HTTPException(422, "Invalid event")
    event_type = event.get("event")
    if event_type not in SUPPORTED_EVENTS:
        return {"ignored": True}
    payload = event.get("payload", {})
    match_id = payload.get("id") if isinstance(payload, dict) else None
    if not isinstance(match_id, str) or len(match_id) > 100:
        raise HTTPException(422, "Missing match ID")
    # Resolve participants from the authenticated provider API, never from submitted user IDs.
    record = await matches.details(match_id)
    participant_ids = {
        p.get("player_id")
        for team in record.get("teams", {}).values()
        for p in team.get("roster", [])
    }
    users = db.scalars(select(User).where(User.faceit_id.in_(participant_ids))).all()
    for user in users:
        key = f"{event_type}:{match_id}"
        if db.scalar(
            select(Notification).where(
                Notification.user_id == user.id, Notification.event_id == key
            )
        ):
            continue
        db.add(
            Notification(
                user_id=user.id,
                event_id=key,
                title=f"FACEIT {event_type.removeprefix('match_status_')}: {match_id}",
            )
        )
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
    return {"ok": True, "delivery": "in-app only"}
