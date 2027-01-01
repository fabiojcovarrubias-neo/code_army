"""The JSON formats of the files execute-testing-forces agents write.

INTENT: Say, deterministically, whether one agent file has the shape references/schema.md gives
    it, so ptm_run.py acts only on well-formed work.
OWNS: The format checks of a diagnosis, triage and design file; the verdicts a diagnosis and a
    triage may give; a new test's design rules (a pytest file name, a free node, a test file not
    past pass 1's MAX_TESTS_PER_FILE, a tier and an isolation); which check
    applies to each kind of agent file the CLI's `check` accepts (`check_agent_file`), except
    `bindings`, checked by ptm_compare.bindings_errors because it needs the run and mutants.json.
    The design check reads the run's tests for the node and file rules.
INPUTS: One parsed JSON document and the current item.
OUTPUTS: A list of error strings, each naming the field at fault; empty when the file is valid.
INVARIANTS: A CODE_DEFECT diagnosis carries no test fix; a TEST_DEFECT fixable within the contract
    carries a non-empty `fix`; `fix_within_contract` is false only for a TEST_DEFECT.
EXCLUDES: Reading files, refusals and caps (ptm_loop.py); the check and audit shapes, reused from
    pass 1 (tf_formats.check_check, check_audit); judging content (the agents).
DEPENDS_ON: tf_formats.py (_require, _strings, check_check, check_audit, MAX_TESTS_PER_FILE,
    PYTEST_FILE, TEST_PLAN_FIELDS) of the testing-forces skill.
SOURCE_OF_TRUTH: design §2.3, §2.6 steps 1-2 and §3 "diagnosis", "triage", "design".
"""

from __future__ import annotations

from pathlib import PurePosixPath

from tf_formats import (
    MAX_TESTS_PER_FILE,
    PYTEST_FILE,
    TEST_PLAN_FIELDS,
    _require,
    _strings,
    check_audit,
    check_check,
)

DIAGNOSIS_VERDICTS = ("CODE_DEFECT", "TEST_DEFECT")


def check_diagnosis(doc: dict, item: str) -> list[str]:
    errors = _require(doc, "diagnosis", {"round": int, "test": str, "verdict": str, "fix_within_contract": bool,
                                         "spec_source": str, "evidence": str, "fix?": str})
    if doc.get("test") != item:
        errors.append(f"test: must be {item}")
    verdict = doc.get("verdict")
    if verdict not in DIAGNOSIS_VERDICTS:
        errors.append(f"verdict: one of {', '.join(DIAGNOSIS_VERDICTS)}")
    if verdict == "CODE_DEFECT" and doc.get("fix"):
        errors.append("fix: a CODE_DEFECT is fixed by the builder; give no test fix")
    if verdict == "CODE_DEFECT" and doc.get("fix_within_contract") is False:
        errors.append("fix_within_contract: false only for a TEST_DEFECT whose contract entry contradicts the spec")
    fix = doc.get("fix")
    if verdict == "TEST_DEFECT" and doc.get("fix_within_contract") is True \
            and not (isinstance(fix, str) and fix.strip()):
        errors.append("fix: a TEST_DEFECT fixable within the contract must say what to fix")
    return errors


CHECK_KINDS = ("diagnosis", "triage", "design", "check", "audit", "check-audit", "bindings")


def check_agent_file(kind: str, doc: dict, item: str | None, round_no: int | None) -> list[str]:
    """The format errors of one agent file of the given kind, for the current item; `bindings` and
    `design` need the run and are checked by their callers."""
    if kind == "diagnosis":
        return check_diagnosis(doc, item)
    if kind == "triage":
        return check_triage(doc, item, round_no)
    if kind == "check":
        return check_check(doc, item)
    if kind in ("audit", "check-audit"):
        return check_audit(doc, ("test", "check") if kind == "check-audit" else None)
    raise ValueError(f"check_agent_file has no check for kind {kind!r}")


TRIAGE_VERDICTS = ("equivalent", "unspecified", "permitted_by_spec", "missing_behaviour", "weak_assertion")
PERMIT_FIELDS = ("change", "clause", "approval")  # a permitted_by_spec triage names all three (D24)
TIERS = ("every_change", "checkpoint")
ISOLATIONS = ("none", "tmp_dir", "own_process")


def _without_nulls(doc: dict, keys: tuple[str, ...]) -> dict:
    """Design §3 writes an unused optional field as `null`: read it as absent."""
    return {k: v for k, v in doc.items() if not (k in keys and v is None)}


def check_triage(doc: dict, item: str, round_no: int) -> list[str]:
    """§3 triage: one verdict per item; `for_test` names the test of a missed kill (`<id>@T<k>`); a
    `permitted_by_spec` names its `change`, `clause` and `approval` (D24: their content is checked
    against the spec and the run's adjudications by ptm_spec_gaps.permitted_errors)."""
    doc = _without_nulls(doc, ("for_test", "test", *PERMIT_FIELDS))
    errors = _require(doc, "triage", {"round": int, "mutant": str, "for_test?": str, "verdict": str,
                                      "behaviour": str, "test?": str, "reason": str,
                                      **{f"{field}?": str for field in PERMIT_FIELDS}})
    gremlin, _, for_test = item.partition("@")
    if doc.get("round") != round_no:
        errors.append(f"round must be {round_no}")
    if doc.get("mutant") != gremlin:
        errors.append(f"mutant: must be {gremlin}")
    if (doc.get("for_test") or "") != for_test:
        errors.append(f"for_test: must be {for_test or 'absent or null'}")
    if doc.get("verdict") not in TRIAGE_VERDICTS:
        errors.append(f"verdict: one of {', '.join(TRIAGE_VERDICTS)}")
    if doc.get("verdict") == "weak_assertion" and not doc.get("test"):
        errors.append("test: a weak_assertion names the covering test that does not assert the change")
    if doc.get("verdict") == "permitted_by_spec":
        errors += [f"{field}: a permitted_by_spec triage names it (D24)" for field in PERMIT_FIELDS if not doc.get(field)]
    return errors


def check_design(doc: dict, run, item: str) -> list[str]:
    """§3 design: a new test with pass-1 plan and design fields, or added outcomes for one test."""
    doc = _without_nulls(doc, ("strengthen",))
    action = doc.get("action")
    common = {"round": int, "mutant": str, "action": str, "strengthen?": str, "killed_by": str}
    if action == "strengthen":
        errors = _require(doc, "design", {**common, "added_then": list})
        if doc.get("strengthen") not in {t["id"] for t in run.tests()}:
            errors.append("strengthen: must name a test of the run")
    elif action == "new_test":
        errors = _require(doc, "design", {**common, **TEST_PLAN_FIELDS, "behaviour": str, "test_file": str,
                                          "test_name": str, "in_process": bool, "tier": str, "parallel": dict})
        errors += _new_test_errors(doc, run)
    else:
        return ["action: new_test or strengthen"]
    if doc.get("round") != run.state["round"]:
        errors.append(f"round must be {run.state['round']}")
    if doc.get("mutant") != item.partition("@")[0]:
        errors.append(f"mutant: must be {item.partition('@')[0]}")
    for key in ("then", "anti_gaming", "added_then"):
        errors += _strings(doc[key], key) if isinstance(doc.get(key), list) else []
    return errors


def _new_test_errors(doc: dict, run) -> list[str]:
    errors = []
    test_file = doc.get("test_file")
    if isinstance(test_file, str) and (not PYTEST_FILE.fullmatch(PurePosixPath(test_file).name)
                                       or PurePosixPath(test_file).is_absolute()):
        errors.append("test_file: a project-relative test_*.py or *_test.py path")
    if doc.get("tier") not in TIERS:
        errors.append(f"tier: one of {', '.join(TIERS)}")
    parallel = doc.get("parallel") if isinstance(doc.get("parallel"), dict) else {}
    errors += _require(parallel, "parallel", {"resources?": list, "isolation": str, "serial_with?": list})
    if parallel.get("isolation") not in ISOLATIONS:
        errors.append(f"parallel.isolation: one of {', '.join(ISOLATIONS)}")
    tests = run.tests()
    if any((t["test_file"], t["test_name"]) == (test_file, doc.get("test_name")) for t in tests):
        errors.append("test_file::test_name is already a test of the run")
    if sum(1 for t in tests if t["test_file"] == test_file) >= MAX_TESTS_PER_FILE:
        errors.append(f"test_file: already holds {MAX_TESTS_PER_FILE} tests of the run; use another file")
    return errors
