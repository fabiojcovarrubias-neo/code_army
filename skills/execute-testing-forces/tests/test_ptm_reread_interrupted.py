"""A re-read of the source contract cut between its two writes, and what the capability probe refuses
(CODE_COMMANDER_CONTRACT_V3.2 §3.6.3 item 9; schema D25). The cut is the real `resume` whose state save
fails, as a file held by another program makes it fail; `contract.json` is written by then. Only the merge
is judged here, so the run is set to DONE after its INIT instead of being driven through every phase.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import ptm_run
import pytest
from conftest import edit_state, ptm_cli, ptm_state
from test_ptm_reread import copy_of, edit_source, entry, refused, resumed, source_of
from test_ptm_run import ADULT, TOTAL, init, project_with, run_folder
from tf_loop import sha256_file


def at_done(tmp_path, monkeypatch, adult: dict = ADULT) -> Path:
    project, contract = project_with(tmp_path, {}, [adult, TOTAL], monkeypatch)
    assert init(project, contract)[0] == 0
    edit_state(project, phase="DONE")
    return project


def cut_reread(project: Path, change) -> dict:
    """`resume` on the source after `change`, stopped at its state save; the source it had read."""
    doc, state = edit_source(project, change), (run_folder(project) / "state.json").read_bytes()

    def held(run) -> None:
        raise PermissionError("state.json is held by another program")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(ptm_run.Run, "save", held)
        with pytest.raises(PermissionError):
            ptm_cli("resume")
    assert (run_folder(project) / "state.json").read_bytes() == state
    assert copy_of(project)["source_sha256"] == sha256_file(source_of(project))  # cut after the merge
    return doc


def test_a_cut_reread_is_repeated_whole_on_the_same_source(tmp_path, monkeypatch):
    """T1 leaves out-of-process here: only the source last read still says its kills are unknown."""
    project = at_done(tmp_path, monkeypatch, ADULT | {"in_process": False})
    doc = cut_reread(project, lambda doc: entry(doc, "T1").update(in_process=True))
    assert resumed(project)["tests"] == doc["tests"]
    state = ptm_state(project)
    assert state["reread"] == {"tests": ["T1"], "out_of_process": True}
    assert state["contract_sha256"] == sha256_file(source_of(project))


def renamed(test_id: str):
    return lambda doc: entry(doc, test_id).update(title="new")


@pytest.mark.parametrize("cut, then", [
    pytest.param(renamed("T1"), renamed("T2"), id="changed back while another entry changes"),
    pytest.param(lambda doc: doc["tests"].remove(entry(doc, "T1")), renamed("T2"), id="dropped and restored"),
    pytest.param(renamed("T1"), None, id="reverted"),
])
def test_a_cut_reread_is_refused_on_any_other_source_until_its_own_is_back(tmp_path, monkeypatch, cut, then):
    """The run's own entries before the cut are gone, so a merge of a third source would keep the cut one's
    entry unmarked, lose an entry, or leave the cut merge in place as if nothing had changed."""
    project = at_done(tmp_path, monkeypatch)
    before = source_of(project).read_bytes()
    doc = cut_reread(project, cut)
    merged = copy_of(project)["source_sha256"]
    source_of(project).write_bytes(before)
    if then:
        edit_source(project, then)
    out = refused(project)
    assert "interrupted" in out and f"{merged}.json" in out
    shutil.copyfile(run_folder(project) / "sources" / f"{merged}.json", source_of(project))
    assert resumed(project)["tests"] == doc["tests"]
    assert ptm_state(project)["reread"]["tests"] == ["T1"]


@pytest.mark.parametrize("name, broken", [
    pytest.param("source_changed", lambda run: False, id="blind to a change"),
    pytest.param("source_changed", lambda run: True, id="takes an unchanged source in"),
    pytest.param("reread_source", lambda run: None, id="resumes without merging"),
])
def test_the_capability_is_false_for_a_resume_that_does_not_deliver_it(monkeypatch, name, broken):
    monkeypatch.setattr(ptm_run, name, broken)
    caps = ptm_run.capabilities(ptm_run.build_parser())
    assert caps["built_pieces"]["resume_on_changed_contract"] is False
