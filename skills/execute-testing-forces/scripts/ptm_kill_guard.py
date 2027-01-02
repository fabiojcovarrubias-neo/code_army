"""pytest plugin loaded into every Gremlins subprocess: the kill log of one gremlin execution.

INTENT: Make the kill evidence of a mutant the record of the run itself, never Gremlins' status,
    so an infrastructure failure can never be counted as a kill (ruling 7).
OWNS: Inside a gremlin subprocess only (`ACTIVE_GREMLIN` set): lifting pytest's `-x` so every
    selected test runs (`maxfail = 0`); writing `<PTM_KILL_LOG>/<gremlin id>.json` with the node
    ids the subprocess selected, the project-relative path and sha256 of every test file it ran,
    and each failing test with its phase; exit code 3 when every failure is outside `call`. In
    every process of a session (`PTM_KILL_LOG` set: the Gremlins parent, pre-scan shards, gremlin
    subprocesses, unmutated runs): touching `<PTM_KILL_LOG>/.heartbeat` when the session starts and
    after each test phase, the progress signal that decides the idle cut (ptm_gremlins.py). In the
    Gremlins parent and its pre-scan processes: telling a pre-scan cut short from a complete one,
    by a `<PTM_KILL_LOG>/.prescan-*` marker each pre-scan process holds until all its tests ended.
INPUTS: The environment variables `ACTIVE_GREMLIN` (set by Gremlins) and `PTM_KILL_LOG` (the
    group's kill-log store, set by ptm_gremlins.py); the pytest session.
OUTPUTS: One JSON file per gremlin execution; a fresh execution empties the previous log before the
    project's conftests load, so one that dies after that leaves no valid log.
INVARIANTS: Outside a gremlin subprocess the plugin changes nothing but the heartbeat's mtime, the
    pre-scan markers and the two Gremlins functions it wraps in the parent, and only while
    `PTM_KILL_LOG` is set. Coverage of a pre-scan in which any process ended before all its tests
    did is never used: Gremlins then disables its test selection and every mutant runs every node.
    A setup- or teardown-only failure makes the subprocess exit 3, which Gremlins records as
    `error`, never `zapped`.
EXCLUDES: Classifying a mutant from its log, validating a log against the current files, and
    choosing the store (ptm_gremlins.py); any write outside the gremlin subprocess but the heartbeat
    and the pre-scan markers; which mutants are approved (ptm_chosen.py).
DEPENDS_ON: pytest, the standard library and, in the Gremlins parent, pytest-gremlins' own pre-scan and,
    with a CHOSEN file, its generation (INIT requires exactly 1.15.1) only: it runs in the target
    project's interpreter.
SOURCE_OF_TRUTH: design §2.4 "Kill-log store" with owner decision C1 (one store per group, the
    selected node ids recorded); §5.1 facts 1, 2 and 4; ISSUES 2026-12-14 R2 (WP-mut spec_1 M3.2).
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from functools import partial
from pathlib import Path

ALL_FAILURES_OUTSIDE_CALL = 3  # any exit but 0, 1 and 71 is `error` to Gremlins (§5.1 fact 3)
CHOSEN = ".chosen"  # in the store: the ids of the only mutants this run plants (ptm_chosen.py)
HEARTBEAT = ".heartbeat"  # in the store: its mtime is the session's latest sign of progress
PRESCAN_MAIN = "prescan_main"  # Gremlins' pre-scan entry point (coverage/prescan_main.py), the process's argv[0]
PRESCAN_OPEN = ".prescan-"  # in the store: prefix of the marker of a pre-scan process with tests still to end

_selected: list[str] = []
_test_files: dict[str, str] = {}
_failed: list[dict] = []
_ended: set[str] = set()


def _active() -> bool:
    return bool(os.environ.get("ACTIVE_GREMLIN"))


def _beat() -> None:
    """Touch the store's heartbeat in any process of a session (`PTM_KILL_LOG` set)."""
    store = os.environ.get("PTM_KILL_LOG")
    if not store:
        return
    try:
        Path(store, HEARTBEAT).touch()
    except OSError:  # a missed beat can only make the session look idle sooner; no verdict changes
        pass


def pytest_sessionstart(session) -> None:
    _beat()


def pytest_configure(config) -> None:
    if _active():
        config.option.maxfail = 0  # overrides the subprocess's -x: the full kill matrix (§5.1 fact 4)
    elif os.environ.get("PTM_KILL_LOG"):
        _plant_only_chosen(Path(os.environ["PTM_KILL_LOG"], CHOSEN))
        if config.pluginmanager.hasplugin("gremlins"):
            _refuse_cut_prescan(Path(os.environ["PTM_KILL_LOG"]))


def _prescan_marker(config) -> Path | None:
    """This pytest session's marker while the process is a pre-scan of a session, else None."""
    store = os.environ.get("PTM_KILL_LOG")
    if not store or Path(sys.argv[0]).stem != PRESCAN_MAIN:
        return None
    return Path(store, f"{PRESCAN_OPEN}{os.getpid()}-{id(config)}")


def pytest_load_initial_conftests(early_config) -> None:
    """Before the project's conftests can end the process: open a pre-scan's marker, void a mutant's old log."""
    if marker := _prescan_marker(early_config):
        marker.touch()
    _void_old_log()


def _void_old_log() -> None:
    """Empty an earlier execution's log, so a process that dies before writing its own leaves no valid one.
    Emptied, not deleted: the coordinator reads the logs' times while the session runs."""
    if _active() and os.environ.get("PTM_KILL_LOG") and _log_path().is_file():
        _log_path().write_text("", encoding="utf-8")


def _log_path() -> Path:
    return Path(os.environ["PTM_KILL_LOG"], f"{os.environ['ACTIVE_GREMLIN']}.json")


def pytest_runtest_logfinish(nodeid) -> None:
    _ended.add(nodeid)


def _close_prescan(session) -> None:
    marker = _prescan_marker(session.config)
    if marker and session.items and all(item.nodeid in _ended for item in session.items):
        marker.unlink(missing_ok=True)


def _refuse_cut_prescan(store: Path) -> None:
    """Gremlins takes exit 1 as a finished pre-scan, which is also how a time limit ends one."""
    from pytest_gremlins import plugin

    plugin._run_tests_with_coverage = partial(_whole_coverage, plugin._run_tests_with_coverage, store)


def _whole_coverage(collect, store: Path, *args, **kwargs) -> dict:
    """Gremlins' coverage map; a pre-scan cut short is raised as the failure Gremlins itself
    reports and answers by running every node for every mutant."""
    from pytest_gremlins.plugin import CoveragePrescanLaunchError

    for old in store.glob(f"{PRESCAN_OPEN}*"):
        old.unlink()
    coverage = collect(*args, **kwargs)
    if any(store.glob(f"{PRESCAN_OPEN}*")):
        raise CoveragePrescanLaunchError(OSError("a pre-scan process ended before all its tests did"))
    return coverage


def _plant_only_chosen(chosen: Path) -> None:
    """Gremlins numbers every mutation of a file as always; only the chosen ones are then planted."""
    if chosen.is_file():
        from pytest_gremlins import plugin

        plugin._generate_gremlins = partial(
            _generate_chosen, plugin._generate_gremlins, set(json.loads(chosen.read_text(encoding="utf-8"))))


def _generate_chosen(generate, chosen: set[str], gremlin_session, source_files, rootdir) -> None:
    generate(gremlin_session, source_files, rootdir)
    gremlin_session.gremlins = [g for g in gremlin_session.gremlins if g.gremlin_id in chosen]


def _project_path(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix() if path.is_relative_to(root) else path.as_posix()


def pytest_collection_finish(session) -> None:
    if not _active():
        return
    root = Path(str(session.config.rootpath)).resolve()
    for item in session.items:
        _selected.append(item.nodeid)
        path = Path(str(item.path)).resolve()
        _test_files[_project_path(path, root)] = hashlib.sha256(path.read_bytes()).hexdigest()


def pytest_runtest_logreport(report) -> None:
    _beat()
    if _active() and report.failed:
        _failed.append({"test": report.nodeid, "phase": report.when})


def pytest_sessionfinish(session, exitstatus) -> None:
    _close_prescan(session)
    if not _active():
        return
    store = os.environ.get("PTM_KILL_LOG")
    if store:
        log = {"selected": _selected, "test_files": _test_files, "failed": _failed}
        _log_path().write_text(json.dumps(log), encoding="utf-8")
    outside_call_only = _failed and all(f["phase"] != "call" for f in _failed)
    if outside_call_only and session.exitstatus == 1:
        session.exitstatus = ALL_FAILURES_OUTSIDE_CALL
