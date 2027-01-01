"""Which verdict of the slice auditor is recorded, and what the hook says when none is.

SOURCE_OF_TRUTH: cc-slicing/plan_gate.md PG-24, 25, 27, 28, 31 and §6.
"""

from __future__ import annotations

import json
import shutil
from functools import partial
from pathlib import Path

import pytest
from audit_reports import (
    ACCEPTED,
    AUDITOR,
    MISSING,
    REASONS,
    REJECTED,
    answer_to,
    changed,
    is_one_line,
    record_of,
    report_event,
    under_audit,
)
from plan_files import (
    PLAN_FILE,
    RECORD_FILE,
    Project,
    as_json,
    defect,
    plan_of,
    planned,
    sha256,
    snapshot,
    sound_plan,
    verdict,
)

COMPLETE = {
    "ACCEPTED": ("The plan holds.\n\nRUN: CS-4-r2\nI read every slice.\nVERDICT: ACCEPTED\n\nDone.",
                 []),
    "REJECTED": ("Two things are wrong.\nRUN: CS-4-r2\n\nVERDICT: REJECTED\nThe first:\n"
                 "DEFECT: size | S2 | FR-2 | 600 lines\nAnd in the whole plan:\n"
                 "DEFECT: gap |  |  | no slice says a | b or c\n"
                 "DEFECT: overlap | S1 | | S2 does it too\n"
                 "DEFECT: size | S2 | FR-2 | 600 lines\nDone.",  # given twice
                 [defect("size", "S2", "FR-2", "600 lines"),
                  defect("gap", "", "", "no slice says a | b or c"),
                  defect("overlap", "S1", "", "S2 does it too"),
                  defect("size", "S2", "FR-2", "600 lines")]),
}


@pytest.mark.parametrize("word", ["ACCEPTED", "REJECTED"])
@pytest.mark.parametrize(("hook", "other_hook"), [
    ("handback", "stop"), ("stop", "handback"), ("stop-auto-mode", "handback")])
def test_a_complete_report_is_recorded(tmp_path: Path, plan_reads: list[str], hook: str,
                                       other_hook: str, word: str) -> None:
    text, defects = COMPLETE[word]
    too_large = as_json(plan_of(  # the check's matter; the digest is of the bytes as they are
        [], [planned("S1", [], "core", lines=501)], REASONS)).replace(b"\n", b"\r\n")
    (tmp_path / ".git").mkdir()
    named, other = Project(tmp_path, "CS-4-r2"), Project(tmp_path, "r1")
    for project in (named, other):
        digest = project.write_plan(too_large)
        project.write_record(audited=digest, verdicts=[verdict("aa", "REJECTED")])
    before = snapshot(other.run_folder)
    entry = verdict(digest, word, defects)
    accepted = word == "ACCEPTED"
    expected = {"audited_plan_digest": digest, "accepted_plan_digest": digest if accepted else None,
                "accepted_replan_reasons": REASONS if accepted else [], "planning_rounds": 0,
                "slices": [], "verdicts": [verdict("aa", "REJECTED"), entry]}
    plan_reads.clear()

    answer = answer_to(json.dumps(report_event(hook, text, tmp_path)).encode("utf-8"))

    assert len(plan_reads) == 1  # the digest and the reasons come from the same bytes
    assert answer == (0, "", "")
    assert type(answer[0]) is int
    assert record_of(named) == expected
    assert snapshot(other.run_folder) == before
    again = answer_to(json.dumps(report_event(other_hook, text, tmp_path)).encode("utf-8"))
    assert again == (0, "", "")
    assert record_of(named) == {**expected, "verdicts": [*expected["verdicts"], entry]}


SOUND = [defect("size", "S2", "FR-2", "600 lines")]


@pytest.mark.parametrize(("report", "word", "defects"), [
    pytest.param(ACCEPTED, "ACCEPTED", [], id="accepted"),
    pytest.param("VERDICT:REJECTED\r\nDEFECT:size|S2|FR-2|600 lines\r\nRUN:r1", "REJECTED", SOUND,
                 id="no-spaces-other-order"),
    pytest.param(" \tRUN:  r1 \n  VERDICT:\tREJECTED  \n DEFECT:  size |S2  |  FR-2|  600 lines ",
                 "REJECTED", SOUND, id="spaces-dropped"),
    pytest.param(REJECTED + "run: r9\nThe VERDICT: ACCEPTED\nA DEFECT: none\nRUNS: r9\n"
                 "VERDICTS: ACCEPTED\nDEFECTS: one\n", "REJECTED", SOUND, id="other-lines"),
    pytest.param("RUN: r1\nVERDICT: REJECTED\nDEFECT: gap ||| |a||b\u2028VERDICT: ACCEPTED|",
                 "REJECTED", [defect("gap", "", "", "|a||b\u2028VERDICT: ACCEPTED|")],
                 id="bars-in-the-detail"),
    pytest.param("RUN: r1\nVERDICT: REJECTED\n" + "DEFECT: size | S2 | FR-2 | 600 lines\n" * 10**4,
                 "REJECTED", SOUND * 10**4, id="very-many-defects"),
    pytest.param("", None, [], id="empty"),
    pytest.param("VERDICT: ACCEPTED\n", None, [], id="no-run"),
    pytest.param("RUN:\nr1\nVERDICT: ACCEPTED\n", None, [], id="run-name-empty"),
    pytest.param("RUN: \n" + ACCEPTED, None, [], id="two-runs-one-empty"),
    pytest.param(ACCEPTED + "RUN: \n", None, [], id="two-runs-the-last-empty"),
    pytest.param("RUN: r1\nVERDICT:\nACCEPTED\n", None, [], id="verdict-empty"),
    pytest.param("VERDICT: \n" + ACCEPTED, None, [], id="two-verdicts-one-empty"),
    pytest.param(ACCEPTED + "VERDICT: \n", None, [], id="two-verdicts-the-last-empty"),
    pytest.param(ACCEPTED + "DEFECT:\n", None, [], id="accepted-with-an-empty-defect"),
    pytest.param(REJECTED + "DEFECT:\n", None, [], id="rejected-with-an-empty-defect-too"),
    pytest.param("  RUN: r1\n" + ACCEPTED, None, [], id="two-runs"),
    pytest.param("RUN: r2 or r3\n" + ACCEPTED, None, [], id="two-runs-one-out-of-the-format"),
    pytest.param(ACCEPTED + "RUN: r2 or r3\n", None, [],
                 id="two-runs-the-last-out-of-the-format"),
    pytest.param("RUN: r9\nVERDICT: ACCEPTED\n", None, [], id="run-without-a-folder"),
    pytest.param("RUN: ../r1\nVERDICT: ACCEPTED\n", None, [], id="run-name-out-of-the-folder"),
    pytest.param("RUN: r1/../r1\nVERDICT: ACCEPTED\n", None, [], id="run-name-back-to-the-folder"),
    pytest.param("RUN: r1 | 0123456789abcdef\nVERDICT: ACCEPTED\n", None, [], id="run-name-more"),
    pytest.param("RUN: r_1\nVERDICT: ACCEPTED\n", None, [], id="run-name-with-an-underscore"),
    pytest.param("RUN: r1\n", None, [], id="no-verdict"),
    pytest.param(ACCEPTED + "VERDICT: ACCEPTED\n", None, [], id="two-verdicts"),
    pytest.param(REJECTED + "VERDICT: ACCEPTED\n", None, [], id="contradicting-verdicts"),
    pytest.param("RUN: r1\nVERDICT: REJECTED because S2 is too large\nVERDICT: ACCEPTED\n", None,
                 [], id="contradicting-verdicts-one-out-of-the-format"),
    pytest.param(ACCEPTED + "VERDICT: REJECTED because S2 is too large\n", None, [],
                 id="contradicting-verdicts-the-last-out-of-the-format"),
    pytest.param("RUN: r1\nVERDICT: INCONCLUSIVE\n", None, [], id="another-word"),
    pytest.param("RUN: r1\nVERDICT: accepted\n", None, [], id="verdict-in-another-case"),
    pytest.param("RUN: r1\nVERDICT: ACCEPTED with thanks\n", None, [], id="more-than-the-word"),
    pytest.param("RUN: r1\nVERDICT: REJECTED\n", None, [], id="rejected-without-defect"),
    pytest.param(ACCEPTED + "DEFECT: size | S2 | FR-2 | 600 lines\n", None, [],
                 id="accepted-with-defect"),
    pytest.param(ACCEPTED + "DEFECT: S2 is too large\n", None, [],
                 id="accepted-with-defect-out-of-the-format"),
    pytest.param(REJECTED + "DEFECT: size | S1 | 600 lines\n", None, [], id="three-parts"),
    pytest.param(REJECTED + "DEFECT:  | S1 | | 600 lines\n", None, [], id="empty-kind"),
    pytest.param(REJECTED + "DEFECT: size | S1 | | \n", None, [], id="empty-detail"),
    *[pytest.param(REJECTED.replace("DEFECT:", f"DEFECT:{bad}\nDEFECT:"), None, [],
                   id=f"{name}-before-a-sound-one")
      for name, bad in [("empty-defect", ""), ("three-parts", " size | S1 | 600 lines"),
                        ("empty-kind", "  | S1 | | 600 lines"),
                        ("empty-detail", " size | S1 | | ")]],
])
def test_only_a_report_in_the_format_is_usable(tmp_path: Path, report: str, word: str | None,
                                               defects: list[dict]) -> None:
    project, digest = under_audit(tmp_path)
    shutil.copytree(project.run_folder, tmp_path / ".code_commander" / "r1")  # "../r1" is here
    shutil.copytree(project.run_folder, project.run_folder.with_name("r_1"))
    for path in list(project.run_folder.iterdir()):  # where an empty run name leads
        shutil.copy(path, project.run_folder.parent)
    before = snapshot(tmp_path)

    code, out, err = answer_to(json.dumps(report_event("stop", report, tmp_path)).encode("utf-8"))

    assert (code, out) == (0, "")
    if word is None:
        assert is_one_line(err)
        assert snapshot(tmp_path) == before
    else:
        assert err == ""
        assert record_of(project)["verdicts"] == [verdict(digest, word, defects)]


def _change_one_byte(project: Project) -> None:
    path = project.run_folder / PLAN_FILE
    path.write_bytes(path.read_bytes() + b"\n")


def _damage_record(project: Project) -> None:
    (project.run_folder / RECORD_FILE).write_bytes(b"{")


def _delete_plan_and_damage_record(project: Project) -> None:
    (project.run_folder / PLAN_FILE).unlink()
    _damage_record(project)


# Each sound but for one fault: its JSON can be read and gives the reasons.
WITH_REASONS = sound_plan(REASONS)
FIRST_SLICE, SECOND_SLICE = WITH_REASONS["slices"]
OUT_OF_FORMAT = {
    "unknown-field": as_json({**WITH_REASONS, "note": "n"}),
    "no-risk": as_json({**WITH_REASONS, "slices": [
        FIRST_SLICE, {name: SECOND_SLICE[name] for name in SECOND_SLICE if name != "risk"}]}),
    "id-twice": as_json({**WITH_REASONS, "slices": [FIRST_SLICE, SECOND_SLICE, SECOND_SLICE]}),
    "key-twice": as_json(WITH_REASONS).replace(b"{", b'{"contract": "docs/c.md", ', 1),
    "byte-order-mark": b"\xef\xbb\xbf" + as_json(WITH_REASONS),
}


def _audit_a_plan(project: Project, plan: bytes) -> None:
    project.write_record(audited=project.write_plan(plan))


def _audit_a_plan_out_of_format_and_damage_record(project: Project) -> None:
    _audit_a_plan(project, OUT_OF_FORMAT["unknown-field"])
    _damage_record(project)


def _accept_already(project: Project) -> None:
    digest = project.write_plan(sound_plan(REASONS))
    project.write_record(audited=digest, accepted=digest, reasons=REASONS,
                         verdicts=[verdict(digest, "ACCEPTED")])


def _reject_already(project: Project) -> None:
    digest = project.write_plan(sound_plan(REASONS))
    project.write_record(audited=digest, verdicts=[verdict(digest, "REJECTED", SOUND)])


def _audit_another_plan(project: Project) -> None:
    """The plan on disk is the accepted one, while another is under audit."""
    digest = project.write_plan(sound_plan(REASONS))
    project.write_record(audited="bb", accepted=digest, reasons=REASONS,
                         verdicts=[verdict(digest, "ACCEPTED")])


def _audit_an_empty_plan(project: Project) -> None:
    """Its reasons are none, as a first plan's are; the plan accepted before it had one."""
    digest = project.write_plan(plan_of([], [], contract=""))
    project.write_record(audited=digest, accepted="aa", reasons=["x"],
                         verdicts=[verdict("aa", "ACCEPTED")])


RECORDED, NOT_DUE, NOT_RECORDED = "recorded", "nothing to record", "not recorded"


@pytest.mark.parametrize("report", [ACCEPTED, REJECTED], ids=["accepted", "rejected"])
@pytest.mark.parametrize("hook", ["handback", "stop"])
@pytest.mark.parametrize(("arrange", "field", "value", "expected"), [
    pytest.param(None, "agent_type", AUDITOR, RECORDED, id="plan-as-audited"),
    pytest.param(None, "session_id", MISSING, RECORDED, id="no-session-id"),
    pytest.param(_accept_already, "agent_type", AUDITOR, RECORDED, id="plan-accepted-already"),
    pytest.param(_reject_already, "agent_type", AUDITOR, RECORDED, id="plan-rejected-before"),
    pytest.param(_audit_an_empty_plan, "agent_type", AUDITOR, RECORDED, id="plan-empty"),
    pytest.param(None, "agent_type", "cc-pair-auditor", NOT_DUE, id="another-agent"),
    pytest.param(None, "agent_type", "cc-slice-auditor-2", NOT_DUE, id="agent-with-more-after"),
    pytest.param(None, "agent_type", "my-cc-slice-auditor", NOT_DUE, id="agent-with-more-before"),
    pytest.param(None, "agent_type", "CC-Slice-Auditor", NOT_DUE, id="agent-in-another-case"),
    pytest.param(None, "agent_type", f" {AUDITOR} ", NOT_DUE, id="agent-with-white-space"),
    pytest.param(None, "report", "All done.", NOT_DUE, id="another-agents-own-words"),
    pytest.param(None, "agent_type", MISSING, NOT_DUE, id="agent-missing"),
    pytest.param(_damage_record, "agent_type", "cc-pair-auditor", NOT_DUE,
                 id="another-agent-and-record-damaged"),
    pytest.param(None, "hook_event_name", "PostToolUse", NOT_DUE, id="another-event"),
    pytest.param(None, "hook_event_name", "", NOT_DUE, id="event-name-empty"),
    pytest.param(_change_one_byte, "agent_type", AUDITOR, NOT_RECORDED, id="plan-changed"),
    pytest.param(lambda project: (project.run_folder / PLAN_FILE).unlink(), "agent_type", AUDITOR,
                 NOT_RECORDED, id="plan-deleted"),
    *[pytest.param(partial(_audit_a_plan, plan=plan), "agent_type", AUDITOR, NOT_RECORDED,
                   id=f"plan-out-of-format-{fault}") for fault, plan in OUT_OF_FORMAT.items()],
    pytest.param(_audit_another_plan, "agent_type", AUDITOR, NOT_RECORDED,
                 id="plan-accepted-but-another-under-audit"),
    pytest.param(lambda project: project.write_record(), "agent_type", AUDITOR, NOT_RECORDED,
                 id="no-audit-asked-for"),
    pytest.param(_delete_plan_and_damage_record, "agent_type", AUDITOR, NOT_RECORDED,
                 id="plan-deleted-and-record-damaged"),
    pytest.param(_audit_a_plan_out_of_format_and_damage_record, "agent_type", AUDITOR,
                 NOT_RECORDED, id="plan-out-of-format-and-record-damaged"),
    pytest.param(None, "report", "RUN: r9\nVERDICT: ACCEPTED\n", NOT_RECORDED,
                 id="run-without-a-folder"),
    pytest.param(None, "report", "", NOT_RECORDED, id="report-empty"),
    pytest.param(_damage_record, "report", ACCEPTED + "DEFECT: S2 is too large\n", NOT_RECORDED,
                 id="report-unusable-and-record-damaged"),
])
def test_only_a_due_verdict_is_recorded(tmp_path: Path, arrange, field: str, value: str,
                                        expected: str, hook: str, report: str) -> None:
    project, _ = under_audit(tmp_path)
    if arrange:
        arrange(project)
    earlier = record_of(project) if expected == RECORDED else {}
    before = snapshot(tmp_path)
    agent = "cc-pair-auditor" if value == "All done." else AUDITOR
    event = changed(report_event(hook, report, tmp_path, agent), field, value)

    code, out, err = answer_to(json.dumps(event).encode("utf-8"))

    assert (code, out) == (0, "")
    assert is_one_line(err) if expected == NOT_RECORDED else err == ""
    if expected == RECORDED:
        plan = (project.run_folder / PLAN_FILE).read_bytes()
        word, defects = ("ACCEPTED", []) if report == ACCEPTED else ("REJECTED", SOUND)
        recorded_now = record_of(project)
        assert recorded_now["verdicts"] == [*earlier["verdicts"],
                                            verdict(sha256(plan), word, defects)]
        assert recorded_now["accepted_replan_reasons"] == (
            json.loads(plan)["replan_reasons"] if word == "ACCEPTED"
            else earlier["accepted_replan_reasons"])
    else:
        assert snapshot(tmp_path) == before
