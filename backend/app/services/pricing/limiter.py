"""Persistent provider limiter, cooldown and per-dataset pacing manager.

Documented Skinport limits this module enforces (docs.skinport.com):

- ``/v1/items`` and ``/v1/sales/history`` share **8 requests per 5 minutes**
  (plus 1000/hour) across *all* clients of the same credential (or IPv4 /24
  block without a key). Retrying while blocked extends the block, so the
  cooldown below is monotonic and never shortened.
- Because the quota is provider-wide, every dataset, currency and replica must
  draw from one counter. That single counter is the source of truth; refresh
  pacing is tracked *per dataset* so a catalog refresh cannot starve sales
  history (Phase 03.1.1 defect: one global ``next_refresh_at`` made the second
  dataset unrefreshable for a full interval).

Design (Phase 03.1.1):

- :meth:`DbMarketLimiter.reserve` spends a quota unit with **one guarded
  UPDATE** (``WHERE window_used < budget AND cooldown_until <= now``) instead
  of SELECT-then-UPDATE, so simultaneous callers cannot all pass a check that
  is only counted afterwards. PostgreSQL serialises on the row lock; SQLite
  serialises writers. The reproduced defect allowed 16 reservations from a
  budget of 3.
- Pacing is claimed with a second guarded UPDATE in the same transaction.
  A denied pacing claim rolls the transaction back, returning the quota unit
  — a refused refresh must never burn provider budget.
- :meth:`DbMarketLimiter.start_cooldown` is a single statement that computes
  ``max(existing_deadline, now + backoff)`` in SQL, so a concurrent caller can
  never overwrite a longer deadline with a shorter one (the reproduced defect
  shortened a 3600 s cooldown to 10 s).
- Cooldown backoff escalates per 429 (330 s doubling, capped at 3600 s) and is
  always raised to a provider ``Retry-After``, never lowered to it.
- **Lost cooldowns are remembered locally (Phase 03.1.2).** A 429 whose
  cooldown write fails used to leave nothing behind: the first request after
  the store recovered went straight back into the active provider block. The
  local deadline is now recorded *before* the database write and consulted
  before every reservation, so a failed persist still blocks upstream for the
  full backoff. This is a safety net, not a replacement for the shared state.
- **Cross-process cooldowns are read authoritatively before sending.** The
  process-local cache is advisory only; :meth:`cooldown_remaining` can refresh
  it from the store (``refresh=True``), which the service does immediately
  before the upstream call, so a cooldown recorded by another replica after
  our reservation still stops the request.
- Fail closed: every database error becomes :class:`MarketLimiterUnavailable`
  and the caller must not send the request. This module never issues DDL; the
  tables are owned by Alembic migration ``0008``. The synchronous API must be
  called off the event loop (the service dispatches via ``asyncio.to_thread``).
"""

import functools
import logging
import math
import threading
import time
from dataclasses import dataclass

from sqlalchemy import (
    Column,
    Float,
    Integer,
    MetaData,
    String,
    Table,
    case,
    create_engine,
    literal,
    select,
    update,
)
from sqlalchemy.exc import SQLAlchemyError

logger = logging.getLogger("cs2.pricing")

# Documented provider ceilings. Configuration can lower these, never raise them.
DOCUMENTED_MAX_REQUESTS_PER_WINDOW = 8
DOCUMENTED_WINDOW_SECONDS = 300.0
DOCUMENTED_HOURLY_REQUESTS = 1000

# Cooldown policy: 330 s > the 5-minute fixed window, doubling per repeated
# 429, capped at one hour.
MIN_COOLDOWN_SECONDS = 330.0
MAX_COOLDOWN_SECONDS = 3600.0
MAX_STRIKES = 4

DATASETS = ("catalog", "sales")


class MarketLimiterUnavailable(RuntimeError):
    """The shared limiter store cannot be consulted. Fail closed."""


class _PacingDenied(Exception):
    """Internal: the dataset's pacing window is still closed."""


@dataclass(frozen=True)
class Reservation:
    allowed: bool
    reason: str | None = None
    retry_after: int = 0


def _fail_closed(fn):
    @functools.wraps(fn)
    def wrapper(self, *args, **kwargs):
        try:
            return fn(self, *args, **kwargs)
        except MarketLimiterUnavailable:
            raise
        except SQLAlchemyError as exc:
            logger.error("market provider limiter store unavailable: %s", exc)
            raise MarketLimiterUnavailable("market limiter store unavailable") from exc

    return wrapper


def effective_limits(max_per_window: int, window_seconds: float) -> tuple[int, float]:
    """Clamp configured limits so they can never weaken the documented ones."""
    budget = max(1, min(int(max_per_window), DOCUMENTED_MAX_REQUESTS_PER_WINDOW))
    window = max(float(window_seconds), DOCUMENTED_WINDOW_SECONDS)
    return budget, window


def cooldown_delay(strikes: int, requested: float | None) -> float:
    """Seconds to cool down: escalating backoff raised to ``Retry-After``."""
    requested = max(0.0, float(requested or 0.0))
    escalated = min(MIN_COOLDOWN_SECONDS * 2 ** max(0, int(strikes)), MAX_COOLDOWN_SECONDS)
    return max(escalated, requested)


def next_strikes(strikes: int) -> int:
    return min(max(0, int(strikes)) + 1, MAX_STRIKES)


def _retry_after(target: float, now: float) -> int:
    return max(1, int(math.ceil(target - now)))


_metadata = MetaData()

# Per-provider quota + cooldown. One row per provider, shared by every dataset,
# currency, worker and replica that uses the same database.
market_provider_limiter = Table(
    "market_provider_limiter",
    _metadata,
    Column("provider", String(length=32), primary_key=True),
    Column("window_start", Float(), nullable=False),
    Column("window_used", Integer(), nullable=False),
    Column("cooldown_until", Float(), nullable=False),
    Column("strikes", Integer(), nullable=False),
)

# Per-dataset refresh pacing. Separate rows keep catalog and sales history
# independent while the quota above stays global.
market_provider_pacing = Table(
    "market_provider_pacing",
    _metadata,
    Column("provider", String(length=32), primary_key=True),
    Column("dataset", String(length=16), primary_key=True),
    Column("next_refresh_at", Float(), nullable=False),
)


def _check_dataset(dataset: str) -> str:
    if dataset not in DATASETS:
        raise ValueError(f"unknown market dataset {dataset!r}")
    return dataset


class MemoryMarketLimiter:
    """Process-local limiter for tests and single-process usage.

    Semantics mirror :class:`DbMarketLimiter` exactly (including "a denied
    pacing claim returns the quota unit"), so tests can exercise the service
    without a database.
    """

    def __init__(
        self,
        provider: str = "skinport",
        *,
        max_per_window: int = DOCUMENTED_MAX_REQUESTS_PER_WINDOW,
        window_seconds: float = DOCUMENTED_WINDOW_SECONDS,
        catalog_refresh_seconds: float = MIN_COOLDOWN_SECONDS,
        sales_refresh_seconds: float = MIN_COOLDOWN_SECONDS,
    ) -> None:
        self._provider = provider
        self._budget, self._window = effective_limits(max_per_window, window_seconds)
        self._intervals = {
            "catalog": max(float(catalog_refresh_seconds), MIN_COOLDOWN_SECONDS),
            "sales": max(float(sales_refresh_seconds), MIN_COOLDOWN_SECONDS),
        }
        self._lock = threading.RLock()
        self._window_start: float | None = None
        self._used = 0
        self._cooldown_until = 0.0
        self._strikes = 0
        self._pacing = {dataset: 0.0 for dataset in DATASETS}

    def reserve(self, dataset: str, now: float | None = None) -> Reservation:
        dataset = _check_dataset(dataset)
        t = time.time() if now is None else float(now)
        with self._lock:
            if t < self._cooldown_until:
                return Reservation(False, "cooldown", _retry_after(self._cooldown_until, t))
            if self._window_start is None or t - self._window_start >= self._window:
                self._window_start = t
                self._used = 0
            if self._used >= self._budget:
                return Reservation(
                    False,
                    "quota",
                    _retry_after(self._window_start + self._window, t),
                )
            if t < self._pacing[dataset]:
                return Reservation(False, "pacing", _retry_after(self._pacing[dataset], t))
            self._used += 1
            self._pacing[dataset] = t + self._intervals[dataset]
            return Reservation(True)

    def start_cooldown(self, seconds: float | None = None, now: float | None = None) -> float:
        t = time.time() if now is None else float(now)
        with self._lock:
            delay = cooldown_delay(self._strikes, seconds)
            self._strikes = next_strikes(self._strikes)
            self._cooldown_until = max(self._cooldown_until, t + delay)
            return self._cooldown_until

    def cooldown_remaining(
        self, now: float | None = None, *, refresh: bool = False
    ) -> int:
        """Remaining cooldown. ``refresh`` is accepted for interface parity;
        this limiter has no other process to read from."""
        t = time.time() if now is None else float(now)
        with self._lock:
            return max(0, int(math.ceil(self._cooldown_until - t)))

    def note_success(self) -> None:
        """Clear the 429 escalation counter after an accepted request."""
        with self._lock:
            self._strikes = 0

    def snapshot(self, now: float | None = None) -> dict:
        """Diagnostics for capabilities/health reporting (never raises)."""
        t = time.time() if now is None else float(now)
        with self._lock:
            return {
                "budget": self._budget,
                "windowSeconds": self._window,
                "used": self._used,
                "cooldownRemaining": max(0, int(math.ceil(self._cooldown_until - t))),
                "pacing": {key: max(0.0, value - t) for key, value in self._pacing.items()},
            }


class DbMarketLimiter:
    """Limiter shared by every worker/replica that uses one database."""

    def __init__(self, database_url: str, provider: str = "skinport", *,
                 max_per_window: int = DOCUMENTED_MAX_REQUESTS_PER_WINDOW,
                 window_seconds: float = DOCUMENTED_WINDOW_SECONDS,
                 catalog_refresh_seconds: float = MIN_COOLDOWN_SECONDS,
                 sales_refresh_seconds: float = MIN_COOLDOWN_SECONDS) -> None:
        self._url = database_url
        self._provider = provider
        self._budget, self._window = effective_limits(max_per_window, window_seconds)
        self._intervals = {
            "catalog": max(float(catalog_refresh_seconds), MIN_COOLDOWN_SECONDS),
            "sales": max(float(sales_refresh_seconds), MIN_COOLDOWN_SECONDS),
        }
        self._engine = None
        self._lock = threading.Lock()
        # Advisory cache of the last observed cooldown deadline. Only used by
        # the non-blocking cooldown_remaining(); reserve() always re-checks
        # the database before a request is allowed.
        self._cache_until = 0.0
        # Local safety net. Set before any cooldown write is attempted, so a
        # failed persist still blocks this process for the full backoff
        # (Phase 03.1.2 finding: the lost cooldown permitted an immediate
        # retry once the store recovered).
        self._local_cooldown_until = 0.0
        self._local_strikes = 0

    # -- infrastructure ---------------------------------------------------
    def _db(self):
        if self._engine is None:
            with self._lock:
                if self._engine is None:
                    kwargs = {"pool_pre_ping": True}
                    if self._url.startswith("sqlite"):
                        # Writers serialise on the row; waiting out contention
                        # happens in this (worker-thread) call, never on the
                        # event loop.
                        kwargs["connect_args"] = {"timeout": 30}
                    # No DDL: migration 0008 owns both tables. A missing table
                    # surfaces as MarketLimiterUnavailable (fail closed).
                    self._engine = create_engine(self._url, **kwargs)
        return self._engine

    def dispose(self) -> None:
        with self._lock:
            if self._engine is not None:
                self._engine.dispose()
                self._engine = None

    def _insert_ignore(self, conn, table, values):
        if conn.dialect.name == "postgresql":
            from sqlalchemy.dialects.postgresql import insert as dialect_insert
        elif conn.dialect.name == "sqlite":
            from sqlalchemy.dialects.sqlite import insert as dialect_insert
        else:  # pragma: no cover - only sqlite/postgresql are supported
            dialect_insert = None
        if dialect_insert is None:
            existing = conn.execute(
                select(table).where(
                    *[table.c[name] == values[name] for name in table.primary_key.columns.keys()]
                )
            ).first()
            if existing is None:
                conn.execute(table.insert().values(**values))
            return
        conn.execute(dialect_insert(table).values(**values).on_conflict_do_nothing())

    @_fail_closed
    def _ensure_rows(self) -> None:
        with self._db().begin() as conn:
            self._insert_ignore(
                conn,
                market_provider_limiter,
                {
                    "provider": self._provider,
                    "window_start": 0.0,
                    "window_used": 0,
                    "cooldown_until": 0.0,
                    "strikes": 0,
                },
            )
            for dataset in DATASETS:
                self._insert_ignore(
                    conn,
                    market_provider_pacing,
                    {"provider": self._provider, "dataset": dataset, "next_refresh_at": 0.0},
                )

    # -- API --------------------------------------------------------------
    @_fail_closed
    def reserve(self, dataset: str, now: float | None = None) -> Reservation:
        """Atomically claim one upstream request (quota + cooldown + pacing)."""
        dataset = _check_dataset(dataset)
        t = time.time() if now is None else float(now)
        with self._lock:
            local_until = self._local_cooldown_until
        if t < local_until:
            # A cooldown this process recorded but may not have persisted.
            return Reservation(False, "cooldown", _retry_after(local_until, t))
        interval = self._intervals[dataset]
        limiter_table = market_provider_limiter
        pacing_table = market_provider_pacing
        self._ensure_rows()
        try:
            with self._db().begin() as conn:
                # 1. Roll the fixed window in one statement (no read-modify-write).
                conn.execute(
                    update(limiter_table)
                    .where(
                        limiter_table.c.provider == self._provider,
                        limiter_table.c.window_start <= t - self._window,
                    )
                    .values(window_start=t, window_used=0)
                )
                # 2. Spend a unit only if budget remains and no cooldown is active.
                spent = conn.execute(
                    update(limiter_table)
                    .where(
                        limiter_table.c.provider == self._provider,
                        limiter_table.c.window_used < self._budget,
                        limiter_table.c.cooldown_until <= t,
                    )
                    .values(window_used=limiter_table.c.window_used + 1)
                )
                if spent.rowcount == 1:
                    # 3. Claim this dataset's pacing slot. Row lock order is
                    #    always limiter → pacing, so replicas cannot deadlock.
                    claimed = conn.execute(
                        update(pacing_table)
                        .where(
                            pacing_table.c.provider == self._provider,
                            pacing_table.c.dataset == dataset,
                            pacing_table.c.next_refresh_at <= t,
                        )
                        .values(next_refresh_at=t + interval)
                    )
                    if claimed.rowcount == 1:
                        if self._cache_until > t:
                            self._cache_until = t  # the guard proved it expired
                        return Reservation(True)
                    raise _PacingDenied()
                row = conn.execute(
                    select(limiter_table).where(limiter_table.c.provider == self._provider)
                ).mappings().one()
                self._cache_until = max(self._cache_until, float(row["cooldown_until"]))
                with self._lock:
                    self._local_cooldown_until = max(
                        self._local_cooldown_until, float(row["cooldown_until"])
                    )
                if float(row["cooldown_until"]) > t:
                    return Reservation(
                        False, "cooldown", _retry_after(float(row["cooldown_until"]), t)
                    )
                return Reservation(
                    False,
                    "quota",
                    _retry_after(float(row["window_start"]) + self._window, t),
                )
        except _PacingDenied:
            # The transaction rolled back, returning the quota unit.
            return Reservation(False, "pacing", _retry_after(self._pacing_target(dataset), t))

    @_fail_closed
    def _pacing_target(self, dataset: str) -> float:
        with self._db().connect() as conn:
            row = conn.execute(
                select(market_provider_pacing.c.next_refresh_at).where(
                    market_provider_pacing.c.provider == self._provider,
                    market_provider_pacing.c.dataset == dataset,
                )
            ).first()
        return float(row[0]) if row else 0.0

    @_fail_closed
    def start_cooldown(self, seconds: float | None = None, now: float | None = None) -> float:
        """Record a 429 cooldown without ever shortening an existing deadline."""
        t = time.time() if now is None else float(now)
        requested = max(0.0, float(seconds or 0.0))
        table = market_provider_limiter
        # Local guard first: if the store is unavailable, this process still
        # refuses to retry into the active provider block.
        with self._lock:
            delay = cooldown_delay(self._local_strikes, requested)
            self._local_strikes = next_strikes(self._local_strikes)
            self._local_cooldown_until = max(self._local_cooldown_until, t + delay)
        self._ensure_rows()
        backoff = case(
            (table.c.strikes >= MAX_STRIKES, literal(MAX_COOLDOWN_SECONDS)),
            (table.c.strikes == 3, literal(MIN_COOLDOWN_SECONDS * 2**3)),
            (table.c.strikes == 2, literal(MIN_COOLDOWN_SECONDS * 2**2)),
            (table.c.strikes == 1, literal(MIN_COOLDOWN_SECONDS * 2)),
            else_=literal(MIN_COOLDOWN_SECONDS),
        )
        raised = case(
            (table.c.cooldown_until > t + backoff, table.c.cooldown_until),
            else_=t + backoff,
        )
        final = case((raised > t + requested, raised), else_=t + requested)
        with self._db().begin() as conn:
            conn.execute(
                update(table)
                .where(table.c.provider == self._provider)
                .values(
                    cooldown_until=final,
                    strikes=case(
                        (
                            table.c.strikes < MAX_STRIKES,
                            table.c.strikes + 1,
                        ),
                        else_=literal(MAX_STRIKES),
                    ),
                )
            )
            deadline = float(
                conn.execute(
                    select(table.c.cooldown_until).where(table.c.provider == self._provider)
                ).scalar_one()
            )
        self._cache_until = max(self._cache_until, deadline)
        with self._lock:
            self._local_cooldown_until = max(self._local_cooldown_until, deadline)
        return deadline

    @_fail_closed
    def note_success(self) -> None:
        with self._lock:
            self._local_strikes = 0
        self._ensure_rows()
        with self._db().begin() as conn:
            conn.execute(
                update(market_provider_limiter)
                .where(
                    market_provider_limiter.c.provider == self._provider,
                    market_provider_limiter.c.strikes != 0,
                )
                .values(strikes=0)
            )

    @_fail_closed
    def _read_cooldown(self) -> float:
        """Authoritative cooldown read. Raises when the store is unavailable."""
        self._ensure_rows()
        with self._db().connect() as conn:
            row = conn.execute(
                select(market_provider_limiter.c.cooldown_until).where(
                    market_provider_limiter.c.provider == self._provider
                )
            ).first()
        return float(row[0]) if row else 0.0

    def cooldown_remaining(
        self, now: float | None = None, *, refresh: bool = False
    ) -> int:
        """Remaining cooldown.

        ``refresh=False`` answers from the process-local cache and never
        blocks (used for reporting). ``refresh=True`` re-reads the shared
        store, which is what the service does immediately before an upstream
        request so that a cooldown recorded by another replica is honoured.
        """
        t = time.time() if now is None else float(now)
        if refresh:
            try:
                deadline = self._read_cooldown()
            except MarketLimiterUnavailable:
                # Cannot prove we are clear of a cooldown: fail closed.
                raise
            with self._lock:
                self._local_cooldown_until = max(self._local_cooldown_until, deadline)
                self._cache_until = max(self._cache_until, deadline)
                deadline = max(self._local_cooldown_until, self._cache_until)
            return max(0, int(math.ceil(deadline - t)))
        with self._lock:
            deadline = max(self._cache_until, self._local_cooldown_until)
        return max(0, int(math.ceil(deadline - t)))
