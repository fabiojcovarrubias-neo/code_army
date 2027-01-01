"""The IMPROVEMENT phase: one surviving or missed mutant at a time, turned into a test that kills it.

INTENT: Improve the suite only on audited judgement and measured proof: each item is triaged by an
    audited evaluator, a test is designed by an audited author, written by deploy-testing-forces'
    repair-one-test step, and
    accepted only when it is green, the production code is unchanged, and a fresh Gremlins rerun
    shows that very test killing that very mutant.
    A `<gremlin>@T<k>` item may close by a new test that kills the gremlin; T<k>'s own stated kill
    then stays MISSED in FINAL's comparison (design risk reported for the owner).
OWNS: The item loop (closing an item already killed before its turn, and reopening it when a
    later pass's table no longer shows it killed); the steps of an item
    (`triage`, `design`, `write`, `check`, `select`); the cheap `improve-check` exit gate of an IMPROVE
    phase; the `prove` step and its record `evidence/prove/<item>.json`; the proof's targets (the
    item's gremlin, plus every gremlin a strengthened test killed before) and nodes (the proving test
    and the targets' covering tests); accepting a test into the run's contract (`added_tests`, or a
    strengthened test's `then`), merging the proof's rows into `mutants.json` cell by cell, and
    INCREMENTAL selection after it; under the scope `all` (D20), leaving an `unspecified` item
    open as a spec gap, the stop at the end of the pass (ptm_spec_gaps.wait_for_spec), and FINAL's
    guard `back_to_spec_gaps`, which returns a run with an open gap to that stop.
INPUTS: A run (ptm_run.Run) in phase IMPROVEMENT (in FINAL for its guard `back_to_spec_gaps`);
    `mutants.json`; the triage, design, check and audit files of the round; the project's tests
    and code.
OUTPUTS: Next-action text; GateError on a refusal or a cap; `contract.json` and `mutants.json`
    updates through the run; state `improvement` (per item: its design, test, proof, verdict).
INVARIANTS: An item closes only on an audited triage: as `equivalent` or `unspecified` under the
    scope `risk`, as `equivalent` only under `all`, and as `permitted_by_spec` under both only when
    its clause is in the spec and its approval is an adjudication the run recorded (D24; it keeps
    its change, clause and approval in its record and is never counted killed); under `all` an `unspecified` item is an open spec gap
    that never lets the run reach FINAL: the pass collects every gap, then the run waits at
    WAITING_SPEC, and only a changed spec digest or the human's adjudication file reopens the gap
    items (ptm_spec_gaps), a changed spec also every permitted closure whose clause it dropped. A test is
    accepted only after `prove` passes and its audited check matches. `prove` requires the item's
    gremlin to be fresh in the proving session and `killed` with this test failing in `call`; a
    strengthened test keeps no fewer assertions and still kills every gremlin it killed before.
    `prove` runs at most one Gremlins session per state of the test, its contract entry, the
    production code and `mutants.json` (unless `--full`); a targeted proof keeps only rows whose
    covering set it knows whole, so a merged row equals the row a full session would give.
EXCLUDES: Sessions, purges and classification (ptm_gremlins.py, ptm_mutation.py); rounds, caps,
    audits (ptm_loop.py); formats (ptm_formats.py); rendering cc_contract.md (ptm_cc_contract.py).
DEPENDS_ON: ptm_baseline.py, ptm_checkpoint.py, ptm_cc_contract.py, ptm_copies.py, ptm_diagnosis.py, ptm_formats.py,
    ptm_gremlins.py, ptm_loop.py, ptm_mutation.py, ptm_spec_gaps.py; tf_formats.py, tf_loop.py,
    tf_run.py of the testing-forces skill.
SOURCE_OF_TRUTH: design §2.6; §2 caps; ruling 5 (test code is written outside this skill: by
    deploy-testing-forces' repair-one-test step, CODE_COMMANDER_CONTRACT_V3.2 §3.6.3 item 6), ruling 7;
    §3.6.3 item 3 (a test's fix rounds are counted, never capped);
    SPEC-parallel-by-default rev 2 "Targeted Gremlins session" (its fallback: pytest-gremlins 1.15.1
    cannot select single gremlins), user stories 18-22, owner decisions 1 and 2; references/schema.md
    D20 (spec gaps under the scope `all`: the human's ruling of 2026-12-14) and D24 (the
    `permitted_by_spec` verdict: the human's ruling R6 of 2026-12-16).
"""

from __future__ import annotations

import time
from functools import partial
from typing import TYPE_CHECKING

from ptm_baseline import EnvironmentFailure
from ptm_cc_contract import cc_command, render_cc_contract
from ptm_checkpoint import stale_tests
from ptm_concurrent import gremlin_id_at
from ptm_continue import block_undecided
from ptm_copies import per_test_runs
from ptm_depmap import test_digests
from ptm_diagnosis import assertion_count, judge_check, record_green, start_diagnosis
from ptm_evidence import green_digests, green_once, reusable, why_run
from ptm_formats import check_design, check_triage
from ptm_gremlins import Group, forget_gremlins, group_key, groups_of, merge_groups
from ptm_loop import (
    ROUND_CAP,
    fail,
    next_action,
    next_round,
    start_rounds,
    step_folder,
    valid_audit,
    work_files,
    writer_lines,
)
from ptm_mutation import (
    group_session,
    report_by_project_id,
    root_of,
    session_rows,
    store_of,
    targeted_session,
    workers_for,
)
from ptm_spec_gaps import is_open_gap, open_spec_gaps, permitted_errors, wait_for_spec
from tf_evidence import evidence_path, log_run
from tf_loop import GateError, read_json, sha256_file
from tf_run import write_json

if TYPE_CHECKING:
    from ptm_run import Run

NO_TEST = ("equivalent", "unspecified", "permitted_by_spec")  # the triage verdicts that never get a test
PERMIT_RECORD = ("behaviour", "change", "clause", "approval")  # kept for report.json (D24)
KILLED_BEFORE = "killed_before_its_turn"  # rechecked against the current table every pass


def split_item(item: str) -> tuple[str, str | None]:
    gremlin, _, test = item.partition("@")
    return gremlin, test or None


def _mutants(run: Run) -> dict[str, dict]:
    return {m["id"]: m for m in read_json(run.folder / "mutants.json")["mutants"]}


def already_killed(run: Run, item: str) -> bool:
    gremlin, test = split_item(item)
    row = _mutants(run)[gremlin]
    return test in row["killed_by"] if test else row["class"] == "killed"


def _record(run: Run) -> dict:
    return run.state.setdefault("improvement", {}).setdefault(run.state["item"], {})


# ---------------------------------------------------------------- the item loop


def advance_improvement(run: Run) -> str:
    if run.state.get("item") is None:
        return _next_item(run)
    step = run.state["step"]
    if step == "write":
        return _advance_write(run)
    if step == "select":
        return _select(run)
    work, audit = work_files(run)
    if not work.exists() or not audit.exists():
        return next_action(run)
    return {"triage": _advance_triage, "design": _advance_design, "check": _advance_check}[step](run, work, audit)


def _next_item(run: Run) -> str:
    done = run.state.setdefault("improvement", {})
    for item in run.state["improvement_items"]:
        if item in done and done[item].get("verdict") != KILLED_BEFORE:
            continue  # settled by an audited triage or an accepted test
        if not already_killed(run, item):
            recheck(run, item)
        if already_killed(run, item):
            done[item] = {"verdict": KILLED_BEFORE}
            continue
        done.pop(item, None)  # a closure on an older table no longer holds: the item reopens
        run.state.update(item=item, step="triage")
        start_rounds(run, step_folder(run))
        run.save()
        return f"Next item {item}. Next:\n{next_action(run)}"
    gaps = open_spec_gaps(run)
    if gaps:
        return wait_for_spec(run, gaps)
    run.state.update(phase="FINAL", item=None, step="checkpoint", round=0)
    run.save()
    return f"Every improvement item is settled. Next:\n{next_action(run)}"


def recheck(run: Run, item: str) -> None:
    """Before an item opens: an accepted test that ran its gremlin in its proof, which could not keep
    the row whole (an earlier covering test was not selected), reclassifies it now in one targeted
    session over its earlier covering tests and the accepted tests, so the item loop never opens a
    mutant a full proof would have closed (affected-set rule: its covering tests changed)."""
    gremlin = split_item(item)[0]
    proofs = [r["proof"] for r in run.state.get("improvement", {}).values()
              if r.get("verdict_after") == "accepted" and gremlin in r["proof"].get("covers", [])
              and gremlin not in r["proof"].get("kept", [])]
    if not proofs or run.state.setdefault("rechecked", {}).get(gremlin) == len(proofs):
        return
    groups = {g.key: g for g in groups_of(run.tests())}
    for key in sorted({p["group"] for p in proofs}):
        group, cell = groups[key], _mutants(run)[gremlin].get("groups", {}).get(key, {})
        accepted = {r["test"] for r in run.state["improvement"].values() if r.get("verdict_after") == "accepted"}
        wanted = set(cell.get("covering") or group.nodes.values()) | accepted
        nodes = {node: t for node, t in group.nodes.items() if t in wanted}
        number, report = targeted_session(run, group, nodes, [gremlin])
        if not report:
            fail(run, f"Gremlins skipped mutation testing in the recheck of {gremlin}")
        rows = session_rows(run, Group(key, nodes, group.in_process), number, report,
                            f"{key}-session-{number}", store=store_of(run, f"{key}-targeted"),
                            keep=partial(_is_gremlin, gremlin))
        _merge_rows(run, key, rows)
    run.state["rechecked"][gremlin] = len(proofs)
    run.save()


def _is_gremlin(gremlin: str, row: dict) -> bool:
    return row["id"] == gremlin


def _valid_work(run: Run, work, errors: list[str]) -> None:
    if errors:
        fail(run, f"{work.name} is invalid:\n" + "\n".join(errors)
             + f"\nStart the writer again; it overwrites the file:\n{writer_lines(run)}")


def _advance_triage(run: Run, work, audit) -> str:
    doc = read_json(work)
    _valid_work(run, work, check_triage(doc, run.state["item"], run.state["round"]) + permitted_errors(run, doc))
    if valid_audit(run, audit, work, targets=None)["verdict"] == "ISSUES":
        return next_round(run, ROUND_CAP, "the audit found critical or major issues")
    record = _record(run)
    record.update(triage=work.relative_to(run.folder).as_posix(), verdict=doc["verdict"])
    if doc["verdict"] in NO_TEST:
        return _settle_without_test(run, doc)
    run.state["step"] = "design"
    start_rounds(run, step_folder(run))
    run.save()
    return f"{run.state['item']} needs a test ({doc['verdict']}). Next:\n{next_action(run)}"


# ---------------------------------------------------------------- spec gaps (D20)


def _settle_without_test(run: Run, doc: dict) -> str:
    """An audited `equivalent`, `unspecified` or `permitted_by_spec` triage: the item needs no test.
    Under the scope `all` an `unspecified` item stays an open spec gap (never settled); the pass
    moves on. A `permitted_by_spec` item keeps what it changes, the clause and the approval (D24)."""
    _record(run)["reason"] = doc["reason"]
    if doc["verdict"] == "permitted_by_spec":
        _record(run)["permitted"] = {key: doc[key] for key in PERMIT_RECORD}
    item, run.state["item"] = run.state["item"], None
    if is_open_gap(run, doc["verdict"]):
        return f"{item} is a spec gap (unspecified): it stays open, and the run stops for the spec when " \
               f"this pass ends.\n{_next_item(run)}"
    return _next_item(run)


def back_to_spec_gaps(run: Run) -> str:
    """FINAL's guard: back to the item loop, which ends at WAITING_SPEC on the open gaps."""
    run.state.update(phase="IMPROVEMENT", item=None, step=None)
    return _next_item(run)


def _new_test_id(run: Run) -> str:
    """After every id the run holds, a left-out test's included, so no id is ever reused."""
    return f"T{max(int(t['id'][1:]) for t in run.all_tests()) + 1}"


def _advance_design(run: Run, work, audit) -> str:
    doc = read_json(work)
    _valid_work(run, work, check_design(doc, run, run.state["item"]))
    if valid_audit(run, audit, work, targets=None)["verdict"] == "ISSUES":
        return next_round(run, ROUND_CAP, "the audit found critical or major issues")
    record = _record(run)
    test_id = doc.get("strengthen") or record.get("test") or _new_test_id(run)
    record.update(design=work.relative_to(run.folder).as_posix(), test=test_id, fix_rounds=1, findings=[])
    if doc["action"] == "strengthen":
        record["assertions"] = assertion_count(run, run.test(test_id))
    run.state["step"] = "write"
    start_rounds(run, step_folder(run, "check"))
    run.save()
    render_cc_contract(run)
    return f"The test is designed; it is phase IMPROVE-{run.state['item']}. Next:\n{next_action(run)}"


# ---------------------------------------------------------------- prove


def proving_test(run: Run, item: str) -> dict:
    """The test an item's design names: the strengthened contract test, or the new test's entry."""
    record = run.state["improvement"][item]
    design = read_json(run.folder / record["design"])
    if design["action"] == "strengthen":
        return run.test(record["test"])
    return {"id": record["test"], "behaviour": design["behaviour"], "title": design["title"],
            "seam": design["seam"], "given": design["given"], "when": design["when"], "then": design["then"],
            "anti_gaming": design["anti_gaming"], "test_file": design["test_file"],
            "test_name": design["test_name"], "in_process": design["in_process"], "stubs": [],
            "forces": {"incremental": {"tier": design["tier"]}, "parallel": design["parallel"]},
            "added_by": item}


def improve_check(run: Run, item: str) -> list[str]:
    """The exit gate of IMPROVE-<item>: the test green on the real code (its repeats only), the
    production code unchanged, and a strengthened test keeping its assertions. Cheap by design:
    the one Gremlins proof is `advance`'s (`prove`), never the test writer's."""
    test = proving_test(run, item)
    before = run.state["improvement"][item].get("assertions", 0)
    return green_once(run, test, assertion_count(run, test), before)


def proof_targets(run: Run, item: str, test: dict, group_key_: str) -> list[str]:
    """The item's gremlin, then every gremlin a strengthened test killed before (it must keep them)."""
    gremlin = split_item(item)[0]
    if "assertions" not in run.state["improvement"][item]:
        return [gremlin]
    before = sorted(g for g, m in _mutants(run).items()
                    if test["id"] in m.get("groups", {}).get(group_key_, {}).get("killed_by", []))
    return [gremlin] + [g for g in before if g != gremlin]


def proof_nodes(run: Run, group: Group, targets: list[str], test: dict) -> dict[str, str]:
    """The proving test and every test covering a target in the last accepted table; the whole
    group when a target's covering set is unknown (an out-of-process group, owner decision 2)."""
    mutants = _mutants(run)
    wanted = {test["id"]}
    for gremlin in targets:
        covering = mutants[gremlin].get("groups", {}).get(group.key, {}).get("covering")
        if covering is None:
            return dict(group.nodes)
        wanted |= set(covering)
    return {node: test_id for node, test_id in group.nodes.items() if test_id in wanted}


def prove(run: Run, item: str) -> list[str]:
    """The proof of IMPROVE-<item> (§2.6 step 3), run once per state: the cheap gate, then one
    targeted Gremlins session; on success the proof is kept for the merge."""
    test = proving_test(run, item)
    record = run.state["improvement"][item]
    path = evidence_path(run.folder, "prove", f"{item}.json")
    tests = [t for t in run.tests() if t["id"] != test["id"]] + [test]
    group = next(g for g in groups_of(tests) if g.key == group_key(test))
    in_group = [t for t in tests if t["id"] in group.nodes.values()]
    digests = green_digests(run, test, record.get("assertions", 0)) | {
        "mutants": sha256_file(run.folder / "mutants.json"),
        "group_tests": test_digests(run.project, in_group, run.state.get("deps", {}))}
    reused = reusable(run, path, digests, "prove", item)
    if reused is not None:
        if reused["outcome"] == "pass":
            record["proof"] = reused["proof"]
        return reused["errors"]
    errors = improve_check(run, item)
    if errors:
        return errors
    why = why_run(run, path)
    targets = proof_targets(run, item, test, group.key)
    nodes = group.nodes if run.full else proof_nodes(run, group, targets, test)
    started = time.monotonic()
    number, report, rows = _proving_session(run, group, tests, targets, nodes)
    errors = _proof_errors(run, item, test, number, report, rows, targets)
    node = f"{test['test_file']}::{test['test_name']}"
    covers = sorted(g for g, row in report_by_project_id(run, group.key, report).items()
                    if node in (row.get("selected_tests") or []))  # every mutated row the proving test ran
    proof = {"session": number, "group": group.key, "classes": f"classes-{group.key}-session-{number}.json",
             "covers": covers, "kept": [r["id"] for r in rows]}
    seconds = round(time.monotonic() - started, 3)
    write_json(path, {"kind": "prove", "item": item, "digests": digests, "mutants": targets,
                      "kept": [r["id"] for r in rows], "selected": sorted(nodes), "session": number,
                      "outcome": "fail" if errors else "pass", "errors": errors, "proof": proof,
                      "workers": workers_for(run, group), "seconds": seconds})
    log_run(run.folder, kind="prove", phase="IMPROVEMENT", item=item, ran=True, why=why, seconds=seconds,
            session=number)
    if not errors:
        record["proof"] = proof
    return errors


def _proof_errors(run: Run, item: str, test: dict, number: int, report: dict, rows: list[dict],
                  targets: list[str]) -> list[str]:
    gremlin = split_item(item)[0]
    row = report_by_project_id(run, group_key(test), report).get(gremlin)
    mutant = next((m for m in rows if m["id"] == gremlin), None)
    errors = []
    if row is None or "selected_tests" not in row:
        errors.append(f"{gremlin} was not rerun fresh in session {number}")
    elif mutant is None or mutant["class"] != "killed" or test["id"] not in mutant["killed_by"]:
        errors.append(f"{gremlin} is not killed by {test['id']} in session {number}")
    if "assertions" in run.state["improvement"][item]:
        after = {m["id"] for m in rows if test["id"] in m["killed_by"]}
        errors += [f"{test['id']} no longer kills {g}" for g in targets[1:] if g not in after]
    return errors


def _proving_session(run: Run, group: Group, tests: list[dict], targets: list[str],
                     nodes: dict[str, str]) -> tuple[int, dict, list[dict]]:
    """One session over `nodes` that mutates the targets' files; it keeps the targets' rows and
    every row whose covering set it now knows whole: the proving test covers it, and every test
    that covered it before was selected (the affected-set rule: its covering tests changed).
    Under `--full` it is the group's full, cached session, the targets forgotten by the cache first."""
    full = run.full and nodes == group.nodes
    if full:
        files = {g: m["file"] for g, m in _mutants(run).items()}
        root = root_of(run, group.key)
        forget_gremlins(root, [gremlin_id_at(g, files[g], root) for g in targets])
        number, report = group_session(run, group, tests)
    else:
        number, report = targeted_session(run, group, nodes, targets)
    if not report:
        fail(run, "Gremlins skipped mutation testing: a test fails on the unmutated code")
    before = {g: m.get("groups", {}).get(group.key, {}).get("covering") for g, m in _mutants(run).items()}
    keep = None if full else partial(_known_whole, targets, tests[-1]["id"], before, set(nodes.values()))
    store = None if full else store_of(run, f"{group.key}-targeted")
    return number, report, session_rows(run, Group(group.key, nodes, group.in_process), number, report,
                                        f"{group.key}-session-{number}", store=store, keep=keep)


def _known_whole(targets: list[str], proving: str, before: dict[str, list[str] | None], selected: set[str],
                 row: dict) -> bool:
    """A target, or a row the proving test now covers whose earlier covering tests were all selected."""
    old = before.get(row["id"])
    return row["id"] in targets or (proving in (row["covering"] or []) and old is not None and set(old) <= selected)


def _advance_write(run: Run) -> str:
    item = run.state["item"]
    errors = prove(run, item)
    if errors:  # a failed test-fix round, Code Commander's to count, never a refusal toward FAILURE_CAP (§4.3)
        raise GateError(f"prove {item} fails; phase IMPROVE-{item} is not done:\n" + "\n".join(errors)
                        + f"\n{cc_command(run, f'IMPROVE-{item}')}")
    run.state["step"] = "check"
    run.save()
    return f"{item} is proven killed by its test. Next:\n{next_action(run)}"


# ---------------------------------------------------------------- check and accept


def _advance_check(run: Run, work, audit) -> str:
    record = _record(run)
    test = proving_test(run, run.state["item"])
    test_findings, check_findings = judge_check(run, work, audit, test)
    if test_findings:
        record["fix_rounds"] += 1
        record["findings"] = [{k: f[k] for k in ("severity", "issue", "evidence")} for f in test_findings]
        record.pop("reply", None)  # a round-8 reply directs round 8 only
        run.state["round"] += 1
        run.state.update(step="write", round_base=run.state["round"])  # a check dispute counts from here
        run.save()
        render_cc_contract(run)
        return f"The test does not match its design; see phase IMPROVE-{run.state['item']}. Next:\n{next_action(run)}"
    if check_findings:
        return next_round(run, ROUND_CAP, "the auditor rejected the check",
                          on_cap=partial(block_undecided, run, test["id"]))
    return accept(run, test)


def accept(run: Run, test: dict) -> str:
    """Into the contract, the proving session into mutants.json, then INCREMENTAL selection."""
    record = _record(run)
    contract = run.contract
    design = read_json(run.folder / record["design"])
    if design["action"] == "strengthen":
        entry = next(t for t in contract["tests"] + contract["added_tests"] if t["id"] == test["id"])
        entry["then"] = entry["then"] + design["added_then"]
    else:
        contract["added_tests"].append(test)
    run.save_contract(contract)
    proof = record["proof"]
    rows = read_json(run.folder / "gremlins" / proof.get("classes",
                     f"classes-{proof['group']}-session-{proof['session']}.json"))["rows"]
    _merge_rows(run, proof["group"], rows)
    record.update(verdict_after="accepted", coverage=run.state["coverage"]["checkpoint"])  # D27: older than the test
    run.state["improved_tests"] = [*run.state.get("improved_tests", []), test["id"]]  # kept when the code changes
    record_green(run, test["id"])
    run.state["step"] = "select"  # accepted: a retry reruns only the selection below
    run.save()
    return _select(run)


def _merge_rows(run: Run, key: str, rows: list[dict]) -> None:
    """Replace, in `mutants.json`, only the cells of group `key` that `rows` reclassified."""
    accepted = read_json(run.folder / "mutants.json")
    per_group: dict[str, list[dict]] = {}
    for m in accepted["mutants"]:
        for group, cell in m["groups"].items():
            per_group.setdefault(group, []).append({**{k: m[k] for k in ("id", "file", "line", "operator",
                                                                          "description")}, **cell})
    proved = {r["id"] for r in rows}
    per_group[key] = [r for r in per_group.get(key, []) if r["id"] not in proved] + rows
    write_json(run.folder / "mutants.json", dict(accepted, mutants=merge_groups(per_group)))


def _select(run: Run) -> str:
    """INCREMENTAL selection after an accepted test (§2.8): stale every_change tests rerun now."""
    item = run.state["item"]
    every_change = [t for t in stale_tests(run, run.tests())
                    if t.get("forces", {}).get("incremental", {}).get("tier") != "checkpoint"]
    try:
        outcomes = per_test_runs(run, every_change) if every_change else {}
    except EnvironmentFailure as exc:
        fail(run, f"the selection after {item}'s test could not run; `advance` reruns it:\n{exc}")
    run.state.update(item=None, step=None)
    red = [t for t, runs in outcomes.items() if runs != ["passed"] * len(runs)]
    for test_id in outcomes:
        if test_id not in red:
            record_green(run, test_id)
    if red:
        start_diagnosis(run, red)
        return f"{item}'s test is accepted, but {red} went red. Next:\n{next_action(run)}"
    run.save()
    return _next_item(run)
