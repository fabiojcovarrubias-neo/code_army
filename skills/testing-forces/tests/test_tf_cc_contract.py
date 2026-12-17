"""The exit gate in the code-commander contract must run on any machine that installed the skill.

It names the interpreter running the skill, never a versioned command such as `python3.12` that
another machine may not have, and each path stays one shell argument when it holds a space.
"""

from __future__ import annotations

import re
import shlex
import sys
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import tf_cc_contract  # noqa: E402
import tf_run  # noqa: E402
from tf_cc_contract import gate_command  # noqa: E402


def rendered_with_spaced_entry_point(run_folder: Path, tmp_path: Path, monkeypatch,
                                     render: Callable[[Path], None]) -> str:
    """Check every exit gate of a contract rendered with a spaced entry point; return its text.

    The real entry point must be tf_run.py. A stand-in holding a space then replaces it, so a gate
    that leaves a spaced path unquoted fails whatever the checkout path. Each gate is read as POSIX
    shell words (shlex, matching gate_command's quoting): the entry point is one word, followed by
    `--run` and the run folder.
    """
    assert tf_cc_contract.ENTRY_POINT == Path(tf_run.__file__).resolve()
    entry = tmp_path / "skills dir" / "testing-forces" / "scripts" / "tf_run.py"
    monkeypatch.setattr(tf_cc_contract, "ENTRY_POINT", entry)
    render(run_folder)
    cc = (run_folder / "cc_contract.md").read_text(encoding="utf-8")
    gates = re.findall(r"^- Exit gate: `([^`]+)`", cc, flags=re.MULTILINE)
    assert gates
    for gate in gates:
        words = shlex.split(gate)
        assert entry.as_posix() in words, gate
        at = words.index(entry.as_posix())
        assert words[at + 1] == "--run" and Path(words[at + 2]).resolve() == run_folder.resolve()
    return cc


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
