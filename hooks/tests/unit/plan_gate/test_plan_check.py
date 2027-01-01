"""The plan check: every defect of a plan in the format, and no other.

SOURCE_OF_TRUTH: cc-slicing/plan_gate.md PG-5 to 11.
"""

from __future__ import annotations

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
    triples,
)

from tools.code_commander.plan_gate import plan_standing

SPACES = st.text(alphabet=" \t\n\r\x0b\u00a0\u3000", min_size=1, max_size=4)
BLANK = st.text(alphabet=" \t\n\r\x0b\u00a0\u3000", max_size=4)


@st.composite
def quotes(draw: st.DrawFn) -> tuple[str, str, bool]:
    """A contract, a text and whether the contract holds it: some of its words with any spacing,
    also with one word or one letter's case changed; or a blank text."""
    words = draw(st.lists(st.text(alphabet="abcd", min_size=1, max_size=5), min_size=1,
                          max_size=8))
    contract = "".join(word + draw(SPACES) for word in words)
    first = draw(st.integers(0, len(words) - 1))
    quoted = words[first:draw(st.integers(first + 1, len(words)))]
    change = draw(st.sampled_from(["none", "none", "word", "case", "blank"]))
    place = draw(st.integers(0, len(quoted) - 1))
    if change == "word":
        quoted[place] = "other"
    elif change == "case":
        quoted[place] = quoted[place].capitalize()
    text = draw(BLANK) + "".join(word + draw(SPACES) for word in quoted)
    return (contract, draw(BLANK), False) if change == "blank" else (
        contract, text, change == "none")


@given(case=quotes())
@example(case=("Add.\nPrint  the\nsum.\n", "Print the sum.", True))
@example(case=("Print the sum.", " Print\r\n\u00a0the\t\u3000sum.\n", True))
@example(case=("Print\u00a0the\r\nsum.", "Print the sum.", True))
@example(case=("Print the sum.", "rint the su", True))
@example(case=("Print the sum.", "Print a sum.", False))
@example(case=("Print the sum.", "print the sum.", False))
@example(case=("Print the sum.", "Printthe sum.", False))
@example(case=("Print the sum.", "Print sum.", False))
@example(case=("Print the sums", "Print the sum.", False))
@example(case=("Add (a|b)* [x].", "Add (a|b)* [x].", True))
@example(case=("Print *the* sum.", "Print the sum.", False))  # only white space is made the same
@example(case=("Print _the_ sum.", "Print the sum.", False))
@example(case=("Print `the` sum.", "Print the sum.", False))
@example(case=("Print the sum.", "Print *the* _sum_.", False))
@example(case=("Print the sum.", "`Print` the sum.", False))
@example(case=("Print \u201cthe\u201d sum.", 'Print "the" sum.', False))
@example(case=("Print the plan's sum.", "Print the plan\u2019s sum.", False))
@example(case=("Print the \ufb01le.", "Print the file.", False))  # a ligature for its letters
@example(case=("Print the caf\u00e9.", "Print the cafe\u0301.", False))
@example(case=("Print the sum.", "Print\u200bthe sum.", False))  # a zero-width space
@example(case=("Print the sum.", "Pr\u200bint the sum.", False))
@example(case=("Print the sum.", "", False))
@example(case=("Print the sum.", " \n\u00a0", False))
@example(case=("", "Print the sum.", False))
@example(case=(" \n", "", False))
@example(case=("Print the  sum. " * 10**4, "the sum.\nPrint " * 9_999, True))
@example(case=("Print the sum. " * 10**4, "the sum. Print " * 9_999 + "a", False))
def test_a_requirement_is_quoted_from_the_contract(
        tmp_path_factory: pytest.TempPathFactory, case: tuple[str, str, bool]) -> None:
    contract, text, quoted = case
    has_text = bool(contract.strip())  # a contract file may also be empty or blank
    project = Project(tmp_path_factory.mktemp("quote"),
                      contract_text=f"{contract}\nThe end!" if has_text else contract)
    project.write_plan(plan_of([requirement("FR-1", text), requirement("FR-2", "The end!")],
                               [planned("S1", ["FR-1", "FR-2"], "core")]))

    answer = plan_standing(project.root, "r1")

    assert triples(answer["defects"]) == [
        *([] if quoted else [("requirement-not-quoted", "", "FR-1")]),
        *([] if has_text else [("requirement-not-quoted", "", "FR-2")])]


# In the plan's order. A generated plan has at most four slices, so it never has S99.
SLICE_IDS = ("S2", "S10", "S1", "S3", "S99", *(f"S{number}" for number in range(100, 10_100)))
# Whether a requirement is quoted, or its blank text; and the places of the slices it stands in.
REQUIREMENTS = st.lists(st.tuples(st.sampled_from([True, False, "", " \n"]),
                                  st.sets(st.integers(0, 3))), max_size=5)
# A slice's unknown requirement ids, what it builds, its lines, the places it depends on.
SLICES = st.lists(st.tuples(
    st.sets(st.sampled_from(["X-1", "X-2"])),
    st.sampled_from(["core", "core", "", " \n\u00a0"]),
    st.sampled_from([0, 1, 500, 501]) | st.integers(),
    st.sets(st.integers(0, 4))), min_size=1, max_size=4)
OLD, NEW, LEFT = "Changed since.", "Changed text.", "Left the slice."


def _replanned(plan: dict) -> list[dict]:
    """Give the plan's first slice, S2, the requirement FR-91 with a new text, which the contract
    lacks, and the id FR-90, which `requirements` lacks; return the record: S2 done with FR-90 and
    FR-91's old text, among slices the plan lacks: S7 and S9, done, and S8, in progress, which may
    go."""
    plan["requirements"].append(requirement("FR-91", NEW))
    plan["slices"][0]["requirement_ids"] += ["FR-90", "FR-91"]
    return [recorded("S7", "done", {}, "gone"), recorded("S8", "started", {}, "may go"),
            recorded("S2", "done", {"FR-90": LEFT, "FR-91": OLD}, "core"),
            recorded("S9", "done", {}, "gone")]


def _replan_defects(placed: list[str], builds_core: bool, contract_missing: bool) -> list[tuple]:
    """What `_replanned` adds to a plan's defects; the plan's only reason is an accepted one."""
    return [("requirement-unknown", "S2", "FR-90"),
            ("replan-without-new-reason", "", ""), ("started-slice-gone", "S7", ""),
            ("started-slice-gone", "S9", ""),
            ("requirement-changed", "S2", "FR-91"),
            *[("requirement-added", "S2", item) for item in placed],
            *([] if builds_core else [("what-to-build-changed", "S2", "")]),
            *([] if contract_missing else [("requirement-missing", "S2", "FR-90"),
                                           ("requirement-not-quoted", "", "FR-91")])]


@given(requirements=REQUIREMENTS, slices=SLICES, replan=st.booleans(),
       contract_missing=st.booleans())
@example(requirements=[(True, {0})], slices=[(set(), "core", 1, set())], replan=False,
         contract_missing=False)
@example(requirements=[(True, set())], slices=[(set(), "core", 500, set())], replan=False,
         contract_missing=False)
@example(requirements=[(True, {0, 1})],
         slices=[(set(), "core", 1, set()), (set(), "core", 500, {0})], replan=False,
         contract_missing=False)
@example(requirements=[(True, {0, 1, 2})],
         slices=[(set(), "core", 1, set()), (set(), "core", 1, set()), (set(), "core", 1, {0, 1})],
         replan=False, contract_missing=False)
@example(requirements=[(True, set()), (True, {0, 1}), (True, set()), (True, {0, 1})],
         slices=[(set(), "core", 1, set()), (set(), "core", 1, set())], replan=False,
         contract_missing=False)
@example(requirements=[(True, {1}), (True, {1, 2}), (True, {0, 2}), (True, {2})],
         slices=[(set(), "core", 1, set()), (set(), "core", 1, set()), (set(), "core", 1, set())],
         replan=False, contract_missing=False)
@example(requirements=[("", set()), ("", {0}), (" ", {0, 1})],
         slices=[(set(), "core", 1, set()), (set(), "core", 1, set())], replan=False,
         contract_missing=False)
@example(requirements=[(True, set())], slices=[], replan=False, contract_missing=False)
@example(requirements=[], slices=[({"X-1"}, "core", 1, set()), ({"X-1", "X-2"}, "core", 1, set())],
         replan=False, contract_missing=False)
@example(requirements=[], slices=[(set(), "", 1, set()), (set(), " \n\u00a0", 1, set())],
         replan=False, contract_missing=False)
@example(requirements=[], slices=[(set(), "core", 0, set()), (set(), "core", 501, set()),
                                  (set(), "core", -1, set()), (set(), "core", 10**12, set())],
         replan=False, contract_missing=False)
@example(requirements=[], slices=[(set(), "core", 1, {0, 1, 4}), (set(), "core", 1, {0, 1, 2})],
         replan=False, contract_missing=False)
@example(requirements=[(False, {0, 1}), (False, set()), (True, {0})],
         slices=[({"X-1"}, "", 0, {0, 1}), ({"X-1"}, " ", 501, {4})], replan=True,
         contract_missing=False)
@example(requirements=[(False, {0, 1}), (True, set())],
         slices=[({"X-1"}, "", 0, {0, 1}), ({"X-1"}, "core", 501, {4})], replan=True,
         contract_missing=True)
@example(requirements=[(False, {0})] * 10**4, slices=[(set(), "core", 1, set())], replan=False,
         contract_missing=False)
@example(requirements=[], slices=[(set(), "core", 501, {0})] * 10**4, replan=False,
         contract_missing=False)
def test_every_defect_of_a_plan_is_reported(
        tmp_path_factory: pytest.TempPathFactory, requirements: list, slices: list, replan: bool,
        contract_missing: bool) -> None:
    ids = [f"FR-{number}" for number in range(1, len(requirements) + 1)]
    texts = [f"Rule {number}." for number in range(1, len(requirements) + 1)]
    project = Project(tmp_path_factory.mktemp("plan"),
                      contract_text="\n".join([*texts, LEFT]))
    placed = [[item for item, (_, places) in zip(ids, requirements) if place in places]
              for place in range(len(slices))]
    plan = plan_of(
        [requirement(item, quoted if isinstance(quoted, str) else
                     text if quoted else f"Not {text}")
         for item, text, (quoted, _) in zip(ids, texts, requirements)],
        [planned(SLICE_IDS[place], [*sorted(unknown), *placed[place]], builds,
                 [SLICE_IDS[other] for other in sorted(depends)], lines)
         for place, (unknown, builds, lines, depends) in enumerate(slices)], ["x"])
    if replan:
        project.write_record(accepted="aa", reasons=["x"], started=_replanned(plan))
    if contract_missing:
        (project.root / CONTRACT).unlink()
    project.write_plan(plan)
    expected = _replan_defects(placed[0], slices[0][1] == "core",
                               contract_missing) if replan else []
    if contract_missing:
        expected.append(("contract-unreadable", "", CONTRACT))
    for item, (quoted, places) in zip(ids, requirements):
        inside = [place for place in places if place < len(slices)]
        expected += [("requirement-not-quoted", "", item)] * (
            quoted is not True and not contract_missing)
        expected += [("requirement-unplaced", "", item)] * (not inside)
        expected += [("requirement-repeated", "", item)] * (len(inside) > 1)
    for place, (unknown, builds, lines, depends) in enumerate(slices):
        slice_id = SLICE_IDS[place]
        expected += [("requirement-unknown", slice_id, item) for item in unknown]
        expected += [("nothing-to-build", slice_id, "")] * (builds != "core")
        expected += [("estimate-out-of-range", slice_id, "")] * (not 1 <= lines <= 500)
        expected += [("dependency-not-earlier", slice_id, SLICE_IDS[other])
                     for other in depends if other >= place]

    answer = plan_standing(project.root, "r1")

    assert triples(answer["defects"]) == sorted(expected)
    known = [[*ids_there, *(["FR-91"] if replan and place == 0 else [])]
             for place, ids_there in enumerate(placed)]
    assert [(one["slice_id"], [had["requirement_id"] for had in one["requirements"]])
            for one in answer["slices"]] == list(zip(SLICE_IDS, known))
