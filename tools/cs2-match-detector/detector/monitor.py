"""CPU and RAM consumption monitoring for the detector process.

Primary backend is ``psutil`` (cross-platform: Windows and Linux).
On Linux, if ``psutil`` is unavailable, the monitor falls back to reading
``/proc/self/stat`` and ``/proc/self/status`` directly. On other platforms
without ``psutil`` every measurement is reported as ``None`` (unavailable),
never as a fabricated zero.

CPU percentage semantics
------------------------
``cpu_percent`` is the fraction of **one CPU core** consumed since the
previous sample (100.0 = one fully busy core). The first ``psutil`` call
is a priming call (psutil returns 0.0 by design), so the monitor primes
once at construction and every ``sample()`` afterwards is a real interval
measurement. ``/proc`` values use the same one-core normalization.

``timestamp`` is a raw ``time.monotonic()`` reading; ``elapsed_seconds``
is the time since the monitor's first sample, which is what user-facing
output should display. ``rss_mb``/``vms_mb`` are process resident set /
virtual memory in megabytes.
"""

from __future__ import annotations

import os
import sys
import time
from dataclasses import dataclass
from typing import Optional

try:  # psutil is a declared dependency; degrade gracefully if missing
    import psutil as _psutil
except Exception:  # pragma: no cover - depends on the environment
    _psutil = None  # type: ignore[assignment]

_UNSET = object()


@dataclass
class ResourceSample:
    timestamp: float  # raw time.monotonic() reading
    cpu_percent: Optional[float]  # % of one core since previous sample; None if unavailable
    rss_mb: Optional[float]  # resident set size in MB; None if unavailable
    vms_mb: Optional[float]  # virtual memory size in MB; None if unavailable
    elapsed_seconds: float = 0.0  # seconds since the monitor's first sample
    backend: str = "unavailable"  # "psutil" | "proc" | "unavailable"


class ResourceMonitor:
    """Samples CPU and RSS memory usage of the current process.

    Backends are decided once at construction: ``psutil`` when importable,
    otherwise ``/proc`` on Linux, otherwise ``unavailable`` (all metrics
    ``None``). ``psutil_module`` may be injected for tests.
    """

    def __init__(self, psutil_module=_UNSET):
        module = _psutil if psutil_module is _UNSET else psutil_module
        self._process = None
        self._backend = "unavailable"
        if module is not None:
            try:
                self._process = module.Process()
                # Prime psutil's interval-based cpu_percent() (first call
                # returns 0.0 by design and must not be reported as a
                # measurement).
                self._process.cpu_percent(interval=None)
                self._backend = "psutil"
            except Exception:  # pragma: no cover - defensive
                self._process = None
        if self._backend == "unavailable" and sys.platform == "linux":
            self._backend = "proc"
            # Establish a /proc baseline so the first sample is a real
            # interval measurement rather than a priming zero.
            self._last_proc_cpu = self._read_proc_cpu()
            self._last_cpu_time = self._read_system_cpu()
        else:
            self._last_proc_cpu = None
            self._last_cpu_time = None
        self._num_cpus = os.cpu_count() or 1
        self._first_timestamp: Optional[float] = None

    # ------------------------------------------------------------ /proc path
    def _read_proc_cpu(self) -> float:
        """Read utime+stime for the process from /proc/self/stat (clock ticks)."""
        try:
            with open("/proc/self/stat", "r", encoding="utf-8") as f:
                content = f.read()
            # The comm field (field 2, in parentheses) may itself contain
            # spaces or parentheses, which shifts a naive whitespace split.
            # Anchor on the last ')' and count fields from there:
            # fields after ')' are state(3), ppid(4), ..., utime(14), stime(15).
            rest = content[content.rindex(")") + 2 :].split()
            utime = float(rest[11])  # 14 - 3
            stime = float(rest[12])  # 15 - 3
            return utime + stime
        except Exception:
            return 0.0

    def _read_system_cpu(self) -> float:
        """Read total CPU time from /proc/stat (clock ticks)."""
        try:
            with open("/proc/stat", "r", encoding="utf-8") as f:
                line = f.readline()
            parts = line.split()[1:]  # skip "cpu"
            values = [float(x) for x in parts]
            total = sum(values)
            return total
        except Exception:
            return 0.0

    def _read_memory(self) -> tuple[float, float]:
        """Return (rss_mb, vms_mb) from /proc/self/status."""
        rss_kb = 0.0
        vms_kb = 0.0
        try:
            with open("/proc/self/status", "r", encoding="utf-8") as f:
                for line in f:
                    if line.startswith("VmRSS:"):
                        rss_kb = float(line.split()[1])
                    elif line.startswith("VmSize:"):
                        vms_kb = float(line.split()[1])
        except Exception:
            pass
        return rss_kb / 1024.0, vms_kb / 1024.0

    # -------------------------------------------------------------- sampling
    def sample(self) -> ResourceSample:
        now = time.monotonic()
        if self._first_timestamp is None:
            self._first_timestamp = now
        elapsed = now - self._first_timestamp

        if self._backend == "psutil" and self._process is not None:
            try:
                cpu = float(self._process.cpu_percent(interval=None))
                info = self._process.memory_info()
                return ResourceSample(
                    timestamp=now,
                    elapsed_seconds=elapsed,
                    cpu_percent=cpu,
                    rss_mb=info.rss / (1024.0 * 1024.0),
                    vms_mb=info.vms / (1024.0 * 1024.0),
                    backend="psutil",
                )
            except Exception:
                # A transient psutil failure must not fake zeros; fall
                # through to /proc (Linux) or report unavailable.
                if sys.platform != "linux":
                    return ResourceSample(
                        timestamp=now,
                        elapsed_seconds=elapsed,
                        cpu_percent=None,
                        rss_mb=None,
                        vms_mb=None,
                        backend="unavailable",
                    )
                self._backend = "proc"
                self._process = None

        if self._backend == "proc":
            proc_cpu = self._read_proc_cpu()
            sys_cpu = self._read_system_cpu()
            rss_mb, vms_mb = self._read_memory()
            cpu_percent: Optional[float] = None
            if self._last_proc_cpu is not None and self._last_cpu_time is not None:
                dt_proc = proc_cpu - self._last_proc_cpu
                dt_sys = sys_cpu - self._last_cpu_time
                if dt_sys > 0:
                    # Normalize to % of one core (system ticks span all cores).
                    cpu_percent = (dt_proc / dt_sys) * self._num_cpus * 100.0
                    cpu_percent = max(0.0, min(100.0 * self._num_cpus, cpu_percent))
            self._last_proc_cpu = proc_cpu
            self._last_cpu_time = sys_cpu
            return ResourceSample(
                timestamp=now,
                elapsed_seconds=elapsed,
                cpu_percent=cpu_percent,
                rss_mb=rss_mb,
                vms_mb=vms_mb,
                backend="proc",
            )

        return ResourceSample(
            timestamp=now,
            elapsed_seconds=elapsed,
            cpu_percent=None,
            rss_mb=None,
            vms_mb=None,
            backend="unavailable",
        )


def _fmt(value: Optional[float], spec: str) -> str:
    if value is None:
        return "n/a".rjust(int(spec[0]))
    return format(value, spec)


def format_sample(sample: ResourceSample) -> str:
    """One-line resource report using elapsed session time, not raw monotonic."""
    cpu = _fmt(sample.cpu_percent, "5.1f")
    rss = _fmt(sample.rss_mb, "6.1f")
    vms = _fmt(sample.vms_mb, "6.1f")
    return (
        f"t={sample.elapsed_seconds:7.3f}s cpu={cpu}% "
        f"rss={rss}MB vms={vms}MB ({sample.backend})"
    )
