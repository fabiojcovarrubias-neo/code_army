"""The affected set of a change: which tests and mutants it can affect, worked out from recorded facts.

INTENT: Rerun after a change only what the change can affect, and widen to everything a change the
    recorded dependency map cannot vouch for, so selection saves time without ever missing a test
    (owner decision 2).
OWNS: The rule, as pure functions of the files then and now and the dependency map: the function
    body lines a source change touches (`changed_spans`, None when the change is outside every function
    body or on a function's def or decorator lines); a test's digest (its file without its sibling tests); which tests are
    affected (`affected_tests`); which mutant cells a final session must rerun (`stale_cells`).
INPUTS: Source texts then (snapshots) and now; per test its dependency files with their digests
    then, the production lines it ran, whether it runs in process, the other contract tests of its
    file (its siblings, the only functions its digest leaves out); per mutant cell its covering
    tests and their digests then.
OUTPUTS: Sets of test ids and mutant ids, with the reason each was chosen.
INVARIANTS: A test is affected when anything in its file but its sibling tests changed (its own
    function, a fixture, a helper, a module-level line) or its digest cannot be taken, a
    non-production file it depends on changed, a production function whose lines it ran changed, it
    runs out of process and any production file changed, or its lines are unknown. Every test is
    affected when a production change falls outside every function body (an import, a module-level
    statement, a class-level statement, a def or decorator line, a new or removed file): the map cannot
    see who reads it. A test that ran only a changed function's def line (at import) is not affected by
    a change inside its body (SESSION_RULINGS §7).
    A cell is rerun when one of its covering tests' digests changed (the caller's digest covers the
    test and every non-production file it depends on), a test now covers its line that did not, or
    its covering set or a digest is unknown.
EXCLUDES: Reading the run's state, files and snapshots, and writing the dependency map (ptm_baseline.py);
    running anything; when selection is disabled (`--full`, the callers).
DEPENDS_ON: the standard library only.
SOURCE_OF_TRUTH: SPEC-parallel-by-default rev 2, "Affected-set rule", "Dependency map", user stories
    13, 24-28; owner decision 2 (widen to the whole group when the map cannot vouch for a change).
"""

from __future__ import annotations

import ast
import hashlib

WIDE = "a change outside every function body"


def _functions(tree: ast.Module) -> dict[str, ast.AST]:
    """Module functions and class methods by qualified name, decorators included in their span."""
    found: dict[str, ast.AST] = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            found[node.name] = node
        elif isinstance(node, ast.ClassDef):
            found |= {f"{node.name}.{n.name}": n for n in node.body
                      if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    return found


def _span(node: ast.AST) -> range:
    start = min([node.lineno] + [d.lineno for d in node.decorator_list])
    return range(start, node.end_lineno + 1)


def _skeleton(lines: list[str], functions: dict[str, ast.AST]) -> str:
    """The source with every function's span replaced by its name: the module-level code."""
    hidden = {line: name for name, node in functions.items() for line in _span(node)}
    out, last = [], None
    for number, text in enumerate(lines, start=1):
        name = hidden.get(number)
        if name is None:
            out.append(text)
        elif name != last:
            out.append(f"<{name}>")
        last = name
    return "\n".join(out)


def _parse(text: str) -> tuple[list[str], dict[str, ast.AST]] | None:
    try:
        return text.splitlines(), _functions(ast.parse(text))
    except SyntaxError:
        return None


def changed_spans(old: str, new: str) -> set[int] | None:
    """The old file's body lines of every function whose source changed; None for a change elsewhere or to
    a function's header (its def and decorator lines, run at import by every importer: a changed default
    or decorator reaches every caller, SESSION_RULINGS §7)."""
    before, after = _parse(old), _parse(new)
    if before is None or after is None:
        return None
    (old_lines, old_fns), (new_lines, new_fns) = before, after
    if old_fns.keys() != new_fns.keys() or _skeleton(old_lines, old_fns) != _skeleton(new_lines, new_fns):
        return None
    changed = [name for name, node in old_fns.items() if _source(old_lines, node) != _source(new_lines, new_fns[name])]
    if any(_header(old_lines, old_fns[name]) != _header(new_lines, new_fns[name]) for name in changed):
        return None
    return {line for name in changed for line in _body(old_fns[name])}


def _body(node: ast.AST) -> range:
    """A function's lines after its header; the def line itself when the body shares it."""
    first = node.body[0].lineno
    return range(first if first > node.lineno else node.lineno, node.end_lineno + 1)


def _header(lines: list[str], node: ast.AST) -> str:
    return "\n".join(lines[line - 1] for line in _span(node) if line not in _body(node))


def _source(lines: list[str], node: ast.AST) -> str:
    return "\n".join(lines[line - 1] for line in _span(node))


def test_digest(text: str, test_name: str, siblings: set[str]) -> str | None:
    """Digest of everything in a test file but the other contract tests named in `siblings`: the test
    itself, the module-level code, and every fixture, helper and method, whatever its name. None
    when the file does not parse or the test is not found (a nested class, a renamed test): never
    equal to a known digest."""
    parsed = _parse(text)
    own = test_name.replace("::", ".")
    if parsed is None or own not in parsed[1]:
        return None
    lines, functions = parsed
    hidden = {name.replace("::", ".") for name in siblings} - {own}
    others = {name: node for name, node in functions.items() if name in hidden}
    return hashlib.sha256(_skeleton(lines, others).encode()).hexdigest()


def affected_tests(entries: dict[str, dict], now: dict[str, str | None], snapshots: dict[str, str],
                   texts: dict[str, str], production: set[str], production_then: dict[str, str]) -> dict[str, str]:
    """The tests a change affects, each with why. `entries[T]` holds `files` {rel: sha then},
    `lines` {rel: [lines it ran]} or None, `in_process`, `test_file`, `test_name`; `now` maps every
    file of every entry and every production file to its sha now; `snapshots` maps a sha to its
    text then; `texts` maps a file to its text now."""
    changed = {rel for rel, sha in production_then.items() if now.get(rel) != sha}
    if production != set(production_then):
        return {test: "a production file was added or removed" for test in entries}
    spans = {rel: _spans_or_none(snapshots.get(production_then[rel]), texts.get(rel)) for rel in changed}
    if any(span is None for span in spans.values()):
        return {test: WIDE for test in entries}
    out = {}
    for test, entry in entries.items():
        why = _why_affected(entry, now, snapshots, texts, production, spans)
        if why:
            out[test] = why
    return out


def _spans_or_none(old: str | None, new: str | None) -> set[int] | None:
    return None if old is None or new is None else changed_spans(old, new)


def _why_affected(entry: dict, now: dict, snapshots: dict, texts: dict, production: set[str],
                  spans: dict[str, set[int]]) -> str | None:
    for rel, sha in entry["files"].items():
        if now.get(rel) == sha:
            continue
        if rel == entry["test_file"]:
            old, name, siblings = snapshots.get(sha), entry["test_name"], entry["siblings"]
            before = None if old is None else test_digest(old, name, siblings)
            after = test_digest(texts.get(rel, ""), name, siblings)
            if before is None or after is None or before != after:
                return "its test, or a fixture, helper or module-level line of its file, changed"
        elif rel not in production:
            return f"{rel} changed"
    if spans and not entry["in_process"]:
        return "it runs the code out of process"
    if spans and entry["lines"] is None:
        return "its lines are not measured yet"
    ran = {rel: set(lines) for rel, lines in (entry["lines"] or {}).items()}
    if any(ran.get(rel, set()) & span for rel, span in spans.items()):
        return "it ran a changed production function"
    return None


def stale_cells(cells: dict[str, dict], digests_now: dict[str, str | None],
                covering_now: dict[str, set[str]]) -> set[str]:
    """The mutant ids whose cell a final session must rerun: a covering test changed (its digest now
    differs from the one recorded), a test now covers the mutant that did not, or the covering set
    or the recorded digests are unknown."""
    stale = set()
    for gremlin, cell in cells.items():
        covering, recorded = cell.get("covering"), cell.get("tests_sha")
        if covering is None or recorded is None or any(recorded.get(t) is None for t in covering):
            stale.add(gremlin)
        elif any(digests_now.get(t) != recorded.get(t) for t in covering):
            stale.add(gremlin)
        elif covering_now.get(gremlin, set()) - set(covering):
            stale.add(gremlin)
    return stale
