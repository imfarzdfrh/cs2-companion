from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DBSession
from app.models.database import User, Favorite, Notification, db_session
from app.api.security import require_user, utc
from app.api.contracts import CatalogItem, Notice

router = APIRouter()
CATALOG = [
    CatalogItem(id="ak47-redline", name="AK-47 | Redline", weapon="Rifle", image="/skins/ak47-redline.png"),
    CatalogItem(id="awp-asiimov", name="AWP | Asiimov", weapon="Sniper", image="/skins/awp-asiimov.png"),
    CatalogItem(id="m4a1s-printstream", name="M4A1-S | Printstream", weapon="Rifle", image="/skins/m4a1s-printstream.png"),
]


@router.get("/catalog", response_model=list[CatalogItem])
def catalog():
    return CATALOG


@router.get("/favorites", response_model=list[str])
def favorites(user: User = Depends(require_user), db: DBSession = Depends(db_session)):
    return list(db.scalars(select(Favorite.item_id).where(Favorite.user_id == user.id, Favorite.item_id.in_([item.id for item in CATALOG]))))


@router.put("/favorites/{item_id}")
def favorite(item_id: str, user: User = Depends(require_user), db: DBSession = Depends(db_session)):
    if item_id not in {item.id for item in CATALOG}:
        raise HTTPException(404, "Catalog item not found")
    if not db.get(Favorite, (user.id, item_id)):
        db.add(Favorite(user_id=user.id, item_id=item_id))
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            if not db.get(Favorite, (user.id, item_id)):
                raise
    return {"ok": True}


@router.delete("/favorites/{item_id}")
def unfavorite(item_id: str, user: User = Depends(require_user), db: DBSession = Depends(db_session)):
    row = db.get(Favorite, (user.id, item_id))
    if row:
        db.delete(row)
        db.commit()
    return {"ok": True}


@router.get("/notifications", response_model=list[Notice])
def notices(user: User = Depends(require_user), db: DBSession = Depends(db_session)):
    rows = db.scalars(select(Notification).where(Notification.user_id == user.id)
                      .order_by(Notification.created_at.desc()).limit(100)).all()
    return [Notice(id=row.id, title=row.title, read=row.read, date=utc(row.created_at)) for row in rows]


@router.put("/notifications/{notice_id}/read")
def read_notice(notice_id: int, user: User = Depends(require_user), db: DBSession = Depends(db_session)):
    row = db.get(Notification, notice_id)
    if not row or row.user_id != user.id:
        raise HTTPException(404, "Notification not found")
    row.read = True
    db.commit()
    return {"ok": True}
