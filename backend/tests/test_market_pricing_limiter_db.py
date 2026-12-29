"""Persistent market limiter: atomicity, cooldown monotonicity, fail-closed.

These tests reproduce and pin the Phase 03.1.1 findings against the *real*
SQLAlchemy implementation on SQLite (everywhere) and PostgreSQL (CI, see
test_market_pricing_limiter_pg.py):

* read-modify-write reservations allowed 16 requests through a budget of 3;
* a stale read let a 10 s cooldown overwrite a 3600 s deadline;
* one global pacing value meant a catalog refresh blocked sales history.

The tables are created by Alembic migration ``0008`` in production. Tests
create the same schema from the module's table definitions, which also proves
the two stay in sync (column names/types are asserted by the migration test).
"""

import asyncio
import sys
import tempfile
import threading
import time

import pytest
from sqlalchemy import create_engine, select, update

from app.core.config import settings
from app.services.pricing.errors import MarketError
from app.services.pricing.limiter import (
    MAX_STRIKES,
    MIN_COOLDOWN_SECONDS,
    DbMarketLimiter,
    MarketLimiterUnavailable,
    market_provider_limiter,
    market_provider_pacing,
)
from app.services.pricing.service import PricingService

NOW = 1_000_000.0


def sqlite_url(tmp_path=None):
    if tmp_path is not None:
        return f"sqlite:///{tmp_path / 'market-limiter.db'}"
    return f"sqlite:///{tempfile.mktemp(suffix='.db')}"


def create_schema(url):
    engine = create_engine(url, connect_args={"timeout": 30})
    market_provider_limiter.create(engine)
    market_provider_pacing.create(engine)
    return engine


def set_state(url, *, used=None, window_start=None, cooldown=None, pacing=None, strikes=None):
    engine = create_engine(url, connect_args={"timeout": 30})
    with engine.begin() as conn:
        values = {}
        if used is not None:
            values["window_used"] = used
        if window_start is not None:
            values["window_start"] = window_start
        if cooldown is not None:
            values["cooldown_until"] = cooldown
        if strikes is not None:
            values["strikes"] = strikes
        if values:
            conn.execute(
                update(market_provider_limiter)
                .where(market_provider_limiter.c.provider == "skinport")
                .values(**values)
            )
        if pacing is not None:
            conn.execute(
                update(market_provider_pacing)
                .where(market_provider_pacing.c.provider == "skinport")
                .values(next_refresh_at=pacing)
            )
    engine.dispose()


def read_state(url):
    engine = create_engine(url)
    with engine.connect() as conn:
        row = conn.execute(
            select(market_provider_limiter).where(
                market_provider_limiter.c.provider == "skinport"
            )
        ).mappings().one_or_none()
        pacing = {
            r["dataset"]: r["next_refresh_at"]
            for r in conn.execute(
                select(market_provider_pacing).where(
                    market_provider_pacing.c.provider == "skinport"
                )
            ).mappings()
        }
    engine.dispose()
    return (dict(row) if row else None), pacing


def thread_batch(fn, count=8):
    barrier = threading.Barrier(count)
    results = []
    lock = threading.Lock()

    def worker():
        barrier.wait()
        try:
            outcome = fn()
        except Exception as exc:  # surfaced to the test, never swallowed
            outcome = exc
        with lock:
            results.append(outcome)

    threads = [threading.Thread(target=worker) for _ in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return results


class TestReservationAtomicity:
    def test_rows_are_bootstrapped_without_ddl(self, tmp_path):
        url = sqlite_url(tmp_path)
        engine = create_schema(url)
        engine.dispose()
        limiter = DbMarketLimiter(url)
        assert limiter.reserve("catalog", now=NOW).allowed is True
        row, pacing = read_state(url)
        assert row is not None and row["window_used"] == 1
        assert set(pacing) == {"catalog", "sales"}
        limiter.dispose()

    def test_concurrent_reservations_cannot_overspend_the_budget(self, tmp_path):
        """Regression: budget 3, 16 simultaneous callers — all 16 were allowed."""
        url = sqlite_url(tmp_path)
        engine = create_schema(url)
        engine.dispose()
        budget = 3
        limiter = DbMarketLimiter(url, max_per_window=budget)

        results = thread_batch(lambda: limiter.reserve("catalog", now=NOW), count=16)
        allowed = [r for r in results if getattr(r, "allowed", False)]
        errors = [r for r in results if isinstance(r, Exception)]

        row, _ = read_state(url)
        assert errors == []
        assert len(allowed) <= budget
        assert row["window_used"] == len(allowed)
        limiter.dispose()

    def test_exactly_one_caller_wins_the_last_quota_unit(self, tmp_path):
        """Regression: SELECT-then-UPDATE let every caller pass the last check."""
        url = sqlite_url(tmp_path)
        engine = create_schema(url)
        engine.dispose()
        limiter = DbMarketLimiter(url, max_per_window=8)
        limiter.reserve("catalog", now=NOW)  # bootstrap rows
        set_state(url, used=7, window_start=NOW, cooldown=0.0, pacing=0.0)

        results = thread_batch(lambda: limiter.reserve("catalog", now=NOW), count=12)
        allowed = [r for r in results if getattr(r, "allowed", False)]
        row, _ = read_state(url)
        assert len(allowed) == 1
        assert row["window_used"] == 8
        assert {r.reason for r in results if not getattr(r, "allowed", False)} == {"quota"}
        limiter.dispose()

    def test_exhausted_budget_is_reported_as_quota(self, tmp_path):
        url = sqlite_url(tmp_path)
        engine = create_schema(url)
        engine.dispose()
        limiter = DbMarketLimiter(url, max_per_window=2)
        limiter.reserve("catalog", now=NOW)
        set_state(url, used=2, window_start=NOW, cooldown=0.0, pacing=0.0)

        denied = limiter.reserve("sales", now=NOW + 1)
        assert denied.allowed is False and denied.reason == "quota"
        assert denied.retry_after > 0
        row, _ = read_state(url)
        assert row["window_used"] == 2
        limiter.dispose()

    def test_window_rolls_after_the_documented_interval(self, tmp_path):
        url = sqlite_url(tmp_path)
        engine = create_schema(url)
        engine.dispose()
        limiter = DbMarketLimiter(url, max_per_window=1)
        assert limiter.reserve("catalog", now=NOW).allowed
        assert limiter.reserve("sales", now=NOW + 1).reason == "quota"
        # The 5-minute window has rolled and the 330 s pacing slot expired.
        assert limiter.reserve("catalog", now=NOW + 331).allowed
        limiter.dispose()


class TestCooldown:
    def test_cooldown_never_shortens_under_concurrency(self, tmp_path):
        """Regression: a stale read shortened a 3600 s cooldown to 10 s."""
        url = sqlite_url(tmp_path)
        engine = create_schema(url)
        engine.dispose()
        limiter = DbMarketLimiter(url)
        limiter.reserve("catalog", now=NOW)  # bootstrap

        def short():
            return limiter.start_cooldown(10.0, now=NOW + 0.001)

        def long():
            return limiter.start_cooldown(3600.0, now=NOW + 0.001)

        long_first = [long()] + thread_batch(short, count=8)
        row, _ = read_state(url)
        assert row["cooldown_until"] >= NOW + 3600
        assert max(long_first) == row["cooldown_until"]
        limiter.dispose()

    def test_retry_after_raises_a_deadline_never_lowers_it(self, tmp_path):
        url = sqlite_url(tmp_path)
        engine = create_schema(url)
        engine.dispose()
        limiter = DbMarketLimiter(url)
        limiter.reserve("catalog", now=NOW)

        limiter.start_cooldown(10.0, now=NOW)
        second = limiter.start_cooldown(4000.0, now=NOW + 1)
        third = limiter.start_cooldown(1.0, now=NOW + 2)
        assert second >= NOW + 4000
        assert third >= second
        limiter.dispose()

    def test_escalation_doubles_and_caps(self, tmp_path):
        url = sqlite_url(tmp_path)
        engine = create_schema(url)
        engine.dispose()
        limiter = DbMarketLimiter(url)
        limiter.reserve("catalog", now=NOW)

        deadlines = [limiter.start_cooldown(0.5, now=NOW + index) for index in range(6)]
        assert deadlines[0] == pytest.approx(NOW + MIN_COOLDOWN_SECONDS, abs=2)
        assert deadlines[1] == pytest.approx(NOW + MIN_COOLDOWN_SECONDS * 2, abs=2)
        assert deadlines[-1] <= NOW + 3600 + 10
        row, _ = read_state(url)
        assert row["strikes"] == MAX_STRIKES
        limiter.dispose()

    def test_reservations_are_denied_while_cooling(self, tmp_path):
        url = sqlite_url(tmp_path)
        engine = create_schema(url)
        engine.dispose()
        limiter = DbMarketLimiter(url)
        limiter.reserve("catalog", now=NOW)
        limiter.start_cooldown(600.0, now=NOW)
        denied = limiter.reserve("sales", now=NOW + 1)
        assert denied.allowed is False and denied.reason == "cooldown"
        assert 500 < denied.retry_after <= 600
        limiter.dispose()

    def test_note_success_clears_escalation(self, tmp_path):
        url = sqlite_url(tmp_path)
        engine = create_schema(url)
        engine.dispose()
        limiter = DbMarketLimiter(url)
        limiter.reserve("catalog", now=NOW)
        limiter.start_cooldown(10.0, now=NOW)
        limiter.note_success()
        row, _ = read_state(url)
        assert row["strikes"] == 0
        limiter.dispose()


class TestPacing:
    def test_datasets_pace_independently(self, tmp_path):
        """Regression: one global next_refresh_at blocked the other dataset."""
        url = sqlite_url(tmp_path)
        engine = create_schema(url)
        engine.dispose()
        limiter = DbMarketLimiter(
            url, catalog_refresh_seconds=330.0, sales_refresh_seconds=330.0
        )
        assert limiter.reserve("catalog", now=NOW).allowed
        assert limiter.reserve("sales", now=NOW).allowed

        catalog_again = limiter.reserve("catalog", now=NOW + 1)
        assert catalog_again.allowed is False and catalog_again.reason == "pacing"
        assert catalog_again.retry_after == pytest.approx(329, abs=2)
        # ...while sales history waits on its own slot.
        assert limiter.reserve("sales", now=NOW + 400).allowed
        limiter.dispose()

    def test_denied_pacing_returns_the_quota_unit(self, tmp_path):
        url = sqlite_url(tmp_path)
        engine = create_schema(url)
        engine.dispose()
        limiter = DbMarketLimiter(url, max_per_window=8)
        assert limiter.reserve("catalog", now=NOW).allowed
        row_before, _ = read_state(url)
        denied = limiter.reserve("catalog", now=NOW + 1)
        row_after, _ = read_state(url)
        assert denied.reason == "pacing"
        assert row_after["window_used"] == row_before["window_used"] == 1
        limiter.dispose()


class TestFailClosed:
    def test_missing_tables_fail_closed_without_creating_them(self, tmp_path):
        url = sqlite_url(tmp_path)
        limiter = DbMarketLimiter(url)
        with pytest.raises(MarketLimiterUnavailable):
            limiter.reserve("catalog", now=NOW)
        with pytest.raises(MarketLimiterUnavailable):
            limiter.start_cooldown(10.0, now=NOW)
        # No runtime DDL: the tables are still missing.
        engine = create_engine(url)
        from sqlalchemy import inspect

        assert inspect(engine).get_table_names() == []
        engine.dispose()
        limiter.dispose()

    def test_recovers_once_the_schema_exists(self, tmp_path):
        url = sqlite_url(tmp_path)
        limiter = DbMarketLimiter(url)
        with pytest.raises(MarketLimiterUnavailable):
            limiter.reserve("catalog", now=NOW)
        engine = create_schema(url)
        engine.dispose()
        assert limiter.reserve("catalog", now=NOW).allowed is True
        limiter.dispose()

    def test_unknown_dataset_is_rejected_before_touching_the_database(self, tmp_path):
        url = sqlite_url(tmp_path)
        limiter = DbMarketLimiter(url)
        with pytest.raises(ValueError):
            limiter.reserve("everything")


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="fork only")
class TestCrossProcess:
    def test_reservations_are_atomic_across_processes(self, tmp_path):
        """Two datasets, four processes, one remaining quota unit: one winner."""
        import multiprocessing

        url = sqlite_url(tmp_path)
        engine = create_schema(url)
        engine.dispose()
        bootstrap = DbMarketLimiter(url, max_per_window=8)
        bootstrap.reserve("catalog", now=NOW)
        bootstrap.dispose()
        set_state(url, used=7, window_start=NOW, cooldown=0.0, pacing=0.0)

        context = multiprocessing.get_context("fork")
        queue = context.Queue()
        barrier = context.Barrier(4 + 1)
        processes = [
            context.Process(target=_cross_process_worker, args=(url, barrier, queue, NOW))
            for _ in range(4)
        ]
        for process in processes:
            process.start()
        barrier.wait()  # release every process at the same instant
        for process in processes:
            process.join(timeout=60)
            assert process.exitcode == 0
        results = [queue.get(timeout=10) for _ in processes]

        allowed = [outcome for pair in results for outcome in pair if outcome]
        row, _ = read_state(url)
        assert sum(allowed) == 1
        assert row["window_used"] == 8

    def test_cooldown_is_monotonic_across_processes(self, tmp_path):
        import multiprocessing

        url = sqlite_url(tmp_path)
        engine = create_schema(url)
        engine.dispose()
        bootstrap = DbMarketLimiter(url)
        bootstrap.reserve("catalog", now=NOW)
        bootstrap.dispose()

        context = multiprocessing.get_context("fork")
        barrier = context.Barrier(4 + 1)
        processes = [
            context.Process(
                target=_cross_process_cooldown_worker,
                args=(url, barrier, 3600.0 if index == 0 else 1.0, NOW),
            )
            for index in range(4)
        ]
        for process in processes:
            process.start()
        barrier.wait()
        for process in processes:
            process.join(timeout=60)
            assert process.exitcode == 0

        row, _ = read_state(url)
        assert row["cooldown_until"] >= NOW + 3600


def _cross_process_worker(url, barrier, queue, now):
    limiter = DbMarketLimiter(url, max_per_window=8)
    barrier.wait()
    outcomes = [limiter.reserve(dataset, now=now).allowed for dataset in ("catalog", "sales")]
    queue.put(outcomes)
    limiter.dispose()


def _cross_process_cooldown_worker(url, barrier, seconds, now):
    limiter = DbMarketLimiter(url)
    barrier.wait()
    limiter.start_cooldown(seconds, now=now)
    limiter.dispose()


def test_database_limiter_never_blocks_the_event_loop(tmp_path):
    """The database round trip happens in a worker thread.

    A deliberately slow limiter (200 ms) must not stop other coroutines from
    making progress; the ticker below can only advance if the blocking call is
    running off the loop.
    """
    url = sqlite_url(tmp_path)
    engine = create_schema(url)
    engine.dispose()

    class SlowDbLimiter(DbMarketLimiter):
        def reserve(self, dataset, now=None):
            time.sleep(0.2)
            return super().reserve(dataset, now)

    limiter = SlowDbLimiter(url)
    provider = _StubProvider()

    async def scenario():
        service = PricingService(provider=provider, limiter=limiter)
        settings.market_pricing_provider_enabled = True
        settings.market_pricing_provider_authorized = True
        settings.market_pricing_provider = "skinport"
        ticks = 0

        async def ticker():
            nonlocal ticks
            while True:
                ticks += 1
                await asyncio.sleep(0.01)

        task = asyncio.create_task(ticker())
        await service.get_catalog()
        task.cancel()
        return ticks

    try:
        assert asyncio.run(scenario()) > 3
    finally:
        settings.market_pricing_provider_enabled = False
        limiter.dispose()


class _StubProvider:
    name = "skinport"

    async def fetch_catalog(self, currency="EUR"):
        from app.services.pricing.providers.base import build_catalog_snapshot
        from app.services.pricing.providers.skinport import parse_skinport_items_payload

        items = parse_skinport_items_payload(
            [{"market_hash_name": "Glove Case", "currency": currency, "min_price": 5}],
            currency,
            "2026-12-28T00:00:00+00:00",
        )
        return build_catalog_snapshot(
            provider="skinport",
            currency=currency,
            fetched_at="2026-12-28T00:00:00+00:00",
            fetched_at_epoch=1.0,
            items=items,
            max_items=100,
        )

    async def fetch_sales_history(self, currency="EUR"):  # pragma: no cover
        raise MarketError("provider_unavailable", "not used")
