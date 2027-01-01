"""Render the test-fix contract `cc_contract.md` of an execute-testing-forces run.

INTENT: Give deploy-testing-forces' repair-one-test step one contract per run whose phases are the
    test fixes this run needs, each gated by a ptm_run.py command, so test code is written only
    outside this skill, by that step (ruling 5; CODE_COMMANDER_CONTRACT_V3.2 §3.6.3 item 6), and
    accepted only on evidence the script measures.
OWNS: The text of cc_contract.md: its scope rules; one `IMPROVE-<item>` phase per IMPROVEMENT
    item with an audited design (the new or strengthened test, the mutant, the killing assertion,
    review findings, the cheap `improve-check` exit gate); and one `FIX-T<k>` phase per test with an
    audited TEST_DEFECT diagnosis, carrying the test's whole contract entry, the diagnosis and the
    findings of a later fix round, and its exit gate.
INPUTS: A run (ptm_run.Run): its contract tests, state `fixes` and `improvement`; the audited
    diagnosis and design files; `mutants.json` for an improvement's mutant.
OUTPUTS: `<run folder>/cc_contract.md`, rewritten whole.
INVARIANTS: Every exit gate names ptm_run.py, the only entry point, with this run's folder. The
    scope forbids changing production code, deleting, skipping or loosening a test (ruling 6).
EXCLUDES: When the contract is rendered and the gates themselves (ptm_run.py, ptm_diagnosis.py
    `green_check`, ptm_improve.py `prove`);
    pass 1's tf_cc_contract.py, whose text demands `raise NotImplementedError` stubs.
DEPENDS_ON: tf_loop.py (read_json) and tf_cc_contract.py (gate_command) of the testing-forces skill.
SOURCE_OF_TRUTH: design §2.3 "Verdict TEST_DEFECT, fixable within the contract", §2.6 step 3,
    ruling 5 and 6.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from tf_cc_contract import gate_command
from tf_loop import read_json

if TYPE_CHECKING:
    from ptm_run import Run

CC_CONTRACT = "cc_contract.md"
ENTRY_POINT = Path(__file__).resolve().with_name("ptm_run.py")

SCOPE = [
    "## Scope",
    "",
    "- The deliverables are the test functions each phase names. deploy-testing-forces'",
    "  repair-one-test step writes them, one phase at a time; nothing else edits a test.",
    "- Each phase's only proof is the command in its exit gate. It runs the test once per state of the",
    "  test and production files and records its result under the run's `evidence/` folder; focused",
    "  verification and the completion audit re-execute it, and it then reads that record (owner",
    "  decision 1). Never run pytest yourself, nor pytest-gremlins or a copy of the code: run the",
    "  exit gate. An IMPROVE gate is the cheap check; the run proves the mutant killed afterwards in",
    "  one targeted Gremlins session of its own.",
    "- Run only this phase's exit gate: never run another phase's exit gate, including in a drift",
    "  check of the verification map.",
    "- Never change production code: every exit gate refuses a change to the production-code digest.",
    "- Never delete, skip, xfail or loosen a test, and never lower its count of `assert` and",
    "  `pytest.raises`: the exit gate refuses a lower count.",
    "- Mocks or doubles only at the boundaries the test's contract entry names.",
    "",
]


def cc_command(run: Run, phase: str) -> str:
    """The hand-over of one FIX- or IMPROVE- phase to the step that writes tests (§3.6.3 item 6)."""
    return (f"Run deploy-testing-forces' repair-one-test step on phase {phase} of "
            f"{(run.folder / CC_CONTRACT).as_posix()}")


def gate(run: Run) -> str:
    return gate_command(ENTRY_POINT, run.folder)


def _fix_phase(run: Run, test_id: str, fix: dict) -> list[str]:
    test = run.test(test_id)
    diagnosis = read_json(run.folder / fix["diagnosis"])
    lines = [
        f"## Phase FIX-{test_id}",
        "",
        f"Source ref: PTM-FIX-{test_id} (audited diagnosis `{fix['diagnosis']}`)",
        "",
        "- Entry gate: none.",
        f"- Work list: fix the test `{test['test_name']}` in `{test['test_file']}` so it matches its unchanged",
        "  contract entry and passes on the real code:",
        f"  - Diagnosis: {diagnosis['fix']}",
        f"  - Evidence: {diagnosis['evidence']}",
        f"  - Spec: {diagnosis['spec_source']}",
        f"  - Given: {test['given']}",
        f"  - When: {test['when']}",
        "  - Then (assert each):",
    ]
    lines += [f"    - {outcome}" for outcome in test["then"]]
    lines += ["  - It must defeat these gaming implementations:"] + [f"    - {g}" for g in test["anti_gaming"]]
    lines += _entry_lines(run, test)
    if fix.get("findings"):
        lines += ["  - Review findings to fix in this round:"]
        lines += [f"    - [{f['severity']}] {f['issue']} (evidence: {f['evidence']})" for f in fix["findings"]]
    lines += _reply_lines(fix)
    return lines + ["", f"- Exit gate: `{gate(run)} green-check {test_id}` exits 0.", ""]


def _reply_lines(record: dict) -> list[str]:
    """The Architect's round-8 reply, when `resume --reply` gave one: it directs this round's fix and
    never changes an expected value (CODE_COMMANDER_CONTRACT_V3.2 §3.6.3 item 4, §3.6.1)."""
    reply = record.get("reply")
    if not reply:
        return []
    return [f"  - The Architect's reply to round 8 directs this fix (`{reply['file']}`), keeping every expected value:",
            f"    - {reply['text']}"]


def _entry_lines(run: Run, test: dict) -> list[str]:
    """The rest of the test's contract entry, which check-test holds the fixed test to."""
    lines = [f"  - Seam: {test['seam']}",
             f"  - It reaches the code {'inside' if test['in_process'] else 'outside'} the pytest process.",
             "  - Production symbols it calls (never change them):"]
    lines += [f"    - `{s['path']}` :: `{s['symbol']}`: `{s['signature']}`" for s in test["stubs"]]
    for key, label in (("fixtures", "Fixtures"), ("doubles", "Test doubles (boundaries only)")):
        if test.get(key):
            lines += [f"  - {label}:"] + [f"    - {v}" for v in test[key]]
    if test.get("expected_kills"):
        lines += ["  - Keep the assertions that kill these mutants:"]
        lines += [f"    - in `{k['symbol']}` ({k['operator']}): {k['mutation']} (killed by: {k['killed_by']})"
                  for k in test["expected_kills"]]
    elif test.get("no_kill_reason"):
        lines += [f"  - No mutant is reachable through this test: {test['no_kill_reason']}"]
    lines += [f"  - The full entry is test `{test['id']}` in `{(run.folder / 'contract.json').as_posix()}`."]
    return lines


def _improve_phase(run: Run, item: str, record: dict) -> list[str]:
    design = read_json(run.folder / record["design"])
    gremlin = item.partition("@")[0]
    mutant = next(m for m in read_json(run.folder / "mutants.json")["mutants"] if m["id"] == gremlin)
    lines = [f"## Phase IMPROVE-{item}", "", f"Source ref: PTM-IMPROVE-{item} (audited design `{record['design']}`)",
             "", "- Entry gate: none."]
    where = f"`{mutant['file']}` line {mutant['line']} ({mutant['operator']}: {mutant['description']})"
    if design["action"] == "strengthen":
        test = run.test(design["strengthen"])
        lines += [f"- Work list: strengthen the test `{test['test_name']}` in `{test['test_file']}` so it kills the",
                  f"  mutant {gremlin} at {where}. Keep every assertion it has; add (assert each):"]
        lines += [f"    - {outcome}" for outcome in design["added_then"]]
    else:
        lines += [f"- Work list: write the new test `{design['test_name']}` in `{design['test_file']}` that kills the",
                  f"  mutant {gremlin} at {where}: {design['title']}.",
                  f"  - Seam: {design['seam']}", f"  - Given: {design['given']}", f"  - When: {design['when']}",
                  "  - Then (assert each):"]
        lines += [f"    - {outcome}" for outcome in design["then"]]
        lines += ["  - It must defeat these gaming implementations:"] + [f"    - {g}" for g in design["anti_gaming"]]
        lines += [f"  - It reaches the code {'inside' if design['in_process'] else 'outside'} the pytest process."]
    lines += [f"  - The assertion that fails on this mutant: {design['killed_by']}",
              f"  - After this gate the run itself proves the mutant killed (`prove {item}`, one targeted",
              "    Gremlins session inside `advance`); never run it yourself."]
    if record.get("findings"):
        lines += ["  - Review findings to fix in this round:"]
        lines += [f"    - [{f['severity']}] {f['issue']} (evidence: {f['evidence']})" for f in record["findings"]]
    lines += _reply_lines(record)
    return lines + ["", f"- Exit gate: `{gate(run)} improve-check {item}` exits 0.", ""]


def render_cc_contract(run: Run) -> None:
    lines = [f"# Test-fix contract: execute-testing-forces run `{run.state['run_id']}`", "",
             "Generated by ptm_run.py from the run's state; never edit it by hand.", ""] + SCOPE
    for test_id, fix in run.state.get("fixes", {}).items():
        lines += _fix_phase(run, test_id, fix)
    for item, record in run.state.get("improvement", {}).items():
        if record.get("design"):
            lines += _improve_phase(run, item, record)
    (run.folder / CC_CONTRACT).write_text("\n".join(lines), encoding="utf-8")
