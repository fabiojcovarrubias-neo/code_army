"""The hook never blocks: what it answers whatever arrives.

SOURCE_OF_TRUTH: cc-slicing/plan_gate.md PG-29, 30.
"""

from __future__ import annotations

import json
from contextlib import nullcontext
from unittest import mock

import pytest
from audit_reports import (
    ACCEPTED,
    MISSING,
    answer_to,
    changed,
    is_one_line,
    report_event,
    under_audit,
)
from hypothesis import example, given
from hypothesis import strategies as st
from plan_files import RECORD_FILE, snapshot

FIELDS = ["hook_event_name", "agent_type", "tool_name", "tool_input", "report", "cwd",
          "session_id"]
VALUES = (st.sampled_from([MISSING, None, True, 7, 1.5, [], {}, ["RUN: r1"], {"message": 7}])
          | st.text(alphabet="ab .\n", max_size=5))
# Bytes that are no event, or a hook's complete report with one field changed.
ARRIVALS = st.binary(max_size=20) | st.tuples(
    st.sampled_from(["handback", "stop"]), st.sampled_from(FIELDS), VALUES)


class UnexpectedError(Exception):
    """An error that no list of expected ones holds."""


# How `os.replace` fails when the record is written.
FAILURES = {"failing replace": PermissionError("held open"),
            "unexpected error": UnexpectedError("nobody\nthought of this"),
            "error without a message": UnexpectedError()}
TROUBLES = ["none", "damaged record", *FAILURES]
NOT_READ = {"handback": {"session_id"}, "stop": {"session_id", "tool_name", "tool_input"}}


def _is_unreadable(arrival: bytes | tuple) -> bool:
    return isinstance(arrival, bytes) or (
        arrival[1] == "hook_event_name" and (arrival[2] == MISSING
                                             or not isinstance(arrival[2], str)))


@given(arrival=ARRIVALS, trouble=st.sampled_from(TROUBLES))
@example(arrival=b"", trouble="none")
@example(arrival=b'{"hook_event_name": "SubagentStop\xff"}', trouble="none")
@example(arrival=b"{", trouble="none")
@example(arrival=b"[]", trouble="none")
@example(arrival=b"{}", trouble="none")
@example(arrival=b'{"hook_event_name": ' + b"1" * 5000 + b"}", trouble="none")  # ValueError
@example(arrival=b"[" * 100_000, trouble="none")  # RecursionError
@example(arrival=("handback", "hook_event_name", MISSING), trouble="none")
@example(arrival=("stop", "hook_event_name", 7), trouble="none")
@example(arrival=("handback", "agent_type", MISSING), trouble="none")
@example(arrival=("stop", "agent_type", ["RUN: r1"]), trouble="none")
@example(arrival=("handback", "tool_name", MISSING), trouble="none")
@example(arrival=("handback", "tool_name", {}), trouble="none")
@example(arrival=("handback", "tool_input", MISSING), trouble="none")
@example(arrival=("handback", "tool_input", ["RUN: r1"]), trouble="none")
@example(arrival=("handback", "report", None), trouble="none")
@example(arrival=("stop", "report", MISSING), trouble="none")
@example(arrival=("stop", "report", 7), trouble="none")
@example(arrival=("handback", "cwd", MISSING), trouble="none")
@example(arrival=("stop", "cwd", 7), trouble="none")
@example(arrival=("handback", "session_id", MISSING), trouble="none")
@example(arrival=("handback", "session_id", MISSING), trouble="damaged record")
@example(arrival=("stop", "session_id", MISSING), trouble="damaged record")
@example(arrival=("handback", "session_id", MISSING), trouble="failing replace")
@example(arrival=("stop", "session_id", MISSING), trouble="failing replace")
@example(arrival=("stop", "session_id", MISSING), trouble="unexpected error")
@example(arrival=("stop", "session_id", MISSING), trouble="error without a message")
def test_whatever_arrives_the_hook_never_blocks(
        tmp_path_factory: pytest.TempPathFactory, arrival: bytes | tuple, trouble: str) -> None:
    project, _ = under_audit(tmp_path_factory.mktemp("hook"))
    if trouble == "damaged record":
        (project.run_folder / RECORD_FILE).write_bytes(b"{")
    before = snapshot(project.root)
    raw = arrival
    if isinstance(arrival, tuple):
        hook, field, value = arrival
        raw = json.dumps(changed(report_event(hook, ACCEPTED, project.root), field, value)
                         ).encode("utf-8")
    complete = isinstance(arrival, tuple) and arrival[1] in NOT_READ[arrival[0]]
    failing = mock.patch("os.replace", side_effect=FAILURES.get(trouble))

    with failing if trouble in FAILURES else nullcontext():
        code, out, err = answer_to(raw)

    assert type(code) is int
    assert out == ""
    if _is_unreadable(arrival) or (complete and trouble != "none"):
        assert code == 1
        assert is_one_line(err)
    else:
        assert code == 0
    after = snapshot(project.root)
    if complete and trouble == "none":
        assert after != before  # the verdict is recorded
    else:  # a failed replace may leave its temporary file, never a changed one
        assert {path: after.get(path) for path in before} == before
        assert trouble in FAILURES or after == before
