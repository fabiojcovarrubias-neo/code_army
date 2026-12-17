"""pytest plugin of the suite checkpoint and of INIT: contexts, peak memory and pytest's own config.

INTENT: Record every line a test's setup, call and teardown run under that test's node id, so a
    test's dependency key covers its fixtures and helpers; and report the measured process's
    own peak memory, so the worker count follows the project's real weight; and report the rootdir
    and test roots pytest itself resolved, so no config form or glob is re-implemented.
OWNS: Switching the running coverage's context to the node id before setup and before teardown
    (`tryfirst`, so the switch precedes fixture code); writing this process's peak memory in bytes
    to the file named by `PTM_PEAK_FILE` at session finish; normalising `ru_maxrss` to bytes;
    writing `{"rootdir", "testpaths"}` (testpaths glob-expanded as pytest expands them, relative to
    the rootdir) to the file named by `PTM_CONFIG_FILE` at configure; keeping only the nodes
    listed in the file named by `PTM_SUITE_NODES` (parametrized cases by their base node).
INPUTS: A pytest session, run under `coverage run` for contexts; `PTM_PEAK_FILE` for the peak;
    `PTM_CONFIG_FILE` for the config report; `PTM_SUITE_NODES` for the suite checkpoint's nodes.
OUTPUTS: Coverage contexts named by node id; one integer (bytes) in the peak file; one JSON
    object in the config file.
INVARIANTS: Without a running coverage the context switch does nothing; without `PTM_PEAK_FILE`
    or `PTM_CONFIG_FILE` no file is written; without `PTM_SUITE_NODES` no item is deselected. On Windows the peak is read through `K32GetProcessMemoryInfo` with
    explicit `wintypes` (with default ctypes types the pseudo-handle is truncated and the call
    reports 0, F23).
EXCLUDES: Building dependency keys from the contexts and the worker count (ptm_baseline.py).
DEPENDS_ON: pytest, coverage and the standard library: it runs in the target project's interpreter.
SOURCE_OF_TRUTH: design §2.8 "Dependency map", §4 "memory_per_worker", F21, F23; audit-3 B8
    nit (`ru_maxrss` is KiB on Linux and bytes on macOS).
"""

from __future__ import annotations

import ctypes
import glob
import json
import os
import re
import sys
from pathlib import Path

import pytest


def _switch(nodeid: str) -> None:
    import coverage

    cov = coverage.Coverage.current()
    if cov is not None:
        cov.switch_context(nodeid)


def pytest_configure(config) -> None:
    out = os.environ.get("PTM_CONFIG_FILE")
    if not out:
        return
    root = Path(str(config.rootpath)).resolve()
    found = {Path(p).resolve() for pattern in config.getini("testpaths")
             for p in glob.iglob(str(root / pattern), recursive=True)}
    roots = sorted(p.relative_to(root).as_posix() for p in found if p.is_relative_to(root))
    with open(out, "w", encoding="utf-8") as handle:
        json.dump({"rootdir": root.as_posix(), "testpaths": roots}, handle)


PARAMS = re.compile(r"\[.*\]$")  # the same rule as ptm_gremlins.base_node; this plugin is stdlib-only


def pytest_collection_modifyitems(config, items) -> None:
    listed = os.environ.get("PTM_SUITE_NODES")
    if not listed:
        return
    with open(listed, encoding="utf-8") as handle:
        wanted = set(handle.read().split())
    kept = [i for i in items if PARAMS.sub("", i.nodeid) in wanted]
    config.hook.pytest_deselected(items=[i for i in items if i not in kept])
    items[:] = kept


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_setup(item) -> None:
    _switch(item.nodeid)


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_teardown(item) -> None:
    _switch(item.nodeid)


def maxrss_bytes(ru_maxrss: int, platform: str) -> int:
    """`getrusage().ru_maxrss` in bytes: macOS reports bytes, Linux and the BSDs KiB."""
    return ru_maxrss if platform == "darwin" else ru_maxrss * 1024


def _windows_peak() -> int:
    from ctypes import wintypes

    class Counters(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + [
            (name, ctypes.c_size_t) for name in (
                "PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage", "QuotaPagedPoolUsage",
                "QuotaPeakNonPagedPoolUsage", "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage")]

    kernel = ctypes.WinDLL("kernel32")
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
    counters = Counters()
    counters.cb = ctypes.sizeof(Counters)
    if not kernel.K32GetProcessMemoryInfo(kernel.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
        raise OSError(ctypes.get_last_error(), "K32GetProcessMemoryInfo failed")
    return counters.PeakWorkingSetSize


def peak_bytes() -> int:
    if sys.platform == "win32":
        return _windows_peak()
    import resource

    return maxrss_bytes(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss, sys.platform)


def pytest_sessionfinish(session) -> None:
    out = os.environ.get("PTM_PEAK_FILE")
    if out:
        with open(out, "w", encoding="utf-8") as handle:
            handle.write(str(peak_bytes()))
