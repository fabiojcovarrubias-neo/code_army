"""The IMPROVEMENT phase: one surviving or missed mutant at a time, turned into a test that kills it.

INTENT: Improve the suite only on audited judgement and measured proof: each item is triaged by an
    audited evaluator, a test is designed by an audited author, written by code-commander, and
    accepted only when it is green, the production code is unchanged, and a fresh Gremlins rerun
    shows that very test killing that very mutant.
    A `<gremlin>@T<k>` item may close by a new test that kills the gremlin; T<k>'s own stated kill
    then stays MISSED in FINAL's comparison (design risk reported for the owner).
OWNS: The item loop (closing an item already killed before its turn, and reopening it when a
    later pass's table no longer shows it killed); the steps of an item
    (`triage`, `design`, `write`, `check`, `select`); the `prove` gate; accepting a test into the run's
    contract (`added_tests`, or a strengthened test's `then`), merging its session into
    `mutants.json`, and INCREMENTAL selection after it.
INPUTS: A run (ptm_run.Run) in phase IMPROVEMENT; `mutants.json`; the triage, design, check and
    audit files of the round; the project's tests and code.
OUTPUTS: Next-action text; GateError on a refusal or a cap; `contract.json` and `mutants.json`
    updates through the run; state `improvement` (per item: its design, test, proof, verdict).
INVARIANTS: An item closes as `equivalent` or `unspecified` only on an audited triage; a test is
    accepted only after `prove` passes and its audited check matches. `prove` requires the item's
    gremlin to be fresh in the proving session and `killed` with this test failing in `call`; a
    strengthened test keeps no fewer assertions and still kills every gremlin it killed before.
EXCLUDES: Sessions, purges and classification (ptm_gremlins.py, ptm_mutation.py); rounds, caps,
    audits (ptm_loop.py); formats (ptm_formats.py); rendering cc_contract.md (ptm_cc_contract.py).
DEPENDS_ON: ptm_baseline.py, ptm_cc_contract.py, ptm_diagnosis.py, ptm_formats.py, ptm_gremlins.py,
    ptm_loop.py, ptm_mutation.py; tf_formats.py, tf_loop.py, tf_run.py of the testing-forces skill.
SOURCE_OF_TRUTH: design §2.6; §2 caps; ruling 5 (code-commander writes test code), ruling 7.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ptm_baseline import EnvironmentFailure, code_digest, per_test_runs, stale_tests
from ptm_cc_contract import cc_command, render_cc_contract
from ptm_diagnosis import assertion_count, judge_check, record_green, start_diagnosis
from ptm_formats import check_design, check_triage
from ptm_gremlins import Group, forget_gremlins, group_key, groups_of, merge_groups
from ptm_loop import (
    CHECK_CAP,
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
from ptm_mutation import group_session, session_rows
from tf_loop import GateError, block, read_json
from tf_run import write_json

if TYPE_CHECKING:
    from ptm_run import Run

CLOSING = ("equivalent", "unspecified")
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
        if already_killed(run, item):
            done[item] = {"verdict": KILLED_BEFORE}
            continue
        done.pop(item, None)  # a closure on an older table no longer holds: the item reopens
        run.state.update(item=item, step="triage")
        start_rounds(run, step_folder(run))
        run.save()
        return f"Next item {item}. Next:\n{next_action(run)}"
    run.state.update(phase="FINAL", item=None, step="checkpoint", round=0)
    run.save()
    return f"Every improvement item is settled. Next:\n{next_action(run)}"


def _valid_work(run: Run, work, errors: list[str]) -> None:
    if errors:
        fail(run, f"{work.name} is invalid:\n" + "\n".join(errors)
             + f"\nStart the writer again; it overwrites the file:\n{writer_lines(run)}")


def _advance_triage(run: Run, work, audit) -> str:
    doc = read_json(work)
    _valid_work(run, work, check_triage(doc, run.state["item"], run.state["round"]))
    if valid_audit(run, audit, work, targets=None)["verdict"] == "ISSUES":
        return next_round(run, ROUND_CAP, "the audit found critical or major issues")
    record = _record(run)
    record.update(triage=work.relative_to(run.folder).as_posix(), verdict=doc["verdict"])
    if doc["verdict"] in CLOSING:
        record["reason"] = doc["reason"]
        run.state["item"] = None
        return _next_item(run)
    run.state["step"] = "design"
    start_rounds(run, step_folder(run))
    run.save()
    return f"{run.state['item']} needs a test ({doc['verdict']}). Next:\n{next_action(run)}"


def _new_test_id(run: Run) -> str:
    return f"T{max(int(t['id'][1:]) for t in run.tests()) + 1}"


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


def prove(run: Run, item: str) -> list[str]:
    """The exit gate of IMPROVE-<item> (§2.6 step 3); on success the proof is kept for the merge."""
    test = proving_test(run, item)
    record = run.state["improvement"][item]
    errors = []
    if code_digest(run) != run.state["code_sha256"]:
        errors.append("the production-code digest changed; a new test may never change production code")
    if "assertions" in record and assertion_count(run, test) < record["assertions"]:
        errors.append(f"{test['id']} lost assertions: fewer than the {record['assertions']} before")
    try:
        outcomes = per_test_runs(run, [test])[test["id"]]
    except EnvironmentFailure as exc:
        return errors + [str(exc)]
    if outcomes != ["passed"] * len(outcomes):
        return errors + [f"{test['id']} is not green on the real code: {outcomes}"]
    tests = [t for t in run.tests() if t["id"] != test["id"]] + [test]
    group = next(g for g in groups_of(tests) if g.key == group_key(test))
    gremlin = split_item(item)[0]
    number, report, rows = _proving_session(run, group, tests, gremlin)
    row = next((r for r in report["results"] if r["gremlin_id"] == gremlin), None)
    mutant = next((m for m in rows if m["id"] == gremlin), None)
    if row is None or "selected_tests" not in row:
        errors.append(f"{gremlin} was not rerun fresh in session {number}")
    elif mutant is None or mutant["class"] != "killed" or test["id"] not in mutant["killed_by"]:
        errors.append(f"{gremlin} is not killed by {test['id']} in session {number}")
    if "assertions" in record:
        before = {m["id"] for m in _mutants(run).values()
                  if test["id"] in m.get("groups", {}).get(group.key, {}).get("killed_by", [])}
        after = {m["id"] for m in rows if test["id"] in m["killed_by"]}
        errors += [f"{test['id']} no longer kills {g}" for g in sorted(before - after)]
    if not errors:
        record["proof"] = {"session": number, "group": group.key}
    return errors


def _proving_session(run: Run, group: Group, tests: list[dict], gremlin: str) -> tuple[int, dict, list[dict]]:
    """The item's gremlin is forgotten by the cache first, so every proving session reruns it
    fresh, even when an earlier `prove` (code-commander's exit gate) already ran these files."""
    forget_gremlins(run.project, [gremlin])
    number, report = group_session(run, group, tests)
    if not report:
        fail(run, "Gremlins skipped mutation testing: a test fails on the unmutated code")
    return number, report, session_rows(run, group, number, report, f"{group.key}-session-{number}")


def _advance_write(run: Run) -> str:
    item = run.state["item"]
    errors = prove(run, item)
    if errors:
        fail(run, f"prove {item} fails; phase IMPROVE-{item} is not done:\n" + "\n".join(errors)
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
        if record["fix_rounds"] >= CHECK_CAP:
            block(run, f"{run.state['item']}'s test still does not match its design after {CHECK_CAP} rounds")
            raise GateError(next_action(run))
        record["fix_rounds"] += 1
        record["findings"] = [{k: f[k] for k in ("severity", "issue", "evidence")} for f in test_findings]
        run.state.update(step="write", round=run.state["round"] + 1)
        run.save()
        render_cc_contract(run)
        return f"The test does not match its design; see phase IMPROVE-{run.state['item']}. Next:\n{next_action(run)}"
    if check_findings:
        return next_round(run, CHECK_CAP, "the auditor rejected the check")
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
    rows = read_json(run.folder / "gremlins" / f"classes-{proof['group']}-session-{proof['session']}.json")["rows"]
    accepted = read_json(run.folder / "mutants.json")
    per_group: dict[str, list[dict]] = {}
    for m in accepted["mutants"]:
        for key, cell in m["groups"].items():
            per_group.setdefault(key, []).append({**{k: m[k] for k in ("id", "file", "line", "operator",
                                                                        "description")}, **cell})
    per_group[proof["group"]] = rows
    write_json(run.folder / "mutants.json", dict(accepted, mutants=merge_groups(per_group)))
    record["verdict_after"] = "accepted"
    record_green(run, test["id"])
    run.state["step"] = "select"  # accepted: a retry reruns only the selection below
    run.save()
    return _select(run)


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
