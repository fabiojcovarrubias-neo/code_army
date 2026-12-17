"""The source checks of a deploy-testing-forces gate: boundary binding and the Hypothesis
allow-list.

INTENT: Decide from the test sources, never from the author's JSON labels, that every stated
    boundary is run as one call with its values together, and refuse early the known ways a file
    pytest can load changes Hypothesis settings or reaches the profile guard. The static list
    cannot be complete; dynamic reach is the runtime guard's (guard/lt_profile_guard.py).
OWNS: Finding a seam's calls in a test function and binding a boundary jointly through one call's
    literal arguments, one parametrize row (stacked decorators as a product) or one @example; the
    presence fallback; the settings scope (what pytest can load, and every `.py` file changed since
    the base commit); the allow-list of Hypothesis imports and names; the root conftest's exact
    profile pair; one-value strategies; the refusal of code naming the guard or its environment
    and of a module shadowing it.
INPUTS: The project folder, the write round's rows, the accepted evaluation, the base commit.
OUTPUTS: Boundary bindings (`BD<k>` -> test and `joint` or `presence`) and error strings; the
    allow-list's error strings, each naming the file and line.
INVARIANTS: A boundary is bound only when one call supplies all its values (types kept, so True is
    not 1), else by presence of every literal when the call cannot be resolved; a file in scope
    reaches Hypothesis only through the listed imports; settings appear only as the root
    conftest's exact pair.
EXCLUDES: Which rows claim which boundaries and every JSON format (lt_formats.py); running tests,
    the stub and red checks (lt_gate.py, testing-forces); judging whether a strategy is too
    narrow beyond one value (the auditor).
DEPENDS_ON: lt_formats.py (`seam_parameters`); testing-forces tf_code_checks.py (`_find_symbol`)
    and tf_tests_phase.py (`_conftests`, `support_files`); git and the standard library.
SOURCE_OF_TRUTH: references/schema.md "Boundary binding", "Hypothesis settings: an allow-list",
    "The profile guard";
    design audit 3 findings 1 and 2.
"""

from __future__ import annotations

import ast
import configparser
import subprocess
import tomllib
from pathlib import Path, PurePosixPath

from lt_formats import seam_parameters
from tf_code_checks import _find_symbol
from tf_tests_phase import _conftests, support_files

# ---------------------------------------------------------------- boundary binding

UNRESOLVED = object()  # an argument or source the check cannot read: presence decides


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
    readings = [_call_arguments(call, params, boundary["args"]) for call in calls]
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


# ---------------------------------------------------------------- the Hypothesis allow-list

ALLOWED_NAMES = frozenset({"given", "example", "assume", "note", "event", "target"})
PROFILE_NAMES = frozenset({"settings", "Phase"})
BANNED_CALLS = frozenset({"getattr", "setattr", "delattr", "vars", "globals", "locals",
                          "__import__", "eval", "exec", "compile"})
PROFILE_KEYWORDS = {"derandomize": True, "database": None, "deadline": None}
PHASES = ["Phase.explicit", "Phase.reuse", "Phase.generate", "Phase.target", "Phase.shrink"]
CONFIGS = {"pytest.ini": "pytest", "tox.ini": "pytest", "setup.cfg": "tool:pytest"}
RUN_FOLDER = ".lean_tests"
# Why: the profile guard runs in the test's own process; these touch it or its log by name.
GUARD_TOKENS = ("lt_profile_guard", "LT_GUARD")  # the module anywhere; the env names as a prefix


def settings_errors(project: Path, rows: list[dict], base: str) -> list[str]:
    """The allow-list over the scope; the root conftest pair required when a row is a property."""
    root = root_conftest(rows)
    addopts, pythonpath = _pytest_config(project)
    errors = [f"{name}: addopts {token!r} touches Hypothesis" for name, token in addopts
              if "hypothesis" in token.lower()]
    for rel in scope_files(project, rows, base, [t for _, t in addopts], pythonpath):
        errors += _file_errors(project, rel, is_root=rel == root)
    errors += _shadows(project, rows, pythonpath)
    if any(r["kind"] == "property" for r in rows) and not _has_pair(project / root):
        errors.append(f"{root}: the lean profile pair is required when a row is a property")
    return errors


def _shadows(project: Path, rows: list[dict], pythonpath: list[str]) -> list[str]:
    """Modules named like the guard where pytest imports first (tracked or not): loaded instead."""
    folders = {".", *pythonpath, *(PurePosixPath(r["test_file"]).parent.as_posix() for r in rows)}
    return [f"{folder}/{name}: shadows the profile guard (outside the allow-list)"
            for folder in sorted(folders) for name in (f"{GUARD_TOKENS[0]}.py", GUARD_TOKENS[0])
            if (project / folder / name).exists()]


def root_conftest(rows: list[dict]) -> str:
    """conftest.py in the deepest folder holding every row's test file."""
    parents = [PurePosixPath(r["test_file"]).parent.parts for r in rows]
    common = []
    for parts in zip(*parents):
        if len(set(parts)) != 1:
            break
        common.append(parts[0])
    return PurePosixPath(*common, "conftest.py").as_posix()


def scope_files(project: Path, rows: list[dict], base: str, addopts: list[str],
                pythonpath: list[str]) -> list[str]:
    """Every project `.py` file pytest can load for the rows, and every one changed since `base`."""
    scope = set(_changed_files(project, base))
    for row in rows:
        scope.update(_conftests(project, row["test_file"]))
        scope.update(support_files(project, row["test_file"]))
    plugins = [t[2:] or n for t, n in zip(addopts, addopts[1:] + [""]) if t.startswith("-p")]
    names = [p for p in plugins if p and not p.startswith("no:")]
    pending = sorted(scope)
    while names or pending:  # pytest follows pytest_plugins through every module it loads
        for name in names:
            module = _module_file(project, name, pythonpath)
            if module and module not in scope:
                scope.add(module)
                pending.append(module)
        names = _pytest_plugins(project / pending.pop()) if pending else []
    return sorted(rel for rel in scope if rel.endswith(".py") and (project / rel).is_file())


def _changed_files(project: Path, base: str) -> list[str]:
    """Changed and untracked files since `base`, relative to the project, not the repository."""
    changed = _git(project, "diff", "--name-only", "--relative", base) \
        + _git(project, "ls-files", "--others", "--exclude-standard")
    return [rel for rel in changed if rel.endswith(".py") and not rel.startswith(RUN_FOLDER + "/")]


def _git(project: Path, *argv: str) -> list[str]:
    done = subprocess.run(["git", "-c", "core.quotepath=off", *argv], cwd=project,
                          capture_output=True, text=True, check=True)
    return done.stdout.splitlines()


def _module_file(project: Path, name: str, pythonpath: list[str]) -> str | None:
    for folder in ["", *pythonpath]:
        base = project / folder / Path(*name.split("."))
        for candidate in (base.with_suffix(".py"), base / "__init__.py"):
            if candidate.is_file():
                return candidate.relative_to(project).as_posix()
    return None


def _pytest_plugins(path: Path) -> list[str]:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError):
        return []
    for stmt in tree.body:
        if isinstance(stmt, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "pytest_plugins"
                                                for t in stmt.targets):
            value = _literal(stmt.value, tree)
            value = value.split(",") if isinstance(value, str) else value
            return [v.strip() for v in value if isinstance(v, str)] \
                if isinstance(value, list | tuple) else []
    return []


def _pytest_config(project: Path) -> tuple[list[tuple[str, str]], list[str]]:
    """(file, addopts token) pairs from every pytest configuration present, and `pythonpath`."""
    options, pythonpath = [], []
    pyproject = project / "pyproject.toml"
    if pyproject.is_file():
        tool = tomllib.loads(pyproject.read_text(encoding="utf-8")).get("tool", {})
        for table in (tool.get("pytest", {}).get("ini_options", {}), tool.get("pytest", {})):
            options += [("pyproject.toml", t) for t in _tokens(table.get("addopts", ""))]
            pythonpath += _tokens(table.get("pythonpath", ""))
    for name, section in CONFIGS.items():
        parser = configparser.ConfigParser(interpolation=None)
        if (project / name).is_file() and parser.read(project / name, encoding="utf-8") \
                and parser.has_section(section):
            options += [(name, t) for t in _tokens(parser.get(section, "addopts", fallback=""))]
            pythonpath += _tokens(parser.get(section, "pythonpath", fallback=""))
    return options, pythonpath


def _tokens(value: object) -> list[str]:
    return value.split() if isinstance(value, str) else [str(v) for v in value] \
        if isinstance(value, list) else []


def _file_errors(project: Path, rel: str, is_root: bool) -> list[str]:
    try:
        tree = ast.parse((project / rel).read_text(encoding="utf-8"))
    except (OSError, SyntaxError) as exc:
        return [f"{rel}: does not parse ({exc}); the allow-list cannot read it"]
    allowed = ALLOWED_NAMES | (PROFILE_NAMES if is_root else frozenset())
    pair = _pair_statements(tree) if is_root else []
    inside = {id(n) for stmt in pair for n in ast.walk(stmt)}
    bound, errors = _hypothesis_names(tree), []
    for node in ast.walk(tree):
        problem = None if id(node) in inside else _refusal(node, allowed, is_root) or \
            (_binding_refusal(node) if is_root else None) or _hypothesis_attribute(node, bound)
        if problem:
            line = getattr(node, "lineno", 0)
            errors.append(f"{rel}:{line}: {problem} is outside the Hypothesis allow-list")
    errors += [f"{rel}:{n.lineno}: {why}" for n, why in _one_value_strategies(tree)]
    return errors


def _refusal(node: ast.AST, allowed: frozenset, is_root: bool) -> str | None:
    """Why one node is refused, or None."""
    if isinstance(node, ast.Import | ast.ImportFrom) and any(
            GUARD_TOKENS[0] in name for a in node.names
            for name in (a.name, getattr(node, "module", None) or "")):
        return "an import of the profile guard"
    if isinstance(node, ast.Import):
        return next((f"import {a.name}" for a in node.names if a.name.split(".")[0] in
                     ("hypothesis", "importlib") and not (a.name == "hypothesis.strategies"
                                                          and a.asname)), None)
    if isinstance(node, ast.ImportFrom):
        return _import_from_refusal(node, allowed, is_root)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
            and node.func.id in BANNED_CALLS:
        return f"{node.func.id}()"
    if isinstance(node, ast.Attribute) and (node.attr.startswith("__") and node.attr.endswith("__")
                                            or ast.unparse(node) == "sys.modules"):
        return f"attribute {ast.unparse(node)}"
    text = node.attr if isinstance(node, ast.Attribute) else node.id if isinstance(node, ast.Name) \
        else node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else ""
    if "_hypothesis" in text or GUARD_TOKENS[0] in text or text.startswith(GUARD_TOKENS[1]):
        return f"{text!r}"
    if is_root and isinstance(node, ast.Name) and node.id in PROFILE_NAMES:
        return f"{node.id} beyond the profile pair"
    return None


def _import_from_refusal(node: ast.ImportFrom, allowed: frozenset, is_root: bool) -> str | None:
    module = node.module or ""
    if module.split(".")[0] == "importlib" or module == "sys" and any(a.name == "modules"
                                                                     for a in node.names):
        return f"from {module} import"
    if module == "hypothesis.strategies":
        return None
    if module.split(".")[0] != "hypothesis":
        return None
    if module != "hypothesis":
        return f"from {module} import"
    for alias in node.names:
        if alias.name == "strategies":
            continue
        if alias.name not in allowed or alias.name in PROFILE_NAMES and alias.asname:
            return f"from hypothesis import {alias.name}"
    return None


def _binding_refusal(node: ast.AST) -> str | None:
    """In the root conftest, a binding of `settings` or `Phase` other than importing Hypothesis's
    own (a class, function, argument, alias, store target, or a name from another module), which
    would make the pair a look-alike (Run C audit CP1 M1)."""
    named = node.name if isinstance(node, ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef
                                    | ast.ExceptHandler) else node.arg \
        if isinstance(node, ast.arg) else node.id if isinstance(node, ast.Name) \
        and isinstance(node.ctx, ast.Store | ast.Del) else None
    if named in PROFILE_NAMES:
        return f"a local {named}"
    if isinstance(node, ast.Import | ast.ImportFrom):
        foreign = isinstance(node, ast.Import) or (node.module or "") != "hypothesis"
        return next((f"{a.name} as {a.asname or a.name}" for a in node.names
                     if a.asname in PROFILE_NAMES or foreign and a.name in PROFILE_NAMES), None)
    return None


def _hypothesis_names(tree: ast.Module) -> set[str]:
    """Names this file binds to a Hypothesis module or object."""
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names |= {a.asname or a.name.split(".")[0] for a in node.names
                      if a.name.split(".")[0] == "hypothesis"}
        if isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] == "hypothesis":
            names |= {a.asname or a.name for a in node.names}
    return names


def _hypothesis_attribute(node: ast.AST, bound: set[str]) -> str | None:
    """A `_`-prefixed, `settings` or `Phase` attribute reached from a Hypothesis name: the module's
    internals hold `settings`. Dynamic doors are the runtime guard's (scripts/guard)."""
    if not isinstance(node, ast.Attribute) or not (node.attr.startswith("_")
                                                   or node.attr in PROFILE_NAMES):
        return None
    root = node.value
    while isinstance(root, ast.Attribute | ast.Call | ast.Subscript):
        root = root.func if isinstance(root, ast.Call) else root.value
    return f"attribute {ast.unparse(node)}" if isinstance(root, ast.Name) \
        and root.id in bound else None


def _pair_statements(tree: ast.Module) -> list[ast.stmt]:
    """The root conftest's exact register_profile then load_profile statements, or []."""
    pair = ["settings.register_profile", "settings.load_profile"]
    calls = [(s, s.value) for s in tree.body if isinstance(s, ast.Expr)
             and isinstance(s.value, ast.Call) and ast.unparse(s.value.func) in pair]
    if [ast.unparse(c.func) for _, c in calls] != pair:
        return []
    (register_stmt, register), (load_stmt, load) = calls
    name = _profile_name(register)
    if name is None or _profile_name(load) != name or load.keywords:
        return []
    keywords = {k.arg: k.value for k in register.keywords}
    if None in keywords or set(keywords) != {*PROFILE_KEYWORDS, "phases"}:
        return []
    if any(not isinstance(keywords[k], ast.Constant) or keywords[k].value is not v
           for k, v in PROFILE_KEYWORDS.items()):
        return []
    phases = keywords["phases"]
    if not isinstance(phases, ast.List) or [ast.unparse(e) for e in phases.elts] != PHASES:
        return []
    return [register_stmt, load_stmt]


def _profile_name(call: ast.Call) -> str | None:
    name = call.args[0] if len(call.args) == 1 else None
    return name.value if isinstance(name, ast.Constant) and isinstance(name.value, str) else None


def _has_pair(conftest: Path) -> bool:
    try:
        return bool(_pair_statements(ast.parse(conftest.read_text(encoding="utf-8"))))
    except (OSError, SyntaxError):
        return False


def _one_value_strategies(tree: ast.Module) -> list[tuple[ast.AST, str]]:
    """@given arguments whose only strategy is `just(x)` or `sampled_from` of one literal."""
    found = []
    functions = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)]
    for function in functions:
        for decorator in function.decorator_list:
            if isinstance(decorator, ast.Call) and _callee(decorator) == "given":
                strategies = decorator.args + [k.value for k in decorator.keywords]
                found += [(s, f"a @given strategy of one value ({ast.unparse(s)}) is outside "
                           "the Hypothesis allow-list")
                          for s in strategies if _one_value(_resolve(s, tree), tree)]
    return found


def _one_value(node: ast.AST, tree: ast.Module) -> bool:
    while isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
            and node.func.attr in ("map", "filter", "flatmap"):
        node = node.func.value  # a chain on a one-value strategy still has one value
    if not isinstance(node, ast.Call):
        return False
    if _callee(node) == "just":
        return True
    if _callee(node) != "sampled_from" or len(node.args) != 1:
        return False
    values = _literal(node.args[0], tree)
    return isinstance(values, list | tuple | set) and len(values) == 1
