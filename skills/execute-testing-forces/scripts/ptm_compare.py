"""The COMPARISON phase: each test's stated kills against what it really kills.

INTENT: Bind every `expected_kills` entry of the pass-1 contract to the gremlins that make its
    stated mutation, by the script where the binding needs no judgement and by an audited
    evaluator otherwise, then judge each binding against the kill matrix and derive the
    IMPROVEMENT items.
OWNS: A kill's candidates (the kill's operator, on a line of the stub symbol's AST span or on a
    statement the test's own execution reached), recorded in state `comparison.candidates`; the
    mapping of a coverage or gremlin line to its statement's first line (`statements_of`); the description
    match (owner decision C3: whole tokens, the "from" token before the "to" token); the script's
    bindings; the format and gate of a pair's bindings file; the result per (test, kill index);
    the `no_kill_reason` contradictions; `comparison.json`; the IMPROVEMENT items and their order;
    on a lean-tests/1 contract, the risk scope of survivors (`out_of_scope_survivors`); the reader
    of the run's improvement scope (`improvement_scope`, `SCOPES`).
INPUTS: A run (ptm_run.Run) in phase COMPARISON; `mutants.json`; each test's reached lines from
    its current isolated measurement, None without one (ptm_baseline.reached_lines, schema D23); the production files; the bindings and audit files.
OUTPUTS: `comparison.json`; state `comparison` and `improvement_items`; next-action text;
    GateError on a refusal or a cap.
INVARIANTS: The script binds alone only when exactly one candidate's description matches; every
    id a pair binds is one of that kill's recorded candidates. A gremlin outside the stub's span
    is a candidate only on a statement the test's own execution reached, read from coverage
    stamped with the code MUTATION ran on; without that proof COMPARISON refuses, never narrows
    or widens the candidates silently. A test with no measurement (None) takes every gremlin with
    the kill's operator, and the pair binds (the human's "Widen candidates", schema D23). A result is MET only when every bound gremlin names
    this test in `killed_by`; a bound gremlin that is timeout, invalid or pardoned makes it
    INCONCLUSIVE, never met. A MISSED kill is an IMPROVEMENT item even if another test kills it.
    A survivor leaves a lean run's scope only when every covering test is known to be below high
    risk and its coverage is fully known: the scope fails closed. Under the improvement scope
    `all` no survivor leaves the scope. A missing scope key reads as `risk` (a run folder made
    before D19); a present value outside SCOPES refuses, never defaults.
EXCLUDES: Classifying mutants (ptm_gremlins.py, ptm_mutation.py); rounds, caps and audits
    (ptm_loop.py); the IMPROVEMENT phase itself.
DEPENDS_ON: ptm_baseline.py (code_digest, reached_lines), ptm_gremlins.py (id_order), ptm_loop.py; tf_code_checks.py (_find_symbol),
    tf_formats.py (_require), tf_loop.py, tf_run.py of the testing-forces skill.
SOURCE_OF_TRUTH: design §2.5, §2.6 "Items", §3 `bindings`, `comparison.json`; owner decision C3
    of 2026-12-08 (audit 3); references/schema.md D5 (a pardoned bound gremlin is INCONCLUSIVE)
    and D11 (candidates on reached lines and the one-match rule: requester decision of
    2026-12-08 after live run split-bill-1, whose builder split the stub into helpers, so 121 of
    132 kills the right test made were reported NOT_GENERATED); D18 (lean-tests/1 risk scope);
    D19 (the improvement scope chosen at INIT).
"""

from __future__ import annotations

import ast
import re
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING

from ptm_baseline import code_digest, reached_lines
from ptm_gremlins import id_order
from ptm_loop import (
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
from tf_formats import _require
from tf_loop import GateError, read_json
from tf_run import write_json

if TYPE_CHECKING:
    from ptm_run import Run

EDGE_PUNCTUATION = ",.;:()'\""
UNRESOLVED = ("timeout", "invalid", "pardoned")


# ---------------------------------------------------------------- candidates and the script's bindings


def tokens(text: str) -> list[str]:
    """Whole tokens of prose, split on whitespace and backticks, edge punctuation stripped."""
    return [t.strip(EDGE_PUNCTUATION) for t in re.split(r"[\s`]+", text) if t.strip(EDGE_PUNCTUATION)]


def description_matches(description: str, mutation: str) -> bool:
    """`A to B`: the first token of A appears as a whole token before the last token of B (C3)."""
    if " to " not in description:
        return False
    before, after = description.split(" to ", 1)
    start, end = before.split()[0], after.split()[-1]
    words = tokens(mutation)
    firsts = [i for i, w in enumerate(words) if w == start]
    return bool(firsts) and any(w == end for w in words[firsts[0] + 1:])


def _tree(project: Path, path: str) -> ast.Module:
    """A production file's AST; a missing or broken file fails closed (the code MUTATION ran on is gone)."""
    try:
        return ast.parse((project / path).read_text(encoding="utf-8"))
    except (OSError, SyntaxError) as exc:
        raise GateError(f"{path} cannot be read: {exc}") from exc


def _span(project: Path, path: str, symbol: str) -> tuple[int, int]:
    node = _find_symbol(_tree(project, path), symbol)
    if node is None:
        raise GateError(f"{path} no longer defines {symbol}")
    return node.lineno, node.end_lineno


def statement_starts(project: Path, path: str) -> dict[int, int]:
    """Each line of a file -> the first line of the innermost statement holding it. Coverage
    records a multi-line statement on its first line, Gremlins a mutant on its operator's line."""
    starts: dict[int, int] = {}
    for node in ast.walk(_tree(project, path)):
        if isinstance(node, ast.stmt):
            for line in range(node.lineno, node.end_lineno + 1):
                starts[line] = max(starts.get(line, 0), node.lineno)
    return starts


def statements_of(starts: dict[int, int], lines) -> set[int]:
    """Lines as the first lines of their statements. Both sides go through it: coverage's contexts
    hold a multi-line statement's continuation lines too (coverage 7.18 json, probed 2026-12-08).
    A line in no statement (a decorator's) stays itself."""
    return {starts.get(line, line) for line in lines}


def reached_gremlins(run: Run, mutants: list[dict], code_sha256: str) -> dict[str, set[str] | None]:
    """Per test id: the gremlins on a statement that test's own execution reached, from coverage
    of the code `code_sha256` only (ptm_baseline.reached_lines refuses any other); None for a test
    the coverage holds no measurement of (schema D23)."""
    reached = reached_lines(run, code_sha256)
    starts = {path: statement_starts(run.project, path) for path in {m["file"] for m in mutants}}
    statements = {test_id: None if lines is None else
                  {path: statements_of(starts[path], found) for path, found in lines.items() if path in starts}
                  for test_id, lines in reached.items()}
    return {test_id: None if by_file is None else
            {m["id"] for m in mutants if statements_of(starts[m["file"]], [m["line"]]) <= by_file.get(m["file"], set())}
            for test_id, by_file in statements.items()}


def kill_candidates(run: Run, mutants: list[dict], code_sha256: str) -> dict[str, list[str]]:
    """`T<k>#<index>` -> the ids of the gremlins with the kill's operator on a line of the stub
    symbol's span or on a statement this test's own execution reached, in table order. Code the
    test never ran cannot be its kill (live run split-bill-1: helpers outside the stub's span). A test
    with no measurement (None) may have run any line: every gremlin with the kill's operator, and the
    binding is the pair's (the human's "Widen candidates", schema D23)."""
    reached = reached_gremlins(run, mutants, code_sha256)
    found = {}
    for test in run.contract["tests"]:
        ran = reached.get(test["id"])
        for index, kill in enumerate(test.get("expected_kills", [])):
            path = next(s["path"] for s in test["stubs"] if s["symbol"] == kill["symbol"])
            span = _span(run.project, path, kill["symbol"])
            found[f"{test['id']}#{index}"] = [
                m["id"] for m in mutants if m["operator"] == kill["operator"]
                and (ran is None or m["file"] == path and span[0] <= m["line"] <= span[1] or m["id"] in ran)]
    return found


def script_bindings(run: Run, mutants: list[dict], candidates: dict[str, list[str]]) -> tuple[dict, list[str]]:
    """`T<k>#<index>` -> binding for every kill the script settles; the tests left for the pair.
    The script binds alone only the one candidate whose description matches the stated mutation."""
    by_id = {m["id"]: m for m in mutants}
    bound, pending = {}, []
    for test in run.contract["tests"]:
        for index, kill in enumerate(test.get("expected_kills", [])):
            key = f"{test['id']}#{index}"
            matching = [g for g in candidates[key] if description_matches(by_id[g]["description"], kill["mutation"])]
            if not candidates[key]:
                bound[key] = {"gremlins": [], "bound_by": "script", "not_generated": "no candidate gremlin"}
            elif len(matching) == 1:
                bound[key] = {"gremlins": matching, "bound_by": "script"}
            elif test["id"] not in pending:
                pending.append(test["id"])
    return bound, pending


# ---------------------------------------------------------------- the pair's bindings


def check_bindings(doc: dict, run: Run, test_id: str, unbound: list[int]) -> list[str]:
    """A pair's bindings file against the candidates recorded in state `comparison.candidates`,
    the same set the evaluator reads: an id outside it is refused, and a comparison state with no
    recorded candidates (begun before D11) refuses every file rather than check against nothing."""
    errors = _require(doc, "bindings", {"round": int, "test": str, "kills": list})
    if doc.get("test") != test_id:
        errors.append(f"test: must be {test_id}")
    recorded = run.state["comparison"].get("candidates")
    if recorded is None:
        return errors + ["state comparison records no candidates; this pass began before D11 and cannot be checked"]
    seen = []
    for i, entry in enumerate(doc.get("kills") if isinstance(doc.get("kills"), list) else []):
        where = f"kills[{i}]"
        errors += _require(entry, where, {"index": int, "gremlins?": list, "not_generated?": str}) \
            if isinstance(entry, dict) else [f"{where}: must be an object"]
        index = entry.get("index") if isinstance(entry, dict) else None
        if index not in unbound or index in seen:
            errors.append(f"{where}.index: one of {unbound}, each once")
            continue
        seen.append(index)
        allowed = set(recorded[f"{test_id}#{index}"])
        chosen = entry.get("gremlins") or []
        if bool(chosen) == bool(entry.get("not_generated")):
            errors.append(f"{where}: name candidate gremlins or give not_generated, not both")
        errors += [f"{where}.gremlins: {g} is not a candidate of this kill" for g in chosen if g not in allowed]
    errors += [f"kills: index {i} is not bound" for i in unbound if i not in seen]
    return errors


def mutants_of_this_code(run: Run) -> list[dict]:
    """mutants.json, only while the code is the code MUTATION ran on: its line numbers and ids
    are tied to that code (§2.4 "Other gates", F16)."""
    accepted = read_json(run.folder / "mutants.json")
    if accepted["code_sha256"] != code_digest(run):
        fail(run, "the production code changed since MUTATION; its gremlin lines and ids no longer apply")
    return accepted["mutants"]


def bindings_errors(run: Run, doc: dict) -> list[str]:
    """The CLI's `check bindings`: the current item's bindings file against its candidates."""
    if run.state["phase"] != "COMPARISON" or not run.state.get("item"):
        raise GateError("check bindings runs only while COMPARISON's pair binds a test's kills")
    mutants_of_this_code(run)
    item = run.state["item"]
    return check_bindings(doc, run, item, _unbound(run, item))


def advance_comparison(run: Run) -> str:
    mutants = mutants_of_this_code(run)
    if "comparison" not in run.state:
        candidates = kill_candidates(run, mutants, code_digest(run))
        bound, pending = script_bindings(run, mutants, candidates)
        run.state["comparison"] = {"bound": bound, "pending": pending, "candidates": candidates}
        if pending:
            _enter_pair(run, pending[0])
            return f"The script bound what needs no judgement. Next:\n{next_action(run)}"
    if run.state.get("item"):
        return _advance_pair(run, mutants)
    return _finish(run, mutants)


def _enter_pair(run: Run, test_id: str) -> None:
    run.state.update(item=test_id, step="bind")
    start_rounds(run, step_folder(run))
    run.save()


def _unbound(run: Run, test_id: str) -> list[int]:
    kills = run.test(test_id).get("expected_kills", [])
    return [i for i in range(len(kills)) if f"{test_id}#{i}" not in run.state["comparison"]["bound"]]


def _advance_pair(run: Run, mutants: list[dict]) -> str:
    work, audit = work_files(run)
    if not work.exists() or not audit.exists():
        return next_action(run)
    item = run.state["item"]
    doc = read_json(work)
    errors = check_bindings(doc, run, item, _unbound(run, item))
    if doc.get("round") != run.state["round"]:
        errors.append(f"round must be {run.state['round']}")
    if errors:
        fail(run, f"{work.name} is invalid:\n" + "\n".join(errors)
             + f"\nStart the evaluator again; it overwrites the file:\n{writer_lines(run)}")
    if valid_audit(run, audit, work, targets=None)["verdict"] == "ISSUES":
        return next_round(run, ROUND_CAP, "the audit found critical or major issues")
    for entry in doc["kills"]:
        binding = {"gremlins": entry.get("gremlins", []), "bound_by": "pair"}
        if entry.get("not_generated"):
            binding["not_generated"] = entry["not_generated"]
        run.state["comparison"]["bound"][f"{item}#{entry['index']}"] = binding
    pending = run.state["comparison"]["pending"]
    following = pending[pending.index(item) + 1:]
    if following:
        _enter_pair(run, following[0])
        return f"{item}'s kills are bound. Next:\n{next_action(run)}"
    run.state.update(item=None, step=None, round=0)
    return _finish(run, mutants)


# ---------------------------------------------------------------- results and items


def result_of(test_id: str, binding: dict, by_id: dict[str, dict]) -> str:
    bound = [by_id[g] for g in binding["gremlins"]]
    if not bound:
        return "NOT_GENERATED"
    if any(m["class"] in UNRESOLVED for m in bound):
        return "INCONCLUSIVE"
    return "MET" if all(test_id in m["killed_by"] for m in bound) else "MISSED"


def compare(run: Run, mutants: list[dict]) -> dict:
    by_id = {m["id"]: m for m in mutants}
    results = []
    for test in run.contract["tests"]:
        for index in range(len(test.get("expected_kills", []))):
            binding = run.state["comparison"]["bound"][f"{test['id']}#{index}"]
            results.append({"test": test["id"], "index": index, "gremlins": binding["gremlins"],
                            "bound_by": binding["bound_by"], "result": result_of(test["id"], binding, by_id)})
    contradicted = [{"test": t["id"], "killed": [m["id"] for m in mutants if t["id"] in m["killed_by"]]}
                    for t in run.contract["tests"] if t.get("no_kill_reason")]
    return {"results": results, "no_kill_reason_contradicted": [c for c in contradicted if c["killed"]]}


LEAN_SCHEMA = "lean-tests/1"
BELOW_HIGH = ("medium", "low")  # deploy-testing-forces risk tiers below high (schema D18)
SCOPES = ("risk", "all")  # the improvement scope chosen at INIT (schema D19); `risk` is the default


def improvement_scope(run: Run) -> str:
    """The run's improvement scope. A missing key is `risk`: only a run folder made before D19 lacks
    it, under today's risk rule. A present value outside SCOPES refuses: never read as `risk`."""
    if "improvement_scope" not in run.state:
        return "risk"
    scope = run.state["improvement_scope"]
    if scope not in SCOPES:
        raise GateError(f"state improvement_scope is {scope!r}, not one of {', '.join(SCOPES)}")
    return scope


def improvement_items(run: Run, mutants: list[dict], comparison: dict) -> list[str]:
    """Suite survivors in scope, then MISSED kills; within each, mutants a FORCES `watch` test
    covers first. On a lean contract under the scope `risk` a survivor is in scope only when
    high-risk coverage reaches it (D18, P3); the others go to report.json `out_of_scope_survivors`.
    Under the scope `all` every survivor is an item (D19)."""
    watched = {t["id"] for t in run.tests()
               if t.get("forces", {}).get("improvement", {}).get("improvement") == "watch"}
    by_id = {m["id"]: m for m in mutants}
    order = partial(_order, by_id, watched)
    low = _not_high_tests(run)
    survivors = sorted((m["id"] for m in mutants if m["class"] == "survived"
                        and _in_scope(m, low)), key=order)
    missed = {(g, r["test"]) for r in comparison["results"] if r["result"] == "MISSED"
              for g in r["gremlins"] if r["test"] not in by_id[g]["killed_by"]}
    return survivors + [f"{g}@{t}" for g, t in sorted(missed, key=partial(_missed_order, order))]


def _order(by_id: dict, watched: set[str], gremlin_id: str) -> tuple:
    m = by_id[gremlin_id]
    return (not set(m.get("covering") or []) & watched, m["file"], m["line"], m["id"])


def _missed_order(order: partial, item: tuple[str, str]) -> tuple:
    return order(item[0]) + (id_order(item[1]),)


def _not_high_tests(run: Run) -> set[str]:
    """On a lean contract, the tests whose recorded risk is known to be below high; any other value
    (none, null, a misspelt tier, pass 2's own added tests) counts as high. Empty for any other
    contract, and under the improvement scope `all` (D19): everything is in scope."""
    if improvement_scope(run) == "all" or run.contract.get("schema") != LEAN_SCHEMA:
        return set()
    return {t["id"] for t in run.tests() if t.get("risk") in BELOW_HIGH}


def _in_scope(mutant: dict, not_high: set[str]) -> bool:
    """Empty or unknown coverage (also a group whose coverage is unknown, as the group merge notes
    it), or one covering test not known to be below high: fails closed."""
    covering = mutant.get("covering")
    return not covering or "covering_note" in mutant or any(t not in not_high for t in covering)


def out_of_scope_survivors(run: Run, mutants: list[dict]) -> list[str]:
    """The survivors a lean contract's improvement leaves alone under the scope `risk`: only
    lower-risk tests cover them. Empty under the scope `all`."""
    low = _not_high_tests(run)
    return sorted(m["id"] for m in mutants if m["class"] == "survived" and not _in_scope(m, low))


def _finish(run: Run, mutants: list[dict]) -> str:
    comparison = compare(run, mutants)
    write_json(run.folder / "comparison.json", comparison)
    run.state["improvement_items"] = improvement_items(run, mutants, comparison)
    run.state.update(phase="IMPROVEMENT", item=None, step=None, round=0)
    run.save()
    counts = {r: sum(1 for x in comparison["results"] if x["result"] == r)
              for r in ("MET", "MISSED", "INCONCLUSIVE", "NOT_GENERATED")}
    return f"Comparison: {counts}. Next:\n{next_action(run)}"
