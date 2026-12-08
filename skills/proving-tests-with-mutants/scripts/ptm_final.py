"""The FINAL phase: one last checkpoint, one last Gremlins session per group, and the report.

INTENT: End a run only on fresh evidence: every contract and added test green in a full-suite
    checkpoint, every group's mutants classified again with the cache, the comparison recomputed,
    and every mutant that was killed before and is no longer killed listed as `regressed`.
OWNS: The FINAL steps (`checkpoint`, `sessions`); the final mutant table; regressions against the
    last accepted `mutants.json`; the unmutated lines (production statements the run's tests ran
    that carry no gremlin); `report.json` and the printed summary; the move to DONE.
INPUTS: A run (ptm_run.Run) in phase FINAL; `mutants.json`, `comparison.json`, `defects.json` and
    state `fixes`, `improvement`, `comparison`.
OUTPUTS: `gremlins/classes-final-<group>.json`, `mutants-final.json`, `report.json`; next-action
    text and the summary; GateError on a refusal.
INVARIANTS: FINAL runs only on the code recorded at INIT. A red final checkpoint is a refused
    attempt (FAILURE_CAP) before it goes to DIAGNOSIS. `regressed` also lists an accepted
    improvement whose test no longer kills its gremlin. The report's score is killed / (killed + survived); timeout and invalid mutants are
    reported together as unresolved, pardoned ones apart; Gremlins' `percentage` is never used
    (F4). A red test in the checkpoint goes to DIAGNOSIS, never into the report as passing.
    `unmutated_lines` comes from the final checkpoint's coverage of the INIT code only (refused
    otherwise), is sorted by file and line, and never blocks the run.
EXCLUDES: Sessions, purges and classification (ptm_gremlins.py, ptm_mutation.py); the green runs
    (ptm_baseline.py); the comparison rules (ptm_compare.py).
DEPENDS_ON: ptm_baseline.py (reached_lines, production_files), ptm_compare.py (statement_starts,
    statements_of), ptm_diagnosis.py, ptm_gremlins.py, ptm_loop.py, ptm_mutation.py; tf_loop.py,
    tf_run.py of the testing-forces skill.
SOURCE_OF_TRUTH: design §2.7 and §3 `report.json`; §2.4 "Score"; references/schema.md D12
    (unmutated lines: requester decision of 2026-12-08 after live run split-bill-1, where spec rule
    6 had no mutation proof and the report did not say so).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ptm_baseline import code_digest, production_files, reached_lines, run_checkpoint
from ptm_compare import compare, statement_starts, statements_of
from ptm_diagnosis import start_diagnosis
from ptm_gremlins import groups_of, merge_groups
from ptm_loop import DEFECTS, count_refusal, fail, next_action
from ptm_mutation import group_session, session_rows
from tf_loop import read_json
from tf_run import write_json

if TYPE_CHECKING:
    from ptm_run import Run


def advance_final(run: Run) -> str:
    """One FINAL step per call: the checkpoint, then one group's final session, then the report."""
    if code_digest(run) != run.state["code_sha256"]:
        fail(run, "the production-code digest changed since INIT; FINAL classifies only that code (F16)")
    if run.state["step"] == "checkpoint":
        record, not_green = run_checkpoint(run, kind="final")
        if not_green:
            count_refusal(run, f"the final checkpoint is not green: {not_green}")
            start_diagnosis(run, not_green)
            return f"The final checkpoint is not green: {not_green}. Next:\n{next_action(run)}"
        run.state.update(step="sessions", final_done=[])
        run.save()
        return f"The final checkpoint is green. Next:\n{next_action(run)}"
    tests = run.tests()
    pending = [g for g in groups_of(tests) if g.key not in run.state["final_done"]]
    if not pending:
        return finish(run)
    group = pending[0]
    number, report = group_session(run, group, tests)
    if not report:
        note = count_refusal(run, f"Gremlins skipped mutation testing in final session {number}")
        run.state.update(phase="BASELINE", step=None)
        run.save()
        return f"Gremlins skipped mutation testing in session {number}; back to BASELINE {note}.\n{next_action(run)}"
    rows = session_rows(run, group, number, report, f"final-{group.key}")
    run.state.setdefault("final_sessions", []).append(number)
    run.state["final_done"].append(group.key)
    run.save()
    return f"Final session {number} ({group.key}) classified {len(rows)} mutants. Next:\n{next_action(run)}"


def mutation_counts(mutants: list[dict]) -> dict:
    count = {c: sum(1 for m in mutants if m["class"] == c) for c in ("killed", "survived", "pardoned")}
    unresolved = sum(1 for m in mutants if m["class"] in ("timeout", "invalid"))
    scored = count["killed"] + count["survived"]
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
    """The production statements the run's tests ran in the final checkpoint that carry no gremlin
    of the final table at all, by file and line: code with no mutation evidence. Gremlins 1.15.1
    has no operator for some guards (live run split-bill-1: `type(value) is not int`). Report only."""
    reached = reached_lines(run, run.state["code_sha256"])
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


def report_of(run: Run, final: list[dict], regressed: list[str]) -> dict:
    """report.json (§3): only items whose gremlin is in the final table are reported as settled."""
    present = {m["id"] for m in final}
    improvement = {i: r for i, r in run.state.get("improvement", {}).items() if i.partition("@")[0] in present}
    defects = read_json(run.folder / DEFECTS)["defects"] if (run.folder / DEFECTS).is_file() else []
    unresolved = [{"item": m["id"], "why": m["class"]} for m in final if m["class"] in ("timeout", "invalid")]
    return {
        "baseline": read_json(run.folder / "runs" / f"checkpoint-{run.state['baseline_checkpoint']}.json"),
        "final_checkpoint": read_json(run.folder / "runs" / f"checkpoint-{run.state['checkpoint']}.json"),
        "defects": defects, "test_fixes": sorted(run.state.get("fixes", {})),
        "mutation": mutation_counts(final), "comparison": compare(run, final),
        "unmutated_lines": unmutated_lines(run, final),
        "improvements": [{"item": i, "verdict": r["verdict"], "test": r["test"],
                          "proof": f"gremlins/session-{r['proof']['session']}.json"}
                         for i, r in improvement.items() if r.get("verdict_after") == "accepted"],
        "closed": [{"item": i, "verdict": r["verdict"], "reason": r.get("reason", "")}
                   for i, r in improvement.items() if r["verdict"] in ("equivalent", "unspecified")],
        "unresolved": unresolved + [{"item": g, "why": "regressed"} for g in regressed
                                    if g not in {u["item"] for u in unresolved}],
    }


def summary(report: dict) -> str:
    """The printed summary §2.7 lists, one line per part."""
    base = report["baseline"]["tests"]
    counts, results = report["mutation"], report["comparison"]["results"]
    lines = [f"Baseline: {sum(1 for t in base.values() if t['verdict'] == 'green')} of {len(base)} tests green.",
             f"Defects for the builder: {[d['test'] for d in report['defects']]}; test fixes: {report['test_fixes']}.",
             f"Mutants: {counts['killed']} killed, {counts['survived']} survived, {counts['unresolved']} unresolved, "
             f"{counts['pardoned']} pardoned; score {counts['score']}.",
             "Comparison: " + ", ".join(f"{r}: {sum(1 for x in results if x['result'] == r)}"
                                       for r in ("MET", "MISSED", "INCONCLUSIVE", "NOT_GENERATED"))
             + f"; no_kill_reason contradicted: {[c['test'] for c in report['comparison']['no_kill_reason_contradicted']]}.",
             f"Improvements: {[(i['item'], i['test']) for i in report['improvements']]}."]
    lines += [f"Closed {c['item']} ({c['verdict']}): {c['reason']}" for c in report["closed"]]
    lines += [f"Unresolved {u['item']}: {u['why']}" for u in report["unresolved"]]
    lines += [f"Unmutated {u['file']}:{u['line']}: {u['source']}" for u in report["unmutated_lines"]]
    return "\n".join(lines)


def finish(run: Run) -> str:
    per_group = {key: read_json(run.folder / "gremlins" / f"classes-final-{key}.json")["rows"]
                 for key in run.state["final_done"]}
    final = merge_groups(per_group)
    accepted = {m["id"]: m for m in read_json(run.folder / "mutants.json")["mutants"]}
    write_json(run.folder / "mutants-final.json", {"code_sha256": run.state["code_sha256"], "mutants": final})
    report = report_of(run, final, regressions(run, accepted, final))
    write_json(run.folder / "report.json", report)
    run.state.update(phase="DONE", item=None, step=None, round=0)
    run.save()
    return f"DONE. Report: {(run.folder / 'report.json').as_posix()}\n{summary(report)}"
