"""Tests of tf_run.py: the phase gates, the merge into the test contract, the stub check and the red check.

Each test drives the script's public commands (`main`) on a real run folder in tmp_path; the red-check
tests run a real pytest subprocess on real test files.
"""

from __future__ import annotations

import contextlib
import io
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import tf_run  # noqa: E402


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
            "behaviours": [{"id": "B1", "statement": "total sums line prices", "source": "spec line 2"}]}
PLAN = {"title": "two lines", "seam": "cart.total", "given": "lines 2 and 3", "when": "total is asked",
        "then": ["it is 5"], "anti_gaming": ["a constant 5 fails the second case"]}


def design(test_id: str, **overrides) -> dict:
    doc = {"round": 1, "test": test_id, "test_file": "tests/test_cart.py", "test_name": "test_total",
           "stubs": [{"path": "src/cart.py", "symbol": "total", "signature": "def total(lines)"}],
           "covers_components": ["cart"]}
    doc.update(overrides)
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
    accept(run_folder, design_doc or design("T1"), "design/T1/r1.json")


# ---------------------------------------------------------------- phases and merge


def test_init_starts_with_the_evaluator(run_folder):
    code, out = run_cli("status")
    assert code == 0
    assert "Phase EVALUATION" in out and "tf-evaluator" in out and "TF_TASK: evaluate-component" in out


def test_status_names_the_auditor_once_the_work_exists(run_folder):
    write(run_folder / "evaluation/r1.json", EVALUATION)
    assert "TF_TASK: audit-evaluation" in run_cli("status")[1]


def test_advance_refuses_without_an_audit(run_folder):
    write(run_folder / "evaluation/r1.json", EVALUATION)
    assert run_cli("advance")[0] == 1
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
    two = dict(CONTRACT, behaviours=CONTRACT["behaviours"] + [{"id": "B2", "statement": "s", "source": "x"}])
    accept(run_folder, two, "contract/r1.json")
    accept(run_folder, {"round": 1, "behaviour": "B1", "tests": [PLAN, PLAN]}, "behaviours/B1/r1.json")
    accept(run_folder, {"round": 1, "behaviour": "B2", "tests": [PLAN]}, "behaviours/B2/r1.json")
    contract = json.loads((run_folder / "test_contract.json").read_text(encoding="utf-8"))
    assert [t["id"] for t in contract["tests"]] == ["T1", "T2", "T3"]
    assert contract["behaviours"][1]["tests"] == ["T3"]
    assert state(run_folder)["phase"] == "DESIGN" and state(run_folder)["item"] == "T1"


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
    run_cli("advance")
    s = state(run_folder)
    assert s["phase"] == "BLOCKED" and "final gate" in s["blocked"] and "T1" in s["blocked"]
