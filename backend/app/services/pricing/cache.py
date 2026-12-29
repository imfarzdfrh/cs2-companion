"""Single-flight snapshot cache with bounded, validated last-known-good data.

Phase 03.1.1 hardening:

- **Shared retrievals survive caller cancellation.** The previous version
  awaited a bare ``asyncio.Task``; cancelling one waiting request cancelled
  the shared refresh, so a second caller saw ``CancelledError`` even though it
  never cancelled anything. The await is now shielded and the retrieval task
  owns its own lifetime.
- **Invalid payloads cannot replace a good snapshot.** ``validate`` runs
  before the store; a rejected payload leaves the previous snapshot in place
  (and is reported as stale, never as fresh data).
- **Bounded staleness.** Snapshots older than ``max_stale_seconds`` are
  discarded instead of being served forever as "stale".
- **Bounded memory and concurrency.** Entries are capped; concurrent upstream
  refreshes are capped by a semaphore so a burst of requests cannot open an
  unbounded number of provider calls.
"""

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Generic, TypeVar

from app.services.pricing.errors import MarketError

T = TypeVar("T")


@dataclass(frozen=True)
class CachedSnapshot(Generic[T]):
    data: T
    stored_at: float
    ttl_seconds: float
    max_stale_seconds: float

    def is_fresh(self, now: float | None = None) -> bool:
        t = time.monotonic() if now is None else now
        return (t - self.stored_at) < self.ttl_seconds

    def is_usable_stale(self, now: float | None = None) -> bool:
        t = time.monotonic() if now is None else now
        return (t - self.stored_at) <= self.max_stale_seconds

    def age(self, now: float | None = None) -> float:
        t = time.monotonic() if now is None else now
        return max(0.0, t - self.stored_at)


class SnapshotCache(Generic[T]):
    """In-memory snapshot store with atomic replacement and single-flight refresh."""

    def __init__(
        self,
        ttl_seconds: float = 330.0,
        *,
        max_stale_seconds: float = 3600.0,
        max_entries: int = 6,
        max_concurrent_refreshes: int = 2,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._ttl_seconds = float(ttl_seconds)
        self._max_stale_seconds = float(max_stale_seconds)
        self._max_entries = max(1, int(max_entries))
        self._max_concurrent_refreshes = max(1, int(max_concurrent_refreshes))
        self._clock = clock
        self._snapshots: dict[str, CachedSnapshot[T]] = {}
        self._inflight: dict[str, asyncio.Task[T]] = {}
        self._semaphore: asyncio.Semaphore | None = None
        self._semaphore_loop: asyncio.AbstractEventLoop | None = None

    # -- inspection -------------------------------------------------------
    def get(self, key: str) -> CachedSnapshot[T] | None:
        return self._snapshots.get(key)

    def snapshot_age(self, key: str) -> float | None:
        entry = self._snapshots.get(key)
        return None if entry is None else entry.age(self._clock())

    def inflight(self, key: str) -> bool:
        return key in self._inflight

    def keys(self) -> tuple[str, ...]:
        return tuple(self._snapshots)

    def invalidate(self, key: str | None = None) -> None:
        """Drop a snapshot (or all of them) — never touches a running refresh."""
        if key is None:
            self._snapshots.clear()
        else:
            self._snapshots.pop(key, None)

    # -- storage ----------------------------------------------------------
    def put(self, key: str, data: T) -> CachedSnapshot[T]:
        entry = CachedSnapshot(
            data=data,
            stored_at=self._clock(),
            ttl_seconds=self._ttl_seconds,
            max_stale_seconds=self._max_stale_seconds,
        )
        self._snapshots[key] = entry
        self._evict(exclude=key)
        return entry

    def _evict(self, *, exclude: str | None = None) -> None:
        """Keep at most ``max_entries`` snapshots, oldest first."""
        overflow = len(self._snapshots) - self._max_entries
        if overflow <= 0:
            return
        candidates = [
            (entry.stored_at, key)
            for key, entry in self._snapshots.items()
            if key != exclude and key not in self._inflight
        ]
        candidates.sort()
        for _, key in candidates[:overflow]:
            self._snapshots.pop(key, None)

    # -- refresh ----------------------------------------------------------
    def _sem(self) -> asyncio.Semaphore:
        loop = asyncio.get_running_loop()
        if self._semaphore is None or self._semaphore_loop is not loop:
            self._semaphore = asyncio.Semaphore(self._max_concurrent_refreshes)
            self._semaphore_loop = loop
        return self._semaphore

    def _start(
        self,
        key: str,
        loader: Callable[[], Awaitable[T]],
        validate: Callable[[T], bool] | None,
    ) -> asyncio.Task[T]:
        semaphore = self._sem()

        async def _run() -> T:
            async with semaphore:
                result = await loader()
                if validate is not None and not validate(result):
                    raise MarketError(
                        "provider_invalid_response",
                        "Provider returned a payload this deployment rejects.",
                        status_code=502,
                    )
                self.put(key, result)
                return result

        task = asyncio.get_running_loop().create_task(_run())
        self._inflight[key] = task

        def _finish(finished: asyncio.Task[T]) -> None:
            if self._inflight.get(key) is finished:
                self._inflight.pop(key, None)
            # Mark the outcome as retrieved so a refresh whose callers all gave
            # up cannot log "Task exception was never retrieved".
            if not finished.cancelled():
                finished.exception()

        task.add_done_callback(_finish)
        return task

    async def get_or_refresh(
        self,
        key: str,
        loader: Callable[[], Awaitable[T]],
        *,
        validate: Callable[[T], bool] | None = None,
    ) -> tuple[T, bool]:
        """Return ``(data, stale)``.

        Coalesces concurrent refreshes for the same key. A cancelled caller
        only cancels *its own* wait; the shared retrieval keeps running for
        everyone else. On failure the last-known-good snapshot is returned
        while it is within ``max_stale_seconds``, otherwise the error is
        propagated (never a silent empty result).
        """
        existing = self._snapshots.get(key)
        if existing is not None and existing.is_fresh(self._clock()):
            return existing.data, False

        task = self._inflight.get(key)
        if task is None:
            task = self._start(key, loader, validate)

        try:
            return await asyncio.shield(task), False
        except asyncio.CancelledError:
            # Our caller went away; the shared refresh continues.
            raise
        except Exception:
            stale = self._snapshots.get(key)
            if stale is not None and stale.is_usable_stale(self._clock()):
                return stale.data, True
            raise
