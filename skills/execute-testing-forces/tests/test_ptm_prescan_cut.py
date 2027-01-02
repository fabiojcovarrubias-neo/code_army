"""A coverage pre-scan that ends early is never used as a complete one, in real Gremlins sessions.

A test's time limit (pytest-timeout on Windows) ends the whole pre-scan process with exit code 1,
after coverage saved the earlier tests; the fixture project ends its process the same way.
"""

from __future__ import annotations

import json

import pytest
from conftest import ptm_cli, runs_log
from test_ptm_mutation import mutation_run
from test_ptm_run import ADULT, STUBS, run_folder

# In the pre-scan the process ends inside test_exact, before it reaches the production code, or while its
# module is collected; test_exact alone notices `>=` changing to `>`.
CUT_HERE = ("import os\nimport sys\n\nimport pytest\nfrom calc.core import is_adult\n\n\n"
            "def end():\n    if 'prescan_main' in sys.argv[0]:\n        {ending}\n\n\n{at_import}"
            "def test_exact():\n    end()\n"
            "    assert is_adult(18) is True\n")
EXACT = {"file": "tests/test_exact.py", "name": "test_exact", "stubs": [STUBS["adult"]]}
NODES = ["tests/test_adult.py::test_adult", "tests/test_exact.py::test_exact"]
ONE_WORKER = {"PARALLEL": {"resources": ["a database"], "isolation": "tmp_dir"}}


@pytest.mark.parametrize(("ending", "at_import", "forces"), [
    ("os._exit(1)", "", {}), ("os._exit(1)", "", ONE_WORKER), ("pytest.exit('enough', returncode=1)", "", {}),
    ("raise RuntimeError('not collected')", "end()\n\n\n", ONE_WORKER)],
    ids=["killed-sharded", "killed-one-process", "stopped-sharded", "uncollected-one-process"])
def test_a_prescan_cut_short_makes_every_mutant_run_every_test(tmp_path, monkeypatch, ending, at_import, forces):
    files = {"tests/test_exact.py": CUT_HERE.format(ending=ending, at_import=at_import)}
    tests = tuple(dict(test, forces=forces) for test in (ADULT, EXACT))
    project = mutation_run(tmp_path, monkeypatch, files, tests=tests)
    monkeypatch.setenv("PYTEST_ADDOPTS", "-p no:randomly")  # the cut test runs last
    code, out = ptm_cli("advance")
    assert code == 0, out
    report = json.loads((run_folder(project) / "gremlins" / "session-1.json").read_text(encoding="utf-8"))
    selected = [sorted(row["selected_tests"]) for row in report["results"]]
    assert selected and all(nodes == NODES for nodes in selected), selected
    assert [line["prescan"] for line in runs_log(project) if line.get("kind") == "session"] == ["disabled"]
