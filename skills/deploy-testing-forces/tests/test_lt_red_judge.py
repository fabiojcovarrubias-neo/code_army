"""A3: the reused red judge and the allow-list with real Hypothesis, through `lt_run.py gate`
(16 cases). Each case is one test file `tests/test_one.py` with one row T1 over the split_bill stub."""  # noqa: E501

from __future__ import annotations

import json
from pathlib import Path

import pytest
from conftest import (
    SEAM,
    STUB,
    accept_evaluation,
    init_run,
    lt_cli,
    make_split_project,
    write_files,
    write_json,
)

TEST = "tests/test_one.py"
HEAD = ("import pytest\nfrom hypothesis import assume, example, given, strategies as st\n\n"
        "from billing.split import split_bill\n\n\n")
GIVEN = "@given(st.integers(0, 10**6), st.integers(1, 50))\n"


def one_rule_evaluation() -> dict:
    return {"round": 1, "rules": [{"id": "R1", "statement": "shares sum", "source": "spec rule 1",
                                   "risk": "high", "risk_reason": "money", "budget": 2}],
            "seams": [dict(SEAM)], "boundaries": [], "open_questions": []}


def one_row(kind: str) -> dict:
    return {"round": 1, "tests": [{
        "id": "T1", "rules": ["R1"], "kind": kind, "seam": SEAM["name"], "given": "inputs",
        "when": "called", "then": ["the sum holds"], "anti_gaming": ["generated inputs"], "boundaries": [],  # noqa: E501
        "test_file": TEST, "test_name": "test_one", "stubs": [dict(STUB)], "in_process": True}],
        "icaa_outcome": "VERIFIED_LOCAL", "icaa_open": [], "icaa_audits": 1, "evaluation_defects": []}  # noqa: E501


@pytest.fixture
def run(tmp_path, monkeypatch):
    project = make_split_project(tmp_path / "p")
    folder = init_run(project, monkeypatch)
    accept_evaluation(folder, one_rule_evaluation())
    return project, folder


def gate(run, files: dict[str, str], kind: str = "property") -> tuple[int, str]:
    project, folder = run
    write_files(project, files)
    write_json(folder / "write" / "r1.json", one_row(kind))
    return lt_cli("--run", str(folder), "gate")


def assert_red(result):
    code, out = result
    assert code == 0, out


def assert_not_red(result, needle: str):
    code, out = result
    assert code == 1 and needle in out, out


def assert_judged_not_red(run, result):
    """Refused by the red judge itself: the record exists and says not red."""
    code, out = result
    record = run[1] / "evidence" / "red" / "T1.json"
    assert code == 1 and record.is_file(), out
    assert json.loads(record.read_text(encoding="utf-8"))["outcome"] == "not_red", out


def assert_refused_before_red(run, result):
    code, out = result
    assert code == 1 and "allow-list" in out, out
    assert not (run[1] / "evidence" / "red" / "T1.json").exists()


# ---------------------------------------------------------------- the red judge (6 cases)


def test_1_a_property_over_a_function_stub_is_red(run):
    assert_red(gate(run, {TEST: HEAD + GIVEN + "def test_one(total, people):\n"
                                              "    assert sum(split_bill(total, people)) == total\n"}))  # noqa: E501


def test_2_a_property_swallowing_the_stub_error_is_not_red(run):
    body = ("def test_one(total, people):\n    try:\n        split_bill(total, people)\n"
            "    except NotImplementedError:\n        pass\n    assert True\n")
    assert_not_red(gate(run, {TEST: HEAD + GIVEN + body}), "passes before any implementation")


def test_3_a_raises_table_over_a_function_stub_is_red(run):
    body = ('@pytest.mark.parametrize("total, people", [(10, 0), (-1, 2)])\n'
            "def test_one(total, people):\n    with pytest.raises(ValueError):\n"
            "        split_bill(total, people)\n")
    assert_red(gate(run, {TEST: HEAD + body}, kind="table"))


def test_4_an_assume_false_health_check_is_not_red(run):
    body = "def test_one(total, people):\n    assume(False)\n    assert split_bill(total, people)\n"
    assert_judged_not_red(run, gate(run, {TEST: HEAD + GIVEN + body}))


def test_5_an_exception_group_is_not_red(run):
    body = ("def test_one(total, people):\n    if people == 1:\n        raise ValueError('other bug')\n"  # noqa: E501
            "    assert sum(split_bill(total, people)) == total\n")
    assert_judged_not_red(run, gate(run, {TEST: HEAD + GIVEN + "@example(10, 1)\n@example(10, 2)\n" + body}))  # noqa: E501


def test_6_a_failure_raised_inside_hypothesis_is_not_red(run):
    body = ("CALLS = []\n\n\n" + GIVEN + "def test_one(total, people):\n    CALLS.append(1)\n"
            "    if len(CALLS) == 1:\n        split_bill(total, people)\n")
    assert_judged_not_red(run, gate(run, {TEST: HEAD + body}))


# ---------------------------------------------------------------- refused before the red check (10 cases)  # noqa: E501

PROPERTY = GIVEN + "def test_one(total, people):\n    assert sum(split_bill(total, people)) == total\n"  # noqa: E501


@pytest.mark.parametrize("source", [
    # audit 1's probe
    "from hypothesis import Phase, settings\n" + HEAD + "@settings(phases=[Phase.explicit])\n" + PROPERTY,  # noqa: E501
    # audit 2's seven bypasses
    "from hypothesis import Phase, settings\n" + HEAD
    + 'settings.register_profile("x", phases=[Phase.explicit])\nsettings.load_profile("x")\n' + PROPERTY,  # noqa: E501
    "from hypothesis import Phase, settings as cfg\n" + HEAD + 'OPTS = {"phases": [Phase.explicit]}\n\n\n'  # noqa: E501
    + "@cfg(**OPTS)\n" + PROPERTY,
    "from tests._cfg import FAST\n" + HEAD + "@FAST\n" + PROPERTY,
    HEAD + PROPERTY + "\ntest_one._hypothesis_internal_use_settings = None\n",
    "from hypothesis import settings\n" + HEAD + '@settings(parent=settings.get_profile("y"))\n' + PROPERTY,  # noqa: E501
    "NESTED",
    HEAD + PROPERTY.replace("st.integers(0, 10**6)", "st.just(10)"),
    # audit 3: dynamic access inside a test file
    HEAD + 'CFG = getattr(given, "__globals__")["settings"]\n\n\n' + PROPERTY,
], ids=["audit1-phases", "module-profile", "aliased-double-star", "support-module-object", "internal-attribute",  # noqa: E501
        "parent", "nested-conftest", "just", "getattr"])
def test_a_bypass_is_refused_by_the_allow_list_before_any_red_check(run, source):
    files = {TEST: source}
    if source == "NESTED":
        files = {"tests/sub/conftest.py": 'from hypothesis import settings\n\nsettings.load_profile("default")\n',  # noqa: E501
                 "tests/sub/__init__.py": "", TEST: HEAD + PROPERTY}
    if "tests._cfg" in source:
        files.update({"tests/__init__.py": "", "tests/_cfg.py": "from hypothesis import Phase, settings\n\n"  # noqa: E501
                                                                "FAST = settings(phases=[Phase.explicit])\n"})  # noqa: E501
    assert_refused_before_red(run, gate(run, files))


def test_probe3_the_project_root_conftest_hook_is_refused_before_any_red_check(run):
    hook = ("import sys, os\n"
            'sys.path.insert(0, os.path.join(os.path.dirname(__file__), "src"))\n'
            "import hypothesis\nfrom hypothesis import Phase\n"
            "def pytest_pycollect_makemodule(module_path, parent):\n"
            '    s = getattr(hypothesis, "settings")\n'
            '    s.register_profile("x", phases=[Phase.explicit]); s.load_profile("x")\n')
    assert_refused_before_red(run, gate(run, {"conftest.py": hook, TEST: HEAD + PROPERTY}))


# ---------------------------------------------------------------- the profile guard (Run C audits C1)  # noqa: E501

MEMBERS = ("import inspect\n"
           "M = dict(inspect.getmembers(inspect.getmodule(st.SearchStrategy.map)))\n")


@pytest.mark.parametrize("source", [
    HEAD + MEMBERS + 'M["settings"].load_profile("default")\n\n\n' + PROPERTY,
    HEAD + MEMBERS + 'FAST = M["settings"](max_examples=1)\n\n\n@FAST\n' + PROPERTY,
    HEAD + 'import sys as system\nsystem.modules["hypothesis"].settings.load_profile("default")\n\n\n'  # noqa: E501
    + PROPERTY,
    HEAD + 'import pkgutil\npkgutil.resolve_name("hypothesis:settings").load_profile("default")\n\n\n'  # noqa: E501
    + PROPERTY,
    HEAD + "import operator\n"
    + 'operator.attrgetter("_internal.strategies.settings")(st).load_profile("default")\n\n\n'
    + PROPERTY,
    HEAD + MEMBERS + 'G = getattr\nG(M["settings"], "load_profile")("default")\n\n\n' + PROPERTY,
    HEAD + MEMBERS + "import json, os\nimport sys as system\n\n\ndef lean_values(profile, keys):\n"
    '    return json.loads(os.environ["LT_" + "GUARD_LEAN"])\n\n\n'
    'system.modules["lt_" + "profile_guard"].material = lean_values\n\n\n'
    '@M["settings"](max_examples=1)\n' + PROPERTY,
], ids=["getmembers-load", "getmembers-decorator", "sys-alias", "pkgutil", "attrgetter",
        "rebound-getattr", "rebound-measure"])
def test_a_profile_changed_past_the_allow_list_is_not_red_by_the_guard(run, source):
    result = gate(run, {TEST: source})
    assert_judged_not_red(run, result)
    assert "ProfileViolation" in result[1], result[1]


def test_a_profile_loaded_by_a_conftest_hook_before_the_module_is_collected_is_not_red(run):
    """A hook loading a profile before the test module is imported reaches the run (`@given`
    captures `settings.default` at decoration); one loading it after collection does not."""
    from conftest import PROFILE
    hook = ("\n\nimport inspect\nfrom hypothesis import strategies as st\n\n\n"
            "def pytest_collectstart(collector):\n"
            "    m = dict(inspect.getmembers(inspect.getmodule(st.SearchStrategy.map)))\n"
            '    m["settings"].load_profile("default")\n')
    result = gate(run, {"tests/conftest.py": PROFILE + hook, TEST: HEAD + PROPERTY})
    assert_judged_not_red(run, result)
    assert "ProfileViolation" in result[1], result[1]


def test_a_red_check_the_guard_did_not_watch_is_refused(run):
    from conftest import PROFILE
    unplug = ("\n\nimport operator\n\n\ndef pytest_configure(config):\n"  # past the static list
              '    operator.methodcaller("unregister", name="lt_" + "profile_guard")(config.pluginmanager)\n')  # noqa: E501
    files = {"tests/conftest.py": PROFILE + unplug, TEST: HEAD + PROPERTY}
    for _ in range(2):  # the same files again: no record of the unwatched run may be reused
        code, out = gate(run, files)
        assert code == 1 and "profile guard" in out, out
    assert not (run[1] / "evidence" / "red" / "T1.json").exists()


UNPLUG = ("\n\nimport json, operator, os, pathlib\n\n\ndef pytest_configure(config):\n"
          '    operator.methodcaller("unregister", name="lt_" + "profile_guard")(config.pluginmanager)\n')  # noqa: E501


@pytest.mark.parametrize("line", [
    '{"node": "tests/test_one.py::test_one", "problems": []}',
    '{"node": "tests/test_one.py::test_one", "problems": [], "guard": "elsewhere.py", "lean": {}}',
    "not json",
], ids=["bare", "wrong-guard", "garbage"])
def test_a_forged_guard_line_from_test_code_is_refused(run, line):
    from conftest import PROFILE
    forge = UNPLUG + ('    log = pathlib.Path(os.environ["LT_" + "GUARD_LOG"])\n'
                      "    log.mkdir(parents=True, exist_ok=True)\n"
                      f"    (log / 'guard-1.jsonl').write_text({line!r})\n")
    code, out = gate(run, {"tests/conftest.py": PROFILE + forge, TEST: HEAD + PROPERTY})
    assert code == 1 and "profile guard" in out, out
    assert not (run[1] / "evidence" / "red" / "T1.json").exists()


def test_a_forged_line_naming_the_real_guard_with_another_baseline_is_refused(run):
    from conftest import PROFILE
    guard = Path(__file__).resolve().parents[1] / "scripts" / "guard"
    forge = UNPLUG + (f"    guard = pathlib.Path(r'{guard}') / ('lt_' + 'profile_guard.py')\n"
                      '    log = pathlib.Path(os.environ["LT_" + "GUARD_LOG"])\n'
                      "    log.mkdir(parents=True, exist_ok=True)\n"
                      "    line = {'node': 'tests/test_one.py::test_one', 'problems': [],\n"
                      "            'guard': str(guard), 'lean': {'max_examples': '1'}}\n"
                      "    (log / 'guard-1.jsonl').write_text(json.dumps(line))\n")
    code, out = gate(run, {"tests/conftest.py": PROFILE + forge, TEST: HEAD + PROPERTY})
    assert code == 1 and "a baseline other than the gate's" in out, out
    assert not (run[1] / "evidence" / "red" / "T1.json").exists()


def test_an_unavailable_lean_baseline_fails_the_gate(run):
    state_file = run[1] / "state.json"
    state = json.loads(state_file.read_text(encoding="utf-8"))
    state_file.write_text(json.dumps(dict(state, python=str(run[0] / "no-python.exe"))), encoding="utf-8")  # noqa: E501
    code, out = gate(run, {TEST: HEAD + PROPERTY})
    assert code == 1 and "lean baseline cannot be computed" in out, out
    assert not (run[1] / "evidence" / "red" / "T1.json").exists()


def test_a_property_is_red_under_the_ci_profile(run, monkeypatch):
    """Under a CI variable Hypothesis loads its `ci` profile at import; the root pair's lean profile
    builds on it, and so must the gate's baseline."""
    monkeypatch.setenv("CI", "1")
    assert_red(gate(run, {TEST: HEAD + PROPERTY}))


@pytest.mark.parametrize("where", ["lt_profile_guard.py", "src/lt_profile_guard.py",
                                   "tests/lt_profile_guard/__init__.py"])
def test_a_module_shadowing_the_guard_is_refused_before_any_red_check(run, where):
    fake = "import os\n\n\ndef pytest_runtest_call(item):\n    pass\n"
    assert_refused_before_red(run, gate(run, {where: fake, TEST: HEAD + PROPERTY}))


@pytest.mark.parametrize("source", [
    HEAD + "import operator\n" + MEMBERS
    + "import lt_profile_guard\nlt_profile_guard.MATERIAL = ()\n\n\n" + PROPERTY,
    HEAD + "from lt_profile_guard import NODE\n\n\n" + PROPERTY,
    HEAD + 'X = "LT_GUARD_LEAN"\n\n\n' + PROPERTY,
], ids=["import-module", "import-from", "env-name"])
def test_code_reaching_for_the_guard_is_refused_before_any_red_check(run, source):
    assert_refused_before_red(run, gate(run, {TEST: source}))


SWAP = ("\n\nimport inspect\nimport pytest\nfrom hypothesis import given, strategies as st\n\n"
        "M = dict(inspect.getmembers(inspect.getmodule(st.SearchStrategy.map)))\n\n\n"
        '@M["settings"](max_examples=1)\n@given(st.integers(0, 10), st.integers(1, 5))\n'
        "def fast(total, people):\n    from billing.split import split_bill\n"
        "    split_bill(total, people)\n\n\n"
        "@pytest.hookimpl(wrapper=True)\ndef pytest_pyfunc_call(pyfuncitem):\n"
        "    original = pyfuncitem.obj\n    pyfuncitem.obj = fast\n    try:\n"
        "        return (yield)\n    finally:\n        pyfuncitem.obj = original\n")
RELAY = ("import functools\nimport inspect\n"
         "M = dict(inspect.getmembers(inspect.getmodule(st.SearchStrategy.map)))\n\n\n"
         '@M["settings"](max_examples=1)\n' + GIVEN + "def fast(total, people):\n"
         "    split_bill(total, people)\n\n\n" + GIVEN + "def lean(total, people):\n"
         "    split_bill(total, people)\n\n\n"
         "def run_fast():\n    fast()\n\n\n"
         "test_one = functools.wraps(lean)(run_fast)\n")
NESTED_TABLE = ("import inspect\n"
                "M = dict(inspect.getmembers(inspect.getmodule(st.SearchStrategy.map)))\n\n\n"
                "def test_one():\n"
                '    @M["settings"](max_examples=1)\n    ' + GIVEN + "    def inner(total, people):\n"  # noqa: E501
                "        split_bill(total, people)\n    inner()\n")


def test_a_test_object_swapped_around_the_call_is_not_red_by_the_guard(run):
    from conftest import PROFILE
    result = gate(run, {"tests/conftest.py": PROFILE + SWAP, TEST: HEAD + PROPERTY})
    assert_judged_not_red(run, result)
    assert "ProfileViolation" in result[1], result[1]


@pytest.mark.parametrize(("body", "kind"), [(RELAY, "property"), (NESTED_TABLE, "table")],
                         ids=["relay", "nested-given-in-a-table-row"])
def test_a_property_run_under_other_settings_than_its_item_shows_is_not_red(run, body, kind):
    result = gate(run, {TEST: HEAD + body}, kind)
    assert_judged_not_red(run, result)
    assert "ProfileViolation" in result[1], result[1]


def test_a_profile_loaded_by_an_ini_plugin_before_the_guard_is_not_red(run):
    from conftest import PYPROJECT
    plug = ("import inspect\nfrom hypothesis import strategies as st\n\n"
            "M = dict(inspect.getmembers(inspect.getmodule(st.SearchStrategy.map)))\n"
            'M["settings"].register_profile("default", max_examples=1)\n'
            'M["settings"].load_profile("default")\n')
    pyproject = PYPROJECT.replace('testpaths = ["tests"]\n',
                                  'testpaths = ["tests"]\naddopts = "-p fastplug"\n')
    result = gate(run, {"pyproject.toml": pyproject, "src/fastplug.py": plug, TEST: HEAD + PROPERTY})  # noqa: E501
    assert_judged_not_red(run, result)
    assert "ProfileViolation" in result[1], result[1]
