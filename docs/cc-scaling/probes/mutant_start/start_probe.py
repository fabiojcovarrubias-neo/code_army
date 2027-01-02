"""pytest plugin inside one mutant's process: when each part of its start ended.

INTENT: split a mutant's process into starting Python, loading pytest, loading plugins, collecting, testing, ending.
OWNS: the marks (wall clock, processor seconds) in START_PROBE_OUT; with START_PROBE_CAPTURE set, one copy of
    Gremlins' instrumented folder with the process's command and the test variables of its environment.
INVARIANTS: changes no test, order or exit code; copies only variables named in KEPT, never the whole environment.
EXCLUDES: starting processes and judging results (mutant_start.py).
SOURCE_OF_TRUTH: none: throwaway measurement asked for by the coordinator on 2026-12-26, 13:27 UTC.
"""
import json
import os
import shutil
import sys
import time
from pathlib import Path

import pytest

KEPT = ("PYTEST_", "PTM_", "GREMLIN_", "ACTIVE_GREMLIN", "PYTHON", "COVERAGE_")
marks = {}


def mark(name):
    marks[name] = (time.time(), time.process_time())


mark("pytest loaded")


@pytest.hookimpl(tryfirst=True)
def pytest_sessionstart(session):
    mark("plugins loaded")
    target = os.environ.get("START_PROBE_CAPTURE")
    if target and os.environ.get("ACTIVE_GREMLIN") and not Path(target).exists():
        source = Path(os.environ["PYTEST_GREMLINS_SOURCES_FILE"]).parent
        shutil.copytree(source, target)
        kept = {k: v for k, v in os.environ.items() if k.startswith(KEPT)}
        done = {"argv": sys.orig_argv, "source": str(source), "env": kept}
        Path(target, "command.tmp").write_text(json.dumps(done), encoding="utf-8")
        Path(target, "command.tmp").replace(Path(target, "command.json"))


@pytest.hookimpl(trylast=True)
def pytest_collection_finish(session):
    mark("tests collected")


@pytest.hookimpl(tryfirst=True)
def pytest_sessionfinish(session):
    mark("tests run")


@pytest.hookimpl(trylast=True)
def pytest_unconfigure(config):
    out = os.environ.get("START_PROBE_OUT")
    if out:
        Path(out).write_text(json.dumps({"python started": json.loads(os.environ["START_PROBE_T0"]), **marks}), encoding="utf-8")
