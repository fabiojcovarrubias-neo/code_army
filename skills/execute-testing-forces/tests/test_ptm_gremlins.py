"""Classification of real Gremlins sessions by the kill guard's logs, per group (design §2.4, C1).

Each module fixture runs the real pytest-gremlins 1.15.1 on a tiny project with this skill's kill
guard loaded through PYTEST_ADDOPTS, exactly as a run loads it; nothing here builds a report or a
log by hand.
"""

from __future__ import annotations

import shutil

import pytest
from conftest import make_project, run_gremlins
from ptm_gremlins import Group, classify_session, merge_groups

LIMITS = {
    "src/calc/__init__.py": "",
    "src/calc/limits.py": "def low(x):\n    return x < 10\n\n\ndef high(x):\n    return x > 20\n",
    "tests/test_low.py": ("from calc.limits import low\n\n\ndef test_low_in():\n    assert low(3) is True\n\n\n"
                          "def test_low_out():\n    assert low(50) is False\n"),
    "tests/test_high.py": "from calc.limits import high\n\n\ndef test_high_in():\n    assert high(50) is True\n",
}
GROUP_A = Group("safe-in", {"tests/test_low.py::test_low_in": "T1", "tests/test_low.py::test_low_out": "T2"})
GROUP_B = Group("serial-in", {"tests/test_high.py::test_high_in": "T3"})
TARGETS = "src/calc/limits.py"


@pytest.fixture(scope="module")
def limits(tmp_path_factory):
    """Session A, then B, then A again from the cache, each group with its own store (C1)."""
    root = tmp_path_factory.mktemp("limits")
    project = make_project(root / "p", LIMITS)
    store_a, store_b = root / "killlog" / "safe-in", root / "killlog" / "serial-in"
    first_a = run_gremlins(project, list(GROUP_A.nodes), TARGETS, store_a)
    only_b = run_gremlins(project, list(GROUP_B.nodes), TARGETS, store_b)
    cached_a = run_gremlins(project, list(GROUP_A.nodes), TARGETS, store_a)
    return {"project": project, "root": root, "store_a": store_a, "store_b": store_b,
            "first_a": first_a, "only_b": only_b, "cached_a": cached_a}


def by_id(rows: list[dict]) -> dict[str, dict]:
    return {r["id"]: r for r in rows}


def low_gremlins(rows: list[dict]) -> dict[str, dict]:
    return {r["id"]: r for r in rows if r["line"] == 2}


def test_a_return_none_mutant_is_killed_by_every_failing_test_not_only_the_first(limits):
    a = classify_session(limits["first_a"], limits["store_a"], limits["project"], GROUP_A)
    assert a.errors == [] and a.repair == []
    to_none = [r for r in a.rows if r["line"] == 2 and r["description"] == "return value to None"]
    assert len(to_none) == 1
    assert to_none[0]["class"] == "killed"
    assert to_none[0]["killed_by"] == ["T1", "T2"]  # maxfail = 0 lifted Gremlins' -x


def test_kills_come_only_with_call_failures_and_survivors_have_empty_logs(limits):
    a = classify_session(limits["first_a"], limits["store_a"], limits["project"], GROUP_A)
    classes = {r["class"] for r in low_gremlins(a.rows).values()}
    assert classes <= {"killed", "survived"} and "killed" in classes
    high = [r for r in a.rows if r["line"] == 6]  # not covered by group A: a vacuous survivor (F17)
    assert high and all(r["class"] == "survived" and r["killed_by"] == [] for r in high)


def test_cached_rows_of_a_group_are_classified_from_that_groups_own_store(limits):
    first = classify_session(limits["first_a"], limits["store_a"], limits["project"], GROUP_A)
    again = classify_session(limits["cached_a"], limits["store_a"], limits["project"], GROUP_A)
    assert all("selected_tests" not in r for r in limits["cached_a"]["results"])  # every row cached
    assert again.errors == [] and again.repair == []
    assert by_id(again.rows) == by_id(first.rows)


def test_a_log_written_by_another_groups_execution_is_never_evidence(limits):
    """The single shared store of revision 3: group B ran last, so its logs replaced A's."""
    shared = limits["root"] / "killlog" / "shared"
    shutil.copytree(limits["store_a"], shared)
    for log in limits["store_b"].iterdir():
        shutil.copy(log, shared / log.name)
    first = by_id(classify_session(limits["first_a"], limits["store_a"], limits["project"], GROUP_A).rows)
    mixed = classify_session(limits["cached_a"], shared, limits["project"], GROUP_A)
    assert mixed.errors == []
    assert sorted(mixed.repair) == sorted(r["gremlin_id"] for r in limits["cached_a"]["results"])
    assert all(by_id(mixed.rows)[i] == first[i] for i in by_id(mixed.rows))


def test_a_fresh_row_without_a_log_fails_the_gate(limits, tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    out = classify_session(limits["first_a"], empty, limits["project"], GROUP_A)
    assert out.rows == [] and out.repair == []
    assert len(out.errors) == len(limits["first_a"]["results"])


def test_a_fresh_row_is_never_judged_by_a_log_of_another_selection(limits, tmp_path):
    """Logs of a one-node execution stay in the store; a later session's guard did not load."""
    project = tmp_path / "copy"
    shutil.copytree(limits["project"], project)
    store = tmp_path / "killlog"
    run_gremlins(project, ["tests/test_low.py::test_low_in"], TARGETS, store, extra=("--gremlin-workers=4",))
    report = run_gremlins(project, list(GROUP_A.nodes), TARGETS, store, extra=("--gremlin-workers=4",),
                          guard=False)
    out = classify_session(report, store, project, GROUP_A)
    assert out.rows == [] and len(out.errors) == len(report["results"])


def test_a_mutant_whose_process_dies_early_is_never_judged_by_its_earlier_log(tmp_path):
    """The same selection of unchanged test files, so only the log's age tells the two runs apart."""
    project, store = make_project(tmp_path / "p", LIMITS), tmp_path / "killlog"
    first = run_gremlins(project, list(GROUP_A.nodes), TARGETS, store, extra=("--gremlin-workers=4",))
    assert any(r["class"] == "killed" for r in classify_session(first, store, project, GROUP_A).rows)
    (project / "conftest.py").write_text(
        "import os\n\nif os.environ.get('ACTIVE_GREMLIN'):\n    os._exit(1)\n", encoding="utf-8")
    logs = sorted(store.glob("*.json"))
    died = run_gremlins(project, list(GROUP_A.nodes), TARGETS, store, extra=("--gremlin-workers=4",))
    out = classify_session(died, store, project, GROUP_A)
    assert out.rows == [] and len(out.errors) == len(died["results"])
    assert sorted(store.glob("*.json")) == logs  # none vanishes under the session's progress reading


def test_a_log_whose_test_file_changed_is_not_valid(limits, tmp_path):
    project = tmp_path / "copy"
    shutil.copytree(limits["project"], project)
    test_file = project / "tests" / "test_low.py"
    test_file.write_text(test_file.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    out = classify_session(limits["cached_a"], limits["store_a"], project, GROUP_A)
    assert out.rows == [] and len(out.repair) == len(limits["cached_a"]["results"])


def test_split_groups_merge_kills_before_vacuous_survivors(limits):
    a = classify_session(limits["first_a"], limits["store_a"], limits["project"], GROUP_A)
    b = classify_session(limits["only_b"], limits["store_b"], limits["project"], GROUP_B)
    merged = by_id(merge_groups({"safe-in": a.rows, "serial-in": b.rows}))
    b_rows = by_id(b.rows)
    for gremlin_id, row in by_id(a.rows).items():
        if row["line"] == 6 and b_rows[gremlin_id]["class"] == "killed":
            assert merged[gremlin_id]["class"] == "killed"
            assert merged[gremlin_id]["killed_by"] == ["T3"]
        if row["line"] == 2:
            assert merged[gremlin_id]["class"] == row["class"]
            assert merged[gremlin_id]["groups"]["serial-in"]["class"] == "survived"
    assert any(m["class"] == "killed" and m["line"] == 6 for m in merged.values())


INFRA = {
    "src/calc/__init__.py": "",
    "src/calc/seed.py": "def seed():\n    return 1 + 1\n",
    "src/calc/logic.py": "def both(a, b):\n    return a and not b  # gremlin: pardon[equivalent] fixture\n",
    "tests/test_seed.py": (
        "import pytest\nfrom calc.seed import seed\n\n\n@pytest.fixture\ndef base():\n"
        "    if seed() != 2:\n        raise RuntimeError('fixture setup broke')\n    return 5\n\n\n"
        "def test_uses_fixture(base):\n    assert base == 5\n\n\n"
        "def test_seed_value():\n    assert seed() == 2\n"),
    "tests/test_setup_only.py": (
        "import pytest\nfrom calc.seed import seed\n\n\n@pytest.fixture\ndef base():\n"
        "    if seed() != 2:\n        raise RuntimeError('fixture setup broke')\n    return 5\n\n\n"
        "@pytest.mark.parametrize('n', [1, 2])\ndef test_only_setup(base, n):\n    assert base == 5\n"),
    "tests/test_other.py": "def test_other():\n    assert 1 + 1 == 2\n",
}
SEED = Group("safe-in", {"tests/test_seed.py::test_uses_fixture": "T1", "tests/test_seed.py::test_seed_value": "T2"})
SETUP = Group("safe-in", {"tests/test_setup_only.py::test_only_setup": "T3"})
OTHER = Group("serial-in", {"tests/test_other.py::test_other": "T4"})


@pytest.fixture(scope="module")
def infra(tmp_path_factory):
    root = tmp_path_factory.mktemp("infra")
    project = make_project(root / "p", INFRA)
    mixed = run_gremlins(project, list(SEED.nodes), "src/calc/seed.py,src/calc/logic.py", root / "kl-seed")
    setup = run_gremlins(project, list(SETUP.nodes), "src/calc/seed.py", root / "kl-setup",
                         extra=("--gremlin-workers=4",))
    other = run_gremlins(project, list(OTHER.nodes), "src/calc/seed.py", root / "kl-other",
                         extra=("--gremlin-workers=4",))
    return {"project": project, "root": root, "mixed": mixed, "setup": setup, "other": other}


def test_a_failure_only_in_fixture_setup_is_an_error_never_a_kill(infra):
    statuses = {r["status"] for r in infra["setup"]["results"]}
    assert statuses == {"error"}  # the guard exited 3: no failure ran in `call`
    out = classify_session(infra["setup"], infra["root"] / "kl-setup", infra["project"], SETUP)
    assert {r["class"] for r in out.rows} == {"invalid"} and all(r["killed_by"] == [] for r in out.rows)


def test_a_setup_failure_beside_a_call_failure_is_an_infra_cell(infra):
    out = classify_session(infra["mixed"], infra["root"] / "kl-seed", infra["project"], SEED)
    seeds = [r for r in out.rows if r["file"] == "src/calc/seed.py"]
    assert seeds and all(r["class"] == "killed" for r in seeds)
    assert all(r["killed_by"] == ["T2"] and r["infra_in"] == ["T1"] for r in seeds)


def test_a_pardoned_mutant_is_reported_as_pardoned(infra):
    out = classify_session(infra["mixed"], infra["root"] / "kl-seed", infra["project"], SEED)
    logic = [r for r in out.rows if r["file"] == "src/calc/logic.py"]
    assert logic and {r["class"] for r in logic} == {"pardoned"}


def test_merge_puts_a_kill_before_an_invalid_cell_and_an_invalid_cell_before_a_vacuous_survivor(infra):
    project, root = infra["project"], infra["root"]
    setup = classify_session(infra["setup"], root / "kl-setup", project, SETUP).rows
    mixed = [r for r in classify_session(infra["mixed"], root / "kl-seed", project, SEED).rows
             if r["file"] == "src/calc/seed.py"]
    other = classify_session(infra["other"], root / "kl-other", project, OTHER).rows
    assert {r["class"] for r in setup} == {"invalid"} and {r["class"] for r in other} == {"survived"}
    killed = by_id(merge_groups({"g-setup": setup, "g-mixed": mixed}))
    assert {m["class"] for m in killed.values()} == {"killed"}
    assert all(m["killed_by"] == ["T2"] for m in killed.values())
    unresolved = by_id(merge_groups({"g-setup": setup, "g-other": other}))
    assert set(unresolved) == {r["id"] for r in setup}
    assert {m["class"] for m in unresolved.values()} == {"invalid"}


# ---------------------------------------------------------------- WP-mut: the idle cut and the tree kill (M3)


HANG = {
    "src/loop/__init__.py": "",
    # `i + 1` to `i - 1` never ends: Gremlins mutates binary operators, not `+=` (operators/arithmetic.py)
    "src/loop/core.py": ("def count(n):\n    i = 0\n    while i < n:\n        i = i + 1\n    return i\n\n\n"
                         "def twice(n):\n    j = 0\n    while j < n:\n        j = j + 2\n    return j\n"),
    "tests/test_count.py": "from loop.core import count\n\n\ndef test_count():\n    assert count(3) == 3\n",
    "tests/test_twice.py": "from loop.core import twice\n\n\ndef test_twice():\n    assert twice(4) == 4\n",
}
HUNG_LIMIT = 20  # seconds per mutant: at 8, a loaded machine made Gremlins call the hung mutants `error`


def session_of(project, nodes: dict[str, str], targets: str, limit: int, idle_limit: int, tmp_path):
    import sys

    from ptm_gremlins import Group, run_session, session_command

    group = Group("safe-in", nodes)
    command = session_command(sys.executable, project, group, targets, 2, False, mutant_limit=limit,
                              coverage_limit=120)
    return run_session(command, project, tmp_path / "killlog", tmp_path / "session-1.out",
                       idle_limit=idle_limit, test_order={"plugin": None, "seed": None})


@pytest.mark.serial_timing  # parallel load made it flaky (`0 >= 2`)
def test_a_valid_session_with_hung_mutants_is_not_cut_at_twice_its_limit(tmp_path):
    """Gremlins confirms hung mutants one at a time after its pool, printing nothing (verdicts.py
    solo and unmutated runs); every finished test beats the kill guard's heartbeat, so the session
    stays alive although no kill log and no output line appear for longer than 2 x the limit."""
    project = make_project(tmp_path / "hang", HANG)
    nodes = {"tests/test_count.py::test_count": "T1", "tests/test_twice.py::test_twice": "T2"}
    session = session_of(project, nodes, "src/loop/core.py", HUNG_LIMIT, 2 * HUNG_LIMIT, tmp_path)
    assert session.exit_code in (0, 1), session.output[-2000:]
    assert session.report is not None
    statuses = [r["status"] for r in session.report["results"]]
    # the observed statuses go in the message: a failure shows what Gremlins called the hung mutants
    assert statuses.count("timeout") >= 2, f"statuses {statuses}; output:\n{session.output[-3000:]}"


CHILD = {
    "src/calc/__init__.py": "",
    "src/calc/core.py": "def one():\n    return 1\n",
    "tests/test_child.py": (
        "import subprocess, sys, time\nfrom pathlib import Path\nfrom calc.core import one\n\n\n"
        "def test_child():\n"
        "    child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(600)'])\n"
        "    with open(Path(__file__).parent.parent / 'children.txt', 'a') as pids:\n"
        "        pids.write(f'{child.pid}\\n')\n"
        "    time.sleep(600)\n    assert one() == 1\n"),
}


def alive(pid: int) -> bool:
    import os
    import subprocess
    import sys

    if sys.platform == "win32":
        listed = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True)
        return str(pid) in listed.stdout
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


# Seconds without progress before the child project is cut: long enough that a loaded machine's
# start-up (under 6 concurrent sessions it outlasted 5 s) never cuts it before `test_child` starts,
# short enough to stay quick, since the session is silent once the child sleeps (review_1 m-2).
TREE_IDLE_LIMIT = 30


def test_a_session_without_progress_is_cut_and_its_whole_process_tree_ends(tmp_path):
    import time

    project = make_project(tmp_path / "child", CHILD)
    session = session_of(project, {"tests/test_child.py::test_child": "T1"}, "src/calc/core.py", 300,
                         TREE_IDLE_LIMIT, tmp_path)
    assert session.exit_code is None and session.report is None
    kept = (tmp_path / "session-1.out").read_text(encoding="utf-8")
    assert kept.rstrip().endswith(f"cut short after {TREE_IDLE_LIMIT}s with no progress")
    pids = [int(line) for line in (project / "children.txt").read_text(encoding="utf-8").split()]
    assert pids
    deadline = time.monotonic() + 5
    while any(alive(p) for p in pids) and time.monotonic() < deadline:
        time.sleep(0.25)
    assert not any(alive(p) for p in pids)



class UnendingSession:
    """A session process its tree kill cannot end (taskkill refused, say): it never exits, and
    every wait for it that has a bound times out. A wait without a bound would never return; it
    raises HangingWait instead, so the test fails rather than hangs."""

    pid = 4242

    def __init__(self, *args, **kwargs):
        pass

    def poll(self):
        return None

    def wait(self, timeout=None):
        import subprocess

        if timeout is None:
            raise HangingWait
        raise subprocess.TimeoutExpired("gremlins session", timeout)


class HangingWait(Exception):
    """An unbounded wait on a process that never ends: in a run it would hang `advance` forever."""


def test_a_session_its_tree_kill_cannot_end_fails_with_a_typed_error_instead_of_hanging(tmp_path, monkeypatch):
    import subprocess

    import ptm_gremlins

    monkeypatch.setattr(ptm_gremlins.subprocess, "Popen", UnendingSession)
    monkeypatch.setattr(ptm_gremlins.subprocess, "run",
                        lambda command, **kwargs: subprocess.CompletedProcess(command, 1, "", "Access is denied."))
    monkeypatch.setattr(ptm_gremlins.os, "killpg", lambda pid, sig: None, raising=False)
    monkeypatch.setattr(ptm_gremlins, "POLL_SECONDS", 0)
    with pytest.raises(ptm_gremlins.SessionKillFailure):
        ptm_gremlins.run_session(["gremlins"], tmp_path, tmp_path / "killlog", tmp_path / "session-1.out",
                                 idle_limit=0, test_order={"plugin": None, "seed": None})


# ---------------------------------------------------------------- WP-lean hand-off: lean parallel safety


def lean_tests(determined: bool) -> list[dict]:
    """The tests of a `lean-tests/1` contract from deploy-testing-forces' own build_contract, with
    the lean evaluation's `determined_by` on each parallel determination or without it (a pre-fix
    contract)."""
    from lt_contract import build_contract
    from test_ptm_lean import evaluation, row

    state = {"run_id": "r1", "spec": "spec.md", "spec_sha256": "0" * 64, "hypothesis_version": "6.148.7"}
    tests = build_contract(state, evaluation(), [row("T1", "R1"), row("T2", "R2")])["tests"]  # no shared state
    for test in tests:
        test["forces"]["parallel"].pop("determined_by", None)
        if determined:
            test["forces"]["parallel"]["determined_by"] = "lean evaluation"
    return tests


def test_a_lean_test_without_a_determined_parallel_setting_runs_in_the_serial_group():
    from ptm_gremlins import groups_of

    assert [g.key for g in groups_of(lean_tests(determined=False))] == ["serial-in"]


def test_a_lean_test_with_a_determined_parallel_setting_and_no_resource_is_mutant_parallel_safe():
    from ptm_gremlins import groups_of

    assert [g.key for g in groups_of(lean_tests(determined=True))] == ["safe-in"]


def test_a_testing_forces_test_keeps_todays_rule(tmp_path, monkeypatch):
    import json

    from conftest import pass1_contract
    from ptm_gremlins import groups_of

    files = {"src/calc/__init__.py": "", "src/calc/core.py": "def one():\n    return 1\n",
             "tests/test_one.py": "def test_one():\n    pass\n"}
    project = make_project(tmp_path / "tf", files)
    contract = pass1_contract(project, [{"file": "tests/test_one.py", "name": "test_one",
                                         "stubs": [("src/calc/core.py", "one", "def one()")]}], monkeypatch)
    tests = json.loads(contract.read_text(encoding="utf-8"))["tests"]
    assert "determined_by" not in tests[0]["forces"]["parallel"]
    assert [g.key for g in groups_of(tests)] == ["safe-in"]
