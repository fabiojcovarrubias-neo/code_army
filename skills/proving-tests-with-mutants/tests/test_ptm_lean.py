"""Pass 2 on a writing-lean-tests contract (`lean-tests/1`, design P1, P3, P4, P7, P8): accepted at
INIT, its `test_deps` versions required, improvement scoped to high-risk coverage, tests that kill
nothing reported, and the lean run folder and Hypothesis cache never mirrored.

The lean contract is built by writing-lean-tests' own `build_contract` (its production path); only
its evaluation and rows are written here, as the lean evaluator and author would.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from conftest import make_project, ptm_cli
from ptm_compare import improvement_items, out_of_scope_survivors
from ptm_concurrent import sync_mirror
from ptm_final import tests_without_kills as killless  # a `tests` name pytest would collect
from ptm_gremlins import merge_groups
from ptm_run import Run, contract_errors, dependency_errors, write_json

LEAN_SCRIPTS = Path(__file__).resolve().parents[2] / "writing-lean-tests" / "scripts"
if str(LEAN_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(LEAN_SCRIPTS))

from lt_contract import build_contract  # noqa: E402

SIGNATURE = "def split_bill(total_cents, people)"
STUB = {"path": "src/billing/split.py", "symbol": "split_bill", "signature": SIGNATURE}
SEAM = {"name": "billing.split.split_bill", **STUB}
RISKS = {"R1": "high", "R2": "medium", "R3": "low"}


def evaluation() -> dict:
    rules = [{"id": r, "statement": f"rule {r}", "source": "spec.md", "risk": risk,
              "risk_reason": "why", "budget": {"high": 2}.get(risk, 1)} for r, risk in RISKS.items()]  # noqa: E501
    return {"round": 1, "rules": rules, "seams": [SEAM], "boundaries": [], "open_questions": []}


def row(test_id: str, rule: str) -> dict:
    return {"id": test_id, "rules": [rule], "kind": "table", "seam": SEAM["name"],
            "given": "g", "when": "w", "then": "t", "anti_gaming": "a", "boundaries": [],
            "test_file": f"tests/test_{test_id.lower()}.py", "test_name": f"test_{test_id.lower()}",
            "stubs": [STUB], "in_process": True}


def lean_contract() -> dict:
    state = {"run_id": "r1", "spec": "spec.md", "spec_sha256": "0" * 64, "hypothesis_version": "6.148.7"}  # noqa: E501
    return build_contract(state, evaluation(), [row("T1", "R1"), row("T2", "R2"), row("T3", "R3")])


def lean_run(tmp_path: Path, contract: dict, added: list[dict] = ()) -> Run:
    folder = tmp_path / ".proving_tests" / "r1"
    write_json(folder / "contract.json", dict(contract, added_tests=list(added)))
    write_json(folder / "state.json", {"project": tmp_path.as_posix()})
    return Run(folder)


def mutant(gremlin: str, covering: list[str] | None, killed_by=(), cls="survived") -> dict:
    return {"id": gremlin, "file": "src/billing/split.py", "line": int(gremlin[1:]),
            "class": cls, "covering": covering, "killed_by": list(killed_by)}


NO_COMPARISON = {"results": []}


def test_p1_a_lean_contract_is_a_pass_one_contract():
    assert contract_errors(lean_contract()) == []
    assert contract_errors(dict(lean_contract(), schema="lean-tests/2")) != []


@pytest.mark.parametrize("deps", [{}, None, {"pytest": "9.0"}, ["hypothesis"], {"hypothesis": 6}])
def test_p7_a_lean_contract_must_pin_hypothesis_in_test_deps(deps):
    contract = lean_contract()
    if deps is None:
        del contract["test_deps"]
    else:
        contract["test_deps"] = deps
    assert any("test_deps" in e for e in contract_errors(contract))


def test_p3_a_lean_run_improves_only_survivors_a_high_risk_test_covers(tmp_path):
    run = lean_run(tmp_path, lean_contract(), added=[dict(row("A1", "R3"), forces={})])
    mutants = [mutant("g1", ["T1"]), mutant("g2", ["T3"]), mutant("g3", ["T2", "T3"]),
               mutant("g4", []), mutant("g5", None), mutant("g6", ["A1"]),
               mutant("g7", ["T3", "T1"]), mutant("g8", ["T1"], ["T1"], cls="killed")]
    items = improvement_items(run, mutants, NO_COMPARISON)
    assert sorted(items) == ["g1", "g4", "g5", "g6", "g7"]
    assert out_of_scope_survivors(run, mutants) == ["g2", "g3"]


def test_p3_a_testing_forces_run_still_improves_every_survivor(tmp_path):
    contract = dict(lean_contract(), schema="testing-forces/1")
    run = lean_run(tmp_path, contract)
    mutants = [mutant("g1", ["T1"]), mutant("g2", ["T3"])]
    assert sorted(improvement_items(run, mutants, NO_COMPARISON)) == ["g1", "g2"]
    assert out_of_scope_survivors(run, mutants) == []


def test_p4_tests_that_kill_no_final_mutant_are_reported(tmp_path):
    run = lean_run(tmp_path, lean_contract(), added=[dict(row("A1", "R3"), forces={})])
    final = [mutant("g1", ["T1"], ["T1"], cls="killed"), mutant("g2", ["T3"], ["A1", "T1"], "killed"),  # noqa: E501
             mutant("g3", ["T2"])]
    assert killless(run, final) == ["T2", "T3"]


def test_p7_each_test_dependency_must_import_at_its_recorded_version():
    """In the interpreter running this suite: pytest at its real version passes, a wrong version
    and a missing package refuse (the distribution and import names agree for both)."""
    assert dependency_errors(sys.executable, {"pytest": pytest.__version__}) == []
    assert any("pytest" in e for e in dependency_errors(sys.executable, {"pytest": "0.0.1"}))
    assert any("no_such_package_x" in e
               for e in dependency_errors(sys.executable, {"no_such_package_x": "1.0"}))


def test_p7_a_missing_interpreter_is_a_refusal_not_a_crash(tmp_path):
    errors = dependency_errors(str(tmp_path / "no-python.exe"), {"hypothesis": "6.148.7"})
    assert errors and "hypothesis" in errors[0]


def test_p7_a_contract_without_test_deps_needs_nothing():
    assert dependency_errors("unused", {}) == []


def test_p8_lean_runs_and_the_hypothesis_cache_never_enter_a_mirror(tmp_path):
    project = make_project(tmp_path / "p", {"src/billing/split.py": "X = 1\n",
                                           ".lean_tests/r1/state.json": "{}",
                                           ".hypothesis/constants/a": "x",
                                           "tests/.hypothesis/b": "x"})
    mirror = tmp_path / "mirror"
    sync_mirror(project, mirror)
    assert (mirror / "src" / "billing" / "split.py").is_file()
    assert not (mirror / ".lean_tests").exists()
    assert not (mirror / ".hypothesis").exists()
    assert not (mirror / "tests" / ".hypothesis").exists()


def test_p7_init_refuses_a_lean_contract_whose_dependency_is_not_installed(tmp_path, monkeypatch):
    project = make_project(tmp_path / "p", {"src/billing/split.py": "X = 1\n"})
    contract = dict(lean_contract(), test_deps={"hypothesis": "6.148.7", "no_such_package_x": "1.0"})  # noqa: E501
    write_json(project / "test_contract.json", contract)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(project))
    code, out = ptm_cli("init", "r1", "--contract", str(project / "test_contract.json"),
                        "--python", sys.executable)
    assert code == 1 and "no_such_package_x" in out, out
    assert not (project / ".proving_tests" / "r1").exists()


def test_p3_a_null_or_unknown_risk_counts_as_high(tmp_path):
    rows = [dict(row("A1", "R3"), forces={}, risk=None), dict(row("A2", "R3"), forces={}, risk="High")]  # noqa: E501
    run = lean_run(tmp_path, lean_contract(), added=rows)
    mutants = [mutant("g1", ["A1", "T3"]), mutant("g2", ["A2"]), mutant("g3", ["T9"])]
    assert sorted(improvement_items(run, mutants, NO_COMPARISON)) == ["g1", "g2", "g3"]


def test_p3_coverage_partly_unknown_after_the_group_merge_stays_in_scope(tmp_path):
    """Built through pass 2's own merge: one in-process cell covered by a low test, one
    out-of-process cell whose coverage is unknown (a high-risk test may run there)."""
    run = lean_run(tmp_path, lean_contract())
    cell = {"id": "g1", "file": "src/billing/split.py", "line": 3, "operator": "o",
            "description": "d", "class": "survived", "killed_by": [], "infra_in": [],
            "tests_sha": None}
    merged = merge_groups({"safe": [dict(cell, covering=["T3"])],
                           "unsafe": [dict(cell, covering=None)]})
    assert improvement_items(run, merged, NO_COMPARISON) == ["g1"]
    assert out_of_scope_survivors(run, merged) == []
