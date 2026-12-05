from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Depends, HTTPException, Query, Path, Request
from sqlalchemy import delete, select
from sqlalchemy.orm import Session as DBSession
from app.models.database import User, Snapshot, Notification, db_session
from app.api.security import require_user, profile, utc
from app.api.contracts import Profile, Preferences, Stats, MatchPage, MatchDetail, SnapshotOut
from app.services.faceit import Faceit

router = APIRouter()


def faceit(request: Request) -> Faceit:
    return request.app.state.faceit


def linked(user: User):
    if not user.faceit_id:
        raise HTTPException(409, "Associate your FACEIT account first")
    return user.faceit_id


@router.put("/account/faceit", response_model=Profile)
def link(request: Request, user: User = Depends(require_user), db: DBSession = Depends(db_session),
         service: Faceit = Depends(faceit)):
    player_id = service.by_steam(user.steam_id)
    if user.faceit_id != player_id:
        db.execute(delete(Snapshot).where(Snapshot.user_id == user.id))
        db.execute(delete(Notification).where(Notification.user_id == user.id))
    user.faceit_id = player_id
    db.commit()
    return profile(user, request.state.session)


@router.delete("/account/faceit", response_model=Profile)
def unlink(request: Request, user: User = Depends(require_user), db: DBSession = Depends(db_session)):
    user.faceit_id = None
    db.execute(delete(Snapshot).where(Snapshot.user_id == user.id))
    db.execute(delete(Notification).where(Notification.user_id == user.id))
    db.commit()
    return profile(user, request.state.session)


@router.put("/account/preferences", response_model=Preferences)
def preferences(body: Preferences, user: User = Depends(require_user), db: DBSession = Depends(db_session)):
    user.settings = body.model_dump()
    db.commit()
    return body


@router.get("/stats", response_model=Stats)
def stats(user: User = Depends(require_user), service: Faceit = Depends(faceit)):
    return service.stats(linked(user))


@router.get("/matches", response_model=MatchPage)
def history(offset: int = Query(0, ge=0, le=1000), limit: int = Query(20, ge=1, le=100),
            user: User = Depends(require_user), service: Faceit = Depends(faceit)):
    items = service.history(linked(user), offset, limit)
    next_offset = offset + limit
    return MatchPage(items=items, nextOffset=next_offset if len(items) == limit and next_offset <= 1000 else None)


@router.get("/matches/{match_id}", response_model=MatchDetail)
def details(match_id: str = Path(pattern=r"^[A-Za-z0-9_-]{1,100}$"),
            user: User = Depends(require_user), service: Faceit = Depends(faceit)):
    return service.detail(match_id, linked(user))


@router.get("/snapshots", response_model=list[SnapshotOut])
def snapshots(days: int = Query(30, ge=1, le=365), user: User = Depends(require_user),
              db: DBSession = Depends(db_session)):
    linked(user)
    since = datetime.now(timezone.utc) - timedelta(days=days)
    rows = db.scalars(select(Snapshot).where(Snapshot.user_id == user.id, Snapshot.recorded_at >= since)
                      .order_by(Snapshot.recorded_at.desc()).limit(9000)).all()
    return [SnapshotOut(elo=row.elo, date=utc(row.recorded_at)) for row in reversed(rows)]
