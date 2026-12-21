"""Run with python -m app.workers.sync; snapshots accumulate from first sync."""

import asyncio
from sqlalchemy import select
from app.models.database import SessionLocal, User, Notification
from app.services.elo import has_recent_snapshot, record_snapshot
from app.services.faceit.players import player


async def sync_once():
    with SessionLocal() as db:
        # Materialize plain values first: each user is then handled in a
        # fresh session, and record_snapshot re-validates the link at
        # insertion time (the account may change during the fetch below).
        targets = db.execute(
            select(
                User.id,
                User.faceit_id,
                User.legacy_faceit_id,
                User.settings,
            ).where(User.faceit_id.is_not(None))
        ).all()
    for user_id, faceit_id, legacy_faceit_id, user_settings in targets:
        try:
            with SessionLocal() as db:
                if has_recent_snapshot(
                    db, user_id, faceit_id, legacy_owner=legacy_faceit_id
                ):
                    continue
            data = await player(faceit_id)
            elo = data.get("games", {}).get("cs2", {}).get("faceit_elo")
            if not isinstance(elo, int) or isinstance(elo, bool):
                continue

            def notification(snapshot, _user_id=user_id):
                return Notification(
                    user_id=_user_id,
                    event_id=f"sync:{snapshot.id}",
                    title="FACEIT statistics synchronized",
                )

            with SessionLocal() as db:
                # Snapshot + notification persist in one transaction: the
                # callback runs after flush, before the single commit.
                record_snapshot(
                    db,
                    user_id,
                    faceit_id,
                    elo,
                    before_commit=(
                        notification
                        if (user_settings or {}).get("sync_alerts", True)
                        else None
                    ),
                )
        except Exception:
            print(f"Sync failed for internal user {user_id}; retry next interval")


async def main():
    while True:
        await sync_once()
        await asyncio.sleep(3600)


if __name__ == "__main__":
    asyncio.run(main())
