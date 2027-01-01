"""The Hypothesis allow-list of a deploy-testing-forces gate.

INTENT: Refuse early the known ways a file pytest can load, or code the run added anywhere, changes
    Hypothesis settings or reaches the profile guard. The static list cannot be complete; dynamic
    reach is the runtime guard's (guard/lt_profile_guard.py).
OWNS: The settings scope (what pytest can load for the rows, graded whole, and every `.py` file
    changed since the base commit, of which a changed production file pytest does not load is
    graded on the statements `lt_base_additions` finds added, unless it holds a refused star
    import, `_split_allowed`); the allow-list of Hypothesis imports and names; the root
    conftest's exact profile pair; one-value strategies; the refusal of code naming the guard or
    its environment and of a module shadowing it.
INPUTS: The project folder, the write round's rows, the base commit.
OUTPUTS: The allow-list's error strings, each naming the file and line.
INVARIANTS: In a file pytest loads for the rows, and in every statement the run added, rewrote
    or revived elsewhere, no listed refusal and no use of a name bound by a refused import passes;
    settings appear only as the root conftest's exact pair. The limits lt_base_additions.py
    states are beyond the static list (the profile guard's).
PRESERVES: Production code that predates the base, which is the project's, not the run's.
EXCLUDES: Boundary binding (lt_boundaries.py); telling a run's additions to a production module
    from its older code (lt_base_additions.py); every JSON format (lt_formats.py); running tests,
    the stub and red checks (lt_gate.py, testing-forces); judging whether a strategy is too
    narrow beyond one value (the auditor).
DEPENDS_ON: lt_base_additions.py; lt_boundaries.py (`_callee`, `_literal`, `_resolve`);
    testing-forces tf_formats.py (`PYTEST_FILE`) and tf_tests_phase.py (`_conftests`,
    `support_files`); git and the standard library.
SOURCE_OF_TRUTH: references/schema.md "Hypothesis settings: an allow-list", "The profile guard";
    design audit 3 findings 1 and 2.
"""

from __future__ import annotations

import ast
import configparser
import subprocess
import tomllib
from pathlib import Path, PurePosixPath

from lt_base_additions import added_statements, base_source
from lt_boundaries import _callee, _literal, _resolve
from tf_formats import PYTEST_FILE
from tf_tests_phase import _conftests, support_files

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
    tracked, untracked = _changed_files(project, base)
    loadable = loadable_files(project, rows, tracked + untracked, [t for _, t in addopts],
                              pythonpath)
    for rel in sorted(rel for rel in {*tracked, *untracked, *loadable}
                      if rel.endswith(".py") and (project / rel).is_file()):
        production = _graded_against_base(rel, loadable)
        older = base_source(project, base, rel) if production and rel in tracked else None
        errors += _file_errors(project, rel, rel == root, production, older)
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


def loadable_files(project: Path, rows: list[dict], changed: list[str], addopts: list[str],
                   pythonpath: list[str]) -> set[str]:
    """Every project file pytest can load for the rows: their test files, conftests and support
    modules, and every plugin module named from those or from a `changed` file."""
    loadable = set()
    for row in rows:
        loadable.add(row["test_file"])
        loadable.update(_conftests(project, row["test_file"]))
        loadable.update(support_files(project, row["test_file"]))
    plugins = [t[2:] or n for t, n in zip(addopts, addopts[1:] + [""]) if t.startswith("-p")]
    names = [p for p in plugins if p and not p.startswith("no:")]
    seen = loadable | set(changed)
    pending = sorted(seen)
    while names or pending:  # pytest follows pytest_plugins through every module it loads
        for module in filter(None, (_module_file(project, n, pythonpath) for n in names)):
            loadable.add(module)
            if module not in seen:
                seen.add(module)
                pending.append(module)
        names = _pytest_plugins(project / pending.pop()) if pending else []
    return loadable


def _changed_files(project: Path, base: str) -> tuple[list[str], list[str]]:
    """(`.py` files git tracks that changed since `base`, untracked `.py` files), relative to the
    project, not the repository, the run folder excluded."""
    tracked = _git(project, "diff", "--name-only", "--relative", base)
    untracked = _git(project, "ls-files", "--others", "--exclude-standard")
    return _run_sources(tracked), _run_sources(untracked)


def _run_sources(paths: list[str]) -> list[str]:
    return [rel for rel in paths if rel.endswith(".py") and not rel.startswith(RUN_FOLDER + "/")]


def _graded_against_base(rel: str, loadable: set[str]) -> bool:
    """A changed file pytest does not load for the rows and pytest would not collect: production
    code, whose code from before the base is the project's, not the run's."""
    return rel not in loadable and not PYTEST_FILE.fullmatch(PurePosixPath(rel).name)


def _git(project: Path, *argv: str) -> list[str]:
    done = subprocess.run(["git", "-c", "core.quotepath=off", *argv], cwd=project,
                          capture_output=True, encoding="utf-8", check=True)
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


def _file_errors(project: Path, rel: str, is_root: bool, production: bool,
                 older: str | None) -> list[str]:
    """The allow-list over one file. With `older`, a production file's text at the base: when its
    only change is statements a run may add (`added_statements`), only those are graded, with a
    name bound through a refused import refused at each use there, since the base's own import is
    the project's; otherwise the whole file is graded, a production file's refusals saying so."""
    try:
        tree = ast.parse((project / rel).read_text(encoding="utf-8"))
    except (OSError, SyntaxError) as exc:
        return [f"{rel}: does not parse ({exc}); the allow-list cannot read it"]
    added = _split_allowed(tree, added_statements(tree, older, _module_name(rel))
                           if older is not None else None)
    found = _refusals(tree, is_root, *_grading_scope(tree, added))
    errors = [f"{rel}:{line}: {why}" for line, why in found]
    if errors and production and added is None:
        errors.append(f"{rel}: changed beyond stubs, imports, docstrings and `__all__` since the "
                      "base, so the whole file is graded")
    return errors


def _module_name(rel: str) -> str:
    """The name the file is imported by: its stem, or its package's for an `__init__.py`."""
    path = PurePosixPath(rel)
    return path.parent.name if path.stem == "__init__" else path.stem


def _split_allowed(tree: ast.Module, added: list[ast.stmt] | None) -> list[ast.stmt] | None:
    """`added`, unless the file holds a refused star import: the names it binds are unknown, so no
    use of them could be refused as a door (`_door_use`); the whole file is graded instead."""
    return None if added is None or "*" in _door_names(tree) else added


def _grading_scope(tree: ast.Module, added: list[ast.stmt] | None) -> tuple[list, frozenset[str]]:
    """(the nodes graded, the door names refused at a use): the whole tree with no doors, or the
    `added` statements with the file's door names, since its older imports are not graded."""
    if added is None:
        return list(ast.walk(tree)), frozenset()
    return [n for stmt in added for n in ast.walk(stmt)], _door_names(tree)


def _refusals(tree: ast.Module, is_root: bool, graded: list[ast.AST],
              doors: frozenset[str]) -> list[tuple[int, str]]:
    """(line, reason) of every refused node among `graded`, a use of a door name included;
    one-value strategies last."""
    allowed = ALLOWED_NAMES | (PROFILE_NAMES if is_root else frozenset())
    pair = _pair_statements(tree) if is_root else []
    inside = {id(n) for stmt in pair for n in ast.walk(stmt)}
    bound, found = _hypothesis_names(tree), []
    for node in graded:
        problem = None if id(node) in inside else _refusal(node, allowed, is_root) or \
            (_binding_refusal(node) if is_root else None) or _hypothesis_attribute(node, bound) \
            or _door_use(node, doors)
        if problem:
            found.append((getattr(node, "lineno", 0),
                          f"{problem} is outside the Hypothesis allow-list"))
    ids = {id(n) for n in graded}
    return found + [(n.lineno, why) for n, why in _one_value_strategies(tree) if id(n) in ids]


def _door_names(tree: ast.Module) -> frozenset[str]:
    """Names bound by an imported name the allow-list refuses (Hypothesis beyond the list,
    importlib, `sys.modules`, the profile guard), each name of an import judged alone."""
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import | ast.ImportFrom):
            names |= {a.asname or a.name.split(".")[0] for a in node.names
                      if _refusal(_import_of(node, a), ALLOWED_NAMES, is_root=False)}
    return frozenset(names)


def _import_of(node: ast.Import | ast.ImportFrom, alias: ast.alias) -> ast.Import | ast.ImportFrom:
    """The import statement of one of `node`'s names alone."""
    if isinstance(node, ast.Import):
        return ast.Import(names=[alias])
    return ast.ImportFrom(module=node.module, names=[alias], level=node.level)


def _door_use(node: ast.AST, doors: frozenset[str]) -> str | None:
    if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id in doors:
        return f"a use of {node.id} (bound by a refused import)"
    return None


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
