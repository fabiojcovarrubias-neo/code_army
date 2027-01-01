"""The hook rules of a testing-skills run: mode, handoffs, skill commands and test writes.

INTENT: Hold, at the tool call, the rules that make the testing skills the run's proof provider:
    no implementer before `deploy-testing-forces` is DONE, handoffs that name registered tests,
    repair rounds counted from built units, the proof author only after the fallback approval,
    tests written only by `deploy-testing-forces`, tests run only through
    `execute-testing-forces`, and the skills probed before the run starts.
OWNS: The run's mode (testing skills until a recorded fallback approval) and what an approving
    answer grants (`fallback-approval`; `entry-approval` for the entries it names); the
    implementer, proof-author, diagnoser and pair-auditor handoff gate (the diagnoser: an
    approved fallback's `diagnose-failed-proof` present; the auditor: its round named); the
    unit-built record; the pair-evaluator start gate; the coordinator's and the implementer's
    skill-command gates (the probe and the probed script, `--run`, the checkpoint run, one
    first deploy and the scoped run's authority, the repair-one-test call); the expectation-append
    gate; the skill-folder, test-file and deploy-registered-file write gates, and the deploy
    author's edit window.
INPUTS: Tool calls and agent results read by `host_events`; the run's ledger and expectation
    log; the skills' run folders read by `skill_runs`; the registration of `skill_records`.
OUTPUTS: Denials (`deny`) or None; ledger rows `fallback-approval`, `entry-approval`,
    `unit-built`, `implementer-launch`, `skill-run`, `probe`, `checkpoint-run`, `step-open`
    (through `skill_records`) and, through `repair_cycle`, the rounds the gates spend.
INVARIANTS: A handoff is either denied whole or every round it names is counted. Every context
    but the completion auditor calls a skill directly, one command per tool call, never through
    a shell variable, substitution or `bash -c`. The coordinator names its own execute folder on
    every command but `init`, so an implementer's checkpoint run never stands in for it; the
    implementer names only its own, and none after an approved fallback; the skills' own agents
    run only reads and checks. The coordinator never appends an expectation row for a test the
    hook registers. Its skill commands run through Bash, the only command tool whose outcome the
    hook records, and after a passed probe only the probed scripts; repair-test needs
    `--design`; options are read as the skill reads them. The whole scope is deployed once, or a
    slice's run starts scoped over the finished tests (`slice_start` decides, probed each time);
    after that DONE a scoped run over it changes a registered entry only with the Architect's
    approval naming it. The deploy author edits a registered file only while one of the run's
    deploy runs is in a step that writes tests.
ASSUMES: Code Commander drives the skills from the main conversation (Appendix A); the handoff
    conventions `TEST: <id>` (testing skills), `CLAIM: <source-ref>` (fallback) and
    `FIX-DIGEST: <sha256>`, one per line, stated in the code-commander skill.
EXCLUDES: Round numbering and the pair (`repair_cycle`); event shapes (`host_events`); what
    a skill's command leaves (`skill_records`); the routes of the skills' stops (`stop_routes`);
    the first deploy's rules (`slice_start`); the skills' own gates; the audit re-run and the
    audit key (§11.3, §11.7).
SOURCE_OF_TRUTH: CODE_COMMANDER_CONTRACT_V3.2.md §3.6.1, §3.6.2, §3.7, §11.1, §11.7, §11.8,
    §12.8; CC3-28, CC3-30, CC3-31, CC3-33, CC3-34, CC3-36, CC3-40;
    cc-slicing/slice_run_start.md SS-13, SS-14; §10 rows "Operational budgets",
    "Expectation freeze", "Proof before implementation", "Fallback gate", "Test-change route",
    "Mutation report record", "Code only where tests exist", "Checkpoint isolation", "Fallback
    scope".
"""

from __future__ import annotations

from pathlib import Path

from tools.code_commander import repair_cycle, skill_probe, skill_records, skill_runs, stop_routes
from tools.code_commander.host_events import AgentResult, Spawn, ToolCall
from tools.code_commander.run_state import (
    ActiveRun,
    append_ledger,
    load_run_file,
    rows_of_kind,
    shipped_file,
)
from tools.code_commander.skill_records import (
    ENTRY_CHANGE_QUESTION,
    approval_denial,
    deploy_registered_files,
    deploy_rows,
    registered_tests,
    relative,
)
from tools.code_commander.slice_start import NEW, NEW_OUTSIDE, first_deploy_denial, is_scoped_start

IMPLEMENTER = "cc-implementer"
PROOF_AUTHOR = "cc-proof-author"
DEPLOY_AUTHOR = "lt-author"
PAIR_EVALUATOR = "cc-pair-evaluator"
DIAGNOSER = "cc-diagnoser"
# The fallback's diagnosis skill, looked for only once the fallback is approved (§12.8).
DIAGNOSIS_SKILL = Path(".claude") / "skills" / "diagnose-failed-proof" / "SKILL.md"
REPAIR_PHASES = frozenset({"REPAIRING_PRODUCTION", "REPAIRING_VERIFIER"})
# The deploy phases whose author writes tests: a scoped run's WRITE, a repair round's REPAIR.
TEST_WRITING_PHASES = frozenset({"WRITE", "REPAIR"})
FALLBACK_KIND = "fallback-approval"
CHECKPOINT_KIND = "checkpoint-run"
FALLBACK_QUESTION_KIND = "fallback"
# The contexts allowed to drive a testing skill: the coordinator, the implementer's checkpoint
# run (gated below) and the skills' own agents; never the pair, diagnoser or auditors.
SKILL_AGENT_PREFIXES = ("lt-", "ptm-")
# The only subcommands the skills' own agents run: reads and checks of their own round.
SKILL_AGENT_COMMANDS = frozenset({"check", "check-test", "gate", "digest", "status",
                                  "capabilities"})
COMPLETION_AUDITOR = "cc-completion-auditor"  # limited to its allowlist by `claude_hook`


def deny(reason: str) -> dict:
    """Return a PreToolUse denial."""
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                   "permissionDecisionReason": f"Code Commander: {reason}"}}


def claims_of(question: dict) -> str:
    """Return what an answer row records a question names: a round-8 question's claims, or the
    digest of the open questions an open-questions question puts."""
    if question.get("kind") == stop_routes.OPEN_QUESTIONS_KIND:
        return stop_routes.questions_digest(question.get("questions"))
    claims = question.get("claims")
    return ",".join(sorted(map(str, claims))) if isinstance(claims, list) else ""


def record_approval(run: ActiveRun, question: dict) -> None:
    """Record what an approving answer grants: the fallback, or the change of the entries an
    entry-change question names; any other approving answer grants neither."""
    kind = str(question.get("kind", ""))
    if kind == FALLBACK_QUESTION_KIND:
        append_ledger(run, FALLBACK_KIND, writer="human",
                      evidence="the Architect approved the fallback (§3.6.2)")
    elif kind == ENTRY_CHANGE_QUESTION and isinstance(question.get("entries"), list):
        append_ledger(run, skill_records.ENTRY_APPROVAL, writer="human", question=kind,
                      claim=",".join(sorted(map(str, question["entries"]))))


def fallback_approved(run: ActiveRun) -> bool:
    """Return whether the Architect approved the fallback; from then on it is a fallback run."""
    return bool(rows_of_kind(run, FALLBACK_KIND))


# --- Implementer returns (§3.6.1: a unit is built when its handoff returned) --------------------


def built_tests(run: ActiveRun) -> set[str]:
    return {row.get("claim", "") for row in rows_of_kind(run, "unit-built")}


def record_implementer_result(result: AgentResult, run: ActiveRun) -> None:
    """Mark a finished implementer's tests built; remember a launched one's tests by agent id."""
    if result.agent_type != IMPLEMENTER:
        return
    tests = repair_cycle.lines(result.prompt, "TEST")
    if result.finished:
        _mark_built(run, tests)
    elif result.launched and result.agent_id:
        for test_id in tests:
            append_ledger(run, "implementer-launch", claim=test_id, evidence=result.agent_id)


def record_subagent_stop(agent_id: str, agent_type: str, run: ActiveRun) -> None:
    """Mark the tests of a background implementer built when its SubagentStop arrives."""
    if agent_type != IMPLEMENTER or not agent_id:
        return
    launches = rows_of_kind(run, "implementer-launch")
    _mark_built(run, [row["claim"] for row in launches if row.get("evidence") == agent_id])


def _mark_built(run: ActiveRun, tests: list[str]) -> None:
    built = built_tests(run)
    for test_id in tests:
        if test_id not in built:
            append_ledger(run, "unit-built", claim=test_id)
            built.add(test_id)


# --- Handoffs (§11.8 item 1, CC3-36, CC3-30, CC3-33) ------------------------------------------


def handoff_gate(call: ToolCall, run: ActiveRun) -> dict | None:
    """Gate a handoff to the implementer, the proof author, the diagnoser or the pair auditor."""
    spawn = call.spawn
    if spawn is not None and spawn.agent_type == DIAGNOSER:
        return diagnosis_skill_denial(run)
    if spawn is not None and spawn.agent_type == repair_cycle.PAIR_AUDITOR:
        reason = repair_cycle.auditor_prompt_denial(spawn.prompt)
        return None if reason is None else deny(reason)
    if spawn is None or spawn.agent_type not in (IMPLEMENTER, PROOF_AUTHOR):
        return None
    if fallback_approved(run):
        return _fallback_handoff_gate(spawn, run)
    if spawn.agent_type == PROOF_AUTHOR:
        return deny("the proof author is used only after the Architect approves the fallback "
                    "question (§3.6.2, §11.8); ask it only for a testing skill's compatibility "
                    "crash or error.")
    return _unit_handoff_gate(spawn, run)


def diagnosis_skill_denial(run: ActiveRun) -> dict | None:
    """Deny the diagnoser while an approved fallback's `diagnose-failed-proof` is missing; a
    testing-skills run never looks for it (§3.7, §12.8, ruled 2026-12-20 17:47)."""
    places = (run.root / DIAGNOSIS_SKILL, shipped_file(*DIAGNOSIS_SKILL.parts[1:]))
    if not fallback_approved(run) or any(path.is_file() for path in places):
        return None
    return deny("the fallback is approved but the skill `diagnose-failed-proof` "
                f"({DIAGNOSIS_SKILL.as_posix()}) is missing: record the run BLOCKED, naming it, "
                "with a short explanation to the Architect (§3.7, §12.8).")


def _unit_handoff_gate(spawn: Spawn, run: ActiveRun) -> dict | None:
    if not rows_of_kind(run, "deploy-done"):
        return deny("no implementer starts before deploy-testing-forces is DONE for the whole "
                    "scope (CC3-30, CC3-36).")
    if (unasked := stop_routes.open_questions_denial(run)) is not None:
        return deny(unasked)
    stop_routes.record_final_failures(run)
    tests = repair_cycle.lines(spawn.prompt, "TEST")
    unknown = sorted(set(tests) - registered_tests(run))
    if not tests or unknown:
        return deny("an implementer handoff names its tests, each on a `TEST: <id>` line, and "
                    "only ids of the registered test_contract.json (CC3-36); unknown: "
                    f"{', '.join(unknown) or 'none named'}.")
    built = built_tests(run)
    return repair_round_gate(run, [t for t in tests if t in built], spawn)


def _fallback_handoff_gate(spawn: Spawn, run: ActiveRun) -> dict | None:
    if load_run_file(run).get("phase") not in REPAIR_PHASES:
        return None
    claims = repair_cycle.lines(spawn.prompt, "CLAIM")
    inventory = inventory_references(run)
    unknown = sorted(set(claims) - inventory)
    if not claims or unknown:
        return deny("a repair handoff names each claim it repairs on a `CLAIM: <source-ref>` "
                    f"line of the run's inventory; unknown: {', '.join(unknown) or 'none'}.")
    return repair_round_gate(run, claims, spawn)


def inventory_references(run: ActiveRun) -> set[str]:
    """Return the source references of the run's inventory entries."""
    inventory = load_run_file(run).get("inventory") or []
    return {str(entry.get("source_ref", "")) for entry in inventory if isinstance(entry, dict)}


def known_claims(run: ActiveRun) -> set[str]:
    """Return the claims a pair may work on: registered tests, or inventory references."""
    if fallback_approved(run):  # a test's test-fix rounds still run their pairs (§11.8 item 1)
        return inventory_references(run) | registered_tests(run)
    return registered_tests(run)


def repair_round_gate(run: ActiveRun, claims: list[str], spawn: Spawn) -> dict | None:
    """Deny the handoff if any claim's round may not be spent; else spend one round each."""
    if len(set(claims)) != len(claims):
        return deny("a handoff names each claim once, so each named round is counted once "
                    "(§11.8).")
    digests = repair_cycle.lines(spawn.prompt, "FIX-DIGEST")
    reason = repair_cycle.spend_rounds(run, claims, repair_cycle.REPAIR, digests,
                                       spawn.agent_type)
    return None if reason is None else deny(reason)


def evaluator_gate(call: ToolCall, run: ActiveRun) -> dict | None:
    """Gate a `cc-pair-evaluator` start (§11.8 item 1)."""
    if call.spawn is None or call.spawn.agent_type != PAIR_EVALUATOR:
        return None
    reason = repair_cycle.evaluator_denial(run, call.spawn.prompt, known_claims(run))
    return None if reason is None else deny(reason)


# --- Bash gates (CC3-31, CC3-40, §3.6.2 fallback scope, the test-fix ladder) --------------------


def bash_gate(call: ToolCall, run: ActiveRun) -> dict | None:
    """Apply the implementer's and the coordinator's testing-skill rules to a command."""
    if call.actor.agent_type == COMPLETION_AUDITOR:
        return None  # limited to its recorded proof commands by `claude_hook.auditor_gate`
    if skill_runs.hides_a_skill_call(call.command):
        return deny("run each testing-skill command directly, never through a shell variable, "
                    "`bash -c` or a substitution, so the hook reads what the skill runs (§11.8).")
    if len(skill_runs.skill_commands(call.command)) > 1:
        return deny("run one testing-skill command per tool call, so a denied call spends no "
                    "round (§4.3, §11.8).")
    if call.actor.agent_type == IMPLEMENTER:
        return _implementer_bash_gate(call, run)
    if not call.actor.is_coordinator:
        return _other_context_skill_gate(call)
    for skill_call in skill_runs.skill_commands(call.command):
        refusal = _coordinator_skill_gate(call, skill_call, run)
        if refusal is not None:
            return refusal
    return None


def _other_context_skill_gate(call: ToolCall) -> dict | None:
    """Deny a testing skill's command to any other context, but its own agents' reads and
    checks and the completion auditor's allowlisted re-run (§11.7, §11.8)."""
    own_agent = call.actor.agent_type.startswith(SKILL_AGENT_PREFIXES)
    if any(not own_agent or skill_call.subcommand not in SKILL_AGENT_COMMANDS
           for skill_call in skill_runs.skill_commands(call.command)):
        return deny("only Code Commander drives the testing skills (and the implementer its own "
                    "checkpoint run); report what to run instead (§3.6.1, §11.8).")
    return None


def _implementer_bash_gate(call: ToolCall, run: ActiveRun) -> dict | None:
    if fallback_approved(run):  # §3.6.2: the map's own runners; no testing skill at all
        if skill_runs.skill_commands(call.command):
            return deny("after an approved fallback the implementer drives no testing skill "
                        "(§3.6.2, §10 Fallback scope).")
        return None
    if skill_runs.runs_tests_directly(call.command):
        return deny("the implementer tests only through execute-testing-forces, in a "
                    "checkpoint run of its own (CC3-31, CC3-40).")
    for skill_call in skill_runs.skill_commands(call.command):
        if skill_call.script == skill_runs.DEPLOY_SCRIPT:
            return deny("tests are written only by deploy-testing-forces; the implementer never "
                        "drives it (§11.1).")
        if not _own_checkpoint_folder(run, skill_call):
            return deny("a checkpoint run names its own run folder with `--run`, never one of "
                        "Code Commander's skill runs (CC3-40).")
        if skill_call.subcommand == "init":
            return _checkpoint_init_gate(run, skill_call)
        if (ended := stop_routes.checkpoint_stop_denial(run, skill_call)) is not None:
            return deny(ended)
    return None


def _checkpoint_init_gate(run: ActiveRun, skill_call: skill_runs.SkillCommand) -> dict | None:
    """Deny an implementer's run that is no checkpoint run; remember its folder (CC3-40)."""
    if not skill_call.has("--checkpoint-run"):
        return deny("the implementer's execute-testing-forces run is a checkpoint run: "
                    "`ptm_run.py init <own id> --checkpoint-run` (CC3-40).")
    folder = skill_runs.run_folder(run.root, skill_call)
    append_ledger(run, CHECKPOINT_KIND, claim=relative(run, folder) or str(folder))
    return None


def _own_checkpoint_folder(run: ActiveRun, skill_call: skill_runs.SkillCommand) -> bool:
    """Return whether an implementer's skill call names a run folder that is not the
    coordinator's: `init <id>` or `--run`, never the skill's current pointer."""
    if not skill_call.run_folder and skill_call.subcommand != "init":
        return False
    folder = skill_runs.run_folder(run.root, skill_call)
    coordinator_folders = {row.get("claim") for row in rows_of_kind(run, "skill-run")}
    return folder is not None and relative(run, folder) not in coordinator_folders


def _coordinator_skill_gate(call: ToolCall, skill_call: skill_runs.SkillCommand,
                            run: ActiveRun) -> dict | None:
    if call.tool != "Bash":
        return deny("drive the testing skills through the Bash tool: the hook records a skill "
                    "command's outcome only from Bash (§11.8).")
    unprobed = _probed_script_gate(skill_call, run)
    if unprobed is not None:
        return unprobed
    if skill_call.script == skill_runs.EXECUTE_SCRIPT:
        return _coordinator_execute_gate(skill_call, run)
    if skill_call.subcommand == "repair-test":
        return repair_test_gate(skill_call, run)
    if skill_call.subcommand != "init":
        return None
    probe = None if fallback_approved(run) else probe_gate(skill_call, run)
    return probe or _deploy_init_gate(skill_call, run)


def _script(skill_call: skill_runs.SkillCommand, run: ActiveRun) -> Path:
    script = Path(skill_call.script_path)
    return (script if script.is_absolute() else run.root / script).resolve()


def _probed_script_gate(skill_call: skill_runs.SkillCommand, run: ActiveRun) -> dict | None:
    """Deny a skill command whose script is not the one the passed probe asked (CC3-37)."""
    passed = [row for row in rows_of_kind(run, "probe") if row.get("verdict") == "PASS"]
    if not passed:
        return None
    probed = Path(passed[-1].get("evidence", ""))
    allowed = {probed.resolve(), skill_probe.execute_script(probed).resolve()}
    if _script(skill_call, run) in allowed:
        return None
    return deny(f"{skill_call.script_path} is not the testing skill the run probed ({probed}); "
                "drive the probed skills only (CC3-37).")


def _deploy_init_gate(skill_call: skill_runs.SkillCommand, run: ActiveRun) -> dict | None:
    """Allow the run's first deploy by the rules of `slice_start`, and after its DONE only a scoped
    run the Architect authorised."""
    options = ("--scope", "--entries", "--spec", "--python")
    if skill_call.abbreviates(*options) or skill_call.repeats(*options):
        return deny("write `--scope`, `--entries`, `--spec` and `--python` once each and in "
                    "full on a deploy `init`, so the hook reads what the skill reads (§11.1).")
    scope = skill_call.flag("--scope")
    entries = skill_records.entry_ids(skill_call.flag("--entries"))
    if not rows_of_kind(run, "deploy-done"):
        refusal = first_deploy_denial(run, scope, entries, approval_denial)
        return None if refusal is None else deny(refusal)
    if not scope:
        return deny("the whole scope is deployed once; a new or changed entry is written by a "
                    "scoped deploy run (`--scope`, `--entries`) (§3.6.1).")
    registered = skill_records.registered_contract(run)
    if registered is None or (run.root / scope).resolve() != registered.parent.resolve():
        return deny(f"a scoped deploy run scopes the run's registered deploy run, not {scope} "
                    "(§3.6.1).")
    refusal = approval_denial(run, entries & registered_tests(run)) or (
        NEW_OUTSIDE if NEW in entries else None)
    if refusal is not None:
        return deny(refusal)
    skill_records.record_step_open(run)
    return None


def probe_gate(skill_call: skill_runs.SkillCommand, run: ActiveRun) -> dict | None:
    """Probe the skill changes of §3.6.3 before the run's deploy starts, until they pass; before a
    slice's scoped start each time, for what only it needs too (SS-14)."""
    slice_start = is_scoped_start(run, skill_call.flag("--scope"))
    if not slice_start and any(row.get("verdict") == "PASS" for row in rows_of_kind(run, "probe")):
        return None
    script = Path(skill_call.script_path)
    missing = skill_probe.missing_capabilities(
        script if script.is_absolute() else run.root / script, slice_start)
    append_ledger(run, "probe", verdict="FAIL" if missing else "PASS",
                  evidence=" ".join(missing) or _script(skill_call, run).as_posix())
    if not missing:
        return None
    return deny("the testing skills lack changes this run relies on (§3.6.3, CC3-37): "
                f"{', '.join(missing)}. The run does not start: write phase BLOCKED with a "
                "`blocker` that names them for the Architect, conceptually, in at most 150 words.")


def _coordinator_execute_gate(skill_call: skill_runs.SkillCommand, run: ActiveRun) -> dict | None:
    if fallback_approved(run):
        return deny("after an approved fallback no step runs execute-testing-forces; final "
                    "verification and the audit use the map (§3.6.2).")
    if skill_call.subcommand != "init" and not skill_call.run_folder:
        return deny("name your execute-testing-forces run folder with `--run`: an implementer's "
                    "checkpoint run moves the skill's current pointer (CC3-40).")
    folder = skill_runs.run_folder(run.root, skill_call)
    folder_rel = relative(run, folder) if folder is not None else None
    if folder_rel in {row.get("claim") for row in rows_of_kind(run, CHECKPOINT_KIND)}:
        return deny(f"{folder_rel} is an implementer's checkpoint run; it moves no state of "
                    "Code Commander's skill runs (CC3-40).")
    if folder_rel and folder_rel not in {r.get("claim") for r in rows_of_kind(run, "skill-run")}:
        append_ledger(run, "skill-run", claim=folder_rel)
    refusal = (stop_routes.final_run_denial(skill_call, run, folder_rel)
               or stop_routes.adjudication_denial(skill_call, run, folder)
               or stop_routes.undecided_resume_denial(skill_call, run, folder))
    return None if refusal is None else deny(refusal)


def expectation_append_gate(written_rows: list[str], run: ActiveRun) -> dict | None:
    """Deny the coordinator an expectation row of the hook's testing-skills shape (§11.1)."""
    hook_claims = set(deploy_rows(run)) | registered_tests(run)
    for row in written_rows:
        fields = row.replace("\\", "/").split("\t")
        if len(fields) > 3 and (skill_runs.in_skill_folder(fields[3]) or fields[2] in hook_claims):
            return deny("in a testing-skills run the hook alone appends the rows of tests "
                        "deploy-testing-forces wrote (§3.6.2, §11.1).")
    return None


def repair_test_gate(skill_call: skill_runs.SkillCommand, run: ActiveRun) -> dict | None:
    """Gate a call of the repair-one-test step: a registered test, its test-fix round counted."""
    arguments = skill_call.positionals()
    test_id = arguments[0] if arguments else ""
    options = ("--design", "--fix-digest", "--improve")
    if skill_call.abbreviates(*options) or skill_call.repeats(*options):
        return deny("write `--design`, `--fix-digest` and `--improve` once each and in full on "
                    "repair-test, so the hook reads what the skill reads (CC3-39).")
    if not skill_call.flag("--design"):
        return deny("repair-test needs `--design <file>`, the designed fix (§3.6.1).")
    if skill_call.has("--improve"):
        return _improvement_gate(test_id, run)
    if test_id not in registered_tests(run):
        return deny("repair-test names a test of the registered test_contract.json; "
                    f"{test_id or 'none'} is not one (§11.8).")
    digest = skill_call.flag("--fix-digest")
    reason = repair_cycle.spend_rounds(run, [test_id], repair_cycle.TEST_FIX, [digest or ""],
                                       "repair-one-test")
    if reason is not None:
        return deny(reason)
    skill_records.record_step_open(run)
    return None


def _improvement_gate(test_id: str, run: ActiveRun) -> dict | None:
    """A suite improvement adds a new entry; it counts no test-fix round (§3.6.1)."""
    if not test_id or test_id in registered_tests(run):
        return deny("a suite improvement (`--improve`) names a new test id, not one of the "
                    f"registered test_contract.json; {test_id or 'none'} is taken (§3.6.1).")
    skill_records.record_step_open(run)
    return None


# --- File gates (§11.1, §11.7, Appendix A "Test writing and running") ---------------------------


def deploy_step_edit(call: ToolCall, run: ActiveRun, relative_path: str) -> bool:
    """Return whether an edit of a deploy-registered file is the deploy author's, while one of
    the run's deploy runs is in a step that writes tests (§3.6.1, §10 Test-change route)."""
    if call.actor.agent_type != DEPLOY_AUTHOR:
        return False
    if relative_path not in deploy_registered_files(run):
        return False
    return any(skill_runs.phase(folder) in TEST_WRITING_PHASES
               for folder in skill_records.deploy_folders(run))


def write_gate(call: ToolCall, run: ActiveRun, relative_path: str) -> dict | None:
    """Deny file edits the testing skills own: their run folders and the tests."""
    agent = call.actor.agent_type
    if skill_runs.in_skill_folder(relative_path) and (call.actor.is_coordinator
                                                      or agent == IMPLEMENTER):
        return deny(f"{relative_path} is in a testing skill's run folder; only the skills write "
                    "there (§11.7).")
    if relative_path in deploy_registered_files(run) and agent != DEPLOY_AUTHOR:
        return deny(f"{relative_path} was written by deploy-testing-forces; only its own steps "
                    "change it (§3.6.1, CC3-34).")
    if agent == IMPLEMENTER and not fallback_approved(run) and skill_runs.is_test_file(
            relative_path):
        return deny(f"the implementer never edits or adds a test ({relative_path}); tests are "
                    "written only by deploy-testing-forces (§11.1).")
    return None
