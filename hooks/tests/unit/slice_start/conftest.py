"""The scratch repositories the slice-start tests copy, each built once a session.

INTENT: Give each test its own repository in which earlier slices are finished and the next slice's
    run stands before its deploy `init`.
OWNS: The import paths of the hook harness and of the worktree's deploy scripts; the templates and
    their copies; `CLAUDE_PROJECT_DIR` of a test.
EXCLUDES: How a slice is finished or started (slice_runs.py); the deploy skill's own runs
    (deploy_runs.py).
SOURCE_OF_TRUTH: cc-slicing/slice_run_start.md §10.
"""

from __future__ import annotations

import shutil
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
SKILLS = REPO.parent / "skills"
sys.path[:0] = [str(REPO / "tests" / "unit"), str(SKILLS / "deploy-testing-forces" / "scripts"),
                str(SKILLS / "testing-forces" / "scripts")]

import deploy_runs  # noqa: E402
import slice_runs  # noqa: E402


def _template(root: Path, build) -> Path:
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("CLAUDE_PROJECT_DIR", str(root))
        build(root)
    shutil.rmtree(root / ".code_commander" / "sessions")  # it binds the session to the template
    return root


def _copy(template: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "repo"
    shutil.copytree(template, root)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(root))
    return root


@pytest.fixture(scope="session")
def second_template(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return _template(tmp_path_factory.mktemp("second") / "repo", slice_runs.build_second_slice)


@pytest.fixture(scope="session")
def third_template(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return _template(tmp_path_factory.mktemp("third") / "repo", slice_runs.build_third_slice)


@pytest.fixture
def second(second_template: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """S1 is done with run p-S1 over `.lean_tests/a` (T1, T2); S2 is started with run p-S2."""
    return _copy(second_template, tmp_path, monkeypatch)


@pytest.fixture
def third(third_template: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """S1 (`.lean_tests/a`) and S2 (`.lean_tests/b`) are done; S3 is started with run p-S3."""
    return _copy(third_template, tmp_path, monkeypatch)


@pytest.fixture(scope="session")
def finished_template(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("finished") / "repo"
    with pytest.MonkeyPatch.context() as patch:
        deploy_runs.start_less(patch)
        patch.setenv("CLAUDE_PROJECT_DIR", str(root))
        deploy_runs.build_finished_run(root)
    return root


@pytest.fixture
def finished(finished_template: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The run folder of a DONE deploy run over T1 and T2, made by the deploy scripts; T9 is cut."""
    root = _copy(finished_template, tmp_path, monkeypatch)
    deploy_runs.start_less(monkeypatch)
    return deploy_runs.moved_to(root)


@pytest.fixture(scope="session")
def waiting_runs() -> dict[str, Path]:
    """The scoped runs `waiting_run` started, by their `--entries`."""
    return {}


@pytest.fixture
def waiting_run(waiting_runs: dict[str, Path], finished_template: Path,
                tmp_path_factory: pytest.TempPathFactory,
                monkeypatch: pytest.MonkeyPatch) -> Callable[[str], Path]:
    """A scoped run waiting for its write round, started by the first test that asks for these
    entries; only for tests that read it, since the later ones get the same folder."""
    deploy_runs.start_less(monkeypatch)

    def started(entries: str) -> Path:
        if entries not in waiting_runs:
            finished = _copy(finished_template, tmp_path_factory.mktemp("waiting"), monkeypatch)
            waiting_runs[entries] = deploy_runs.scoped_run(deploy_runs.moved_to(finished), entries)
        monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(waiting_runs[entries].parents[1]))
        return waiting_runs[entries]

    return started
