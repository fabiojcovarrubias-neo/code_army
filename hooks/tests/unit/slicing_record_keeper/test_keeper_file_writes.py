"""How the two files are put in place, and what a stopped call leaves (RK-15, 22, 24, 26)."""

from __future__ import annotations

import errno
import json
import os
from collections.abc import Callable
from pathlib import Path

import pytest
from record_keeper_files import (
    B2,
    CALLS,
    CONTRACT,
    RECORD,
    RECORD_ONLY_CALLS,
    RECORDING_CALLS,
    RUN,
    A,
    B,
    C,
    empty_record,
    entry,
    filled_contract,
    filled_given,
    filled_history,
    filled_progress,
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
    SlicingRecordError,
    plan_history,
    record_started_slices,
    slice_progress,
)

S1_DONE = entry("S1", "done", "r1-S1-1")
S2_STARTED = entry("S2", "started", "r1-S2-1")
S1_GIVEN = given_slice("S1", "r1-S1-1", [A, B], "core")
S2_GIVEN = given_slice("S2", "r1-S2-1", [B], "print")
S3_GIVEN = given_slice("S3", "r1-S3-1", [C], "save")


def _start(*slices: dict) -> Callable[[Path], object]:
    return lambda root: record_started_slices(root, RUN, list(slices))


@pytest.mark.parametrize(
    ("call", "failing", "code", "replaced", "contract_after"),
    [
        *(
            pytest.param(call, 1, errno.EACCES, [RECORD], filled_contract(), id=f"first, {name}")
            for name, call in RECORD_ONLY_CALLS.items()
        ),
        pytest.param(
            RECORD_ONLY_CALLS["audit request"],
            1,
            errno.ENOSPC,
            [RECORD],
            filled_contract(),
            id="first, the disk is full",
        ),
        pytest.param(
            RECORDING_CALLS["started slices"],
            1,
            errno.EACCES,
            [CONTRACT],
            filled_contract(),
            id="first, started slices",
        ),
        pytest.param(
            _start(*filled_given(), given_slice("S4", "r1-S4-1", [A], "load")),
            2,
            errno.EACCES,
            [CONTRACT, RECORD],
            {"phases": [*filled_contract()["phases"], phase("S4", [A], "load")]},
            id="second, a new slice",
        ),
        pytest.param(
            _start(S1_GIVEN, given_slice("S2", "r1-S2-2", [B2, A], "print twice"), S3_GIVEN),
            2,
            errno.EACCES,
            [CONTRACT, RECORD],
            {
                "phases": [
                    phase("S1", [A, B], "core"),
                    phase("S2", [B2, A], "print twice"),
                    phase("S3", [C], "save"),
                ]
            },
            id="second, a started slice given again",
        ),
        pytest.param(
            _start(S1_GIVEN, S3_GIVEN),
            2,
            errno.EACCES,
            [CONTRACT, RECORD],
            {"phases": [phase("S1", [A, B], "core"), phase("S3", [C], "save")]},
            id="second, a started slice leaves",
        ),
    ],
)
def test_a_failed_replace_stops_the_call(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    call: Callable[[Path], object],
    failing: int,
    code: int,
    replaced: list[str],
    contract_after: dict,
) -> None:
    folder = write_filled_files(tmp_path)
    record_bytes = (folder / RECORD).read_bytes()
    contract_bytes = (folder / CONTRACT).read_bytes()
    log = watch_replace(monkeypatch, failing, code)

    with pytest.raises(SlicingRecordError):
        call(tmp_path)

    assert [replacement.target.name for replacement in log] == replaced
    assert (folder / RECORD).read_bytes() == record_bytes
    assert read_contract(tmp_path) == contract_after
    if failing == 1:
        assert (folder / CONTRACT).read_bytes() == contract_bytes


@pytest.mark.parametrize(
    ("files_before", "call", "replaced"),
    [
        *(pytest.param(True, call, [RECORD], id=name) for name, call in RECORD_ONLY_CALLS.items()),
        pytest.param(
            True, RECORDING_CALLS["started slices"], [CONTRACT, RECORD], id="started slices"
        ),
        pytest.param(
            False, RECORDING_CALLS["started slices"], [CONTRACT, RECORD], id="the first files ever"
        ),
    ],
)
def test_a_new_text_replaces_the_old_file_whole(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    files_before: bool,
    call: Callable[[Path], object],
    replaced: list[str],
) -> None:
    root = tmp_path / "project"
    folder = run_folder(root)
    if files_before:
        write_filled_files(root)
    old = {path.name: path.read_bytes() for path in folder.glob("*")}
    for name in old:  # A second name of the old file: it shows any write into that file itself.
        os.link(folder / name, tmp_path / name)
    log = watch_replace(monkeypatch)

    call(root)

    assert [replacement.target.name for replacement in log] == replaced
    for replacement in log:
        name = replacement.target.name
        assert replacement.source.parent.resolve() == folder.resolve()
        assert replacement.target.parent.resolve() == folder.resolve()
        assert replacement.old_bytes == old.get(name)
        assert replacement.new_bytes == (folder / name).read_bytes()
        assert replacement.new_bytes != old.get(name)
    assert {name: (tmp_path / name).read_bytes() for name in old} == old
    assert sorted(path.name for path in folder.iterdir()) == [CONTRACT, RECORD]


@pytest.mark.parametrize(
    ("recorded", "phases", "stopped", "following", "recorded_after", "phases_after"),
    [
        pytest.param(
            [S1_DONE],
            [phase("S1", [A, B], "core")],
            [S1_GIVEN, S2_GIVEN],
            [S1_GIVEN, S2_GIVEN],
            [S1_DONE, S2_STARTED],
            [phase("S1", [A, B], "core"), phase("S2", [B], "print")],
            id="the same call again",
        ),
        pytest.param(
            None,
            None,
            [S3_GIVEN, S2_GIVEN],
            [S3_GIVEN, S2_GIVEN],
            [entry("S3", "started", "r1-S3-1"), S2_STARTED],
            [phase("S3", [C], "save"), phase("S2", [B], "print")],
            id="the first start ever again",
        ),
        pytest.param(
            [S1_DONE],
            [phase("S1", [A, B], "core")],
            [S1_GIVEN, S2_GIVEN],
            [S1_GIVEN, S3_GIVEN],
            [S1_DONE, entry("S3", "started", "r1-S3-1")],
            [phase("S1", [A, B], "core"), phase("S3", [C], "save")],
            id="another slice instead",
        ),
        pytest.param(
            [S1_DONE],
            [phase("S1", [A, B], "core")],
            [S1_GIVEN, S2_GIVEN],
            [S1_GIVEN, given_slice("S2", "r1-S2-2", [B2], "print twice")],
            [S1_DONE, entry("S2", "started", "r1-S2-2")],
            [phase("S1", [A, B], "core"), phase("S2", [B2], "print twice")],
            id="other content of the new slice",
        ),
        pytest.param(
            [S1_DONE, S2_STARTED],
            [phase("S1", [A, B], "core"), phase("S2", [B], "print")],
            [S1_GIVEN],
            [S1_GIVEN, given_slice("S2", "r1-S2-2", [C], "save")],
            [S1_DONE, entry("S2", "started", "r1-S2-2")],
            [phase("S1", [A, B], "core"), phase("S2", [C], "save")],
            id="a slice that was leaving is given again",
        ),
        pytest.param(
            [S1_DONE],
            [phase("S1", [A, B], "core")],
            [given_slice("S1", "r1-S1-1", [B2], "other"), S2_GIVEN],
            [given_slice("S1", "r1-S1-1", [A, B2], "other"), S2_GIVEN],
            [S1_DONE, S2_STARTED],
            [phase("S1", [B], "core"), phase("S2", [B], "print")],
            id="a requirement the done slice has lost",
        ),
    ],
)
def test_the_call_after_a_stopped_one_sets_both_files_right(
    tmp_path: Path,
    recorded: list[dict] | None,
    phases: list[dict] | None,
    stopped: list[dict],
    following: list[dict],
    recorded_after: list[dict],
    phases_after: list[dict],
) -> None:
    before = empty_record() if recorded is None else filled_record() | {"slices": recorded}
    if recorded is not None:
        write_files(tmp_path, before, {"phases": phases})
    with pytest.MonkeyPatch.context() as patch:
        watch_replace(patch, failing=2)
        with pytest.raises(SlicingRecordError):
            record_started_slices(tmp_path, RUN, stopped)

    # Until the next call the record alone says which slices are started.
    assert slice_progress(tmp_path, RUN)["slices"] == before["slices"]
    started = plan_history(tmp_path, RUN)["started_slices"]
    assert [(run["slice_id"], run["state"]) for run in started] == [
        (run["slice_id"], run["state"]) for run in before["slices"]
    ]

    record_started_slices(tmp_path, RUN, following)

    assert read_record(tmp_path) == before | {"slices": recorded_after}
    assert read_contract(tmp_path) == {"phases": phases_after}


@pytest.mark.parametrize("cut", [None, 30], ids=["whole", "cut off"])
def test_a_temporary_file_left_behind_is_not_used(tmp_path: Path, cut: int | None) -> None:
    folder = write_filled_files(tmp_path)
    names = {f"{RECORD}.tmp", f"{CONTRACT}.tmp", "slicing_record.tmp", "build_contract.tmp"}
    # The names the component itself uses: stop its writes of each file and note the sources.
    for name, failing in (("audit request", 1), ("started slices", 2)):
        with pytest.MonkeyPatch.context() as patch:
            log = watch_replace(patch, failing)
            with pytest.raises(SlicingRecordError):
                CALLS[name](tmp_path)
        names |= {replacement.source.name for replacement in log}
    write_filled_files(tmp_path)
    left_record = empty_record() | {"planning_rounds": 9, "slices": [S2_STARTED]}
    left_contract = {"phases": [phase("S2", [A, C], "left behind")]}
    for name in names:
        document = left_contract if "contract" in name else left_record
        text = json.dumps(document, indent=2)
        (folder / name).write_bytes(text.encode("utf-8")[:cut])

    assert plan_history(tmp_path, RUN) == filled_history()
    assert slice_progress(tmp_path, RUN) == filled_progress()

    CALLS["started slices"](tmp_path)
    slices = [*filled_record()["slices"], entry("S4", "started", "r1-S4-1")]
    contract = {"phases": [*filled_contract()["phases"], phase("S4", [A], "load")]}
    assert read_record(tmp_path) == filled_record() | {"slices": slices}
    assert read_contract(tmp_path) == contract

    CALLS["audit request"](tmp_path)
    assert read_record(tmp_path) == filled_record() | {
        "slices": slices,
        "audited_plan_digest": "a2",
    }
    assert read_contract(tmp_path) == contract
