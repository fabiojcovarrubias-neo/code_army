"""The re-plan check: a new reason, and what may change in a slice that was started.

SOURCE_OF_TRUTH: cc-slicing/plan_gate.md PG-12 to 18 and the bullet after
PG-18.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from hypothesis import example, given
from hypothesis import strategies as st
from plan_files import (
    CONTRACT,
    Project,
    plan_of,
    planned,
    recorded,
    requirement,
    sound_plan,
    triples,
    verdict,
)

from tools.code_commander.plan_gate import plan_standing

NO_REASON = [("replan-without-new-reason", "", "")]


@pytest.mark.parametrize(("accepted", "accepted_reasons", "reasons", "expected"), [
    pytest.param(None, [], [], [], id="no-accepted-plan"),
    pytest.param("this", ["x"], ["x"], [], id="the-accepted-plan"),
    pytest.param("aa", ["x"], [], NO_REASON, id="no-reason"),
    pytest.param("aa", [], [], NO_REASON, id="no-reason-ever"),
    pytest.param("bb", ["x"], ["x"], NO_REASON, id="no-slice-was-started"),
    pytest.param("aa", ["x", "y"], ["y", "x", "x"], NO_REASON, id="accepted-reasons-only"),
    pytest.param("aa", ["too large"], [" too\n\u00a0large "], NO_REASON, id="other-spacing"),
    pytest.param("aa", [" too\n large"], ["too large", " too\n large"], NO_REASON,
                 id="accepted-other-spacing"),
    pytest.param("aa", ["x"], ["x", " \u00a0\n"], NO_REASON, id="a-blank-reason-more"),
    pytest.param("aa", ["x"], [" \u00a0\n", "x"], NO_REASON, id="a-blank-reason-first"),
    pytest.param("aa", [" too\n large", "too  late"], ["too\tlate", "too\u00a0large "], NO_REASON,
                 id="two-accepted-reasons-other-spacing"),
    pytest.param("aa", [], [""], NO_REASON, id="an-empty-reason"),
    pytest.param("aa", ["x"], ["x", "y"], [], id="one-new-reason"),
    pytest.param("aa", ["x"], ["X", "x"], [], id="another-case-before-an-accepted-one"),
    pytest.param("aa", ["too large"], ["too"], [], id="part-of-an-accepted-reason"),
    pytest.param("aa", ["too"], ["too large"], [], id="an-accepted-reason-and-more"),
    pytest.param("aa", [], [" ", "y"], [], id="the-first-reason-ever-after-a-blank-one"),
])
def test_a_replan_needs_a_new_reason(
        tmp_path: Path, accepted: str | None, accepted_reasons: list[str], reasons: list[str],
        expected: list) -> None:
    project = Project(tmp_path)
    digest = project.write_plan(sound_plan(reasons))
    # A plan accepted before "aa" may be asked about again: that ACCEPTED spares it no check.
    accepted_before = {None: [], "this": [digest], "aa": [digest, "aa"], "bb": ["bb"]}[accepted]
    # Without a re-plan the record has slices that differ from the plan in every way.
    started = {"aa": [recorded("S1", "done", {"FR-1": "Add."}, "core")], "bb": []}.get(accepted, [
        recorded("S1", "done", {"FR-1": "Add two.", "FR-2": "Print the sum."}, "other"),
        recorded("S2", "started", {}, "print"), recorded("S9", "done", {}, "gone")])
    project.write_record(
        accepted=digest if accepted == "this" else accepted, reasons=accepted_reasons,
        verdicts=[verdict(one, "ACCEPTED") for one in accepted_before], started=started)

    answer = plan_standing(tmp_path, "r1")

    assert triples(answer["defects"]) == expected


WHAT_CHANGED = ("what-to-build-changed", "S1", "")
TEXT_CHANGED = ("requirement-changed", "S1", "FR-1")
SECOND_TEXT_CHANGED = ("requirement-changed", "S1", "FR-2")
ADDED = ("requirement-added", "S1", "FR-3")
NOT_THERE = ("requirement-unknown", "S1", "FR-9")
BOTH_ADDED = [("requirement-added", "S1", "FR-1"), ("requirement-added", "S1", "FR-2")]
SLICE_GONE = ("started-slice-gone", "S1", "")
S2_GONE = ("started-slice-gone", "S2", "")
S2_UNPLACED = ("requirement-unplaced", "", "FR-3")
MISSING = ("requirement-missing", "S1", "FR-1")
LEFT_S2 = ("requirement-missing", "S2", "FR-3")
NO_BUILD = ("nothing-to-build", "S1", "")
NOT_QUOTED = ("requirement-not-quoted", "", "FR-1")
BLANK_ADDED = [ADDED, LEFT_S2, ("requirement-not-quoted", "", "FR-3")]
EMPTIED = [MISSING, ("requirement-missing", "S1", "FR-2"), ("requirement-unplaced", "", "FR-1"),
           ("requirement-unplaced", "", "FR-2")]
MOVED_TO_S2 = [("requirement-added", "S2", "FR-1"), ("requirement-added", "S2", "FR-2")]
EACH_CHANGED = [TEXT_CHANGED, ("requirement-changed", "S2", "FR-3"), WHAT_CHANGED,
                ("what-to-build-changed", "S2", "")]
# What happened to S1, and in some changes to S2 too: the defects when S1 is done, and when it is in
# progress. S2 is recorded after it with FR-3: in progress, but in BOTH_ALIKE in S1's state.
BOTH_ALIKE = ("each slice changed", "each requirement in a new slice, its text new")
CHANGES = {
    "each slice changed": (EACH_CHANGED, []),
    "each requirement in a new slice, its text new": (
        [], [MISSING, ("requirement-missing", "S1", "FR-2"), LEFT_S2]),
    "S2 changed, in progress": ([], []),
    "another what_to_build": ([WHAT_CHANGED], []),
    "a new text": ([TEXT_CHANGED], []),
    "both": ([TEXT_CHANGED, WHAT_CHANGED], []),
    "another case": ([TEXT_CHANGED, SECOND_TEXT_CHANGED, WHAT_CHANGED], []),
    "a part, or more": ([TEXT_CHANGED, SECOND_TEXT_CHANGED, WHAT_CHANGED], []),
    "blank texts": ([NO_BUILD, TEXT_CHANGED, NOT_QUOTED, WHAT_CHANGED], [NO_BUILD, NOT_QUOTED]),
    "blank texts were recorded": ([TEXT_CHANGED, WHAT_CHANGED], []),
    "blank texts, recorded blank": ([NO_BUILD, NOT_QUOTED], [NO_BUILD, NOT_QUOTED]),
    "a new text in a new slice": ([], [MISSING]),
    "a requirement more": ([ADDED, LEFT_S2], [ADDED, LEFT_S2]),
    "a requirement more, its text blank": (BLANK_ADDED, BLANK_ADDED),
    "no requirement left, another what_to_build": ([*EMPTIED, WHAT_CHANGED], EMPTIED),
    "an unknown id more": ([NOT_THERE], [NOT_THERE]),
    "nothing was recorded for it": ([*BOTH_ADDED, WHAT_CHANGED], BOTH_ADDED),
    "other spacing": ([], []),
    "the recorded spacing": ([], []),
    "another order": ([], []),
    "gone with S2, it had no requirement": (
        [S2_UNPLACED, SLICE_GONE, S2_GONE], [S2_UNPLACED, S2_GONE]),
    "gone, its requirements moved": ([*MOVED_TO_S2, SLICE_GONE], [*MOVED_TO_S2, SLICE_GONE]),
    "gone, its requirements were removed": ([SLICE_GONE], []),
}

S1_IDS = {  # S1's requirement_ids, where they are not FR-1 and FR-2
    "a requirement more": ["FR-1", "FR-2", "FR-3"],
    "a requirement more, its text blank": ["FR-1", "FR-2", "FR-3"],
    "an unknown id more": ["FR-1", "FR-2", "FR-9"],
    "a new text in a new slice": ["FR-2"],
    "each requirement in a new slice, its text new": [],
    "no requirement left, another what_to_build": [],
    "another order": ["FR-2", "FR-1"],
}
RECORDED_TEXTS = {  # what_to_build and FR-1's text in S1's record, where they are not the plan's
    "blank texts were recorded": (" \n", ""),
    "blank texts, recorded blank": ("", " \n"),
    "the recorded spacing": (" the\n core ", " Add\nall. "),
}
OTHER_TEXTS = {  # S1's what_to_build and the texts of FR-1 and FR-2
    "another case": ("The Core", "add all.", "print the sum."),
    "a part, or more": ("core", "all.", "Print the sum. Twice."),
    "other spacing": (" the\n\u00a0core", "Add\t\u00a0all.\n", "Print the sum."),
    "the recorded spacing": (" the\n core ", " Add\nall. ", "Print the sum."),
    "blank texts": ("", "", "Print the sum."),
    "blank texts, recorded blank": (" ", "", "Print the sum."),
}


def _change_second_slice(plan: dict, change: str, word: str) -> None:
    """Apply `change` to S2, which has FR-3, where the change is one of S2 or of each slice."""
    second, texts = plan["slices"][1], plan["requirements"]
    if change in ("each slice changed", "S2 changed, in progress"):
        second["what_to_build"] = f"store {word}"
        texts[2]["text"] = f"Store {word} it."
    if change == "each requirement in a new slice, its text new":
        for one in texts:
            one["text"] += f" {word}"
        second["requirement_ids"] = []
        plan["slices"].append(planned("S3", ["FR-1", "FR-2", "FR-3"], "more"))


def _change_first_slice(plan: dict, change: str, word: str) -> str:
    """Apply `change` to S1, which has FR-1 and FR-2, and to S2 where it says so; return the
    contract's text."""
    first, texts = plan["slices"][0], plan["requirements"]
    if change in ("another what_to_build", "both", "no requirement left, another what_to_build",
                  "each slice changed"):
        first["what_to_build"] = f"the core {word}"
    if change in ("a new text", "both", "a new text in a new slice",
                  "gone, its requirements moved", "each slice changed"):
        texts[0]["text"] = f"Add {word} all."
    if change in OTHER_TEXTS:
        first["what_to_build"], texts[0]["text"], texts[1]["text"] = OTHER_TEXTS[change]
    first["requirement_ids"] = S1_IDS.get(change, first["requirement_ids"])
    if change == "a new text in a new slice":
        plan["slices"].append(planned("S3", ["FR-1"], "more"))
    if change.startswith("a requirement more"):
        plan["slices"][1]["requirement_ids"].remove("FR-3")
    if change == "a requirement more, its text blank":
        texts[2]["text"] = ""
    if change.startswith("gone"):
        del plan["slices"][:2 if change == "gone with S2, it had no requirement" else 1]
    if change == "gone, its requirements moved":
        plan["slices"][0]["requirement_ids"] += ["FR-1", "FR-2"]
    if change in ("gone with S2, it had no requirement", "gone, its requirements were removed"):
        del texts[:2]
    return "\n".join(one["text"] for one in texts)


@given(state=st.sampled_from(["done", "started"]), change=st.sampled_from(sorted(CHANGES)),
       word=st.text(alphabet="klm", min_size=1, max_size=5))
@example(state="done", change="each slice changed", word="k")
@example(state="done", change="each requirement in a new slice, its text new", word="k")
@example(state="done", change="S2 changed, in progress", word="k")
@example(state="started", change="each slice changed", word="k")
@example(state="started", change="each requirement in a new slice, its text new", word="k")
@example(state="done", change="another what_to_build", word="k")
@example(state="done", change="a new text", word="k")
@example(state="done", change="both", word="k")
@example(state="done", change="another case", word="k")
@example(state="done", change="a part, or more", word="k")
@example(state="done", change="blank texts", word="k")
@example(state="done", change="blank texts were recorded", word="k")
@example(state="done", change="blank texts, recorded blank", word="k")
@example(state="done", change="a requirement more, its text blank", word="k")
@example(state="done", change="no requirement left, another what_to_build", word="k")
@example(state="done", change="a new text in a new slice", word="k")
@example(state="done", change="a requirement more", word="k")
@example(state="done", change="an unknown id more", word="k")
@example(state="done", change="nothing was recorded for it", word="k")
@example(state="done", change="other spacing", word="k")
@example(state="done", change="the recorded spacing", word="k")
@example(state="done", change="another order", word="k")
@example(state="done", change="gone with S2, it had no requirement", word="k")
@example(state="done", change="gone, its requirements moved", word="k")
@example(state="done", change="gone, its requirements were removed", word="k")
@example(state="started", change="another what_to_build", word="k")
@example(state="started", change="a new text", word="k")
@example(state="started", change="both", word="k")
@example(state="started", change="a part, or more", word="k")
@example(state="started", change="blank texts", word="k")
@example(state="started", change="a new text in a new slice", word="k")
@example(state="started", change="a requirement more", word="k")
@example(state="started", change="an unknown id more", word="k")
@example(state="started", change="nothing was recorded for it", word="k")
@example(state="started", change="gone with S2, it had no requirement", word="k")
@example(state="started", change="gone, its requirements moved", word="k")
@example(state="started", change="gone, its requirements were removed", word="k")
def test_one_change_of_a_started_slice(
        tmp_path_factory: pytest.TempPathFactory, state: str, change: str, word: str) -> None:
    plan = plan_of([requirement("FR-1", "Add all."), requirement("FR-2", "Print the sum."),
                    requirement("FR-3", "Store it.")],
                   [planned("S1", ["FR-1", "FR-2"], "the core"), planned("S2", ["FR-3"], "store")],
                   ["y"])
    no_phase = change == "nothing was recorded for it"  # as for a slice without a phase
    had = {} if no_phase or change == "gone with S2, it had no requirement" else {
        "FR-1": "Add all.", "FR-2": "Print the sum."}
    built = "" if no_phase else "the core"
    if change in RECORDED_TEXTS:
        built, had["FR-1"] = RECORDED_TEXTS[change]
    _change_second_slice(plan, change, word)
    project = Project(tmp_path_factory.mktemp("change"),
                      contract_text=_change_first_slice(plan, change, word))
    project.write_plan(plan)
    project.write_record(accepted="aa", reasons=["x"], started=[
        recorded("S1", state, had, built),
        recorded("S2", state if change in BOTH_ALIKE else "started", {"FR-3": "Store it."},
                 "store")])

    answer = plan_standing(project.root, "r1")

    assert triples(answer["defects"]) == CHANGES[change][state == "started"]


UNKNOWN = ("requirement-unknown", "S1", "FR-1")
UNPLACED = ("requirement-unplaced", "", "FR-1")
REPEATED = ("requirement-repeated", "", "FR-1")
IN_S2, IN_S3 = ("requirement-added", "S2", "FR-1"), ("requirement-added", "S3", "FR-1")
KEPT = {"FR-4": "Keep it."}  # a second recorded requirement of S1, still in `requirements`
REMOVED = {"FR-5": "Drop it."}  # one that is gone from `requirements` and from the contract
DROPPED = {"FR-6": "Keep it."}  # one that is gone from `requirements`, but not from the contract
OLD, NEW = "Add one.", "Add two."
SPACED = {"FR-1": " Add\none. "}  # not a second one: FR-1's own recorded text, spaced otherwise
BLANK = {"FR-1": ""}  # FR-1's own recorded text again
FR_6_MISSING = ("requirement-missing", "S1", "FR-6")
NO_CONTRACT = ("contract-unreadable", "", CONTRACT)
OF_A_REPLAN = {"requirement-added", "requirement-missing", "started-slice-gone"}


# S1's state, what S1 has recorded beside FR-1 with its old text, the slices FR-1 stands in, in the
# plan's order (None: the plan has no S1), FR-1's text in the plan (None: `requirements` lacks it),
# whether the contract still holds the recorded text (None: there is no contract), the defects.
@pytest.mark.parametrize(("state", "kept", "slices", "text", "still_holds", "expected"), [
    pytest.param("done", KEPT, ["S4"], NEW, False, [], id="done-new-text-to-not-started"),
    pytest.param("done", KEPT, ["S4"], NEW, True, [], id="done-new-text-old-one-stands"),
    pytest.param("done", KEPT, ["S4"], "Add three.", False, [NOT_QUOTED],
                 id="done-new-text-not-in-contract"),
    pytest.param("done", KEPT, ["S4"], NEW, None, [NO_CONTRACT],
                 id="done-new-text-without-contract"),
    pytest.param("done", KEPT, ["S4", "S5"], NEW, False, [REPEATED], id="done-to-two-not-started"),
    pytest.param("done", KEPT, ["S4"], OLD, True, [MISSING], id="done-recorded-text-moved"),
    pytest.param("done", KEPT, ["S4"], " Add\n\u00a0one. ", True, [MISSING],
                 id="done-recorded-text-other-spacing"),
    pytest.param("done", KEPT, ["S4"], "add one.", True, [], id="done-another-case-to-not-started"),
    pytest.param("done", KEPT, ["S4"], "one.", True, [], id="done-part-of-it-to-not-started"),
    pytest.param("done", KEPT, ["S2"], NEW, False, [IN_S2, MISSING], id="done-to-in-progress"),
    pytest.param("done", KEPT, ["S3"], NEW, False, [IN_S3, MISSING], id="done-to-another-done"),
    pytest.param("done", KEPT, ["S2", "S4"], NEW, False, [IN_S2, MISSING, REPEATED],
                 id="done-to-not-started-and-in-progress"),
    pytest.param("done", KEPT, ["S4", "S2"], NEW, False, [IN_S2, MISSING, REPEATED],
                 id="done-to-not-started-before-in-progress"),
    pytest.param("done", KEPT, [], NEW, False, [MISSING, UNPLACED], id="done-to-no-slice"),
    pytest.param("done", KEPT, ["S1"], None, True, [MISSING, UNKNOWN], id="done-id-unknown"),
    pytest.param("done", KEPT, [], None, False, [], id="done-removed"),
    pytest.param("done", {}, [], None, False, [], id="done-last-one-removed"),
    pytest.param("done", KEPT, [], None, True, [MISSING], id="done-dropped-but-in-contract"),
    pytest.param("started", KEPT, [], None, False, [], id="in-progress-removed"),
    pytest.param("started", {}, [], None, False, [], id="in-progress-last-one-removed"),
    pytest.param("started", KEPT, [], None, True, [MISSING], id="in-progress-dropped"),
    pytest.param("started", KEPT, ["S4"], OLD, True, [MISSING], id="in-progress-moved"),
    pytest.param("started", KEPT, ["S4"], NEW, False, [MISSING], id="in-progress-new-text-moved"),
    pytest.param("started", None, None, None, True, [], id="gone-had-none"),
    pytest.param("started", {}, None, None, False, [], id="gone-all-removed"),
    pytest.param("started", {}, None, NEW, False, [UNPLACED, SLICE_GONE], id="gone-one-required"),
    pytest.param("started", {}, None, None, True, [SLICE_GONE], id="gone-one-in-contract"),
    pytest.param("started", REMOVED, None, None, True, [SLICE_GONE],
                 id="gone-first-in-contract-last-removed"),
    pytest.param("started", KEPT, None, None, False,
                 [("requirement-unplaced", "", "FR-4"), SLICE_GONE],
                 id="gone-first-removed-last-required"),
    pytest.param("started", DROPPED, None, None, False, [SLICE_GONE],
                 id="gone-first-removed-last-in-contract"),
    pytest.param("started", REMOVED, None, NEW, False, [UNPLACED, SLICE_GONE],
                 id="gone-first-required-last-removed"),
    pytest.param("done", None, None, None, True, [SLICE_GONE], id="done-gone-had-none"),
    pytest.param("done", SPACED, [], None, True, [MISSING], id="done-spaced-dropped"),
    pytest.param("started", SPACED, [], None, True, [MISSING], id="in-progress-spaced-dropped"),
    pytest.param("started", SPACED, None, None, True, [SLICE_GONE], id="gone-spaced-in-contract"),
    pytest.param("done", SPACED, ["S4"], SPACED["FR-1"], True, [MISSING],
                 id="done-spaced-recorded-text-moved"),
    pytest.param("done", DROPPED, ["S4"], NEW, False, [FR_6_MISSING],
                 id="done-first-rightly-moved-last-dropped"),
    pytest.param("done", DROPPED, [], None, True, [MISSING, FR_6_MISSING], id="done-two-dropped"),
    pytest.param("done", DROPPED, [], None, False, [FR_6_MISSING],
                 id="done-first-removed-last-dropped"),
    pytest.param("done", REMOVED, [], None, True, [MISSING], id="done-first-dropped-last-removed"),
    pytest.param("done", KEPT, ["S4"], None, True, [MISSING, ("requirement-unknown", "S4", "FR-1")],
                 id="done-id-unknown-in-not-started"),
    pytest.param("done", KEPT, ["S4"], OLD, None, [NO_CONTRACT, MISSING],
                 id="done-moved-without-contract"),
    pytest.param("done", KEPT, [], None, None, [NO_CONTRACT], id="done-removed-without-contract"),
    pytest.param("started", {}, None, OLD, None, [NO_CONTRACT, UNPLACED, SLICE_GONE],
                 id="gone-one-required-without-contract"),
    pytest.param("started", {}, None, None, None, [NO_CONTRACT],
                 id="gone-all-removed-without-contract"),
    pytest.param("done", KEPT, ["S4"], "", False, [NOT_QUOTED], id="done-blank-to-not-started"),
    pytest.param("started", KEPT, [], "", False, [MISSING, NOT_QUOTED, UNPLACED],
                 id="in-progress-blank-to-no-slice"),
    pytest.param("started", {}, None, "", False, [NOT_QUOTED, UNPLACED, SLICE_GONE],
                 id="gone-one-required-its-text-blank"),
    pytest.param("done", BLANK, ["S4"], NEW, False, [], id="done-recorded-blank-to-not-started"),
    pytest.param("done", BLANK, [], NEW, False, [MISSING, UNPLACED],
                 id="done-recorded-blank-to-no-slice"),
    pytest.param("started", BLANK, None, NEW, False, [UNPLACED, SLICE_GONE],
                 id="gone-one-required-recorded-blank"),
    pytest.param("started", BLANK, None, None, None, [NO_CONTRACT],
                 id="gone-recorded-blank-without-contract"),
])
def test_a_requirement_leaves_a_started_slice(
        tmp_path: Path, state: str, kept: dict | None, slices: list[str] | None, text: str | None,
        still_holds: bool | None, expected: list) -> None:
    kept_ids = [item for item in kept or {} if item in KEPT]
    own = {**dict.fromkeys(["S1", *(slices or [])]),  # their order in the plan; the ids follow
           "S1": kept_ids, "S2": ["FR-2"], "S3": ["FR-3"], "S4": [], "S5": []}
    for slice_id in slices or []:
        own[slice_id].append("FR-1")
    if slices is None:
        del own["S1"]
    texts = {"FR-2": "Print it.", "FR-3": "Store it.", **(KEPT if kept == KEPT else {}),
             **({} if text is None else {"FR-1": text})}
    project = Project(tmp_path, contract_text="Print it.\nStore it.\nKeep it.\nAdd two.\nadd one.\n"
                      + "Add\n  one.\n" * bool(still_holds))
    if still_holds is None:
        (tmp_path / CONTRACT).unlink()
    digest = project.write_plan(plan_of(
        [requirement(*pair) for pair in texts.items()],
        [planned(slice_id, ids, slice_id.lower()) for slice_id, ids in own.items()], ["y"]))
    had = {} if kept is None else {"FR-1": OLD, **kept}
    started = [
        recorded("S1", state, had, "s1"), recorded("S3", "done", {"FR-3": "Store it."}, "s3"),
        recorded("S2", "started", {"FR-2": "Print it."}, "s2")]
    project.write_record(accepted="aa", reasons=["x"], started=started)

    answer = plan_standing(tmp_path, "r1")

    assert triples(answer["defects"]) == expected
    for accepted in (digest, None):  # no re-plan: what was started is not compared
        project.write_record(accepted=accepted, started=started)
        assert triples(plan_standing(tmp_path, "r1")["defects"]) == [
            one for one in expected if one[0] not in OF_A_REPLAN]


def _change_the_unstarted(plan: dict) -> None:
    _slice(plan, "S3").update(what_to_build="other", risk="high", estimated_production_lines=7)
    plan["requirements"][3]["text"] = "Store it."


def _divide(plan: dict) -> None:
    _slice(plan, "S3")["requirement_ids"].remove("FR-5")
    plan["slices"].append(planned("S5", ["FR-5"], "half"))


def _remove(plan: dict) -> None:
    plan["slices"].remove(_slice(plan, "S4"))
    del plan["requirements"][5]


def _add(plan: dict) -> None:
    plan["requirements"].append(requirement("FR-7", "Print it."))
    plan["slices"].insert(0, planned("S6", ["FR-7"], "first"))


def _reorder(plan: dict) -> None:
    plan["slices"].reverse()


def _change_started_side_facts(plan: dict) -> None:
    _slice(plan, "S1").update(risk="high", estimated_production_lines=1)
    ids = [one["id"] for one in plan["slices"]]
    _slice(plan, "S2").update(risk="medium", estimated_production_lines=500,
                              depends_on=ids[:ids.index("S2")])


def _reorder_requirements(plan: dict) -> None:
    for one in plan["slices"]:
        one["requirement_ids"].reverse()


def _change_the_one_in_progress(plan: dict) -> None:
    _slice(plan, "S2")["what_to_build"] = "other"
    plan["requirements"][2]["text"] = "Add it."


def _slice(plan: dict, slice_id: str) -> dict:
    return next(one for one in plan["slices"] if one["id"] == slice_id)


FREE = {
    "unstarted-changed": _change_the_unstarted, "unstarted-divided": _divide,
    "unstarted-removed": _remove, "unstarted-added": _add, "slices-reordered": _reorder,
    "requirements-reordered": _reorder_requirements,
    "in-progress-changed": _change_the_one_in_progress,
    "started-estimate-risk-dependency": _change_started_side_facts,
}


@pytest.mark.parametrize("changes", [*[[name] for name in FREE], list(FREE)],
                         ids=[*FREE, "all-together"])
def test_all_else_in_a_replan_is_free(tmp_path: Path, changes: list[str]) -> None:
    names = ["Add it.", "Print it.", "Store it.", "Send it.", "Sort it.", "Show it."]
    texts = {f"FR-{number}": text for number, text in enumerate(names, 1)}
    plan = plan_of([requirement(*pair) for pair in texts.items()],
                   [planned("S1", ["FR-1", "FR-2"], "core"), planned("S2", ["FR-3"], "store"),
                    planned("S3", ["FR-4", "FR-5"], "send"), planned("S4", ["FR-6"], "show")],
                   ["y"])
    for change in changes:
        FREE[change](plan)
    project = Project(tmp_path, contract_text="\n".join(names))
    project.write_plan(plan)
    project.write_record(accepted="aa", reasons=["x"], started=[
        recorded("S1", "done", {"FR-1": "Add it.", "FR-2": "Print it."}, "core"),
        recorded("S2", "started", {"FR-3": "Store it."}, "store")])

    answer = plan_standing(tmp_path, "r1")

    assert answer["defects"] == []
    assert answer["standing"] == "not audited"
