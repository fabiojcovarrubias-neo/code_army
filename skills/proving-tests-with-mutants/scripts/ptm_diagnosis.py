"""The DIAGNOSIS phase: a test red or flaky on the real code, diagnosed and, if it is the test, fixed.

INTENT: Never weaken or delete a test to make it pass (ruling 6): a non-green test is diagnosed by
    an audited evaluator as a code defect for the builder or a test defect; a test defect is fixed
    only by code-commander, accepted only when the fixed test is green, keeps its assertions and
    leaves the production code unchanged, and is then checked against its unchanged contract entry.
OWNS: Advancing one DIAGNOSIS item through its steps (`diagnose`, `fix`, `check`); the green-check
    gate; the assertion count of a test; the defects list handed to the builder and the
    BUILDER_CAP block (`hand_to_builder`, also used by INIT); the fix rounds (CHECK_CAP) that
    re-render cc_contract.md; the end of the phase (WAITING_BUILDER or BASELINE) once every
    non-green test is diagnosed.
INPUTS: A run (ptm_run.Run) in phase DIAGNOSIS (or INIT, for `hand_to_builder`); the diagnosis,
    check and audit files of the round;
    the project's test and production files.
OUTPUTS: Next-action text; GateError on a refusal or a cap; `defects.json`; state changes saved
    through the run.
INVARIANTS: A diagnosis or check is acted on only when its audit names that file by digest, has the
    current round and no critical or major finding. A fixed test is accepted only when green
    REPEATS times, its `assert` and `pytest.raises` count is not below the count before the fix,
    and the production-code digest equals the one recorded at INIT. A TEST_DEFECT whose contract
    entry contradicts the spec blocks the run. A test already returned BUILDER_CAP times blocks
    the run when it is found defective again, before the builder is asked once more. CHECK_CAP
    counts a test's fix rounds over every DIAGNOSIS pass (`fixes[T].rounds`, never reset), so a
    test that keeps coming back as a test defect blocks the run instead of looping.
EXCLUDES: Running a test (ptm_baseline.py); refusals, rounds, caps and next actions (ptm_loop.py);
    the state file and phase order (ptm_run.py); rendering cc_contract.md (ptm_cc_contract.py).
DEPENDS_ON: ptm_baseline.py, ptm_cc_contract.py, ptm_formats.py, ptm_loop.py; tf_code_checks.py
    (_find_symbol), tf_formats.py (check_check, SERIOUS), tf_loop.py of the testing-forces skill.
SOURCE_OF_TRUTH: design §2.3; §2 caps (ROUND_CAP, CHECK_CAP); ruling 6.
"""

from __future__ import annotations

import ast
from typing import TYPE_CHECKING

from ptm_baseline import (
    EnvironmentFailure,
    code_digest,
    default_deps,
    dependency_key,
    per_test_runs,
)
from ptm_cc_contract import cc_command, render_cc_contract
from ptm_formats import check_diagnosis
from ptm_loop import (
    BUILDER_CAP,
    CHECK_CAP,
    DEFECTS,
    ROUND_CAP,
    fail,
    next_action,
    next_round,
    start_rounds,
    step_folder,
    valid_audit,
    work_files,
    writer_lines,
)
from tf_code_checks import _find_symbol
from tf_formats import SERIOUS, check_check
from tf_loop import GateError, block, read_json, sha256_file
from tf_run import write_json

if TYPE_CHECKING:
    from ptm_run import Run


def assertion_count(run: Run, test: dict) -> int:
    """The `assert` statements and `pytest.raises` calls in the test function."""
    try:
        tree = ast.parse((run.project / test["test_file"]).read_text(encoding="utf-8"))
    except (OSError, SyntaxError):
        return 0
    node = _find_symbol(tree, test["test_name"].replace("::", "."))
    if node is None:
        return 0
    return sum(1 for sub in ast.walk(node) if isinstance(sub, ast.Assert)
               or isinstance(sub, ast.Call) and ast.unparse(sub.func).split(".")[-1] == "raises")


def green_check(run: Run, test_id: str) -> list[str]:
    """The exit gate of a FIX phase: green REPEATS times, no weaker, production code unchanged."""
    test = run.test(test_id)
    errors = []
    if code_digest(run) != run.state["code_sha256"]:
        errors.append("the production-code digest changed; a test fix may never change production code")
    before = run.state.get("fixes", {}).get(test_id, {}).get("assertions", 0)
    if assertion_count(run, test) < before:
        errors.append(f"{test_id} has {assertion_count(run, test)} assert/pytest.raises, fewer than the "
                      f"{before} before the fix")
    try:
        outcomes = per_test_runs(run, [test])[test_id]
    except EnvironmentFailure as exc:
        return errors + [str(exc)]
    if outcomes != ["passed"] * len(outcomes):
        errors.append(f"{test_id} is not green on the real code: {outcomes}")
    return errors


def start_diagnosis(run: Run, not_green: list[str]) -> None:
    """DIAGNOSIS of these non-green tests, in contract order, from BASELINE, IMPROVEMENT or FINAL."""
    run.state.update(phase="DIAGNOSIS", diagnose=not_green)
    enter_item(run, not_green[0])
    run.save()


def enter_item(run: Run, test_id: str) -> None:
    """Start diagnosing one non-green test, after any round files an earlier pass left for it."""
    run.state.update(item=test_id, step="diagnose")
    start_rounds(run, step_folder(run))


def record_green(run: Run, test_id: str) -> None:
    files = run.state.get("deps", {}).get(test_id) or default_deps(run, run.test(test_id))
    run.state["green"][test_id] = dependency_key(run, files)


# ---------------------------------------------------------------- steps


def advance_diagnosis(run: Run) -> str:
    step = run.state["step"]
    if step == "fix":
        return _advance_fix(run)
    work, audit = work_files(run)
    if not work.exists() or not audit.exists():
        return next_action(run)  # a hand-over to the writer or the auditor, not a refusal
    if step == "diagnose":
        return _advance_diagnose(run, work, audit)
    return _advance_check(run, work, audit)


def _advance_diagnose(run: Run, work, audit) -> str:
    item = run.state["item"]
    doc = read_json(work)
    errors = check_diagnosis(doc, item) + ([] if doc.get("round") == run.state["round"]
                                           else [f"round must be {run.state['round']}"])
    if errors:
        fail(run, f"{work.name} is invalid:\n" + "\n".join(errors)
             + f"\nStart the evaluator again; it overwrites the file:\n{writer_lines(run)}")
    if valid_audit(run, audit, work, targets=None)["verdict"] == "ISSUES":
        return next_round(run, ROUND_CAP, "the audit found critical or major issues")
    rel = work.relative_to(run.folder).as_posix()
    if doc["verdict"] == "CODE_DEFECT":
        run.state.setdefault("code_defects", []).append(
            {"test": item, "spec_source": doc["spec_source"], "observed": doc["evidence"],
             "expected": doc["spec_source"], "diagnosis": rel})
        return _next_item(run)
    if not doc["fix_within_contract"]:
        block(run, f"{item}'s contract entry contradicts the spec ({doc['evidence']}); only a pass-1 rerun "
                   "or the owner can change it")
        raise GateError(next_action(run))
    spent = run.state.get("fixes", {}).get(item, {}).get("rounds", 0)
    if spent >= CHECK_CAP:
        block(run, f"{item} is a test defect again after {CHECK_CAP} fix rounds")
        raise GateError(next_action(run))
    run.state.setdefault("fixes", {})[item] = {"diagnosis": rel, "assertions": assertion_count(run, run.test(item)),
                                               "findings": [], "rounds": spent + 1}
    run.state["step"] = "fix"
    start_rounds(run, step_folder(run, "check"))  # fix round n is checked in checks/<item>/r<n>.json
    run.save()
    render_cc_contract(run)
    return f"{item} is a test defect; its fix is phase FIX-{item}. Next:\n{next_action(run)}"


def _advance_fix(run: Run) -> str:
    item = run.state["item"]
    errors = green_check(run, item)
    if errors:
        fail(run, f"green-check {item} fails; phase FIX-{item} is not done:\n" + "\n".join(errors)
             + f"\n{cc_command(run, f'FIX-{item}')}")
    record_green(run, item)
    run.state["step"] = "check"
    run.save()
    return f"{item} is green on the real code. Next:\n{next_action(run)}"


def judge_check(run: Run, work, audit, test: dict) -> tuple[list[dict], list[dict]]:
    """One check round of `test`, validated and audited: (findings against the test, findings
    against the check). DIAGNOSIS and IMPROVEMENT share this acceptance rule; each phase keeps
    its own transition."""
    doc = read_json(work)
    errors = check_check(doc, test["id"]) + ([] if doc.get("round") == run.state["round"]
                                             else [f"round must be {run.state['round']}"])
    if not errors and doc["test_file_sha256"] != sha256_file(run.project / test["test_file"]):
        errors.append("test_file_sha256 does not match the test file as it is now")
    if errors:
        fail(run, f"{work.name} is invalid:\n" + "\n".join(errors)
             + f"\nStart the evaluator again; it overwrites the file:\n{writer_lines(run)}")
    serious = [f for f in valid_audit(run, audit, work, targets=("test", "check")).get("findings", [])
               if f["severity"] in SERIOUS]
    test_findings = [f for f in serious if f["target"] == "test"]
    check_findings = [f for f in serious if f["target"] == "check"]
    if doc["verdict"] == "MISMATCH" and not check_findings:
        test_findings = [f for f in doc.get("findings", []) if f["severity"] in SERIOUS] + test_findings
    return test_findings, check_findings


def _advance_check(run: Run, work, audit) -> str:
    item = run.state["item"]
    test_findings, check_findings = judge_check(run, work, audit, run.test(item))
    if test_findings:
        return _fix_round(run, item, test_findings)
    if check_findings:
        return next_round(run, CHECK_CAP, "the auditor rejected the check")
    return _next_item(run)


def _fix_round(run: Run, item: str, findings: list[dict]) -> str:
    fix = run.state["fixes"][item]
    if fix["rounds"] >= CHECK_CAP:
        block(run, f"{item} still does not match its contract after {CHECK_CAP} fix rounds")
        raise GateError(next_action(run))
    fix["rounds"] += 1
    fix["findings"] = [
        {"severity": f["severity"], "issue": f["issue"], "evidence": f["evidence"]} for f in findings]
    run.state["green"].pop(item, None)
    run.state.update(step="fix", round=run.state["round"] + 1)
    run.save()
    render_cc_contract(run)
    return f"{item} does not match its contract; the findings are in phase FIX-{item}. Next:\n{next_action(run)}"


def _next_item(run: Run) -> str:
    """The next non-green test, or the end of the phase: the builder's turn, or BASELINE again."""
    queue = run.state["diagnose"]
    index = queue.index(run.state["item"]) + 1
    if index < len(queue):
        enter_item(run, queue[index])
        run.save()
        return f"Next:\n{next_action(run)}"
    defects = run.state.pop("code_defects", [])
    if defects:
        hand_to_builder(run, defects)
    else:
        run.state.update(phase="BASELINE", item=None, round=0, step=None)
        run.save()
    return f"Every non-green test is diagnosed. Next:\n{next_action(run)}"


def hand_to_builder(run: Run, defects: list[dict]) -> None:
    """Write defects.json and wait for the builder, unless a test already came back BUILDER_CAP
    times: then the run blocks now, before the builder works on it again."""
    write_json(run.folder / DEFECTS, {"defects": defects})
    returns = run.state.get("builder_returns", {})
    spent = sorted({d["test"] for d in defects if returns.get(d["test"], 0) >= BUILDER_CAP})
    if spent:
        block(run, f"{', '.join(spent)} came back from the builder {BUILDER_CAP} times and is still "
                   f"defective ({DEFECTS})")
        raise GateError(next_action(run))
    run.state.update(phase="WAITING_BUILDER", item=None, round=0, step=None)
    run.save()
