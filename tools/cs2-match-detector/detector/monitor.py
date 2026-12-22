"""CPU and RAM consumption monitoring for the detector process.

Uses only the Python standard library. Reads /proc/stat and /proc/self/status
on Linux; falls back to zero values on other platforms.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from typing import Optional


@dataclass
class ResourceSample:
    timestamp: float
    cpu_percent: float
    rss_mb: float
    vms_mb: float


class ResourceMonitor:
    """Samples CPU and RSS memory usage of the current process.

    CPU percent is computed between successive samples using /proc/stat.
    RSS/VMS are read from /proc/self/status (VmRSS, VmSize in kB).
    """

    def __init__(self):
        self._last_cpu_time: Optional[float] = None
        self._last_proc_cpu: Optional[float] = None
        self._num_cpus = os.cpu_count() or 1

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
            # idle = index 3, iowait = index 4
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

    def sample(self) -> ResourceSample:
        now = time.monotonic()
        proc_cpu = self._read_proc_cpu()
        sys_cpu = self._read_system_cpu()
        rss_mb, vms_mb = self._read_memory()

        cpu_percent = 0.0
        if self._last_proc_cpu is not None and self._last_cpu_time is not None:
            dt_proc = proc_cpu - self._last_proc_cpu
            dt_sys = sys_cpu - self._last_cpu_time
            if dt_sys > 0:
                cpu_percent = (dt_proc / dt_sys) * self._num_cpus * 100.0
                cpu_percent = max(0.0, min(100.0 * self._num_cpus, cpu_percent))

        self._last_proc_cpu = proc_cpu
        self._last_cpu_time = sys_cpu
        return ResourceSample(
            timestamp=now,
            cpu_percent=cpu_percent,
            rss_mb=rss_mb,
            vms_mb=vms_mb,
        )


def format_sample(sample: ResourceSample) -> str:
    return (
        f"t={sample.timestamp:.3f}s cpu={sample.cpu_percent:5.1f}% "
        f"rss={sample.rss_mb:6.1f}MB vms={sample.vms_mb:6.1f}MB"
    )
