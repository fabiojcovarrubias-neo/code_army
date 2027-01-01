"""The FINAL phase: one last checkpoint, one last Gremlins session per group, and the report.

INTENT: End a run only on evidence valid for the files now: every contract and added test green
    (rerun only when stale or unmeasured), every mutant row reused when its covering tests are
    unchanged and rerun otherwise, the comparison recomputed, and every mutant that was killed
    before and is no longer killed listed as `regressed`.
OWNS: The FINAL steps (`checkpoint`, `sessions`); reusing the checkpoint when no test is stale and
    every test's lines are measured; per group, the rows to rerun (ptm_affected.stale_cells over the
    tests' digests and the lines each test covers now) and their one targeted session; the final
    mutant table; regressions against the
    last accepted `mutants.json`; the unmutated lines (production statements the run's tests ran
    that carry no gremlin); the tests that never ran the code they claim to test (D27);
    `tests_without_kills`; `report.json` (with ptm_compare's
    `improvement_scope` and `out_of_scope_survivors`, `closed_unspecified`, `closed_permitted_by_spec`
    (D24), `spec_amendments` and `adjudications`)
    and the printed
    summary; the move to DONE.
INPUTS: A run (ptm_run.Run) in phase FINAL; `mutants.json`, `comparison.json`, `defects.json` and
    state `fixes`, `improvement`, `comparison`.
OUTPUTS: `gremlins/classes-final-<group>.json`, `mutants-final.json`, `report.json` (its
    `improvement_scope` is the run's scope as ptm_compare reads it, so a corrupt value refuses
    FINAL); next-action text and the summary; GateError on a refusal.
INVARIANTS: FINAL runs only on the code recorded at INIT. A red final checkpoint is a refused
    attempt (FAILURE_CAP) before it goes to DIAGNOSIS. `regressed` also lists an accepted
    improvement whose test no longer kills its gremlin. The report's score is killed / (killed +
    survived + permitted_by_spec): a `permitted_by_spec` closure is counted apart from killed and
    survived and never raises the score (D24); timeout and invalid mutants are
    reported together as unresolved, pardoned ones apart; Gremlins' `percentage` is never used
    (F4). A red test in the checkpoint goes to DIAGNOSIS, never into the report as passing.
    `runs` sums the run log by phase and never decides anything.
    `unmutated_lines` comes from the final checkpoint's coverage of the INIT code only (refused
    otherwise), counts only lines a test ran while it ran (import- and collection-time lines are
    excluded there, never from deps: SESSION_RULINGS §7-§8.2, schema D12), is sorted by file and line,
    and never blocks the run. An in-process test with no
    measurement covers every mutant now; `unmeasured_tests` lists the tests the final coverage has
    no measurement of, in id order, and never blocks the run (schema D23). `tests_without_kills` is
    evidence only, never a deletion. Under the scope `risk` every item closed as `unspecified` is
    listed in `closed_unspecified` and counted in the summary: a spec gap for the human. Under
    `all` FINAL never starts with an open spec gap (it goes back to the item loop, which stops at
    WAITING_SPEC), so `closed_unspecified` is `[]`. `spec_amendments` reports state's list.
EXCLUDES: Sessions, purges and classification (ptm_gremlins.py, ptm_mutation.py); the green runs
    (ptm_baseline.py); the comparison rules (ptm_compare.py).
DEPENDS_ON: ptm_affected.py, ptm_depmap.py; ptm_baseline.py (reached_lines, production_files),
    ptm_checkpoint.py (run_checkpoint, stale_tests),
ptm_compare.py (statement_starts,
    statements_of, _claimed_node, _tree), ptm_diagnosis.py, ptm_gremlins.py, ptm_improve.py (back_to_spec_gaps),
    ptm_loop.py, ptm_mutation.py, ptm_spec_gaps.py (open_spec_gaps); tf_code_checks.py, tf_loop.py,
    tf_run.py of the testing-forces skill.
SOURCE_OF_TRUTH: design §2.7 and §3 `report.json`; §2.4 "Score"; references/schema.md D12
    (unmutated lines: requester decision of 2026-12-08 after live run split-bill-1, where spec rule
    6 had no mutation proof and the report did not say so); SPEC-parallel-by-default rev 2
    "FINAL", user stories 24, 25, 36 (`--full` reruns every row in the group's full session);
    D18 (lean-tests/1 report keys); D27 (the claims); D19 (the improvement scope and `closed_unspecified`:
    coordinator ruling D2 of 2026-12-14 for WP-all, superseded under `all` by D20: spec gaps).
"""

from __future__ import annotations

import ast
import json
import re
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING

from ptm_affected import stale_cells
from ptm_baseline import code_digest, production_files, reached_lines
from ptm_checkpoint import run_checkpoint, stale_tests
from ptm_chosen import chosen_report, chosen_summary, session_targets, uncaught
from ptm_compare import (
    FUNCTION_NODES,
    _claimed_node,
    _tree,
    compare,
    improvement_scope,
    out_of_scope_survivors,
    statement_starts,
    statements_of,
)
from ptm_depmap import measured, read_depmap, test_digests
from ptm_diagnosis import start_diagnosis
from ptm_gremlins import Group, groups_of, id_order, merge_groups
from ptm_improve import NO_TEST, back_to_spec_gaps
from ptm_loop import DEFECTS, count_refusal, fail, next_action
from ptm_mutation import (
    Launch,
    launch_sessions,
    refuse_interrupted,
    session_rows,
    store_of,
    targeted_launch,
)
from ptm_spec_gaps import MUTANT_KEYS, open_spec_gaps
from tf_code_checks import _without_docstring
from tf_evidence import RUN_LOG, evidence_path, log_run
from tf_loop import read_json
from tf_run import write_json

NOT_RUN = "no line of it ran in the test's process or a measured child"
# a file that can start a process, whose coverage is lost when it drops the environment or is killed
STARTS_PROCESS = re.compile(r"subprocess|multiprocessing|ProcessPool|pexpect|xprocess"
                            r"|os\.(system|popen|spawn|posix_spawn|fork|exec|startfile)")

if TYPE_CHECKING:
    from ptm_run import Run


def advance_final(run: Run) -> str:
    """The checkpoint; then every group's final rows at once, each pending group's session in
    parallel (ptm_concurrent.py); then the report."""
    if code_digest(run) != run.state["code_sha256"]:
        fail(run, "the production-code digest changed since INIT; FINAL classifies only that code (F16)")
    if open_spec_gaps(run):
        return back_to_spec_gaps(run)
    if run.state["step"] == "checkpoint":
        return _final_checkpoint(run)
    tests = run.tests()
    pending = [g for g in groups_of(tests) if g.key not in run.state["final_done"]]
    if not pending:
        return finish(run)
    plans = [_final_plan(run, group, tests) for group in pending]
    launched = [p for p in plans if p.launch is not None]
    results = launch_sessions(run, [p.launch for p in launched]) if launched else []
    by_key = {p.group.key: result for p, result in zip(launched, results)}
    skipped = next((number for number, report in results if report == {}), None)
    if skipped is not None:
        note = count_refusal(run, f"Gremlins skipped mutation testing in final session {skipped}")
        run.state.update(phase="BASELINE", step=None)
        run.save()
        return f"Gremlins skipped mutation testing in session {skipped}; back to BASELINE {note}.\n{next_action(run)}"
    lines = [_final_collect(run, plan, by_key.get(plan.group.key)) for plan in plans
             if plan.launch is None or by_key[plan.group.key][1]]
    refuse_interrupted(run, [p.launch for p in launched], results)
    return "\n".join(lines) + f"\nNext:\n{next_action(run)}"


def _final_checkpoint(run: Run) -> str:
    """The green checkpoint, rerun only when a test is stale or a test's lines are unmeasured."""
    tests = run.tests()
    if run.full or stale_tests(run, tests) or not measured(run.folder, [t["id"] for t in tests]):
        _, not_green = run_checkpoint(run, kind="final")
        if not_green:
            count_refusal(run, f"the final checkpoint is not green: {not_green}")
            start_diagnosis(run, not_green)
            return f"The final checkpoint is not green: {not_green}. Next:\n{next_action(run)}"
    else:
        _reuse_checkpoint(run, tests)
    run.state.update(step="sessions", final_done=[])
    run.save()
    return f"The final checkpoint is green. Next:\n{next_action(run)}"


def _reuse_checkpoint(run: Run, tests: list[dict]) -> None:
    """Every test green on unchanged files with measured lines: the record says so without a run."""
    run.state["checkpoint"] += 1
    record = {"kind": "final", "repeats": 0, "reused": True,
              "tests": {t["id"]: {"outcomes": [], "suite": "reused", "verdict": "green"} for t in tests}}
    write_json(run.folder / "runs" / f"checkpoint-{run.state['checkpoint']}.json", record)
    log_run(run.folder, kind="checkpoint", phase="FINAL", item="FINAL", ran=False,
            why="every test green and measured")


@dataclass
class FinalPlan:
    """One group's final rows: the accepted rows, the ones to rerun, and the session that reruns them
    (None when every row is reused)."""

    group: Group
    accepted: list[dict]
    stale: set[str]
    launch: Launch | None


def _final_plan(run: Run, group: Group, tests: list[dict]) -> FinalPlan:
    """Each accepted row whose covering tests are unchanged is reused; the rest are rerun in one
    session over their covering tests. Every row is rerun in the group's full session under `--full`,
    or when some mutant has no row in this group yet (a group an accepted test created)."""
    table = read_json(run.folder / "mutants.json")["mutants"]
    accepted = [dict({k: m[k] for k in ("id", "file", "line", "operator", "description")}, **m["groups"][group.key])
                for m in table if group.key in m["groups"]]
    in_group = [t for t in tests if t["id"] in group.nodes.values()]
    covering_now = _covering_now(run, accepted, in_group)
    # A group with no row for some mutant has nothing to reuse; an approved list may name no mutant at all.
    if run.state.get("chosen") != [] and (run.full or len(accepted) < len(table)):
        return FinalPlan(group, accepted, {r["id"] for r in accepted},
                         Launch(group, session_targets(run, tests), store_of(run, group.key), cache=True))
    digests = test_digests(run.project, in_group, run.state.get("deps", {}))
    stale = stale_cells({r["id"]: r for r in accepted}, digests, covering_now)
    if not stale:
        return FinalPlan(group, accepted, stale, None)
    nodes = _final_nodes(group, accepted, stale, covering_now)
    return FinalPlan(group, accepted, stale, targeted_launch(run, group, nodes, sorted(stale)))


def _final_collect(run: Run, plan: FinalPlan, result: tuple[int, dict] | None) -> str:
    """The group's rows: the reused accepted rows plus the session's rows of the stale ones."""
    number, kept = None, []
    if result is not None:
        number, report = result
        launch = plan.launch
        kept = session_rows(run, launch.group, number, report, f"final-{plan.group.key}-session-{number}",
                            store=launch.store, keep=None if launch.cache else partial(_is_stale, plan.stale))
        run.state.setdefault("final_sessions", []).append(number)
    rows = [r for r in plan.accepted if r["id"] not in plan.stale] + kept
    write_json(run.folder / "gremlins" / f"classes-final-{plan.group.key}.json", {"session": number, "rows": rows})
    log_run(run.folder, kind="final-rows", phase="FINAL", item=plan.group.key, ran=number is not None,
            session=number, mutants=sorted(plan.stale), reused=len(plan.accepted) - len(plan.stale),
            why="--full" if run.full else "covering tests changed or newly covering")
    run.state["final_done"].append(plan.group.key)
    run.save()
    how = f"session {number}" if number is not None else "no session: every row reused"
    return f"Final {plan.group.key} ({how}) holds {len(rows)} mutants."


def _final_nodes(group: Group, accepted: list[dict], stale: set[str],
                 covering_now: dict[str, set[str]]) -> dict[str, str]:
    """Every test that covered a stale row before or covers it now; the whole group for a row whose
    covering set is unknown (owner decision 2)."""
    wanted: set[str] = set()
    for row in accepted:
        if row["id"] in stale:
            wanted |= set(row["covering"] if row["covering"] is not None else group.nodes.values())
            wanted |= covering_now.get(row["id"], set())
    return {node: t for node, t in group.nodes.items() if t in wanted}


def _is_stale(stale: set[str], row: dict) -> bool:
    return row["id"] in stale


def _covering_now(run: Run, rows: list[dict], tests: list[dict]) -> dict[str, set[str]]:
    """Per mutant: the in-process tests whose measured lines include its line now, and every in-process
    test whose lines are unknown (None): it may run any line (schema D23)."""
    entries = read_depmap(run.folder)["tests"]
    covering: dict[str, set[str]] = {}
    for row in rows:
        for test in tests:
            lines = entries.get(test["id"], {}).get("lines")
            if test.get("in_process", True) and (lines is None or row["line"] in lines.get(row["file"], [])):
                covering.setdefault(row["id"], set()).add(test["id"])
    return covering


def mutation_counts(mutants: list[dict], permitted: frozenset[str] = frozenset()) -> dict:
    """The final table's counts. A survivor closed `permitted_by_spec` (its gremlin id in `permitted`)
    is counted apart, as neither killed nor survived, and stays in the score's denominator (D24)."""
    count = {c: sum(1 for m in mutants if m["class"] == c) for c in ("killed", "pardoned")}
    count["survived"] = sum(1 for m in mutants if m["class"] == "survived" and m["id"] not in permitted)
    count["permitted_by_spec"] = sum(1 for m in mutants if m["class"] == "survived" and m["id"] in permitted)
    unresolved = sum(1 for m in mutants if m["class"] in ("timeout", "invalid"))
    scored = count["killed"] + count["survived"] + count["permitted_by_spec"]
    return {**count, "unresolved": unresolved, "score": round(count["killed"] / scored, 4) if scored else 0.0}


def regressions(run: Run, accepted: dict[str, dict], final: list[dict]) -> list[str]:
    """Killed in the last accepted table and not now, plus every accepted improvement whose
    gremlin its test no longer kills (a later fix may have changed the accepted test)."""
    by_id = {m["id"]: m for m in final}
    lost = [m["id"] for m in final if accepted.get(m["id"], {}).get("class") == "killed" and m["class"] != "killed"]
    for item, record in run.state.get("improvement", {}).items():
        gremlin = item.partition("@")[0]
        if record.get("verdict_after") == "accepted" and gremlin in by_id \
                and record["test"] not in by_id[gremlin]["killed_by"] and gremlin not in lost:
            lost.append(gremlin)
    return lost


def unmutated_lines(run: Run, final: list[dict]) -> list[dict]:
    """The production statements the run's tests ran while running (test-time lines only; a def line run
    at import is no evidence) in the final checkpoint that carry no gremlin
    of the final table at all, by file and line: code with no mutation evidence. Gremlins 1.15.1
    has no operator for some guards (live run split-bill-1: `type(value) is not int`). Report only."""
    reached = {t: lines for t, lines in reached_lines(run, run.state["code_sha256"], test_time=True).items()
               if lines is not None}  # a `def` line run at import is no evidence of its body (SESSION_RULINGS §7)
    production = {f.relative_to(run.project).as_posix() for f in production_files(run)}
    ran = {rel for lines in reached.values() for rel in lines if rel in production}
    starts = {rel: statement_starts(run.project, rel) for rel in ran}
    executed = {(rel, line) for lines in reached.values() for rel, found in lines.items() if rel in ran
                for line in statements_of(starts[rel], found)}
    mutated = {(m["file"], line) for m in final if m["file"] in starts
               for line in statements_of(starts[m["file"]], [m["line"]])}
    sources = {rel: (run.project / rel).read_text(encoding="utf-8").splitlines() for rel in starts}
    return [{"file": rel, "line": line, "source": sources[rel][line - 1].strip()}
            for rel, line in sorted(executed - mutated)]


def unmeasured_tests(reached: dict[str, dict | None]) -> list[str]:
    """The tests the final coverage holds no measurement of, in id order: a report only (schema D23)."""
    return sorted((t for t, lines in reached.items() if lines is None), key=id_order)


def claims_of(run: Run, reached: dict, during: dict) -> dict:
    """The tests shown to run no line of any symbol their entry claims, and every other claim coverage does
    not show (D27). `reached`: each test's lines; `during`: those that ran while it ran."""
    not_run, unproven = [], []
    for test in run.tests():
        claims = [(s["symbol"], _claim(run, test, s, reached[test["id"]], during[test["id"]]))
                  for s in test.get("stubs", [])]
        if claims and all(why == NOT_RUN for _, why in claims):
            not_run.append(test["id"])
        else:
            unproven += [{"test": test["id"], "stub": symbol, "why": why}
                         for symbol, why in claims or [(None, "its entry names no symbol")] if why]
    return {"claims_not_run": not_run, "claims_unproven": unproven}


def _claim(run: Run, test: dict, stub: dict, lines: dict | None, during: dict | None) -> str | None:
    """None when the claimed symbol's body ran while the test ran, NOT_RUN when it did not run at all,
    else why coverage cannot tell."""
    if lines is None:
        return "the test has no current measurement"
    path = stub["path"]
    node = _claimed_node(_tree(run.project, path), path, stub["symbol"])
    body, starts = _body_lines(node), statement_starts(run.project, path)
    if body & statements_of(starts, during.get(path, ())):
        return None
    if body & statements_of(starts, lines.get(path, ())):
        return "it ran only while a file was loaded or in a child process"
    if not test.get("in_process", True) or any(
            STARTS_PROCESS.search((run.project / file).read_text(encoding="utf-8", errors="replace"))
            for file in run.state["deps"][test["id"]]):
        return "it may have run in a process that coverage does not measure"
    if path in lines and (isinstance(node, ast.ClassDef) or node.decorator_list or not body):
        return "a class, a decorated function or a body with no statement"
    return NOT_RUN


def _body_lines(node: ast.AST) -> set[int]:
    """The first lines of the statements in a function's body, or in a class's methods' bodies."""
    functions = [n for n in ([node] if isinstance(node, FUNCTION_NODES) else node.body) if isinstance(n, FUNCTION_NODES)]
    return {s.lineno for f in functions for top in _without_docstring(f.body) for s in ast.walk(top)
            if isinstance(s, ast.stmt)}


def permitted_closures(improvement: dict, final: list[dict]) -> list[dict]:
    """The items closed `permitted_by_spec` (D24), in item order: the mutant's final row, what it
    changes, the spec clause that leaves it free and the human's adjudication approving it. The
    mutation counts hold them as `permitted_by_spec`, never as killed (mutation_counts)."""
    rows = {m["id"]: m for m in final}
    return [{"item": i, "mutant": {k: rows[i.partition("@")[0]][k] for k in MUTANT_KEYS}, **r["permitted"],
             "reason": r["reason"]}
            for i, r in improvement.items() if r["verdict"] == "permitted_by_spec"]


def report_of(run: Run, final: list[dict], regressed: list[str]) -> dict:
    """report.json (§3): only items whose gremlin is in the final table are reported as settled."""
    present = {m["id"] for m in final}
    improvement = {i: r for i, r in run.state.get("improvement", {}).items() if i.partition("@")[0] in present}
    defects = read_json(run.folder / DEFECTS)["defects"] if (run.folder / DEFECTS).is_file() else []
    unresolved = [{"item": m["id"], "why": m["class"]} for m in final if m["class"] in ("timeout", "invalid")]
    closed = [{"item": i, "verdict": r["verdict"], "reason": r.get("reason", "")}
              for i, r in improvement.items() if r["verdict"] in NO_TEST]
    reached = reached_lines(run, run.state["code_sha256"])
    outdated = [r["test"] for r in run.state.get("improvement", {}).values()
                if r.get("coverage") == run.state["coverage"]["checkpoint"]]  # improved since that coverage
    return {
        "baseline": read_json(run.folder / "runs" / f"checkpoint-{run.state['baseline_checkpoint']}.json"),
        "final_checkpoint": read_json(run.folder / "runs" / f"checkpoint-{run.state['checkpoint']}.json"),
        "defects": defects, "test_fixes": sorted(run.state.get("fixes", {})),
        "mutation": mutation_counts(final, frozenset(i.partition("@")[0] for i, r in improvement.items()
                                                     if r["verdict"] == "permitted_by_spec")),
        "comparison": compare(run, final),
        "chosen_mutants": chosen_report(run, tests_without_kills(run, final)),
        "unmutated_lines": unmutated_lines(run, final) if run.state.get("chosen") is None else [],
        "unmeasured_tests": unmeasured_tests(reached),
        **claims_of(run, reached | dict.fromkeys(outdated),
                    reached_lines(run, run.state["code_sha256"], test_time=True)),
        "improvement_scope": improvement_scope(run),
        "left_out": run.state.get("left_out", []),  # built-pieces mode: tests of unbuilt stubs (§3.6.3 item 1)
        "out_of_scope_survivors": out_of_scope_survivors(run, final),
        "tests_without_kills": tests_without_kills(run, final),
        "improvements": [{"item": i, "verdict": r["verdict"], "test": r["test"],
                          "proof": f"gremlins/session-{r['proof']['session']}.json"}
                         for i, r in improvement.items() if r.get("verdict_after") == "accepted"],
        "closed": closed,
        "closed_unspecified": [c for c in closed if c["verdict"] == "unspecified"],
        "closed_permitted_by_spec": permitted_closures(improvement, final),
        "spec_amendments": run.state.get("spec_amendments", []),
        "adjudications": run.state.get("adjudications", []),
        "unresolved": unresolved + [{"item": g, "why": "regressed"} for g in regressed
                                    if g not in {u["item"] for u in unresolved}],
        "runs": runs_summary(run.folder),
    }


def tests_without_kills(run: Run, final: list[dict]) -> list[str]:
    """The run's tests (pass 1's and pass 2's) in no final mutant's `killed_by` (D18, P4): evidence
    for the human, never a deletion."""
    killers = {t for m in final for t in m.get("killed_by", [])}
    return [t["id"] for t in run.tests() if t["id"] not in killers]


def runs_summary(folder) -> dict:
    """What ran and what was reused, per phase, from the run log (`evidence/runs.jsonl`): tests run,
    reuses (a record read, a checkpoint kept, mutant rows reused), Gremlins sessions and seconds;
    and every session with its phase, group, workers, tests, targets and seconds."""
    log = evidence_path(folder, RUN_LOG)
    entries = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()] if log.is_file() else []
    phases: dict[str, dict] = {}
    for entry in entries:
        phase = phases.setdefault(entry.get("phase", "UNKNOWN"),
                                  {"tests_run": 0, "reused": 0, "sessions": 0, "seconds": 0.0})
        phase["tests_run"] += entry.get("tests", 0) if entry["kind"] == "checkpoint" and entry["ran"] else 0
        phase["tests_run"] += 1 if entry["kind"] == "green-check" and entry["ran"] else 0
        phase["reused"] += entry["reused"] if "reused" in entry else (0 if entry["ran"] else 1)
        phase["sessions"] += 1 if entry["kind"] == "session" else 0
        phase["seconds"] = round(phase["seconds"] + entry.get("seconds", 0.0), 3)
    sessions = [{k: e.get(k) for k in ("phase", "group", "session", "workers", "tests", "targets", "targeted",
                                       "seconds")} for e in entries if e["kind"] == "session"]
    return {"by_phase": phases, "sessions": sessions}


def summary(report: dict) -> str:
    """The printed summary §2.7 lists, one line per part."""
    base = report["baseline"]["tests"]
    counts, results = report["mutation"], report["comparison"]["results"]
    lines = [f"Baseline: {sum(1 for t in base.values() if t['verdict'] == 'green')} of {len(base)} tests green.",
             f"Defects for the builder: {[d['test'] for d in report['defects']]}; test fixes: {report['test_fixes']}.",
             f"Mutants: {counts['killed']} killed, {counts['survived']} survived, "
             f"{counts['permitted_by_spec']} permitted by the spec, {counts['unresolved']} unresolved, "
             f"{counts['pardoned']} pardoned; score {counts['score']}.",
             "Comparison: " + ", ".join(f"{r}: {sum(1 for x in results if x['result'] == r)}"
                                       for r in ("MET", "MISSED", "INCONCLUSIVE", "NOT_GENERATED"))
             + f"; no_kill_reason contradicted: {[c['test'] for c in report['comparison']['no_kill_reason_contradicted']]}.",
             f"Improvements: {[(i['item'], i['test']) for i in report['improvements']]}.",
             f"Improvement scope: {report['improvement_scope']}; out-of-scope survivors: "
             f"{report['out_of_scope_survivors']}.",
             f"Closed as unspecified: {len(report['closed_unspecified'])} "
             f"(spec gaps for the human to settle): {[c['item'] for c in report['closed_unspecified']]}.",
             f"Closed as permitted by the spec: {len(report['closed_permitted_by_spec'])} (adjudicated by "
             f"the human, counted apart from killed and survived): {[c['item'] for c in report['closed_permitted_by_spec']]}.",
             f"Spec amendments: {len(report['spec_amendments'])}; adjudications: {len(report['adjudications'])}."]
    lines += [f"Tests that never ran the code they claim to test: {report['claims_not_run'] or 'none'}."]
    lines += [f"Claim not shown: {c['test']} {c['stub']}: {c['why']}." for c in report["claims_unproven"]]
    lines += [f"Closed {c['item']} ({c['verdict']}): {c['reason']}" for c in report["closed"]]
    lines += [f"Unresolved {u['item']}: {u['why']}" for u in report["unresolved"]]
    lines += [f"Unmutated {u['file']}:{u['line']}: {u['source']}" for u in report["unmutated_lines"]]
    return "\n".join(chosen_summary(report) + lines)


def finish(run: Run) -> str:
    per_group = {key: read_json(run.folder / "gremlins" / f"classes-final-{key}.json")["rows"]
                 for key in run.state["final_done"]}
    final = merge_groups(per_group)
    if missed := uncaught(run, final):
        fail(run, "the run cannot finish: every approved mutant must be caught by a test the list expects:\n"
             + "\n".join(missed))
    accepted = {m["id"]: m for m in read_json(run.folder / "mutants.json")["mutants"]}
    write_json(run.folder / "mutants-final.json", {"code_sha256": run.state["code_sha256"], "mutants": final})
    report = report_of(run, final, regressions(run, accepted, final))
    write_json(run.folder / "report.json", report)
    run.state.update(phase="DONE", item=None, step=None, round=0)
    run.save()
    return f"DONE. Report: {(run.folder / 'report.json').as_posix()}\n{summary(report)}"
