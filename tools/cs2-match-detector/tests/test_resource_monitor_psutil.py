"""Cross-platform resource monitoring tests (psutil primary, /proc fallback).

Deterministic: a fake psutil module is injected, so no real process
sampling is involved. Unavailable metrics must surface as ``None``,
never as a fabricated zero.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from detector.monitor import ResourceMonitor, format_sample


class FakeProcess:
    """Stand-in for psutil.Process with scripted cpu_percent values."""

    def __init__(self, cpu_values, rss_bytes=50 * 1024 * 1024, vms_bytes=120 * 1024 * 1024):
        self._cpu_values = list(cpu_values)
        self._rss = rss_bytes
        self._vms = vms_bytes
        self.cpu_calls = 0

    def cpu_percent(self, interval=None):
        value = self._cpu_values[min(self.cpu_calls, len(self._cpu_values) - 1)]
        self.cpu_calls += 1
        return value

    def memory_info(self):
        return SimpleNamespace(rss=self._rss, vms=self._vms)


class FakePsutil:
    def __init__(self, process):
        self._process = process

    def Process(self, *args, **kwargs):
        return self._process


def test_psutil_sample_reports_real_measurements():
    proc = FakeProcess(cpu_values=[0.0, 12.5, 30.0])
    monitor = ResourceMonitor(psutil_module=FakePsutil(proc))
    # The first cpu_percent() call primes psutil (returns 0.0 by design);
    # it must be consumed at construction, not reported as a measurement.
    assert proc.cpu_calls == 1
    first = monitor.sample()
    assert first.backend == "psutil"
    assert first.cpu_percent == pytest.approx(12.5)
    assert first.rss_mb == pytest.approx(50.0)
    assert first.vms_mb == pytest.approx(120.0)
    assert first.elapsed_seconds == pytest.approx(0.0, abs=1.0)
    second = monitor.sample()
    assert second.cpu_percent == pytest.approx(30.0)
    assert second.elapsed_seconds >= first.elapsed_seconds


def test_psutil_genuine_zero_cpu_is_a_real_measurement():
    """A genuinely idle process reports 0.0 (distinct from unavailable)."""
    proc = FakeProcess(cpu_values=[0.0, 0.0])
    monitor = ResourceMonitor(psutil_module=FakePsutil(proc))
    sample = monitor.sample()
    assert sample.cpu_percent == 0.0
    assert sample.backend == "psutil"


def test_unavailable_metrics_are_none_not_zero(monkeypatch):
    """Non-Linux without psutil: all metrics unavailable, never fake zeros."""
    monkeypatch.setattr("sys.platform", "win32")
    monitor = ResourceMonitor(psutil_module=None)
    sample = monitor.sample()
    assert sample.backend == "unavailable"
    assert sample.cpu_percent is None
    assert sample.rss_mb is None
    assert sample.vms_mb is None


def test_psutil_failure_falls_back_to_unavailable_on_non_linux(monkeypatch):
    """A psutil error mid-run reports unavailable rather than zeros."""
    monkeypatch.setattr("sys.platform", "win32")

    class ExplodingProcess(FakeProcess):
        def cpu_percent(self, interval=None):
            if self.cpu_calls == 0:
                self.cpu_calls += 1
                return 0.0  # priming call succeeds
            raise RuntimeError("psutil blew up")

    proc = ExplodingProcess(cpu_values=[0.0])
    monitor = ResourceMonitor(psutil_module=FakePsutil(proc))
    sample = monitor.sample()
    assert sample.backend == "unavailable"
    assert sample.cpu_percent is None
    assert sample.rss_mb is None


def test_format_sample_uses_elapsed_time_and_na_for_unavailable():
    from detector.monitor import ResourceSample

    sample = ResourceSample(
        timestamp=7457.733,  # raw monotonic reading — must not be shown
        cpu_percent=None,
        rss_mb=None,
        vms_mb=None,
        elapsed_seconds=12.5,
        backend="unavailable",
    )
    out = format_sample(sample)
    assert "t= 12.500s" in out
    assert "7457.733" not in out
    assert "cpu=  n/a%" in out
    assert "rss=   n/aMB" in out
    assert "unavailable" in out


def test_format_sample_psutil_values():
    from detector.monitor import ResourceSample

    sample = ResourceSample(
        timestamp=1.0,
        cpu_percent=12.5,
        rss_mb=40.0,
        vms_mb=80.0,
        elapsed_seconds=1.0,
        backend="psutil",
    )
    assert format_sample(sample) == "t=  1.000s cpu= 12.5% rss=  40.0MB vms=  80.0MB (psutil)"
