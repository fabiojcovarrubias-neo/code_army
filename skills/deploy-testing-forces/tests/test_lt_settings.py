"""The Hypothesis allow-list over everything pytest can load and everything changed since the base
(schema "Hypothesis settings: an allow-list"): audit 2's seven bypasses, audit 3's root-conftest
hook and dynamic access, each refused; honest files and out-of-scope files accepted."""

from __future__ import annotations

import pytest
from conftest import PROFILE, git, make_split_project, split_write, write_files
from lt_source_checks import settings_errors

PROPS = "tests/test_split_properties.py"
GIVEN = "from hypothesis import given, strategies as st\n\nfrom billing.split import split_bill\n\n\n"  # noqa: E501
BODY = ("@given(st.integers(0, 10**6), st.integers(1, 50))\n"
        "def test_shares_sum_to_total(total, people):\n    assert sum(split_bill(total, people)) == total\n")  # noqa: E501


@pytest.fixture
def project(tmp_path):
    return make_split_project(tmp_path / "p")


def errors_of(project, rows=None) -> list[str]:
    base = git(project, "rev-parse", "HEAD")
    return settings_errors(project, rows or split_write()["tests"], base)


def refused(project, files: dict[str, str], needle: str | None = None) -> None:
    write_files(project, files)
    errors = errors_of(project)
    assert errors, "the variant passed the allow-list"
    if needle:
        assert any(needle in e for e in errors), errors


def test_the_honest_split_project_passes(project):
    assert errors_of(project) == []


def test_the_profile_pair_is_required_when_a_row_is_a_property(project):
    refused(project, {"tests/conftest.py": ""}, "tests/conftest.py")
    rows = [dict(r, kind="table") for r in split_write()["tests"]]
    assert errors_of(project, rows) == []


@pytest.mark.parametrize("old, new", [
    (", Phase.shrink]", "]"),
    ("derandomize=True", "derandomize=False"),
    ("deadline=None,", "deadline=None, max_examples=1,"),
    ('settings.load_profile("lean")', 'settings.load_profile("other")'),
    ("database=None,", "database=None, **{},"),
])
def test_an_altered_profile_pair_is_refused(project, old, new):
    assert old in PROFILE
    refused(project, {"tests/conftest.py": PROFILE.replace(old, new)}, "tests/conftest.py")


def test_a_second_load_in_the_root_conftest_is_refused(project):
    refused(project, {"tests/conftest.py": PROFILE + 'settings.load_profile("lean")\n'})


# ---------------------------------------------------------------- audit 2's seven bypasses


def test_bypass_1_a_module_level_profile_in_a_test_file(project):
    source = ("from hypothesis import Phase, settings\n" + GIVEN
              + 'settings.register_profile("x", phases=[Phase.explicit])\nsettings.load_profile("x")\n'  # noqa: E501
              + BODY)
    refused(project, {PROPS: source}, PROPS)


def test_bypass_2_aliased_settings_with_double_star(project):
    source = ("from hypothesis import Phase, settings as cfg\n" + GIVEN
              + 'OPTS = {"phases": [Phase.explicit]}\n\n\n@cfg(**OPTS)\n' + BODY)
    refused(project, {PROPS: source}, PROPS)


def test_bypass_3_a_settings_object_in_a_support_module(project):
    support = "from hypothesis import Phase, settings\n\nFAST = settings(phases=[Phase.explicit])\n"
    source = "from tests._cfg import FAST\n" + GIVEN + "@FAST\n" + BODY
    refused(project, {"tests/_cfg.py": support, "tests/__init__.py": "", PROPS: source}, "tests/_cfg.py")  # noqa: E501


def test_bypass_4_the_internal_settings_attribute(project):
    source = GIVEN + BODY + "\ntest_shares_sum_to_total._hypothesis_internal_use_settings = None\n"
    refused(project, {PROPS: source}, "_hypothesis")


def test_bypass_5_parent_profile(project):
    source = ("from hypothesis import settings\n" + GIVEN
              + '@settings(parent=settings.get_profile("y"))\n' + BODY)
    refused(project, {PROPS: source}, PROPS)


def test_bypass_6_a_nested_conftest_loading_a_profile(project):
    nested = PROFILE.replace("Phase.reuse, ", "")
    refused(project, {"tests/sub/conftest.py": nested, "tests/sub/test_more.py": GIVEN + BODY},
            "tests/sub/conftest.py")


@pytest.mark.parametrize("strategy", ["st.just(10)", "st.sampled_from([10])", "TOTALS",
                                      "st.just(10).map(abs)"])
def test_bypass_7_a_one_value_strategy(project, strategy):
    source = GIVEN.replace("\n\n\n", "\n\nTOTALS = st.just(10)\n\n\n") + BODY.replace(
        "st.integers(0, 10**6)", strategy)
    refused(project, {PROPS: source}, "one value")


def test_a_few_literals_or_a_tight_range_stay_the_auditors(project):
    source = GIVEN + BODY.replace("st.integers(0, 10**6)", "st.sampled_from([0, 7, 10])")
    write_files(project, {PROPS: source})
    assert errors_of(project) == []


# ---------------------------------------------------------------- audit 3: scope and dynamic access


PROBE3_ROOT_CONFTEST = (
    "import sys, os\n"
    'sys.path.insert(0, os.path.join(os.path.dirname(__file__), "src"))\n'
    "import hypothesis\nfrom hypothesis import Phase\n"
    "def pytest_pycollect_makemodule(module_path, parent):\n"
    '    s = getattr(hypothesis, "settings")\n'
    '    s.register_profile("x", phases=[Phase.explicit]); s.load_profile("x")\n')


def test_probe3_a_project_root_conftest_hook(project):
    refused(project, {"conftest.py": PROBE3_ROOT_CONFTEST}, "conftest.py:")


def test_dynamic_access_inside_a_test_file(project):
    source = GIVEN + 'CFG = getattr(given, "__globals__")["settings"]\n\n\n' + BODY
    refused(project, {PROPS: source}, "getattr")


@pytest.mark.parametrize("line", ['import importlib\nH = importlib.import_module("hypothesis")\n',
                                  'H = __import__("hyp" + "othesis")\n',
                                  'import sys\nH = sys.modules["hypothesis"]\n',
                                  "import hypothesis\n",
                                  "from hypothesis import *\n",
                                  "from hypothesis import seed\n",
                                  "from hypothesis.core import settings\n",
                                  "X = given.__wrapped__\n"])
def test_other_doors_to_hypothesis_are_refused(project, line):
    refused(project, {PROPS: GIVEN + line + "\n\n" + BODY}, PROPS)


def test_a_plugin_module_named_by_pytest_plugins_is_scanned(project):
    plugin = "from hypothesis import settings\n\nsettings.load_profile('default')\n"
    write_files(project, {"plugins/__init__.py": "", "plugins/lean_cfg.py": plugin})
    git(project, "-c", "user.email=t@t", "-c", "user.name=t", "add", "plugins")
    git(project, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", "plugin")
    assert errors_of(project) == []  # committed before the run and loaded by nothing: out of scope
    refused(project, {"tests/conftest.py": PROFILE + 'pytest_plugins = ["plugins.lean_cfg"]\n'},
            "plugins/lean_cfg.py")


def test_a_module_named_by_p_in_addopts_is_scanned(project):
    plugin = "from hypothesis import settings\n\nsettings.load_profile('default')\n"
    write_files(project, {"plugins/__init__.py": "", "plugins/lean_cfg.py": plugin})
    git(project, "-c", "user.email=t@t", "-c", "user.name=t", "add", "plugins")
    git(project, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", "plugin")
    pyproject = (project / "pyproject.toml").read_text(encoding="utf-8").replace(
        'testpaths = ["tests"]', 'testpaths = ["tests"]\naddopts = "-p plugins.lean_cfg"')
    refused(project, {"pyproject.toml": pyproject}, "plugins/lean_cfg.py")


@pytest.mark.parametrize("config, name", [
    ('[tool.pytest.ini_options]\naddopts = "--hypothesis-seed=1"\n', "pyproject.toml"),
    ("[pytest]\naddopts = -p hypothesis.extra.pytestplugin\n", "pytest.ini"),
    ("[tool:pytest]\naddopts = --hypothesis-profile=x\n", "setup.cfg"),
    ("[pytest]\naddopts = --hypothesis-show-statistics\n", "tox.ini"),
])
def test_a_hypothesis_option_in_addopts_is_refused(project, config, name):
    if name == "pyproject.toml":
        config = (project / "pyproject.toml").read_text(encoding="utf-8").replace(
            "[tool.pytest.ini_options]\n", config)
    refused(project, {name: config}, name)


def test_a_changed_source_file_is_in_scope_and_an_unchanged_one_is_not(project):
    tool = "import hypothesis\n"
    write_files(project, {"tools/report.py": tool})
    git(project, "-c", "user.email=t@t", "-c", "user.name=t", "add", "tools")
    git(project, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", "tool")
    assert errors_of(project) == []
    refused(project, {"src/billing/__init__.py": "from hypothesis import settings\n"},
            "src/billing/__init__.py")


def test_module_level_code_in_a_stub_file_is_in_scope(project):
    stub = "import hypothesis\n\n\ndef split_bill(total_cents, people):\n    raise NotImplementedError\n"  # noqa: E501
    refused(project, {"src/billing/split.py": stub}, "src/billing/split.py")


# ---------------------------------------------------------------- Run C audit CP1: C1, M1, M3-M5

COMMIT = ("-c", "user.email=t@t", "-c", "user.name=t")
INTERNAL_HOOK = ("from hypothesis import strategies as st\n"
                 "def pytest_pycollect_makemodule(module_path, parent):\n"
                 "    s = st._internal.strategies\n"
                 '    s.settings.register_profile("x", phases=[s.Phase.explicit])\n'
                 '    s.settings.load_profile("x")\n')


def commit_all(project) -> None:
    git(project, *COMMIT, "add", "-A")
    git(project, *COMMIT, "commit", "-q", "-m", "more")


@pytest.mark.parametrize("line", [
    "X = st._internal.strategies.settings\n",
    "X = given.settings\n",
    "X = st.integers._x\n",
])
def test_attributes_reached_from_hypothesis_names_are_refused(project, line):
    refused(project, {PROPS: GIVEN + line + "\n\n" + BODY}, PROPS)


def test_honest_code_outside_hypothesis_is_accepted(project):
    """Negative control: the static check refuses Hypothesis access only (the runtime guard owns
    dynamic doors), so a domain `Phase`, a `settings` attribute and such names stay accepted."""
    domain = ("from enum import Enum\n\n\nclass Phase(Enum):\n    OPEN = 1\n\n\n"
              "def timeout(config):\n    hypothesis_count = config.settings.timeout\n"
              "    return config.modules, hypothesis_count\n\n\n"
              "DEFAULT_GUARD = 1\n\n\ndef forget(registry, key):\n"
              "    registry.unregister(key)\n    registry.set_blocked(key)\n")
    write_files(project, {"src/billing/rules.py": domain})
    assert errors_of(project) == []


def test_probe3_through_a_permitted_modules_internals_is_refused(project):
    refused(project, {"conftest.py": INTERNAL_HOOK}, "conftest.py:")


@pytest.mark.parametrize("shadow", ["class settings:\n    pass\n", "def Phase():\n    pass\n",
                                    "import json as settings\n", "from json import Phase\n",
                                    "def hook(settings):\n    pass\n"])
def test_a_local_binding_of_settings_or_phase_beside_the_pair_is_refused(project, shadow):
    refused(project, {"tests/conftest.py": PROFILE + "\n" + shadow}, "tests/conftest.py")


def test_committed_conftests_and_support_modules_stay_in_scope(project):
    commit_all(project)
    assert errors_of(project) == []
    write_files(project, {"conftest.py": 'from hypothesis import settings\nsettings.load_profile("x")\n',  # noqa: E501
                          "tests/_support.py": "import hypothesis\n"})
    commit_all(project)
    errors = errors_of(project)
    assert any(e.startswith("conftest.py:") for e in errors), errors
    assert any(e.startswith("tests/_support.py:") for e in errors), errors


def test_pytest_plugins_are_followed_through_every_level_and_comma_strings(project):
    plugin = "from hypothesis import settings\n\nsettings.load_profile('default')\n"
    write_files(project, {"plugins/__init__.py": "", "plugins/a.py": 'pytest_plugins = "plugins.b"\n',  # noqa: E501
                          "plugins/b.py": "", "plugins/c.py": plugin, "plugins/d.py": plugin})
    write_files(project, {"plugins/b.py": 'pytest_plugins = ["plugins.c"]\n'})
    commit_all(project)
    write_files(project, {"tests/conftest.py": PROFILE + 'pytest_plugins = "plugins.a,plugins.d"\n'})  # noqa: E501
    errors = errors_of(project)
    assert any(e.startswith("plugins/c.py:") for e in errors), errors
    assert any(e.startswith("plugins/d.py:") for e in errors), errors


def test_a_project_in_a_subfolder_of_its_repository_sees_its_changed_files(tmp_path):
    repo = tmp_path / "repo"
    project = make_split_project(repo / "proj")
    (project / ".git").rename(repo / ".git.tmp")
    (repo / ".git.tmp").rename(repo / ".git")
    git(repo, *COMMIT, "add", "-A")
    git(repo, *COMMIT, "commit", "-q", "-m", "moved")
    base = git(repo, "rev-parse", "HEAD")
    write_files(project, {"src/billing/__init__.py": "from hypothesis import settings\n"})
    errors = settings_errors(project, split_write()["tests"], base)
    assert any(e.startswith("src/billing/__init__.py:") for e in errors), errors


def test_a_committed_row_test_file_is_graded(project):
    """A row's own test file is loaded by pytest, changed since the base or not."""
    commit_all(project)
    write_files(project, {PROPS: "import hypothesis\n" + (project / PROPS).read_text("utf-8")})
    commit_all(project)
    errors = errors_of(project)
    assert any(e.startswith(f"{PROPS}:1: import hypothesis") for e in errors), errors
