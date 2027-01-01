"""Pass 2 on a deploy-testing-forces contract (`lean-tests/1`, design P1, P3, P4, P7, P8): accepted
at INIT, its `test_deps` versions required, improvement scoped to high-risk coverage, tests that
kill nothing reported, and the lean run folder and Hypothesis cache never mirrored.

The lean contract is built by deploy-testing-forces' own `build_contract` (its production path);
only its evaluation and rows are written here, as the lean evaluator and author would.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import ptm_baseline
import pytest
from conftest import make_project, ptm_cli
from ptm_compare import claimed_spans, improvement_items, out_of_scope_survivors
from ptm_concurrent import sync_mirror
from ptm_final import tests_without_kills as killless  # a `tests` name pytest would collect
from ptm_gremlins import merge_groups
from ptm_run import Run, contract_errors, dependency_errors, write_json
from tf_loop import GateError

LEAN_SCRIPTS = Path(__file__).resolve().parents[2] / "deploy-testing-forces" / "scripts"
if str(LEAN_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(LEAN_SCRIPTS))

from lt_contract import build_contract  # noqa: E402

SIGNATURE = "def split_bill(total_cents, people)"
STUB = {"path": "src/billing/split.py", "symbol": "split_bill", "signature": SIGNATURE}
SEAM = {"name": "billing.split.split_bill", **STUB, "resources": []}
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


# ---------------------------------------------------------------- the improvement scope (D19)


def p3_run(tmp_path: Path, scope) -> tuple[Run, list[dict]]:
    """The P3 survivors (g1..g7 survived, g8 killed) on a lean run whose state records `scope`."""
    run = lean_run(tmp_path, lean_contract(), added=[dict(row("A1", "R3"), forces={})])
    run.state["improvement_scope"] = scope
    mutants = [mutant("g1", ["T1"]), mutant("g2", ["T3"]), mutant("g3", ["T2", "T3"]),
               mutant("g4", []), mutant("g5", None), mutant("g6", ["A1"]),
               mutant("g7", ["T3", "T1"]), mutant("g8", ["T1"], ["T1"], cls="killed")]
    return run, mutants


def test_scope_all_improves_every_survivor_whatever_its_risk(tmp_path):
    run, mutants = p3_run(tmp_path, "all")
    assert sorted(improvement_items(run, mutants, NO_COMPARISON)) == ["g1", "g2", "g3", "g4", "g5", "g6", "g7"]
    assert out_of_scope_survivors(run, mutants) == []


@pytest.mark.parametrize("scope", [None, "", "ALL", "everything"])
def test_an_unknown_scope_in_state_refuses_never_falls_back(tmp_path, scope):
    run, mutants = p3_run(tmp_path, scope)
    with pytest.raises(GateError):
        improvement_items(run, mutants, NO_COMPARISON)
    with pytest.raises(GateError):
        out_of_scope_survivors(run, mutants)


CALC = "def is_adult(age):\n    return age >= 18\n\n\ndef total(a, b):\n    return a + b\n"
CALC_TESTS = {
    "tests/__init__.py": "",
    "tests/test_adult.py": "from calc.core import is_adult\n\n\ndef test_adult():\n    assert is_adult(30) is True\n",
    "tests/test_total.py": "from calc.core import total\n\n\ndef test_total():\n    assert total(2, 3) == 5\n",
}


def calc_lean_contract(adult_risk: str = "low") -> dict:
    """The weak-adult calc project's lean contract: T1 (test_adult) at `adult_risk`, T2 (test_total)
    medium."""
    import hypothesis

    stubs = {"adult": {"path": "src/calc/core.py", "symbol": "is_adult", "signature": "def is_adult(age)"},
             "total": {"path": "src/calc/core.py", "symbol": "total", "signature": "def total(a, b)"}}
    seams = [{"name": f"calc.core.{s['symbol']}", **s, "resources": []} for s in stubs.values()]
    rules = [{"id": rule, "statement": f"rule {rule}", "source": "spec.md", "risk": risk,
              "risk_reason": "why", "budget": 1}
             for rule, risk in (("R1", adult_risk), ("R2", "medium"))]
    rows = [{"id": test_id, "rules": [rule], "kind": "table", "seam": f"calc.core.{stub['symbol']}",
             "given": "g", "when": "w", "then": "t", "anti_gaming": "a", "boundaries": [],
             "test_file": f"tests/test_{name}.py", "test_name": f"test_{name}", "stubs": [stub],
             "in_process": True}
            for test_id, rule, name, stub in (("T1", "R1", "adult", stubs["adult"]),
                                              ("T2", "R2", "total", stubs["total"]))]
    state = {"run_id": "lt1", "spec": "spec.md", "spec_sha256": "0" * 64,
             "hypothesis_version": hypothesis.__version__}
    evaluation_doc = {"round": 1, "rules": rules, "seams": seams, "boundaries": [], "open_questions": []}
    return build_contract(state, evaluation_doc, rows)


def scoped_lean_project(tmp_path: Path, monkeypatch, scope: str, core: str = CALC,
                        contract: dict | None = None) -> Path:
    """A lean run of the calc project (`core` as src/calc/core.py) initialised with
    `--improvement-scope <scope>`, advanced to IMPROVEMENT through the run's own commands."""
    from conftest import ptm_state

    project = make_project(tmp_path / "p", {"src/calc/__init__.py": "", "src/calc/core.py": core,
                                           "spec.md": "# Spec\n", **CALC_TESTS})
    write_json(project / "test_contract.json", contract or calc_lean_contract())
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(project))
    code, out = ptm_cli("init", "r1", "--contract", str(project / "test_contract.json"),
                        "--python", sys.executable, "--improvement-scope", scope, "--mutants", "all")
    assert code == 0, out
    while ptm_state(project)["phase"] in ("BASELINE", "MUTATION", "COMPARISON"):
        code, out = ptm_cli("advance")
        assert code == 0, out
    assert ptm_state(project)["phase"] == "IMPROVEMENT"
    return project


def read_doc(project: Path, name: str) -> dict:
    import json

    return json.loads((project / ".proving_tests" / "r1" / name).read_text(encoding="utf-8"))


def survived_ids(project: Path, name: str) -> list[str]:
    return sorted(m["id"] for m in read_doc(project, name)["mutants"] if m["class"] == "survived")


def finish_run(project: Path) -> str:
    from conftest import ptm_state

    out = ""
    while ptm_state(project)["phase"] in ("IMPROVEMENT", "FINAL"):
        code, out = ptm_cli("advance")
        assert code == 0, out
    assert ptm_state(project)["phase"] == "DONE"
    return out


def close_items(project: Path) -> str:
    """The first item closed as `unspecified`, every other as `equivalent`, by audited triage."""
    from conftest import ptm_state
    from test_ptm_improve import triage

    first = True
    while ptm_state(project)["phase"] == "IMPROVEMENT":
        if ptm_state(project)["item"] is None:
            assert ptm_cli("advance")[0] == 0
            continue
        verdict = "unspecified" if first else "equivalent"
        code, out = triage(project, verdict, **({"for_test": None} if first else {}))
        assert code == 0, out
        first = False
    return finish_run(project)


def test_a_lean_run_under_scope_risk_reports_its_low_risk_survivors_out_of_scope(tmp_path, monkeypatch):
    from conftest import ptm_state

    project = scoped_lean_project(tmp_path, monkeypatch, "risk")
    assert ptm_state(project)["improvement_items"] == []
    out = finish_run(project)
    report = read_doc(project, "report.json")
    final_survivors = survived_ids(project, "mutants-final.json")
    assert final_survivors and report["improvement_scope"] == "risk"
    assert report["out_of_scope_survivors"] == final_survivors
    assert report["closed_unspecified"] == []
    assert "Improvement scope: risk" in out and "Closed as unspecified: 0" in out


def test_a_lean_run_under_scope_all_improves_and_reports_every_survivor(tmp_path, monkeypatch):
    """Under `all` an `unspecified` survivor never closes (D20, the human's ruling of 2026-12-14),
    so every item here closes `equivalent` and the run still reaches DONE with no spec gap."""
    from conftest import ptm_state
    from test_ptm_improve import close_every_item

    project = scoped_lean_project(tmp_path, monkeypatch, "all")
    items = ptm_state(project)["improvement_items"]
    assert items and sorted(items) == survived_ids(project, "mutants.json")
    close_every_item(project)
    out = finish_run(project)
    report = read_doc(project, "report.json")
    assert report["improvement_scope"] == "all" and report["out_of_scope_survivors"] == []
    closed = {c["item"]: c["verdict"] for c in report["closed"]}
    assert set(survived_ids(project, "mutants-final.json")) <= set(closed)
    assert set(closed.values()) == {"equivalent"} and report["closed_unspecified"] == []
    assert "Improvement scope: all" in out and "Closed as unspecified: 0" in out


# ---------------------------------------------------------------- measured covering (D18)

# The seams are is_adult and total. Each line's place under D18's rule (T1 test_adult high risk,
# T2 test_total medium; neither test calls anything but its own seam):
MEASURED_CORE = (
    "def is_adult(age):\n"                       # 1
    "    if age < 0:\n"                          # 2  reached by T1 (high): an item
    "        return age - 1\n"                   # 3  unreached, inside a seam: an item
    "    return floor_of(age) >= 18\n"           # 4  reached by T1 (high): an item
    "\n\n"
    "def adult_after(age, years):\n"             # 7
    "    if is_adult(age):\n"                    # 8  unreached, a direct caller of a seam: an item
    "        return years - 1\n"                 # 9
    "    return years + 1\n"                     # 10
    "\n\n"
    "def in_two_years(age):\n"                   # 13
    "    return adult_after(age, 2) * 3\n"       # 14 unreached, calls a seam's caller: an item
    "\n\n"
    "def total(a, b):\n"                         # 17
    "    return floor_of(a) + b if a >= 0 else 0\n"  # 18 reached by T2 (medium) only: out of scope
    "\n\n"
    "def doubled(x):\n"                          # 21
    "    return x * 2\n"                         # 22 unreached, outside every claimed function: out
    "\n\n"
    "def floor_of(x):\n"                         # 25
    "    return x if x > -100 else 0\n"          # 26 reached by T1 (high) and T2 (medium): an item
)
ITEM_LINES = {2, 3, 4, 8, 9, 10, 14, 26}
OUT_LINES = {18, 22}


@pytest.fixture(scope="module")
def measured_run(tmp_path_factory):
    """One lean run of MEASURED_CORE under `--improvement-scope risk`, built through the run's own
    commands to IMPROVEMENT (real per-test measurement, D23, and real Gremlins sessions); a test
    that edits its files or contract restores them byte for byte."""
    with pytest.MonkeyPatch.context() as patch:
        cpus = os.cpu_count() or 1
        patch.setattr(ptm_baseline, "cpu_reading", lambda: (cpus, float(cpus)))
        project = scoped_lean_project(tmp_path_factory.mktemp("measured"), patch, "risk",
                                      core=MEASURED_CORE, contract=calc_lean_contract("high"))
        yield project


def survivors_on(project: Path, lines: set[int]) -> set[str]:
    rows = read_doc(project, "mutants.json")["mutants"]
    return {m["id"] for m in rows if m["class"] == "survived" and m["line"] in lines}


def measured_mutants(project: Path) -> tuple[Run, list[dict]]:
    return Run(project / ".proving_tests" / "r1"), read_doc(project, "mutants.json")["mutants"]


def test_d18_survivors_are_scoped_by_the_lines_each_test_was_measured_to_reach(measured_run):
    """Gremlins lists every test as covering an unreached line (its all-tests fallback), so T1
    (high) seems to cover lines 3, 9, 10, 14 and 22; the measured lines decide instead."""
    from conftest import ptm_state

    assert all(survivors_on(measured_run, {line}) for line in (3, 4, 9, 14, 18, 22, 26)), "no survivor"
    items = ptm_state(measured_run)["improvement_items"]
    assert set(items) == survivors_on(measured_run, ITEM_LINES)
    run, mutants = measured_mutants(measured_run)
    assert out_of_scope_survivors(run, mutants) == sorted(survivors_on(measured_run, OUT_LINES))


def test_d18_a_stale_measurement_makes_every_survivor_an_item(measured_run):
    """T2's test edited after its measurement: its lines are unknown, so no survivor can leave."""
    test_file = measured_run / "tests" / "test_total.py"
    original = test_file.read_bytes()
    try:
        test_file.write_bytes(original + b"# edited after its measurement\n")
        run, mutants = measured_mutants(measured_run)
        assert out_of_scope_survivors(run, mutants) == []
        items = improvement_items(run, mutants, NO_COMPARISON)
        assert set(items) == survivors_on(measured_run, ITEM_LINES | OUT_LINES)
    finally:
        test_file.write_bytes(original)


def test_d18_risk_is_read_from_the_contract_copy_every_time(measured_run):
    """A contract copy that now records other risks (as a re-read contract would) decides at once:
    T1 medium lets its reached lines leave, never the unreached lines its seam claims; line 26
    leaves only once both tests reaching it are below high; T2 with a null, misspelt or missing
    risk (as pass 2's own added tests have) counts as high."""
    run, mutants = measured_mutants(measured_run)
    original = (run.folder / "contract.json").read_bytes()
    try:
        assert out_of_scope_survivors(run, mutants) == sorted(survivors_on(measured_run, OUT_LINES))
        cases = (("medium", OUT_LINES | {2, 4, 26}), (None, {2, 4, 22}), ("High", {2, 4, 22}),
                 (NO_RISK, {2, 4, 22}))
        for t2_risk, out_lines in cases:
            set_risks(run, {"T1": "medium", "T2": t2_risk})
            expected = sorted(survivors_on(measured_run, out_lines))
            assert out_of_scope_survivors(run, mutants) == expected, t2_risk
    finally:
        (run.folder / "contract.json").write_bytes(original)


def set_risks(run: Run, risks: dict[str, str | None]) -> None:
    """The run's contract copy rewritten with these test risks, as a re-read contract stores them."""
    contract = run.contract
    for test in contract["tests"]:
        test["risk"] = risks[test["id"]]
        if test["risk"] is NO_RISK:
            del test["risk"]
    run.save_contract(contract)


NO_RISK = object()  # set_risks: the test entry carries no `risk` key at all


def test_d18_an_out_of_process_cell_of_unknown_coverage_keeps_an_unreached_survivor(measured_run):
    """Pass 2's own group merge of line 22's survivor with an out-of-process cell whose coverage is
    unknown (a test may run that line in a subprocess): it stays an item."""
    run, mutants = measured_mutants(measured_run)
    target = min(survivors_on(measured_run, {22}))
    cell = next(m for m in mutants if m["id"] == target)
    merged = merge_groups({"safe": [cell], "unsafe": [dict(cell, covering=None)]})
    assert out_of_scope_survivors(run, merged) == []
    assert improvement_items(run, merged, NO_COMPARISON) == [target]


def test_d18_scope_all_reads_no_measurement_and_keeps_every_survivor(measured_run):
    run, mutants = measured_mutants(measured_run)
    run.state["improvement_scope"] = "all"  # in memory only: the run folder keeps `risk`
    assert out_of_scope_survivors(run, mutants) == []
    items = improvement_items(run, mutants, NO_COMPARISON)
    assert set(items) == survivors_on(measured_run, ITEM_LINES | OUT_LINES)


def test_d18_a_test_the_last_checkpoint_combined_no_lines_of_keeps_every_survivor(measured_run):
    """T2's artifact is still current, but the coverage.json of the last checkpoint holds none of
    its lines (as for a test measured after that checkpoint): its reached lines are null, so every
    survivor's coverage is unknown."""
    from conftest import edit_state
    from ptm_depmap import artifact_context
    from tf_loop import sha256_file

    run, mutants = measured_mutants(measured_run)
    report, state = run.folder / "coverage.json", run.folder / "state.json"
    saved_report, saved_state = report.read_bytes(), state.read_bytes()
    try:
        context = artifact_context(run.test("T2"))
        doc = json.loads(saved_report)
        for entry in doc["files"].values():
            entry["contexts"] = {line: [n for n in names if n.split("|", 1)[0] != context]
                                 for line, names in entry.get("contexts", {}).items()}
        doc[ptm_baseline.MEASURED_KEY] = [c for c in doc[ptm_baseline.MEASURED_KEY] if c != context]
        report.write_text(json.dumps(doc), encoding="utf-8")
        edit_state(measured_run, coverage=dict(run.state["coverage"], sha256=sha256_file(report)))
        run, mutants = measured_mutants(measured_run)
        assert ptm_baseline.reached_lines(run, run.state["code_sha256"])["T2"] is None
        assert out_of_scope_survivors(run, mutants) == []
    finally:
        report.write_bytes(saved_report)
        state.write_bytes(saved_state)


SPLITTER = (
    "class Splitter:\n"                          # 1  a class seam
    "    def split(self, total):\n"              # 2
    "        return total // 2\n"                # 3
    "\n\n"
    "def settle(splitter, total):\n"             # 6  calls a method of the claimed class
    "    return splitter.split(total) + 1\n"     # 7
    "\n\n"
    "def settle_twice(splitter):\n"              # 10 calls a claimed caller
    "    return settle(splitter, 2) * 2\n"       # 11
    "\n\n"
    "def make():\n"                              # 14 calls the class itself
    "    return Splitter()\n"                    # 15
    "\n\n"
    "def unrelated(x):\n"                        # 18 claims nothing
    "    return x - 1\n"                         # 19
    "\n\n"
    "def build_all(n):\n"                        # 22 passes a claimed function on, uncalled
    "    return [f() for f in [make] * n]\n"     # 23
    "\n\n"
    "def via_alias():\n"                         # 26 calls a claimed function under an alias
    "    from billing.split import settle as pay\n"
    "    return pay(None, 1)\n"                  # 28
)


def test_d18_a_class_seam_claims_the_callers_of_its_methods_through_attribute_calls(tmp_path):
    """Built by deploy-testing-forces' own build_contract: the seam is a class, so a function that
    calls one of its methods on an instance (an attribute call), a function that calls that one,
    a function that calls the class, one that passes a claimed function on and one that calls it
    under an import alias are claimed; a function that references none of them is not."""
    stub = {"path": "src/billing/split.py", "symbol": "Splitter", "signature": "class Splitter"}
    seam = {"name": "billing.split.Splitter", **stub, "resources": []}
    doc = dict(evaluation(), seams=[seam])
    test_row = dict(row("T1", "R1"), seam=seam["name"], stubs=[stub])
    state = {"run_id": "r1", "spec": "spec.md", "spec_sha256": "0" * 64,
             "hypothesis_version": "6.148.7"}
    run = lean_run(tmp_path, build_contract(state, doc, [test_row]))
    make_project(tmp_path, {"src/billing/split.py": SPLITTER})
    assert claimed_spans(run) == {"src/billing/split.py": [(1, 3), (6, 7), (10, 11), (14, 15), (22, 23),
                                                      (26, 28)]}
