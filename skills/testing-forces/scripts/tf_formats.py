"""The JSON formats of a testing-forces run: every fragment, check and audit an agent writes.

INTENT: Say, deterministically, whether one agent file has the shape references/schema.md gives it,
    so tf_run.py merges only well-formed work.
OWNS: The format checks of the evaluation, contract (with its evaluation trace), behaviour, FORCES,
    design (with its expected kills), check and audit files; the FORCES item fields; the
    pytest-gremlins operator names a kill may use; the most contract tests one test_file may hold
    (MAX_TESTS_PER_FILE).
INPUTS: One parsed JSON document, the current item, and the accepted test contract where a check
    depends on it.
OUTPUTS: A list of error strings, each naming the field at fault; empty when the file is valid.
INVARIANTS: Each FORCES item covers every test of the contract exactly once. A design's expected
    kills name one of its own stubs and one of the five operators, and may be empty only when the
    test's FORCES MUTATION determination is `not_required` or the design gives a non-empty
    `no_kill_reason`, which never stands beside listed kills. A design is refused when its
    test_file already holds MAX_TESTS_PER_FILE other tests of the contract.
EXCLUDES: Reading run files, refusing an attempt and FAILURE_CAP (tf_loop.py); writing state,
    merging, phase order and ROUND_CAP (tf_run.py); CHECK_CAP (tf_tests_phase.py); judging content
    (the agents); stub and red checks (tf_code_checks.py).
DEPENDS_ON: tf_code_checks.py for parsing a stub signature.
SOURCE_OF_TRUTH: references/schema.md.
"""

from __future__ import annotations

import re
from pathlib import Path, PurePosixPath

from tf_code_checks import _signature_params

SHA = re.compile(r"^[0-9a-f]{64}$")
SEVERITIES = ("critical", "major", "minor")
SERIOUS = frozenset({"critical", "major"})
# The five built-in pytest-gremlins operators: the only mutations an expected kill may name.
GREMLINS_OPERATORS = ("comparison", "boundary", "boolean", "arithmetic", "return")
PYTEST_FILE = re.compile(r"test_.*\.py|.*_test\.py|conftest\.py")  # names pytest collects
# The most contract tests one test_file may hold. Why: code-commander's coding skill refuses an
# edited file over 500 lines, and a live run's 23 tests in one file came to 572 lines, about 25 a
# test; 10 tests is about 250 lines, so a file stays under 500 even at twice that average size.
MAX_TESTS_PER_FILE = 10
# FORCES item -> (per-test fields, allowed values of its enumerated fields), in the diagram's order.
# Each records what the second pass will need for a test. Two also act in this pass: MUTATION
# decides whether a design may leave expected_kills empty without a no_kill_reason, and PARALLEL
# schedules the final gate's concurrent red checks (tf_tests_phase.py).
FORCES_ITEMS = {
    "INCREMENTAL": ({"tier": str, "impact_note?": str}, {"tier": ("every_change", "checkpoint")}),
    "MUTATION": ({"mutation": str, "reason": str}, {"mutation": ("required", "not_required")}),
    "IMPROVEMENT": ({"improvement": str, "reason": str}, {"improvement": ("watch", "none")}),
    "PARALLEL": ({"resources?": list, "isolation": str, "serial_with?": list},
                 {"isolation": ("none", "tmp_dir", "own_process")}),
}


# ---------------------------------------------------------------- format checks


def _require(obj: dict, where: str, fields: dict[str, type]) -> list[str]:
    """Only these fields, each of its type; a name ending in '?' may be absent or empty, any other is
    required and, if a string or list, non-empty."""
    errors = []
    wanted = {name.rstrip("?"): (kind, name.endswith("?")) for name, kind in fields.items()}
    for extra in sorted(set(obj) - set(wanted)):
        errors.append(f"{where}: unknown field {extra!r}")
    for name, (kind, optional) in wanted.items():
        if name not in obj:
            if not optional:
                errors.append(f"{where}: missing field {name!r}")
        elif not isinstance(obj[name], kind) or isinstance(obj[name], bool) and kind is int:
            errors.append(f"{where}.{name}: must be {kind.__name__}")
        elif kind in (str, list) and not optional and not obj[name]:
            errors.append(f"{where}.{name}: must not be empty")
    return errors


def _strings(values: list, where: str) -> list[str]:
    return [f"{where}[{i}]: must be a non-empty string" for i, v in enumerate(values)
            if not isinstance(v, str) or not v.strip()]


def check_evaluation(doc: dict) -> list[str]:
    errors = _require(doc, "evaluation", {"round": int, "behaviours": list, "seams": list,
                                          "dependencies?": list, "risks?": list, "open_questions?": list})
    for i, b in enumerate(doc.get("behaviours", [])):
        errors += _require(b, f"behaviours[{i}]", {"statement": str, "source": str}) if isinstance(b, dict) \
            else [f"behaviours[{i}]: must be an object"]
    for i, s in enumerate(doc.get("seams", [])):
        errors += _require(s, f"seams[{i}]", {"name": str, "kind": str, "why": str}) if isinstance(s, dict) \
            else [f"seams[{i}]: must be an object"]
    for key in ("dependencies", "risks", "open_questions"):
        errors += _strings(doc.get(key, []), key) if isinstance(doc.get(key, []), list) else []
    return errors


def check_contract_fragment(doc: dict, evaluation_count: int) -> list[str]:
    errors = _require(doc, "contract", {"round": int, "component": str, "behaviours": list,
                                        "dropped?": list})
    seen = set()
    for i, b in enumerate(doc.get("behaviours", [])):
        if not isinstance(b, dict):
            errors.append(f"behaviours[{i}]: must be an object")
            continue
        errors += _require(b, f"behaviours[{i}]", {"id": str, "statement": str, "source": str,
                                                   "from_evaluation?": list})
        if "from_evaluation" not in b:  # required; empty for a behaviour the evaluation missed
            errors.append(f"behaviours[{i}]: missing field 'from_evaluation'")
        bid = b.get("id")
        if isinstance(bid, str) and not re.fullmatch(r"B[1-9]\d*", bid):
            errors.append(f"behaviours[{i}].id: must be B<n>")
        if bid in seen:
            errors.append(f"behaviours[{i}].id: {bid} repeats")
        seen.add(bid)
    return errors + _evaluation_trace(doc, evaluation_count)


def _is_index(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _evaluation_trace(doc: dict, count: int) -> list[str]:
    """Every behaviour of the accepted evaluation is traced by a contract behaviour or dropped.

    Why: box C builds the contract "so as to avoid missing any behavior listed"; a deterministic
    trace keeps a silent drop from depending on the auditor noticing it.
    """
    errors, traced = _traced_indices(doc, count)
    dropped = set()
    for i, d in enumerate(doc["dropped"] if isinstance(doc.get("dropped"), list) else []):
        if not isinstance(d, dict):
            errors.append(f"dropped[{i}]: must be an object")
            continue
        errors += _require(d, f"dropped[{i}]", {"index": int, "reason": str})
        index = d.get("index")
        if not _is_index(index):
            continue
        if not 0 <= index < count:
            errors.append(f"dropped[{i}].index: {index} is out of range "
                          f"({count} evaluation behaviours)")
        elif index in traced:
            errors.append(f"dropped[{i}].index: {index} is both traced and dropped")
        elif index in dropped:
            errors.append(f"dropped[{i}].index: {index} repeats")
        dropped.add(index)
    errors += [f"evaluation behaviour {k} is neither traced nor dropped"
               for k in range(count) if k not in traced | dropped]
    return errors


def _traced_indices(doc: dict, count: int) -> tuple[list[str], set[int]]:
    """The evaluation indices the contract's `from_evaluation` lists name, and the bad ones."""
    errors, traced = [], set()
    for i, b in enumerate(doc["behaviours"] if isinstance(doc.get("behaviours"), list) else []):
        indices = b.get("from_evaluation") if isinstance(b, dict) else None
        for j, index in enumerate(indices if isinstance(indices, list) else []):
            if not _is_index(index):
                errors.append(f"behaviours[{i}].from_evaluation[{j}]: must be int")
            elif not 0 <= index < count:
                errors.append(f"behaviours[{i}].from_evaluation: {index} is out of range "
                              f"({count} evaluation behaviours)")
            else:
                traced.add(index)
    return errors, traced


TEST_PLAN_FIELDS = {"title": str, "seam": str, "given": str, "when": str, "then": list, "anti_gaming": list}


def check_behaviour_fragment(doc: dict, item: str) -> list[str]:
    errors = _require(doc, "behaviour", {"round": int, "behaviour": str, "tests": list})
    if doc.get("behaviour") != item:
        errors.append(f"behaviour: must be {item}")
    for i, t in enumerate(doc.get("tests", [])):
        if not isinstance(t, dict):
            errors.append(f"tests[{i}]: must be an object")
            continue
        errors += _require(t, f"tests[{i}]", TEST_PLAN_FIELDS)
        for key in ("then", "anti_gaming"):
            errors += _strings(t.get(key, []), f"tests[{i}].{key}") if isinstance(t.get(key), list) else []
    return errors


def check_forces_fragment(doc: dict, item: str, contract: dict | None) -> list[str]:
    """One FORCES item: a determination for every test of the contract, each exactly once.

    Why: the diagram's boxes go "over all the tests in the JSON contract"; a test left out would
    reach the second pass with nothing decided for it.
    """
    errors = _require(doc, "forces", {"round": int, "item": str, "tests": list})
    if doc.get("item") != item:
        errors.append(f"item: must be {item}")
    test_ids = [t["id"] for t in contract["tests"]] if contract else []
    entries: dict[str, dict] = {}
    for i, entry in enumerate(doc["tests"] if isinstance(doc.get("tests"), list) else []):
        where = f"tests[{i}]"
        if not isinstance(entry, dict):
            errors.append(f"{where}: must be an object")
            continue
        errors += _forces_entry(entry, where, item)
        test_id = entry.get("test")
        if not isinstance(test_id, str):
            continue
        if test_id in entries:
            errors.append(f"{where}.test: {test_id} repeats")
        elif test_id not in test_ids:
            errors.append(f"{where}.test: {test_id} is not a test of the contract")
        entries[test_id] = entry
    errors += [f"tests: {t} is missing" for t in test_ids if t not in entries]
    if item == "PARALLEL":
        errors += _serial_conflicts(entries, test_ids)
    return errors


def _forces_entry(entry: dict, where: str, item: str) -> list[str]:
    fields, choices = FORCES_ITEMS[item]
    errors = _require(entry, where, {"test": str, **fields})
    for name, allowed in choices.items():
        if isinstance(entry.get(name), str) and entry[name] and entry[name] not in allowed:
            errors.append(f"{where}.{name}: one of {', '.join(allowed)}")
    for name in ("resources", "serial_with"):
        if isinstance(entry.get(name), list):
            errors += _strings(entry[name], f"{where}.{name}")
    return errors


def _serial_conflicts(entries: dict[str, dict], test_ids: list[str]) -> list[str]:
    """`serial_with` names real other tests, and a conflict is listed by both of its tests."""
    errors = []
    for test_id, entry in entries.items():
        for other in entry.get("serial_with") if isinstance(entry.get("serial_with"), list) else []:
            if not isinstance(other, str):
                continue
            if other == test_id:
                errors.append(f"{test_id}.serial_with: a test is never serial with itself")
            elif other not in test_ids:
                errors.append(f"{test_id}.serial_with: {other} is not a test of the contract")
            elif other in entries and test_id not in (entries[other].get("serial_with") or []):
                errors.append(f"{test_id}.serial_with lists {other}: "
                              f"{other} must list {test_id} in serial_with")
    return errors


def check_design_fragment(doc: dict, item: str, contract: dict | None) -> list[str]:
    errors = _require(doc, "design", {"round": int, "test": str, "test_file": str, "test_name": str,
                                      "stubs": list, "fixtures?": list, "doubles?": list,
                                      "shared_resources?": list, "in_process": bool,
                                      "added_then?": list, "expected_kills?": list,
                                      "no_kill_reason?": str})
    if doc.get("test") != item:
        errors.append(f"test: must be {item}")
    test_file = doc.get("test_file")
    if isinstance(test_file, str) and (not test_file.endswith(".py") or Path(test_file).is_absolute()):
        errors.append("test_file: must be a project-relative .py path")
    for i, s in enumerate(doc.get("stubs", [])):
        if not isinstance(s, dict):
            errors.append(f"stubs[{i}]: must be an object")
            continue
        errors += _require(s, f"stubs[{i}]", {"path": str, "symbol": str, "signature": str})
        if isinstance(s.get("signature"), str) and _signature_params(s["signature"]) is None:
            errors.append(f"stubs[{i}].signature: must parse as a Python def or class line")
        if isinstance(s.get("path"), str) and PYTEST_FILE.fullmatch(PurePosixPath(s["path"]).name):
            errors.append(f"stubs[{i}].path: a test_*.py, *_test.py or conftest.py file; "
                          "pytest would collect it as a test or test configuration")
    for key in ("fixtures", "doubles", "shared_resources", "added_then"):
        errors += _strings(doc.get(key, []), key) if isinstance(doc.get(key, []), list) else []
    errors += _check_expected_kills(doc) + _check_no_kill_reason(doc)
    if not doc.get("expected_kills") and "no_kill_reason" not in doc \
            and _mutation_required(contract, item):
        errors.append("expected_kills: must not be empty: FORCES MUTATION marks this test "
                      "required; or give no_kill_reason")
    if contract and not errors:
        errors += (_stub_conflicts(doc, contract) + _node_conflicts(doc, contract)
                   + _crowded_test_file(doc, contract))
    return errors


def _check_expected_kills(doc: dict) -> list[str]:
    """Each expected kill names a pytest-gremlins mutant inside one of this test's own stubs.

    Why: the mutation-testing pass later mutates the real code behind those stubs with Gremlins'
    built-in operators; a kill pinned to a symbol the test never calls, or to a mutation no
    operator makes, could never be checked.
    """
    errors = []
    symbols = {s.get("symbol") for s in doc.get("stubs", []) if isinstance(s, dict)}
    for i, k in enumerate(doc.get("expected_kills", []) if isinstance(doc.get("expected_kills"), list) else []):
        if not isinstance(k, dict):
            errors.append(f"expected_kills[{i}]: must be an object")
            continue
        errors += _require(k, f"expected_kills[{i}]", {"symbol": str, "operator": str,
                                                       "mutation": str, "killed_by": str})
        if isinstance(k.get("operator"), str) and k["operator"] not in GREMLINS_OPERATORS:
            errors.append(f"expected_kills[{i}].operator: one of {', '.join(GREMLINS_OPERATORS)}")
        if isinstance(k.get("symbol"), str) and k["symbol"] not in symbols:
            errors.append(f"expected_kills[{i}].symbol: {k['symbol']!r} is not one of this test's stubs")
    return errors


def _check_no_kill_reason(doc: dict) -> list[str]:
    """`no_kill_reason` says why no listed mutant is reachable, and stands only in place of kills.

    Why: a design whose MUTATION is `required` had to list kills even when none was reachable
    through its seam, and designers invented contrived or order-dependent ones to fill the list.
    """
    reason = doc.get("no_kill_reason")
    if not isinstance(reason, str):
        return []  # absent, or a wrong type _require already reports
    if not reason.strip():
        return ["no_kill_reason: must be a non-empty string"]
    if doc.get("expected_kills"):
        return ["no_kill_reason: only when expected_kills is empty"]
    return []


def _mutation_required(contract: dict | None, test_id: str) -> bool:
    """False only when the accepted FORCES MUTATION item marks this test `not_required`."""
    test = next((t for t in contract["tests"] if t["id"] == test_id), {}) if contract else {}
    return test.get("forces", {}).get("mutation", {}).get("mutation") != "not_required"


def _node_conflicts(doc: dict, contract: dict) -> list[str]:
    """No two tests may name the same pytest node."""
    node = (doc["test_file"], doc["test_name"])
    return [f"test_file::test_name is already {t['id']}'s" for t in contract["tests"]
            if t["id"] != doc["test"] and (t.get("test_file"), t.get("test_name")) == node]


def _crowded_test_file(doc: dict, contract: dict) -> list[str]:
    """No test_file takes more than MAX_TESTS_PER_FILE tests of the contract.

    Why: one file holding every test passed the 500-line limit on an edited file mid-run and
    paused code-commander for a human decision.
    """
    held = sum(1 for t in contract["tests"]
               if t["id"] != doc["test"] and t.get("test_file") == doc["test_file"])
    if held < MAX_TESTS_PER_FILE:
        return []
    return [f"test_file: {doc['test_file']} already holds {held} tests of the contract, the most "
            f"one file may hold ({MAX_TESTS_PER_FILE}); put this test in another file"]


def _stub_conflicts(doc: dict, contract: dict) -> list[str]:
    """The same stub declared by another test must carry the same signature."""
    known = {(s["path"], s["symbol"]): (t["id"], s["signature"])
             for t in contract["tests"] if t["id"] != doc["test"] for s in t.get("stubs", [])}
    errors = []
    for s in doc["stubs"]:
        other = known.get((s["path"], s["symbol"]))
        if other and other[1] != s["signature"]:
            errors.append(f"stub {s['path']}::{s['symbol']}: {other[0]} declares {other[1]!r}")
    return errors


def check_check(doc: dict, item: str) -> list[str]:
    errors = _require(doc, "check", {"round": int, "test": str, "test_file_sha256": str,
                                     "verdict": str, "findings?": list})
    if doc.get("test") != item:
        errors.append(f"test: must be {item}")
    if doc.get("verdict") not in ("MATCH", "MISMATCH"):
        errors.append("verdict: must be MATCH or MISMATCH")
    errors += _findings(doc.get("findings", []), targets=None)
    serious = any(f.get("severity") in SERIOUS for f in doc.get("findings", []) if isinstance(f, dict))
    if doc.get("verdict") in ("MATCH", "MISMATCH") and (doc["verdict"] == "MISMATCH") != serious:
        errors.append("verdict: MISMATCH exactly when a finding is critical or major")
    return errors


def check_audit(doc: dict, targets: tuple[str, ...] | None) -> list[str]:
    errors = _require(doc, "audit", {"round": int, "target_sha256": str, "verdict": str, "findings?": list})
    if isinstance(doc.get("target_sha256"), str) and not SHA.fullmatch(doc["target_sha256"]):
        errors.append("target_sha256: must be a sha256 hex digest")
    errors += _findings(doc.get("findings", []), targets)
    serious = any(f.get("severity") in SERIOUS for f in doc.get("findings", []) if isinstance(f, dict))
    if doc.get("verdict") not in ("CLEAN", "ISSUES"):
        errors.append("verdict: must be CLEAN or ISSUES")
    elif (doc["verdict"] == "ISSUES") != serious:
        errors.append("verdict: ISSUES exactly when a finding is critical or major")
    return errors


def _findings(findings: list, targets: tuple[str, ...] | None) -> list[str]:
    errors = []
    fields = {"id": str, "severity": str, "issue": str, "evidence": str}
    if targets:
        fields["target"] = str
    for i, f in enumerate(findings):
        if not isinstance(f, dict):
            errors.append(f"findings[{i}]: must be an object")
            continue
        errors += _require(f, f"findings[{i}]", fields)
        if f.get("severity") not in SEVERITIES:
            errors.append(f"findings[{i}].severity: one of {', '.join(SEVERITIES)}")
        if targets and f.get("target") not in targets:
            errors.append(f"findings[{i}].target: one of {', '.join(targets)}")
    return errors
