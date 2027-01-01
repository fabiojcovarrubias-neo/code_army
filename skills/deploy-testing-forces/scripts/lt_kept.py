"""What a DONE run keeps after the code replaces its stubs, and the checks that use it.

INTENT: Let a test be checked against its unit's signature-only stub after the builder has
    replaced that stub, and let a rewritten test be compared with the expectations written from
    the contract before the code existed (Code Commander contract v3.2 §3.6.1, §3.6.3 item 5).
OWNS: The kept files of a run folder: `kept/stubs/<path>` (each stub file as DONE accepted it),
    `kept/rows.json` (the accepted rows, then each accepted improvement's) and
    `kept/expectations.json` (per test id, the `then` of its entry and the literal expected values,
    table rows and explicit examples of its test function); the literal extraction
    (`expectations`), the test function it reads (`test_function`) and what a table is
    (`is_table`) and a test file's statements other tests' changes may not touch
    (`statements` with NAMES_USED, `statement_changes`); whether a file gained only imports
    (`only_imports_added`); which test files a repair or scoped run
    may write (`test_file_errors`); the no-weaker comparison (`weaker_errors`); the working
    tree a copy holds and its digests (`working_tree`, `tree_digests`); the working-tree copy
    with given stubs (`at_kept_stubs`) and the red check run there (`red_at_kept_stubs`); the
    red check of each test alone before a scoped run's merge (`merged_errors`); what a stub is
    (`is_stub`) and a built file joined with its kept stubs (`joined_stubs`); the green check on
    the real code (`green_errors`).
INPUTS: The run folder, the project, its rows, the accepted evaluation's projection; before a
    merge, the stub files the scoped run chose and the DONE run's folder.
OUTPUTS: Kept files; a joined file's code; lists of errors, empty when a check passes.
INVARIANTS: Kept stubs and expectations are written only at DONE (`keep`) or for an accepted
    improvement (`keep_row`); a copy never contains `.git`, a run folder or a secret file, and is
    removed after its check; the red check in the copy uses testing-forces' stub check and red
    judge unchanged, under the profile guard; a check that cannot find a test refuses it.
EXCLUDES: When a check runs and what a refusal does (lt_repair, lt_scope); which stub file a
    scoped run uses and what it may change (lt_scope); the gate of the test loop
    (lt_gate.run_gate); the row projection (lt_contract).
DEPENDS_ON: lt_gate (LeanRun, profile_guard, lean_baseline, unwatched); testing-forces
    tf_code_checks (the stub rule, stub_check, red_check, run_pytest_node), tf_tests_phase
    (run_red_checks, red_workers), tf_evidence, tf_loop; git.
SOURCE_OF_TRUTH: references/schema.md "Repair one test", "Scoped deploy run"; Code Commander
    contract v3.2 §3.6.1 ("no weaker"), §4.3 "Fixing a test found wrong".
"""

from __future__ import annotations

import ast
import hashlib
import io
import re
import shutil
import subprocess
import tempfile
import tokenize
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from contextlib import contextmanager
from functools import partial
from pathlib import Path, PurePosixPath

from lt_gate import LeanRun, lean_baseline, profile_guard, unwatched
from tf_code_checks import (
    _find_symbol,
    _is_stub_body,
    _is_stub_class,
    red_check,
    run_pytest_node,
    stub_check,
)
from tf_evidence import evidence_path, write_json_atomic
from tf_loop import read_json
from tf_tests_phase import red_workers, run_red_checks

KEPT_STUBS, KEPT_ROWS, KEPT_EXPECTATIONS = "kept/stubs", "kept/rows.json", "kept/expectations.json"
NAMES_USED = "names used"  # the `statements` entry naming every name the remaining ones read
GREEN_TIMEOUT = 600  # seconds for the one pytest node of the green check
# Why these are never copied: version control, run folders and caches say nothing about the
# code; a secret file is never read.
NOT_COPIED = {".git", ".lean_tests", ".testing_forces", ".proving_tests", ".gremlins_cache",
              ".hypothesis", ".pytest_cache", "__pycache__", ".venv", "venv", "node_modules"}
# The literal expected values a fix must keep, by what the contract calls them.
EXPECTATION_LABELS = {"table_rows": "table rows", "examples": "explicit examples",
                      "asserted": "literal expected values"}
# The tokens that only lay code out, which `_parts` leaves out.
LAYOUT = {tokenize.NL, tokenize.INDENT, tokenize.DEDENT, tokenize.ENDMARKER}
# An import, `if TYPE_CHECKING:`, or both on one line, as the text of a part (`_parts`).
ADDED_IMPORT = re.compile(r"(if (typing \. )?TYPE_CHECKING : ?)?((import|from) .+)?", re.DOTALL)


# ---------------------------------------------------------------- keeping


def keep(folder: Path, project: Path, rows: list[dict],
         sources: dict[str, Path] | None = None) -> None:
    """At DONE: every stub file of the rows (from `sources` where given, a scoped run's stubs
    after the code exists), the rows, and each row's expectations."""
    for rel in stub_paths(rows):
        target = folder / KEPT_STUBS / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile((sources or {}).get(rel, project / rel), target)
    write_json_atomic(folder / KEPT_ROWS, {"rows": rows})
    write_json_atomic(folder / KEPT_EXPECTATIONS,
                      {row["id"]: expectations(project, row) for row in rows})


def keep_row(folder: Path, project: Path, row: dict) -> None:
    """An accepted improvement joins the kept rows and expectations; later fixes keep it."""
    write_json_atomic(folder / KEPT_ROWS, {"rows": kept_rows(folder) + [row]})
    write_json_atomic(folder / KEPT_EXPECTATIONS,
                      dict(kept_expectations(folder), **{row["id"]: expectations(project, row)}))


def kept_rows(folder: Path) -> list[dict]:
    return read_json(folder / KEPT_ROWS)["rows"]


def kept_expectations(folder: Path) -> dict:
    return read_json(folder / KEPT_EXPECTATIONS)


def is_kept(folder: Path) -> bool:
    return (folder / KEPT_ROWS).is_file() and (folder / KEPT_EXPECTATIONS).is_file()


def stub_paths(rows: list[dict]) -> list[str]:
    return sorted({s["path"] for row in rows for s in row["stubs"]})


def kept_sources(folder: Path, rows: list[dict]) -> dict[str, Path]:
    """Each stub file of `rows` as the run in `folder` keeps it."""
    return {rel: folder / KEPT_STUBS / rel for rel in stub_paths(rows)}


def missing_stubs(folder: Path, row: dict) -> list[str]:
    return [f"{row['id']}: no kept stub {s['path']} (a missing stub is a refusal)"
            for s in row["stubs"] if not (folder / KEPT_STUBS / s["path"]).is_file()]


# ---------------------------------------------------------------- the joined stub file


def is_stub(node: ast.AST | None) -> bool:
    """A stub function or class, by testing-forces' stub rule."""
    if isinstance(node, ast.ClassDef):
        return _is_stub_class(node)
    return isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and _is_stub_body(node)


def joined_stubs(built: Path, kept: Path, symbols: set[str]) -> str | None:
    """The code of `built` with a stub in place of each of `symbols`: the one `kept` holds, else
    `built`'s own. A class goes before what it holds; a stub `built` lacks goes last in its class
    or file, in `kept`'s order. A symbol neither holds as a stub stays as it is, for the caller's
    stub check to find; None when `built` cannot be parsed. SOURCE_OF_TRUTH: CS-1 SR-13."""
    tree, older = _module(built), _module(kept) or ast.Module([], [])
    if tree is None:
        return None
    stubs = {s: node for s in symbols if is_stub(node := _find_symbol(older, s))}
    own = {s: node for s in symbols - stubs.keys() if is_stub(node := _find_symbol(tree, s))}
    for symbol, node in sorted((stubs | own).items(), key=lambda item: (
            item[0].count("."), item[0] in own, item[1].lineno)):
        _place(tree, symbol, node)
    return ast.unparse(tree)


def _place(tree: ast.Module, symbol: str, stub: ast.stmt) -> None:
    """Put `stub` where `tree` defines `symbol`, else last in the class or file that would hold
    it; nowhere when `tree` lacks that class."""
    holder = symbol.rpartition(".")[0]
    owner, old = _find_symbol(tree, holder) if holder else tree, _find_symbol(tree, symbol)
    if owner is not None:
        index = owner.body.index(old) if old else len(owner.body)
        owner.body[index:index + 1] = [stub]


# ---------------------------------------------------------------- expectations and no weaker


def expectations(project: Path, row: dict) -> dict | None:
    """The `then` of the row and the literals its test function expects; None when the test
    function cannot be found or parsed."""
    node = test_function(project, row)
    if node is None:
        return None
    return {"then": list(row["then"]),
            "table_rows": [ast.unparse(d) for d in node.decorator_list if is_table(d)],
            "examples": [ast.unparse(d) for d in node.decorator_list if _calls(d, "example")],
            "asserted": sorted(_asserted_literals(node))}


def test_function(project: Path, row: dict) -> ast.FunctionDef | ast.AsyncFunctionDef | None:
    """The row's test function in its test file; None when it cannot be found or parsed."""
    module = _module(project / row["test_file"])
    return _test_function(module, row["test_name"]) if module else None


def is_table(decorator: ast.expr) -> bool:
    """A `parametrize` decorator: the table that holds a test's rows."""
    return _calls(decorator, "parametrize")


def weaker_errors(test_id: str, kept: dict | None, now: dict | None, entry_then: list) -> list[str]:
    """"No weaker": the entry's `then` and every literal of the test equal the kept ones."""
    if kept is None or now is None:
        return [f"{test_id}: its test function cannot be read to compare its expectations"]
    errors = [] if entry_then == kept["then"] else [
        f"{test_id}: the contract entry's then {entry_then!r} differs from the kept "
        f"{kept['then']!r}"]
    for key, label in EXPECTATION_LABELS.items():
        if now[key] != kept[key]:
            errors.append(f"{test_id}: its {label} differ from its contract entry's (a fix keeps "
                          f"them): kept {kept[key]!r}, now {now[key]!r}")
    return errors


def statements(path: Path, without: set[str] = frozenset()) -> dict[str, str] | None:
    """A test file per top-level statement, as a normalized dump, less the test functions named in
    `without` (`f` or `Class::f`): what a change to those tests may not touch, their sibling
    tests, fixtures, module constants (where a table or expected value kept outside a function
    lives) and imports, each bound name its own `import <name>` entry. A named function the file
    lacks is skipped; None when the file cannot be parsed."""
    module = _module(path)
    if module is None:
        return None
    for name in without:
        node = _test_function(module, name)
        for scope in ast.walk(module):
            if isinstance(body := getattr(scope, "body", None), list) and node in body:
                body.remove(node)
    found: dict[str, str] = {}
    seen: dict[str, int] = {}
    for stmt in module.body:
        if isinstance(stmt, (ast.Import, ast.ImportFrom)):
            for alias in stmt.names:  # `*` binds unknown names: its key reads as a change
                bound = (alias.asname or alias.name).split(".")[0]
                bound = bound if bound != "*" else f"* from {getattr(stmt, 'module', None)}"
                found[f"import {bound}"] = ast.dump(ast.ImportFrom(
                    getattr(stmt, "module", None), [alias], getattr(stmt, "level", 0)))
        else:
            label = _label(stmt)
            seen[label] = seen.get(label, 0) + 1
            found[label if seen[label] == 1 else f"{label} #{seen[label]}"] = ast.dump(stmt)
    found[NAMES_USED] = " ".join(sorted({n.id for stmt in module.body for n in ast.walk(stmt)
                                        if isinstance(n, ast.Name)}))
    return found


def statement_changes(was: dict[str, str], now: dict[str, str]) -> list[str]:
    """The statements added, removed or changed between two `statements` results, except an added
    import of a name no remaining statement uses (so it cannot shadow a builtin or a name a
    sibling reads): only the changed tests use it."""
    used = set(was.get(NAMES_USED, "").split())
    return sorted(key for key in was.keys() | now.keys() if key != NAMES_USED
                  and was.get(key) != now.get(key)
                  and not (key not in was and key.startswith("import ")
                           and not key.startswith("import *")
                           and key.removeprefix("import ") not in used))


def only_imports_added(text: str, older: str) -> bool:
    """Every part of `older` stands in `text`, in order, an import perhaps with more names, and
    between them only imports without a comment (SR-1, SR-4)."""
    left = _parts(older)
    for part in _parts(text):
        if left and (part == left[0] or _gains_names(part, left[0])):
            left.pop(0)
        elif part[2] or not ADDED_IMPORT.fullmatch(part[1]):
            return False
    return not left


def _parts(text: str) -> list[tuple[int, str, tuple[str, ...]]]:
    """Python code as a sequence, its layout left out: each statement or block header as its
    depth, its tokens and the comments on it; each comment on a line of its own, alone."""
    parts, depth, words, comments = [], 0, [], []
    for token in tokenize.generate_tokens(io.StringIO(text).readline):
        depth += (token.type == tokenize.INDENT) - (token.type == tokenize.DEDENT)
        if token.type == tokenize.COMMENT and not words:
            parts.append((0, "", (token.string.rstrip(),)))
        elif token.type == tokenize.COMMENT:
            comments.append(token.string.rstrip())
        elif token.type == tokenize.NEWLINE or (token.type, token.string) == (tokenize.OP, ";"):
            parts += [(depth, " ".join(words), tuple(comments))] if words else []
            words, comments = [], []
        elif token.type not in LAYOUT:
            words.append(token.string)
    return parts


def _gains_names(part: tuple, older: tuple) -> bool:
    """`part` is the import `older` with the same place, comments and source, and more names."""
    if part[::2] != older[::2] or not all(p[1].startswith(("import ", "from "))
                                          for p in (part, older)):
        return False
    now, was = (ast.parse(p[1]).body[0] for p in (part, older))
    return all(getattr(now, key, None) == getattr(was, key, None) for key in ("module", "level")) \
        and {(a.name, a.asname) for a in now.names} >= {(a.name, a.asname) for a in was.names}


def test_file_errors(row: dict, tree: dict[str, str], rows: list[dict],
                     existing: set[str] | None = None) -> list[str]:
    """A test file a repair or scoped run may write: a `test_*.py` file that is no stub and is
    either new or an existing one it may change (`existing`; by default any in the kept tests'
    folders): production code and another component's tests never hold its test."""
    rel, folders = row["test_file"], {PurePosixPath(r["test_file"]).parent for r in rows}
    stubs = {s["path"] for r in [*rows, row] for s in r["stubs"]}
    path = PurePosixPath(rel)
    may_change = (rel in existing) if existing is not None else any(
        f == PurePosixPath(".") or f in path.parents for f in folders)
    if not (path.name.startswith("test_") and path.suffix == ".py") or rel in stubs or (
            rel in tree and not may_change):
        return [f"{row['id']}.test_file: {rel} is neither a new test_*.py file nor an existing "
                "test file of this contract it may change"]
    return []


def tree_digests(project: Path) -> dict[str, str]:
    """The sha256 of every working-tree file (`working_tree`): a change anywhere in it is seen,
    while run folders, caches and secret files are never read."""
    return {rel: hashlib.sha256((project / rel).read_bytes()).hexdigest()
            for rel in working_tree(project)}


def _label(stmt: ast.stmt) -> str:
    if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return stmt.name
    if isinstance(stmt, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
        targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
        return ", ".join(ast.unparse(t) for t in targets)
    return ast.unparse(stmt)[:60]


def _module(path: Path) -> ast.Module | None:
    try:
        return ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError, UnicodeDecodeError, ValueError):
        return None


def _test_function(module: ast.Module, test_name: str
                   ) -> ast.FunctionDef | ast.AsyncFunctionDef | None:
    scope: ast.AST = module
    for name in test_name.split("::"):
        scope = next((n for n in getattr(scope, "body", []) if getattr(n, "name", None) == name),
                     None)
        if scope is None:
            return None
    return scope if isinstance(scope, (ast.FunctionDef, ast.AsyncFunctionDef)) else None


def _calls(node: ast.expr, name: str) -> bool:
    return isinstance(node, ast.Call) and ast.unparse(node.func).split(".")[-1] == name


def _asserted_literals(function: ast.AST) -> list[str]:
    """Each literal inside an `assert`, and each argument of a `pytest.raises` call."""
    found = []
    for node in ast.walk(function):
        if isinstance(node, ast.Assert):
            found += _literals(node.test)
        elif _calls(node, "raises"):
            found += [ast.unparse(a) for a in node.args]
            found += [f"{k.arg}={ast.unparse(k.value)}" for k in node.keywords]
    return found


def _literals(node: ast.AST) -> list[str]:
    """The largest literal sub-expressions of `node`, as source text."""
    if isinstance(node, ast.expr) and _is_literal(node):
        return [ast.unparse(node)]
    return [text for child in ast.iter_child_nodes(node) for text in _literals(child)]


def _is_literal(node: ast.expr) -> bool:
    try:
        ast.literal_eval(node)
    except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
        return False
    return True


# ---------------------------------------------------------------- the two checks


@contextmanager
def at_kept_stubs(project: Path, sources: dict[str, Path]) -> Iterator[Path]:
    """A working-tree copy of the project (its tracked and untracked, not ignored files) in which
    each stub file is its source in `sources`; removed afterwards."""
    with tempfile.TemporaryDirectory(prefix="lt-kept-") as tmp:
        copy = Path(tmp) / "tree"
        for rel in working_tree(project):
            target = copy / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(project / rel, target)
        for rel, source in sorted(sources.items()):
            (copy / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, copy / rel)
        yield copy


def working_tree(project: Path) -> list[str]:
    """The project's tracked and untracked, not ignored files, less those never copied."""
    done = subprocess.run(["git", "-c", "core.quotepath=off", "ls-files", "-z", "--cached",
                           "--others", "--exclude-standard"], cwd=project, capture_output=True,
                          check=True)
    rels = [r for r in done.stdout.decode("utf-8").split("\0") if r]
    return [r for r in rels if (project / r).is_file() and not _never_copied(r)]


def _never_copied(rel: str) -> bool:
    parts = PurePosixPath(rel).parts
    name = parts[-1]
    return bool(NOT_COPIED.intersection(parts)) or name.startswith(".env") or name.endswith(".env")


def red_at_kept_stubs(project: Path, folder: Path, state: dict, projected: list[dict],
                      label: str, sources: dict[str, Path] | None = None) -> list[str]:
    """Every projected row fails at its kept stub (`sources`, by default the stubs `folder`
    keeps) for the right reason, in a working-tree copy."""
    lean = lean_baseline(state["python"])
    if "unavailable" in lean:
        return [f"the lean baseline cannot be computed: {lean['unavailable'][-500:]}"]
    log = evidence_path(folder, "guard", label)
    with at_kept_stubs(project, sources or kept_sources(folder, projected)) as copy:
        run = LeanRun(copy, folder, state, projected)
        errors = [f"kept stub: {e}" for e in stub_check(run)]
        with profile_guard(log, lean):
            for row in projected if not errors else []:
                errors += [f"at its kept stub: {e}" for e in red_check(run, row["id"])]
    if errors:
        return errors
    return unwatched(folder, projected, [row["id"] for row in projected], log, lean)


def merged_errors(project: Path, folder: Path, state: dict, projected: list[dict],
                  sources: dict[str, Path], parent: Path) -> list[str]:
    """Before a scoped run's merge: every test of the merged contract is red, each in a copy where
    only its own stub files are replaced, by `sources` else by the ones `parent` keeps; one error
    for each that is not, naming it. SOURCE_OF_TRUTH: CS-1 SR-16
    (cc-slicing/scoped_run_stubs.md)."""
    lean = lean_baseline(state["python"])
    if "unavailable" in lean:
        return [f"the lean baseline cannot be computed: {lean['unavailable'][-500:]}"]
    log, run = evidence_path(folder, "guard", "merge"), LeanRun(project, folder, state, projected)
    with profile_guard(log, lean):
        errors = run_red_checks(projected, partial(_red_alone, run, sources, parent),
                                red_workers(len(projected)))
    return errors + unwatched(folder, projected, [row["id"] for row in projected], log, lean)


def _red_alone(run: LeanRun, sources: dict[str, Path], parent: Path, test_id: str) -> list[str]:
    """One test's red check in a copy of its own, with only its own stub files replaced; each
    error names the test."""
    row = run.test(test_id)
    own = {rel: sources.get(rel, kept) for rel, kept in kept_sources(parent, [row]).items()}
    if missing := [rel for rel, source in own.items() if not source.is_file()]:
        return [f"{test_id}: no kept stub {rel} (a missing stub is a refusal)" for rel in missing]
    with at_kept_stubs(run.project, own) as copy:
        return red_check(LeanRun(copy, run.folder, run.state, [row]), test_id)


def green_errors(project: Path, folder: Path, state: dict, projected: list[dict],
                 label: str) -> list[str]:
    """Every projected row passes on the real code in the project, under the profile guard."""
    lean = lean_baseline(state["python"])
    if "unavailable" in lean:
        return [f"the lean baseline cannot be computed: {lean['unavailable'][-500:]}"]
    log, errors = evidence_path(folder, "guard", label), []
    with profile_guard(log, lean), tempfile.TemporaryDirectory() as tmp:
        for row in projected:
            errors += _green_one(project, state["python"], row, Path(tmp) / f"{row['id']}.xml")
    return errors + unwatched(folder, projected, [r["id"] for r in projected], log, lean)


def _green_one(project: Path, python: str, row: dict, report: Path) -> list[str]:
    node = f"{row['test_file']}::{row['test_name']}"
    try:
        done = run_pytest_node(python, project, node, report, GREEN_TIMEOUT)
    except subprocess.TimeoutExpired:
        return [f"{row['id']}: on the real code pytest did not finish within {GREEN_TIMEOUT}s"]
    cases = list(ET.parse(report).getroot().iter("testcase")) if report.is_file() else []
    bad = [c.get("name") for c in cases if len(c) and any(
        child.tag in ("failure", "error", "skipped") for child in c)]
    if not cases or bad or done.returncode != 0:
        return [f"{row['id']}: does not pass on the real code (exit {done.returncode}; "
                f"cases not passing: {bad or 'none collected'}): {done.stdout[-600:]}"]
    return []
