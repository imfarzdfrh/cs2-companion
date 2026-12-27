"""Per-account inventory cache in front of the Steam Community reader.

Process-local, like the FACEIT cache (docs/ARCHITECTURE.md assumes one backend
worker). Every entry is keyed by the verified SteamID of the signed-in session.
"""

import asyncio
import time
from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime, timezone

from app.core.config import settings
from app.services.steam.inventory_client import (
    MESSAGES,
    InventoryError,
    SteamInventoryClient,
)
from app.services.steam.inventory_items import build_items, summarize
from app.services.steam.schemas import (
    InventoryItem,
    InventoryProblem,
    InventoryResponse,
    InventorySummary,
)

MAX_ENTRIES = 200
# Beyond this age data is no longer shown, not even while Steam is down.
MAX_AGE = 24 * 3600
# An incomplete inventory is due for another attempt sooner.
PARTIAL_TTL = 60
# Repeated attempts right after a failure get the same answer without a request.
FAILURE_TTL = 15


@dataclass
class Entry:
    items: list[InventoryItem]
    summary: InventorySummary
    reported_count: int | None
    partial_reason: str | None
    stored_at: float
    synced_at: datetime


@dataclass
class Failure:
    problem: InventoryError
    at: float


class InventoryService:
    def __init__(self, client=None, clock=time.monotonic):
        self.client = client or SteamInventoryClient()
        self._now = clock
        self._entries = OrderedDict()
        self._failures = OrderedDict()
        self._inflight = {}

    async def get(self, steam_id):
        """Cached data when there is any, otherwise a first retrieval.

        Old data comes back at once, marked stale, so opening the page never
        waits for Steam. The client then asks for a refresh.
        """
        entry = self._entry(steam_id)
        if entry is None:
            failure = self._recent_failure(steam_id)
            if failure:
                raise failure
            entry = await self._load(steam_id)
        return self._response(steam_id, entry)

    async def refresh(self, steam_id):
        """Read Steam again, at most once per cooldown for each account."""
        if steam_id not in self._inflight:
            wait = self._refresh_wait(steam_id)
            if wait > 0:
                raise InventoryError("refresh_cooldown", wait)
        entry = self._entry(steam_id)
        failure = self._recent_failure(steam_id)
        try:
            if failure:
                raise failure
            entry = await self._load(steam_id)
        except InventoryError:
            if entry is None:
                raise
        return self._response(steam_id, entry)

    def _entry(self, steam_id):
        entry = self._entries.get(steam_id)
        if entry and self._now() - entry.stored_at > MAX_AGE:
            del self._entries[steam_id]
            return None
        return entry

    def _recent_failure(self, steam_id):
        failure = self._failures.get(steam_id)
        if failure and self._now() - failure.at < FAILURE_TTL:
            return InventoryError(failure.problem.code, failure.problem.retry_after)
        return None

    def _refresh_wait(self, steam_id):
        entry = self._entries.get(steam_id)
        if entry is None:
            return 0
        return settings.steam_inventory_refresh_cooldown - (self._now() - entry.stored_at)

    async def _load(self, steam_id):
        """One retrieval per account at a time; concurrent callers share it."""
        loop = asyncio.get_running_loop()
        task = self._inflight.get(steam_id)
        if task is None or task.get_loop() is not loop:
            task = loop.create_task(self._retrieve(steam_id))
            # A caller that goes away must not leave an unread exception behind.
            task.add_done_callback(lambda done: done.cancelled() or done.exception())
            self._inflight[steam_id] = task
        # Shielded: a phone that disconnects does not waste the work.
        return await asyncio.shield(task)

    async def _retrieve(self, steam_id):
        try:
            raw = await self.client.fetch(steam_id)
            items = await asyncio.to_thread(build_items, steam_id, raw)
            entry = Entry(
                items=items,
                summary=summarize(items),
                reported_count=raw.reported_count,
                partial_reason=raw.partial_reason,
                stored_at=self._now(),
                synced_at=datetime.now(timezone.utc),
            )
            previous = self._entry(steam_id)
            if entry.partial_reason and previous and not previous.partial_reason:
                # Complete data beats newer data with holes in it.
                self._fail(steam_id, InventoryError("inventory_incomplete"))
                return previous
            self._entries[steam_id] = entry
            self._entries.move_to_end(steam_id)
            self._failures.pop(steam_id, None)
            while len(self._entries) > MAX_ENTRIES:
                self._entries.popitem(last=False)
            return entry
        except InventoryError as error:
            self._fail(steam_id, error)
            raise
        finally:
            self._inflight.pop(steam_id, None)

    def _fail(self, steam_id, problem):
        self._failures[steam_id] = Failure(problem, self._now())
        self._failures.move_to_end(steam_id)
        while len(self._failures) > MAX_ENTRIES:
            self._failures.popitem(last=False)

    def _response(self, steam_id, entry):
        ttl = settings.steam_inventory_cache_ttl
        if entry.partial_reason:
            ttl = min(ttl, PARTIAL_TTL)
        failure = self._failures.get(steam_id)
        listed = entry.summary.uniqueAssets
        waits = [self._refresh_wait(steam_id), self.client.cooldown_remaining()]
        if failure:
            waits.append(FAILURE_TTL - (self._now() - failure.at))
        return InventoryResponse(
            steamId=steam_id,
            status="partial" if entry.partial_reason else "complete",
            partialReason=entry.partial_reason,
            stale=failure is not None or self._now() - entry.stored_at >= ttl,
            syncedAt=entry.synced_at.isoformat(),
            refreshAvailableIn=max(0, round(max(waits))),
            reportedCount=entry.reported_count,
            hiddenCount=(
                0 if entry.partial_reason else max(0, (entry.reported_count or 0) - listed)
            ),
            lastError=(
                InventoryProblem(
                    code=failure.problem.code,
                    message=MESSAGES[failure.problem.code][1],
                    retryAfter=failure.problem.retry_after,
                )
                if failure
                else None
            ),
            summary=entry.summary,
            items=entry.items,
        )


service = InventoryService()
