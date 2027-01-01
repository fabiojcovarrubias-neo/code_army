"""Boundary binding of a deploy-testing-forces gate: a stated boundary is run as one call with its
values together.

INTENT: Decide from the test sources, never from the author's JSON labels, that every stated
    boundary is run as one call with its values together.
OWNS: Finding a seam's calls in a test function and binding a boundary jointly through one call's
    literal arguments, one parametrize row (stacked decorators as a product) or one @example; the
    presence fallback; reading a `HookEvent` argument through the one production decoder chain
    (`_through_read_event`); reading a literal through a module-level name (`_literal`,
    `_resolve`) and a call's callee name (`_callee`), which the Hypothesis allow-list reuses.
INPUTS: The project folder, the write round's rows, the accepted evaluation.
OUTPUTS: Boundary bindings (`BD<k>` -> test and `joint` or `presence`) and error strings.
INVARIANTS: A boundary is bound only when one call supplies all its values (types kept, so True is
    not 1), else by presence of every literal when the call cannot be resolved. A `HookEvent`
    argument supplies a value only as `read_event(json.dumps(<literal dict>).encode("utf-8"))`,
    with `read_event` and `json` each the file's one binding of its name (a star import binds
    every name), imported from the production `tools.code_commander.host_events` and as `import
    json`, neither imported again under another name, each only ever called (`json` only through
    a call such as `json.dumps(...)`), no import of `host_events` or a package above it, no string
    with a dotted part `json` or `read_event` (except a last `json` after a part that is non-empty,
    not the test module's name and free of TEMPLATE_MARKS: a file name's extension) or
    containing the `host_events` path, and no reflective name, attribute or module import
    (REFLECTIVE_NAMES, REFLECTIVE_ATTRIBUTES) anywhere in the file; nothing else is unwrapped, so
    the only call this binds that the check refused before is that chain. The pin is a static
    read of the test file: a patch made in a conftest, a plugin or another module, through
    another imported production module's attributes (`claude_hook.json`), or through a name
    computed by means the lists do not name (`".js" + "on"`, `"x.json".replace("x", __name__)`),
    is out of its reach.
EXCLUDES: Which rows claim which boundaries and every JSON format (lt_formats.py); the Hypothesis
    allow-list (lt_source_checks.py); running tests (lt_gate.py).
DEPENDS_ON: lt_formats.py (`seam_parameters`); testing-forces tf_code_checks.py (`_find_symbol`,
    `_parse_def`); the standard library.
SOURCE_OF_TRUTH: references/schema.md "Boundary binding".
"""

from __future__ import annotations

import ast
from pathlib import Path

from lt_formats import seam_parameters
from tf_code_checks import _find_symbol, _parse_def

UNRESOLVED = object()  # an argument or source the check cannot read: presence decides
HOOK_EVENT = "HookEvent"  # the seam parameter annotation whose argument a hook event decodes
READ_EVENT_MODULE = "tools.code_commander.host_events"  # the production home of `read_event`
UTF_8 = "utf-8"  # the one encoding of the chain read_event(json.dumps(<dict>).encode(UTF_8))
CHAIN_NAMES = frozenset({"json", "read_event"})  # a string naming either can target a patch
TEMPLATE_MARKS = frozenset("{}%$")  # a prefix holding one is filled at run time, not a file stem
# Names through which a test can rebind or patch a module or global without a visible store.
REFLECTIVE_NAMES = frozenset({"globals", "vars", "exec", "eval", "compile", "__import__",
                              "__builtins__", "builtins", "getattr", "setattr", "delattr", "sys",
                              "importlib", "inspect"})
REFLECTIVE_ATTRIBUTES = frozenset({"__dict__", "__globals__", "f_globals"})


def boundary_bindings(project: Path, rows: list[dict], evaluation: dict) -> tuple[dict, list[str]]:
    """Each boundary's binding by the first claiming row that binds it, joint before presence."""
    seams = {s["name"]: s for s in evaluation["seams"]}
    bindings, errors = {}, []
    for boundary in evaluation.get("boundaries", []):
        found = [(row["id"], _bind(project, row, boundary, seams[boundary["seam"]]))
                 for row in rows if boundary["id"] in row["boundaries"]]
        best = next((f for f in found if f[1] == "joint"), None) or next(
            (f for f in found if f[1] == "presence"), None)
        if best:
            bindings[boundary["id"]] = {"test": best[0], "binding": best[1]}
        else:
            nodes = ", ".join(f"{r['test_file']}::{r['test_name']}" for r in rows
                              if boundary["id"] in r["boundaries"]) or "no claiming test"
            errors.append(f"boundary {boundary['id']}: value not found in {nodes}")
    return bindings, errors


def _bind(project: Path, row: dict, boundary: dict, seam: dict) -> str | None:
    function, tree = _test_function(project, row)
    if function is None:
        return None
    calls = [n for n in ast.walk(function) if isinstance(n, ast.Call)
             and _callee(n) == seam["symbol"].rsplit(".")[-1]]
    params = seam_parameters(seam) or []
    events = _pinned_hook_event_parameters(seam, tree, Path(row["test_file"]).stem)
    readings = [_through_read_event(_call_arguments(call, params, boundary["args"]), events)
                for call in calls]
    if any(r is not UNRESOLVED and _joint(function, tree, r, boundary["args"]) for r in readings):
        return "joint"
    if (not calls or UNRESOLVED in readings) and _present(function, boundary["args"].values()):
        return "presence"
    return None


def _test_function(project: Path, row: dict) -> tuple[ast.AST | None, ast.Module | None]:
    try:
        tree = ast.parse((project / row["test_file"]).read_text(encoding="utf-8"))
    except (OSError, SyntaxError):
        return None, None
    return _find_symbol(tree, row["test_name"].replace("::", ".")), tree


def _callee(call: ast.Call) -> str | None:
    func = call.func
    if isinstance(func, ast.Name):
        return func.id
    return func.attr if isinstance(func, ast.Attribute) else None


def _call_arguments(call: ast.Call, params: list[str], wanted: dict) -> dict | object:
    """Seam parameter -> argument node for the boundary's parameters; UNRESOLVED when `*`/`**`
    hides the mapping. A parameter the call leaves to its default maps to None (never binds)."""
    if any(isinstance(a, ast.Starred) for a in call.args) \
            or any(k.arg is None for k in call.keywords):
        return UNRESOLVED
    given = dict(zip(params, call.args)) | {k.arg: k.value for k in call.keywords}
    return {name: given.get(name) for name in wanted}


def _hook_event_parameters(seam: dict) -> set[str]:
    """The seam's parameters annotated exactly `HookEvent`."""
    node = _parse_def(seam.get("signature", ""))
    if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
        return set()
    arguments = node.args.posonlyargs + node.args.args + node.args.kwonlyargs
    return {a.arg for a in arguments
            if a.annotation is not None and ast.unparse(a.annotation) == HOOK_EVENT}


def _pinned_hook_event_parameters(seam: dict, tree: ast.Module, test_module: str) -> set[str]:
    """The seam's `HookEvent` parameters when the test file pins the chain's names, else none."""
    events = _hook_event_parameters(seam)
    return events if events and _chain_names_pinned(tree, test_module) else set()


def _through_read_event(reading: dict | object, events: set[str]) -> object:
    """The reading with each argument of an `events` parameter that is the production chain
    replaced by the chain's dict display; every other argument as read."""
    if reading is UNRESOLVED:
        return reading
    return {name: (_read_event_payload(node) or node) if name in events else node
            for name, node in reading.items()}


def _chain_names_pinned(tree: ast.Module, test_module: str) -> bool:
    """The test file's `read_event` is the production one and its `json` the standard library's,
    and nothing in the file reaches either by a string or by reflection."""
    return _pinned(tree, "read_event", READ_EVENT_MODULE) and _pinned(tree, "json", None) \
        and not _binds_a_module_of_read_event(tree) \
        and not _names_the_chain_in_a_string(tree, test_module) \
        and not _reflective(tree) and not _imports_reflection(tree)


def _read_event_payload(node: ast.AST | None) -> ast.Dict | None:
    """The dict display `<dict>` when `node` is exactly `read_event(json.dumps(<dict>)
    .encode("utf-8"))`, else None. A structural match: the payload itself is never walked."""
    encoded = _only_argument(node) if _calls_name(node, "read_event") else None
    dumped = encoded.func.value if _encodes_utf_8(encoded) else None
    payload = _only_argument(dumped) if _calls_json_dumps(dumped) else None
    return payload if isinstance(payload, ast.Dict) else None


def _only_argument(node: ast.AST | None) -> ast.expr | None:
    """The one plain positional argument of a call with no keywords, else None."""
    if not isinstance(node, ast.Call) or len(node.args) != 1 or node.keywords:
        return None
    return None if isinstance(node.args[0], ast.Starred) else node.args[0]


def _calls_name(node: ast.AST | None, name: str) -> bool:
    """`node` is a call of the bare name `name`."""
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == name


def _encodes_utf_8(node: ast.AST | None) -> bool:
    """`node` is `<expression>.encode("utf-8")`, the encoding a plain string literal."""
    argument = _only_argument(node)
    return isinstance(argument, ast.Constant) and argument.kind is None \
        and type(argument.value) is str and argument.value == UTF_8 \
        and isinstance(node.func, ast.Attribute) and node.func.attr == "encode"


def _calls_json_dumps(node: ast.AST | None) -> bool:
    """`node` is a call of `json.dumps`."""
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
        and node.func.attr == "dumps" and isinstance(node.func.value, ast.Name) \
        and node.func.value.id == "json"


def _names_the_chain_in_a_string(tree: ast.Module, test_module: str) -> bool:
    """Some string in the file has a dotted part `json` or `read_event` or contains the
    `host_events` path, as a string-target patch (`mock.patch("json.dumps", ...)`,
    `monkeypatch.setattr("tests.test_x.read_event", ...)`) would."""
    return any(isinstance(n, ast.Constant) and isinstance(n.value, str)
               and (CHAIN_NAMES & _dotted_names(n.value, test_module)
                    or READ_EVENT_MODULE in n.value)
               for n in ast.walk(tree))


def _dotted_names(text: str, test_module: str) -> set[str]:
    """The `.`-separated parts of `text` that can name an object, without the `json` extension of
    a file name (`run.json`, `a/b/pointer.json`). Why this form: a last `json` names this file's
    `json` only after nothing (`setattr(m, "json", f)`), after a prefix joined (`__name__ +
    ".json"`) or substituted (`"{}.json".format(__name__)`, `"%s.json" % __name__`) at run time,
    or after the test module's own name (`"tests.test_route.json"`); a file name needs none of
    those, and a pure identifier-path test would miss `".read_event"`."""
    parts = text.split(".")
    if len(parts) > 1 and parts[-1] == "json" and parts[-2] not in ("", test_module) \
            and not TEMPLATE_MARKS & set(parts[-2]):
        parts.pop()  # a file name's extension: SD-13's wiring rows write run.json on disk
    return set(parts)


def _binds_a_module_of_read_event(tree: ast.Module) -> bool:
    """Some import binds `host_events` or a package above it (`from tools.code_commander import
    host_events`, `import tools`, `import tools.code_commander.claude_hook`, which binds `tools`),
    whose attributes `read_event` reads at run time."""
    for n in ast.walk(tree):
        for alias in n.names if isinstance(n, ast.Import | ast.ImportFrom) else ():
            path = _bound_path(n, alias)
            if READ_EVENT_MODULE == path or READ_EVENT_MODULE.startswith(path + "."):
                return True
    return False


def _bound_path(statement: ast.Import | ast.ImportFrom, alias: ast.alias) -> str:
    """The dotted path of the object an import alias binds: `import a.b` binds `a`, `import a.b
    as x` binds `a.b`, `from a import b` binds `a.b`."""
    if isinstance(statement, ast.ImportFrom):
        return f"{statement.module}.{alias.name}"
    return alias.name if alias.asname else alias.name.split(".")[0]


def _imports_reflection(tree: ast.Module) -> bool:
    """Some import reaches a reflective module under any name (`import sys as s`,
    `from sys import modules`)."""
    return any((isinstance(n, ast.Import) and any(a.name.split(".")[0] in REFLECTIVE_NAMES
                                                  for a in n.names))
               or (isinstance(n, ast.ImportFrom) and (n.module or "").split(".")[0]
                   in REFLECTIVE_NAMES) for n in ast.walk(tree))


def _reflective(tree: ast.Module) -> bool:
    """The file reads a reflective builtin or namespace attribute, through which a name can be
    rebound without a visible store (`globals()`, `json.__dict__.update(...)`)."""
    return any((isinstance(n, ast.Name) and n.id in REFLECTIVE_NAMES)
               or (isinstance(n, ast.Attribute) and n.attr in REFLECTIVE_ATTRIBUTES)
               for n in ast.walk(tree))


def _pinned(tree: ast.Module, name: str, module: str | None) -> bool:
    """`name` in the test file is its one top-level import from `module`, under no other name,
    and is only ever called (file-local: a patch made outside the file is out of reach)."""
    return _bound_only_by_import(tree, name, module) and not _imported_as_another(tree, name) \
        and _only_called(tree, name)


def _imported_as_another(tree: ast.Module, name: str) -> bool:
    """Some import binds `name` (or a module under it) to a different name (`import json as j`),
    through which the same object can be patched."""
    return any(isinstance(n, ast.alias) and n.asname is not None and n.asname != name
               and name in (n.name, n.name.split(".")[0]) for n in ast.walk(tree))


def _bound_only_by_import(tree: ast.Module, name: str, module: str | None) -> bool:
    """`name`'s only binding in the test file is one top-level import of it from `module`."""
    imports = [s for s in tree.body if _imports(s, name, module)]
    return len(imports) == 1 and _binding_count(tree, name) == 1


def _only_called(tree: ast.Module, name: str) -> bool:
    """Every read of `name` calls it (`read_event(...)`) or calls a function read off it
    (`json.dumps(...)`), so the file never hands the object on nor writes through it
    (`monkeypatch.setattr(json, ...)`, `json.dumps = f`, `json.encoder.x = f`)."""
    callees = {id(n.func) for n in ast.walk(tree) if isinstance(n, ast.Call)}
    called = callees | {id(n.value) for n in ast.walk(tree)
                        if isinstance(n, ast.Attribute) and id(n) in callees}
    return all(id(n) in called for n in ast.walk(tree)
               if isinstance(n, ast.Name) and n.id == name and isinstance(n.ctx, ast.Load))


def _imports(statement: ast.stmt, name: str, module: str | None) -> bool:
    """`statement` is `import <name>` (module None) or `from <module> import <name>`, unaliased."""
    if module is None:
        source = isinstance(statement, ast.Import)
    else:
        source = isinstance(statement, ast.ImportFrom) and statement.module == module \
            and statement.level == 0
    return source and any(a.name == name and a.asname is None for a in statement.names)


def _binding_count(tree: ast.Module, name: str) -> int:
    """How many places in the file bind `name`: imports, stores and deletes, defs and classes,
    parameters, except and match captures."""
    bound = 0
    for n in ast.walk(tree):
        if isinstance(n, ast.alias):
            bound += (n.asname or n.name.split(".")[0]) in (name, "*")  # `*` binds every name
        elif isinstance(n, ast.Name):
            bound += n.id == name and isinstance(n.ctx, ast.Store | ast.Del)
        elif isinstance(n, ast.arg):
            bound += n.arg == name
        elif isinstance(n, ast.MatchMapping):
            bound += n.rest == name
        else:
            bound += getattr(n, "name", None) == name  # def, class, except, match capture
    return bound


def _joint(function: ast.AST, tree: ast.Module, reading: dict, wanted: dict) -> bool:
    """One call's arguments supply every value: literals equal here, test parameters together from
    one parametrize row per decorator (pytest's product) or from one @example."""
    params = {a.arg for a in function.args.args + function.args.kwonlyargs}
    needed = {}
    for name, node in reading.items():
        if isinstance(node, ast.Name) and node.id in params:
            needed[node.id] = wanted[name]
        elif node is None or not _same(_literal(node, tree), wanted[name]):
            return False
    if _reassigned(function, set(needed)):
        return False  # the call reads a value the test body put there, not the row's
    tables = [t for t in (_parametrize(d, tree) for d in function.decorator_list) if t]
    rest = dict(needed)
    for names, table in tables:
        mine = {n: v for n, v in needed.items() if n in names}
        if mine and not any(all(_same(row.get(n, UNRESOLVED), v) for n, v in mine.items())
                            for row in table):
            return False
        for n in mine:
            rest.pop(n)
    return not rest or any(all(_same(e.get(n, UNRESOLVED), v) for n, v in rest.items())
                           for e in _examples(function, tree))


def _reassigned(function: ast.AST, names: set[str]) -> bool:
    """Any store or delete of one of `names` in the body (assignment, for, with, walrus, del)."""
    return any(isinstance(n, ast.Name) and n.id in names and isinstance(n.ctx, ast.Store | ast.Del)
               for n in ast.walk(function))


def _parametrize(decorator: ast.AST, tree: ast.Module) -> tuple[list[str], list[dict]] | None:
    """(argnames, rows as name -> value) of one `pytest.mark.parametrize`; values the check cannot
    read are UNRESOLVED."""
    if not (isinstance(decorator, ast.Call) and len(decorator.args) >= 2
            and ast.unparse(decorator.func).endswith("mark.parametrize")):
        return None
    names = _literal(decorator.args[0], tree)
    names = [n.strip() for n in names.split(",")] if isinstance(names, str) else names
    values = _resolve(decorator.args[1], tree)
    if not isinstance(names, list | tuple) or not isinstance(values, ast.List | ast.Tuple):
        return list(names) if isinstance(names, list | tuple) else [], []
    rows = []
    for element in values.elts:
        if isinstance(element, ast.Call) and ast.unparse(element.func).endswith("param"):
            element = ast.Tuple(elts=element.args)
        cells = [element] if len(names) == 1 else getattr(element, "elts", [])
        rows.append({n: _literal(c, tree) for n, c in zip(names, cells)})
    return list(names), rows


def _examples(function: ast.AST, tree: ast.Module) -> list[dict]:
    """Each @example as parameter -> value: positional arguments fill the parameters @given fills
    (its keywords, or the rightmost parameters for positional strategies)."""
    given = next((d for d in function.decorator_list if isinstance(d, ast.Call)
                  and _callee(d) == "given"), None)
    params = [a.arg for a in function.args.args]
    filled = [k.arg for k in given.keywords] if given and given.keywords else \
        params[len(params) - len(given.args):] if given else []
    return [dict(zip(filled, [_literal(a, tree) for a in d.args]))
            | {k.arg: _literal(k.value, tree) for k in d.keywords}
            for d in function.decorator_list if isinstance(d, ast.Call) and _callee(d) == "example"]


def _resolve(node: ast.AST, tree: ast.Module) -> ast.AST:
    """A module-level name's assigned expression, else the node itself."""
    if isinstance(node, ast.Name):
        for stmt in tree.body:
            if isinstance(stmt, ast.Assign) and any(isinstance(t, ast.Name) and t.id == node.id
                                                    for t in stmt.targets):
                return stmt.value
    return node


def _literal(node: ast.AST, tree: ast.Module) -> object:
    try:
        return ast.literal_eval(_resolve(node, tree))
    except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
        return UNRESOLVED


def _same(a: object, b: object) -> bool:
    """Equal with types kept: True is not 1 and 10.0 is not 10; tuples equal lists."""
    if isinstance(a, list | tuple) and isinstance(b, list | tuple):
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_same(a[k], b[k]) for k in a)
    return type(a) is type(b) and a == b


def _present(function: ast.AST, values) -> bool:
    """Every value appears as a literal somewhere in the test function or its decorators."""
    literals = [v for n in ast.walk(function) if isinstance(n, ast.Constant | ast.UnaryOp | ast.List
                                                            | ast.Tuple)
                if (v := _literal(n, ast.Module(body=[], type_ignores=[]))) is not UNRESOLVED]
    return all(any(_same(lit, value) for lit in literals) for value in values)
