"""Run one worker; PostgreSQL advisory lock prevents overlapping replica runs."""
from datetime import datetime, timedelta, timezone
import logging
import time
from sqlalchemy import delete, select, text
from app.core.config import settings
from app.models.database import SessionLocal, engine, User, Snapshot, Session, LoginState, Notification
from app.services.faceit import Faceit, obj, integer
from app.api.security import utc

log = logging.getLogger("companion.sync")


def sync_once(service):
    now = datetime.now(timezone.utc)
    with engine.connect() as lock:
        postgres = engine.dialect.name == "postgresql"
        if postgres and not lock.execute(text("SELECT pg_try_advisory_lock(4282026)")).scalar():
            return
        try:
            with SessionLocal() as db:
                db.execute(delete(Session).where(Session.expires <= now))
                db.execute(delete(LoginState).where(LoginState.expires <= now))
                db.commit()
                ids = list(db.scalars(select(User.id).where(User.faceit_id.is_not(None))))
            for uid in ids:
                with SessionLocal() as db:
                    try:
                        user = db.get(User, uid)
                        if not user or not user.faceit_id:
                            continue
                        pid = user.faceit_id
                        last = db.scalar(select(Snapshot).where(Snapshot.user_id == uid)
                                         .order_by(Snapshot.recorded_at.desc()).limit(1))
                        if last and utc(last.recorded_at) > now - timedelta(minutes=55):
                            continue
                        elo = integer(obj(obj(service.player(pid).get("games")).get("cs2")).get("faceit_elo"))
                        db.refresh(user)
                        if elo is None or user.faceit_id != pid:
                            continue
                        snap = Snapshot(user_id=uid, elo=elo)
                        db.add(snap)
                        db.flush()
                        if user.settings.get("sync_alerts", True):
                            db.add(Notification(user_id=uid, event_id=f"sync:{snap.id}", title="FACEIT ELO synchronized"))
                        db.commit()
                    except Exception:
                        db.rollback()
                        log.exception("Sync failed for user %s", uid)
        finally:
            if postgres:
                lock.execute(text("SELECT pg_advisory_unlock(4282026)"))


def main():
    logging.basicConfig(level=logging.INFO)
    service = Faceit(settings.faceit_api_key)
    try:
        while True:
            try:
                sync_once(service)
            except Exception:
                log.exception("Sync cycle failed")
            time.sleep(3600)
    finally:
        service.close()


if __name__ == "__main__":
    main()
