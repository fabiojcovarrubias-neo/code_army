"""The `stub-check` command: which stubs of a test contract hold real code now.

INTENT: Let a caller outside a run, Code Commander's hook on an implementer's return, ask the skill
    itself which stubs are replaced, so that no second definition can disagree with built-pieces
    mode.
OWNS: The command's arguments (`add_stub_parser`) and its answer (`stub_check`).
INPUTS: A pass-1 `test_contract.json`; the project root, found as `init` finds it when not given.
OUTPUTS: One JSON object: the stubs `replaced` and `unbuilt`, as `<path>::<symbol>`; GateError when
    the contract is refused for its shape or the project root is not a folder.
INVARIANTS: Reads only: no run folder, no process, no project code imported. Each stub of the
    contract is in exactly one list, once.
EXCLUDES: The stub check itself and the contract's shape (ptm_init.py); defects of a built piece
    (`ptm_init.stub_defects`); what a caller concludes from the answer.
DEPENDS_ON: ptm_init.py; tf_loop.py of the testing-forces skill.
SOURCE_OF_TRUTH: CODE_COMMANDER_CONTRACT_V3.2 §3.6.1 (when a stub is replaced).
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from ptm_init import UNBUILT, contract_errors, stub_defects
from tf_loop import GateError, read_json

STUB_CHECK = "stub-check"


def add_stub_parser(commands: argparse._SubParsersAction) -> None:
    parser = commands.add_parser(STUB_CHECK, help="which stubs hold real code now, as JSON")
    parser.add_argument("contract", help="the pass-1 test_contract.json")
    parser.add_argument("--project", help="the project root (default: as init finds it)")


def _contract(path: Path) -> dict:
    contract = read_json(path)
    if errors := contract_errors(contract):
        raise GateError("the contract is not a pass-1 contract:\n" + "\n".join(errors))
    return contract


def _project_root(given: str | None) -> Path:
    """Refuse a root that does not exist: under it every stub's file is missing, so every stub would
    read as replaced."""
    root = Path(given or os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
    if not root.is_dir():
        raise GateError(f"the project root {root} is not a folder")
    return root


def stub_check(args: argparse.Namespace) -> str:
    """Return the contract's stubs as JSON, split by whether the skill still finds them unbuilt."""
    contract = _contract(Path(args.contract))
    project = _project_root(args.project)
    unbuilt = [defect["stub"] for defect in stub_defects(project, contract["tests"])
               if defect["observed"] == UNBUILT]
    named = dict.fromkeys(f"{stub['path']}::{stub['symbol']}"
                          for test in contract["tests"] for stub in test["stubs"])
    replaced = [stub for stub in named if stub not in unbuilt]
    return json.dumps({"replaced": replaced, "unbuilt": unbuilt})
