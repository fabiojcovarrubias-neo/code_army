"""The completion audit's copy of the state key: extracted whole, or refused with git's reason."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from tools.code_commander.audit_copy import extract_state, run_until
from tools.code_commander.run_state import RunStateError

REPO_ROOT = Path(__file__).resolve().parents[2]
BLOCK, RECORD = 512, 10240  # a tar's unit, and the unit git archive pads its output to
HANG_SECONDS = 30


def git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-c", "core.autocrlf=false", *args], cwd=root, check=True,
                          capture_output=True, text=True).stdout.strip()


def state_of(root: Path, files: dict[str, bytes]) -> str:
    """A repository at `root` with these files; return their tree, the state key."""
    root.mkdir()
    git(root, "init", "-q")
    for name, content in files.items():
        (root / name).write_bytes(content)
    git(root, "add", "-A")
    return git(root, "write-tree")


@pytest.mark.parametrize("records", [2, 9])
@pytest.mark.parametrize("free_blocks", [0, 1, 2, 3])
def test_archive_ending_anywhere_near_a_record_is_extracted_whole(
        tmp_path: Path, records: int, free_blocks: int) -> None:
    """One free block holds only half of the tar's end marker, so git writes one more record,
    after everything a reader needs. The extraction runs in its own process: if it waits for
    ever, this test fails and the others still run."""
    content = b"x" * (RECORD * records - BLOCK * free_blocks - BLOCK)  # less the file's header
    root, copy = tmp_path / "repo", tmp_path / "copy"
    key = state_of(root, {"f.bin": content})
    copy.mkdir()
    script = ("import sys; from pathlib import Path; "
              "from tools.code_commander.audit_copy import extract_state; "
              "extract_state(Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3]))")
    environment = {**os.environ, "PYTHONPATH": str(REPO_ROOT)}
    argv = [sys.executable, "-c", script, str(root), key, str(copy)]
    assert run_until(argv, copy, environment, HANG_SECONDS) == 0
    assert (copy / "f.bin").read_bytes() == content


def test_git_failing_partway_is_reported_and_nothing_is_extracted(tmp_path: Path) -> None:
    root, copy = tmp_path / "repo", tmp_path / "copy"
    key = state_of(root, {"a.bin": b"x" * (3 * RECORD), "b.bin": b"y"})
    copy.mkdir()
    blob = git(root, "rev-parse", f"{key}:b.bin")
    stored = root / ".git" / "objects" / blob[:2] / blob[2:]
    stored.chmod(0o666)
    stored.unlink()
    with pytest.raises(RunStateError, match=blob):
        extract_state(root, key, copy)
    assert list(copy.iterdir()) == []


def test_unknown_state_key_is_reported_with_gits_reason(tmp_path: Path) -> None:
    root, copy = tmp_path / "repo", tmp_path / "copy"
    state_of(root, {"f.bin": b"x"})
    copy.mkdir()
    with pytest.raises(RunStateError, match="git archive 0{40} failed: .+"):
        extract_state(root, "0" * 40, copy)
