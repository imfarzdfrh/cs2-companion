"""Tests for the CPU/RAM resource monitor."""

from detector.monitor import ResourceMonitor, format_sample


def test_sample_returns_valid_ranges():
    mon = ResourceMonitor()
    sample = mon.sample()
    assert sample.timestamp >= 0.0
    assert sample.cpu_percent >= 0.0
    assert sample.rss_mb >= 0.0
    assert sample.vms_mb >= 0.0


def test_format_sample():
    from detector.monitor import ResourceSample
    s = ResourceSample(timestamp=1.5, cpu_percent=12.5, rss_mb=40.0, vms_mb=80.0)
    out = format_sample(s)
    assert "cpu= 12.5%" in out or "cpu=12.5%" in out
    assert "rss=  40.0MB" in out or "rss=40.0MB" in out
