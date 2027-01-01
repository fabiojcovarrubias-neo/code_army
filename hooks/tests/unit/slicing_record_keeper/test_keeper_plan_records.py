"""What the calls about a plan and its rounds record (RK-4 to RK-7, RK-23)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from hypothesis import example, given
from hypothesis import strategies as st
from record_keeper_files import (
    CONTRACT,
    RECORD,
    RUN,
    A,
    B,
    C,
    D,
    entry,
    filled_contract,
    filled_given,
    filled_record,
    given_slice,
    phase,
    read_contract,
    read_record,
    run_folder,
    watch_replace,
    write_files,
    write_filled_files,
)

from tools.code_commander.slicing_record import (
    record_audit_request,
    record_finished_slice,
    record_plan_verdict,
    record_planning_rounds,
    record_started_slices,
)

TEXTS = st.text(max_size=8)
DEFECTS = st.lists(st.dictionaries(TEXTS, TEXTS, max_size=3), max_size=3)
VERDICT_WORDS = st.sampled_from(["ACCEPTED", "REJECTED"])
VERDICTS = st.lists(
    st.fixed_dictionaries({"plan_digest": TEXTS, "verdict": VERDICT_WORDS, "defects": DEFECTS}),
    max_size=3,
)
ACCEPTED_AA = {"plan_digest": "aa", "verdict": "ACCEPTED", "defects": []}
REJECTED_BB = {"plan_digest": "bb", "verdict": "REJECTED", "defects": [D]}


@given(earlier=st.none() | TEXTS, digest=TEXTS)
@example(earlier=None, digest="aa")
@example(earlier="a1", digest="a2")
@example(earlier="a1", digest="a1")
@example(earlier="a1", digest="aa")
@example(earlier="a1", digest="")
def test_an_audit_request_sets_the_audited_digest(earlier: str | None, digest: str) -> None:
    before = filled_record() | {"audited_plan_digest": earlier}
    with TemporaryDirectory() as folder:
        root = Path(folder)
        write_files(root, before, filled_contract())

        assert record_audit_request(root, RUN, digest) is None

        assert read_record(root) == before | {"audited_plan_digest": digest}


@given(earlier=st.integers(min_value=0), planning_rounds=st.integers(min_value=0))
@example(earlier=3, planning_rounds=5)
@example(earlier=3, planning_rounds=0)
@example(earlier=0, planning_rounds=1)
@example(earlier=3, planning_rounds=10**12 + 1)
def test_planning_rounds_are_set_to_the_given_number(earlier: int, planning_rounds: int) -> None:
    before = filled_record() | {"planning_rounds": earlier}
    with TemporaryDirectory() as folder:
        root = Path(folder)
        write_files(root, before, filled_contract())

        assert record_planning_rounds(root, RUN, planning_rounds) is None

        after = read_record(root)
    assert after == before | {"planning_rounds": planning_rounds}
    assert type(after["planning_rounds"]) is int


@pytest.mark.parametrize(
    ("start", "plan_digest", "verdict", "defects", "replan_reasons", "changes"),
    [
        pytest.param(
            {"audited_plan_digest": "cc"},
            "cc",
            "ACCEPTED",
            [],
            ["x", "y"],
            {
                "accepted_plan_digest": "cc",
                "accepted_replan_reasons": ["x", "y"],
                "planning_rounds": 0,
            },
            id="another plan is accepted",
        ),
        pytest.param(
            {"audited_plan_digest": "a1"},
            "dd",
            "ACCEPTED",
            [],
            [],
            {"accepted_plan_digest": "dd", "accepted_replan_reasons": [], "planning_rounds": 0},
            id="accepted without reasons, not the audited plan",
        ),
        pytest.param(
            {
                "audited_plan_digest": None,
                "accepted_plan_digest": None,
                "accepted_replan_reasons": [],
                "verdicts": [],
            },
            "aa",
            "ACCEPTED",
            [],
            ["z"],
            {
                "accepted_plan_digest": "aa",
                "accepted_replan_reasons": ["z"],
                "planning_rounds": 0,
            },
            id="accepted as the first verdict, no audit recorded",
        ),
        pytest.param(
            {"audited_plan_digest": "bb"},
            "bb",
            "REJECTED",
            [{"kind": "size", "slice": "S1", "item": "", "detail": "600 lines"}],
            ["x", "y"],
            {},
            id="rejected with other reasons",
        ),
        pytest.param(
            {"audited_plan_digest": "aa"},
            "aa",
            "REJECTED",
            [{"kind": "size", "slice": "S1", "item": "", "detail": "600 lines"}],
            ["y"],
            {},
            id="the accepted plan is rejected",
        ),
        pytest.param(
            {
                "audited_plan_digest": "bb",
                "accepted_plan_digest": None,
                "accepted_replan_reasons": [],
                "verdicts": [],
            },
            "bb",
            "REJECTED",
            [],
            [],
            {},
            id="rejected as the first verdict",
        ),
    ],
)
def test_only_an_accepted_verdict_changes_the_accepted_plan(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    start: dict,
    plan_digest: str,
    verdict: str,
    defects: list[dict],
    replan_reasons: list[str],
    changes: dict,
) -> None:
    before = filled_record() | start
    folder = write_files(tmp_path, before, filled_contract())
    contract_bytes = (folder / CONTRACT).read_bytes()
    log = watch_replace(monkeypatch)

    record_plan_verdict(tmp_path, RUN, plan_digest, verdict, defects, replan_reasons)

    added = {"plan_digest": plan_digest, "verdict": verdict, "defects": defects}
    after = read_record(tmp_path)
    assert after == before | changes | {"verdicts": [*before["verdicts"], added]}
    assert type(after["planning_rounds"]) is int
    assert [call.target.name for call in log] == [RECORD]
    assert (folder / CONTRACT).read_bytes() == contract_bytes


@given(
    earlier=VERDICTS,
    planning_rounds=st.integers(min_value=0),
    plan_digest=TEXTS,
    verdict=VERDICT_WORDS,
    defects=DEFECTS,
    replan_reasons=st.lists(TEXTS, max_size=3),
)
@example(
    earlier=[ACCEPTED_AA, REJECTED_BB],
    planning_rounds=3,
    plan_digest="bb",
    verdict="REJECTED",
    defects=[D],
    replan_reasons=["x", "y"],
)
@example(
    earlier=[REJECTED_BB, ACCEPTED_AA, REJECTED_BB],
    planning_rounds=1,
    plan_digest="aa",
    verdict="ACCEPTED",
    defects=[],
    replan_reasons=["y", "x", "y"],
)
@example(
    earlier=[],
    planning_rounds=2,
    plan_digest="",
    verdict="REJECTED",
    defects=[{"kind": "b", "detail": "§"}, {}, {"kind": "a", "item": ""}],
    replan_reasons=[],
)
@example(
    earlier=[ACCEPTED_AA],
    planning_rounds=1,
    plan_digest="",
    verdict="ACCEPTED",
    defects=[D, {}],
    replan_reasons=["x"],
)
@example(
    earlier=[REJECTED_BB] * 10**4,
    planning_rounds=10**12 + 1,
    plan_digest="cc",
    verdict="ACCEPTED",
    defects=[],
    replan_reasons=[],
)
def test_a_verdict_is_added_last_and_unchanged(
    earlier: list[dict],
    planning_rounds: int,
    plan_digest: str,
    verdict: str,
    defects: list[dict],
    replan_reasons: list[str],
) -> None:
    before = filled_record() | {"verdicts": earlier, "planning_rounds": planning_rounds}
    accepted = {
        "accepted_plan_digest": plan_digest,
        "accepted_replan_reasons": replan_reasons,
        "planning_rounds": 0,
    }
    with TemporaryDirectory() as folder:
        root = Path(folder)
        write_files(root, before, filled_contract())

        result = record_plan_verdict(root, RUN, plan_digest, verdict, defects, replan_reasons)

        after = read_record(root)
    assert result is None
    added = {"plan_digest": plan_digest, "verdict": verdict, "defects": defects}
    changes = accepted if verdict == "ACCEPTED" else {}
    assert after == before | changes | {"verdicts": [*earlier, added]}


@pytest.mark.parametrize(
    ("call", "changes", "phases"),
    [
        pytest.param(
            lambda root: record_audit_request(root, RUN, "a2"),
            {"audited_plan_digest": "a2"},
            None,
            id="audit request",
        ),
        pytest.param(
            lambda root: record_planning_rounds(root, RUN, 5),
            {"planning_rounds": 5},
            None,
            id="planning rounds",
        ),
        pytest.param(
            lambda root: record_plan_verdict(root, RUN, "bb", "REJECTED", [D], ["y"]),
            {"verdicts": [*filled_record()["verdicts"], REJECTED_BB]},
            None,
            id="rejected verdict",
        ),
        pytest.param(
            lambda root: record_plan_verdict(root, RUN, "cc", "ACCEPTED", [], ["y"]),
            {
                "accepted_plan_digest": "cc",
                "accepted_replan_reasons": ["y"],
                "planning_rounds": 0,
                "verdicts": [
                    *filled_record()["verdicts"],
                    {"plan_digest": "cc", "verdict": "ACCEPTED", "defects": []},
                ],
            },
            None,
            id="accepted verdict",
        ),
        pytest.param(
            lambda root: record_finished_slice(root, RUN, "S2"),
            {
                "slices": [
                    entry("S1", "done", "r1-S1-1"),
                    entry("S2", "done", "r1-S2-1"),
                    entry("S3", "started", "r1-S3-1"),
                ]
            },
            None,
            id="finished slice",
        ),
        pytest.param(
            lambda root: record_started_slices(
                root, RUN, [*filled_given(), given_slice("S4", "r1-S4-1", [A], "load")]
            ),
            {"slices": [*filled_record()["slices"], entry("S4", "started", "r1-S4-1")]},
            [
                phase("S1", [A, B], "core"),
                phase("S2", [B], "print"),
                phase("S3", [C], "save"),
                phase("S4", [A], "load"),
            ],
            id="started slices",
        ),
    ],
)
def test_a_call_changes_only_what_it_is_said_to_change(
    tmp_path: Path, call: Callable[[Path], object], changes: dict, phases: list[dict] | None
) -> None:
    with_contract, without_contract = tmp_path / "with", tmp_path / "without"
    contract_file = write_filled_files(with_contract) / CONTRACT
    contract_bytes = contract_file.read_bytes()
    write_files(without_contract, filled_record(), None)

    call(with_contract)
    call(without_contract)

    assert read_record(with_contract) == filled_record() | changes
    assert read_record(without_contract) == filled_record() | changes
    if phases is None:  # Only the start of slices writes the build contract.
        assert contract_file.read_bytes() == contract_bytes
        assert not (run_folder(without_contract) / CONTRACT).exists()
    else:
        assert read_contract(with_contract) == {"phases": phases}
        assert read_contract(without_contract) == {"phases": phases}


def test_the_given_lists_are_recorded_as_they_stood(tmp_path: Path) -> None:
    # Every expected value is written out again: a call that changed its own arguments would
    # otherwise change what it is compared with.
    write_filled_files(tmp_path)
    defects = [
        {"kind": "size", "slice": "S2", "item": "FR-2", "detail": "600 lines"},
        {"kind": "size", "slice": "S2", "item": "FR-2", "detail": "600 lines"},
        {"kind": "order", "slice": "S1", "item": "FR-1", "detail": "500 lines"},
        {"kind": "size", "slice": "S2", "item": "FR-2", "detail": "600 lines"},
    ]
    requirements = [
        {"requirement_id": "FR-5", "text": "Print."},
        {"requirement_id": "FR-5", "text": "Print."},
        {"requirement_id": "FR-4", "text": "Add."},
        {"requirement_id": "FR-5", "text": "Print."},
    ]
    slices = [
        *filled_given(),
        given_slice("S6", "r1-S6-1", requirements, "show"),
        given_slice("S4", "r1-S4-1", [dict(A)], "load"),
        given_slice("S5", "r1-S5-1", [dict(B)], "print"),
    ]

    record_plan_verdict(tmp_path, RUN, "cc", "ACCEPTED", defects, ["y", "y", "x", "y"])
    record_started_slices(tmp_path, RUN, slices)

    record = read_record(tmp_path)
    assert record["verdicts"][-1]["defects"] == [
        {"kind": "size", "slice": "S2", "item": "FR-2", "detail": "600 lines"},
        {"kind": "size", "slice": "S2", "item": "FR-2", "detail": "600 lines"},
        {"kind": "order", "slice": "S1", "item": "FR-1", "detail": "500 lines"},
        {"kind": "size", "slice": "S2", "item": "FR-2", "detail": "600 lines"},
    ]
    assert record["accepted_replan_reasons"] == ["y", "y", "x", "y"]
    assert [run["slice_id"] for run in record["slices"]] == ["S1", "S2", "S3", "S6", "S4", "S5"]
    phases = {held["slice_id"]: held for held in read_contract(tmp_path)["phases"]}
    assert phases["S6"]["requirements"] == [
        {"requirement_id": "FR-5", "text": "Print."},
        {"requirement_id": "FR-5", "text": "Print."},
        {"requirement_id": "FR-4", "text": "Add."},
        {"requirement_id": "FR-5", "text": "Print."},
    ]
