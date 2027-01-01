"""Spec gaps under the improvement scope `all` (D20): an audited `unspecified` triage never closes
its item; the pass collects every gap, stops at WAITING_SPEC for the human's spec, and `resume`
re-triages exactly the gap items once the spec's digest has changed. Under `risk`, and for a state
made before D19, `unspecified` still closes.

Every run is the calc lean project of `test_ptm_lean.scoped_lean_project` (a real `init`, BASELINE,
MUTATION and COMPARISON with a real Gremlins session; three items), or the testing-forces project of
`test_ptm_improve.improving`. Triage rounds are written and audited as the agents would write them.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from conftest import edit_state, ptm_cli, ptm_state
from test_ptm_improve import close_every_item, improving, triage
from test_ptm_lean import close_items, finish_run, read_doc, scoped_lean_project, survived_ids
from test_ptm_run import run_folder

GAPS = {0: ("what is_adult returns for a negative age", "spec.md states no rule for negative ages"),
        2: ("whether total accepts floats", "spec.md names only integer totals")}


def lf_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def gap_fields(index: int) -> dict:
    behaviour, reason = GAPS[index]
    return {"behaviour": behaviour, "reason": reason}


def open_next(project: Path) -> str:
    code, out = ptm_cli("advance")
    assert code == 0, out
    return ptm_state(project)["item"]


def stopped_on_gaps(tmp_path: Path, monkeypatch, spec_addition: str = "") -> tuple[Path, list[str], dict[str, str]]:
    """A calc lean `all` run whose first and last items were triaged `unspecified` and the middle
    one `equivalent`: the run is at WAITING_SPEC. `spec_addition` is appended to the spec before
    the first triage, so the stop records the spec with it. Returns the project, the items and the
    output of each item's triage."""
    project = scoped_lean_project(tmp_path, monkeypatch, "all")
    if spec_addition:
        with (project / "spec.md").open("a", encoding="utf-8") as handle:
            handle.write(spec_addition + "\n")
    items = ptm_state(project)["improvement_items"]
    assert len(items) == 3, items
    outs = {}
    assert open_next(project) == items[0]
    for index, item in enumerate(items):
        assert ptm_state(project)["item"] == item
        verdict = "unspecified" if index in GAPS else "equivalent"
        code, outs[item] = triage(project, verdict, **(gap_fields(index) if index in GAPS else {}))
        assert code == 0, outs[item]
    return project, items, outs


def mutant_rows(project: Path) -> dict[str, dict]:
    return {m["id"]: m for m in read_doc(project, "mutants.json")["mutants"]}


def state_bytes(project: Path) -> bytes:
    return (run_folder(project) / "state.json").read_bytes()


def test_scope_all_collects_every_unspecified_item_and_waits_for_the_spec(tmp_path, monkeypatch):
    project = scoped_lean_project(tmp_path, monkeypatch, "all")
    items = ptm_state(project)["improvement_items"]
    assert len(items) == 3, items
    g1, g2, g3 = items
    assert open_next(project) == g1
    code, out = triage(project, "unspecified", **gap_fields(0))
    assert code == 0, out
    assert ptm_state(project)["phase"] == "IMPROVEMENT" and ptm_state(project)["item"] == g2
    assert g1 in out and "spec gap" in out
    assert triage(project, "equivalent")[0] == 0
    code, out = triage(project, "unspecified", **gap_fields(2))
    assert code == 0, out
    assert ptm_state(project)["phase"] == "WAITING_SPEC"
    assert not (run_folder(project) / "report.json").exists()
    gaps = read_doc(project, "spec_gaps.json")
    assert gaps["spec"] == "spec.md"
    assert gaps["spec_sha256"] == lf_sha256(project / "spec.md")
    assert [g["item"] for g in gaps["gaps"]] == [g1, g3]
    rows = mutant_rows(project)
    for gap, index in zip(gaps["gaps"], (0, 2)):
        row = rows[gap["item"]]
        assert (gap["mutant"]["file"], gap["mutant"]["line"], gap["mutant"]["description"]) == \
            (row["file"], row["line"], row["description"])
        assert (gap["behaviour"], gap["reason"]) == GAPS[index]
    code, status = ptm_cli("status")
    assert code == 0
    for text in (g1, g3, *GAPS[0], *GAPS[2], "resume", "stop"):
        assert text in status, (text, status)
    code, out = ptm_cli("advance")
    assert code == 1 and ptm_state(project)["phase"] == "WAITING_SPEC", out


def test_resume_refuses_a_spec_that_did_not_change(tmp_path, monkeypatch):
    project, _, _ = stopped_on_gaps(tmp_path, monkeypatch)
    spec = project / "spec.md"
    before = state_bytes(project)
    code, out = ptm_cli("resume")
    assert code == 1 and "spec.md" in out and "unchanged" in out, out
    assert state_bytes(project) == before
    original = spec.read_bytes()
    as_lf = original.replace(b"\r\n", b"\n")
    rewritten = as_lf if as_lf != original else as_lf.replace(b"\n", b"\r\n")
    assert rewritten != original
    spec.write_bytes(rewritten)  # line endings only, as git may rewrite them
    code, out = ptm_cli("resume")
    assert code == 1 and "spec.md" in out and "unchanged" in out, out
    assert state_bytes(project) == before
    spec.unlink()
    code, out = ptm_cli("resume")
    assert code == 1 and "spec.md" in out, out
    assert state_bytes(project) == before
    assert ptm_state(project)["phase"] == "WAITING_SPEC"


def amend_and_resume(project: Path) -> tuple[str, str]:
    spec = project / "spec.md"
    old = lf_sha256(spec)
    with spec.open("a", encoding="utf-8") as handle:
        handle.write("A negative age is refused with ValueError.\n")
    code, out = ptm_cli("resume")
    assert code == 0, out
    return old, lf_sha256(spec)


def test_resume_after_an_amendment_retriages_exactly_the_gap_items(tmp_path, monkeypatch):
    project, items, _ = stopped_on_gaps(tmp_path, monkeypatch)
    g1, g2, g3 = items
    g2_before = ptm_state(project)["improvement"][g2]
    old_round = int(Path(ptm_state(project)["improvement"][g1]["triage"]).stem[1:])
    old, new = amend_and_resume(project)
    state = ptm_state(project)
    assert state["phase"] == "IMPROVEMENT" and old != new
    assert state["spec_amendments"] == [{"from": old, "to": new, "items": [g1, g3]}]
    assert state["improvement"][g2] == g2_before
    assert open_next(project) == g1
    state = ptm_state(project)
    assert state["step"] == "triage" and state["round"] > old_round
    code, out = triage(project, "weak_assertion", test="T1")
    assert code == 0 and "PTM_TASK: write-design" in out, out


def test_a_gap_left_unspecified_after_an_amendment_stops_the_run_again(tmp_path, monkeypatch):
    project, items, _ = stopped_on_gaps(tmp_path, monkeypatch)
    g1, _, g3 = items
    _, new = amend_and_resume(project)
    assert open_next(project) == g1
    assert triage(project, "unspecified", **gap_fields(0))[0] == 0
    assert ptm_state(project)["item"] == g3
    assert triage(project, "equivalent")[0] == 0
    assert ptm_state(project)["phase"] == "WAITING_SPEC"
    gaps = read_doc(project, "spec_gaps.json")
    assert [g["item"] for g in gaps["gaps"]] == [g1] and gaps["spec_sha256"] == new
    code, out = ptm_cli("resume")
    assert code == 1 and "unchanged" in out, out


def test_a_resumed_scope_all_run_reports_no_unspecified_closure(tmp_path, monkeypatch):
    project, items, _ = stopped_on_gaps(tmp_path, monkeypatch)
    g1, _, g3 = items
    old, new = amend_and_resume(project)
    assert open_next(project) == g1
    assert triage(project, "equivalent")[0] == 0
    assert ptm_state(project)["item"] == g3
    assert triage(project, "equivalent")[0] == 0
    out = finish_run(project)
    report = read_doc(project, "report.json")
    assert report["closed_unspecified"] == [] and report["improvement_scope"] == "all"
    assert report["spec_amendments"] == [{"from": old, "to": new, "items": [g1, g3]}]
    closed = {c["item"] for c in report["closed"]}
    assert set(survived_ids(project, "mutants-final.json")) <= closed
    assert "Closed as unspecified: 0" in out and "Spec amendments: 1" in out, out


def test_final_under_scope_all_sends_an_old_unspecified_closure_back_to_the_spec(tmp_path, monkeypatch):
    project = scoped_lean_project(tmp_path, monkeypatch, "all")
    g1 = ptm_state(project)["improvement_items"][0]
    close_every_item(project)
    state = ptm_state(project)
    assert state["phase"] == "FINAL" and state["step"] == "checkpoint"
    improvement = dict(state["improvement"])
    improvement[g1] = {"triage": improvement[g1]["triage"], "verdict": "unspecified", "reason": "old closure"}
    edit_state(project, improvement=improvement)  # the record the code before D20 wrote
    code, out = ptm_cli("advance")
    assert code == 0, out
    assert ptm_state(project)["phase"] == "WAITING_SPEC"
    assert [g["item"] for g in read_doc(project, "spec_gaps.json")["gaps"]] == [g1]
    assert not (run_folder(project) / "report.json").exists()


def test_a_scope_all_stop_without_its_spec_file_blocks(tmp_path, monkeypatch):
    project = scoped_lean_project(tmp_path, monkeypatch, "all")
    items = ptm_state(project)["improvement_items"]
    assert open_next(project) == items[0]
    (project / "spec.md").unlink()
    code = 0
    for item in items:
        assert ptm_state(project)["item"] == item
        code, out = triage(project, "unspecified", **gap_fields(0))
    assert code == 1 and "spec.md" in out, out
    assert ptm_state(project)["phase"] == "BLOCKED"
    assert not (run_folder(project) / "spec_gaps.json").exists()


@pytest.mark.parametrize("scope", ["absent", "risk"])
def test_scope_risk_and_a_pre_d19_state_still_close_unspecified(tmp_path, monkeypatch, scope):
    project = improving(tmp_path, monkeypatch)
    state_path = run_folder(project) / "state.json"
    state = json.loads(state_path.read_text(encoding="utf-8"))
    assert state["improvement_scope"] == "risk"
    if scope == "absent":
        del state["improvement_scope"]  # a run folder made before D19 lacks the key
        state_path.write_text(json.dumps(state), encoding="utf-8")
    items = state["improvement_items"]
    close_items(project)
    report = read_doc(project, "report.json")
    assert [c["item"] for c in report["closed_unspecified"]] == [items[0]]
    assert report["spec_amendments"] == []
    assert not (run_folder(project) / "spec_gaps.json").exists()
    code, out = ptm_cli("resume")
    assert code == 1 and "DONE" in out and ptm_state(project)["phase"] == "DONE", out


# ---------------------------------------------------------------- permitted_by_spec (D24, ruling R6)

PERMIT_CLAUSE = "What is_adult returns for a negative age is not part of the interface."
CHANGE = "is_adult answers differently for a negative age"


def ruling_file(tmp_path: Path) -> Path:
    path = tmp_path / "rulings" / "session_rulings.md"
    path.parent.mkdir(parents=True)
    path.write_text("- **R6.** The human rules the negative-age mutant permitted by the spec.\n", encoding="utf-8")
    return path


def permitted(project: Path, approval: Path, **fields):
    return triage(project, "permitted_by_spec", **{
        "behaviour": GAPS[0][0], "reason": "the spec's clause leaves it free; the human's ruling R6 adjudicates it",
        "change": CHANGE, "clause": PERMIT_CLAUSE, "approval": str(approval)} | fields)


def test_a_permitted_by_spec_triage_names_its_change_clause_and_approval():
    from ptm_formats import check_triage

    doc = {"round": 1, "mutant": "g1", "verdict": "permitted_by_spec", "behaviour": "b", "reason": "r"}
    fields = {e.split(":")[0] for e in check_triage(doc, "g1", 1)}
    assert {"change", "clause", "approval"} <= fields, fields
    assert check_triage(doc | {"change": "c", "clause": "k", "approval": "a"}, "g1", 1) == []
    assert check_triage(dict(doc, verdict="equivalent"), "g1", 1) == []


def test_an_adjudicated_resume_lets_permitted_by_spec_close_a_gap_reported_apart(tmp_path, monkeypatch):
    project, items, _ = stopped_on_gaps(tmp_path, monkeypatch, PERMIT_CLAUSE)
    g1, _, g3 = items
    ruling = ruling_file(tmp_path)
    before = state_bytes(project)
    code, out = ptm_cli("resume", "--adjudication", str(ruling.with_name("missing.md")))
    assert code == 1 and state_bytes(project) == before, out
    code, out = ptm_cli("resume", "--adjudication", str(ruling))
    assert code == 0, out
    state = ptm_state(project)
    assert state["phase"] == "IMPROVEMENT" and "spec_amendments" not in state
    [record] = state["adjudications"]
    assert record["items"] == [g1, g3]
    assert record["spec_sha256"] == lf_sha256(project / "spec.md")
    assert record["sha256"] == hashlib.sha256(ruling.read_bytes()).hexdigest()
    assert Path(record["adjudication"]).samefile(ruling)
    assert open_next(project) == g1
    draft = tmp_path / "draft.json"
    draft.write_text(json.dumps({"round": ptm_state(project)["round"], "mutant": g1, "verdict": "permitted_by_spec",
                                 "behaviour": GAPS[0][0], "reason": "r", "change": CHANGE,
                                 "clause": "Negative ages are refused.", "approval": str(ruling)}), encoding="utf-8")
    code, out = ptm_cli("check", "triage", str(draft))  # the agents' own check sees the run-level rule too
    assert code == 1 and "clause" in out, out
    code, out = permitted(project, ruling, clause="Negative ages are refused.")  # not in the spec
    assert code == 1 and ptm_state(project)["item"] == g1, out
    original = ruling.read_bytes()
    ruling.write_bytes(original + b"- g7 is permitted too.\n")  # the ruling edited after it was recorded
    code, out = permitted(project, ruling)
    assert code == 1 and ptm_state(project)["item"] == g1, out
    ruling.write_bytes(original)
    # the same file recorded again, edited, for g3 only: neither the record covering g1 (old digest)
    # nor the one with the file's digest (not covering g1) approves g1; each refusal counts toward FAILURE_CAP
    edited = original + b"- R8. g3 is permitted.\n"
    ruling.write_bytes(edited)
    edit_state(project, adjudications=[record, dict(record, sha256=hashlib.sha256(edited).hexdigest(), items=[g3])])
    code, out = permitted(project, ruling)
    assert code == 1 and ptm_state(project)["item"] == g1, out
    ruling.write_bytes(original)
    edit_state(project, adjudications=[record])
    copy = ruling.with_name("copy.md")
    copy.write_bytes(original)  # a file no adjudication recorded, even with the ruling's very bytes
    code, out = permitted(project, copy)
    assert code == 1 and ptm_state(project)["item"] == g1, out
    code, out = permitted(project, ruling)
    assert code == 0, out
    assert ptm_state(project)["improvement"][g1]["verdict"] == "permitted_by_spec"
    assert ptm_state(project)["item"] == g3
    assert triage(project, "equivalent")[0] == 0
    out = finish_run(project)
    report = read_doc(project, "report.json")
    row = mutant_rows(project)[g1]
    assert report["closed_permitted_by_spec"] == [{
        "item": g1, "mutant": {k: row[k] for k in ("id", "file", "line", "operator", "description")},
        "behaviour": GAPS[0][0], "change": CHANGE, "clause": PERMIT_CLAUSE, "approval": str(ruling),
        "reason": "the spec's clause leaves it free; the human's ruling R6 adjudicates it"}]
    assert report["closed_unspecified"] == []
    assert g1 in survived_ids(project, "mutants-final.json")  # Gremlins' own class is unchanged
    counts = report["mutation"]
    assert counts["permitted_by_spec"] == 1
    assert counts["survived"] == len(survived_ids(project, "mutants-final.json")) - 1
    assert counts["score"] == round(counts["killed"] / (counts["killed"] + counts["survived"] + 1), 4)
    assert "Closed as permitted by the spec: 1" in out and "still counted survived" not in out, out
    assert f"{counts['survived']} survived, 1 permitted by the spec," in out, out


def test_permitted_by_spec_is_refused_without_an_adjudicated_resume(tmp_path, monkeypatch):
    project, items, _ = stopped_on_gaps(tmp_path, monkeypatch, PERMIT_CLAUSE)
    ruling = ruling_file(tmp_path)
    amend_and_resume(project)  # a spec amendment only: no human adjudication is recorded
    assert open_next(project) == items[0]
    code, out = permitted(project, ruling)
    assert code == 1 and ptm_state(project)["item"] == items[0], out
    assert items[0] not in ptm_state(project)["improvement"] or \
        ptm_state(project)["improvement"][items[0]].get("verdict") != "permitted_by_spec"
    code, out = ptm_cli("resume", "--adjudication", str(ruling))
    assert code == 1 and ptm_state(project)["phase"] == "IMPROVEMENT", out
    edit_state(project, phase="WAITING_BUILDER")
    (run_folder(project) / "defects.json").write_text(json.dumps({"defects": []}), encoding="utf-8")
    before = state_bytes(project)
    code, out = ptm_cli("resume", "--adjudication", str(ruling))
    assert code == 1 and state_bytes(project) == before, out


def test_an_amendment_that_drops_a_permitted_clause_reopens_that_closure(tmp_path, monkeypatch):
    project, items, _ = stopped_on_gaps(tmp_path, monkeypatch, PERMIT_CLAUSE)
    g1, _, g3 = items
    ruling = ruling_file(tmp_path)
    assert ptm_cli("resume", "--adjudication", str(ruling))[0] == 0
    assert open_next(project) == g1
    assert permitted(project, ruling)[0] == 0
    assert triage(project, "unspecified", **gap_fields(2))[0] == 0
    assert ptm_state(project)["phase"] == "WAITING_SPEC"
    assert [g["item"] for g in read_doc(project, "spec_gaps.json")["gaps"]] == [g3]
    spec = project / "spec.md"
    with spec.open("a", encoding="utf-8") as handle:
        handle.write("Totals are integers.\n")  # an amendment that keeps the permitted clause
    assert ptm_cli("resume")[0] == 0
    state = ptm_state(project)
    assert state["improvement"][g1]["verdict"] == "permitted_by_spec"
    assert state["spec_amendments"][-1]["items"] == [g3]
    assert open_next(project) == g3
    assert triage(project, "unspecified", **gap_fields(2))[0] == 0
    assert ptm_state(project)["phase"] == "WAITING_SPEC"
    spec.write_text("# Spec\nA negative age is refused with ValueError.\n", encoding="utf-8")  # the clause is gone
    second = ruling.with_name("second.md")
    second.write_text("- R9. g3 stays a gap.\n", encoding="utf-8")
    code, out = ptm_cli("resume", "--adjudication", str(second))  # amended and adjudicated at once
    assert code == 0 and g1 in out and g3 in out, out  # the resume names every item it reopened
    state = ptm_state(project)
    assert g1 not in state["improvement"] and set(state["spec_amendments"][-1]["items"]) == {g1, g3}
    assert state["adjudications"][-1]["items"] == [g3]  # the ruling adjudicates the gap, not the reopened g1
