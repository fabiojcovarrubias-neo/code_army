"""The standing of a plan: the checks' defects and the last verdict on this exact plan.

SOURCE_OF_TRUTH: cc-slicing/plan_gate.md PG-2, 4, 7, 19 to 22.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from hypothesis import example, given
from hypothesis import strategies as st
from plan_files import (
    CONTRACT,
    PLAN_FILE,
    Project,
    as_json,
    defect,
    plan_of,
    planned,
    recorded,
    requirement,
    sha256,
    snapshot,
    sound_plan,
    triples,
    verdict,
)

from tools.code_commander.plan_gate import plan_standing

SIZE = defect("size", "S2", "", "600 lines")
OVERLAP = defect("overlap", "S1", "FR-2", " S1 | S2 both do it ")
FROM_THE_AUDITOR = st.lists(st.sampled_from([SIZE, OVERLAP]) | st.builds(
    defect, st.text(min_size=1, max_size=5), st.sampled_from(["", "S1"]), st.just(""),
    st.text(min_size=1, max_size=5)), min_size=1, max_size=3)
VERDICTS = st.lists(st.tuples(
    st.sampled_from(["this", "this", "aa", "bb"]),
    st.none() | FROM_THE_AUDITOR), max_size=6)  # the plan judged, and None for ACCEPTED


@given(verdicts=VERDICTS)
@example(verdicts=[])
@example(verdicts=[("this", None)])
@example(verdicts=[("this", [])])  # the verdict decides, not its defects
@example(verdicts=[("this", [SIZE, OVERLAP, SIZE])])
@example(verdicts=[("this", [SIZE, defect("", "", "", "")])])  # as recorded, also when empty
@example(verdicts=[("this", None), ("this", [SIZE])])
@example(verdicts=[("this", [SIZE]), ("this", None)])
@example(verdicts=[("this", [SIZE]), ("this", [OVERLAP])])
@example(verdicts=[("this", None), ("aa", [SIZE])])
@example(verdicts=[("this", [OVERLAP]), ("aa", None)])
@example(verdicts=[("this", None), ("aa", None)])
@example(verdicts=[("aa", None), ("bb", [SIZE])])
@example(verdicts=[("this", [SIZE] * 10**4), *[("aa", None)] * 10**4])
def test_the_last_verdict_on_this_plan_decides(
        tmp_path_factory: pytest.TempPathFactory, plan_reads: list[str],
        verdicts: list[tuple[str, list[dict] | None]]) -> None:
    plan = plan_of(
        [requirement("FR-1", "Add."), requirement("FR-2", " Print the\nsum. ")],
        [planned("S10", ["FR-2", "FR-1"], " core\n über "), planned("S2", [], "print", ["S10"])],
        ["x", "y"], contract="docs/../docs/c.md")
    project = Project(tmp_path_factory.mktemp("standing"))
    digest = project.write_plan(plan)
    entries = [verdict(digest if judged == "this" else judged,
                       "ACCEPTED" if defects is None else "REJECTED", defects)
               for judged, defects in verdicts]
    accepted = [one["plan_digest"] for one in entries if one["verdict"] == "ACCEPTED"]
    project.write_record(audited=digest, accepted=accepted[-1] if accepted else None,
                         reasons=["x", "y"] if accepted[-1:] == [digest] else ["x"],
                         verdicts=entries)
    before = snapshot(project.root)
    plan_reads.clear()

    answer = plan_standing(project.root, "r1")

    assert len(plan_reads) == 1
    last = ([one for one in entries if one["plan_digest"] == digest] or [None])[-1]
    standing = "not audited" if last is None else {
        "ACCEPTED": "accepted", "REJECTED": "to be corrected"}[last["verdict"]]
    assert answer == {
        "standing": standing, "defects": last["defects"] if last else [],
        "plan_digest": sha256((project.run_folder / PLAN_FILE).read_bytes()),
        "contract": "docs/../docs/c.md",
        "slices": [
            {"slice_id": "S10", "what_to_build": " core\n über ", "requirements": [
                {"requirement_id": "FR-2", "text": " Print the\nsum. "},
                {"requirement_id": "FR-1", "text": "Add."}]},
            {"slice_id": "S2", "what_to_build": "print", "requirements": []}]}
    assert snapshot(project.root) == before


def _answered(slice_id: str, what_to_build: str, requirements: dict[str, str]) -> dict:
    """A slice as the answer has it; `requirements` is id to text."""
    return {"slice_id": slice_id, "what_to_build": what_to_build, "requirements": [
        {"requirement_id": item, "text": text} for item, text in requirements.items()]}


PLAN_P = [_answered("S1", "core", {"FR-1": "Add."}),
          _answered("S2", "print", {"FR-2": "Print the sum."})]
WITH_DEFECTS = [_answered("S2", "core", {"FR-1": " Add.\n"}),  # without the unknown ids
                _answered("S10", " print", {"FR-2": "Print the sum."}),
                _answered("S3", " ", {"FR-3": "", "FR-2": "Print the sum."}),
                _answered("S4", "", {})]
NOT_QUOTED = ("requirement-not-quoted", "", "FR-1")
FROM_THE_RECORD = [SIZE, OVERLAP]  # not in the order the checks' defects are sorted in


def _asked_again(project: Project) -> tuple:
    digest = project.write_plan(sound_plan(["x", "y"]))
    project.write_record(accepted=digest, reasons=["y", "x"], verdicts=[
        verdict("aa", "ACCEPTED"), verdict(digest, "REJECTED", [SIZE]), verdict(digest, "ACCEPTED"),
    ], started=[recorded("S1", "done", {"FR-1": "Add."}, "core"),
                recorded("S2", "started", {"FR-2": "Print the sum."}, "print")])
    return "accepted", [], []


def _contract_changed(project: Project, word: str) -> tuple:
    digest = project.write_plan(sound_plan())
    defects = FROM_THE_RECORD if word == "REJECTED" else []
    project.write_record(accepted=digest, verdicts=[
        verdict(digest, "ACCEPTED"), verdict(digest, word, defects)])
    project.write_contract("Add two.\nPrint the sum.\n")
    return "to be corrected", [NOT_QUOTED], defects


def _contract_gone(project: Project) -> tuple:
    digest = project.write_plan(sound_plan())
    project.write_record(accepted=digest, verdicts=[verdict(digest, "ACCEPTED")])
    (project.root / CONTRACT).unlink()
    return "to be corrected", [("contract-unreadable", "", CONTRACT)], []


def _spacing_changed(project: Project, word: str) -> tuple:
    accepted = word == "ACCEPTED"
    old = project.write_plan(sound_plan(["x"]))
    project.write_record(audited=old, accepted=old if accepted else None,
                         reasons=["x"] if accepted else [],
                         verdicts=[verdict(old, word, [] if accepted else [SIZE])])
    project.write_plan(as_json(sound_plan(["x"])).replace(b",\n", b",\n\n", 1))
    return ("to be corrected", [("replan-without-new-reason", "", "")], []) if accepted else (
        "not audited", [], [])


def _line_feeds_added(project: Project) -> tuple:
    plan = as_json(sound_plan(["x"]))
    old = project.write_plan(plan)
    project.write_record(audited=old, accepted=old, reasons=["x"],
                         verdicts=[verdict(old, "ACCEPTED")])
    project.write_plan(plan + b"\n\n")
    return "to be corrected", [("replan-without-new-reason", "", "")], []


def _recorded_otherwise(project: Project) -> tuple:
    """S1 is done and recorded with other spacing; S2 is in progress, so its texts may differ."""
    project.write_plan(sound_plan(["x", "y"]))
    project.write_record(accepted="aa", reasons=["x"], verdicts=[verdict("aa", "ACCEPTED")],
                         started=[recorded("S1", "done", {"FR-1": " Add.\n"}, "\tcore "),
                                  recorded("S2", "started", {"FR-2": "Print it."}, "show")])
    return "not audited", [], []


def _many_defects(project: Project) -> tuple:
    plan = plan_of(
        [requirement("FR-1", " Add.\n"), requirement("FR-2", "Print the sum."),
         requirement("FR-3", "")],
        [planned("S2", ["a-1", "X-2", "X-10", "FR-1"], "core", lines=501),
         planned("S10", ["X-3", "FR-2"], " print", lines=501),
         planned("S3", ["FR-3", "FR-2"], " "), planned("S4", [], "")])
    digest = project.write_plan(plan)
    project.write_record(verdicts=[verdict(digest, "REJECTED", FROM_THE_RECORD)])
    return "to be corrected", [
        ("estimate-out-of-range", "S10", ""), ("estimate-out-of-range", "S2", ""),
        ("nothing-to-build", "S3", ""), ("nothing-to-build", "S4", ""),
        ("requirement-not-quoted", "", "FR-3"), ("requirement-repeated", "", "FR-2"),
        ("requirement-unknown", "S10", "X-3"), ("requirement-unknown", "S2", "X-10"),
        ("requirement-unknown", "S2", "X-2"), ("requirement-unknown", "S2", "a-1"),
    ], FROM_THE_RECORD


def _empty_plan_without_a_record(project: Project) -> tuple:
    project.write_plan(plan_of([], []))
    return "not audited", [], []


def _one_field_too_many(project: Project, word: str) -> tuple:
    digest = project.write_plan({**sound_plan(), "note": "n"})
    defects = FROM_THE_RECORD if word == "REJECTED" else []
    project.write_record(verdicts=[verdict(digest, word, defects)])
    return "to be corrected", [("plan-unreadable", "", PLAN_FILE)], defects


@pytest.mark.parametrize(("arrange", "word", "slices"), [
    pytest.param(_asked_again, None, PLAN_P, id="accepted-plan-asked-again"),
    pytest.param(_contract_changed, "ACCEPTED", PLAN_P, id="contract-changed-accepted"),
    pytest.param(_contract_changed, "REJECTED", PLAN_P, id="contract-changed-rejected"),
    pytest.param(_contract_gone, None, PLAN_P, id="contract-gone"),
    pytest.param(_spacing_changed, "REJECTED", PLAN_P, id="spacing-changed-rejected"),
    pytest.param(_spacing_changed, "ACCEPTED", PLAN_P, id="spacing-changed-accepted"),
    pytest.param(_line_feeds_added, None, PLAN_P, id="line-feeds-added-accepted"),
    pytest.param(_recorded_otherwise, None, PLAN_P, id="started-slices-recorded-otherwise"),
    pytest.param(_many_defects, None, WITH_DEFECTS, id="defects-sorted-as-texts"),
    pytest.param(_empty_plan_without_a_record, None, [], id="empty-plan-without-a-record"),
    pytest.param(_one_field_too_many, "REJECTED", [], id="plan-out-of-format-rejected"),
    pytest.param(_one_field_too_many, "ACCEPTED", [], id="plan-out-of-format-accepted"),
])
def test_the_checks_come_before_the_verdict(
        tmp_path: Path, arrange, word: str | None, slices: list[dict]) -> None:
    project = Project(tmp_path)
    standing, checks, from_the_auditor = arrange(project, word) if word else arrange(project)

    answer = plan_standing(tmp_path, "r1")

    assert answer["standing"] == standing
    assert triples(answer["defects"][:len(checks)]) == checks
    assert answer["defects"][len(checks):] == from_the_auditor
    assert answer["plan_digest"] == sha256((project.run_folder / PLAN_FILE).read_bytes())
    unreadable = checks == [("plan-unreadable", "", PLAN_FILE)]
    assert answer["contract"] == ("" if unreadable else CONTRACT)
    assert answer["slices"] == slices
