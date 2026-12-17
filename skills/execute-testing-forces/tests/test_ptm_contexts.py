"""The contexts plugin: node-id coverage contexts that include fixture lines, and peak memory."""

from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest
from conftest import SCRIPTS, make_project
from ptm_contexts import maxrss_bytes

FILES = {
    "src/calc/__init__.py": "",
    "src/calc/seed.py": "VALUE = 1\n\n\ndef seed():\n    return VALUE + 1\n",
    "src/calc/core.py": "def total(a, b):\n    return a + b\n",
    "tests/test_seed.py": (
        "import pytest\nfrom calc.seed import seed\n\n\n@pytest.fixture\ndef base():\n    return seed()\n\n\n"
        "@pytest.mark.parametrize('n', [1, 2])\ndef test_uses_fixture(base, n):\n    assert base == 2\n"),
    "tests/test_core.py": "from calc.core import total\n\n\ndef test_total():\n    assert total(2, 3) == 5\n",
}


def plugin_env(**extra: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in ("PYTEST_ADDOPTS", "PYTHONPATH")}
    return env | {"PYTHONPATH": str(SCRIPTS)} | extra


def test_fixture_lines_are_recorded_under_every_test_node_that_ran_them(tmp_path):
    project = make_project(tmp_path / "p", FILES)
    (project / "rc").write_text(f"[run]\nsource =\n    {project / 'src'}\n", encoding="utf-8")
    done = subprocess.run([sys.executable, "-m", "coverage", "run", "--rcfile=rc", "--data-file=covd", "-m",
                           "pytest", "-q", "-p", "no:cacheprovider", "-p", "ptm_contexts"],
                          cwd=project, env=plugin_env(), capture_output=True, text=True, timeout=300,
                          stdin=subprocess.DEVNULL)
    assert done.returncode == 0, done.stdout + done.stderr
    import coverage

    data = coverage.CoverageData(basename=str(project / "covd"))
    data.read()
    by_line = data.contexts_by_lineno(str(project / "src" / "calc" / "seed.py"))
    assert set(by_line[5]) == {"tests/test_seed.py::test_uses_fixture[1]", "tests/test_seed.py::test_uses_fixture[2]"}
    assert by_line[1] == [""]  # import-time code: invisible to per-test contexts
    core = data.contexts_by_lineno(str(project / "src" / "calc" / "core.py"))
    assert core[2] == ["tests/test_core.py::test_total"]


def test_the_peak_file_holds_this_processs_real_peak_in_bytes(tmp_path):
    project = make_project(tmp_path / "p", FILES)
    peak = tmp_path / "peak.txt"
    done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "ptm_contexts",
                           "tests/test_core.py::test_total"], cwd=project, env=plugin_env(PTM_PEAK_FILE=str(peak)),
                          capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL)
    assert done.returncode == 0, done.stdout + done.stderr
    value = int(peak.read_text(encoding="utf-8"))
    assert 10 * 2**20 < value < 2**32  # a pytest interpreter: tens of MB, never 0 (F23's handle trap)


def test_without_the_peak_variable_no_file_is_written(tmp_path):
    project = make_project(tmp_path / "p", FILES)
    done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "ptm_contexts",
                           "tests/test_core.py::test_total"], cwd=project, env=plugin_env(),
                          capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL)
    assert done.returncode == 0
    assert sorted(p.name for p in project.iterdir()) == ["pyproject.toml", "src", "tests"]


CONFIGS = {
    "pytest.ini": ("pytest.ini", "[pytest]\ntestpaths = checks/* more\n"),
    "native toml": ("pyproject.toml", '[tool.pytest]\ntestpaths = ["checks/*", "more"]\n'),
    "tox.ini": ("tox.ini", "[pytest]\ntestpaths = checks/* more\n"),
    "setup.cfg": ("setup.cfg", "[tool:pytest]\ntestpaths = checks/* more\n"),
}


@pytest.mark.parametrize("form", sorted(CONFIGS))
def test_the_config_report_holds_the_test_roots_pytest_itself_resolved(tmp_path, form):
    name, text = CONFIGS[form]
    for folder in ("checks/unit", "checks/e2e", "more", "other"):
        (tmp_path / folder).mkdir(parents=True)
    (tmp_path / name).write_text(text, encoding="utf-8")
    (tmp_path / "more" / "test_x.py").write_text("def test_x():\n    pass\n", encoding="utf-8")
    report = tmp_path / "config.json"
    done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "ptm_contexts",
                           f"--rootdir={tmp_path}", "more/test_x.py"], cwd=tmp_path,
                          env=plugin_env(PTM_CONFIG_FILE=str(report)), capture_output=True, text=True,
                          timeout=300, stdin=subprocess.DEVNULL)
    assert done.returncode == 0, done.stdout + done.stderr
    resolved = json.loads(report.read_text(encoding="utf-8"))
    assert resolved["testpaths"] == ["checks/e2e", "checks/unit", "more"]


def test_ru_maxrss_is_bytes_on_macos_and_kibibytes_elsewhere():
    assert maxrss_bytes(1000, "darwin") == 1000
    assert maxrss_bytes(1000, "linux") == 1024000
