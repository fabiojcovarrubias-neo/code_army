"""What `plan_history` and `slice_progress` give back (RK-1, RK-2, RK-17 to RK-20)."""

from __future__ import annotations

import json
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
    D,
    disk,
    empty_record,
    entry,
    filled_contract,
    filled_history,
    filled_progress,
    filled_record,
    given_slice,
    phase,
    read_contract,
    read_record,
    run_folder,
    write_files,
    write_filled_files,
)

from tools.code_commander.slicing_record import (
    plan_history,
    record_audit_request,
    record_plan_verdict,
    record_planning_rounds,
    record_started_slices,
    slice_progress,
)

TEXTS = st.text(max_size=8)
DIGESTS = st.none() | TEXTS
VERDICTS = st.lists(
    st.fixed_dictionaries(
        {
            "plan_digest": TEXTS,
            "verdict": st.sampled_from(["ACCEPTED", "REJECTED"]),
            "defects": st.lists(st.dictionaries(TEXTS, TEXTS, max_size=2), max_size=2),
        }
    ),
    max_size=4,
)
STATES = st.sampled_from(["started", "done"])
REQUIREMENTS = st.lists(
    st.fixed_dictionaries({"requirement_id": TEXTS, "text": TEXTS}),
    max_size=3,
    unique_by=lambda requirement: requirement["requirement_id"],
)
STARTED_SLICES = st.lists(
    st.fixed_dictionaries(
        {"slice_id": TEXTS, "state": STATES, "requirements": REQUIREMENTS, "what_to_build": TEXTS}
    ),
    max_size=5,
    unique_by=lambda started: started["slice_id"],
)
SLICE_RUNS = st.lists(
    st.fixed_dictionaries({"slice_id": TEXTS, "state": STATES, "run_name": TEXTS}),
    max_size=5,
    unique_by=lambda run: run["slice_id"],
)
S1_DONE = {"slice_id": "S1", "state": "done", "requirements": [A], "what_to_build": "core"}
S2_STARTED = {"slice_id": "S2", "state": "started", "requirements": [B], "what_to_build": "print"}
S3_NOTHING_LEFT = S1_DONE | {"slice_id": "S3", "requirements": []}
S4_NO_TEXT = S2_STARTED | {"slice_id": "S4", "what_to_build": ""}
ACCEPTED_AA = {"plan_digest": "aa", "verdict": "ACCEPTED", "defects": []}
REJECTED_BB = {"plan_digest": "bb", "verdict": "REJECTED", "defects": [D]}


@pytest.mark.parametrize(
    "contract",
    [None, {"phases": [phase("S1", [A], "core")]}],
    ids=["neither file", "a build contract only"],
)
def test_an_absent_file_counts_as_its_empty_form(tmp_path: Path, contract: dict | None) -> None:
    if contract is not None:
        write_files(tmp_path, None, contract)
    before = disk(tmp_path)

    assert plan_history(tmp_path, "r1") == {
        "audited_plan_digest": None,
        "accepted_plan_digest": None,
        "verdicts": [],
        "accepted_replan_reasons": [],
        "started_slices": [],
    }
    progress = slice_progress(tmp_path, "r1")
    assert progress == {"slices": [], "planning_rounds": 0, "audit_without_verdict": False}
    assert type(progress["planning_rounds"]) is int
    assert progress["audit_without_verdict"] is False
    assert disk(tmp_path) == before

    # Each call that can start from an absent record, each time with the record absent again.
    record_started_slices(tmp_path, "r1", [given_slice("S2", "r1-S2-1", [B], "print")])
    started = [entry("S2", "started", "r1-S2-1")]
    assert read_record(tmp_path) == empty_record() | {"slices": started}
    assert read_contract(tmp_path) == {"phases": [phase("S2", [B], "print")]}

    record_file = run_folder(tmp_path) / RECORD
    record_file.unlink()
    record_audit_request(tmp_path, "r1", "aa")
    assert read_record(tmp_path) == empty_record() | {"audited_plan_digest": "aa"}
    record_file.unlink()
    record_planning_rounds(tmp_path, "r1", 2)
    assert read_record(tmp_path) == empty_record() | {"planning_rounds": 2}
    record_file.unlink()
    record_plan_verdict(tmp_path, "r1", "bb", "REJECTED", [D], [])
    assert read_record(tmp_path) == empty_record() | {"verdicts": [REJECTED_BB]}


def _no_folder(root: Path) -> None:
    """Leave the project without a run folder."""


def _files_and_temporary_files(root: Path) -> None:
    folder = write_filled_files(root)
    whole = json.dumps(empty_record(), indent=2)
    for name in (f"{RECORD}.tmp", f".{CONTRACT}.tmp", "slicing_record.tmp", "tmp1a2b3c"):
        (folder / name).write_text(whole, encoding="utf-8")
    (folder / f"{CONTRACT}.tmp").write_text('{"phases": [', encoding="utf-8")


def _files_in_another_layout(root: Path) -> None:
    folder = write_filled_files(root)
    for name, document in ((RECORD, filled_record()), (CONTRACT, filled_contract())):
        text = json.dumps(document, sort_keys=True, separators=(" ,", " :"))
        (folder / name).write_text(f"\n {text} \n\n", encoding="utf-8")


def _files_without_the_phase_of_s2(root: Path) -> None:
    first, _, third = filled_contract()["phases"]
    write_files(root, filled_record(), {"phases": [first, third]})


def _record_without_a_build_contract(root: Path) -> None:
    write_files(root, filled_record(), None)


def _filled_history_without_phases(*slice_ids: str) -> dict:
    """Return the filled files' history when these slices have no phase."""
    history = filled_history()
    for started in history["started_slices"]:
        if started["slice_id"] in slice_ids:
            started.update(requirements=[], what_to_build="")
    return history


@pytest.mark.parametrize(
    ("prepare", "history", "progress"),
    [
        pytest.param(
            _no_folder,
            {
                "audited_plan_digest": None,
                "accepted_plan_digest": None,
                "verdicts": [],
                "accepted_replan_reasons": [],
                "started_slices": [],
            },
            {"slices": [], "planning_rounds": 0, "audit_without_verdict": False},
            id="no run folder",
        ),
        pytest.param(
            _files_and_temporary_files, filled_history(), filled_progress(), id="temporary files"
        ),
        pytest.param(
            _files_in_another_layout, filled_history(), filled_progress(), id="another layout"
        ),
        pytest.param(
            _files_without_the_phase_of_s2,
            _filled_history_without_phases("S2"),
            filled_progress(),
            id="a slice without a phase",
        ),
        pytest.param(
            _record_without_a_build_contract,
            _filled_history_without_phases("S1", "S2", "S3"),
            filled_progress(),
            id="no build contract",
        ),
    ],
)
def test_an_answer_changes_nothing_on_disk(
    tmp_path: Path, prepare: Callable[[Path], None], history: dict, progress: dict
) -> None:
    prepare(tmp_path)
    before = disk(tmp_path)

    assert plan_history(tmp_path, RUN) == history
    assert disk(tmp_path) == before
    assert slice_progress(tmp_path, RUN) == progress
    assert disk(tmp_path) == before


@given(
    audited=DIGESTS,
    accepted=DIGESTS,
    verdicts=VERDICTS,
    reasons=st.lists(TEXTS, max_size=3),
    started_slices=STARTED_SLICES,
    unrecorded_phases=st.integers(min_value=0, max_value=2),
    phases_reversed=st.booleans(),
)
@example(
    audited=None,
    accepted="aa",
    verdicts=[ACCEPTED_AA],
    reasons=["x"],
    started_slices=[S1_DONE, S2_STARTED],
    unrecorded_phases=0,
    phases_reversed=False,
)
@example(
    audited="cc",
    accepted=None,
    verdicts=[REJECTED_BB, REJECTED_BB, ACCEPTED_AA],
    reasons=["y", "x", "y"],
    started_slices=[S2_STARTED, S3_NOTHING_LEFT, S1_DONE, S4_NO_TEXT],
    unrecorded_phases=1,
    phases_reversed=True,
)
@example(
    audited="",
    accepted="",
    verdicts=[],
    reasons=[],
    started_slices=[],
    unrecorded_phases=1,
    phases_reversed=False,
)
@example(
    audited="a",
    accepted="b",
    verdicts=[],
    reasons=[],
    started_slices=[S1_DONE | {"slice_id": f"S{number}"} for number in range(10**4)],
    unrecorded_phases=0,
    phases_reversed=False,
)
def test_plan_history_gives_back_what_is_recorded(
    audited: str | None,
    accepted: str | None,
    verdicts: list[dict],
    reasons: list[str],
    started_slices: list[dict],
    unrecorded_phases: int,
    phases_reversed: bool,
) -> None:
    record = {
        "audited_plan_digest": audited,
        "accepted_plan_digest": accepted,
        "accepted_replan_reasons": reasons,
        "verdicts": verdicts,
        "planning_rounds": 4,
        "slices": [entry(s["slice_id"], s["state"], "r1-S-1") for s in started_slices],
    }
    # Longer than any drawn slice_id, so none of these phases belongs to a recorded slice.
    unrecorded = [phase(f"unrecorded-{n}", [A], "other") for n in range(unrecorded_phases)]
    recorded = [phase(s["slice_id"], s["requirements"], s["what_to_build"]) for s in started_slices]
    if phases_reversed:  # The record's order counts, not the build contract's.
        recorded.reverse()
    with TemporaryDirectory() as folder:
        root = Path(folder)
        write_files(root, record, {"phases": unrecorded + recorded})

        history = plan_history(root, RUN)

    assert history == {
        "audited_plan_digest": audited,
        "accepted_plan_digest": accepted,
        "verdicts": verdicts,
        "accepted_replan_reasons": reasons,
        "started_slices": started_slices,
    }


@pytest.mark.parametrize(
    ("contract", "contents"),
    [
        pytest.param(None, [([], ""), ([], ""), ([], "")], id="no build contract"),
        pytest.param(
            {"phases": [phase("S1", [A], "core"), phase("S3", [B], "print")]},
            [([A], "core"), ([], ""), ([B], "print")],
            id="a slice between two that have one",
        ),
        pytest.param(
            {"phases": [phase("S2", [B], "print"), phase("S3", [A], "core")]},
            [([], ""), ([B], "print"), ([A], "core")],
            id="the first slice, a done one",
        ),
    ],
)
def test_a_slice_without_a_phase_has_empty_content(
    tmp_path: Path, contract: dict | None, contents: list[tuple[list[dict], str]]
) -> None:
    write_files(tmp_path, filled_record(), contract)

    started_slices = plan_history(tmp_path, RUN)["started_slices"]

    states = [("S1", "done"), ("S2", "started"), ("S3", "started")]
    assert started_slices == [
        {
            "slice_id": slice_id,
            "state": state,
            "requirements": requirements,
            "what_to_build": what_to_build,
        }
        for (slice_id, state), (requirements, what_to_build) in zip(states, contents, strict=True)
    ]


@given(slices=SLICE_RUNS, planning_rounds=st.integers(min_value=0), verdicts=VERDICTS)
@example(
    slices=[entry("S1", "done", "r1-S1-1"), entry("S2", "started", "r1-S2-1")],
    planning_rounds=2,
    verdicts=[ACCEPTED_AA],
)
@example(
    slices=[entry("S9", "started", "r1-S9-3"), entry("S1", "done", "r1-S1-1")],
    planning_rounds=1,
    verdicts=[REJECTED_BB, ACCEPTED_AA],
)
@example(slices=[], planning_rounds=0, verdicts=[])
@example(
    slices=[entry(f"S{number}", "done", f"r1-S{number}-1") for number in range(10**4)],
    planning_rounds=10**12 + 1,
    verdicts=[],
)
def test_slice_progress_gives_back_slices_and_rounds(
    slices: list[dict], planning_rounds: int, verdicts: list[dict]
) -> None:
    record = empty_record() | {
        "slices": slices,
        "planning_rounds": planning_rounds,
        "verdicts": verdicts,
    }
    contract = {"phases": [phase(run["slice_id"], [A], "core") for run in slices]}
    with TemporaryDirectory() as folder:
        root = Path(folder)
        write_files(root, record, contract)

        progress = slice_progress(root, RUN)

    assert progress == {
        "slices": slices,
        "planning_rounds": planning_rounds,
        "audit_without_verdict": False,
    }
    assert type(progress["planning_rounds"]) is int
    assert type(progress["audit_without_verdict"]) is bool


@pytest.mark.parametrize(
    ("audited", "verdicts", "expected"),
    [
        pytest.param(None, [], False, id="no audit"),
        pytest.param(None, [ACCEPTED_AA], False, id="no audit, a verdict"),
        pytest.param("aa", [], True, id="no verdict"),
        pytest.param("", [], True, id="an empty digest is not null"),
        pytest.param("aa", [REJECTED_BB], True, id="another digest has the verdict"),
        pytest.param("aa", [ACCEPTED_AA], False, id="accepted"),
        pytest.param("bb", [REJECTED_BB], False, id="rejected"),
        pytest.param("aa", [ACCEPTED_AA, REJECTED_BB], False, id="accepted, not the last"),
        pytest.param("bb", [REJECTED_BB, ACCEPTED_AA], False, id="rejected, not the last"),
        pytest.param(
            "bb", [ACCEPTED_AA, REJECTED_BB, ACCEPTED_AA], False, id="neither first nor last"
        ),
    ],
)
def test_an_audit_waits_until_its_digest_has_a_verdict(
    tmp_path: Path, audited: str | None, verdicts: list[dict], expected: bool
) -> None:
    # The accepted digest "aa" stands in every row: it must not decide the answer.
    record = filled_record() | {"audited_plan_digest": audited, "verdicts": verdicts}
    write_files(tmp_path, record, filled_contract())

    assert slice_progress(tmp_path, RUN)["audit_without_verdict"] is expected


@given(
    audited=TEXTS,
    others=st.lists(TEXTS, max_size=4),
    verdict=st.sampled_from(["ACCEPTED", "REJECTED"]),
    place=st.none() | st.integers(min_value=0, max_value=4),
)
@example(audited="aa", others=["bb", "cc"], verdict="REJECTED", place=1)
@example(audited="aa", others=["bb", "cc"], verdict="ACCEPTED", place=None)
def test_only_a_verdict_on_the_audited_digest_ends_the_audit(
    audited: str, others: list[str], verdict: str, place: int | None
) -> None:
    # The prefix makes every other digest longer than the audited one, so never equal to it.
    digests = [f"other-{audited}{other}" for other in others]
    if place is not None:
        digests.insert(place, audited)
    verdicts = [{"plan_digest": digest, "verdict": verdict, "defects": []} for digest in digests]
    record = empty_record() | {"audited_plan_digest": audited, "verdicts": verdicts}
    with TemporaryDirectory() as folder:
        root = Path(folder)
        write_files(root, record, None)

        progress = slice_progress(root, RUN)

    assert progress["audit_without_verdict"] is (place is None)
