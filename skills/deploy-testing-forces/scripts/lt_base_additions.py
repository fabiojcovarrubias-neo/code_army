"""What a run added to a production module that existed at the base commit.

INTENT: Tell the statements a run may add to an existing production module (imports, docstrings,
    `__all__`, `if TYPE_CHECKING:` import blocks, stubs) apart from the module's older code, so the
    Hypothesis allow-list grades only the former, and decline that split on any other change it
    can see in the two texts.
OWNS: The module's text at the base; which statements are addable; aligning each block's base
    addables with its current ones in order (an exact copy first, else the first of the same place
    and kind, an edit); declining the split (None) for an addable that computes (a call, lambda or
    walrus outside a stub body), applies older code as a decorator, base or keyword, or changes
    which object a name the base text binds, uses or reads as an attribute holds.
INPUTS: The project, the base commit, a file's path, its current tree, base text and module name.
OUTPUTS: The added and edited addable statements, or None when the whole file must be graded.
INVARIANTS: Statements are returned only when the two trees are equal with every addable left out
    of both, and every base addable keeps its block, its place among the block's other statements,
    its kind, in order, and every name it binds with the same source, and no added or edited one
    computes, applies a decorator, base or keyword naming a name the base holds, imports the
    module itself, binds a name holding a double underscore other than `__all__` (special or
    mangled), or binds anew a name the base text binds, uses or reads as an attribute (a
    module-path name the base text binds, and binds only to that same module, excepted); an edited
    addable is returned whole.
    Older code reaching Hypothesis by string (`globals()["x"]`), through its own helpers (an
    attribute, subscript or operator in an added statement reading an older object included) or
    from another module, a name a builtin or library reads by protocol under a name that is not
    special, and the code an added import runs, are beyond it (the profile guard's).
EXCLUDES: Which statements or names are refused, which files are production code, and declining
    the split for a file holding a refused star import (lt_source_checks.py `_split_allowed`).
DEPENDS_ON: testing-forces tf_code_checks.py (`_is_stub_body`, `_is_stub_class`); git; the
    standard library.
SOURCE_OF_TRUTH: references/schema.md "Hypothesis settings: an allow-list", Scope.
"""

from __future__ import annotations

import ast
import subprocess
from pathlib import Path

from tf_code_checks import _is_stub_body, _is_stub_class

BLOCKS = ("body", "orelse", "finalbody", "handlers")  # the fields of a node that hold statements
TYPE_CHECKING = ("TYPE_CHECKING", "typing.TYPE_CHECKING")
PATH = "path:"  # the source of a name a module path binds


def base_source(project: Path, base: str, rel: str) -> str | None:
    """`rel`'s text at `base`, from the raw blob (no filter, text conversion, attribute or index
    flag applies) with Python's universal newlines; None, so the file is graded whole, when the
    base has no such file or git cannot give it as UTF-8."""
    done = subprocess.run(["git", "cat-file", "blob", f"{base}:./{rel}"], cwd=project,
                          capture_output=True, check=False)
    if done.returncode:
        return None
    try:
        return done.stdout.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
    except UnicodeDecodeError:
        return None


def added_statements(tree: ast.Module, older: str, own: str) -> list[ast.stmt] | None:
    """The addable statements of `tree` that its base text does not hold, an edited one whole,
    when nothing else changed (`_rest_kept`, `_aligned`) and none changes which object a name of
    the older code holds or applies older code (`_rebinds_kept_name`, `_binds_held_name`,
    `_binds_special_name`, `_applies_older_code`, `_imports_itself` with `own`, the module's
    name); None, so the whole file is graded, otherwise or when the base does not parse."""
    try:
        base = ast.parse(older)
    except SyntaxError:
        return None
    current, previous = _layout(tree.body, ()), _layout(base.body, ())
    if not _rest_kept(tree, base, current, previous):
        return None
    held, base_sources, added = _older_names(base), _base_sources(base), []
    for block in current.keys() | previous.keys():
        pairs = _aligned(current.get(block, []), previous.get(block, []))
        if pairs is None or any(_rebinds_kept_name(s, old) or _applies_older_code(s, held)
                                or _binds_held_name(s, old, held, base_sources)
                                or _binds_special_name(s, old) or _imports_itself(s, own)
                                for s, old in pairs):
            return None
        added += [stmt for stmt, _ in pairs]
    return added


def _aligned(now: list[tuple], before: list[tuple]) -> list[tuple] | None:
    """One block's current addables that are not an exact copy of their base partner, each as
    (statement, base partner or None when new). Each base addable is aligned in order with the
    current one of its place and kind that copies it exactly, else the first, an edit; those it
    passes are new. None when one has no partner (moved, reordered or deleted)."""
    pairs, rest = [], list(now)
    for place, key, old in before:
        same = [i for i, (g, k, _) in enumerate(rest) if (g, k) == (place, key)]
        index = next((i for i in same if ast.dump(rest[i][2]) == ast.dump(old)), None)
        index = same[0] if index is None and same else index
        if index is None:
            return None
        pairs += [(s, None) for *_, s in rest[:index]]
        if ast.dump(rest[index][2]) != ast.dump(old):
            pairs.append((rest[index][2], old))
        rest = rest[index + 1:]
    return pairs + [(s, None) for *_, s in rest]


def _older_names(base: ast.Module) -> set[str]:
    """Every name the base text binds, uses or reads as an attribute, a class pattern's keyword
    attributes, capture and rest names, `except ... as` names and `global`/`nonlocal` names
    included (each held as a plain string, not a Name)."""
    names = {n.id for n in ast.walk(base) if isinstance(n, ast.Name)} | _bindings(base).keys()
    for node in ast.walk(base):
        match node:
            case ast.Attribute(attr=attr):
                names.add(attr)
            case ast.MatchClass(kwd_attrs=attrs) | ast.Global(names=attrs) \
                    | ast.Nonlocal(names=attrs):
                names.update(attrs)
            case ast.MatchAs(name=str() as name) | ast.MatchStar(name=str() as name) \
                    | ast.MatchMapping(rest=str() as name) | ast.ExceptHandler(name=str() as name):
                names.add(name)
    return names


def _rebinds_kept_name(stmt: ast.stmt, old: ast.stmt | None) -> bool:
    """An edit stops binding a name its base partner `old` bound, or binds it from another source,
    so the older code reaches another object through it."""
    after = _bindings(stmt)
    return old is not None and any(after.get(name) != source
                                   for name, source in _bindings(old).items())


def _binds_held_name(stmt: ast.stmt, old: ast.stmt | None, held: set[str],
                     base_sources: dict[str, set[str]]) -> bool:
    """`stmt` binds anew (not already bound by its base partner `old`) a name the base text holds,
    other than a module-path name every base binding of which is that same module; a star import
    binds any."""
    after = _bindings(stmt)
    fresh = after.keys() - (_bindings(old).keys() if old is not None else set())
    fresh = {name for name in fresh if not (after[name].startswith(PATH)
                                            and base_sources.get(name) == {after[name]})}
    return bool(fresh & held) or "*" in fresh and bool(held)


def _binds_special_name(stmt: ast.stmt, old: ast.stmt | None) -> bool:
    """`stmt` binds a name holding a double underscore other than `__all__`: a special name
    (`__len__`, `__doc__`), which Python reads without the base text naming it, or a private one
    (`__x`, `_C__x`), which Python mangles in a class body: by its own name, or, for an edited stub
    class, by a method its base partner `old` lacks (a new stub class's methods are its own)."""
    names = {stmt.name} if isinstance(stmt, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) \
        else _bindings(stmt).keys()
    if isinstance(stmt, ast.ClassDef) and old is not None:
        names |= _bindings(stmt).keys() - _bindings(old).keys()
    return any("__" in n and n != "__all__" for n in names)


def _imports_itself(stmt: ast.stmt, own: str) -> bool:
    """An import in `stmt` names the module `own` in its path or names, or is `from . import`
    (the module itself in a package's `__init__`), giving an older object of this module a fresh
    name."""
    return any(own in (node.module or "").split(".") + [a.name.split(".")[-1] for a in node.names]
               or (node.level == 1 and not node.module)
               if isinstance(node, ast.ImportFrom)
               else own in {part for a in node.names for part in a.name.split(".")}
               for node in ast.walk(stmt) if isinstance(node, ast.Import | ast.ImportFrom))


def _applies_older_code(stmt: ast.stmt, held: set[str]) -> bool:
    """A decorator, base or class keyword of `stmt` or a definition inside it names a name the base
    text holds: applying it when the module loads runs older code."""
    for inner in ast.walk(stmt):
        if isinstance(inner, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            if any(isinstance(n, ast.Name) and n.id in held
                   for w in _wraps(inner) for n in ast.walk(w)):
                return True
    return False


def _wraps(definition: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) -> list[ast.expr]:
    """The decorators, bases and class keywords applied to a definition when the module loads."""
    return [*definition.decorator_list, *getattr(definition, "bases", []),
            *(k.value for k in getattr(definition, "keywords", []))]


def _bindings(node: ast.AST) -> dict[str, str]:
    """Each name `node` binds with the source of what it holds, a later binding winning."""
    return dict(_binding_pairs(node))


def _base_sources(base: ast.Module) -> dict[str, set[str]]:
    """Every source the base text binds each name to."""
    sources = {}
    for name, source in _binding_pairs(base):
        sources.setdefault(name, set()).add(source)
    return sources


def _binding_pairs(node: ast.AST) -> list[tuple[str, str]]:
    """(name, source) of each binding of `node` or a node inside it: an import's alias (its module
    and name, a plain `import a.b` binding `a` to module `a`) and each part of its module path,
    which a package's `__init__` binds to its submodules; a function's whole definition; a class's
    decorators, bases, keywords and body other than its methods (each bound in turn); a docstring
    statement `__doc__`. `__all__` lists exports, so its value is not a source."""
    if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
        return [("__doc__", ast.dump(node.value))]
    pairs = []
    for inner in ast.walk(node):
        if isinstance(inner, ast.Import | ast.ImportFrom):
            pairs += _import_pairs(inner)
        elif isinstance(inner, ast.FunctionDef | ast.AsyncFunctionDef):
            pairs.append((inner.name, ast.dump(inner)))
        elif isinstance(inner, ast.ClassDef):
            own = [s for s in inner.body
                   if not isinstance(s, ast.FunctionDef | ast.AsyncFunctionDef)]
            pairs.append((inner.name, ast.dump(ast.Tuple(elts=[*_wraps(inner), *own]))))
        elif isinstance(inner, ast.Name) and isinstance(inner.ctx, ast.Store):
            pairs.append((inner.id, inner.id))
    return pairs


def _import_pairs(node: ast.Import | ast.ImportFrom) -> list[tuple[str, str]]:
    """An import's module-path parts, each bound to the module its prefix names; its aliases."""
    dots = "." * getattr(node, "level", 0)
    paths = [dots + node.module] if isinstance(node, ast.ImportFrom) and node.module else []
    paths += [a.name for a in node.names] if isinstance(node, ast.Import) else []
    parts = [(part, PATH + dots + ".".join(path.lstrip(".").split(".")[:i + 1]))
             for path in paths for i, part in enumerate(path.lstrip(".").split("."))]
    if isinstance(node, ast.Import):
        return parts + [(a.asname, repr((None, 0, a.name))) if a.asname
                        else (a.name.split(".")[0], PATH + a.name.split(".")[0])
                        for a in node.names]
    return parts + [(a.asname or a.name, repr((node.module, node.level, a.name)))
                    for a in node.names]


def _rest_kept(tree: ast.Module, base: ast.Module, current: dict[tuple, list],
               previous: dict[tuple, list]) -> bool:
    """The two trees are equal with every addable statement left out of both."""
    now_ids, before_ids = ({id(s) for items in layout.values() for *_, s in items}
                           for layout in (current, previous))
    return _dump_without(tree, now_ids) == _dump_without(base, before_ids)


def _layout(statements: list[ast.stmt], block: tuple) -> dict[tuple, list]:
    """Each block's addable statements as (other statements before it, `_addable_key`, statement),
    the block named by the places of the other statements holding it; an addable statement's own
    body is not searched, since it is graded whole."""
    layout, others = {}, 0
    for stmt in statements:
        if _addable(stmt):
            layout.setdefault(block, []).append((others, _addable_key(stmt), stmt))
            continue
        for field in BLOCKS:
            layout |= _layout(getattr(stmt, field, []), (*block, others, field))
        others += 1
    return layout


def _addable_key(stmt: ast.stmt) -> tuple:
    """What an edit of an addable statement keeps: its kind and the name or module it binds."""
    if isinstance(stmt, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
        return "def", stmt.name
    if isinstance(stmt, ast.Import):
        return "import", stmt.names[0].name
    if isinstance(stmt, ast.ImportFrom):
        return "from", stmt.level, stmt.module
    return (type(stmt).__name__,)


def _addable(stmt: ast.stmt) -> bool:
    """A statement of an addable form that binds and never computes."""
    return _addable_form(stmt) and not _computes(stmt)


def _computes(stmt: ast.stmt) -> bool:
    """A call, lambda or walrus outside a stub function's own body. An attribute, subscript or
    operator reading an older object also runs its code at load; that is the older code's own
    helper, beyond this check (schema "Scope")."""
    pending = [stmt]
    while pending:
        node = pending.pop()
        if isinstance(node, ast.Call | ast.Lambda | ast.NamedExpr):
            return True
        pending += [child for field, child in _children(node)
                    if not (field == "body" and isinstance(node, ast.FunctionDef
                                                           | ast.AsyncFunctionDef))]
    return False


def _children(node: ast.AST) -> list[tuple[str, ast.AST]]:
    return [(field, child) for field, value in ast.iter_fields(node)
            for child in (value if isinstance(value, list) else [value])
            if isinstance(child, ast.AST)]


def _addable_form(stmt: ast.stmt) -> bool:
    """A statement a run may add to an existing production module: an import, a docstring, an
    `__all__` assignment, an `if TYPE_CHECKING:` block of imports, or a stub function or class
    (testing-forces' stub rule)."""
    if isinstance(stmt, ast.FunctionDef | ast.AsyncFunctionDef):
        return _is_stub_body(stmt)
    if isinstance(stmt, ast.ClassDef):
        return _is_stub_class(stmt)
    if isinstance(stmt, ast.If):
        return ast.unparse(stmt.test) in TYPE_CHECKING and not stmt.orelse \
            and all(isinstance(s, ast.Import | ast.ImportFrom) for s in stmt.body)
    if isinstance(stmt, ast.Assign | ast.AugAssign):
        return _is_export_list(stmt)
    return isinstance(stmt, ast.Import | ast.ImportFrom) or isinstance(stmt, ast.Expr) \
        and isinstance(stmt.value, ast.Constant) and isinstance(stmt.value.value, str)


def _is_export_list(stmt: ast.Assign | ast.AugAssign) -> bool:
    """`__all__ =` or `__all__ +=` a list or tuple of strings, which holds no object."""
    targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
    return all(isinstance(t, ast.Name) and t.id == "__all__" for t in targets) \
        and isinstance(stmt.value, ast.List | ast.Tuple) \
        and all(isinstance(e, ast.Constant) and isinstance(e.value, str) for e in stmt.value.elts)


def _dump_without(tree: ast.Module, removed: set[int]) -> str:
    """`ast.dump` of the tree with the `removed` statements left out of every block; the tree is
    restored before returning."""
    blocks = [(node, field, getattr(node, field)) for node in ast.walk(tree) for field in BLOCKS
              if isinstance(getattr(node, field, None), list)]
    try:
        for node, field, statements in blocks:
            setattr(node, field, [s for s in statements if id(s) not in removed])
        return ast.dump(tree)
    finally:
        for node, field, statements in blocks:
            setattr(node, field, statements)
