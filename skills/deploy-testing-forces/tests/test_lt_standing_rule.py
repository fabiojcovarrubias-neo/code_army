"""Tests of `lt_run.py standing-rule`: a run or an amendment stopped at a round or refusal cap goes
on when the user's own standing instructions cover it, with the cap recorded as reached and no
finding, refused file or contract accepted by it."""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest
from conftest import (
    PYPROJECT,
    accept_evaluation,
    amendment,
    audit,
    digest_now,
    finding,
    init_run,
    lt_cli,
    make_split_project,
    pre_r4_done,
    reach_done,
    sha256,
    split_evaluation,
    split_write,
    state_of,
    write_files,
    write_json,
)

CAP = 10  # EVAL_ROUNDS, AUTHOR_ROUNDS, REFUSALS and AMEND_ROUNDS (schema "States, caps and ledger")
RULE = "When a skill says to stop and ask, follow these instructions if they cover the case."
WHY = "a round limit, not a decision about the spec"
UNDER_RULE = ("standing-rule", "--rule", RULE, "--why", WHY)
MAJOR = finding("F1", "major", test="T1")


@pytest.fixture
def run(tmp_path, monkeypatch):
    return init_run(make_split_project(tmp_path / "p"), monkeypatch)


@pytest.fixture
def writing(run):
    accept_evaluation(run)
    return run


@pytest.fixture
def amending(run):
    pre_r4_done(run)
    assert cli(run, "amend-parallel")[0] == 0
    return run


def minutes(out: str) -> float:
    return float(re.search(r"Measures: ([0-9.]+) of", out).group(1))


def cli(folder: Path, *argv: str) -> tuple[int, str]:
    return lt_cli("--run", str(folder), *argv)


def evaluation_round(folder: Path, n: int, findings=(MAJOR,)) -> tuple[int, str]:
    work = write_json(folder / "evaluation" / f"r{n}.json", dict(split_evaluation(), round=n))
    write_json(folder / "evaluation" / f"r{n}.audit.json",
               audit(list(findings), round_no=n, target=sha256(work)))
    return cli(folder, "advance")


def amendment_round(folder: Path, n: int, findings=(MAJOR,)) -> tuple[int, str]:
    work = write_json(folder / "amend" / f"r{n}.json", amendment(folder, round_no=n))
    write_json(folder / "amend" / f"r{n}.audit.json",
               audit(list(findings), round_no=n, target=sha256(work)))
    return cli(folder, "advance")


def write_round(folder: Path, n: int, findings=(MAJOR,)) -> tuple[int, str]:
    doc = split_write(n)
    if n > 1:
        doc["responses"] = [{"finding": "F1", "action": "disputed", "note": "the test is right"}]
    write_json(folder / "write" / f"r{n}.json", doc)
    code, out = cli(folder, "advance")
    assert code == 0, out
    write_json(folder / "audit" / f"r{n}.audit.json",
               audit(list(findings), round_no=n, target=digest_now(folder)))
    return cli(folder, "advance")


def refused_write(folder: Path) -> tuple[int, str]:
    write_json(folder / "write" / "r1.json", dict(split_write(), tests=[]))
    return cli(folder, "advance")


def refusals(folder: Path) -> None:
    for _ in range(CAP):
        refused_write(folder)


def refused_amendment(folder: Path) -> tuple[int, str]:
    work = write_json(folder / "amend" / "r1.json", dict(amendment(folder), seams=[]))
    write_json(folder / "amend" / "r1.audit.json", audit(target=sha256(work)))
    return cli(folder, "advance")


def at_the_evaluation_cap(folder: Path) -> None:
    for n in range(1, CAP + 1):
        evaluation_round(folder, n)
    assert state_of(folder)["phase"] == "BLOCKED"


def at_the_amendment_cap(folder: Path) -> None:
    for n in range(1, CAP + 1):
        amendment_round(folder, n)
    assert state_of(folder)["amendment"]["blocked"]


def goes_on(folder: Path) -> None:
    code, out = cli(folder, *UNDER_RULE)
    assert code == 0, out


def refused(folder: Path, reason: str, *argv: str) -> None:
    before = (folder / "state.json").read_bytes()
    code, out = cli(folder, *argv)
    assert code == 1 and reason in out, out
    assert (folder / "state.json").read_bytes() == before


# ---------------------------------------------------------------- the round caps


def test_a_run_at_the_evaluation_cap_goes_on_and_records_the_cap_and_the_rule(run):
    at_the_evaluation_cap(run)
    goes_on(run)
    after = state_of(run)
    assert after["phase"] == "EVALUATE"
    assert not {"blocked", "capped", "ended"} & set(after)  # live again, its clock too
    [entry] = after["standing_rules"]
    assert (entry["cap"], entry["phase"], entry["item"], entry["round"]) == (
        "rounds", "EVALUATE", "evaluation", CAP)
    assert (entry["rule"], entry["why"]) == (RULE, WHY)
    assert "holding findings" in entry["reason"] and entry["applied_at"]


def test_the_time_stopped_at_the_cap_is_not_counted_as_work(run, monkeypatch):
    import lt_run

    at_the_evaluation_cap(run)
    at_the_cap = minutes(cli(run, "status")[1])
    clock = {"now": lt_run.time.time() + 8 * 3600}
    monkeypatch.setattr(lt_run.time, "time", lambda: clock["now"])
    goes_on(run)
    assert minutes(cli(run, "status")[1]) == at_the_cap
    clock["now"] += 600
    assert minutes(cli(run, "status")[1]) == pytest.approx(at_the_cap + 10, abs=0.11)


def test_the_rule_accepts_no_finding_the_next_step_is_another_round(run):
    at_the_evaluation_cap(run)
    goes_on(run)
    code, out = cli(run, "advance")
    after = state_of(run)
    assert code == 0 and (after["phase"], after["round"]) == ("EVALUATE", CAP + 1), out
    assert "evaluation" not in after  # nothing was accepted
    assert "LT_TASK: evaluate" in cli(run, "status")[1]


def test_one_rule_gives_one_more_cap_of_rounds_then_the_run_blocks_again(run):
    at_the_evaluation_cap(run)
    goes_on(run)
    cli(run, "advance")
    for n in range(CAP + 1, 2 * CAP):
        evaluation_round(run, n)
        assert state_of(run)["phase"] == "EVALUATE"
    evaluation_round(run, 2 * CAP)
    assert state_of(run)["phase"] == "BLOCKED"
    goes_on(run)
    assert [e["round"] for e in state_of(run)["standing_rules"]] == [CAP, 2 * CAP]


def test_the_extra_evaluation_rounds_are_not_the_tests_rounds_and_a_tests_cap_goes_on(run):
    """The whole path: a continued evaluation, the tests' own cap at its usual round, that cap
    continued, a fix round, and DONE naming both continued caps."""
    at_the_evaluation_cap(run)
    goes_on(run)
    cli(run, "advance")
    assert evaluation_round(run, CAP + 1, ())[0] == 0
    for n in range(1, CAP + 1):
        write_round(run, n)
    assert (state_of(run)["phase"], state_of(run)["round"]) == ("BLOCKED", CAP)
    goes_on(run)
    assert not (run / "test_contract.json").exists()
    code, out = cli(run, "advance")
    after = state_of(run)
    assert code == 0 and (after["phase"], after["round"]) == ("WRITE", CAP + 1), out
    code, out = write_round(run, CAP + 1, ())
    assert code == 0 and state_of(run)["phase"] == "DONE", out
    assert [e["item"] for e in state_of(run)["standing_rules"]] == ["evaluation", "tests"]
    assert "2 cap(s)" in out and "2 cap(s)" in cli(run, "status")[1]


def test_a_scoped_runs_continued_cap_is_named_when_it_merges(run):
    """The merge makes the DONE run the active one again, whose status knows of no continued cap:
    the scoped run's last `advance` is where the coordinator hears of it."""
    reach_done(run)
    project = run.parents[1]
    code, out = lt_cli("init", "s1", "--spec", str(project / "spec.md"), "--python", sys.executable,
                       "--scope", str(run), "--entries", "T4")
    assert code == 0, out
    scoped = run.parent / "s1"
    accept_evaluation(scoped)
    for _ in range(CAP):
        write_json(scoped / "write" / "r1.json", dict(split_write(), tests=[]))
        cli(scoped, "advance")
    goes_on(scoped)
    rows = [r for r in split_write()["tests"] if r["id"] == "T4"]
    write_json(scoped / "write" / "r1.json", dict(split_write(), tests=rows))
    code, out = cli(scoped, "advance")
    assert code == 0, out
    write_json(scoped / "audit" / "r1.audit.json", audit(target=digest_now(scoped)))
    code, out = cli(scoped, "advance")
    assert code == 0 and "Merged into" in out and "1 cap(s)" in out, out
    assert "standing_rules" not in state_of(run)


# ---------------------------------------------------------------- the refusal cap


def test_a_run_at_the_refusal_cap_goes_on_for_ten_more_and_still_refuses_the_same_work(writing):
    refusals(writing)
    goes_on(writing)
    after = state_of(writing)
    assert (after["phase"], after["round"], after["attempt"]) == ("WRITE", 1, CAP + 1)
    assert after["standing_rules"][0]["cap"] == "refusals"
    assert after["last_refusal"]["errors"]  # the next author still reads what was wrong
    assert "LT_TASK: write-tests" in cli(writing, "status")[1]
    for n in range(CAP + 1, 2 * CAP):
        code, _ = refused_write(writing)
        assert code == 1 and (state_of(writing)["phase"], state_of(writing)["attempt"]) == (
            "WRITE", n + 1)
    refused_write(writing)
    assert state_of(writing)["phase"] == "BLOCKED"
    kept = {p.name for p in (writing / "write").glob("*.refused-*.json")}
    assert kept == {f"r1.refused-{n}.json" for n in range(1, 2 * CAP + 1)}  # none overwritten


def test_a_continued_rounds_attempts_still_carry_from_write_into_audit(writing):
    refusals(writing)
    goes_on(writing)
    write_json(writing / "write" / "r1.json", split_write())
    code, out = cli(writing, "advance")
    assert code == 0 and state_of(writing)["phase"] == "AUDIT", out
    for n in range(CAP + 1, 2 * CAP + 1):
        assert (state_of(writing)["phase"], state_of(writing)["attempt"]) == ("AUDIT", n)
        write_json(writing / "audit" / "r1.audit.json", audit(target="0" * 64))
        assert cli(writing, "advance")[0] == 1
    assert state_of(writing)["phase"] == "BLOCKED"


def test_a_continued_refusal_cap_belongs_to_its_round(writing):
    refusals(writing)
    goes_on(writing)
    write_round(writing, 1)
    assert (state_of(writing)["round"], state_of(writing)["attempt"]) == (2, 1)
    for _ in range(CAP):
        write_json(writing / "write" / "r2.json", dict(split_write(2), tests=[]))
        cli(writing, "advance")
    assert (state_of(writing)["phase"], state_of(writing)["attempt"]) == ("BLOCKED", CAP)


# ---------------------------------------------------------------- the amendment's caps


def test_an_amendment_at_its_round_cap_goes_on_to_another_round(amending):
    old = (amending / "test_contract.json").read_bytes()
    at_the_amendment_cap(amending)
    assert "standing-rule" in cli(amending, "status")[1]
    goes_on(amending)
    after = state_of(amending)
    assert after["phase"] == "AMEND" and not {"blocked", "capped"} & set(after["amendment"])
    [entry] = after["standing_rules"]
    assert (entry["cap"], entry["phase"], entry["item"], entry["round"]) == (
        "rounds", "AMEND", "parallel", CAP)
    code, out = cli(amending, "advance")
    after = state_of(amending)
    assert code == 0 and (after["phase"], after["amendment"]["round"]) == ("AMEND", CAP + 1), out
    assert (amending / "test_contract.json").read_bytes() == old  # nothing was accepted
    code, out = amendment_round(amending, CAP + 1, ())
    assert code == 0, out
    assert state_of(amending)["amendment"]["accepted"] == f"amend/r{CAP + 1}.json"
    assert "1 cap(s)" in cli(amending, "status")[1]


def test_an_amendment_at_its_refusal_cap_goes_on_and_blocks_again_after_ten_more(amending):
    for _ in range(CAP):
        refused_amendment(amending)
    goes_on(amending)
    assert state_of(amending)["amendment"]["attempt"] == CAP + 1
    for _ in range(CAP):
        assert state_of(amending)["phase"] == "AMEND"
        refused_amendment(amending)
    assert state_of(amending)["amendment"]["blocked"]


def test_an_amendment_blocked_by_a_human_stays_blocked(amending):
    cli(amending, "block", "the evidence is disputed")
    refused(amending, "only a round or refusal cap", *UNDER_RULE)


def test_a_contract_changed_while_the_amendment_was_capped_still_blocks_it(amending):
    at_the_amendment_cap(amending)
    write_json(amending / "test_contract.json", {"tests": []})
    changed = (amending / "test_contract.json").read_bytes()
    goes_on(amending)
    cli(amending, "advance")
    code, out = amendment_round(amending, CAP + 1, ())
    assert code == 1 and "not this run's DONE contract" in out, out
    assert (amending / "test_contract.json").read_bytes() == changed
    refused(amending, "only a round or refusal cap", *UNDER_RULE)


# ---------------------------------------------------------------- what stays a person's


def defects(folder: Path) -> None:
    write_json(folder / "write" / "r1.json",
               dict(split_write(), evaluation_defects=["seam signature wrong"]))
    cli(folder, "advance")


def collision(folder: Path) -> None:
    write_json(folder / "write" / "r1.json", dict(split_write(), icaa_outcome="WRITER_COLLISION"))
    cli(folder, "advance")


def pin_gone(folder: Path) -> None:
    write_files(folder.parents[1], {"pyproject.toml": PYPROJECT.split("[dependency-groups]")[0]})
    write_round(folder, 1, ())
    assert "pin re-check" in state_of(folder)["blocked"]


def final_gate_fails(folder: Path) -> None:
    write_json(folder / "write" / "r1.json", split_write())
    cli(folder, "advance")
    write_files(folder.parents[1], {"src/billing/split.py": "def split_bill(total_cents, people):\n"
                                                            "    return [0]\n"})
    write_json(folder / "audit" / "r1.audit.json", audit(target=digest_now(folder)))
    cli(folder, "advance")
    assert "final gate" in state_of(folder)["blocked"]


def human_block(folder: Path) -> None:
    cli(folder, "block", "the spec contradicts itself")


def no_block(folder: Path) -> None:
    """The run stays live: there is no cap to continue."""


@pytest.mark.parametrize("stop", [defects, collision, pin_gone, final_gate_fails,
                                  human_block, no_block])
def test_anything_that_is_not_a_cap_stays_the_humans(writing, stop):
    stop(writing)
    refused(writing, "only a round or refusal cap", *UNDER_RULE)
    assert "standing-rule" not in cli(writing, "status")[1]


def test_a_human_block_recorded_at_a_cap_replaces_it(writing):
    refusals(writing)
    assert "standing-rule" in cli(writing, "status")[1]
    human_block(writing)
    refused(writing, "only a round or refusal cap", *UNDER_RULE)
    assert "standing-rule" not in cli(writing, "status")[1]


@pytest.mark.parametrize("rule, why", [(" ", WHY), (RULE, " ")])
def test_a_rule_without_its_words_or_its_reason_is_refused(writing, rule, why):
    refusals(writing)
    refused(writing, "exact words", "standing-rule", "--rule", rule, "--why", why)


def test_inside_a_code_commander_run_the_cap_stays_the_architects(writing):
    refusals(writing)
    pointer = ".code_commander/current"
    write_files(writing.parents[1], {pointer: "run-1\n"})
    refused(writing, "Code Commander", *UNDER_RULE)
    write_files(writing.parents[1], {pointer: "\n"})  # an ended run holds nothing
    goes_on(writing)


def test_inside_a_code_commander_run_the_amendments_cap_stays_the_architects(amending):
    at_the_amendment_cap(amending)
    write_files(amending.parents[1], {".code_commander/current": "run-1\n"})
    refused(amending, "Code Commander", *UNDER_RULE)
