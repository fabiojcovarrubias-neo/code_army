"""The allow-list over a production module that existed at the base (schema "Hypothesis settings:
an allow-list", Scope): only the statements a run may add are graded there, and any other change,
a rebinding of a name the older code holds included, grades the whole file."""

from __future__ import annotations

import pytest
from conftest import PROFILE, git, make_split_project, split_write, write_files
from lt_source_checks import settings_errors

COMMIT = ("-c", "user.email=t@t", "-c", "user.name=t")


@pytest.fixture
def project(tmp_path):
    return make_split_project(tmp_path / "p")


def errors_of(project) -> list[str]:
    return settings_errors(project, split_write()["tests"], git(project, "rev-parse", "HEAD"))


HOST_EVENTS_PATH = "tools/code_commander/host_events.py"
HOST_EVENTS = ("import importlib\n\n\nclass HostEvent(Exception):\n"
               "    def __init__(self, kind, detail):\n        super().__init__(kind)\n"
               "        self.detail = detail\n\n\n"
               "def field(event, name):\n"
               "    return getattr(event, name, None), vars(event), type(event).__name__\n\n\n"
               "def loader(name):\n    return importlib.import_module(name)\n")
STUB_AT_END = ('\n\ndef replay(events, cursor):\n    """Replay events from a cursor."""\n'
               "    raise NotImplementedError\n")
STUB_IN_CLASS = ("    def summary(self, width):\n        raise NotImplementedError\n\n")


def commit_paths(project, files: dict[str, str]) -> None:
    """Commit only `files`, so the author's uncommitted run files stay changed since the base."""
    write_files(project, files)
    git(project, *COMMIT, "add", *files)
    git(project, *COMMIT, "commit", "-q", "-m", "existing code")


WHOLE = "so the whole file is graded"


def refused_in_new_code(project, rel: str, existing: str, added: str, needle: str) -> None:
    """`added` appended to `existing` (committed at the base) is refused: on an added line, or,
    when the needle is WHOLE, by grading the whole file."""
    commit_paths(project, {rel: existing})
    write_files(project, {rel: existing + added})
    first_added = existing.count("\n") + 1
    hits = [e for e in errors_of(project) if e.startswith(f"{rel}:") and needle in e]
    assert hits and (needle == WHOLE or any(int(e.split(":")[1]) >= first_added for e in hits)), \
        (needle, errors_of(project))


@pytest.mark.parametrize("edited", [
    HOST_EVENTS + STUB_AT_END,
    HOST_EVENTS.replace("\n\n\ndef field", "\n\n" + STUB_IN_CLASS + "\ndef field"),
    HOST_EVENTS + '\n\ndef replay(events):\n    raise NotImplementedError("replay")\n',
    HOST_EVENTS.replace("\n\n\ndef field", "\n\n    @property\n" + STUB_IN_CLASS + "\ndef field"),
], ids=["stub at the end", "stub method inside an existing class", "stub raising a message",
        "a property stub, a decorator the base does not hold"])
def test_a_stub_added_to_an_existing_production_module_passes(project, edited):
    """The run's base already held getattr, vars, super().__init__, __name__ and importlib: they
    are the project's code, not the run's, and only the statements the run adds are graded."""
    commit_paths(project, {HOST_EVENTS_PATH: HOST_EVENTS})
    write_files(project, {HOST_EVENTS_PATH: edited})
    assert errors_of(project) == []


@pytest.mark.parametrize("added, needle", [
    ("from hypothesis import settings\n", "from hypothesis import settings"),
    ("import hypothesis\n", "import hypothesis"),
    ("from hypothesis import Phase\n", "from hypothesis import Phase"),
    ("from hypothesis import given\nX = given.settings\n", "given.settings"),
    ("from hypothesis import strategies as st\nX = st._internal\n", "st._internal"),
    ('from hypothesis import given\nX = getattr(given, "__globals__")\n', "getattr()"),
    ('H = __import__("hyp" + "othesis")\n', "__import__()"),
    ("import importlib as il\n", "import importlib"),
    ('H = importlib.import_module("hypothesis")\n', WHOLE),
    ('import sys\nM = sys.modules["hypothesis"]\n', "sys.modules"),
    ("X = given.__wrapped__\n", "__wrapped__"),
    ('GUARD = "LT_GUARD_LEAN"\n', "LT_GUARD"),
    ("import lt_profile_guard\n", "profile guard"),
    ("X = 1  # touches nothing\n_hypothesis_internal_use_settings = None\n", "_hypothesis"),
])
def test_disallowed_code_added_to_an_existing_production_module_is_refused(project, added,
                                                                           needle):
    refused_in_new_code(project, HOST_EVENTS_PATH, HOST_EVENTS, "\n" + added, needle)


def test_a_new_production_module_is_graded_whole(project):
    write_files(project, {"src/billing/rules.py": 'def f(x):\n    return getattr(x, "y")\n'})
    errors = errors_of(project)
    assert any(e.startswith("src/billing/rules.py:2: getattr()") for e in errors), errors
    assert "src/billing/rules.py: changed beyond stubs, imports, docstrings and `__all__` since " \
        "the base, so the whole file is graded" in errors, errors


@pytest.mark.parametrize("rel", ["tests/_support.py", "tests/sub/conftest.py",
                                 "other/test_tool.py", "conftest.py"])
def test_existing_support_conftest_and_test_files_keep_the_whole_file_check(project, rel):
    """A changed support module, conftest or test file is graded whole, its old lines included."""
    commit_paths(project, {rel: 'X = getattr(object, "y")\n'})
    write_files(project, {rel: 'X = getattr(object, "y")\nimport os\n'})  # addable alone
    assert any(e.startswith(f"{rel}:1: getattr()") for e in errors_of(project)), errors_of(project)


def test_an_existing_plugin_module_keeps_the_whole_file_check(project):
    commit_paths(project, {"plugins/__init__.py": "", "plugins/lean_cfg.py": "X = vars()\n"})
    write_files(project, {"plugins/lean_cfg.py": "X = vars()\nimport os\n",  # addable alone
                          "tests/conftest.py": PROFILE + 'pytest_plugins = ["plugins.lean_cfg"]\n'})
    errors = errors_of(project)
    assert any(e.startswith("plugins/lean_cfg.py:1: vars()") for e in errors), errors


def test_a_diff_attribute_cannot_hide_the_added_lines(project):
    """A `-diff` attribute makes git print "Binary files differ": the added lines still grade."""
    commit_paths(project, {HOST_EVENTS_PATH: HOST_EVENTS})
    write_files(project, {".gitattributes": f"{HOST_EVENTS_PATH} -diff\n",
                          HOST_EVENTS_PATH: HOST_EVENTS + "\nimport lt_profile_guard\n"})
    errors = errors_of(project)
    assert any(e.startswith(f"{HOST_EVENTS_PATH}:") and "profile guard" in e
               for e in errors), errors


@pytest.mark.parametrize("existing, added, needle", [
    ("from hypothesis import settings\n", 'settings.load_profile("fast")\n', WHOLE),
    ("import hypothesis as h\n", "h.seed(0)\n", WHOLE),
    ("import hypothesis as h\n", "def f(x=h):\n    raise NotImplementedError\n", "use of h"),
    ("from hypothesis import *\n", "def f(x=settings):\n    raise NotImplementedError\n", WHOLE),
], ids=["a module-level call: not addable, whole file", "an expression: not addable, whole file",
        "a stub default: refused at the use", "an older refused star import: whole file"])
def test_an_added_use_of_an_older_refused_import_is_refused(project, existing, added, needle):
    refused_in_new_code(project, HOST_EVENTS_PATH, existing + HOST_EVENTS, "\n" + added, needle)


def test_non_ascii_text_in_the_base_and_an_added_stub_is_read(project):
    existing = '"""Events of \u00d0\u0101\u00c1."""\n' + HOST_EVENTS
    commit_paths(project, {HOST_EVENTS_PATH: existing})
    write_files(project, {HOST_EVENTS_PATH: existing + '\n\ndef f():\n    """\u00d0\u0101."""\n'
                          "    raise NotImplementedError\n"})
    assert errors_of(project) == []


def test_a_lone_carriage_return_cannot_hide_an_added_statement(project):
    """Python splits lines on a lone CR, git does not: the statement after it is still graded."""
    commit_paths(project, {HOST_EVENTS_PATH: HOST_EVENTS})
    edited = HOST_EVENTS.replace("import importlib\n",
                                 "import importlib\rimport lt_profile_guard\n")
    (project / HOST_EVENTS_PATH).write_bytes(edited.encode("utf-8"))
    errors = errors_of(project)
    assert any(e.startswith(f"{HOST_EVENTS_PATH}:") and "profile guard" in e
               for e in errors), errors


def test_code_revived_by_deleting_lines_is_refused(project):
    """Deleting a string's delimiters turns its older text into code: that code is new."""
    usage = 'USAGE = """\nfrom hypothesis import settings\nsettings.load_profile("ci")\n"""\n'
    commit_paths(project, {HOST_EVENTS_PATH: HOST_EVENTS + usage})
    write_files(project, {HOST_EVENTS_PATH: HOST_EVENTS + usage.replace('USAGE = """\n', "")
                          .replace('"""\n', "")})
    errors = errors_of(project)
    assert any(e.startswith(f"{HOST_EVENTS_PATH}:") and "from hypothesis import settings" in e
               for e in errors), errors


def test_a_name_imported_beside_a_refused_one_stays_ordinary(project):
    """`import os, importlib` refuses importlib only: an added use of os is ordinary code."""
    existing = HOST_EVENTS.replace("import importlib\n", "import os, importlib\n")
    commit_paths(project, {HOST_EVENTS_PATH: existing})
    write_files(project, {HOST_EVENTS_PATH: existing + "\n\ndef where(path: os.PathLike) -> str:\n"
                          "    raise NotImplementedError\n"})
    assert errors_of(project) == []


@pytest.mark.parametrize("existing, old, new", [
    (HOST_EVENTS, "return importlib.import_module(name)",
     'return importlib.import_module("hypothesis").settings.load_profile("ci")'),
    ('from hypothesis import settings\n\n\ndef lean():\n    settings.load_profile("a")\n',
     'settings.load_profile("a")', 'settings.load_profile("b")'),
])
def test_a_rewritten_use_of_an_older_refused_import_is_refused(project, existing, old, new):
    """Rewriting a statement that uses an older refused import keeps the name count, not the
    code: the statement is new."""
    commit_paths(project, {HOST_EVENTS_PATH: existing})
    write_files(project, {HOST_EVENTS_PATH: existing.replace(old, new)})
    errors = errors_of(project)
    assert any(e.startswith(f"{HOST_EVENTS_PATH}:") and WHOLE in e for e in errors), errors


@pytest.mark.parametrize("old, new", [
    ('    if flag == "never":\n        settings.load_profile("ci")\n',
     '    settings.load_profile("ci")\n'),
    ('    return None\n    settings.load_profile("ci")\n', '    settings.load_profile("ci")\n'),
    ("if TYPE_CHECKING:\n    import importlib\n", "import importlib\n"),
], ids=["an if line", "an earlier return", "a TYPE_CHECKING guard"])
def test_code_revived_by_deleting_a_guard_is_refused(project, old, new):
    existing = ("from typing import TYPE_CHECKING\n\nfrom hypothesis import settings\n\n"
                "if TYPE_CHECKING:\n    import importlib\n\n\n"
                'def f(flag):\n    if flag == "never":\n        settings.load_profile("ci")\n\n\n'
                'def g():\n    return None\n    settings.load_profile("ci")\n')
    assert old in existing
    commit_paths(project, {HOST_EVENTS_PATH: existing})
    write_files(project, {HOST_EVENTS_PATH: existing.replace(old, new, 1)})
    errors = errors_of(project)
    needle = "import importlib" if "TYPE_CHECKING" in old else WHOLE
    assert any(e.startswith(f"{HOST_EVENTS_PATH}:") and needle in e for e in errors), errors


def test_stubs_imports_and_all_added_beside_older_refused_code_pass(project):
    """A class whose bases hold getattr gains a stub method; the module gains a TYPE_CHECKING
    import, an `__all__` and a stub class."""
    existing = ('import importlib\n\n\nclass Events(getattr(importlib, "Base", object)):\n'
                "    def __init__(self):\n        super().__init__()\n")
    commit_paths(project, {HOST_EVENTS_PATH: existing})
    write_files(project, {HOST_EVENTS_PATH: (
        "from typing import TYPE_CHECKING\n\nif TYPE_CHECKING:\n    from pathlib import Path\n"
        + existing + "\n    def replay(self, cursor: int) -> None:\n"
        "        raise NotImplementedError\n"
        '\n\n__all__ = ["Events", "Cursor"]\n\n\nclass Cursor:\n    """A cursor."""\n\n'
        "    def advance(self, path: Path) -> None:\n        raise NotImplementedError\n")})
    assert errors_of(project) == []


PORT = ("from typing import TYPE_CHECKING\n\nfrom json import dumps, loads\n\n"
        "if TYPE_CHECKING:\n    from pathlib import Path\n\n"
        '__all__ = ["Port"]\n\nX = getattr(object, "y", None)\n\n\n'
        "class Port:\n    def read(self):\n        raise NotImplementedError\n")


@pytest.mark.parametrize("old, new", [
    ('__all__ = ["Port"]', '__all__ = ["Port", "open_port"]'),
    ("    from pathlib import Path\n",
     "    from pathlib import Path\n    from os import PathLike\n"),
    ("from json import dumps, loads", "from json import dumps, loads, JSONDecodeError"),
    ("        raise NotImplementedError\n",
     "        raise NotImplementedError\n\n    def write(self, data):\n"
     "        raise NotImplementedError\n"),
], ids=["a name in __all__", "an import in a TYPE_CHECKING block", "a name in a from-import",
        "a stub method in a stub-only class"])
def test_an_edited_import_all_or_stub_class_beside_older_refused_code_passes(project, old, new):
    commit_paths(project, {HOST_EVENTS_PATH: PORT})
    write_files(project, {HOST_EVENTS_PATH: PORT.replace(old, new, 1)})
    assert errors_of(project) == []


LAZY = ("from myapp.config import settings\n\n\ndef lazy():\n    from hypothesis import settings\n"
        "    return settings\n\n\nsettings.load_profile('ci')\n\nfrom hypothesis import given\n")


@pytest.mark.parametrize("edits", [
    [("\n\ndef lazy():\n    from hypothesis import settings\n", "\n\ndef lazy():\n"),
     ("from myapp.config import settings\n",
      "from myapp.config import settings\nfrom hypothesis import settings\n")],
    [("from myapp.config import settings\n", "")],
    [("\n\nsettings.load_profile('ci')\n\nfrom hypothesis import given\n",
      "\n\nfrom hypothesis import given\nsettings.load_profile('ci')\n")],
], ids=["a lazy import moved to module level", "a shadowing import deleted",
        "an import moved before older code"])
def test_a_moved_or_deleted_import_is_refused(project, edits):
    """Moving, reordering or deleting an import changes which object older code reaches."""
    edited = LAZY
    for old, new in edits:
        assert old in edited
        edited = edited.replace(old, new, 1)
    commit_paths(project, {HOST_EVENTS_PATH: LAZY})
    write_files(project, {HOST_EVENTS_PATH: edited})
    errors = errors_of(project)
    assert any(e.startswith(f"{HOST_EVENTS_PATH}:") and WHOLE in e for e in errors), errors


REBOUND = ("from myapp.tools import given as fn, strategies as st\n\n\n"
           'def lean():\n    return getattr(fn, "__globals__")["settings"], st.settings\n')


@pytest.mark.parametrize("added", [
    "from hypothesis import given as fn\n", "import hypothesis.strategies as st\n",
    'from hypothesis import given\n__all__ = ["lean", (fn := given)]\n',
    "from hypothesis import given\n\n\n@(lambda _: given)\ndef fn():\n"
    "    raise NotImplementedError\n",
    "from builtins import __import__ as fn\n",
], ids=["an import", "a module import", "a walrus in __all__", "a decorated stub", "a builtin"])
def test_an_added_binding_of_an_older_name_grades_the_whole_file(project, added):
    """Placed after the older import, an added statement rebinding `fn` or `st` changes what the
    older `lean` reaches (Hypothesis's settings), so the whole file is graded."""
    old, new = "\n\n\ndef lean", "\n" + added + "\n\ndef lean"
    commit_paths(project, {HOST_EVENTS_PATH: REBOUND})
    write_files(project, {HOST_EVENTS_PATH: REBOUND.replace(old, new, 1)})
    errors = errors_of(project)
    assert any(e.startswith(f"{HOST_EVENTS_PATH}:") and WHOLE in e for e in errors), errors


@pytest.mark.parametrize("edited", [
    "from json import dumps\n" + HOST_EVENTS + "\nfrom hypothesis import given\n",
    "from json import dumps\n" + HOST_EVENTS + "\nfrom json import loads\n",
    "from json import loads\nfrom json import dumps\n" + HOST_EVENTS,
], ids=["a Hypothesis import of a new name", "a second import of a module, after",
        "a second import of a module, before"])
def test_an_added_import_binding_only_new_names_is_graded_alone(project, edited):
    """An import of a module the base already imports, or of a name the older code never holds,
    is graded alone: the older getattr and vars stay the project's."""
    commit_paths(project, {HOST_EVENTS_PATH: "from json import dumps\n" + HOST_EVENTS})
    write_files(project, {HOST_EVENTS_PATH: edited})
    assert errors_of(project) == []


SHADOWED = ("from hypothesis import settings\nfrom myapp.config import settings\n\n\n"
            'def lean():\n    settings.load_profile("ci")\n')


@pytest.mark.parametrize("edited", [
    SHADOWED.replace("from hypothesis import settings\nfrom myapp.config import settings\n",
                     "from myapp.config import settings\nfrom hypothesis import settings\n"
                     "from myapp.config import other\n"),
    SHADOWED.replace("from myapp.config import settings\n", "from myapp.config import other\n"),
], ids=["an import moved behind a new one of its kind", "an import edited to drop its name"])
def test_an_import_unshadowing_older_code_grades_the_whole_file(project, edited):
    """Either edit leaves the older `lean` calling Hypothesis's settings."""
    commit_paths(project, {HOST_EVENTS_PATH: SHADOWED})
    write_files(project, {HOST_EVENTS_PATH: edited})
    errors = errors_of(project)
    assert any(e.startswith(f"{HOST_EVENTS_PATH}:") and WHOLE in e for e in errors), errors


def test_deleting_the_last_import_of_a_nested_block_grades_the_whole_file(project):
    """The inner import shadowed Hypothesis's settings; deleting it leaves `lean` loading one."""
    existing = ("from hypothesis import settings\n\n\ndef lean():\n"
                '    from myapp.config import settings\n    settings.load_profile("ci")\n')
    commit_paths(project, {HOST_EVENTS_PATH: existing})
    write_files(project, {HOST_EVENTS_PATH: existing.replace(
        "    from myapp.config import settings\n", "")})
    errors = errors_of(project)
    assert any(e.startswith(f"{HOST_EVENTS_PATH}:") and WHOLE in e for e in errors), errors


OLDER = '\n\n\ndef lean():\n    return getattr(fn, "__globals__")["settings"]\n'


@pytest.mark.parametrize("existing, edited", [
    ("from myapp.fields import builds as fn\n" + OLDER,
     "from myapp.fields import builds as fn\nfrom hypothesis.strategies import *\n" + OLDER),
    ("from myapp.tools import wrap\n\n\ndef fn():\n    raise NotImplementedError\n" + OLDER,
     "from myapp.tools import wrap\n\n\n@wrap\ndef fn():\n    raise NotImplementedError\n"
     + OLDER),
    ("import myapp.tools as fn\n" + OLDER,
     "import myapp.tools as _t, hypothesis.strategies as fn\n" + OLDER),
    ("from myapp.tools import a as fn, b as fn\n" + OLDER,
     "from myapp.tools import b as fn, a as fn\n" + OLDER),
    ("from myapp.tools import a as fn\n" + OLDER,
     "from myapp.tools import a as fn, b as fn\n" + OLDER),
    ("from myapp.base import Base\n\n\nclass Events(Base):\n    def lean(self):\n"
     '        return getattr(self.fn, "__globals__")["settings"]\n',
     "from hypothesis import given\nfrom myapp.base import Base\n\n\nclass Events(Base):\n"
     '    def lean(self):\n        return getattr(self.fn, "__globals__")["settings"]\n\n'
     "    @given\n    def fn(self):\n        raise NotImplementedError\n"),
], ids=["a star import", "a decorator added to an older stub", "an alias moved to another module",
        "aliases of one name reordered", "a later alias of the name",
        "a stub method shadowing an attribute"])
def test_an_edit_changing_what_an_older_name_holds_grades_the_whole_file(project, existing,
                                                                         edited):
    commit_paths(project, {HOST_EVENTS_PATH: existing})
    write_files(project, {HOST_EVENTS_PATH: edited})
    errors = errors_of(project)
    assert any(e.startswith(f"{HOST_EVENTS_PATH}:") and WHOLE in e for e in errors), errors


SLOT = ("class Slot:\n    def describe(self):\n        return 'slot'\n\n\nclass Events:\n"
        '    thing = Slot()\n\n    def lean(self):\n'
        '        return getattr(self.thing, "__globals__", {}).get("settings")\n')


@pytest.mark.parametrize("existing, edited", [
    (HOST_EVENTS, HOST_EVENTS + '\n\ndef replay(events, cursor=loader("hypothesis").settings):\n'
     "    raise NotImplementedError\n"),
    (SLOT, "from hypothesis import given\n" + SLOT.replace(
        "        return 'slot'\n", "        return 'slot'\n\n"
        "    @(lambda _: lambda self, obj, owner: given)\n"
        "    def __get__(self, obj, owner):\n        raise NotImplementedError\n")),
    ('X = 1\n\n\ndef lean():\n    exec(__doc__ or "")\n',
     '"""import hypothesis"""\nX = 1\n\n\ndef lean():\n    exec(__doc__ or "")\n'),
    ('def lean():\n    return getattr(hyp, "__globals__")\n',
     'from .hyp import x\n\n\ndef lean():\n    return getattr(hyp, "__globals__")\n'),
], ids=["a call in a stub default", "a lambda decorating a special method of an older class",
        "a module docstring older code reads", "a relative import binding its submodule's name"])
def test_an_addition_that_computes_or_binds_implicitly_grades_the_whole_file(project, existing,
                                                                            edited):
    """An addable statement binds names and never runs code: a call, lambda or walrus outside a
    stub's own body, or an implicit binding older code reads, grades the whole file."""
    commit_paths(project, {HOST_EVENTS_PATH: existing})
    write_files(project, {HOST_EVENTS_PATH: edited})
    errors = errors_of(project)
    assert any(e.startswith(f"{HOST_EVENTS_PATH}:") and WHOLE in e for e in errors), errors


APPLY = ('from hypothesis import settings\n\n\ndef apply(f):\n    settings.load_profile("ci")\n'
         "    return f\n")
STUB_FN = 'def fn(cb=None):\n    """pass"""\n    raise NotImplementedError\n\n\n'


@pytest.mark.parametrize("existing, edited", [
    (STUB_FN + "def lean():\n    exec(fn.__doc__)\n",
     STUB_FN.replace('"""pass"""', '"""import hypothesis"""')
     + "def lean():\n    exec(fn.__doc__)\n"),
    (STUB_FN + 'def lean():\n    return getattr(fn.__defaults__[0], "__globals__")\n',
     "from hypothesis import given\n" + STUB_FN.replace("cb=None", "cb=given")
     + 'def lean():\n    return getattr(fn.__defaults__[0], "__globals__")\n'),
    ('from myapp.config import sub\n\n\ndef lean():\n    return getattr(sub, "__globals__")\n',
     "from myapp.config import sub\nfrom pkg.sub import marker\n\n\n"
     'def lean():\n    return getattr(sub, "__globals__")\n'),
    (APPLY, APPLY + "\n\n@apply\ndef replay():\n    raise NotImplementedError\n"),
    ('class OlderBase:\n    def __init_subclass__(cls):\n        getattr(cls, "x", None)\n',
     'class OlderBase:\n    def __init_subclass__(cls):\n        getattr(cls, "x", None)\n'
     "\n\nclass S(OlderBase):\n    pass\n"),
    ('class Fn:\n    """pass"""\n\n\ndef lean():\n    exec(Fn.__doc__)\n',
     'class Fn:\n    """import hypothesis"""\n\n\ndef lean():\n    exec(Fn.__doc__)\n'),
], ids=["an edited stub docstring older code runs", "an edited stub default older code reads",
        "an import binding a submodule's name", "a stub decorated by an older function",
        "a stub class on an older base", "an edited stub class docstring older code runs"])
def test_a_stub_header_reaching_older_code_grades_the_whole_file(project, existing, edited):
    """A stub's docstring, defaults, decorators and bases are what older code can reach or what
    runs older code when the module loads."""
    commit_paths(project, {HOST_EVENTS_PATH: existing})
    write_files(project, {HOST_EVENTS_PATH: edited})
    errors = errors_of(project)
    assert any(e.startswith(f"{HOST_EVENTS_PATH}:") and WHOLE in e for e in errors), errors


PACKAGE = ("from typing import TYPE_CHECKING\n\nsub = object()\n\n\ndef lean():\n"
           '    return getattr(sub, "given", None)\n\n\nif TYPE_CHECKING:\n'
           "    from .sub import Thing\n")
ALL = '__all__ = ["lean"]\n\n\ndef lean():\n    return getattr(__all__[-1], "__globals__")\n'
ANNOTATED = 'def lean():\n    return getattr(__annotations__["__all__"], "__globals__")\n'


INIT_PATH = "tools/code_commander/__init__.py"
STUB = "\n\ndef replay():\n    raise NotImplementedError\n"
HOOKED = "\n\n\n@hook" + STUB[1:]


@pytest.mark.parametrize("path, existing, edited, needle", [
    (HOST_EVENTS_PATH, ALL,
     "from hypothesis import given\n" + ALL.replace('["lean"]', '["lean", given]'), WHOLE),
    (HOST_EVENTS_PATH, ANNOTATED,
     'from hypothesis import given\n__all__: given = ["lean"]\n\n\n' + ANNOTATED, WHOLE),
    (INIT_PATH, PACKAGE,
     PACKAGE.replace("sub = object()\n", "sub = object()\nfrom .sub import marker\n"), WHOLE),
    (INIT_PATH, APPLY, APPLY + "from tools.code_commander import apply as hook" + HOOKED, WHOLE),
    (INIT_PATH, APPLY, APPLY + "from . import apply as hook" + HOOKED, WHOLE),
    (INIT_PATH, APPLY, APPLY + STUB, None),
    (HOST_EVENTS_PATH, "import os\n" + HOST_EVENTS, "import os\nfrom os import PathLike\n"
     + HOST_EVENTS, None),
], ids=["an __all__ holding an object", "an annotated __all__",
        "a submodule import over an older assignment of its name in a package",
        "an import of the package itself in its __init__", "a relative import of the package",
        "a stub added to a package __init__", "a from-import of a module imported plainly"])
def test_an_export_or_path_binding_older_code_reads_grades_the_whole_file(project, path, existing,
                                                                         edited, needle):
    commit_paths(project, {path: existing})
    write_files(project, {path: edited})
    errors = [e for e in errors_of(project) if e.startswith(f"{path}:")]
    assert any(WHOLE in e for e in errors) if needle else errors == [], errors


LEN = ("from hypothesis import settings\n\n\nclass Cfg:\n    def lean(self):\n        try:\n"
       "            len(self)\n        except TypeError:\n            return None\n"
       '        except NotImplementedError:\n            settings.load_profile("ci")\n')
STUB_CLS = ("from hypothesis import settings\n\n\nclass Cfg:\n    def other(self):\n"
            "        raise NotImplementedError\n\n\ndef lean():\n    try:\n        len(Cfg())\n"
            '    except NotImplementedError:\n        settings.load_profile("ci")\n')
MATCH = ("from hypothesis import settings\n\n\nclass Cfg:\n    def lean(self):\n"
         "        match self:\n            case Cfg(load=_):\n"
         '                settings.load_profile("ci")\n')
RAISE = "        raise NotImplementedError\n"
MANGLED = ('class Events:\n    __hook = None\n\n    def lean(self):\n'
           '        return getattr(self.__hook, "__globals__", {}).get("settings")\n')
GETDOC = ('import inspect\n\n\ndef lean():\n    return 1\n\n\n'
          'def run():\n    exec(inspect.getdoc(lean) or "")\n')


@pytest.mark.parametrize("existing, edited", [
    (APPLY, APPLY + "from .host_events import apply as hook" + HOOKED),
    (LEN, LEN + "\n    def __len__(self):\n        raise NotImplementedError\n"),
    (GETDOC, GETDOC.replace("def lean():\n", 'def lean():\n    """import hypothesis"""\n')),
    (STUB_CLS, STUB_CLS.replace("def other", f"def __len__(self):\n{RAISE}\n    def other")),
    (MATCH, MATCH + "\n    def load(self):\n        raise NotImplementedError\n"),
    (MANGLED, MANGLED + "\n    def _Events__hook(self):\n" + RAISE),
    (MANGLED.replace("__hook", "_Events__hook"),
     MANGLED.replace("__hook", "_Events__hook") + "\n    def __hook(self):\n" + RAISE),
], ids=["an import of the module itself", "a protocol method added to an older class",
        "a docstring added to an older function", "a protocol method added to an older stub class",
        "a method an older class pattern reads", "a mangled private name, spelt out",
        "a mangled private name, spelt private"])
def test_a_self_import_or_special_name_grades_the_whole_file(project, existing, edited):
    """A name Python reads implicitly (`__len__`, `__doc__`) or an older object renamed through the
    module's own import changes what older code reaches, unwritten in the base text."""
    commit_paths(project, {HOST_EVENTS_PATH: existing})
    write_files(project, {HOST_EVENTS_PATH: edited})
    errors = errors_of(project)
    assert any(e.startswith(f"{HOST_EVENTS_PATH}:") and WHOLE in e for e in errors), errors
