"""The exit gate in the code-commander contract must run on any machine that installed the skill.

It names the interpreter running the skill, never a versioned command such as `python3.12` that
another machine may not have, and each path stays one shell argument when it holds a space.
"""

from __future__ import annotations

import shlex
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from tf_cc_contract import gate_command  # noqa: E402


def test_the_gate_runs_the_entry_point_under_this_interpreter(tmp_path):
    entry = tmp_path / "dir with space" / "tf_run.py"
    folder = tmp_path / "project dir" / ".testing_forces" / "run-1"
    python = Path(sys.executable).as_posix()
    expected = [python, "-I", entry.as_posix(), "--run", folder.as_posix()]
    assert shlex.split(gate_command(entry, folder)) == expected


def test_a_plain_path_is_left_unquoted():
    entry, folder = Path("C:/c/skills/tf/scripts/tf_run.py"), Path("C:/p/.testing_forces/r")
    command = gate_command(entry, folder)
    assert command.endswith(" -I C:/c/skills/tf/scripts/tf_run.py --run C:/p/.testing_forces/r")
