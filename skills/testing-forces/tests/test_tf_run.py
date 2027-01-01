"""Tests of tf_run.py: the phase gates, the merge into the test contract, the stub check and the red check.

Each test drives the script's public commands (`main`) on a real run folder in tmp_path; the red-check
tests run a real pytest subprocess on real test files.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import tf_formats  # noqa: E402
import tf_run  # noqa: E402
from test_tf_cc_contract import rendered_with_spaced_entry_point  # noqa: E402


# ---------------------------------------------------------------- helpers


def run_cli(*argv: str) -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = tf_run.main(list(argv))
    return code, out.getvalue()


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    (tmp_path / "spec.md").write_text("# Cart\nThe cart total is the sum of its line prices.\n", encoding="utf-8")
    return tmp_path


@pytest.fixture
def run_folder(project):
    code, out = run_cli("init", "cart", "--spec", str(project / "spec.md"), "--python", sys.executable)
    assert code == 0, out
    return project / ".testing_forces" / "cart"


def state(run_folder: Path) -> dict:
    return json.loads((run_folder / "state.json").read_text(encoding="utf-8"))


def write(path: Path, doc: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


def audit(run_folder: Path, target: Path, round_no: int, findings=(), targets=False) -> Path:
    findings = [dict(f) for f in findings]
    if not targets:
        for f in findings:
            f.pop("target", None)
    serious = any(f["severity"] in ("critical", "major") for f in findings)
    doc = {"round": round_no, "target_sha256": tf_run.sha256_file(target),
           "verdict": "ISSUES" if serious else "CLEAN", "findings": findings}
    return write(target.with_name(f"r{round_no}.audit.json"), doc)


MAJOR = {"id": "F1", "severity": "major", "issue": "misses the empty cart", "evidence": "spec line 2",
         "target": "test"}

EVALUATION = {"round": 1, "behaviours": [{"statement": "total sums line prices", "source": "spec line 2"}],
              "seams": [{"name": "cart.total", "kind": "function", "why": "the public entry"}]}
CONTRACT = {"round": 1, "component": "cart",
            "behaviours": [{"id": "B1", "statement": "total sums line prices", "source": "spec line 2",
                            "from_evaluation": [0]}]}
PLAN = {"title": "two lines", "seam": "cart.total", "given": "lines 2 and 3", "when": "total is asked",
        "then": ["it is 5"], "anti_gaming": ["a constant 5 fails the second case"]}

FORCES_ITEMS = ("INCREMENTAL", "MUTATION", "IMPROVEMENT", "PARALLEL")
FORCES_FIELDS = {
    "INCREMENTAL": {"tier": "every_change", "impact_note": ""},
    "MUTATION": {"mutation": "required", "reason": "the sum has arithmetic a mutant can change"},
    "IMPROVEMENT": {"improvement": "none", "reason": "the assertion is on the exact total"},
    "PARALLEL": {"resources": [], "isolation": "none", "serial_with": []},
}


def forces(item: str, test_ids, round_no: int = 1, **fields) -> dict:
    return {"round": round_no, "item": item,
            "tests": [dict({"test": t}, **dict(FORCES_FIELDS[item], **fields)) for t in test_ids]}


def accept_forces(run_folder: Path, test_ids, **per_item) -> None:
    """Accept the four FORCES items; per_item maps an item to its field overrides."""
    for item in FORCES_ITEMS:
        accept(run_folder, forces(item, test_ids, **per_item.get(item, {})), f"forces/{item}/r1.json")


def design(test_id: str, **overrides) -> dict:
    doc = {"round": 1, "test": test_id, "test_file": "tests/test_cart.py", "test_name": "test_total",
           "stubs": [{"path": "src/cart.py", "symbol": "total", "signature": "def total(lines)"}],
           "in_process": True}
    doc.update(overrides)
    doc.setdefault("expected_kills", [{"symbol": doc["stubs"][0]["symbol"], "operator": "return",
                                       "mutation": "return None", "killed_by": "the total assertion"}])
    return doc


def accept(run_folder: Path, doc: dict, rel: str) -> None:
    """Write one round's work and a clean audit, then advance."""
    work = write(run_folder / rel, doc)
    audit(run_folder, work, doc["round"])
    code, out = run_cli("advance")
    assert code == 0, out


def to_tests_phase(run_folder: Path, design_doc: dict | None = None) -> None:
    accept(run_folder, EVALUATION, "evaluation/r1.json")
    accept(run_folder, CONTRACT, "contract/r1.json")
    accept(run_folder, {"round": 1, "behaviour": "B1", "tests": [PLAN]}, "behaviours/B1/r1.json")
    accept_forces(run_folder, ["T1"])
    accept(run_folder, design_doc or design("T1"), "design/T1/r1.json")


# ---------------------------------------------------------------- phases and merge


def test_init_starts_with_the_evaluator(run_folder):
    code, out = run_cli("status")
    assert code == 0
    assert "Phase EVALUATION" in out and "tf-evaluator" in out and "TF_TASK: evaluate-component" in out


def test_status_names_the_auditor_once_the_work_exists(run_folder):
    write(run_folder / "evaluation/r1.json", EVALUATION)
    assert "TF_TASK: audit-evaluation" in run_cli("status")[1]


def test_advance_without_an_audit_hands_over_and_keeps_the_item(run_folder):
    write(run_folder / "evaluation/r1.json", EVALUATION)
    assert run_cli("advance")[0] == 0  # owner decision #3: a hand-over is not a refusal
    assert state(run_folder)["phase"] == "EVALUATION"


def test_an_audit_of_another_file_version_is_refused(run_folder):
    work = write(run_folder / "evaluation/r1.json", EVALUATION)
    audit(run_folder, work, 1)
    write(work, dict(EVALUATION, risks=["changed after the audit"]))
    code, out = run_cli("advance")
    assert code == 1 and "target_sha256" in out


def test_invalid_work_is_refused(run_folder):
    work = write(run_folder / "evaluation/r1.json", {"round": 1, "behaviours": [], "seams": []})
    audit(run_folder, work, 1)
    code, out = run_cli("advance")
    assert code == 1 and "behaviours" in out
    assert state(run_folder)["phase"] == "EVALUATION"


def test_audit_issues_start_the_next_round(run_folder):
    work = write(run_folder / "evaluation/r1.json", EVALUATION)
    audit(run_folder, work, 1, [MAJOR])
    assert run_cli("advance")[0] == 0
    assert state(run_folder)["round"] == 2 and state(run_folder)["phase"] == "EVALUATION"


def test_the_round_cap_blocks(run_folder):
    for n in range(1, tf_run.ROUND_CAP + 1):
        work = write(run_folder / f"evaluation/r{n}.json", dict(EVALUATION, round=n))
        audit(run_folder, work, n, [MAJOR])
        run_cli("advance")
    assert state(run_folder)["phase"] == "BLOCKED"


def test_behaviours_get_sequential_test_ids(run_folder):
    accept(run_folder, EVALUATION, "evaluation/r1.json")
    two = dict(CONTRACT, behaviours=CONTRACT["behaviours"] + [{"id": "B2", "statement": "s", "source": "x",
                                                                "from_evaluation": []}])
    accept(run_folder, two, "contract/r1.json")
    accept(run_folder, {"round": 1, "behaviour": "B1", "tests": [PLAN, PLAN]}, "behaviours/B1/r1.json")
    accept(run_folder, {"round": 1, "behaviour": "B2", "tests": [PLAN]}, "behaviours/B2/r1.json")
    contract = json.loads((run_folder / "test_contract.json").read_text(encoding="utf-8"))
    assert [t["id"] for t in contract["tests"]] == ["T1", "T2", "T3"]
    assert contract["behaviours"][1]["tests"] == ["T3"]
    assert state(run_folder)["phase"] == "FORCES" and state(run_folder)["item"] == "INCREMENTAL"


def test_a_behaviour_fragment_for_another_item_is_refused(run_folder):
    accept(run_folder, EVALUATION, "evaluation/r1.json")
    accept(run_folder, CONTRACT, "contract/r1.json")
    work = write(run_folder / "behaviours/B1/r1.json", {"round": 1, "behaviour": "B9", "tests": [PLAN]})
    audit(run_folder, work, 1)
    assert run_cli("advance")[0] == 1


def test_design_rejects_a_conflicting_stub_signature_and_a_reused_node(run_folder):
    accept(run_folder, EVALUATION, "evaluation/r1.json")
    accept(run_folder, CONTRACT, "contract/r1.json")
    accept(run_folder, {"round": 1, "behaviour": "B1", "tests": [PLAN, PLAN]}, "behaviours/B1/r1.json")
    accept_forces(run_folder, ["T1", "T2"])
    accept(run_folder, design("T1"), "design/T1/r1.json")
    clash = design("T2", stubs=[{"path": "src/cart.py", "symbol": "total", "signature": "def total(items)"}])
    work = write(run_folder / "design/T2/r1.json", clash)
    audit(run_folder, work, 1)
    code, out = run_cli("advance")
    assert code == 1 and "T1 declares" in out and "already T1's" in out


def test_entering_tests_renders_the_code_commander_contract(run_folder):
    to_tests_phase(run_folder)
    s = state(run_folder)
    assert (s["phase"], s["item"]) == ("TESTS", "STUBS")
    cc = (run_folder / "cc_contract.md").read_text(encoding="utf-8")
    assert "## Phase STUBS" in cc and "## Phase T1" in cc and "red-check T1" in cc
    assert "a constant 5 fails the second case" in cc
    assert "code-commander" in run_cli("status")[1]


# ---------------------------------------------------------------- stubs


def write_stub(project: Path, body: str) -> None:
    (project / "src").mkdir(exist_ok=True)
    (project / "src/cart.py").write_text(body, encoding="utf-8")


def test_stub_check_accepts_a_signature_only_stub(project, run_folder):
    to_tests_phase(run_folder)
    write_stub(project, 'def total(lines):\n    """Sum."""\n    raise NotImplementedError\n')
    code, out = run_cli("advance")
    assert code == 0, out
    assert state(run_folder)["item"] == "T1"


@pytest.mark.parametrize("body, reason", [
    ("def total(lines):\n    return sum(lines)\n", "the body must be only"),
    ("def total(items):\n    raise NotImplementedError\n", "signature"),
    ("def total(lines=()):\n    raise NotImplementedError\n", "signature"),
    ("def other(lines):\n    raise NotImplementedError\n", "not defined"),
])
def test_stub_check_rejects_real_code_wrong_parameters_and_missing_symbols(project, run_folder, body, reason):
    to_tests_phase(run_folder)
    write_stub(project, body)
    code, out = run_cli("advance")
    assert code == 1 and reason in out
    assert state(run_folder)["item"] == "STUBS"


# ---------------------------------------------------------------- the red check


def to_t1(project: Path, run_folder: Path) -> None:
    to_tests_phase(run_folder)
    write_stub(project, "def total(lines):\n    raise NotImplementedError\n")
    assert run_cli("advance")[0] == 0


def write_test(project: Path, body: str) -> None:
    (project / "tests").mkdir(exist_ok=True)
    (project / "tests/test_cart.py").write_text(body, encoding="utf-8")


IMPORT = "import sys, pathlib\nsys.path.insert(0, str(pathlib.Path(__file__).parents[1] / 'src'))\nimport cart\n\n"


RED_BODY = IMPORT + "def test_total():\n    assert cart.total([2, 3]) == 5\n"


@pytest.mark.parametrize("body", [
    RED_BODY,  # NotImplementedError in the stub
    IMPORT + "import pytest\n\ndef test_total():\n    with pytest.raises(ValueError):\n        cart.total(None)\n",
])
def test_red_check_accepts_the_right_failures(project, run_folder, body):
    to_t1(project, run_folder)
    write_test(project, body)
    code, out = run_cli("red-check", "T1")
    assert code == 0, out


@pytest.mark.parametrize("body, reason", [
    ("def test_total():\n    assert True\n", "passes"),
    ("def test_total():\n    assert 2 + 2 == 5\n", "AssertionError does not count"),  # never drives the stub
    (IMPORT + "def test_total():\n    cart.total([2, 3])\n", "no assert"),  # red, but proves nothing
    ("import no_such_module\n\ndef test_total():\n    assert False\n", "an error"),
    ("def test_total():\n    raise NotImplementedError\n", "NotImplementedError"),
    ("def test_total():\n    raise ValueError('x')\n", "ValueError"),
    ("import pytest\n\n@pytest.mark.skip\ndef test_total():\n    assert False\n", "skipped"),
    ("import pytest\n\n@pytest.fixture\ndef broken():\n    raise RuntimeError\n\n"
     "def test_total(broken):\n    assert False\n", "an error"),
])
def test_red_check_rejects_passes_errors_skips_and_wrong_exceptions(project, run_folder, body, reason):
    to_t1(project, run_folder)
    write_test(project, body)
    code, out = run_cli("red-check", "T1")
    assert code == 1 and reason in out, out


def test_every_parametrized_case_must_be_red(project, run_folder):
    to_t1(project, run_folder)
    write_test(project, "import pytest\n\n@pytest.mark.parametrize('n', [1, 2])\n"
                        "def test_total(n):\n    assert n == 1\n")
    code, out = run_cli("red-check", "T1")
    assert code == 1 and "test_total[1]: passes" in out


# ---------------------------------------------------------------- check rounds


def red_t1(project: Path, run_folder: Path) -> None:
    to_t1(project, run_folder)
    write_test(project, RED_BODY)
    code, out = run_cli("advance")
    assert code == 0, out


def check_doc(project: Path, round_no: int, verdict: str, findings=()) -> dict:
    findings = [{k: v for k, v in f.items() if k != "target"} for f in findings]  # the evaluator names no target
    return {"round": round_no, "test": "T1", "verdict": verdict, "findings": findings,
            "test_file_sha256": tf_run.sha256_file(project / "tests/test_cart.py")}


def test_a_matching_audited_check_finishes_the_run(project, run_folder):
    red_t1(project, run_folder)
    work = write(run_folder / "checks/T1/r1.json", check_doc(project, 1, "MATCH"))
    audit(run_folder, work, 1, targets=True)
    code, out = run_cli("advance")
    assert code == 0, out
    assert state(run_folder)["phase"] == "DONE"


def test_a_confirmed_mismatch_sends_the_findings_back_to_code_commander(project, run_folder):
    red_t1(project, run_folder)
    work = write(run_folder / "checks/T1/r1.json", check_doc(project, 1, "MISMATCH", [MAJOR]))
    audit(run_folder, work, 1, targets=True)
    assert run_cli("advance")[0] == 0
    s = state(run_folder)
    assert s["round"] == 2 and "T1" not in s["red"]
    assert "misses the empty cart" in (run_folder / "cc_contract.md").read_text(encoding="utf-8")
    assert "code-commander" in run_cli("status")[1]


def test_an_auditor_rejecting_the_check_reruns_the_check_not_the_test(project, run_folder):
    red_t1(project, run_folder)
    work = write(run_folder / "checks/T1/r1.json", check_doc(project, 1, "MATCH"))
    audit(run_folder, work, 1, [dict(MAJOR, target="check")], targets=True)
    assert run_cli("advance")[0] == 0
    s = state(run_folder)
    assert s["round"] == 2 and s["red"].get("T1")
    assert "TF_TASK: check-test" in run_cli("status")[1]


def test_a_check_of_an_older_test_file_is_refused(project, run_folder):
    red_t1(project, run_folder)
    doc = check_doc(project, 1, "MATCH")
    write_test(project, RED_BODY + "\n# a later edit\n")
    assert run_cli("advance")[0] == 0  # the changed file is measured red again first
    work = write(run_folder / "checks/T1/r1.json", doc)
    audit(run_folder, work, 1, targets=True)
    code, out = run_cli("advance")
    assert code == 1 and "test_file_sha256" in out


def test_the_check_cap_blocks(project, run_folder):
    red_t1(project, run_folder)
    for n in range(1, tf_run.CHECK_CAP + 1):
        work = write(run_folder / f"checks/T1/r{n}.json", check_doc(project, n, "MATCH"))
        audit(run_folder, work, n, [dict(MAJOR, target="check")], targets=True)
        run_cli("advance")
    assert state(run_folder)["phase"] == "BLOCKED"


def test_a_changed_test_file_must_be_red_again(project, run_folder):
    red_t1(project, run_folder)
    write_test(project, "def test_total():\n    assert True\n")
    assert "red-check T1" in run_cli("status")[1]
    assert run_cli("advance")[0] == 1


# ---------------------------------------------------------------- the audit's findings


def test_after_the_stubs_a_test_not_yet_written_goes_to_code_commander(project, run_folder):
    to_t1(project, run_folder)
    out = run_cli("status")[1]
    assert "Implement" in out and "phase T1" in out and "TF_TASK" not in out
    code, out = run_cli("advance")
    assert code == 1 and "does not exist" in out


def test_a_stub_given_real_code_after_red_makes_the_test_not_red(project, run_folder):
    red_t1(project, run_folder)
    write_stub(project, "def total(lines):\n    return 0\n")
    assert "phase T1" in run_cli("status")[1]
    code, out = run_cli("advance")
    assert code == 1 and "the body must be only" in out


def test_refused_attempts_are_capped(project, run_folder):
    to_t1(project, run_folder)
    write_test(project, "def test_total():\n    assert True\n")
    for _ in range(tf_run.FAILURE_CAP):
        run_cli("advance")
    assert state(run_folder)["phase"] == "BLOCKED"


def test_an_invalid_file_names_the_agent_to_rerun(run_folder):
    work = write(run_folder / "evaluation/r1.json", {"round": 1, "behaviours": [], "seams": []})
    audit(run_folder, work, 1)
    code, out = run_cli("advance")
    assert code == 1 and "TF_TASK: evaluate-component" in out and "TF_OUT:" in out


def test_an_audit_of_another_round_is_refused(run_folder):
    work = write(run_folder / "evaluation/r1.json", EVALUATION)
    target = audit(run_folder, work, 1)
    doc = json.loads(target.read_text(encoding="utf-8"))
    write(target, dict(doc, round=2))
    code, out = run_cli("advance")
    assert code == 1 and "round must be 1" in out


def test_check_validates_the_digest_and_round_up_front(run_folder):
    work = write(run_folder / "evaluation/r1.json", EVALUATION)
    target = audit(run_folder, work, 1)
    assert run_cli("check", "audit", str(target))[1].strip() == "valid"
    write(work, dict(EVALUATION, risks=["edited"]))
    code, out = run_cli("check", "audit", str(target))
    assert code == 1 and "target_sha256" in out


def test_another_exception_raised_in_a_stub_file_is_not_red(project, run_folder):
    to_tests_phase(run_folder)
    write_stub(project, "def total(lines):\n    raise NotImplementedError\n\n\nraise_value = None\n")
    assert run_cli("advance")[0] == 0
    (project / "src/cart.py").write_text(
        "def total(lines):\n    raise NotImplementedError\n\n\ndef helper():\n    raise ValueError('x')\n",
        encoding="utf-8")
    write_test(project, IMPORT + "def test_total():\n    assert cart.helper() == 5\n")
    code, out = run_cli("red-check", "T1")
    assert code == 1 and "ValueError" in out


def test_decorated_and_class_stubs_are_checked(project, run_folder):
    stubs = [{"path": "src/cart.py", "symbol": "Cart", "signature": "class Cart"},
             {"path": "src/cart.py", "symbol": "Cart.total", "signature": "def total(self)"}]
    to_tests_phase(run_folder, design("T1", stubs=stubs))
    write_stub(project, "class Cart:\n    @property\n    def total(self):\n        raise NotImplementedError\n")
    code, out = run_cli("advance")
    assert code == 0, out
    write_stub(project, "class Cart:\n    @property\n    def total(self):\n        raise NotImplementedError\n\n"
                        "    def add(self, line):\n        return line\n")
    code, out = run_cli("stub-check")
    assert code == 1 and "a stub class may hold only" in out


def test_a_class_only_test_may_be_red_by_assertion(project, run_folder):
    stubs = [{"path": "src/cart.py", "symbol": "Cart", "signature": "class Cart"}]
    to_tests_phase(run_folder, design("T1", stubs=stubs))
    write_stub(project, "class Cart:\n    pass\n")
    assert run_cli("advance")[0] == 0
    write_test(project, IMPORT + "def test_total():\n    assert hasattr(cart.Cart(), 'total')\n")
    code, out = run_cli("red-check", "T1")
    assert code == 0, out


def test_mismatches_alone_reach_the_check_cap(project, run_folder):
    red_t1(project, run_folder)
    for n in range(1, tf_run.CHECK_CAP + 1):
        if n > 1:
            write_test(project, RED_BODY + f"\n# fix {n}\n")
            assert run_cli("advance")[0] == 0  # red again
        work = write(run_folder / f"checks/T1/r{n}.json", check_doc(project, n, "MISMATCH", [MAJOR]))
        audit(run_folder, work, n, targets=True)
        run_cli("advance")
    assert state(run_folder)["phase"] == "BLOCKED"


def test_a_match_carrying_a_major_finding_is_invalid(project, run_folder):
    red_t1(project, run_folder)
    work = write(run_folder / "checks/T1/r1.json", check_doc(project, 1, "MATCH", [MAJOR]))
    audit(run_folder, work, 1, targets=True)
    code, out = run_cli("advance")
    assert code == 1 and "MISMATCH exactly when" in out


def test_the_final_gate_blocks_when_a_later_phase_broke_an_earlier_test(project, run_folder):
    accept(run_folder, EVALUATION, "evaluation/r1.json")
    accept(run_folder, CONTRACT, "contract/r1.json")
    accept(run_folder, {"round": 1, "behaviour": "B1", "tests": [PLAN, PLAN]}, "behaviours/B1/r1.json")
    accept_forces(run_folder, ["T1", "T2"])
    accept(run_folder, design("T1"), "design/T1/r1.json")
    accept(run_folder, design("T2", test_name="test_total_again"), "design/T2/r1.json")
    write_stub(project, "def total(lines):\n    raise NotImplementedError\n")
    assert run_cli("advance")[0] == 0
    both = RED_BODY + "\n\ndef test_total_again():\n    assert cart.total([1]) == 1\n"
    write_test(project, both)
    assert run_cli("advance")[0] == 0  # T1 red
    for test_id, n in (("T1", 1),):
        work = write(run_folder / f"checks/{test_id}/r{n}.json", dict(check_doc(project, n, "MATCH"), test=test_id))
        audit(run_folder, work, n, targets=True)
        assert run_cli("advance")[0] == 0
    assert run_cli("advance")[0] == 0  # T2 red
    work = write(run_folder / "checks/T2/r1.json", dict(check_doc(project, 1, "MATCH"), test="T2"))
    audit(run_folder, work, 1, targets=True)
    # T2's phase rewrote the shared file and T1 now passes; T2's own digest is unchanged by design here
    broken = IMPORT + "def test_total():\n    assert True\n\n\ndef test_total_again():\n    assert cart.total([1]) == 1\n"
    write_test(project, broken)
    work = write(run_folder / "checks/T2/r1.json", dict(check_doc(project, 1, "MATCH"), test="T2"))
    audit(run_folder, work, 1, targets=True)
    st = state(run_folder)
    st["red"]["T2"] = tf_run._red_key(tf_run.Run(run_folder), "T2")  # as if T2 was measured on this file
    (run_folder / "state.json").write_text(json.dumps(st), encoding="utf-8")
    assert run_cli("advance")[0] == 1  # a failed gate is a refusal
    s = state(run_folder)
    assert s["phase"] == "BLOCKED" and "final gate" in s["blocked"] and "T1" in s["blocked"]


# ---------------------------------------------------------------- expected kills


def to_forces(run_folder: Path, plans=(PLAN,)) -> None:
    accept(run_folder, EVALUATION, "evaluation/r1.json")
    accept(run_folder, CONTRACT, "contract/r1.json")
    accept(run_folder, {"round": 1, "behaviour": "B1", "tests": list(plans)}, "behaviours/B1/r1.json")


def to_design(run_folder: Path, plans=(PLAN,), **per_item) -> None:
    to_forces(run_folder, plans)
    accept_forces(run_folder, [f"T{n}" for n in range(1, len(plans) + 1)], **per_item)


def refused(run_folder: Path, rel: str, doc: dict) -> str:
    """Write one round's work and a clean audit; advance must refuse it. Returns the output."""
    work = write(run_folder / rel, doc)
    audit(run_folder, work, doc["round"])
    code, out = run_cli("advance")
    assert code == 1, out
    return out


KILL = {"symbol": "total", "operator": "arithmetic", "mutation": "+ becomes -", "killed_by": "the 5 assertion"}


def test_a_design_needs_expected_kills_inside_its_own_stubs(run_folder):
    to_design(run_folder)
    for doc, reason in ((design("T1", expected_kills=[]), "expected_kills: must not be empty"),
                        (design("T1", expected_kills=[dict(KILL, symbol="other")]),
                         "is not one of this test's stubs")):
        assert reason in refused(run_folder, "design/T1/r1.json", doc)


def test_expected_kills_reach_the_contract_and_the_code_commander_phase(run_folder):
    kills = [dict(KILL, mutation="leftover goes to the last person", killed_by="the [34, 33, 33] check")]
    to_tests_phase(run_folder, design("T1", expected_kills=kills))
    contract = json.loads((run_folder / "test_contract.json").read_text(encoding="utf-8"))
    assert contract["tests"][0]["expected_kills"] == kills
    cc = (run_folder / "cc_contract.md").read_text(encoding="utf-8")
    assert "leftover goes to the last person" in cc and "the [34, 33, 33] check" in cc
    assert "(arithmetic)" in cc


@pytest.mark.parametrize("kill, reason", [
    ({k: v for k, v in KILL.items() if k != "operator"}, "missing field 'operator'"),
    (dict(KILL, operator="constant"), "comparison, boundary, boolean, arithmetic, return"),
])
def test_an_expected_kill_needs_one_of_the_five_gremlins_operators(run_folder, kill, reason):
    to_design(run_folder)
    assert reason in refused(run_folder, "design/T1/r1.json", design("T1", expected_kills=[kill]))


# ---------------------------------------------------------------- FORCES


def test_forces_runs_four_evaluator_items_in_diagram_order_and_records_them(run_folder):
    to_forces(run_folder)
    for item in FORCES_ITEMS:
        s = state(run_folder)
        assert (s["phase"], s["item"]) == ("FORCES", item)
        out = run_cli("status")[1]
        assert "`tf-evaluator`" in out and "TF_TASK: evaluate-forces" in out
        assert f"TF_OUT: {run_folder.as_posix()}/forces/{item}/r1.json" in out
        work = write(run_folder / f"forces/{item}/r1.json", forces(item, ["T1"]))
        assert "TF_TASK: audit-forces" in run_cli("status")[1]
        audit(run_folder, work, 1)
        assert run_cli("advance")[0] == 0
    assert (state(run_folder)["phase"], state(run_folder)["item"]) == ("DESIGN", "T1")
    contract = json.loads((run_folder / "test_contract.json").read_text(encoding="utf-8"))
    assert contract["tests"][0]["forces"] == {item.lower(): FORCES_FIELDS[item] for item in FORCES_ITEMS}


def _forces_entries(item: str, *entries: dict) -> dict:
    return {"round": 1, "item": item, "tests": [dict(FORCES_FIELDS[item], **e) for e in entries]}


@pytest.mark.parametrize("doc, reason", [
    (_forces_entries("INCREMENTAL", {"test": "T1"}), "T2 is missing"),
    (_forces_entries("INCREMENTAL", {"test": "T1"}, {"test": "T1"}, {"test": "T2"}), "T1 repeats"),
    (_forces_entries("INCREMENTAL", {"test": "T1"}, {"test": "T2"}, {"test": "T9"}), "T9 is not a test"),
    (_forces_entries("MUTATION", {"test": "T1"}, {"test": "T2"}), "item: must be INCREMENTAL"),
    (_forces_entries("INCREMENTAL", {"test": "T1", "tier": "nightly"}, {"test": "T2"}),
     "tier: one of every_change, checkpoint"),
])
def test_a_forces_item_covers_every_test_exactly_once(run_folder, doc, reason):
    to_forces(run_folder, (PLAN, PLAN))
    out = refused(run_folder, "forces/INCREMENTAL/r1.json", doc)
    assert reason in out and "TF_TASK: evaluate-forces" in out


@pytest.mark.parametrize("item, fields, reason", [
    ("MUTATION", {"mutation": "maybe"}, "mutation: one of required, not_required"),
    ("MUTATION", {"reason": ""}, "reason: must not be empty"),
    ("IMPROVEMENT", {"improvement": "accepted_survivor"}, "improvement: one of watch, none"),
    ("PARALLEL", {"isolation": "container"}, "isolation: one of none, tmp_dir, own_process"),
])
def test_forces_determinations_take_only_their_agreed_values(run_folder, item, fields, reason):
    to_forces(run_folder)
    for earlier in FORCES_ITEMS[:FORCES_ITEMS.index(item)]:
        accept(run_folder, forces(earlier, ["T1"]), f"forces/{earlier}/r1.json")
    assert reason in refused(run_folder, f"forces/{item}/r1.json", forces(item, ["T1"], **fields))


def to_parallel(run_folder: Path) -> None:
    to_forces(run_folder, (PLAN, PLAN))
    for earlier in FORCES_ITEMS[:3]:
        accept(run_folder, forces(earlier, ["T1", "T2"]), f"forces/{earlier}/r1.json")


@pytest.mark.parametrize("entries, reason", [
    (({"test": "T1", "serial_with": ["T2"]}, {"test": "T2"}), "T2 must list T1 in serial_with"),
    (({"test": "T1", "serial_with": ["T9"]}, {"test": "T2"}), "T9 is not a test"),
    (({"test": "T1", "serial_with": ["T1"]}, {"test": "T2"}), "a test is never serial with itself"),
])
def test_parallel_serial_with_is_symmetric_and_names_real_tests(run_folder, entries, reason):
    to_parallel(run_folder)
    assert reason in refused(run_folder, "forces/PARALLEL/r1.json", _forces_entries("PARALLEL", *entries))


def test_symmetric_serial_with_is_accepted(run_folder):
    to_parallel(run_folder)
    pair = _forces_entries("PARALLEL", {"test": "T1", "serial_with": ["T2"], "resources": ["the db"]},
                           {"test": "T2", "serial_with": ["T1"], "resources": ["the db"]})
    accept(run_folder, pair, "forces/PARALLEL/r1.json")
    assert state(run_folder)["phase"] == "DESIGN"


def test_expected_kills_may_be_empty_only_when_mutation_is_not_required(run_folder):
    to_design(run_folder, MUTATION={"mutation": "not_required", "reason": "pure wiring"})
    accept(run_folder, design("T1", expected_kills=[]), "design/T1/r1.json")
    assert state(run_folder)["phase"] == "TESTS"


def test_the_cc_contract_names_no_mutants_for_a_test_without_kills(run_folder):
    to_design(run_folder, MUTATION={"mutation": "not_required", "reason": "pure wiring"})
    accept(run_folder, design("T1", expected_kills=[]), "design/T1/r1.json")
    cc = (run_folder / "cc_contract.md").read_text(encoding="utf-8")
    assert "## Phase T1" in cc and "must kill these mutants" not in cc


def test_the_cc_contract_gates_call_tf_run_and_list_the_kills(run_folder, tmp_path, monkeypatch):
    cc = rendered_with_spaced_entry_point(run_folder, tmp_path, monkeypatch, to_tests_phase)
    assert "must kill these mutants" in cc


def test_the_schema_forces_example_is_a_valid_fragment():
    schema = (Path(__file__).resolve().parents[1] / "references" / "schema.md").read_text(encoding="utf-8")
    block = schema.split("## Forces", 1)[1].split("```json", 1)[1].split("```", 1)[0]
    doc = json.loads(block)
    contract = {"tests": [{"id": t["test"]} for t in doc["tests"]]}
    assert tf_formats.check_forces_fragment(doc, doc["item"], contract) == []


def test_check_forces_validates_a_fragment_up_front(run_folder):
    to_forces(run_folder)
    good = write(run_folder / "forces/INCREMENTAL/r1.json", forces("INCREMENTAL", ["T1"]))
    assert run_cli("check", "forces", str(good))[1].strip() == "valid"
    bad = write(run_folder / "forces/INCREMENTAL/r1.json", forces("INCREMENTAL", []))
    code, out = run_cli("check", "forces", str(bad))
    assert code == 1 and "T1 is missing" in out


# ---------------------------------------------------------------- the agreed fix list


def test_design_added_then_grows_the_tests_then_and_the_cc_contract(run_folder):
    to_tests_phase(run_folder, design("T1", added_then=["an empty cart totals 0"]))
    contract = json.loads((run_folder / "test_contract.json").read_text(encoding="utf-8"))
    assert contract["tests"][0]["then"] == ["it is 5", "an empty cart totals 0"]
    assert "    - an empty cart totals 0" in (run_folder / "cc_contract.md").read_text(encoding="utf-8")


def test_design_added_then_must_hold_non_empty_strings(run_folder):
    to_design(run_folder)
    assert "added_then[0]" in refused(run_folder, "design/T1/r1.json", design("T1", added_then=[" "]))


EVAL_TWO = dict(EVALUATION, behaviours=EVALUATION["behaviours"] + [{"statement": "empty is 0", "source": "l3"}])
B1 = CONTRACT["behaviours"][0]


@pytest.mark.parametrize("contract, reason", [
    (CONTRACT, "evaluation behaviour 1 is neither traced nor dropped"),
    (dict(CONTRACT, behaviours=[dict(B1, from_evaluation=[0, 5])], dropped=[{"index": 1, "reason": "dup"}]),
     "5 is out of range"),
    (dict(CONTRACT, behaviours=[dict(B1, from_evaluation=[0, 1])], dropped=[{"index": 1, "reason": "dup"}]),
     "1 is both traced and dropped"),
    (dict(CONTRACT, behaviours=[{k: v for k, v in B1.items() if k != "from_evaluation"}],
          dropped=[{"index": 1, "reason": "dup"}]), "missing field 'from_evaluation'"),
])
def test_the_contract_traces_every_evaluation_behaviour(run_folder, contract, reason):
    accept(run_folder, EVAL_TWO, "evaluation/r1.json")
    out = refused(run_folder, "contract/r1.json", contract)
    assert reason in out and "TF_TASK: write-contract" in out


def test_a_dropped_evaluation_behaviour_is_accepted_and_recorded(run_folder):
    accept(run_folder, EVAL_TWO, "evaluation/r1.json")
    dropped = [{"index": 1, "reason": "the spec states it only as an example"}]
    accept(run_folder, dict(CONTRACT, dropped=dropped), "contract/r1.json")
    contract = json.loads((run_folder / "test_contract.json").read_text(encoding="utf-8"))
    assert contract["dropped"] == dropped and contract["behaviours"][0]["from_evaluation"] == [0]


@pytest.mark.parametrize("contract, reason", [
    (dict(CONTRACT, behaviours=[dict(B1, from_evaluation=[0, "1"])]), "from_evaluation[1]: must be int"),
    (dict(CONTRACT, behaviours=[dict(B1, from_evaluation=[0, True])]), "from_evaluation[1]: must be int"),
    (dict(CONTRACT, dropped=[{"index": 1, "reason": "a"}, {"index": 1, "reason": "b"}]),
     "dropped[1].index: 1 repeats"),
    (dict(CONTRACT, dropped=[{"index": 1, "reason": "a"}, {"index": 7, "reason": "b"}]),
     "dropped[1].index: 7 is out of range"),
])
def test_bad_trace_indices_are_refused(run_folder, contract, reason):
    accept(run_folder, EVAL_TWO, "evaluation/r1.json")
    assert reason in refused(run_folder, "contract/r1.json", contract)


def test_check_forces_outside_the_forces_phase_is_a_gate_error(run_folder):
    path = write(run_folder / "scratch.json", forces("INCREMENTAL", ["T1"]))
    code, out = run_cli("check", "forces", str(path))
    assert code == 1 and "only in the FORCES phase" in out


def test_a_design_must_say_whether_the_test_runs_in_process(run_folder):
    to_design(run_folder)
    doc = design("T1")
    del doc["in_process"]
    assert "missing field 'in_process'" in refused(run_folder, "design/T1/r1.json", doc)


def test_in_process_reaches_the_contract_and_the_cc_contract(run_folder):
    to_tests_phase(run_folder, design("T1", in_process=False))
    contract = json.loads((run_folder / "test_contract.json").read_text(encoding="utf-8"))
    assert contract["tests"][0]["in_process"] is False
    assert "outside the pytest process" in (run_folder / "cc_contract.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("path", ["src/test_cart.py", "src/cart_test.py", "src/conftest.py"])
def test_a_stub_path_is_never_a_test_or_conftest_file(run_folder, path):
    to_design(run_folder)
    doc = design("T1", stubs=[{"path": path, "symbol": "total", "signature": "def total(lines)"}])
    assert "pytest would collect it" in refused(run_folder, "design/T1/r1.json", doc)


def test_covers_components_is_no_longer_a_design_field(run_folder):
    to_design(run_folder)
    doc = design("T1", covers_components=["cart"])
    assert "unknown field 'covers_components'" in refused(run_folder, "design/T1/r1.json", doc)


def test_the_contract_names_pytest_gremlins_and_the_cc_contract_its_targets(run_folder):
    to_tests_phase(run_folder)
    contract = json.loads((run_folder / "test_contract.json").read_text(encoding="utf-8"))
    assert contract["mutation_tool"] == {"name": "pytest-gremlins", "min_version": "1.15.1"}
    scope = (run_folder / "cc_contract.md").read_text(encoding="utf-8").split("## Phase STUBS")[0]
    assert "pytest-gremlins" in scope and "`src/cart.py`" in scope


def test_init_refuses_an_interpreter_that_does_not_exist(project):
    code, out = run_cli("init", "cart", "--spec", str(project / "spec.md"),
                        "--python", str(project / "no-such-python.exe"))
    assert code == 1 and "has no pytest" in out
    assert not (project / ".testing_forces" / "cart").exists()


def test_init_resolves_a_relative_interpreter_against_the_working_directory(project, monkeypatch):
    """2026-12-16: a relative `--python` was refused as unable to import pytest. It is resolved
    where it was typed and recorded absolute; later commands run in other folders."""
    monkeypatch.chdir(project)
    relative = os.path.relpath(sys.executable, project).replace("\\", "/")
    code, out = run_cli("init", "cart", "--spec", str(project / "spec.md"), "--python", relative)
    assert code == 0, out
    assert state(project / ".testing_forces" / "cart")["python"] == os.path.abspath(sys.executable)


def test_an_absolute_or_bare_interpreter_is_recorded_as_given(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert tf_run.interpreter_path(sys.executable) == sys.executable
    assert tf_run.interpreter_path("python") == "python"  # left to the PATH lookup
    assert tf_run.interpreter_path("bin/python") == os.path.abspath(tmp_path / "bin" / "python")


def test_init_names_an_interpreter_that_does_not_exist(project):
    code, out = run_cli("init", "cart", "--spec", str(project / "spec.md"),
                        "--python", str(project / "no-such-python.exe"))
    assert code == 1 and "not found" in out, out


def test_init_refuses_a_real_interpreter_that_cannot_import_pytest(project, monkeypatch):
    shadow = project / "shadow"
    shadow.mkdir()
    (shadow / "pytest.py").write_text("raise ImportError('no pytest here')\n", encoding="utf-8")
    monkeypatch.setenv("PYTHONPATH", str(shadow))
    code, out = run_cli("init", "cart", "--spec", str(project / "spec.md"), "--python", sys.executable)
    assert code == 1 and "has no pytest" in out
    assert not (project / ".testing_forces" / "cart").exists()
