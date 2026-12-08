"""pytest plugin loaded into every Gremlins subprocess: the kill log of one gremlin execution.

INTENT: Make the kill evidence of a mutant the record of the run itself, never Gremlins' status,
    so an infrastructure failure can never be counted as a kill (ruling 7).
OWNS: Inside a gremlin subprocess only (`ACTIVE_GREMLIN` set): lifting pytest's `-x` so every
    selected test runs (`maxfail = 0`); writing `<PTM_KILL_LOG>/<gremlin id>.json` with the node
    ids the subprocess selected, the project-relative path and sha256 of every test file it ran,
    and each failing test with its phase; exit code 3 when every failure is outside `call`.
INPUTS: The environment variables `ACTIVE_GREMLIN` (set by Gremlins) and `PTM_KILL_LOG` (the
    group's kill-log store, set by ptm_gremlins.py); the pytest session.
OUTPUTS: One JSON file per gremlin execution; a fresh execution overwrites the previous log.
INVARIANTS: Outside a gremlin subprocess the plugin changes nothing. A setup- or teardown-only
    failure makes the subprocess exit 3, which Gremlins records as `error`, never `zapped`.
EXCLUDES: Classifying a mutant from its log, validating a log against the current files, and
    choosing the store (ptm_gremlins.py); anything outside the gremlin's own subprocess.
DEPENDS_ON: pytest and the standard library only: it runs in the target project's interpreter.
SOURCE_OF_TRUTH: design §2.4 "Kill-log store" with owner decision C1 (one store per group, the
    selected node ids recorded); §5.1 facts 1, 2 and 4.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

ALL_FAILURES_OUTSIDE_CALL = 3  # any exit but 0, 1 and 71 is `error` to Gremlins (§5.1 fact 3)

_selected: list[str] = []
_test_files: dict[str, str] = {}
_failed: list[dict] = []


def _active() -> bool:
    return bool(os.environ.get("ACTIVE_GREMLIN"))


def pytest_configure(config) -> None:
    if _active():
        config.option.maxfail = 0  # overrides the subprocess's -x: the full kill matrix (§5.1 fact 4)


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
