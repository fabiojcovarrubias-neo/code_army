"""The completion audit's copy of the state key, and the processes it runs there.

INTENT: Keep the audit re-run off the checkout and leave nothing behind: the copy is extracted
    from the state key, a command run in it is ended with every process it started when its
    time runs out, and a copy that cannot be removed is reported, never left silently.
OWNS: The copy's extraction (`git archive`, no commit), its removal and the `copy-left` note,
    and the process-tree end of a command past its deadline.
INPUTS: The checkout, the state key, the copy's folder; one command, its environment and the
    seconds it may take.
OUTPUTS: The copy's files; the command's exit code, or TimeoutExpired once its whole process
    tree was killed; a `copy-left: <folder> (<error>)` note, or None once the copy is gone.
INVARIANTS: Writes only inside the copy's folder, and the archive to an unnamed temporary
    file. A command that outlives its deadline is killed with its process tree, which leads its
    own process group.
ASSUMES: `taskkill /T` on Windows and process groups elsewhere reach every process a command
    started while its parent lives; a process orphaned earlier escapes both, and the copy it
    keeps in use is then reported, not removed.
EXCLUDES: What the re-run runs and how its result is judged (`completion_audit`).
DEPENDS_ON: git; `run_state.RunStateError`.
SOURCE_OF_TRUTH: CODE_COMMANDER_CONTRACT_V3.2.md §11.7 (the re-run in a copy that makes no
    commit); the cap that ends the whole re-run is the Architect's ruling (b), 2026-12-20; the
    tree kill follows `ptm_gremlins._kill_tree`.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

from tools.code_commander.run_state import RunStateError

KILL_WAIT_SECONDS = 30  # how long a killed command's process tree may take to end
COPY_LEFT = "copy-left"
# A command leads its own process group, so the deadline can end everything it started.
OWN_PROCESS_GROUP = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
                     if sys.platform == "win32" else {"start_new_session": True})


def extract_state(root: Path, key: str, copy: Path) -> None:
    """Extract the state key's tree into `copy` with `git archive`, which makes no commit. The
    archive goes to a file, not a pipe: a tar's reader stops at its end marker, and git would
    wait for ever to write what follows it."""
    with tempfile.TemporaryFile() as archive:
        made = subprocess.run(["git", "archive", "--format=tar", key], cwd=root, stdout=archive,
                              stderr=subprocess.PIPE, check=False)
        if made.returncode != 0:
            reason = made.stderr.decode(errors="replace").strip()
            raise RunStateError(f"git archive {key} failed: {reason}")
        archive.seek(0)
        with tarfile.open(fileobj=archive) as tar:
            tar.extractall(copy, filter="data")


def run_until(argv: list[str], copy: Path, env: dict[str, str], seconds: float) -> int:
    """Run one command in the copy; past `seconds`, end its process tree and raise
    TimeoutExpired."""
    command = subprocess.Popen(argv, cwd=copy, env=env, stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               **OWN_PROCESS_GROUP)
    try:
        return command.wait(timeout=seconds)
    except subprocess.TimeoutExpired:
        _end_process_tree(command)
        raise


def _end_process_tree(process: subprocess.Popen) -> None:
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True,
                       stdin=subprocess.DEVNULL, check=False)  # non-zero if it already ended
    else:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
    with contextlib.suppress(subprocess.TimeoutExpired):
        process.wait(timeout=KILL_WAIT_SECONDS)


def remove(folder: Path) -> str | None:
    """Remove the copy's folder; return the `copy-left` note when a process still holds it."""
    try:
        shutil.rmtree(folder)
    except OSError as error:
        return f"{COPY_LEFT}: {folder} ({error})"
    return None
