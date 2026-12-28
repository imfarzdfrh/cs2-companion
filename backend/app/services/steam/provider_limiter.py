"""Provider-wide upstream protections for the Steam inventory reader.

One limiter owns every protection that must hold across accounts: the daily
request budget, the 429 cooldown and the pacing between fetches.

Reservation is atomic and happens *before* any byte is sent: ``reserve``
checks the cooldown and spends one unit of daily budget in a single
synchronous step (or one database transaction), so simultaneous callers
cannot all pass a check that only later gets counted. Every outbound
attempt — success, timeout or transport failure — is therefore counted
exactly once, at send time.

Two implementations share the interface:

- ``InMemoryProviderLimiter`` — process-local, driven by the injected
  clock. Used in tests and when no shared store is configured.
- ``DbProviderLimiter`` — the same state in the application database, so
  multiple backend workers/replicas sharing one database also share one
  budget, one cooldown and one pacing schedule. Timestamps are wall-clock
  epoch seconds (a monotonic clock is meaningless across processes).

A deployment whose replicas use *different* databases still cannot share
these protections; that shape stays prohibited while the provider is on
(see docs/PHASE02_INVENTORY.md, deployment section).

Failure semantics (Phase 02.2): the ``inventory_provider_limiter`` table
is owned by Alembic migration 0007 — this module never issues DDL. If the
database is unreachable or the table is missing, database operations
raise ``LimiterUnavailableError`` and the client fails closed
(``steam_unavailable``) instead of sending unbudgeted requests. The
synchronous API must be called off the event loop when backed by the
database (the client dispatches via ``asyncio.to_thread``); under
contention the busy timeout applies inside that worker thread, never on
the loop.
"""

import functools
import logging
import threading
from datetime import datetime, timedelta

from sqlalchemy import Float, Integer, MetaData, String, Table, Column, create_engine, insert, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

logger = logging.getLogger("cs2.steam.inventory")


class LimiterUnavailableError(RuntimeError):
    """The shared limiter store cannot be reached. Fail closed."""


def _fail_closed(fn):
    """Translate database errors into LimiterUnavailableError."""

    @functools.wraps(fn)
    def wrapper(self, *args, **kwargs):
        try:
            return fn(self, *args, **kwargs)
        except LimiterUnavailableError:
            raise
        except SQLAlchemyError as exc:
            logger.error("inventory provider limiter database unavailable: %s", exc)
            raise LimiterUnavailableError("provider limiter store unavailable") from exc

    return wrapper

# The limit is per server IP and asking again extends the block, so a 429
# pauses every inventory request, longer each time it repeats.
RATE_LIMIT_COOLDOWN = 120.0
RATE_LIMIT_COOLDOWN_CAP = 1800.0
RATE_LIMIT_MAX_STRIKES = 4


def cooldown_delay(strikes_before, requested):
    """Cooldown seconds for a 429.

    Exponential backoff (120s doubling, capped), raised — never lowered —
    to a valid provider-requested Retry-After. Shortening a requested
    deadline would send the next request into a still-active block.
    """
    backoff = RATE_LIMIT_COOLDOWN * 2**strikes_before
    return max(min(backoff, RATE_LIMIT_COOLDOWN_CAP), requested or 0.0)


def _seconds_to_midnight(moment):
    midnight = (moment + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return (midnight - moment).total_seconds()


def _max_expr(column, value):
    """SQL MAX(column, value) that works on SQLite and PostgreSQL alike."""
    from sqlalchemy import case, literal

    return case((column > value, column), else_=literal(value))


def _next_strikes(column):
    from sqlalchemy import case, literal

    return case(
        (column + 1 < RATE_LIMIT_MAX_STRIKES, column + 1), else_=literal(RATE_LIMIT_MAX_STRIKES)
    )


def _denied_for_budget(moment, budget):
    return False, "daily_budget_exhausted", _seconds_to_midnight(moment)


class InMemoryProviderLimiter:
    """Process-local limiter driven by the caller's (fakeable) clock."""

    def __init__(self, clock, date_fn):
        self._now = clock
        self._date_fn = date_fn
        self._cooldown_until = 0.0
        self._strikes = 0
        self._budget_day = None
        self._budget_used = 0
        self._next_pace_at = None
        self._lock = threading.RLock()

    def cooldown_remaining(self, _mono=None, _moment=None):
        return max(0.0, self._cooldown_until - self._now())

    def requests_today(self, moment=None):
        moment = moment or self._date_fn()
        return self._budget_used if self._budget_day == moment.date() else 0

    def _roll_day(self, moment):
        if self._budget_day != moment.date():
            self._budget_day = moment.date()
            self._budget_used = 0

    def reserve(self, _mono, moment, budget):
        """Atomically re-check cooldown and spend one budget unit."""
        with self._lock:
            remaining = self.cooldown_remaining()
            if remaining > 0:
                return False, "steam_rate_limited", remaining
            self._roll_day(moment)
            if self._budget_used >= budget:
                return _denied_for_budget(moment, budget)
            self._budget_used += 1
            return True, None, 0.0

    def start_cooldown(self, _mono, _moment, requested):
        with self._lock:
            delay = cooldown_delay(self._strikes, requested)
            self._strikes = min(self._strikes + 1, RATE_LIMIT_MAX_STRIKES)
            self._cooldown_until = max(self._cooldown_until, self._now() + delay)
            return delay

    def note_success(self):
        with self._lock:
            self._strikes = 0

    def pace_slot(self, _mono, _moment, interval):
        """Reserve the next fetch start; returns seconds to wait for it."""
        if interval <= 0:
            return 0.0
        with self._lock:
            now = self._now()
            start = now if self._next_pace_at is None else max(now, self._next_pace_at)
            self._next_pace_at = start + interval
            return start - now


_PROVIDER_TABLE = Table(
    "inventory_provider_limiter",
    MetaData(),
    Column("id", Integer, primary_key=True),
    Column("day", String(10), nullable=False, default=""),
    Column("used", Integer, nullable=False, default=0),
    Column("cooldown_until", Float, nullable=False, default=0.0),
    Column("strikes", Integer, nullable=False, default=0),
    Column("next_pace_at", Float, nullable=False, default=0.0),
)


class DbProviderLimiter:
    """The same protections persisted in the application database.

    Reservations run in a single transaction with a row lock (PostgreSQL;
    SQLite serializes writers), so workers and replicas sharing this
    database cannot overspend the budget between them.
    """

    def __init__(self, database_url, date_fn=None):
        self._url = database_url
        self._date_fn = date_fn or (lambda: datetime.now().astimezone())
        self._engine = None
        self._lock = threading.Lock()
        # Last cooldown deadline this process has observed, epoch seconds.
        # The synchronous cooldown_remaining() serves only this cache (it
        # must never block on the database); reserve() is the authoritative
        # check and refreshes the cache on every attempt.
        self._cache_until = 0.0

    def _db(self):
        if self._engine is None:
            with self._lock:
                if self._engine is None:
                    kwargs = {"pool_pre_ping": True}
                    if self._url.startswith("sqlite"):
                        # Busy timeout: writers serialize on the row lock;
                        # reservations are single guarded UPDATEs (below).
                        kwargs["connect_args"] = {"timeout": 30}
                    # No DDL here: migration 0007 owns the table. A missing
                    # table surfaces as LimiterUnavailableError (fail closed).
                    self._engine = create_engine(self._url, **kwargs)
        return self._engine

    @_fail_closed
    def _ensure_row(self):
        try:
            with self._db().begin() as conn:
                conn.execute(
                    insert(_PROVIDER_TABLE).values(
                        id=1, day="", used=0, cooldown_until=0.0, strikes=0, next_pace_at=0.0
                    )
                )
        except IntegrityError:
            pass  # another process created the row first

    def _row(self, conn):
        statement = select(_PROVIDER_TABLE).where(_PROVIDER_TABLE.c.id == 1)
        if conn.dialect.name == "postgresql":
            statement = statement.with_for_update()
        return conn.execute(statement).mappings().one()

    def _update(self, conn, row_id=1, **values):
        conn.execute(
            _PROVIDER_TABLE.update().where(_PROVIDER_TABLE.c.id == row_id).values(**values)
        )

    def cooldown_remaining(self, _mono=None, moment=None):
        """Advisory remaining cooldown from the local cache (never blocks).

        Authoritative enforcement happens in reserve(); this only feeds
        early-exit checks and user-facing retry hints, so serving the
        last observed deadline is safe: every send re-checks the database
        through reserve() regardless of what the cache says.
        """
        moment = moment or self._date_fn()
        return max(0.0, self._cache_until - moment.timestamp())

    @_fail_closed
    def requests_today(self, moment=None):
        moment = moment or self._date_fn()
        self._ensure_row()
        with self._db().begin() as conn:
            row = self._row(conn)
            return row["used"] if row["day"] == moment.date().isoformat() else 0

    @_fail_closed
    def reserve(self, _mono, moment, budget):
        """Spend one budget unit with a single guarded UPDATE.

        The day roll and the increment are each one atomic statement, so
        peers sharing this database serialize on the row instead of
        racing a read-modify-write: exactly ``budget`` reservations win.
        """
        today = moment.date().isoformat()
        epoch = moment.timestamp()
        self._ensure_row()
        table = _PROVIDER_TABLE
        with self._db().begin() as conn:
            conn.execute(
                table.update()
                .where(table.c.id == 1, table.c.day != today)
                .values(day=today, used=0)
            )
            result = conn.execute(
                table.update()
                .where(
                    table.c.id == 1,
                    table.c.day == today,
                    table.c.used < budget,
                    table.c.cooldown_until <= epoch,
                )
                .values(used=table.c.used + 1)
            )
            if result.rowcount == 1:
                self._cache_until = epoch  # cooldown had expired by the WHERE clause
                return True, None, 0.0
            row = self._row(conn)
            self._cache_until = row["cooldown_until"]
            if row["cooldown_until"] > epoch:
                return False, "steam_rate_limited", row["cooldown_until"] - epoch
            return _denied_for_budget(moment, budget)

    @_fail_closed
    def start_cooldown(self, _mono, moment, requested):
        epoch = moment.timestamp()
        self._ensure_row()
        table = _PROVIDER_TABLE
        with self._db().begin() as conn:
            row = self._row(conn)
            delay = cooldown_delay(row["strikes"], requested)
            until = epoch + delay
            conn.execute(
                table.update()
                .where(table.c.id == 1)
                .values(
                    cooldown_until=_max_expr(table.c.cooldown_until, until),
                    strikes=_next_strikes(table.c.strikes),
                )
            )
            self._cache_until = max(self._cache_until, until)
            return delay

    @_fail_closed
    def note_success(self):
        self._ensure_row()
        with self._db().begin() as conn:
            row = self._row(conn)
            if row["strikes"]:
                self._update(conn, strikes=0)

    @_fail_closed
    def pace_slot(self, _mono, moment, interval):
        if interval <= 0:
            return 0.0
        epoch = moment.timestamp()
        self._ensure_row()
        table = _PROVIDER_TABLE
        with self._db().begin() as conn:
            start_expr = _max_expr(table.c.next_pace_at, epoch)
            next_pace_at = conn.execute(
                table.update()
                .where(table.c.id == 1)
                .values(next_pace_at=start_expr + interval)
                .returning(table.c.next_pace_at)
            ).scalar_one()
            return (next_pace_at - interval) - epoch
