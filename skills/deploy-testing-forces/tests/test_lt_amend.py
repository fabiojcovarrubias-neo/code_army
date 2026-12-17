"""`lt_run.py amend-parallel` on a DONE run made before seams carried `resources` (WP-amend
spec_1 §3, acceptance A1-A17): the evaluator determines every seam's and test's resources, an
auditor checks them, and a clean audit re-projects only `forces.parallel` onto the contract on
disk through `lt_contract`; everything else of the run stays as it was, and every failure leaves
the contract's bytes alone. Runs reach DONE through the production clean path (real gate, real
red checks)."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import lt_contract
import pytest
from conftest import (
    SEAM,
    accept_evaluation,
    amendment,
    audit,
    digest_now,
    finding,
    init_run,
    lt_cli,
    make_split_project,
    pre_r4_done,
    reach_done,
    sha256,
    split_evaluation,
    split_write,
    state_of,
    widen_stubs,
    write_json,
)

PTM_SCRIPTS = Path(__file__).resolve().parents[2] / "execute-testing-forces" / "scripts"
if str(PTM_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(PTM_SCRIPTS))

CONTRACT = "test_contract.json"
BEFORE = Path("amend") / "test_contract.before.json"
SECOND_SEAM = {"name": "billing.cache.round_cents", "path": "src/billing/cache.py",
               "symbol": "round_cents", "signature": "def round_cents(value)", "resources": []}
EXTRA_STUB = {"path": "src/billing/ledger.py", "symbol": "post", "signature": "def post(entry)"}


@pytest.fixture
def run(tmp_path, monkeypatch):
    """A fresh run in EVALUATE on a split_bill project."""
    return init_run(make_split_project(tmp_path / "p"), monkeypatch)


@pytest.fixture
def pre_r4(run):
    pre_r4_done(run)
    return run


def cli(folder: Path, *argv: str) -> tuple[int, str]:
    return lt_cli("--run", str(folder), *argv)


def contract_bytes(folder: Path) -> bytes:
    return (folder / CONTRACT).read_bytes()


def contract_of(folder: Path) -> dict:
    return json.loads(contract_bytes(folder))


def snapshot(folder: Path) -> dict[str, bytes]:
    """Every file of the run's project, the run folder included, by relative path."""
    project = folder.parents[1]
    return {p.relative_to(project).as_posix(): p.read_bytes() for p in sorted(project.rglob("*"))
            if p.is_file() and ".git" not in p.relative_to(project).parts}


def submit(folder: Path, doc: dict, findings=(), round_no: int = 1, target: str | None = None):
    """The evaluator's amendment and the auditor's audit of it (target: the digest now), then
    `advance`."""
    work = write_json(folder / "amend" / f"r{round_no}.json", doc)
    write_json(folder / "amend" / f"r{round_no}.audit.json",
               audit(list(findings), round_no=round_no, target=target or sha256(work)))
    return cli(folder, "advance")


def amended(folder: Path, seams=None, tests=None) -> tuple[int, str]:
    code, out = cli(folder, "amend-parallel")
    assert code == 0, out
    return submit(folder, amendment(folder, seams, tests))


def assert_blocked_unchanged(folder: Path, old: bytes) -> None:
    state = state_of(folder)
    assert state["phase"] == "DONE" and state["amendment"].get("blocked")
    assert contract_bytes(folder) == old and not (folder / BEFORE).exists()


def without_parallel(entry: dict) -> dict:
    parallel = {k: v for k, v in entry["forces"]["parallel"].items()
                if k not in ("resources", "determined_by")}
    return dict(entry, forces=dict(entry["forces"], parallel=parallel))


# ---------------------------------------------------------------- entry (A1, A2, A14)


def test_amend_parallel_refuses_a_run_that_is_not_done(run):
    accept_evaluation(run)
    before = snapshot(run)
    code, out = cli(run, "amend-parallel")
    assert code == 1, out
    assert snapshot(run) == before


def test_amend_parallel_refuses_a_run_already_amending(pre_r4):
    """In AMEND the contract exists and is undetermined: only the phase check stops a reissue from
    resetting the amendment's round and attempt past AMEND_ROUNDS and REFUSALS."""
    cli(pre_r4, "amend-parallel")
    submit(pre_r4, amendment(pre_r4), [finding("F1", "major")])
    submit(pre_r4, dict(amendment(pre_r4, round_no=2), seams=[]), round_no=2)
    before = snapshot(pre_r4)
    code, out = cli(pre_r4, "amend-parallel")
    assert code == 1, out
    assert snapshot(pre_r4) == before
    assert (state_of(pre_r4)["amendment"]["round"], state_of(pre_r4)["amendment"]["attempt"]) == (
        2, 2)


def test_amend_parallel_refuses_a_contract_already_determined(run):
    reach_done(run)
    before = snapshot(run)
    code, out = cli(run, "amend-parallel")
    assert code == 1 and state_of(run)["phase"] == "DONE", out
    assert snapshot(run) == before


def test_status_names_the_amendment_only_for_an_undetermined_contract(tmp_path, monkeypatch):
    old = init_run(make_split_project(tmp_path / "old"), monkeypatch)
    pre_r4_done(old)
    new = init_run(make_split_project(tmp_path / "new"), monkeypatch)
    reach_done(new)
    assert "amend-parallel" in cli(old, "status")[1]
    assert "amend-parallel" not in cli(new, "status")[1]


# ---------------------------------------------------------------- hand-outs and checks (A3, A15)


def test_the_amendment_hands_out_the_evaluator_then_the_auditor(pre_r4):
    code, out = cli(pre_r4, "amend-parallel")
    assert code == 0 and state_of(pre_r4)["phase"] == "AMEND", out
    out = cli(pre_r4, "status")[1]
    for line in ("lt-evaluator", "LT_TASK: determine-resources", "LT_ITEM: parallel",
                 "LT_ROUND: 1", f"LT_OUT: {(pre_r4 / 'amend' / 'r1.json').as_posix()}"):
        assert line in out, out
    write_json(pre_r4 / "amend" / "r1.json", amendment(pre_r4))
    out = cli(pre_r4, "status")[1]
    for line in ("lt-auditor", "LT_TASK: audit-resources",
                 f"LT_OUT: {(pre_r4 / 'amend' / 'r1.audit.json').as_posix()}"):
        assert line in out, out


def test_check_amendment_validates_the_file(pre_r4):
    cli(pre_r4, "amend-parallel")
    valid = write_json(pre_r4 / "amend" / "r1.json", amendment(pre_r4))
    assert cli(pre_r4, "check", "amendment", str(valid)) == (0, "valid\n")
    invalid = write_json(pre_r4 / "scratch.json", dict(amendment(pre_r4), seams=[]))
    assert cli(pre_r4, "check", "amendment", str(invalid))[0] == 1


# ---------------------------------------------------------------- refusals (A4, A5, A6)


@pytest.mark.parametrize("drop", ["seams", "tests"])
def test_an_amendment_missing_a_seam_or_a_test_is_refused(run, drop):
    """Two seams and four rows, one dropped: the list stays non-empty, so only completeness
    catches it."""
    evaluation = split_evaluation()
    evaluation["seams"].append(dict(SECOND_SEAM))
    pre_r4_done(run, evaluation)
    old = contract_bytes(run)
    cli(run, "amend-parallel")
    doc = amendment(run)
    doc[drop] = doc[drop][1:]
    assert doc[drop]
    code, out = submit(run, doc)
    assert code == 1, out
    assert (run / "amend" / "r1.refused-1.json").is_file()
    assert (run / "amend" / "r1.audit.refused-1.json").is_file()
    assert state_of(run)["amendment"]["last_refusal"]["errors"]
    assert contract_bytes(run) == old


def _unknown_seam(doc):
    doc["seams"].append({"name": "billing.nowhere", "resources": [], "evidence": "spec"})


def _duplicate_test(doc):
    doc["tests"].append(dict(doc["tests"][0]))


def _non_string_resource(doc):
    doc["tests"][0]["resources"] = [1]


def _string_resources(doc):
    doc["seams"][0]["resources"] = "db"


def _empty_evidence(doc):
    doc["tests"][0]["evidence"] = ""


def _blank_evidence(doc):
    doc["seams"][0]["evidence"] = "   "


@pytest.mark.parametrize("spoil", [_unknown_seam, _duplicate_test, _non_string_resource,
                                   _string_resources, _empty_evidence, _blank_evidence])
def test_a_malformed_amendment_entry_is_refused(pre_r4, spoil):
    old = contract_bytes(pre_r4)
    cli(pre_r4, "amend-parallel")
    doc = amendment(pre_r4)
    spoil(doc)
    code, out = submit(pre_r4, doc)
    assert code == 1 and state_of(pre_r4)["phase"] == "AMEND", out
    assert contract_bytes(pre_r4) == old


def test_a_stale_amendment_audit_is_refused(pre_r4):
    old = contract_bytes(pre_r4)
    cli(pre_r4, "amend-parallel")
    code, out = submit(pre_r4, amendment(pre_r4), target=sha256(pre_r4 / "write" / "r1.json"))
    assert code == 1, out
    assert (pre_r4 / "amend" / "r1.audit.refused-1.json").is_file()
    assert (pre_r4 / "amend" / "r1.json").is_file()
    assert contract_bytes(pre_r4) == old


# ---------------------------------------------------------------- rounds and blocks (A7, A8, A9)


def test_a_holding_audit_opens_a_new_amendment_round(pre_r4):
    old = contract_bytes(pre_r4)
    cli(pre_r4, "amend-parallel")
    code, out = submit(pre_r4, amendment(pre_r4), [finding("F1", "major")])
    assert code == 0, out
    out = cli(pre_r4, "status")[1]
    assert "LT_TASK: determine-resources" in out and "LT_ROUND: 2" in out, out
    assert f"LT_OUT: {(pre_r4 / 'amend' / 'r2.json').as_posix()}" in out
    assert contract_bytes(pre_r4) == old


def test_the_amendment_round_cap_blocks_and_keeps_the_contract(pre_r4):
    old = contract_bytes(pre_r4)
    cli(pre_r4, "amend-parallel")
    for round_no in range(1, 10):
        code, out = submit(pre_r4, amendment(pre_r4, round_no=round_no), [finding("F1", "major")],
                           round_no=round_no)
        assert code == 0 and state_of(pre_r4)["phase"] == "AMEND", out
    code, out = submit(pre_r4, amendment(pre_r4, round_no=10), [finding("F1", "major")],
                       round_no=10)
    assert code == 1, out
    assert_blocked_unchanged(pre_r4, old)
    assert state_of(pre_r4)["amendment"]["blocked"] in cli(pre_r4, "status")[1]
    assert cli(pre_r4, "amend-parallel")[0] == 1 and contract_bytes(pre_r4) == old


def test_the_refusal_cap_blocks_the_amendment_and_keeps_the_contract(pre_r4):
    old = contract_bytes(pre_r4)
    cli(pre_r4, "amend-parallel")
    doc = dict(amendment(pre_r4), seams=[])
    for attempt in range(1, 10):
        code, out = submit(pre_r4, doc)
        state = state_of(pre_r4)
        assert code == 1 and state["phase"] == "AMEND", out
        assert state["amendment"]["attempt"] == attempt + 1
    code, out = submit(pre_r4, doc)
    assert code == 1, out
    assert_blocked_unchanged(pre_r4, old)
    assert cli(pre_r4, "amend-parallel")[0] == 1


# ---------------------------------------------------------------- the rebuild (A10, A11, A12, A16)


@pytest.mark.parametrize(("seam_resources", "test_resources", "expected"), [
    ([], {"T2": ["env SPLIT_MODE"]},
     {"T1": [], "T2": ["env SPLIT_MODE"], "T3": [], "T4": []}),
    (["ledger file"], {}, {t: ["ledger file"] for t in ("T1", "T2", "T3", "T4")}),
])
def test_a_clean_amendment_rebuilds_the_contract_through_the_projection(
        pre_r4, seam_resources, test_resources, expected):
    code, out = amended(pre_r4, {SEAM["name"]: seam_resources}, test_resources)
    assert code == 0 and state_of(pre_r4)["phase"] == "DONE", out
    new, before = contract_of(pre_r4), json.loads((pre_r4 / BEFORE).read_bytes())
    parallels = {t["id"]: t["forces"]["parallel"] for t in new["tests"]}
    assert {t: p["resources"] for t, p in parallels.items()} == expected
    assert {p["determined_by"] for p in parallels.values()} == {
        lt_contract.PARALLEL_DETERMINED_BY}
    assert [without_parallel(t) for t in new["tests"]] == [
        without_parallel(t) for t in before["tests"]]
    assert new["seams"] == [dict(s, resources=seam_resources) for s in before["seams"]]
    assert {k: v for k, v in new.items() if k not in ("tests", "seams")} == {
        k: v for k, v in before.items() if k not in ("tests", "seams")}


def test_the_amendment_leaves_the_run_evidence_untouched(pre_r4):
    loop_keys = ("round", "attempt", "evaluation", "ended", "cut", "base_commit",
                 "hypothesis_version", "spec_sha256")
    old, files, digest = contract_bytes(pre_r4), snapshot(pre_r4), digest_now(pre_r4)
    loop = {k: state_of(pre_r4)[k] for k in loop_keys}
    cli(pre_r4, "amend-parallel")  # accepted in amendment round 2, attempt 2: past the loop's own
    submit(pre_r4, amendment(pre_r4), [finding("F1", "major")])
    submit(pre_r4, dict(amendment(pre_r4, round_no=2), tests=[]), round_no=2)
    code, out = submit(pre_r4, amendment(pre_r4, tests={"T1": ["env SPLIT_MODE"]}, round_no=2),
                       round_no=2)
    assert code == 0 and state_of(pre_r4)["amendment"]["accepted"] == "amend/r2.json", out
    changed = {p for p, b in snapshot(pre_r4).items() if files.get(p) != b}
    run_rel = pre_r4.relative_to(pre_r4.parents[1]).as_posix()
    allowed = {CONTRACT, "state.json", "evidence/ledger.jsonl", BEFORE.as_posix()}
    assert {p for p in changed if not p.startswith(f"{run_rel}/amend/")} <= {
        f"{run_rel}/{name}" for name in allowed}, changed
    assert (pre_r4 / BEFORE).read_bytes() == old and contract_bytes(pre_r4) != old
    assert digest_now(pre_r4) == digest
    assert {k: state_of(pre_r4)[k] for k in loop_keys} == loop


def _edit_then(contract):
    contract["tests"][1]["then"] = ["something the author never wrote"]


def _drop_a_row_stub(contract):
    contract["tests"][0]["stubs"] = []


def _swap_entries(contract):
    contract["tests"][0], contract["tests"][1] = contract["tests"][1], contract["tests"][0]


@pytest.mark.parametrize("drift", [_edit_then, _drop_a_row_stub, _swap_entries])
def test_a_contract_that_is_not_the_runs_projection_blocks_the_amendment(pre_r4, drift):
    contract = contract_of(pre_r4)
    drift(contract)
    write_json(pre_r4 / CONTRACT, contract)
    old = contract_bytes(pre_r4)
    code, out = amended(pre_r4)
    assert code == 1, out
    assert_blocked_unchanged(pre_r4, old)


def test_a_human_widened_stub_list_is_kept_and_reaches_its_seams(run):
    evaluation = split_evaluation()
    evaluation["seams"].append(dict(SECOND_SEAM))
    pre_r4_done(run, evaluation)
    at_second = {k: SECOND_SEAM[k] for k in ("path", "symbol", "signature")}
    widen_stubs(run, {"T1": [EXTRA_STUB], "T2": [EXTRA_STUB, at_second], "T3": [EXTRA_STUB],
                      "T4": [EXTRA_STUB]})
    disk_stubs = {t["id"]: t["stubs"] for t in contract_of(run)["tests"]}
    code, out = amended(run, {SECOND_SEAM["name"]: ["cache"]})
    assert code == 0 and state_of(run)["phase"] == "DONE", out
    new = {t["id"]: t for t in contract_of(run)["tests"]}
    assert {t: e["stubs"] for t, e in new.items()} == disk_stubs
    assert {t: e["forces"]["parallel"]["resources"] for t, e in new.items()} == {
        "T1": [], "T2": ["cache"], "T3": [], "T4": []}
    assert sorted(state_of(run)["amendment"]["widened"]) == ["T1", "T2", "T3", "T4"]


# ---------------------------------------------------------- the projection and pass 2 (A13, A17)


def test_the_parallel_projection_of_a_normal_run_is_unchanged(run):
    write = split_write()
    write["tests"][1]["tier"] = "checkpoint"
    write["tests"][2]["isolation"] = "tmp_dir"
    write["tests"][3]["serial_with"] = ["T1"]
    write["tests"][3]["resources"] = ["env TZ"]
    reach_done(run, write=write)
    contract = contract_of(run)
    stamp = {"determined_by": "lean evaluation"}
    assert [t["forces"]["parallel"] for t in contract["tests"]] == [
        {"resources": [], "isolation": "none", "serial_with": [], **stamp},
        {"resources": [], "isolation": "none", "serial_with": [], **stamp},
        {"resources": [], "isolation": "tmp_dir", "serial_with": [], **stamp},
        {"resources": ["env TZ"], "isolation": "none", "serial_with": ["T1"], **stamp}]
    assert {list(t["forces"]["parallel"]) == [
        "resources", "isolation", "serial_with", "determined_by"] for t in contract["tests"]} == {
        True}
    for entry in contract["tests"]:
        record = json.loads((run / "evidence" / "red" / f"{entry['id']}.json").read_bytes())
        digest = hashlib.sha256(json.dumps(entry, sort_keys=True).encode()).hexdigest()
        assert record["digests"]["contract_entry"] == digest


def test_pass_2_groups_an_amended_contract_parallel(pre_r4):
    from ptm_baseline import state_free
    from ptm_gremlins import group_key
    from ptm_run import contract_errors

    code, out = amended(pre_r4, tests={"T2": ["env SPLIT_MODE"]})
    assert code == 0, out
    new = {t["id"]: t for t in contract_of(pre_r4)["tests"]}
    assert contract_errors(contract_of(pre_r4)) == []
    assert {t: group_key(e) for t, e in new.items()} == {
        "T1": "safe-in", "T2": "serial-in", "T3": "safe-in", "T4": "safe-in"}
    assert state_free(new["T1"])
    before = json.loads((pre_r4 / BEFORE).read_bytes())
    assert {group_key(t).startswith("serial-") for t in before["tests"]} == {True}


# ---------------------------------------------------------------- failure paths


def test_a_crash_after_the_rewrite_never_overwrites_the_before_copy(pre_r4, monkeypatch):
    """The state save after the contract rewrite fails (a crash); a second `advance` re-accepts,
    and `amend/test_contract.before.json` still holds the pre-amendment bytes (D3)."""
    import lt_run

    old = contract_bytes(pre_r4)
    cli(pre_r4, "amend-parallel")
    real_write = lt_run.write_json_atomic

    def crash_on_state(path, value):
        if Path(path).name == "state.json":
            raise OSError("disk gone")
        real_write(path, value)

    monkeypatch.setattr(lt_run, "write_json_atomic", crash_on_state)
    with pytest.raises(OSError):
        submit(pre_r4, amendment(pre_r4))
    monkeypatch.setattr(lt_run, "write_json_atomic", real_write)
    assert state_of(pre_r4)["phase"] == "AMEND" and contract_bytes(pre_r4) != old
    code, out = cli(pre_r4, "advance")
    assert code == 0 and state_of(pre_r4)["phase"] == "DONE", out
    assert (pre_r4 / BEFORE).read_bytes() == old


@pytest.mark.parametrize("corrupt", [b"{not json", b"[]", b"\xff", b'{"tests": [1]}',
                                     b'{"seams": [], "tests": [{"id": "T1", "forces": []}]}'])
def test_a_disk_document_that_is_not_a_contract_blocks_the_amendment(pre_r4, corrupt):
    cli(pre_r4, "amend-parallel")
    (pre_r4 / CONTRACT).write_bytes(corrupt)
    code, out = submit(pre_r4, amendment(pre_r4))
    assert code == 1, out
    assert_blocked_unchanged(pre_r4, corrupt)


def test_a_contract_gone_during_the_amendment_blocks_it(pre_r4):
    cli(pre_r4, "amend-parallel")
    (pre_r4 / CONTRACT).unlink()
    code, out = submit(pre_r4, amendment(pre_r4))
    assert code == 1, out
    state = state_of(pre_r4)
    assert state["phase"] == "DONE" and state["amendment"].get("blocked")
    assert not (pre_r4 / CONTRACT).exists() and not (pre_r4 / BEFORE).exists()


def test_check_amendment_without_an_accepted_evaluation_is_refused(run):
    doc = write_json(run / "scratch.json", {"round": 1, "seams": [], "tests": []})
    before = snapshot(run)
    code, out = cli(run, "check", "amendment", str(doc))
    assert code == 1, out
    assert snapshot(run) == before
