"""requirements.txt and requirements.lock.txt must stay in sync.

CI and the production image install from ``requirements.lock.txt`` only, so a
dependency added to ``requirements.txt`` but not to the lock is absent at
runtime. That is exactly how Phase 03.1 shipped a Brotli decoder that could
never be imported (the provider would have failed closed with
``decoder_unavailable`` instead of returning prices).
"""

import importlib
import re
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parent.parent
REQUIREMENTS = BACKEND / "requirements.txt"
LOCK = BACKEND / "requirements.lock.txt"

_SPEC = re.compile(r"^(?P<name>[A-Za-z0-9_.\-]+)(?:\[[^\]]*\])?\s*==\s*(?P<version>[^\s;]+)")


def _parse(path: Path) -> dict[str, str]:
    entries: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        match = _SPEC.match(line)
        assert match, f"unpinned requirement in {path.name}: {line!r}"
        name = re.sub(r"[-_.]+", "-", match.group("name")).lower()
        assert name not in entries, f"duplicate requirement in {path.name}: {name}"
        entries[name] = match.group("version")
    return entries


def test_every_requirement_is_pinned_in_the_lock():
    requirements = _parse(REQUIREMENTS)
    lock = _parse(LOCK)
    missing = {
        name: version
        for name, version in requirements.items()
        if lock.get(name) != version
    }
    assert missing == {}, f"requirements.lock.txt is stale: {missing}"


def test_brotli_is_declared_and_installed():
    """The Skinport decoder needs a Brotli implementation at runtime."""
    requirements = _parse(REQUIREMENTS)
    lock = _parse(LOCK)
    assert "brotli" in requirements
    assert lock.get("brotli") == requirements["brotli"]
    brotli = importlib.import_module("brotli")
    # The adapter relies on process()/is_finished(); pin the API actually used.
    decompressor = brotli.Decompressor()
    assert hasattr(decompressor, "process")
    assert hasattr(decompressor, "is_finished")
    assert hasattr(brotli, "compress")


def test_lock_contains_no_unpinned_or_duplicate_entries():
    lock = _parse(LOCK)
    assert len(lock) >= len(_parse(REQUIREMENTS))
    raw_lines = [
        line.strip()
        for line in LOCK.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    assert len(raw_lines) == len(lock)


def test_httpx_and_fastapi_pins_match_requirements():
    requirements = _parse(REQUIREMENTS)
    lock = _parse(LOCK)
    for name in ("fastapi", "httpx", "sqlalchemy", "alembic", "pytest"):
        assert lock[name] == requirements[name]


@pytest.mark.parametrize("name", ["brotli", "httpx"])
def test_runtime_imports_available(name):
    assert importlib.import_module(name) is not None
