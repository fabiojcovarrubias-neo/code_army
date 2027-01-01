"""The Architect-approved split of one contract entry into several tests, by a scoped deploy run.

INTENT: Let a scoped deploy run carry out a split the Architect approved, and accept it only when
    the source test moved unchanged into the new ones, so that a split can never weaken, lose or
    add an expectation (Code Commander contract v3.2 §3.6.1 "Changing entries": a changed entry
    after the Architect's recorded approval is written by a scoped deploy run).
OWNS: The ruling (`--split <ruling.json>`: the source id, each new test's id and cases, the
    approval's verbatim quote, message id and time) and its checks at `init` (`open_split`,
    `ruling_errors`), which record in `state.scope.split` the ruling, its sha256, the approval and
    the source as it was (its cases, `then`, row, function shape and assertions); the split run's
    start on the DONE run's own evaluation (`split_start`, SPLIT_EVALUATION); what a case is and
    how a ruling names one (`resolve_cases`); the moved-unchanged checks of a write round
    (`moved_errors`: (a) `partition_errors`, (b) `then` and assertions, (c) the body less name
    and table, the row less MOVABLE fields) and of the merged contract (`contract_errors`, (d));
    the refusal codes SPLIT_*.
INPUTS: The ruling file; the DONE run's state, contract, kept rows and expectations; the project's
    test files; the write round's rows; the contract before and after the merge.
OUTPUTS: The split record; lists of errors, each starting with its code, empty when a check passes.
INVARIANTS: A split without a non-empty approval quote, message id and time is refused; the new
    tests' cases are the source's exactly (none lost, duplicated, added or altered) and each test
    takes the cases its ruling gives it; each new test has the source's `then`, assertions, body
    and row apart from MOVABLE; the merged contract is the DONE one with the source entry
    replaced in place by the new entries and nothing else changed.
EXCLUDES: Where the checks run and what a refusal or block does (lt_scope, lt_run); the scope
    itself (lt_scope.open_scope); the kept files and the no-weaker rule of a repair (lt_kept,
    lt_repair), which a split leaves as they are; writing the tests (lt-author).
DEPENDS_ON: lt_kept (test_function, is_table, expectations, weaker_errors, kept_rows,
    kept_expectations), lt_contract (CONTRACT_FILE); testing-forces tf_evidence, tf_loop.
SOURCE_OF_TRUTH: references/schema.md "Scoped deploy run" ("A split"); Code Commander contract
    v3.2 §3.6.1 "Changing entries", "no weaker" (the literals a split must keep).
"""

from __future__ import annotations

import ast
import copy
import hashlib
import re
import shutil
from collections import Counter
from pathlib import Path

import lt_kept
from lt_contract import CONTRACT_FILE
from tf_loop import GateError, read_json

SPLIT_EVALUATION = "evaluation/split.json"  # the DONE run's accepted evaluation, copied at init
TEST_ID = re.compile(r"T[1-9]\d*")
APPROVAL = ("quote", "message_id", "time")  # the Architect's recorded approval, each non-empty
# The row fields a moved test may change: its identity, its description and which of the
# source's boundaries its part of the table claims (`moved_errors` checks they stay a cover).
MOVABLE = ("id", "test_name", "title", "boundaries")


# ---------------------------------------------------------------- the ruling at init


def open_split(ruling_arg: str, entries: list[str], parent: Path, project: Path) -> dict:
    """The split record of a ruling over the DONE run in `parent`, or a GateError naming why."""
    path = Path(ruling_arg)
    doc = read_json(path)
    contract = read_json(parent / CONTRACT_FILE)
    entry_ids = [t["id"] for t in contract["tests"]]
    cut = read_json(parent / "state.json").get("cut", [])
    if errors := ruling_errors(doc, entries, entry_ids, cut):
        raise GateError("\n".join(errors))
    source = doc["source"]
    row = next((r for r in lt_kept.kept_rows(parent) if r["id"] == source), None)
    entry = next(t for t in contract["tests"] if t["id"] == source)
    function = lt_kept.test_function(project, row) if row else None
    table = _table(function)
    if table is None:
        raise GateError(f"SPLIT_RULING: {source} has no kept test function with one parametrize "
                        "table of literal cases (and no `ids`) to split")
    if errors := lt_kept.weaker_errors(source, lt_kept.kept_expectations(parent).get(source),
                                       lt_kept.expectations(project, row), entry["then"]):
        raise GateError("SPLIT_RULING: the source no longer matches its contract entry:\n"
                        + "\n".join(errors))
    cases = [ast.unparse(case) for case in table.elts]
    tests = {t["id"]: resolve_cases(t["cases"], table) for t in doc["tests"]}
    if errors := partition_errors(cases, tests):
        raise GateError("\n".join(errors))
    return {"ruling": doc, "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "approval": doc["approval"], "source": source, "tests": tests, "cases": cases,
            "then": entry["then"], "row": row, "shape": _shape(function),
            "assertions": _assertions(function)}


def ruling_errors(doc: object, entries: list[str], entry_ids: list[str],
                  cut: list[str]) -> list[str]:
    """The ruling's shape: the approval, the one scoped source, two or more fresh new tests."""
    if not isinstance(doc, dict):
        return ["SPLIT_RULING: the ruling is not a JSON object"]
    return _approval_errors(doc.get("approval")) + _source_errors(
        doc.get("source"), entries, entry_ids) + _new_test_errors(doc.get("tests"), entry_ids, cut)


def _approval_errors(approval: object) -> list[str]:
    return [f"SPLIT_APPROVAL: approval.{key} is missing or empty; a split needs the Architect's "
            "recorded approval (verbatim quote, message id, time)" for key in APPROVAL
            if not isinstance(approval, dict) or not isinstance(approval.get(key), str)
            or not approval[key].strip()]


def _source_errors(source: object, entries: list[str], entry_ids: list[str]) -> list[str]:
    errors = [] if entries == [source] else [
        f"SPLIT_RULING: --entries {','.join(entries)} must name the source {source!r} alone"]
    return errors + ([] if source in entry_ids else [
        f"SPLIT_RULING: the source {source!r} is no entry of the DONE contract"])


def _new_test_errors(tests: object, entry_ids: list[str], cut: list[str]) -> list[str]:
    if not isinstance(tests, list) or len(tests) < 2 or not all(
            isinstance(t, dict) and isinstance(t.get("cases"), list) and t["cases"]
            and all(isinstance(c, str) for c in t["cases"]) for t in tests):
        return ["SPLIT_RULING: tests must list two or more new tests, each with its cases"]
    ids = [t.get("id") for t in tests]
    return [f"SPLIT_RULING: new test id {i!r} is not a fresh T<k> (no entry, no cut id, once)"
            for i in ids if not isinstance(i, str) or not TEST_ID.fullmatch(i)
            or i in entry_ids or i in cut or ids.count(i) > 1]


def resolve_cases(named: list[str], table: ast.List | ast.Tuple) -> list[str]:
    """Each case the ruling names, as the source text of the table's case it names: by its literal
    value in any spelling, or by its `pytest.param` id. A name matching no case stays as given,
    so the partition reports it as added."""
    keys = [ast.unparse(case) for case in table.elts]
    by_id = {_param_id(case): key for case, key in zip(table.elts, keys) if _param_id(case)}
    return [_normalized(name) if _normalized(name) in keys else by_id.get(name, name)
            for name in named]


def _normalized(text: str) -> str:
    try:
        return ast.unparse(ast.parse(text.strip(), mode="eval").body)
    except SyntaxError:
        return text


def _param_id(case: ast.expr) -> str | None:
    if isinstance(case, ast.Call) and ast.unparse(case.func).split(".")[-1] == "param":
        found = [k.value for k in case.keywords if k.arg == "id"]
        return found[0].value if found and isinstance(found[0], ast.Constant) else None
    return None


def split_start(folder: Path, parent: Path) -> dict:
    """A split changes no rule: its run writes on the DONE run's accepted evaluation from WRITE,
    with no evaluation round to re-derive it."""
    target = folder / SPLIT_EVALUATION
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(parent / read_json(parent / "state.json")["evaluation"], target)
    return {"phase": "WRITE", "evaluation": SPLIT_EVALUATION}


# ---------------------------------------------------------------- moved unchanged


def partition_errors(cases: list[str], assignment: dict[str, list[str]]) -> list[str]:
    """(a) The new tests' cases together are the source's exactly."""
    source, taken = Counter(cases), Counter(c for keys in assignment.values() for c in keys)
    errors = [f"SPLIT_LOST: the source's case {c} is in no new test"
              for c in source if taken[c] < source[c]]
    errors += [f"SPLIT_DUPLICATED: the source's case {c} is taken {taken[c]} times"
               for c in source if taken[c] > source[c]]
    return errors + [f"SPLIT_ADDED: {c} is no case of the source (added or altered)"
                     for c in taken if c not in source]


def moved_errors(split: dict, rows: list[dict], project: Path) -> list[str]:
    """(a)-(c) over the write round's rows: the source moved unchanged into the new tests."""
    errors, found = [], {}
    for row in rows:
        errors += _row_errors(row, split)
        function = lt_kept.test_function(project, row)
        table = _table(function)
        if table is None:
            errors.append(f"SPLIT_BODY: {row['id']}: {row['test_file']}::{row['test_name']} is no "
                          "test function with one parametrize table of literal cases")
            continue
        found[row["id"]] = [ast.unparse(case) for case in table.elts]
        errors += _function_errors(row["id"], function, split)
    errors += partition_errors(split["cases"], found)
    errors += [f"SPLIT_ASSIGNMENT: {tid} takes {sorted(cases)}; the ruling gives it "
               f"{sorted(split['tests'].get(tid, []))}" for tid, cases in found.items()
               if Counter(cases) != Counter(split["tests"].get(tid, []))]
    return errors + _boundary_errors(rows, split["row"])


def _row_errors(row: dict, split: dict) -> list[str]:
    """(b) the `then`; the row's other fields but MOVABLE as the source's."""
    errors = [] if row.get("then") == split["then"] else [
        f"SPLIT_THEN: {row['id']}: then {row.get('then')!r} differs from the source's "
        f"{split['then']!r}"]
    source = split["row"]
    changed = sorted(k for k in source.keys() | row.keys() if k not in (*MOVABLE, "then")
                     and row.get(k) != source.get(k))
    return errors + ([f"SPLIT_ROW: {row['id']}: {', '.join(changed)} differ from the source's "
                      "row"] if changed else [])


def _boundary_errors(rows: list[dict], source: dict) -> list[str]:
    """The new rows claim only the source's boundaries, and every one of them."""
    claimed = [b for row in rows for b in row.get("boundaries", [])]
    extra = sorted(set(claimed) - set(source["boundaries"]))
    lost = sorted(set(source["boundaries"]) - set(claimed))
    return ([f"SPLIT_ROW: boundaries {extra} are not the source's"] if extra else []) + (
        [f"SPLIT_ROW: the source's boundaries {lost} are claimed by no new test"] if lost else [])


def _function_errors(test_id: str, function: ast.AST, split: dict) -> list[str]:
    """(b) every assertion, (c) the body apart from its name and its table's cases."""
    errors = [] if _assertions(function) == split["assertions"] else [
        f"SPLIT_ASSERTION: {test_id}: its assertions differ from the source's"]
    return errors + ([] if _shape(function) == split["shape"] else [
        f"SPLIT_BODY: {test_id}: its function differs from the source's apart from its name and "
        "table cases"])


def _table(function: ast.AST | None) -> ast.List | ast.Tuple | None:
    """The cases of the function's one `parametrize` table: a literal list or tuple, no `ids`."""
    tables = [d for d in getattr(function, "decorator_list", []) if lt_kept.is_table(d)]
    if len(tables) != 1 or any(k.arg == "ids" for k in tables[0].keywords):
        return None
    given = tables[0].args[1:2] or [k.value for k in tables[0].keywords if k.arg == "argvalues"]
    return given[0] if given and isinstance(given[0], (ast.List, ast.Tuple)) else None


def _shape(function: ast.AST) -> str:
    """The function less its name and its table's cases."""
    shape = copy.deepcopy(function)
    shape.name = ""
    _table(shape).elts = []
    return ast.dump(shape)


def _assertions(function: ast.AST) -> list[str]:
    """Every `assert` and every `raises` call of the function, in order."""
    return [ast.dump(node) for node in ast.walk(function) if isinstance(node, ast.Assert)
            or (isinstance(node, ast.Call) and ast.unparse(node.func).endswith("raises"))]


# ---------------------------------------------------------------- the contract at the merge


def contract_errors(before: dict, after: dict, split: dict) -> list[str]:
    """(d) The merged contract is the DONE one with the source entry replaced in place by the
    new entries; every other entry and every other part unchanged."""
    expected = [i for t in before["tests"]
                for i in (list(split["tests"]) if t["id"] == split["source"] else [t["id"]])]
    ids = [t["id"] for t in after["tests"]]
    errors = [] if ids == expected else [
        f"SPLIT_CONTRACT: the entries are {ids}; the split leaves {expected}"]
    old = {t["id"]: t for t in before["tests"] if t["id"] != split["source"]}
    errors += [f"SPLIT_OTHER_ENTRY: {t['id']} changed; a split changes no other entry"
               for t in after["tests"] if t["id"] in old and t != old[t["id"]]]
    return errors + [f"SPLIT_CONTRACT: {key} changed; a split changes only the entries"
                     for key in sorted(before.keys() | after.keys())
                     if key != "tests" and before.get(key) != after.get(key)]
