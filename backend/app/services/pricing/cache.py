"""Atomic single-flight snapshot cache with last-known-good retention."""

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Generic, TypeVar

T = TypeVar("T")


@dataclass(frozen=True)
class CachedSnapshot(Generic[T]):
    data: T
    stored_at: float
    ttl_seconds: float

    def is_fresh(self, now: float | None = None) -> bool:
        t = time.monotonic() if now is None else now
        return (t - self.stored_at) < self.ttl_seconds


class SnapshotCache(Generic[T]):
    """In-memory snapshot store with atomic replacement and single-flight refresh."""

    def __init__(self, ttl_seconds: float = 330.0) -> None:
        self._ttl_seconds = ttl_seconds
        self._snapshots: dict[str, CachedSnapshot[T]] = {}
        self._inflight: dict[str, asyncio.Task[T]] = {}

    def get(self, key: str) -> CachedSnapshot[T] | None:
        return self._snapshots.get(key)

    def put(self, key: str, data: T) -> CachedSnapshot[T]:
        snap = CachedSnapshot(data=data, stored_at=time.monotonic(), ttl_seconds=self._ttl_seconds)
        self._snapshots[key] = snap
        return snap

    async def get_or_refresh(
        self,
        key: str,
        loader: Callable[[], Awaitable[T]],
    ) -> tuple[T, bool]:
        """Return ``(data, stale)``. Coalesces concurrent refreshes for the same key."""
        existing = self._snapshots.get(key)
        if existing and existing.is_fresh():
            return existing.data, False

        task = self._inflight.get(key)
        if task is None:
            async def _run() -> T:
                result = await loader()
                self.put(key, result)
                return result

            task = asyncio.create_task(_run())
            self._inflight[key] = task

            def _cleanup(finished: asyncio.Task[T]) -> None:
                if self._inflight.get(key) is finished:
                    self._inflight.pop(key, None)

            task.add_done_callback(_cleanup)

        try:
            data = await task
            return data, False
        except Exception:
            if existing is not None:
                return existing.data, True
            raise
