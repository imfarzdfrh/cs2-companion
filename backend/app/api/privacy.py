"""Authenticated export and explicit deletion of local companion account data."""
from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict
from typing import Literal
from sqlalchemy import delete, select
from sqlalchemy.orm import Session as DBSession
from app.api.security import require_user, SESSION_COOKIE, utc
from app.models.database import User, Session, Favorite, Snapshot, Notification, db_session
from app.api.contracts import Preferences

router = APIRouter()


class DeleteAccount(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirmation: Literal["DELETE"]


@router.get("/account/export")
def export_account(user: User = Depends(require_user), db: DBSession = Depends(db_session)):
    uid = user.id
    favorites = list(db.scalars(select(Favorite.item_id).where(Favorite.user_id == uid)))
    snapshots = db.scalars(select(Snapshot).where(Snapshot.user_id == uid)
                          .order_by(Snapshot.recorded_at)).all()
    notices = db.scalars(select(Notification).where(Notification.user_id == uid)
                        .order_by(Notification.created_at)).all()
    return {
        "schemaVersion": 1,
        "account": {
            "steamId": user.steam_id,
            "faceitId": user.faceit_id,
            "nickname": user.nickname,
            "avatar": user.avatar,
            "createdAt": utc(user.created_at).isoformat(),
        },
        "preferences": Preferences(**{k: v for k, v in user.settings.items()
                                      if k in {"theme", "sync_alerts"}}).model_dump(),
        "favorites": favorites,
        "snapshots": [{"elo": item.elo, "date": utc(item.recorded_at).isoformat()} for item in snapshots],
        "notifications": [{"title": item.title, "read": item.read,
                           "date": utc(item.created_at).isoformat()} for item in notices],
    }


@router.delete("/account")
def delete_account(body: DeleteAccount, user: User = Depends(require_user),
                   db: DBSession = Depends(db_session)):
    # Explicit child deletion keeps SQLite development behavior consistent with PostgreSQL.
    # Foreign keys provide an additional constraint against concurrent orphan writes.
    uid = user.id
    for model in (Session, Favorite, Snapshot, Notification):
        db.execute(delete(model).where(model.user_id == uid))
    db.execute(delete(User).where(User.id == uid))
    db.commit()
    response = JSONResponse({"ok": True})
    response.delete_cookie(SESSION_COOKIE, path="/api/v2")
    return response
