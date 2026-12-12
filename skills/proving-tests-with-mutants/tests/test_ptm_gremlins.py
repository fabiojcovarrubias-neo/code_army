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
