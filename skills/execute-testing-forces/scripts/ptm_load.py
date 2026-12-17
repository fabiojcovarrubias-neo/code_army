"""The machine's CPU load: how many CPUs are busy now, read from the operating system's counters.

INTENT: Tell the suite checkpoint how many CPUs are busy at the moment it is sized, so its batch count grows
    when CPUs free up and shrinks when other work holds them.
OWNS: The load sample (LOAD_SAMPLE_SECONDS) and its platform readings: Windows `GetSystemTimes`, Linux
    `/proc/stat`, the 1-minute load average elsewhere; the busy-CPU arithmetic over two readings; the notice
    text where no reading exists (LOAD_UNMEASURED).
INPUTS: The operating system's CPU time counters, or its load average.
OUTPUTS: `cpu_reading()`: (CPUs, busy CPUs as a float in [0, CPUs], or None where the platform has neither
    counters nor a load average); OSError when counters exist but cannot be read (ptm_baseline refuses it).
INVARIANTS: Where counters exist, a reading samples them twice, LOAD_SAMPLE_SECONDS apart; busy CPUs never leave [0, CPUs];
    Windows kernel time includes idle time, Linux idle and iowait are not busy.
ASSUMES: os.cpu_count() is the CPU count the counters cover.
EXCLUDES: What the load sizes (ptm_baseline.py batch_count); the per-test pool and the Gremlins workers,
    which never read the load (coordinator ruling, WP-batch decision 2).
DEPENDS_ON: the standard library only (ctypes on Windows).
SOURCE_OF_TRUTH: WP-batch spec_1 §3.1 (`cpu_reading`, `busy_cpus`); the module boundary: coordinator ruling,
    WP-batch round 2 (reading the load is a concept of its own); the human's "take into account the CPU size
    and usage".
"""

from __future__ import annotations

import ctypes
import os
import sys
import time

LOAD_SAMPLE_SECONDS = 0.5  # how long cpu_reading samples the CPU counters
LOAD_UNMEASURED = "the CPU load cannot be read here; the suite batches are sized from CPUs and memory alone"


def busy_cpus(before: tuple[int, ...], after: tuple[int, ...], cpus: int, kind: str) -> float:
    """CPUs busy between two counter readings: Windows `(idle, kernel, user)`, whose kernel time includes
    idle; Linux `/proc/stat`'s cpu fields, idle and iowait not busy. 0.0 when no time passed."""
    delta = [b - a for a, b in zip(before, after)]
    idle, total = (delta[0], delta[1] + delta[2]) if kind == "windows" else (delta[3] + delta[4], sum(delta))
    return 0.0 if total <= 0 else min(float(cpus), max(0.0, cpus * (1 - idle / total)))


def _cpu_counters() -> tuple[str, tuple[int, ...]] | None:
    if sys.platform == "win32":
        from ctypes import wintypes  # Windows only

        times = [wintypes.FILETIME() for _ in range(3)]
        if not ctypes.windll.kernel32.GetSystemTimes(*map(ctypes.byref, times)):
            raise OSError("GetSystemTimes failed")
        return "windows", tuple(t.dwHighDateTime << 32 | t.dwLowDateTime for t in times)
    try:
        with open("/proc/stat", encoding="ascii") as stat:
            return "linux", tuple(int(field) for field in stat.readline().split()[1:])
    except FileNotFoundError:  # no /proc: the load average, or nothing
        return None


def cpu_reading() -> tuple[int, float | None]:
    """(CPUs, CPUs busy now): busy sampled over LOAD_SAMPLE_SECONDS from the system's counters; where
    there are none, the 1-minute load average (it lags); None where neither exists."""
    cpus = os.cpu_count() or 1
    if (before := _cpu_counters()) is None:
        return cpus, min(float(cpus), os.getloadavg()[0]) if hasattr(os, "getloadavg") else None
    time.sleep(LOAD_SAMPLE_SECONDS)
    return cpus, busy_cpus(before[1], _cpu_counters()[1], cpus, before[0])
