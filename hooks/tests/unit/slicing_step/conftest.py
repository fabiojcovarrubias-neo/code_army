"""The scratch projects of the slicing-step tests, copied from one built once a session.

INTENT: Give each test its own git repository and only the commands this component may use.
OWNS: The import paths of the support modules and of the hook harness; the lean Hypothesis
    profile; the template project; the PATH and the git settings of a test.
EXCLUDES: How a project is changed (slicing_repo.py); graphify's stand-in (stand_in_graphify.py).
SOURCE_OF_TRUTH: cc-slicing/slicing_step.md §10; deploy-testing-forces
    references/schema.md "Hypothesis settings" for the profile pair.
"""

from __future__ import annotations

import os
import shutil
import sys
from collections.abc import Callable
from pathlib import Path

import pytest
from hypothesis import Phase, settings

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]

import stand_in_graphify  # noqa: E402
from slicing_repo import Repo, build_project  # noqa: E402

settings.register_profile("lean", derandomize=True, database=None, deadline=None,
                          phases=[Phase.explicit, Phase.reuse, Phase.generate, Phase.target,
                                  Phase.shrink])
settings.load_profile("lean")


@pytest.fixture(scope="session")
def commands(tmp_path_factory: pytest.TempPathFactory) -> tuple[str, str]:
    """PATH with the stand-in for graphify, and PATH without any graphify."""
    folder = tmp_path_factory.mktemp("bin")
    stand_in_graphify.install(folder)
    others = os.pathsep.join(entry for entry in os.environ["PATH"].split(os.pathsep)
                             if entry and shutil.which("graphify", path=entry) is None)
    return f"{folder}{os.pathsep}{others}", others


@pytest.fixture(scope="session")
def git_settings(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("git") / "config"
    path.write_text("", encoding="utf-8")
    return path


@pytest.fixture(autouse=True)
def _environment(monkeypatch: pytest.MonkeyPatch, commands: tuple[str, str],
                 git_settings: Path) -> None:
    """No git setting of the machine and no other graphify than the stand-in."""
    monkeypatch.setenv("PATH", commands[0])
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(git_settings))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")


@pytest.fixture
def install_graphify(monkeypatch: pytest.MonkeyPatch, commands: tuple[str, str]
                     ) -> Callable[[bool], None]:
    """Put graphify on PATH, or take it away."""
    return lambda installed: monkeypatch.setenv("PATH", commands[0 if installed else 1])


@pytest.fixture(scope="session")
def new_repo(tmp_path_factory: pytest.TempPathFactory, git_settings: Path
             ) -> Callable[..., Repo]:
    """Make one more copy of the base project, or of the project given, with its remote."""
    template = tmp_path_factory.mktemp("template")
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("GIT_CONFIG_GLOBAL", str(git_settings))
        patch.setenv("GIT_CONFIG_NOSYSTEM", "1")
        build_project(template / "repo")

    def copy(source: Repo | None = None) -> Repo:
        folder = tmp_path_factory.mktemp("project") / "copy"
        shutil.copytree(source.root.parent if source else template, folder)
        return Repo(folder / "repo")

    return copy


@pytest.fixture
def repo(new_repo: Callable[..., Repo]) -> Repo:
    return new_repo()
