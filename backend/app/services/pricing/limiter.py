"""Persistent provider rate limiter and cooldown manager.

Mirrors the Phase 02.2 fail-closed design:
- Never issues DDL at runtime (table ``market_provider_limiter`` is created by Alembic ``0008``).
- Any database error raises ``MarketLimiterUnavailable`` and blocks outbound traffic.
- Cooldown deadlines are monotonic-safe (``max(current, requested)``) — never shortened.
"""

import threading
import time
from dataclasses import dataclass

from sqlalchemy import Column, Float, Integer, MetaData, String, Table, select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

_metadata = MetaData()
market_provider_limiter = Table(
    "market_provider_limiter",
    _metadata,
    Column("provider", String(length=32), primary_key=True),
    Column("window_start", Float(), nullable=False),
    Column("window_used", Integer(), nullable=False),
    Column("cooldown_until", Float(), nullable=False),
    Column("next_refresh_at", Float(), nullable=False),
)


class MarketLimiterUnavailable(Exception):
    """Raised when the persistent limiter cannot be consulted (fail closed)."""


@dataclass(frozen=True)
class ReservationResult:
    allowed: bool
    retry_after: int = 0
    reason: str | None = None


class MemoryMarketLimiter:
    """Thread-safe in-memory limiter for tests and single-process usage."""

    def __init__(
        self,
        *,
        max_per_window: int = 8,
        window_seconds: float = 300.0,
        min_refresh_interval: float = 330.0,
    ) -> None:
        self._lock = threading.Lock()
        self._max_per_window = max_per_window
        self._window_seconds = window_seconds
        self._min_refresh_interval = min_refresh_interval
        self._state: dict[str, dict[str, float | int]] = {}

    def _entry(self, provider: str, now: float) -> dict[str, float | int]:
        return self._state.setdefault(
            provider,
            {
                "window_start": now,
                "window_used": 0,
                "cooldown_until": 0.0,
                "next_refresh_at": 0.0,
            },
        )

    def reserve(self, provider: str, now: float | None = None) -> ReservationResult:
        t = time.time() if now is None else now
        with self._lock:
            entry = self._entry(provider, t)
            if t < float(entry["cooldown_until"]):
                return ReservationResult(
                    allowed=False,
                    retry_after=max(1, int(float(entry["cooldown_until"]) - t)),
                    reason="cooldown",
                )
            if t - float(entry["window_start"]) >= self._window_seconds:
                entry["window_start"] = t
                entry["window_used"] = 0
            if int(entry["window_used"]) >= self._max_per_window:
                wait = max(1, int(float(entry["window_start"]) + self._window_seconds - t))
                return ReservationResult(allowed=False, retry_after=wait, reason="quota")
            if t < float(entry["next_refresh_at"]):
                return ReservationResult(
                    allowed=False,
                    retry_after=max(1, int(float(entry["next_refresh_at"]) - t)),
                    reason="pacing",
                )
            entry["window_used"] = int(entry["window_used"]) + 1
            entry["next_refresh_at"] = t + self._min_refresh_interval
            return ReservationResult(allowed=True)

    def start_cooldown(self, provider: str, seconds: float, now: float | None = None) -> float:
        t = time.time() if now is None else now
        with self._lock:
            entry = self._entry(provider, t)
            deadline = max(float(entry["cooldown_until"]), t + max(0.0, seconds))
            entry["cooldown_until"] = deadline
            return deadline

    def cooldown_remaining(self, provider: str, now: float | None = None) -> int:
        t = time.time() if now is None else now
        with self._lock:
            entry = self._state.get(provider)
            if not entry:
                return 0
            return max(0, int(float(entry["cooldown_until"]) - t))


class DbMarketLimiter:
    """SQLAlchemy-backed limiter shared across workers sharing one database."""

    def __init__(
        self,
        session_factory,
        *,
        max_per_window: int = 8,
        window_seconds: float = 300.0,
        min_refresh_interval: float = 330.0,
    ) -> None:
        self._session_factory = session_factory
        self._max_per_window = max_per_window
        self._window_seconds = window_seconds
        self._min_refresh_interval = min_refresh_interval
        self._lock = threading.Lock()
        self._cached_cooldowns: dict[str, float] = {}

    def _ensure_row(self, session, provider: str, now: float) -> None:
        exists = session.execute(
            select(market_provider_limiter.c.provider).where(
                market_provider_limiter.c.provider == provider
            )
        ).first()
        if exists is not None:
            return
        try:
            session.execute(
                market_provider_limiter.insert().values(
                    provider=provider,
                    window_start=now,
                    window_used=0,
                    cooldown_until=0.0,
                    next_refresh_at=0.0,
                )
            )
            session.commit()
        except IntegrityError:
            session.rollback()

    def reserve(self, provider: str, now: float | None = None) -> ReservationResult:
        t = time.time() if now is None else now
        try:
            with self._session_factory() as session:
                self._ensure_row(session, provider, t)
                row = session.execute(
                    select(market_provider_limiter).where(
                        market_provider_limiter.c.provider == provider
                    )
                ).mappings().one()

                cooldown_until = float(row["cooldown_until"])
                with self._lock:
                    self._cached_cooldowns[provider] = max(
                        self._cached_cooldowns.get(provider, 0.0), cooldown_until
                    )
                if t < cooldown_until:
                    return ReservationResult(
                        allowed=False,
                        retry_after=max(1, int(cooldown_until - t)),
                        reason="cooldown",
                    )

                window_start = float(row["window_start"])
                window_used = int(row["window_used"])
                if t - window_start >= self._window_seconds:
                    window_start = t
                    window_used = 0

                if window_used >= self._max_per_window:
                    wait = max(1, int(window_start + self._window_seconds - t))
                    return ReservationResult(allowed=False, retry_after=wait, reason="quota")

                next_refresh_at = float(row["next_refresh_at"])
                if t < next_refresh_at:
                    return ReservationResult(
                        allowed=False,
                        retry_after=max(1, int(next_refresh_at - t)),
                        reason="pacing",
                    )

                session.execute(
                    update(market_provider_limiter)
                    .where(market_provider_limiter.c.provider == provider)
                    .values(
                        window_start=window_start,
                        window_used=window_used + 1,
                        next_refresh_at=t + self._min_refresh_interval,
                    )
                )
                session.commit()
                return ReservationResult(allowed=True)
        except SQLAlchemyError as exc:
            raise MarketLimiterUnavailable("Market limiter storage unavailable.") from exc

    def start_cooldown(self, provider: str, seconds: float, now: float | None = None) -> float:
        t = time.time() if now is None else now
        try:
            with self._session_factory() as session:
                self._ensure_row(session, provider, t)
                row = session.execute(
                    select(market_provider_limiter.c.cooldown_until).where(
                        market_provider_limiter.c.provider == provider
                    )
                ).one()
                current = float(row[0])
                deadline = max(current, t + max(0.0, seconds))
                session.execute(
                    update(market_provider_limiter)
                    .where(market_provider_limiter.c.provider == provider)
                    .values(cooldown_until=deadline)
                )
                session.commit()
                with self._lock:
                    self._cached_cooldowns[provider] = deadline
                return deadline
        except SQLAlchemyError as exc:
            raise MarketLimiterUnavailable("Market limiter storage unavailable.") from exc

    def cooldown_remaining(self, provider: str, now: float | None = None) -> int:
        t = time.time() if now is None else now
        with self._lock:
            deadline = self._cached_cooldowns.get(provider, 0.0)
        return max(0, int(deadline - t))
