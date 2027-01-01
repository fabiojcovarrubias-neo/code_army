"""The scoped deploy run: a deploy-testing-forces run over named entries of a DONE run's contract.

INTENT: Rewrite or add only the entries Code Commander names, with their tests, through the
    skill's normal evaluation, writing and audit, and leave every other entry and test of the
    DONE run unchanged (Code Commander contract v3.2 §3.6.1 "Changing entries", §3.6.3 item 7).
OWNS: The scope of a run, `state.scope`, and its start checks (`open_scope`): the DONE run and its
    contract digest, the entries, with `new` (NEW) the `named` ones too, the working tree's
    digests and the statements of the untouched tests' files; what `new` changes later (`item`,
    `follow_round`, `_round_errors`); refusing a merged scoped run's repair or amendment
    (`refuse_merged`); the scoped write check and gate, at the stub files `stub_sources` chooses;
    which change of an existing production file the scope may make (`_allowed_change`); the merge
    at DONE (`merge`), with the DONE run's files before it as `scope/<file>.before.json`; where
    a split's checks run (`state.scope.split`, lt_split) and what it leaves (`state.splits`).
INPUTS: An lt_run `Run` with a scope; the DONE run's folder and what it holds; the project.
OUTPUTS: A scope record; lists of errors; a gate result; the merged files.
INVARIANTS: A scope names `new` or at least one entry, each once, over a DONE run of the same
    project and spec that keeps its stubs; a write round holds exactly the scope's entries, with
    `new` every named one and otherwise only ids the DONE run neither holds nor cut; a change
    outside the scope (`outside_changes`) or a test of the merged contract that is not red blocks
    the run before anything is merged, the DONE run's contract last; a kept stub is replaced only
    by a stub for every seam kept in it; entries outside the scope keep the same JSON values.
EXCLUDES: Every other part of the run (lt_run, lt_init); the write format, the projection, the
    kept files, the red check and the source checks (DEPENDS_ON); judging the tests (the agents).
DEPENDS_ON: lt_kept, lt_split, lt_contract, lt_formats, lt_gate, lt_base_additions (what an
    addition binds and runs), lt_boundaries, lt_source_checks; testing-forces tf_*; git.
SOURCE_OF_TRUTH: references/schema.md "Scoped deploy run"; Code Commander contract v3.2 §3.6.1,
    §11.1; cc-slicing/ scoped_run_stubs.md (SR-<n>), slice_run_start.md (SS-<n>).
"""

from __future__ import annotations

import ast
import hashlib
import re
import shutil
import tokenize
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING

import lt_kept
import lt_split
from lt_base_additions import _computes, added_statements, base_source
from lt_boundaries import boundary_bindings
from lt_contract import CONTRACT_FILE, UndeterminedSeamResources, project_rows
from lt_formats import check_write
from lt_gate import LeanRun, text_sha256
from lt_source_checks import _module_name, settings_errors
from tf_code_checks import _find_symbol, stub_check
from tf_evidence import evidence_path, write_json_atomic
from tf_loop import GateError, read_json

if TYPE_CHECKING:
    from lt_run import Run

STATE = "state.json"
TEST_ID = re.compile(r"T[1-9]\d*")
NEW = "new"  # in --entries: tests whose ids the write rounds give
BEFORE = "scope"  # the DONE run's merged files as they were: scope/<file>.before.json
JOINED = "scope/joined"  # the joined stub files: scope/joined/<path>
Definition = ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef


def open_scope(parent_arg: str, entries_arg: str | None, project: Path, spec: str,
               split_arg: str | None = None) -> dict:
    """The scope a run starts with, or a GateError naming why it cannot start. A split's scope is
    its new tests; its source leaves the untouched rows, its file stays watched. With `new`,
    `named` holds the given ids and the write rounds give the others."""
    parent = Path(parent_arg).resolve()
    if not (parent / STATE).is_file():
        raise GateError(f"--scope {parent} is not a run folder")
    state = read_json(parent / STATE)
    if "scope" in state:
        raise GateError(f"--scope {parent} is a merged scoped run; scope its DONE run "
                        f"{state['scope']['parent']}")
    if state.get("phase") != "DONE" or not lt_kept.is_kept(parent):
        raise GateError(f"--scope needs a DONE run that keeps its stubs; {parent} is in "
                        f"{state.get('phase')} (a DONE run without kept files: run rebuild-kept)")
    if Path(state["project"]).resolve() != project:
        raise GateError(f"--scope {parent} belongs to another project, {state['project']}")
    if state["spec"] != spec:
        raise GateError(f"--spec {spec}: the DONE run's spec is {state['spec']}")
    entries = [e.strip() for e in (entries_arg or "").split(",") if e.strip()]
    takes_new = NEW in entries and not split_arg  # a split's ruling gives its new ids
    if takes_new:
        entries.remove(NEW)  # once: a second one is no test id
    if errors := _entry_errors(entries, state.get("cut", []), takes_new):
        raise GateError("\n".join(errors))
    split = lt_split.open_split(split_arg, entries, parent, project) if split_arg else None
    entries = list(split["tests"]) if split else entries
    named = set(entries) | ({split["source"]} if split else set())
    kept = lt_kept.kept_rows(parent)
    files = {r["test_file"] for r in kept if r["id"] not in entries}
    scoped = {rel: {r["test_name"] for r in kept if r["id"] in named and r["test_file"] == rel}
              for rel in files}
    return {"parent": parent.as_posix(), "entries": entries,
            "parent_sha256": text_sha256(parent / CONTRACT_FILE),
            "tree": lt_kept.tree_digests(project),
            "files": {rel: lt_kept.statements(project / rel, scoped[rel]) for rel in sorted(files)},
            **({"named": entries} if takes_new else {}), **({"split": split} if split else {})}


def item(run: Run) -> str:
    """The `LT_ITEM` of the author and the test audit; with `new` the same in every round."""
    scope = run.state["scope"]
    return "scoped " + ",".join([NEW, *scope["named"]] if "named" in scope else scope["entries"])


def follow_round(run: Run, rows: list[dict]) -> None:
    """With `new`, the scope's entries become the accepted write round's; the caller saves."""
    if "named" in run.state.get("scope", {}):
        run.state["scope"]["entries"] = [r["id"] for r in rows]


def refuse_merged(run: Run, command: str) -> None:
    """A merged scoped run's entries are the DONE run's: only it repairs or amends them."""
    if run.state.get("scope", {}).get("merged") and command in (
            "repair-test", "amend-parallel"):
        raise GateError(f"{command}: this scoped run is merged into "
                        f"{run.state['scope']['parent']}; run it there")


def _entry_errors(entries: list[str], cut: list[str], takes_new: bool) -> list[str]:
    if not entries and not takes_new:
        return ["--entries names no entry"]
    errors = [f"{e}: not a test id T<k>" for e in entries if not TEST_ID.fullmatch(e)]
    errors += [f"{e}: named twice" for e in sorted({e for e in entries if entries.count(e) > 1})]
    return errors + [f"{e}: a cut id of the DONE run" for e in entries if e in cut]


def _parent(run: Run) -> Path:
    return Path(run.state["scope"]["parent"])


def _parent_state(run: Run) -> dict:
    return read_json(_parent(run) / STATE)


def untouched_rows(run: Run) -> list[dict]:
    """The DONE run's kept rows outside the scope: they stay as they are."""
    scope = run.state["scope"]
    named = set(scope["entries"]) | ({scope["split"]["source"]} if "split" in scope else set())
    return [r for r in lt_kept.kept_rows(_parent(run)) if r["id"] not in named]


# ---------------------------------------------------------------- write
def write_errors(run: Run, doc: dict, previous_audit: dict | None,
                 cut: frozenset[str]) -> list[str]:
    """§6.1 over the scoped rows and the untouched rows together, so every rule of the new
    evaluation is covered, with each rule's budget raised by the DONE run's untouched accepted
    improvements (which go beyond a budget by design); then the scope's own rules."""
    rows, untouched, scope = doc.get("tests"), untouched_rows(run), run.state["scope"]
    if not isinstance(rows, list):
        return check_write(doc, run.evaluation(), previous_audit, cut)
    if not rows and "named" in scope:  # the untouched rows alone could cover every rule
        return ["tests: none written"]
    evaluation = run.evaluation()
    improvements = {r["test"] for r in _parent_state(run).get("repairs", [])
                    if r["kind"] == "improve" and r["outcome"] == "accepted"}
    held = [r for r in [*rows, *untouched] if isinstance(r, dict) and r.get("id") in improvements
            and isinstance(r.get("rules"), list)]  # a rewritten improvement keeps its status
    spread = _split_spread(scope, improvements)
    raised = dict(evaluation, rules=[
        dict(r, budget=r["budget"] + sum(r["id"] in u["rules"] for u in held)
             + spread.get(r["id"], 0)) for r in evaluation["rules"]])
    errors = check_write(dict(doc, tests=rows + untouched), raised, previous_audit, cut)
    errors += _round_errors(run, sorted(str(r.get("id")) for r in rows if isinstance(r, dict)))
    kept = lt_kept.kept_rows(_parent(run))
    errors += [e for r in rows if isinstance(r, dict) and isinstance(r.get("test_file"), str)
               and isinstance(r.get("stubs"), list) for e in lt_kept.test_file_errors(
                   r, scope["tree"], kept, {*scope["files"], *(
                       k["test_file"] for k in kept if k["id"] == r.get("id"))})]
    if "split" in scope and not errors:  # the rows are well-formed: did they move unchanged?
        errors += lt_split.moved_errors(scope["split"], rows, run.project)
    return errors + _changed_item_errors(run, untouched)


def _round_errors(run: Run, ids: list[str]) -> list[str]:
    """The scope's own rule for the ids of a write round (INVARIANTS), with `new` or without."""
    scope = run.state["scope"]
    if "named" not in scope:
        return [] if ids == sorted(scope["entries"]) else [
            f"tests: the write round holds {ids}; the scope names {sorted(scope['entries'])}"]
    named, cut = scope["named"], _parent_state(run).get("cut", [])
    others = {t["id"] for t in read_json(_parent(run) / CONTRACT_FILE)["tests"]} - set(named)
    errors = [f"{i}: named in the scope, but not in the write round" for i in named if i not in ids]
    errors += [f"{i}: a test of the DONE run that the scope does not name" for i in ids
               if i in others]
    return errors + [f"{i}: a cut id of the DONE run" for i in ids if i in cut]


def _split_spread(scope: dict, improvements: set[str]) -> dict[str, int]:
    """A split's new tests are its one source moved: each of its rules' budgets grows by the
    tests the split adds (by all of them when the source was an improvement beyond budget)."""
    split = scope.get("split")
    if split is None:
        return {}
    added = len(split["tests"]) - (split["source"] not in improvements)
    return {rule: added for rule in split["row"]["rules"]}


def _changed_item_errors(run: Run, untouched: list[dict]) -> list[str]:
    """An untouched row citing a rule whose statement changed, or claiming a boundary or using a
    seam that changed, would keep asserting the old one."""
    old = read_json(_parent(run) / _parent_state(run)["evaluation"])
    new = run.evaluation()
    rules = [(o, n) for o, n in _pairs(old, new, "rules", "id")
             if o["statement"] != n["statement"]]
    changed = {i["id"] for i, _ in rules}
    changed |= {o["id"] for o, n in _pairs(old, new, "boundaries", "id") if o != n}
    changed |= {o["name"] for o, n in _pairs(old, new, "seams", "name")
                if dict(o, resources=None) != dict(n, resources=None)}
    return [f"{row['id']} is outside the scope but cites {item}, which changed; name {row['id']} "
            "in the scope" for row in untouched
            for item in [*row["rules"], *row["boundaries"], row["seam"]] if item in changed]


def _pairs(old: dict, new: dict, key: str, name: str) -> list[tuple[dict, dict]]:
    fresh = {item[name]: item for item in new.get(key, [])}
    return [(item, fresh[item[name]]) for item in old.get(key, []) if item[name] in fresh]


# ---------------------------------------------------------------- the gate
def gate(run: Run, rows: list[dict], label: str) -> dict:
    """The gate of a scoped round: boundaries the rows claim, the Hypothesis allow-list, then
    every red check in a working-tree copy at its stub; evidence `<label>.json`."""
    evaluation = run.evaluation()
    claimed = [b for b in evaluation.get("boundaries", [])
               if any(b["id"] in r["boundaries"] for r in rows)]
    bindings, errors = boundary_bindings(run.project, rows, dict(evaluation, boundaries=claimed))
    errors = errors or settings_errors(run.project, rows, run.state["base_commit"])
    if not errors:
        try:
            projected = project_rows(rows, evaluation)
            sources, errors = stub_sources(run, projected, at_gate=True)
        except UndeterminedSeamResources as exc:
            errors = [str(exc)]
    if not errors:
        errors = lt_kept.red_at_kept_stubs(run.project, run.folder, run.state, projected, label,
                                           sources)
    result = {"errors": errors, "boundaries": bindings, "selected": [r["id"] for r in rows],
              "full": True}
    write_json_atomic(evidence_path(run.folder, f"{label}.json"), result)
    return result


def stub_sources(run: Run, projected: list[dict], at_gate: bool = False
                 ) -> tuple[dict[str, Path], list[str]]:
    """The file the red check uses for each stub file of the scope (`_stub_source`), and an error
    naming each one that has none (a missing stub, CS-1 SR-15)."""
    kept_rows = lt_kept.kept_rows(_parent(run))
    chosen = {rel: _stub_source(run, rel, _stubs_in(projected, rel), _stubs_in(kept_rows, rel),
                                at_gate) for rel in lt_kept.stub_paths(projected)}
    return ({rel: source for rel, source in chosen.items() if source},
            [f"{rel}: neither the project's file, the DONE run's kept one nor the two joined is a "
             "stub for every seam placed in it (a missing stub)"
             for rel, source in chosen.items() if not source])


def _stub_source(run: Run, rel: str, scoped: list[dict], kept: list[dict],
                 at_gate: bool) -> Path | None:
    """The project's file while it is a stub for the scope's stubs and the kept tests' (`at_gate`,
    for the scope's alone when no kept test stubs one of them), else the kept file if it is one
    for the scope's, else the two joined, in the scoped run's folder (CS-1 SR-11 to SR-13)."""
    shared = {s["symbol"] for s in scoped} & {s["symbol"] for s in kept}
    if not _stub_errors(run, run.project, scoped if at_gate and not shared else scoped + kept):
        return run.project / rel
    kept_root, joined_root = _parent(run) / lt_kept.KEPT_STUBS, run.folder / JOINED
    if not _stub_errors(run, kept_root, scoped):
        return kept_root / rel
    joined = lt_kept.joined_stubs(run.project / rel, kept_root / rel,
                                  {s["symbol"] for s in scoped + kept})
    if joined is None:
        return None
    (joined_root / rel).parent.mkdir(parents=True, exist_ok=True)
    (joined_root / rel).write_text(joined, encoding="utf-8", newline="\n")
    return None if _stub_errors(run, joined_root, scoped + kept) else joined_root / rel


def _stubs_in(rows: list[dict], rel: str) -> list[dict]:
    return [s for r in rows for s in r["stubs"] if s["path"] == rel]


def _stub_errors(run: Run, root: Path, stubs: list[dict]) -> list[str]:
    return stub_check(LeanRun(root, run.folder, run.state, [{"id": "-", "stubs": stubs}]))


# ---------------------------------------------------------------- the merge at DONE
def merge(run: Run, rows: list[dict], contract: dict) -> str:
    """Check nothing outside the scope changed, a split's tests still moved unchanged and every
    test of the merged contract is red (CS-1 SR-16; else BLOCK, writing nothing to the DONE run:
    an edit after the write round is no exception), then write the
    scoped run's `contract` and kept files and merge the scope into the DONE run, its contract
    last. Returns the DONE run's contract path."""
    if errors := outside_changes(run, rows):
        run.block("changed outside the scope during the run; the DONE run is unchanged:\n"
                  + "\n".join(errors))
    split = run.state["scope"].get("split")  # the write round's check, on the files as they are
    if split and (errors := lt_split.moved_errors(split, rows, run.project)):
        run.block("the split's tests changed since the write round; the DONE run is unchanged:\n"
                  + "\n".join(errors))
    parent, evaluation = _parent(run), run.evaluation()
    sources, errors = stub_sources(run, project_rows(rows, evaluation))
    expectations = {r["id"]: lt_kept.expectations(run.project, r) for r in rows}
    errors += [f"{tid}: its test function cannot be read" for tid, e in expectations.items()
               if e is None]
    if errors:
        run.block("the merge cannot keep the scope's stubs and expectations:\n" + "\n".join(errors))
    parent_state = _parent_state(run)
    merged = _merged_evaluation(read_json(parent / parent_state["evaluation"]), evaluation)
    kept = _spliced(lt_kept.kept_rows(parent), {r["id"]: r for r in rows}, split)
    evaluation_file = f"evaluation/scoped-{run.state['run_id']}.json"
    done = read_json(parent / CONTRACT_FILE)
    done_contract = _merged_contract(done, contract, rows, merged, split)
    if split and (errors := lt_split.contract_errors(done, done_contract, split)):
        run.block("the split's merge would change more than its source entry; the DONE run is "
                  "unchanged:\n" + "\n".join(errors))
    stubs = {r["id"]: r["stubs"] for r in kept}  # a human may have widened a contract entry's
    checked = [dict(t, stubs=stubs[t["id"]]) for t in done_contract["tests"]]
    if errors := lt_kept.merged_errors(run.project, run.folder, run.state, checked, sources,
                                       parent):
        run.block("not every test of the merged contract is red at its stubs; the DONE run is "
                  "unchanged:\n" + "\n".join(errors))
    split_source = split["source"] if split else None
    expected = {k: v for k, v in dict(lt_kept.kept_expectations(parent), **expectations).items()
                if k != split_source}
    recorded = {"cut": sorted({*parent_state.get("cut", []), split_source}), "splits": [
        *parent_state.get("splits", []), {"source": split_source, "approval": split["approval"],
                                          "sha256": split["sha256"]}]} if split else {}
    for rel in (CONTRACT_FILE, STATE, lt_kept.KEPT_ROWS, lt_kept.KEPT_EXPECTATIONS):
        before = Path(BEFORE) / rel
        _copy(parent / rel, run.folder / before.with_suffix(".before" + before.suffix))
    write_json_atomic(run.folder / CONTRACT_FILE, contract)
    lt_kept.keep(run.folder, run.project, rows, sources)
    for rel, source in sources.items():
        if source != parent / lt_kept.KEPT_STUBS / rel:
            _copy(source, parent / lt_kept.KEPT_STUBS / rel)
    write_json_atomic(parent / lt_kept.KEPT_ROWS, {"rows": kept})
    write_json_atomic(parent / lt_kept.KEPT_EXPECTATIONS, expected)
    write_json_atomic(parent / evaluation_file, merged)
    write_json_atomic(parent / STATE, dict(parent_state, evaluation=evaluation_file, **recorded))
    write_json_atomic(parent / CONTRACT_FILE, done_contract)
    run.state["scope"]["merged"] = True  # saved with DONE; repair and amend go to the DONE run
    return (parent / CONTRACT_FILE).as_posix()


def outside_changes(run: Run, rows: list[dict]) -> list[str]:
    """What changed since `init` outside the scope: the DONE run's contract or phase; a file other
    than the scope's test files, its new stub files and an existing production file that gained
    only the scope's stubs and imports (CS-1 SR-1 to SR-10; a new conftest or configuration is a
    change too); a statement of a test file holding untouched tests other than the scope's own
    functions (naming the untouched test by its id)."""
    scope, parent = run.state["scope"], _parent(run)
    errors = [] if _parent_state(run)["phase"] == "DONE" and text_sha256(
        parent / CONTRACT_FILE) == scope["parent_sha256"] else [
        "the DONE run changed during the scoped run (its contract or phase)"]
    tests = {r["test_file"] for r in rows}
    new_stubs = set(lt_kept.stub_paths(rows)) - scope["tree"].keys()
    now = lt_kept.tree_digests(run.project)
    errors += [f"{rel}: changed outside the scope" for rel in sorted(scope["tree"].keys() | now)
               if scope["tree"].get(rel) != now.get(rel) and rel not in tests | new_stubs
               and not (rel in scope["tree"] and rel in now and _allowed_change(run, rows, rel))]
    ids = {(r["test_file"], r["test_name"].split("::")[0]): r["id"] for r in untouched_rows(run)}
    for rel, was in scope["files"].items():
        own = {r["test_name"] for r in rows if r["test_file"] == rel}
        current = lt_kept.statements(run.project / rel, own)
        if was is None or current is None:
            errors.append(f"{rel}: cannot be parsed")
            continue
        errors += [f"{rel}: {ids.get((rel, key), key)} changed outside the scope"
                   for key in lt_kept.statement_changes(was, current)]
    return errors


def _allowed_change(run: Run, rows: list[dict], rel: str) -> bool:
    """`rel`, an existing file that changed, is a production file that was as its start commit has
    it when the run started (CS-1 §3, SR-5), and changed only as `_only_stubs_and_imports`."""
    kept, folder = lt_kept.kept_rows(_parent(run)), PurePosixPath(rel).parent
    if not rel.endswith(".py") or "tests" in folder.parts or folder in {
            PurePosixPath(r["test_file"]).parent for r in [*rows, *kept]}:
        return False
    older = base_source(run.project, run.state["base_commit"], rel)
    if older is None or run.state["scope"]["tree"][rel] not in {
            hashlib.sha256(text.encode("utf-8")).hexdigest()
            for text in (older, older.replace("\n", "\r\n"))}:
        return False
    first = base_source(run.project, _parent_state(run)["base_commit"], rel) or ""
    try:
        return _only_stubs_and_imports(
            (run.project / rel).read_text(encoding="utf-8"), older, first,
            {s["symbol"] for s in _stubs_in(rows, rel)},
            {s["symbol"] for s in _stubs_in(kept, rel)}, _module_name(rel))
    except (SyntaxError, ValueError, tokenize.TokenError):  # one of the texts is not Python
        return False


def _only_stubs_and_imports(text: str, older: str, first: str, named: set[str], kept: set[str],
                            own: str) -> bool:
    """CS-1 SR-1 to SR-4 and SR-6 to SR-10. Undo what the scope may do, and the older file must be
    left: each stub of `named` that replaces an older function gives way to it, each new one goes,
    and only imports may stand between the older parts. `added_statements` judges what the new
    stubs and imports bind and run, a new method apart from its older class, whose own decorators
    and bases are not the scope's. `first` is the file at the DONE run's start, `kept` the symbols
    its tests stub, `own` the module's name."""
    tree, base, undone = ast.parse(text), ast.parse(older), text.split("\n")
    stubs = {s: node for s in named if lt_kept.is_stub(node := _find_symbol(tree, s))}
    was = {s: _definition(older, s) for s in stubs}
    replaced = {s for s in stubs if was[s] and was[s] != undone[_lines(text, stubs[s])]
                and not (isinstance(stubs[s], ast.ClassDef)  # the undo compares two classes
                         and isinstance(_find_symbol(base, s), ast.ClassDef))}
    if not stubs or not all(_may_replace(s, stubs[s], older, first, kept) for s in replaced):
        return False
    new = {s for s in stubs if not was[s]}
    new = {s for s in new if not any(s.startswith(f"{other}.") for other in new)}
    for symbol in sorted(replaced | new, key=lambda s: stubs[s].lineno, reverse=True):
        place = _lines(text, stubs[symbol])
        undone = undone[:place.start] + was[symbol] + undone[place.stop:]
    judged = ast.parse("\n".join(undone))
    judged.body += [stubs[s] for s in sorted(new)]
    return lt_kept.only_imports_added("\n".join(undone), older) \
        and added_statements(judged, older, own) is not None


def _definition(text: str, symbol: str) -> list[str]:
    """The lines of `symbol`'s definition in `text`; none when `text` does not define it."""
    node = _find_symbol(ast.parse(text), symbol)
    return text.split("\n")[_lines(text, node)] if node else []


def _lines(text: str, node: Definition) -> slice:
    """A definition's lines, from its first decorator to the last comment indented below it."""
    lines, end = text.split("\n"), node.end_lineno
    for number, line in enumerate(lines[end:], end + 1):
        code = line.lstrip()
        if code and (code[0] != "#" or len(line) - len(code) <= node.col_offset):
            break
        end = number if code else end
    return slice(min(n.lineno for n in [node, *node.decorator_list]) - 1, end)


def _may_replace(symbol: str, stub: Definition, older: str, first: str, kept: set[str]) -> bool:
    """`stub` may stand in place of the older `symbol`: a function for a function (SR-6) that no
    kept test stubs, whole, in part or with its class (SR-7), whose text no slice wrote or changed
    (SR-8), with the same decorators (SR-9) and nothing new that computes (SR-10)."""
    old = _find_symbol(ast.parse(older), symbol)
    return not isinstance(stub, ast.ClassDef) and not isinstance(old, ast.ClassDef) \
        and not any(f"{k}.".startswith(f"{symbol}.") or f"{symbol}.".startswith(f"{k}.")
                    for k in kept) \
        and _definition(first, symbol) == _definition(older, symbol) \
        and [*map(ast.dump, stub.decorator_list)] == [*map(ast.dump, old.decorator_list)] \
        and _computed(stub) <= _computed(old)


def _computed(function: ast.FunctionDef | ast.AsyncFunctionDef) -> set[str]:
    """The defaults and annotations of a function that hold a call, a lambda or a walrus."""
    args = function.args
    values = [*args.defaults, *args.kw_defaults, function.returns,
              *(a.annotation for a in ast.walk(args) if isinstance(a, ast.arg))]
    return {ast.dump(v) for v in values if v and _computes(v)}


def _merged_evaluation(old: dict, new: dict) -> dict:
    """The DONE run's evaluation with the scoped run's rules, seams and boundaries replacing those
    of the same id or name and the new ones appended; open questions joined."""
    merged = dict(old)
    for key, name in (("rules", "id"), ("seams", "name"), ("boundaries", "id")):
        fresh = {item[name]: item for item in new.get(key, [])}
        kept = [fresh.pop(item[name], item) for item in old.get(key, [])]
        merged[key] = kept + list(fresh.values())
    questions = old.get("open_questions", [])
    merged["open_questions"] = questions + [q for q in new.get("open_questions", [])
                                            if q not in questions]
    return merged


def _merged_contract(done: dict, scoped: dict, rows: list[dict], evaluation: dict,
                     split: dict | None) -> dict:
    """The DONE contract with the scope's entries replaced in place or appended (a split's source
    replaced in place by its new entries), its lists from the merged evaluation and its spec
    provenance and pin from the scoped run."""
    entries = {e["id"]: e for e in project_rows(rows, evaluation)}
    return dict(done, tests=_spliced(done["tests"], entries, split), rules=evaluation["rules"],
                seams=evaluation["seams"], boundaries=evaluation.get("boundaries", []),
                open_questions=evaluation.get("open_questions", []),
                component=scoped["component"], test_deps=scoped["test_deps"])


def _spliced(items: list[dict], fresh: dict[str, dict], split: dict | None) -> list[dict]:
    """`items` with each one of a fresh id replaced by its fresh one, a split's source replaced in
    place by its new tests in the ruling's order, and the other fresh ones appended."""
    fresh, source = dict(fresh), split["source"] if split else None
    spliced = []
    for item in items:
        spliced += [fresh.pop(i) for i in split["tests"]] if item["id"] == source else [
            fresh.pop(item["id"], item)]
    return spliced + list(fresh.values())


def _copy(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)
