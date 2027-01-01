"""pytest plugin loaded into every Gremlins subprocess: the kill log of one gremlin execution.

INTENT: Make the kill evidence of a mutant the record of the run itself, never Gremlins' status,
    so an infrastructure failure can never be counted as a kill (ruling 7).
OWNS: Inside a gremlin subprocess only (`ACTIVE_GREMLIN` set): lifting pytest's `-x` so every
    selected test runs (`maxfail = 0`); writing `<PTM_KILL_LOG>/<gremlin id>.json` with the node
    ids the subprocess selected, the project-relative path and sha256 of every test file it ran,
    and each failing test with its phase; exit code 3 when every failure is outside `call`. In
    every process of a session (`PTM_KILL_LOG` set: the Gremlins parent, pre-scan shards, gremlin
    subprocesses, unmutated runs): touching `<PTM_KILL_LOG>/.heartbeat` when the session starts and
    after each test phase, the progress signal that decides the idle cut (ptm_gremlins.py).
INPUTS: The environment variables `ACTIVE_GREMLIN` (set by Gremlins) and `PTM_KILL_LOG` (the
    group's kill-log store, set by ptm_gremlins.py); the pytest session.
OUTPUTS: One JSON file per gremlin execution; a fresh execution overwrites the previous log.
INVARIANTS: Outside a gremlin subprocess the plugin changes nothing but the heartbeat's mtime,
    and only while `PTM_KILL_LOG` is set. A setup- or teardown-only failure makes the subprocess
    exit 3, which Gremlins records as `error`, never `zapped`.
EXCLUDES: Classifying a mutant from its log, validating a log against the current files, and
    choosing the store (ptm_gremlins.py); any write outside the gremlin subprocess but the heartbeat;
    which mutants are approved (ptm_chosen.py).
DEPENDS_ON: pytest, the standard library and, with a CHOSEN file, pytest-gremlins' own generation (INIT
    requires exactly 1.15.1) only: it runs in the target project's interpreter.
SOURCE_OF_TRUTH: design §2.4 "Kill-log store" with owner decision C1 (one store per group, the
    selected node ids recorded); §5.1 facts 1, 2 and 4; ISSUES 2026-12-14 R2 (WP-mut spec_1 M3.2).
"""

from __future__ import annotations

import hashlib
import json
import os
from functools import partial
from pathlib import Path

ALL_FAILURES_OUTSIDE_CALL = 3  # any exit but 0, 1 and 71 is `error` to Gremlins (§5.1 fact 3)
CHOSEN = ".chosen"  # in the store: the ids of the only mutants this run plants (ptm_chosen.py)
HEARTBEAT = ".heartbeat"  # in the store: its mtime is the session's latest sign of progress

_selected: list[str] = []
_test_files: dict[str, str] = {}
_failed: list[dict] = []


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
    if not _active():
        return
    store = os.environ.get("PTM_KILL_LOG")
    if store:
        log = {"selected": _selected, "test_files": _test_files, "failed": _failed}
        Path(store, f"{os.environ['ACTIVE_GREMLIN']}.json").write_text(json.dumps(log), encoding="utf-8")
    outside_call_only = _failed and all(f["phase"] != "call" for f in _failed)
    if outside_call_only and session.exitstatus == 1:
        session.exitstatus = ALL_FAILURES_OUTSIDE_CALL
