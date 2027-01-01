"""Coverage of a measured copy's subprocesses: the lines a test reaches in the processes it starts.

INTENT: Make a test's measured copy count the production lines it reaches in Python subprocesses it
    starts, under the test's own context, so its dependency map holds them and a change to those
    lines re-runs it (CODE_COMMANDER_CONTRACT_V3.2 §3.6.3 item 8, §12.12 check 3).
OWNS: The measured copy's rc file `coverage_measured.rc` (the run's coverage.rc plus `patch =
    subprocess`; the suite and every report keep coverage.rc); its environment (`measured_env`: the
    start-up hook folder ptm_startup/ on PYTHONPATH); removing what an earlier copy left
    (`clear_measurement`); its data parts `<data>.<suffix>` and their combining into the one data
    file the copy's checks read (`collect_parts`), or their removal when the copy did not pass.
INPUTS: A run (ptm_run.Run); the run's coverage.rc; the measured copy's data file path.
OUTPUTS: The measured rc path; an environment; the combined data file, or the combine's error text
    for the caller to raise.
INVARIANTS: Every part is the measured copy's own: the caller removes old parts before the copy starts. A child
    process inherits the copy's static context, so its lines are credited to the test alone. A copy
    that did not pass leaves no part behind once its outcome is known; a copy that timed out or wrote no
    report leaves parts the next copy's start removes.
EXCLUDES: The copy's command and context validation (ptm_baseline.py);
    starting and judging the copy (ptm_copies.py);
    publishing the data (ptm_depmap.py); the source roots (ptm_baseline.write_coverage_rc).
ASSUMES: coverage 7.10 or later in the project's interpreter, refused otherwise at INIT
    (ptm_init.require_tools; `patch = subprocess` sets
    COVERAGE_PROCESS_CONFIG and implies `parallel = True`); a subprocess whose environment drops
    PYTHONPATH, or that is not Python, is not measured.
DEPENDS_ON: ptm_startup/sitecustomize.py; the project's coverage (`coverage combine`).
SOURCE_OF_TRUTH: CODE_COMMANDER_CONTRACT_V3.2 §3.6.3 item 8; coverage.py "Measuring subprocesses".
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ptm_run import Run

STARTUP = Path(__file__).resolve().parent / "ptm_startup"  # holds the sitecustomize hook
MEASURED_RC = "coverage_measured.rc"
PATCH = "subprocess"  # the coverage `[run] patch` value that measures child processes
COMBINE_TIMEOUT = 600  # seconds for `coverage combine` of one copy's parts


def measured_rc(run: Run, rc: Path) -> Path:
    """The measured copy's rc: `rc`'s text plus `patch = subprocess`, rewritten only when it differs."""
    measured = run.folder / MEASURED_RC
    text = rc.read_text(encoding="utf-8") + f"patch = {PATCH}\n"
    if not measured.is_file() or measured.read_text(encoding="utf-8") != text:
        measured.write_text(text, encoding="utf-8")
    return measured


def measured_env(env: dict[str, str]) -> dict[str, str]:
    """`env` with the start-up hook first on PYTHONPATH, so each Python child starts coverage."""
    return env | {"PYTHONPATH": os.pathsep.join(filter(None, [str(STARTUP), env.get("PYTHONPATH")]))}


def clear_measurement(data: Path) -> None:
    """Remove `data` and its parts, ready for a copy to write its own."""
    data.parent.mkdir(parents=True, exist_ok=True)
    data.unlink(missing_ok=True)
    for part in _parts(data):
        part.unlink()


def collect_parts(run: Run, data: Path, passed: bool) -> str | None:
    """Combine the copy's parts (its own and each child's) into `data` when it passed, else remove them;
    the error text when the combine failed, else None."""
    parts = _parts(data)
    if not passed or not parts:
        for part in parts:
            part.unlink()
        return None
    done = subprocess.run([run.state["python"], "-m", "coverage", "combine", f"--rcfile={run.folder / MEASURED_RC}",
                           f"--data-file={data}", *map(str, parts)], cwd=run.project, capture_output=True,
                          text=True, timeout=COMBINE_TIMEOUT, stdin=subprocess.DEVNULL)
    if done.returncode != 0 or not data.is_file():
        return f"coverage combine of the measured copy failed: {done.stdout[-600:]}{done.stderr[-600:]}"
    return None


def _parts(data: Path) -> list[Path]:
    return sorted(data.parent.glob(f"{data.name}.*")) if data.parent.is_dir() else []
