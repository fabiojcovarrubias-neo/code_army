"""The run-start probe of the testing-skill changes a testing-skills run relies on (CC3-37).

INTENT: Find out, before a testing-skills run writes a test, whether each change of §3.6.3 is
    present in the skills the run actually calls, so a missing change pauses the run as
    BLOCKED, naming it, instead of failing somewhere later; and before a slice's scoped start,
    whether deploy has the two capabilities only that start needs.
OWNS: The check of each change against the skill's own `capabilities` answer; running each
    skill's `capabilities` command; the verdict (the missing changes, empty when all are present).
INPUTS: The path of the `lt_run.py` the coordinator's command names; the interpreter the hook
    runs under; `execute-testing-forces` is taken from the same skills folder.
OUTPUTS: The sorted list of missing capabilities; an absent command, a non-zero exit, a
    timeout or unreadable output makes every capability of that skill missing.
INVARIANTS: Fails closed: only a capability the skill itself reports as present counts.
    Runs each skill with `-I`, so no file of the checkout shadows its imports.
ASSUMES: Each CLI prints, for `capabilities`, the JSON object captured in
    `tests/fixtures/code_commander/skill_capabilities.json`; both answer within PROBE_SECONDS,
    so the two probes fit the hook's 60-second timeout (`.claude/settings.json`).
EXCLUDES: Deciding when to probe and what to record (`claude_hook`); the skills' behaviour.
SOURCE_OF_TRUTH: CODE_COMMANDER_CONTRACT_V3.2.md §3.6.3 items 1-9, CC3-37, Appendix A row
    "Required skill changes probe"; cc-slicing/slice_run_start.md SS-14, §6.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

PROBE_SECONDS = 25
# The repair step's acceptance checks (§3.6.3 item 5).
REPAIR_CHECKS = {"kept_stub_red", "real_code_green", "no_weaker"}


def _at(answer: dict, *path: str) -> object:
    for key in path:
        answer = answer.get(key) if isinstance(answer, dict) else None
    return answer


# One check per change of §3.6.3, read from the skill's own answer, under the skill that owns it.
EXECUTE_CHECKS = {
    "built-pieces-mode": lambda a: bool(_at(a, "built_pieces", "init_option"))  # item 1
    and _at(a, "built_pieces", "resume_at_done") is True,
    "checkpoint-run": lambda a: bool(_at(a, "checkpoint_run", "init_option"))  # item 2
    and _at(a, "checkpoint_run", "counts_builder_returns") is False,
    "per-test-caps-never-end-cycle": lambda a: _at(a, "per_test_limits")  # 3; both keys reported
    == {"builder_returns": None, "test_fix_rounds": None},
    "resume-round-8-reply": lambda a: bool(_at(a, "resume", "round_8_reply_option")),  # item 4
    "resume-undecided": lambda a: _at(a, "resume", "undecided") is True,  # item 4
    "fix-routes-to-repair-one-test": lambda a: _at(a, "fix_route")  # item 6
    == "deploy-testing-forces repair-one-test",
    "subprocess-line-counting": lambda a: _at(a, "subprocess_lines", "startup_hook") is True,  # 8
    "resume-on-changed-contract": lambda a: _at(a, "built_pieces",  # item 9
                                                "resume_on_changed_contract") is True,
}
DEPLOY_CHECKS = {
    "repair-one-test": lambda a: _at(a, "repair_one_test", "command") == "repair-test"
    and REPAIR_CHECKS <= set(_at(a, "repair_one_test", "checks") or []),  # item 5
    "repair-one-test-entry-write": lambda a: _at(a, "repair_one_test",  # item 5, CC3-37
                                                 "contract_entry_write") is True,
    "kept-stubs": lambda a: _at(a, "kept_stubs") is True,  # item 5
    "scoped-deploy-run": lambda a: {"--scope", "--entries"}  # item 7
    <= set(_at(a, "scoped_deploy", "options") or []),
}
# What only a slice's scoped start needs of deploy (slice_run_start.md SS-14).
SLICE_START_CHECKS = {
    "new-entries": lambda a: _at(a, "scoped_deploy", "new_entries") == "new",
    "stubs-in-existing-files": lambda a: _at(a, "scoped_deploy",
                                             "stubs_in_existing_files") is True,
}


def execute_script(deploy_script: Path) -> Path:
    """Return `ptm_run.py` of the skills folder that holds the given `lt_run.py`."""
    return deploy_script.parents[2] / "execute-testing-forces" / "scripts" / "ptm_run.py"


def answer(script: Path) -> dict:
    """Return a skill CLI's `capabilities` answer; empty when it cannot answer."""
    if not script.is_file():
        return {}
    try:
        result = subprocess.run([sys.executable, "-I", str(script), "capabilities"],
                                capture_output=True, text=True, timeout=PROBE_SECONDS,
                                check=False)
        data = json.loads(result.stdout) if result.returncode == 0 else {}
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def missing_capabilities(deploy_script: Path, slice_start: bool = False) -> list[str]:
    """Return every §3.6.3 change the two skills do not report, sorted; at a slice's scoped start
    also `new-entries` and `stubs-in-existing-files`."""
    missing = []
    deploy_checks = DEPLOY_CHECKS | (SLICE_START_CHECKS if slice_start else {})
    for checks, script in ((deploy_checks, deploy_script),
                           (EXECUTE_CHECKS, execute_script(deploy_script))):
        reported = answer(script)
        missing += [name for name, present in checks.items() if not present(reported)]
    return sorted(missing)
