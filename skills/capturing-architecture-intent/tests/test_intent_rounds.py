"""A review loop at its round cap: it stops, or goes on under the human's own standing instructions,
with the cap recorded as reached and the loop's findings still open."""

from __future__ import annotations

from pathlib import Path

import pytest
from intent_rounds import ROUND_CAP
from test_intent import (
    cli,
    denied,
    describe,
    hook,
    intent_run,
    put_review,
    run_dir,
    shell,
    spawn,
    start,
    state,
    to_description,
    write_gchs,
)

RULE = "Do not wait for me at a limit that only counts rounds."
UNDER_RULE = ("standing-rule", "--rule", RULE, "--why", "a round limit, not a design decision")
DESCRIBER = "intent-description-author"


def at_the_description_cap(project: Path, monkeypatch) -> Path:
    run = to_description(project, monkeypatch)
    sha = describe(project)
    for rnd in range(1, ROUND_CAP + 1):
        put_review(project, "description", rnd, sha, ["major"])
    return run


def refused_rule(project: Path, reason: str, *command: str) -> None:
    before = (run_dir(project) / "state.json").read_bytes()
    code, out = cli(*command)
    assert code == 1 and reason in out, out
    assert (run_dir(project) / "state.json").read_bytes() == before


def test_a_loop_at_its_cap_goes_on_with_its_findings_open(project, monkeypatch):
    run = at_the_description_cap(project, monkeypatch)
    cap = ROUND_CAP
    assert "standing-rule" in cli("status")[1]
    code, out = cli(*UNDER_RULE)
    assert code == 0, out
    [entry] = state(project)["standing_rules"]
    assert (entry["loop"], entry["round"], entry["rule"]) == ("description", cap, RULE)
    assert entry["why"] and entry["applied_at"]
    code, out = cli("advance")
    assert code == 1 and f"round {cap} has critical or major findings" in out  # nothing passed
    assert hook(spawn(DESCRIBER, "write-description", cap + 1, run), monkeypatch) is None


def test_one_standing_rule_gives_one_more_cap_of_rounds(project, monkeypatch):
    run = at_the_description_cap(project, monkeypatch)
    cli(*UNDER_RULE)
    cap, sha = ROUND_CAP, cli("digest", "description")[1].strip()
    for rnd in range(cap + 1, 2 * cap + 1):
        refused_rule(project, "not at its cap", *UNDER_RULE)
        put_review(project, "description", rnd, sha, ["major"])
    assert denied(hook(spawn(DESCRIBER, "write-description", 2 * cap + 1, run), monkeypatch))
    assert cli(*UNDER_RULE)[0] == 0
    assert [e["round"] for e in state(project)["standing_rules"]] == [cap, 2 * cap]


def test_the_extra_rounds_of_the_description_are_not_the_gchs_loops(project, monkeypatch):
    run = at_the_description_cap(project, monkeypatch)
    cli(*UNDER_RULE)
    cap = ROUND_CAP
    put_review(project, "description", cap + 1, cli("digest", "description")[1].strip(), [])
    assert cli("advance")[0] == 0 and state(project)["phase"] == "GCHS"
    sha = write_gchs(project, run)
    for rnd in range(1, cap + 1):
        for name in intent_run.GCHS_REVIEWERS:
            put_review(project, name, rnd, sha, ["major"])
    write_gchs_11 = spawn("intent-gchs-author", "write-gchs", cap + 1, run)
    assert denied(hook(write_gchs_11, monkeypatch))
    assert cli(*UNDER_RULE)[0] == 0 and state(project)["standing_rules"][-1]["loop"] == "gchs"
    assert hook(write_gchs_11, monkeypatch) is None


def gchs_rounds(project: Path, sha: str, last: int, severities: list[str], **target) -> None:
    for rnd in range(1, last + 1):
        for name in intent_run.GCHS_REVIEWERS:
            put_review(project, name, rnd, sha, severities, **target)


def test_a_new_gchs_cycle_starts_from_the_first_cap_again(project, monkeypatch):
    run = to_description(project, monkeypatch)
    put_review(project, "description", 1, describe(project), [])
    cli("advance")
    sha = write_gchs(project, run)
    gchs_rounds(project, sha, ROUND_CAP, ["major"], target="description")
    assert cli(*UNDER_RULE)[0] == 0
    assert cli("reopen-description")[0] == 0
    put_review(project, "description", 2, cli("digest", "description")[1].strip(), [])
    assert cli("advance")[0] == 0 and state(project)["phase"] == "GCHS"
    gchs_rounds(project, write_gchs(project, run), ROUND_CAP, ["major"])
    write_gchs_11 = spawn("intent-gchs-author", "write-gchs", ROUND_CAP + 1, run)
    assert denied(hook(write_gchs_11, monkeypatch))


def reopened(project: Path, monkeypatch, closed_at: int) -> Path:
    """A description its audit closed at round `closed_at`, then reopened by a gchs finding."""
    run = to_description(project, monkeypatch)
    sha = describe(project)
    for rnd in range(1, closed_at):
        put_review(project, "description", rnd, sha, ["major"])
    put_review(project, "description", closed_at, sha, [])
    cli("advance")
    gchs_rounds(project, write_gchs(project, run), 1, ["major"], target="description")
    assert cli("reopen-description")[0] == 0
    return run


def test_a_reopened_description_is_not_closed_by_the_audit_that_missed_the_finding(
        project, monkeypatch):
    reopened(project, monkeypatch, closed_at=1)
    code, out = cli("advance")
    assert code == 1 and "reopened" in out
    assert state(project)["phase"] == "DESCRIPTION" and state(project)["reopen"]


def test_a_loop_that_closed_at_its_cap_takes_no_rule(project, monkeypatch):
    run = at_the_description_cap(project, monkeypatch)
    sha = cli("digest", "description")[1].strip()
    put_review(project, "description", ROUND_CAP, sha, [])
    refused_rule(project, "not at its cap", *UNDER_RULE)
    assert denied(hook(spawn(DESCRIBER, "write-description", ROUND_CAP + 1, run), monkeypatch))


def test_a_reopening_fixed_by_the_cap_round_takes_no_rule(project, monkeypatch):
    run = reopened(project, monkeypatch, closed_at=ROUND_CAP - 1)
    description = run / intent_run.DESCRIPTION
    description.write_text(description.read_text("utf-8") + "\nRestored [H1].\n", "utf-8")
    sha = cli("digest", "description")[1].strip()
    put_review(project, "description", ROUND_CAP, sha, [])
    refused_rule(project, "not at its cap", *UNDER_RULE)
    assert cli("advance")[0] == 0


def test_a_description_reopened_at_its_cap_goes_on_under_a_standing_rule(project, monkeypatch):
    run = reopened(project, monkeypatch, closed_at=ROUND_CAP)
    assert "standing-rule" in cli("status")[1]
    fix = spawn(DESCRIBER, "write-description", ROUND_CAP + 1, run)
    assert denied(hook(fix, monkeypatch))
    code, out = cli(*UNDER_RULE)
    assert code == 0, out
    assert cli("advance")[0] == 1  # the finding is still owed
    assert hook(fix, monkeypatch) is None


def test_a_pause_waits_for_the_human(project, monkeypatch):
    at_the_description_cap(project, monkeypatch)
    cli("pause", "the idea contradicts itself")
    refused_rule(project, "not at its cap", *UNDER_RULE)


def test_a_recorded_blocker_stays_the_humans(project, monkeypatch):
    at_the_description_cap(project, monkeypatch)
    cli("block", "the idea contradicts itself")
    refused_rule(project, "not at its cap", *UNDER_RULE)


def test_a_standing_rule_never_answers_a_question_put_to_the_human(project, monkeypatch):
    start(project, monkeypatch)
    refused_rule(project, "not at its cap", *UNDER_RULE)


@pytest.mark.parametrize("rule, why", [(" ", "a round limit"), (RULE, " ")])
def test_a_standing_rule_needs_its_words_and_its_reason(project, monkeypatch, rule, why):
    at_the_description_cap(project, monkeypatch)
    refused_rule(project, "exact words", "standing-rule", "--rule", rule, "--why", why)


def test_only_the_coordinator_applies_a_standing_rule(project, monkeypatch):
    at_the_description_cap(project, monkeypatch)
    command = "python3.12 -I scripts/intent_run.py standing-rule --rule x --why y"
    assert denied(hook(shell(command, DESCRIBER), monkeypatch))
