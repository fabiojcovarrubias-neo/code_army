"""The JSON formats of a deploy-testing-forces run: the evaluation, write and audit files.

INTENT: Say, deterministically, whether one agent file has the shape references/schema.md gives it,
    and whether a write round covers every rule and boundary within each rule's budget.
OWNS: The tiers and their default budgets; the row kinds, ICAA outcomes, severities and response
    actions; the format checks of the evaluation, write, audit and parallel amendment files (an
    amendment lists every accepted seam and row once); the coverage, budget,
    boundary-claim, cut-id and response checks of a write round.
INPUTS: One parsed JSON document, plus the accepted evaluation, the previous round's audit and the
    ids cut in earlier rounds where a check depends on them.
OUTPUTS: A list of error strings, each naming the field at fault; empty when the file is valid.
INVARIANTS: Every rule is covered and none exceeds its budget; every boundary is claimed by a row
    that lists its rule and a stub at its seam; a cut id is never reused; an audit is ISSUES
    exactly when a finding is critical, major or redundant.
EXCLUDES: Reading run files, refusals and caps (lt_run.py); the source checks of boundaries
    (lt_boundaries.py) and Hypothesis settings (lt_source_checks.py); the stub and red checks
    (testing-forces); judging content (the agents).
DEPENDS_ON: testing-forces tf_formats.py (`_require`, `_strings`, `_stub_conflicts`,
    `_node_conflicts`, `PYTEST_FILE`, `MAX_TESTS_PER_FILE`, `SHA`) and tf_code_checks.py
    (`_parse_def`, `_signature_params`), imported, never copied.
SOURCE_OF_TRUTH: references/schema.md "Evaluation", "Tests", "Format and coverage", "ICAA outcome",
    "Audit", "Parallel amendment".
"""

from __future__ import annotations

import ast
import re
from functools import partial

from tf_code_checks import _parse_def, _signature_params
from tf_formats import (
    MAX_TESTS_PER_FILE,
    PYTEST_FILE,
    SHA,
    _node_conflicts,
    _require,
    _strings,
    _stub_conflicts,
)

TIER_BUDGETS = {"high": 2, "medium": 1, "low": 1}  # decision Q2: tiers by the rule's form
TIER_ORDER = ("low", "medium", "high")
KINDS = ("property", "table", "example")
VERIFIED = ("VERIFIED_LOCAL", "READY_FOR_PR_REVIEW")
# master-coder-ICAA SKILL.md §8 outcomes
ICAA_OUTCOMES = VERIFIED + ("INCOMPLETE", "BLOCKED", "FAILED", "WRITER_COLLISION")
SEVERITIES = ("critical", "major", "redundant", "minor")
HOLDING = frozenset({"critical", "major", "redundant"})  # decision Q3: redundant holds like major
ACTIONS = ("fixed", "cut", "merged", "disputed")
ROW_FIELDS = {"id": str, "rules": list, "kind": str, "title?": str, "seam": str, "given": str,
              "when": str, "then": list, "anti_gaming": list, "boundaries": list, "test_file": str,
              "test_name": str, "stubs": list, "in_process": bool, "resources?": list,
              "isolation?": str, "serial_with?": list, "tier?": str, "fixtures?": list,
              "doubles?": list}
LIST_FIELDS = ("rules", "then", "anti_gaming", "boundaries", "resources", "serial_with", "fixtures",
               "doubles")
FIELDS_KEPT_EMPTY = ("anti_gaming", "boundaries")  # required, may be empty
ISOLATIONS = ("none", "tmp_dir", "own_process")
TIERS_INCREMENTAL = ("every_change", "checkpoint")


# ---------------------------------------------------------------- evaluation


def check_evaluation(doc: dict) -> list[str]:
    errors = _require(doc, "evaluation", {"round": int, "rules": list, "seams": list,
                                          "boundaries?": list, "open_questions?": list})
    questions = doc.get("open_questions", [])
    errors += _strings(questions, "open_questions") if isinstance(questions, list) else []
    rules = _well_formed(_objects(doc, "rules", errors), _rule_errors, errors)
    seams = _well_formed(_objects(doc, "seams", errors), _seam_errors, errors)
    errors += _unique_ids(rules, "rules", r"R[1-9]\d*")
    errors += _unique_ids(seams, "seams", None, key="name")
    rule_ids = {r.get("id") for r in rules}
    seams_by_name = {s.get("name"): s for s in seams}
    check = partial(_boundary_errors, rule_ids=rule_ids, seams_by_name=seams_by_name)
    boundaries = _well_formed(_objects(doc, "boundaries", errors), check, errors)
    return errors + _unique_ids(boundaries, "boundaries", r"BD[1-9]\d*")


def _well_formed(items: list[dict], check, errors: list[str]) -> list[dict]:
    """The items `check` finds no error in; their errors go to `errors`. Only these items take
    part in later cross-checks, so a wrong-typed value is refused, never used as a key."""
    kept = []
    for i, item in enumerate(items):
        found = check(item, i)
        errors += found
        if not found:
            kept.append(item)
    return kept


def _objects(doc: dict, key: str, errors: list[str]) -> list[dict]:
    """The list's objects; a non-object entry is reported once and skipped."""
    values = doc.get(key, [])
    if not isinstance(values, list):
        return []
    errors += [f"{key}[{i}]: must be an object" for i, v in enumerate(values)
               if not isinstance(v, dict)]
    return [v for v in values if isinstance(v, dict)]


def _unique_ids(items: list[dict], where: str, pattern: str | None, key: str = "id") -> list[str]:
    errors, seen = [], set()
    for i, item in enumerate(items):
        value = item.get(key)
        if pattern and isinstance(value, str) and not re.fullmatch(pattern, value):
            errors.append(f"{where}[{i}].{key}: {value!r} must match {pattern}")
        if value in seen:
            errors.append(f"{where}[{i}].{key}: {value!r} repeats")
        seen.add(value)
    return errors


def _rule_errors(rule: dict, i: int) -> list[str]:
    where = f"rules[{i}]"
    errors = _require(rule, where, {"id": str, "statement": str, "source": str, "risk": str,
                                    "risk_reason": str, "budget": int, "budget_reason?": str})
    if errors:
        return errors
    if rule["risk"] not in TIER_BUDGETS:
        return errors + [f"{where}.risk: one of {', '.join(TIER_BUDGETS)}"]
    budget = rule["budget"]
    if budget < 1:
        errors.append(f"{where}.budget: at least 1")
    elif budget > TIER_BUDGETS.get(rule.get("risk"), budget) \
            and not str(rule.get("budget_reason", "")).strip():
        errors.append(f"{where}.budget: above the {rule['risk']} default "
                      f"{TIER_BUDGETS[rule['risk']]}; give budget_reason")
    return errors


def _seam_errors(seam: dict, i: int) -> list[str]:
    errors = _require(seam, f"seams[{i}]", {"name": str, "path": str, "symbol": str,
                                            "signature": str, "resources?": list})
    if isinstance(seam.get("signature"), str) and _signature_params(seam["signature"]) is None:
        errors.append(f"seams[{i}].signature: must parse as a Python def or class line")
    return errors + _seam_resources_errors(seam, i)


def _seam_resources_errors(seam: dict, i: int) -> list[str]:
    """Required, possibly empty: an empty list is the evaluator's audited state-free claim (R4)."""
    if "resources" not in seam:
        return [f"seams[{i}].resources: required list (empty when the spec states no shared state)"]
    resources = seam["resources"]
    return _strings(resources, f"seams[{i}].resources") if isinstance(resources, list) else []


def seam_parameters(seam: dict) -> list[str] | None:
    """The parameters a caller passes to the seam, in order (`self`/`cls` left out for a method);
    None when its signature is not a def."""
    node = _parse_def(seam.get("signature", ""))
    if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return None
    names = [a.arg for a in node.args.posonlyargs + node.args.args + node.args.kwonlyargs]
    if "." in seam.get("symbol", "") and names and names[0] in ("self", "cls"):
        names = names[1:]
    return names


def _boundary_errors(b: dict, i: int, rule_ids: set, seams_by_name: dict[str, dict]) -> list[str]:
    where = f"boundaries[{i}]"
    errors = _require(b, where, {"id": str, "rule": str, "seam": str, "args": dict,
                                 "expect": str})
    if errors:
        return errors
    if not re.fullmatch(r"BD[1-9]\d*", b["id"]):
        errors.append(f"{where}.id: {b['id']!r} must match BD<n>")
    if b["rule"] not in rule_ids:
        errors.append(f"{where}.rule: {b['rule']!r} is not a rule of the evaluation")
    seam = seams_by_name.get(b.get("seam"))
    if seam is None:
        errors.append(f"{where}.seam: {b['seam']!r} is not a seam of the evaluation")
    if not b["args"]:
        errors.append(f"{where}.args: must name at least one parameter")
    params = seam_parameters(seam) if seam else None
    if params is not None:
        errors += [f"{where}.args: {name!r} is not a parameter of {seam['name']}"
                   for name in b["args"] if name not in params]
    return errors


# ---------------------------------------------------------------- the parallel amendment


def check_amendment(doc: dict, evaluation: dict, rows: list[dict]) -> list[str]:
    """Every seam of the accepted evaluation and every row of the accepted write round exactly
    once, each with its `resources` (a list of non-empty strings, possibly empty) and `evidence`."""
    errors = _require(doc, "amendment", {"round": int, "seams": list, "tests": list})
    errors += _listing_errors(_objects(doc, "seams", errors), "seams", "name",
                              {s["name"] for s in evaluation["seams"]})
    return errors + _listing_errors(_objects(doc, "tests", errors), "tests", "id",
                                    {r["id"] for r in rows})


def _listing_errors(items: list[dict], where: str, key: str, expected: set[str]) -> list[str]:
    """Each entry well-formed, and the listed names exactly `expected`, each once."""
    errors = []
    for i, item in enumerate(items):
        here = f"{where}[{i}]"
        errors += _require(item, here, {key: str, "resources?": list, "evidence": str})
        errors += _resources_errors(item, here) + _evidence_errors(item, here)
    names = [(f"{where}[{i}].{key}", item[key]) for i, item in enumerate(items)
             if isinstance(item.get(key), str)]  # a wrong-typed name is never used as a key
    return (errors + _unknown_errors(names, where, expected) + _repeat_errors(names)
            + _missing_errors(names, where, expected))


def _unknown_errors(names: list[tuple[str, str]], where: str, expected: set[str]) -> list[str]:
    return [f"{here}: {name!r} is not one of the run's {where}" for here, name in names
            if name not in expected]


def _repeat_errors(names: list[tuple[str, str]]) -> list[str]:
    listed = [name for _, name in names]
    return [f"{here}: {name!r} repeats" for i, (here, name) in enumerate(names)
            if name in listed[:i]]


def _missing_errors(names: list[tuple[str, str]], where: str, expected: set[str]) -> list[str]:
    return [f"{where}: {name!r} is missing" for name in sorted(expected - {n for _, n in names})]


def _resources_errors(item: dict, here: str) -> list[str]:
    """`resources` is required (an empty list is the audited claim of no shared state)."""
    if "resources" not in item:
        return [f"{here}: missing field 'resources' (empty when no shared state)"]
    resources = item["resources"]
    return _strings(resources, f"{here}.resources") if isinstance(resources, list) else []


def _evidence_errors(item: dict, here: str) -> list[str]:
    evidence = item.get("evidence")
    blank = isinstance(evidence, str) and not evidence.strip()
    return [f"{here}.evidence: must say where the claim comes from"] if blank else []


# ---------------------------------------------------------------- write: ICAA fields


def check_icaa(doc: dict) -> list[str]:
    """The ICAA fields alone, checked before anything else so the outcome can route the file."""
    errors = []
    if doc.get("icaa_outcome") not in ICAA_OUTCOMES:
        errors.append(f"icaa_outcome: one of {', '.join(ICAA_OUTCOMES)}")
    for key in ("icaa_open", "evaluation_defects"):
        if not isinstance(doc.get(key), list):
            errors.append(f"{key}: required list")
        else:  # routing quotes them in a refusal or a block
            errors += _strings(doc[key], key)
    audits = doc.get("icaa_audits")
    if not isinstance(audits, int) or isinstance(audits, bool) or audits < 0:
        errors.append("icaa_audits: required count of icaa-auditor calls")
    return errors


# ---------------------------------------------------------------- write


def check_write(doc: dict, evaluation: dict, previous_audit: dict | None,
                cut: frozenset[str]) -> list[str]:
    """§6.1 in full: shapes, then (on well-formed rows) coverage, budgets, nodes, stubs, boundaries
    and, from round 2, the responses to the previous audit."""
    # icaa_open and evaluation_defects are required but may be empty: check_icaa requires them.
    top = {"round": int, "tests": list, "icaa_outcome": str, "icaa_open?": list,
           "icaa_audits": int, "evaluation_defects?": list, "responses?": list}
    errors = _require(doc, "write", top) + check_icaa(doc)
    rows = _objects(doc, "tests", errors)
    for i, row in enumerate(rows):
        errors += _row_errors(row, i)
    if errors:
        return errors
    errors += _unique_ids(rows, "tests", r"T[1-9]\d*")
    errors += [f"{r['id']}: the id was cut in an earlier round; use a new id" for r in rows
               if r["id"] in cut]
    errors += _coverage_errors(rows, evaluation) + _file_errors(rows)
    errors += _seam_stub_errors(rows, evaluation) + _claim_errors(rows, evaluation)
    if doc["round"] > 1 and previous_audit is None:  # fail closed: never answer findings unseen
        errors.append("the previous audit is required from round 2; it was not given")
    elif doc["round"] > 1:
        errors += _response_errors(doc, rows, previous_audit)
    return errors


def check_added_row(row: object, rows: list[dict], evaluation: dict, test_id: str) -> list[str]:
    """One suite-improvement row added to the accepted `rows`: its shape, the id it was opened
    for, rules of the evaluation (it adds no rule, contract §11.5), and the write round's node,
    stub, seam and boundary checks over all rows. Budgets are not checked: an improvement adds a
    test beyond them by design (contract §3.6.1)."""
    if not isinstance(row, dict):
        return ["tests[0]: must be an object"]
    if errors := _row_errors(row, 0):
        return errors
    errors = [] if row["id"] == test_id else [f"tests[0].id: must be {test_id}, the id opened"]
    rules = {r["id"]: r for r in evaluation["rules"]}
    errors += [f"{row['id']}.rules: {rid!r} is not a rule of the evaluation" for rid in row["rules"]
               if rid not in rules] or ([] if row["rules"] else [f"{row['id']}.rules: none given"])
    if any(rules.get(rid, {}).get("risk") == "high" for rid in row["rules"]) \
            and not row["anti_gaming"]:
        errors.append(f"{row['id']}.anti_gaming: a row of a high-tier rule names a cheat")
    every = rows + [row]
    return errors + _file_errors(every) + _seam_stub_errors([row], evaluation) \
        + _claim_errors(every, evaluation)


def _row_errors(row: dict, i: int) -> list[str]:
    where = f"tests[{i}]"
    fields = {k if k not in FIELDS_KEPT_EMPTY else f"{k}?": v for k, v in ROW_FIELDS.items()}
    errors = _require(row, where, fields)
    errors += [f"{where}: missing field {k!r}" for k in FIELDS_KEPT_EMPTY if k not in row]
    if row.get("kind") not in KINDS:
        errors.append(f"{where}.kind: one of {', '.join(KINDS)}")
    if "isolation" in row and row["isolation"] not in ISOLATIONS:
        errors.append(f"{where}.isolation: one of {', '.join(ISOLATIONS)}")
    if "tier" in row and row["tier"] not in TIERS_INCREMENTAL:
        errors.append(f"{where}.tier: one of {', '.join(TIERS_INCREMENTAL)}")
    for key in LIST_FIELDS:
        errors += _strings(row[key], f"{where}.{key}") if isinstance(row.get(key), list) else []
    for j, stub in enumerate(row["stubs"] if isinstance(row.get("stubs"), list) else []):
        errors += _stub_errors(stub, f"{where}.stubs[{j}]")
    return errors


def _stub_errors(stub: object, where: str) -> list[str]:
    if not isinstance(stub, dict):
        return [f"{where}: must be an object"]
    errors = _require(stub, where, {"path": str, "symbol": str, "signature": str})
    if isinstance(stub.get("signature"), str) and _signature_params(stub["signature"]) is None:
        errors.append(f"{where}.signature: must parse as a Python def or class line")
    if isinstance(stub.get("path"), str) and PYTEST_FILE.fullmatch(stub["path"].rsplit("/")[-1]):
        errors.append(f"{where}.path: a file pytest would collect as a test or configuration")
    return errors


def _coverage_errors(rows: list[dict], evaluation: dict) -> list[str]:
    errors, rules = [], {r["id"]: r for r in evaluation["rules"]}
    for row in rows:
        errors += [f"{row['id']}.rules: {rid!r} is not a rule of the evaluation"
                   for rid in row["rules"] if rid not in rules]
        high = any(rules.get(rid, {}).get("risk") == "high" for rid in row["rules"])
        if high and not row["anti_gaming"]:
            errors.append(f"{row['id']}.anti_gaming: a row of a high-tier rule names a cheat")
    for rid, rule in rules.items():
        count = sum(1 for row in rows if rid in row["rules"])
        if count == 0:
            errors.append(f"{rid}: no test covers the rule")
        elif count > rule["budget"]:
            errors.append(f"{rid}: {count} tests exceed the rule's budget of {rule['budget']}")
    return errors


def _file_errors(rows: list[dict]) -> list[str]:
    """Unique nodes, one signature per shared stub (testing-forces' checks on adapted rows), and at
    most MAX_TESTS_PER_FILE rows per test file."""
    errors = []
    for row in rows:
        doc = {"test": row["id"], "stubs": row["stubs"], "test_file": row["test_file"],
               "test_name": row["test_name"]}
        conflicts = _node_conflicts(doc, {"tests": rows}) + _stub_conflicts(doc, {"tests": rows})
        errors += [f"{row['id']}: {e}" for e in conflicts]
    for test_file in sorted({row["test_file"] for row in rows}):
        held = sum(1 for row in rows if row["test_file"] == test_file)
        if held > MAX_TESTS_PER_FILE:
            errors.append(f"test_file {test_file}: holds {held} rows; at most {MAX_TESTS_PER_FILE}")
    return errors


def _seam_stub_errors(rows: list[dict], evaluation: dict) -> list[str]:
    seams = {s["name"] for s in evaluation["seams"]}
    by_place = {(s["path"], s["symbol"]): s for s in evaluation["seams"]}
    errors = [f"{row['id']}.seam: {row['seam']!r} is not a seam of the evaluation" for row in rows
              if row["seam"] not in seams]
    for row in rows:
        for stub in row["stubs"]:
            seam = by_place.get((stub["path"], stub["symbol"]))
            if seam and _signature_params(stub["signature"]) != _signature_params(
                    seam["signature"]):
                errors.append(f"{row['id']}: stub {stub['symbol']} differs from the seam's "
                              f"signature {seam['signature']!r}; report an evaluation defect if "
                              "the seam is wrong")
    return errors


def _claim_errors(rows: list[dict], evaluation: dict) -> list[str]:
    seams = {s["name"]: s for s in evaluation["seams"]}
    boundaries = {b["id"]: b for b in evaluation.get("boundaries", [])}
    errors, claimed = [], set()
    for row in rows:
        for bid in row["boundaries"]:
            boundary = boundaries.get(bid)
            if boundary is None:
                errors.append(f"{row['id']}.boundaries: {bid!r} is not an evaluation boundary")
                continue
            claimed.add(bid)
            if boundary["rule"] not in row["rules"]:
                errors.append(f"{row['id']} claims {bid} but does not list its rule "
                              f"{boundary['rule']}")
            seam = seams[boundary["seam"]]
            place = (seam["path"], seam["symbol"])
            if not any((s["path"], s["symbol"]) == place for s in row["stubs"]):
                errors.append(f"{row['id']} claims {bid} but has no stub at its seam "
                              f"{seam['symbol']}")
    errors += [f"{bid}: no row claims the boundary" for bid in boundaries if bid not in claimed]
    return errors


def _response_errors(doc: dict, rows: list[dict], previous_audit: dict) -> list[str]:
    if "responses" not in doc:
        return ["responses: required from round 2"]
    errors, answered = [], {}
    for i, response in enumerate(doc["responses"]):
        if not isinstance(response, dict):
            errors.append(f"responses[{i}]: must be an object")
            continue
        found = _require(response, f"responses[{i}]", {"finding": str, "action": str,
                                                       "note": str})
        if not found and response["action"] not in ACTIONS:
            found.append(f"responses[{i}].action: one of {', '.join(ACTIONS)}")
        errors += found
        if not found:
            answered[response["finding"]] = response["action"]
    ids = {row["id"] for row in rows}
    for f in holding(previous_audit):
        if f["id"] not in answered:
            errors.append(f"{f['id']}: the {f['severity']} finding has no responses entry")
        elif answered[f["id"]] == "cut" and f.get("test") in ids:
            errors.append(f"{f['id']}: the response cuts {f['test']}, which is still present")
    return errors


def holding(audit_doc: dict) -> list[dict]:
    """The findings that hold the loop: critical, major and redundant."""
    findings = audit_doc.get("findings", [])
    if not isinstance(findings, list):
        return []
    return [f for f in findings if isinstance(f, dict) and isinstance(f.get("severity"), str)
            and f["severity"] in HOLDING]


# ---------------------------------------------------------------- audits


def check_audit(doc: dict, test_ids: set[str] | None) -> list[str]:
    """An audit of the tests (`test_ids`: the round's rows) or of the evaluation (None)."""
    errors = _require(doc, "audit", {"round": int, "target_sha256": str, "verdict": str,
                                     "findings?": list})
    if isinstance(doc.get("target_sha256"), str) and not SHA.fullmatch(doc["target_sha256"]):
        errors.append("target_sha256: must be a sha256 hex digest")
    for i, f in enumerate(_objects(doc, "findings", errors)):
        errors += _finding_errors(f, i, test_ids)
    if doc.get("verdict") not in ("CLEAN", "ISSUES"):
        errors.append("verdict: must be CLEAN or ISSUES")
    elif (doc["verdict"] == "ISSUES") != bool(holding(doc)):
        errors.append("verdict: ISSUES exactly when a finding is critical, major or redundant")
    return errors


def _finding_errors(f: dict, i: int, test_ids: set[str] | None) -> list[str]:
    where = f"findings[{i}]"
    errors = _require(f, where, {"id": str, "severity": str, "rule?": str, "test?": str,
                                 "covered_by?": list, "issue": str, "evidence": str})
    errors += _strings(f["covered_by"], f"{where}.covered_by") if isinstance(f.get("covered_by"),
                                                                              list) else []
    if errors:
        return errors
    if f["severity"] not in SEVERITIES:
        return errors + [f"{where}.severity: one of {', '.join(SEVERITIES)}"]
    if f["severity"] != "redundant":
        return errors
    if test_ids is None:
        return errors + [f"{where}: an evaluation audit has no redundant finding"]
    if not f.get("test") or not f.get("covered_by"):
        return errors + [f"{where}: a redundant finding names its test and a covered_by"]
    return errors + [f"{where}: {t!r} is not a test of the round"
                     for t in [f["test"], *f["covered_by"]] if t not in test_ids]
