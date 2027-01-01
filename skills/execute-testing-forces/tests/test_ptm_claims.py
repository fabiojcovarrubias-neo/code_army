"""Which contract tests never ran the code they claim to test (schema D27), read from the report of real
runs: a test is named only when coverage shows it, and every claim coverage cannot show is listed."""

from __future__ import annotations

import json
import sys

import pytest
from conftest import ptm_cli, ptm_state
from ptm_final import claims_of, report_of
from ptm_run import Run
from test_ptm_run import project_with, run_folder

CODE = {
    "src/calc/wide.py": "def price(\n    amount,\n    rate=1,\n):\n    return amount * rate\n",
    "src/calc/unused.py": "class Ledger:\n    def add(self):\n        return 1\n",
    "src/calc/child.py": "def work():\n    return 1\n",
    "src/calc/bare.py": "def work():\n    return 1\n",
    "src/calc/thread.py": "def work():\n    return 1\n",
    "src/calc/setup.py": "def work():\n    return 1\n",
    "src/calc/lazy.py": "def work():\n    return 1\n",
    "src/calc/boot.py": "def limit():\n    return 18\n\n\nLIMIT = limit()\n",
    "src/calc/swapped.py": "def swap(function):\n    return lambda: 2\n\n\n@swap\ndef work():\n    return 1\n",
    "src/calc/short.py": "def work(): return 1\n",
    "src/calc/noted.py": 'def work():\n    """Does nothing yet."""\n',
    "src/calc/point.py": ("from dataclasses import dataclass\n\n\n@dataclass\nclass Point:\n    x: int\n\n"
                          "    def far(self):\n        return self.x > 9\n"),
    "src/calc/outer.py": "def work():\n    return 1\n",
}
ADULT, TOTAL = ("src/calc/core.py", "is_adult", "def is_adult(age)"), ("src/calc/core.py", "total", "def total(a, b)")


def work(module: str) -> list[tuple[str, str, str]]:
    return [(f"src/calc/{module}.py", "work", "def work()")]


# name -> (the symbols its entry claims, and the test file's text)
FLAGGED = {
    "copy": ([ADULT], "from calc.core import is_adult\n\n\ndef own(age):\n    return age >= 18\n\n\n"
                      "def test_copy():\n    assert own(30) and is_adult\n"),
    "wide": ([("src/calc/wide.py", "price", "def price(amount, rate=1)")],
             "from calc.wide import price\n\n\ndef test_wide():\n    assert callable(price)\n"),
    "unused": ([("src/calc/unused.py", "Ledger", "class Ledger")], "def test_unused():\n    assert 1 + 1 == 2\n"),
}
RAN = {
    "thread": (work("thread"), "from threading import Thread\n\nfrom calc.thread import work\n\n\n"
                               "def test_thread():\n    found = []\n"
                               "    runner = Thread(target=lambda: found.append(work()))\n"
                               "    runner.start()\n    runner.join()\n    assert found == [1]\n"),
    "setup": (work("setup"), "import pytest\nfrom calc.setup import work\n\n\n@pytest.fixture\ndef made():\n"
                             "    return work()\n\n\ndef test_setup(made):\n    assert made == 1\n"),
    "lazy": (work("lazy"), "def test_lazy():\n    from calc.lazy import work\n    assert work() == 1\n"),
    "short": (work("short"), "from calc.short import work\n\n\ndef test_short():\n    assert work() == 1\n"),
}
UNPROVEN = {
    "child": (work("child"), "import os\nimport subprocess\nimport sys\nfrom pathlib import Path\n\n\n"
                             "def test_child():\n    src = str(Path(__file__).resolve().parents[1] / 'src')\n"
                             "    path = os.pathsep.join([src, os.environ.get('PYTHONPATH', '')])\n"
                             "    code = 'from calc.child import work; assert work() == 1'\n"
                             "    subprocess.run([sys.executable, '-c', code], check=True,\n"
                             "                   env=dict(os.environ, PYTHONPATH=path))\n"),
    "bare": (work("bare"), "import os\nimport subprocess\nimport sys\nfrom pathlib import Path\n\n\n"
                           "def test_bare():\n    src = str(Path(__file__).resolve().parents[1] / 'src')\n"
                           "    code = f'import sys; sys.path.append({src!r}); from calc.bare import work; assert work() == 1'\n"
                           "    bare = {k: v for k, v in os.environ.items() if k.upper() in ('SYSTEMROOT', 'PATH')}\n"
                           "    subprocess.run([sys.executable, '-c', code], check=True, env=bare)\n"),
    "boot": ([("src/calc/boot.py", "limit", "def limit()")],
             "def test_boot(monkeypatch):\n    from calc import boot\n\n"
             "    monkeypatch.setattr(boot, 'limit', lambda: 3)\n    assert boot.limit() == 3\n"),
    "swapped": (work("swapped"), "from calc.swapped import work\n\n\ndef test_swapped():\n    assert work() == 2\n"),
    "noted": (work("noted"), "from calc.noted import work\n\n\ndef test_noted():\n    assert work() is None\n"),
    "point": ([("src/calc/point.py", "Point", "class Point")],
              "from calc.point import Point\n\n\ndef test_point():\n    assert Point(3).x == 3\n"),
    "outer": (work("outer"), "def test_outer():\n    assert 1 + 1 == 2\n"),
}
BOTH = {"both": ([ADULT, TOTAL], "from calc.core import is_adult\n\n\ndef test_both():\n    assert is_adult(30)\n")}


def finished(tmp_path, monkeypatch, cases: dict, *options: str) -> tuple[Run, dict, str]:
    """A run of one test per case, T1 first, driven to DONE: the run, its report and its summary."""
    tests = [{"file": f"tests/test_{name}.py", "name": f"test_{name}", "stubs": stubs, "in_process": name != "outer"}
             for name, (stubs, _) in cases.items()]
    files = CODE | {f"tests/test_{name}.py": text for name, (_, text) in cases.items()}
    project, contract = project_with(tmp_path, files, tests, monkeypatch)
    code, out = ptm_cli("init", "r1", "--contract", str(contract), "--python", sys.executable)
    while code == 0 and ptm_state(project)["phase"] in ("INIT", "BASELINE", "MUTATION", "COMPARISON", "IMPROVEMENT", "FINAL"):
        code, out = ptm_cli(*options, "advance")
    assert code == 0 and ptm_state(project)["phase"] == "DONE", out
    return Run(run_folder(project)), json.loads((run_folder(project) / "report.json").read_text(encoding="utf-8")), out


def test_only_a_test_shown_not_to_run_its_code_is_named_and_every_unshown_claim_is_listed(tmp_path, monkeypatch):
    cases = FLAGGED | RAN | UNPROVEN | BOTH
    ids = {name: f"T{n}" for n, name in enumerate(cases, 1)}
    _, report, _ = finished(tmp_path, monkeypatch, cases)
    assert report["claims_not_run"] == [ids[name] for name in FLAGGED]
    assert [(c["test"], c["stub"]) for c in report["claims_unproven"]] == [
        *((ids[name], stubs[0][1]) for name, (stubs, _) in UNPROVEN.items()), (ids["both"], "total")]
    assert all(c["why"] for c in report["claims_unproven"])


@pytest.mark.parametrize("options", [(), ("--full",)], ids=["focused", "full"])
def test_a_named_test_still_runs_and_never_stops_the_run(tmp_path, monkeypatch, options):
    _, report, out = finished(tmp_path, monkeypatch, {"copy": FLAGGED["copy"], "both": BOTH["both"]}, *options)
    assert report["claims_not_run"] == ["T1"]
    assert report["final_checkpoint"]["tests"]["T1"]["verdict"] == "green"
    assert "Tests that never ran the code they claim to test: ['T1']." in out and "Claim not shown: T2 total" in out


def test_what_no_line_of_the_test_can_show_is_listed_not_named(tmp_path, monkeypatch):
    run, _, _ = finished(tmp_path, monkeypatch, {"copy": FLAGGED["copy"]})
    unmeasured = claims_of(run, {"T1": None}, {"T1": None})
    measured = run.state["coverage"]["checkpoint"]
    run.state["improvement"] = {"g1": {"test": "T1", "coverage": measured}}  # FINAL reused that coverage
    strengthened = report_of(run, [], [])
    run.state["improvement"] = {"g1": {"test": "T1", "coverage": measured - 1}}  # measured again since
    assert report_of(run, [], [])["claims_not_run"] == ["T1"]
    (run.project / "conftest.py").write_bytes(b"# coding: latin-1\n# \xe9\nimport subprocess\n")  # coverage never sees it
    run.state["deps"]["T1"].append("conftest.py")
    started = claims_of(run, {"T1": {}}, {"T1": {}})
    monkeypatch.setattr(run, "tests", lambda: [{"id": "T1", "stubs": []}])
    unclaimed = claims_of(run, {"T1": {}}, {"T1": {}})
    assert [(c["claims_not_run"], [u["stub"] for u in c["claims_unproven"]])
            for c in (unmeasured, strengthened, started, unclaimed)] == [*[([], ["is_adult"])] * 3, ([], [None])]
