"""Per-account inventory cache in front of the Steam Community reader.

Process-local, like the FACEIT cache (docs/ARCHITECTURE.md assumes one backend
worker; the provider refuses to activate on multi-worker deployments). Every
entry is keyed by the verified SteamID of the signed-in session.

The cache is bounded three ways and evicts least-recently-used accounts first:
at most MAX_ENTRIES accounts, at most steam_inventory_cache_max_items items in
total, and at most steam_inventory_cache_max_bytes of serialized entries.
"""

import asyncio
import json
import logging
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
from app.services.steam.provider_limiter import DbProviderLimiter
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
# Reasons that mean this server capped a complete upstream inventory on
# purpose, as opposed to Steam stopping early. Distinct from partial.
CAP_REASONS = {"item_limit", "page_limit"}

logger = logging.getLogger("cs2.steam.inventory")


@dataclass
class Entry:
    items: list[InventoryItem]
    summary: InventorySummary
    reported_count: int | None
    partial_reason: str | None
    stored_at: float
    synced_at: datetime
    # Serialized (UTF-8 JSON) size of the entry's items. This is the cache
    # budget's accounting unit — deliberately distinct from in-process RSS,
    # which also holds Python object overhead and is measured separately
    # in tests. Never sent anywhere.
    byte_size: int = 0
    # Items serialized once, at retrieval time. Rendering a response for
    # any number of callers reuses this text instead of re-serializing
    # up to 5,000 items per caller (Phase 02.2).
    items_json: str = ""

    @property
    def truncated(self):
        """This server capped a complete upstream inventory."""
        return self.partial_reason in CAP_REASONS


@dataclass
class Failure:
    problem: InventoryError
    at: float


def serialize_items(items):
    """``(items as a JSON array string, serialized UTF-8 byte size)``.

    One pass over the items, in a worker thread at retrieval time, so the
    expensive serialization is paid once per retrieval — however many
    callers share it — instead of once per response.
    """
    parts = [item.model_dump_json() for item in items]
    return "[" + ",".join(parts) + "]", sum(len(part.encode("utf-8")) for part in parts)


def estimate_entry_size(items):
    """Serialized size of the cached items, in UTF-8 bytes.

    Measured once per retrieval in a worker thread. Length is counted in
    encoded bytes, not characters: CJK/emoji content must not undercount
    the cache budget. This measures serialized size only; actual Python
    process memory (RSS) is higher and is bounded separately by the item
    cap and measured under synthetic load in tests.
    """
    return sum(len(item.model_dump_json().encode("utf-8")) for item in items)


class InventoryService:
    def __init__(self, client=None, clock=time.monotonic):
        self.client = client or SteamInventoryClient()
        self._now = clock
        self._entries = OrderedDict()
        self._failures = OrderedDict()
        self._inflight = {}
        self._cached_items = 0
        self._cached_bytes = 0

    async def get(self, steam_id):
        """Cached data when there is any, otherwise a first retrieval.

        Old data comes back at once, marked stale, so opening the page never
        waits for Steam. The client then asks for a refresh.
        """
        self._gate()
        entry = self._entry(steam_id)
        if entry is None:
            failure = self._recent_failure(steam_id)
            if failure:
                raise failure
            entry = await self._load(steam_id)
        return self._response(steam_id, entry)

    async def refresh(self, steam_id):
        """Read Steam again, at most once per cooldown for each account."""
        self._gate()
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

    def _gate(self):
        """Fail closed before touching cache or upstream."""
        if settings.inventory_provider_state() != "active":
            raise InventoryError("provider_disabled")

    def _entry(self, steam_id):
        entry = self._entries.get(steam_id)
        if entry and self._now() - entry.stored_at > MAX_AGE:
            self._drop(steam_id)
            return None
        if entry is not None:
            self._entries.move_to_end(steam_id)  # access-based LRU
        return entry

    def _recent_failure(self, steam_id):
        failure = self._failures.get(steam_id)
        if failure and self._now() - failure.at < FAILURE_TTL:
            self._failures.move_to_end(steam_id)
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
            pending = sum(
                1
                for running in self._inflight.values()
                if not running.done() and running.get_loop() is loop
            )
            if pending >= settings.steam_inventory_max_pending_retrievals:
                # Bound queued work: past this many distinct accounts the
                # caller waits outside instead of piling tasks (and their
                # eventual serialized responses) onto this process.
                raise InventoryError("server_busy", 10)
            task = loop.create_task(self._retrieve(steam_id))
            self._inflight[steam_id] = task
            # Remove the entry only while this exact task still owns the key,
            # and consume its exception so a disconnected caller's task never
            # logs "exception was never retrieved" (F-7).
            def _cleanup(done, key=steam_id):
                if self._inflight.get(key) is done:
                    self._inflight.pop(key, None)
                done.cancelled() or done.exception()

            task.add_done_callback(_cleanup)
        # Shielded: a phone that disconnects does not waste the work.
        return await asyncio.shield(task)

    async def _retrieve(self, steam_id):
        try:
            raw = await self.client.fetch(steam_id)
            items = await asyncio.to_thread(build_items, steam_id, raw)
            items_json, byte_size = await asyncio.to_thread(serialize_items, items)
            entry = Entry(
                items=items,
                summary=summarize(items),
                reported_count=raw.reported_count,
                partial_reason=raw.partial_reason,
                stored_at=self._now(),
                synced_at=datetime.now(timezone.utc),
                byte_size=byte_size,
                items_json=items_json,
            )
            previous = self._entry(steam_id)
            if entry.partial_reason and previous and not previous.partial_reason:
                # Complete data beats newer data with holes in it.
                self._fail(steam_id, InventoryError("inventory_incomplete"))
                return previous
            self._store(steam_id, entry)
            self._failures.pop(steam_id, None)
            self._enforce_budgets(steam_id)
            return entry
        except InventoryError as error:
            self._fail(steam_id, error)
            raise

    def _store(self, steam_id, entry):
        old = self._entries.get(steam_id)
        self._entries[steam_id] = entry
        self._entries.move_to_end(steam_id)
        if old is not None:
            self._cached_items -= len(old.items)
            self._cached_bytes -= old.byte_size
        self._cached_items += len(entry.items)
        self._cached_bytes += entry.byte_size

    def _drop(self, steam_id):
        entry = self._entries.pop(steam_id, None)
        if entry is not None:
            self._cached_items -= len(entry.items)
            self._cached_bytes -= entry.byte_size

    def _enforce_budgets(self, steam_id):
        """Evict least-recently-used accounts until every budget holds.

        Budgets are strict: eviction removes other accounts first, and a
        single just-stored entry that still exceeds the item or byte budget
        on its own is dropped rather than retained over budget. (The caller
        still receives that one response; it is simply not cached.)
        """
        max_items = settings.steam_inventory_cache_max_items
        max_bytes = settings.steam_inventory_cache_max_bytes

        def over():
            return (
                len(self._entries) > MAX_ENTRIES
                or self._cached_items > max_items
                or self._cached_bytes > max_bytes
            )

        while self._entries and over():
            oldest = next((key for key in self._entries if key != steam_id), None)
            if oldest is None:
                break
            self._drop(oldest)
            logger.info("inventory cache evicted reason=budget accounts=%d", len(self._entries))
        if steam_id in self._entries and over():
            self._drop(steam_id)
            logger.info("inventory cache dropped oversized entry accounts=%d", len(self._entries))

    def _fail(self, steam_id, problem):
        self._failures[steam_id] = Failure(problem, self._now())
        self._failures.move_to_end(steam_id)
        while len(self._failures) > MAX_ENTRIES:
            self._failures.popitem(last=False)

    def render_json(self, response, steam_id):
        """Serialize ``response`` to JSON bytes for the HTTP route.

        The items segment — by far the expensive part — is reused from
        the cache entry's one-time serialization when that exact entry
        produced this response; only the small dynamic fields (stale,
        refreshAvailableIn, lastError, ...) are re-rendered per caller.
        Falls back to a full dump when the entry is gone or replaced.
        """
        entry = self._entries.get(steam_id)
        # Pydantic copies the list (not the items) into the response, so
        # identity is checked on the items themselves, plus length.
        same_items = (
            entry is not None
            and entry.items_json
            and len(entry.items) == len(response.items)
            and (not entry.items or entry.items[0] is response.items[0])
        )
        if same_items:
            base = response.model_dump(mode="json", exclude={"items"})
            head = json.dumps(base, ensure_ascii=False, separators=(",", ":"))
            return (head[:-1] + ',"items":' + entry.items_json + "}").encode("utf-8")
        return response.model_dump_json().encode("utf-8")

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
            truncated=entry.truncated,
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


# Production singleton: the shared database limiter, so budget/cooldown/
# pacing hold across every worker and replica using this database. The
# limiter connects lazily; importing this module touches no database.
service = InventoryService(
    SteamInventoryClient(limiter=DbProviderLimiter(settings.database_url))
)
