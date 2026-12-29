"""PostgreSQL concurrency tests for the persistent market limiter.

Run only when ``PG_TEST_DATABASE_URL`` is set (CI provides it); each test uses
an ephemeral database created and dropped by the fixture, mirroring
test_devices_pg.py. Skips explicitly when unavailable — never passes silently.

SQLite serialises writers, so it can hide a read-modify-write race that
PostgreSQL (READ COMMITTED, two statements in one transaction) exposes. These
tests are the authoritative proof that reservations are atomic under the
engine that will run in production.
"""

import itertools
import os
import threading
import uuid

import pytest
from sqlalchemy import create_engine, select, text, update
from sqlalchemy.engine import make_url

from app.services.pricing.limiter import (
    MIN_COOLDOWN_SECONDS,
    DbMarketLimiter,
    market_provider_limiter,
    market_provider_pacing,
)

PG_URL = os.environ.get("PG_TEST_DATABASE_URL")
NOW = 2_000_000.0


@pytest.fixture
def pg_url():
    if not PG_URL:
        pytest.skip("PG_TEST_DATABASE_URL not set")
    dbname = f"cs2market_{uuid.uuid4().hex[:12]}"
    admin = create_engine(
        make_url(PG_URL).set(database="postgres"), isolation_level="AUTOCOMMIT"
    )
    try:
        with admin.begin() as conn:
            conn.execute(text(f'CREATE DATABASE "{dbname}"'))
    except Exception:
        admin.dispose()
        pytest.skip("cannot create an ephemeral PostgreSQL database")

    url = make_url(PG_URL).set(database=dbname).render_as_string(hide_password=False)
    engine = create_engine(url)
    market_provider_limiter.create(engine)
    market_provider_pacing.create(engine)
    engine.dispose()
    yield url
    admin.dispose()
    cleanup = create_engine(
        make_url(PG_URL).set(database="postgres"), isolation_level="AUTOCOMMIT"
    )
    with cleanup.begin() as conn:
        try:
            conn.execute(text(f'DROP DATABASE "{dbname}" WITH (FORCE)'))
        except Exception:
            conn.execute(text(f'DROP DATABASE "{dbname}"'))
    cleanup.dispose()


def _run_threads(fn, count=8):
    barrier = threading.Barrier(count)
    results = []
    lock = threading.Lock()

    def worker():
        barrier.wait()
        outcome = fn()
        with lock:
            results.append(outcome)

    threads = [threading.Thread(target=worker) for _ in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return results


def _set(url, *, used, window_start, cooldown, pacing):
    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(
            update(market_provider_limiter)
            .where(market_provider_limiter.c.provider == "skinport")
            .values(window_used=used, window_start=window_start, cooldown_until=cooldown)
        )
        conn.execute(
            update(market_provider_pacing)
            .where(market_provider_pacing.c.provider == "skinport")
            .values(next_refresh_at=pacing)
        )
    engine.dispose()


def _used(url):
    engine = create_engine(url)
    with engine.connect() as conn:
        value = conn.execute(
            select(market_provider_limiter.c.window_used).where(
                market_provider_limiter.c.provider == "skinport"
            )
        ).scalar_one()
        deadline = conn.execute(
            select(market_provider_limiter.c.cooldown_until).where(
                market_provider_limiter.c.provider == "skinport"
            )
        ).scalar_one()
    engine.dispose()
    return value, deadline


def test_postgres_last_quota_unit_goes_to_exactly_one_caller(pg_url):
    limiter = DbMarketLimiter(pg_url, max_per_window=8)
    assert limiter.reserve("catalog", now=NOW).allowed  # bootstrap rows
    _set(pg_url, used=7, window_start=NOW, cooldown=0.0, pacing=0.0)

    results = _run_threads(lambda: limiter.reserve("catalog", now=NOW), count=12)
    allowed = [r for r in results if r.allowed]
    used, _ = _used(pg_url)
    assert len(allowed) == 1
    assert used == 8
    limiter.dispose()


def test_postgres_concurrent_datasets_stay_inside_the_budget(pg_url):
    limiter = DbMarketLimiter(pg_url, max_per_window=2)
    assert limiter.reserve("catalog", now=NOW).allowed
    _set(pg_url, used=1, window_start=NOW, cooldown=0.0, pacing=0.0)

    sequence = itertools.count()

    def attempt():
        dataset = "catalog" if next(sequence) % 2 else "sales"
        return limiter.reserve(dataset, now=NOW)

    results = _run_threads(attempt, count=8)
    allowed = [r for r in results if r.allowed]
    used, _ = _used(pg_url)
    assert len(allowed) <= 1  # only one quota unit was left
    assert used == 1 + len(allowed)
    limiter.dispose()


def test_postgres_cooldown_is_never_shortened(pg_url):
    limiter = DbMarketLimiter(pg_url)
    assert limiter.reserve("catalog", now=NOW).allowed

    def short():
        return limiter.start_cooldown(10.0, now=NOW + 0.001)

    limiter.start_cooldown(3600.0, now=NOW + 0.001)
    _run_threads(short, count=8)
    _, deadline = _used(pg_url)
    assert deadline >= NOW + 3600
    limiter.dispose()


def test_postgres_pacing_is_per_dataset(pg_url):
    limiter = DbMarketLimiter(pg_url, catalog_refresh_seconds=330.0, sales_refresh_seconds=330.0)
    assert limiter.reserve("catalog", now=NOW).allowed
    assert limiter.reserve("sales", now=NOW).allowed
    denied = limiter.reserve("catalog", now=NOW + 1)
    assert denied.allowed is False and denied.reason == "pacing"
    assert denied.retry_after >= MIN_COOLDOWN_SECONDS - 2
    limiter.dispose()


def test_postgres_fails_closed_without_the_tables(pg_url):
    engine = create_engine(pg_url)
    with engine.begin() as conn:
        conn.execute(text("DROP TABLE market_provider_pacing"))
        conn.execute(text("DROP TABLE market_provider_limiter"))
    engine.dispose()

    limiter = DbMarketLimiter(pg_url)
    from app.services.pricing.limiter import MarketLimiterUnavailable

    with pytest.raises(MarketLimiterUnavailable):
        limiter.reserve("catalog", now=NOW)
    limiter.dispose()
