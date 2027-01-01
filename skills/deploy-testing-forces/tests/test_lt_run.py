"""lt_run.py through its own commands on a real split_bill project: init (health, pin, base), the
phases, ICAA routing, caps, staleness, the author's stateless gate, the ledger and DONE
(schema "States, caps and ledger"). Red checks are real pytest runs of the stubbed tests."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys

import pytest
from conftest import (
    HYPOTHESIS_VERSION,
    PYPROJECT,
    accept_evaluation,
    audit,
    digest_now,
    finding,
    git,
    init_run,
    lt_cli,
    make_split_project,
    run_folder_of,
    sha256,
    split_write,
    state_of,
    write_files,
    write_json,
)


@pytest.fixture
def project(tmp_path):
    return make_split_project(tmp_path / "p")


@pytest.fixture
def writing(project, monkeypatch):
    """A run in WRITE round 1 with the split_bill evaluation accepted."""
    folder = init_run(project, monkeypatch)
    accept_evaluation(folder)
    return folder


def advance(folder) -> tuple[int, str]:
    return lt_cli("--run", str(folder), "advance")


def status(folder) -> tuple[int, str]:
    return lt_cli("--run", str(folder), "status")


def submit_write(folder, doc=None, round_no: int = 1):
    write_json(folder / "write" / f"r{round_no}.json", doc or split_write(round_no))
    return advance(folder)


def refuse_until_the_cap(folder, doc) -> tuple[int, str]:
    """Submit a refused write REFUSALS - 1 = 9 times, each leaving the run in WRITE with one more
    attempt (human directive 2026-12-13: ten attempts per round), and return the last result."""
    for attempt in range(1, 10):
        code, out = submit_write(folder, doc)
        state = state_of(folder)
        assert code == 1 and (state["phase"], state["attempt"]) == ("WRITE", attempt + 1), out
    return code, out


def submit_audit(folder, findings=(), round_no: int = 1):
    write_json(folder / "audit" / f"r{round_no}.audit.json",
               audit(list(findings), round_no=round_no, target=digest_now(folder)))
    return advance(folder)


def ledger(folder) -> list[dict]:
    path = folder / "evidence" / "ledger.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


# ---------------------------------------------------------------- init


def test_init_records_the_base_the_interpreter_and_hypothesis(project, monkeypatch):
    folder = init_run(project, monkeypatch)
    state = state_of(folder)
    assert state["phase"] == "EVALUATE" and state["round"] == 1 and state["attempt"] == 1
    assert state["base_commit"] == git(project, "rev-parse", "HEAD")
    assert state["hypothesis_version"] == HYPOTHESIS_VERSION and state["python"] == sys.executable


def test_init_resolves_a_relative_interpreter_against_the_working_directory(project, monkeypatch):
    """2026-12-16: a relative `--python` is resolved where it was typed and recorded absolute."""
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(project))
    monkeypatch.chdir(project)
    relative = os.path.relpath(sys.executable, project).replace("\\", "/")
    code, out = lt_cli("init", "r1", "--spec", str(project / "spec.md"), "--python", relative)
    assert code == 0, out
    assert state_of(run_folder_of(project))["python"] == os.path.abspath(sys.executable)


def test_init_refuses_a_project_without_the_pin(tmp_path, monkeypatch):
    project = make_split_project(tmp_path / "p", pyproject=PYPROJECT.split("[dependency-groups]")[0])  # noqa: E501
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(project))
    code, out = lt_cli("init", "r1", "--spec", str(project / "spec.md"), "--python", sys.executable)
    assert code == 1 and f"hypothesis=={HYPOTHESIS_VERSION}" in out
    assert not run_folder_of(project).exists()


def test_init_refuses_a_folder_that_is_not_a_git_work_tree(tmp_path, monkeypatch):
    write_files(tmp_path, {"pyproject.toml": PYPROJECT, "spec.md": "# spec\n"})
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    code, out = lt_cli("init", "r1", "--spec", str(tmp_path / "spec.md"), "--python", sys.executable)  # noqa: E501
    assert code == 1 and "git" in out


def test_init_refuses_an_interpreter_that_cannot_compute_the_lean_baseline(project, monkeypatch, tmp_path):  # noqa: E501
    """The baseline probe (`-P`, what every gate's guard needs) fails while pytest and a plain
    hypothesis import work: init refuses rather than every gate later."""
    site = "import sys\nif sys.flags.safe_path:\n    raise SystemExit('baseline probe broken')\n"
    write_files(tmp_path / "site", {"sitecustomize.py": site})
    monkeypatch.setenv("PYTHONPATH", str(tmp_path / "site"))
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(project))
    code, out = lt_cli("init", "r1", "--spec", str(project / "spec.md"), "--python", sys.executable)
    assert code == 1 and "lean baseline" in out and "baseline probe broken" in out, out
    assert not run_folder_of(project).exists()


def test_init_refuses_an_interpreter_whose_plugin_breaks_collection(project, monkeypatch, tmp_path):
    write_files(tmp_path / "plugins", {"lt_broken_probe.py": "raise ImportError('probe plugin broken')\n"})  # noqa: E501
    monkeypatch.setenv("PYTHONPATH", str(tmp_path / "plugins"))
    monkeypatch.setenv("PYTEST_PLUGINS", "lt_broken_probe")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(project))
    code, out = lt_cli("init", "r1", "--spec", str(project / "spec.md"), "--python", sys.executable)
    assert code == 1 and "probe plugin broken" in out
    assert not run_folder_of(project).exists()


# ---------------------------------------------------------------- the clean path


def test_the_clean_path_reaches_done_with_a_lean_contract(writing):
    folder = writing
    assert "lt-author" in status(folder)[1] and "write-tests" in status(folder)[1]
    code, out = submit_write(folder)
    assert code == 0 and state_of(folder)["phase"] == "AUDIT", out
    assert not (folder / "test_contract.json").exists()
    for test_id in ("T1", "T2", "T3", "T4"):
        record = json.loads((folder / "evidence" / "red" / f"{test_id}.json").read_text(encoding="utf-8"))  # noqa: E501
        assert record["outcome"] == "red", record["errors"]
    gate = json.loads((folder / "evidence" / "gate-r1.json").read_text(encoding="utf-8"))
    assert gate["errors"] == [] and gate["boundaries"]["BD1"]["binding"] == "joint"
    assert "audit-tests" in status(folder)[1]
    code, out = submit_audit(folder, [finding("F1", "minor")])
    assert code == 0 and state_of(folder)["phase"] == "DONE", out
    contract = json.loads((folder / "test_contract.json").read_text(encoding="utf-8"))
    assert contract["schema"] == "lean-tests/1" and len(contract["tests"]) == 4
    assert "expected_kills" not in json.dumps(contract)


def test_red_records_hold_from_the_gate_to_done(writing):
    submit_write(writing)
    before = {t: json.loads((writing / "evidence" / "red" / f"{t}.json").read_text(encoding="utf-8"))  # noqa: E501
              for t in ("T1", "T2", "T3", "T4")}
    submit_audit(writing)
    contract = json.loads((writing / "test_contract.json").read_text(encoding="utf-8"))
    final = json.loads((writing / "evidence" / "final-gate.json").read_text(encoding="utf-8"))
    assert final["selected"] == [] and sorted(final["reused"]) == ["T1", "T2", "T3", "T4"]
    import hashlib
    for entry in contract["tests"]:
        digest = hashlib.sha256(json.dumps(entry, sort_keys=True).encode()).hexdigest()
        assert before[entry["id"]]["digests"]["contract_entry"] == digest


# ---------------------------------------------------------------- ICAA outcome routing


@pytest.mark.parametrize("outcome", ["VERIFIED_LOCAL", "READY_FOR_PR_REVIEW"])
def test_a_verified_outcome_goes_to_the_gate(writing, outcome):
    code, out = submit_write(writing, dict(split_write(), icaa_outcome=outcome))
    assert code == 0 and state_of(writing)["phase"] == "AUDIT", out


@pytest.mark.parametrize("outcome", ["INCOMPLETE", "BLOCKED", "FAILED"])
def test_a_non_verified_outcome_is_a_refusal_then_blocked_at_the_cap(writing, outcome):
    doc = dict(split_write(), icaa_outcome=outcome, icaa_open=["major: T2 proves nothing"])
    code, out = submit_write(writing, doc)
    state = state_of(writing)
    assert code == 1 and state["phase"] == "WRITE" and state["attempt"] == 2, out
    assert state["last_refusal"]["errors"] and "T2 proves nothing" in json.dumps(state["last_refusal"])  # noqa: E501
    assert (writing / "write" / "r1.refused-1.json").is_file() and not (writing / "write" / "r1.json").exists()  # noqa: E501
    for attempt in range(2, 10):
        code, out = submit_write(writing, doc)
        assert code == 1 and state_of(writing)["attempt"] == attempt + 1, out
    code, out = submit_write(writing, doc)
    assert code == 1 and state_of(writing)["phase"] == "BLOCKED", out


@pytest.mark.parametrize("outcome", ["INCOMPLETE", "BLOCKED", "FAILED"])
def test_a_non_verified_outcome_without_open_findings_is_still_refused(writing, outcome):
    """The outcome refuses on its own: an empty `icaa_open` never lets an unverified run through."""
    code, out = submit_write(writing, dict(split_write(), icaa_outcome=outcome, icaa_open=[]))
    state = state_of(writing)
    assert code == 1 and state["phase"] == "WRITE" and outcome in out, out


def test_writer_collision_blocks_at_once(writing):
    code, out = submit_write(writing, dict(split_write(), icaa_outcome="WRITER_COLLISION"))
    assert code == 1 and state_of(writing)["phase"] == "BLOCKED", out


def test_a_missing_outcome_is_an_invalid_file(writing):
    doc = split_write()
    del doc["icaa_outcome"]
    code, out = submit_write(writing, doc)
    assert code == 1 and "icaa_outcome" in out and state_of(writing)["attempt"] == 2


def test_a_verified_outcome_with_open_findings_is_refused(writing):
    code, out = submit_write(writing, dict(split_write(), icaa_open=["major: x"]))
    assert code == 1 and state_of(writing)["phase"] == "WRITE" and "icaa_open" in out


def test_a_verified_outcome_without_an_audit_is_refused(writing):
    code, out = submit_write(writing, dict(split_write(), icaa_audits=0))
    assert code == 1 and state_of(writing)["phase"] == "WRITE" and "icaa_audits" in out


def test_evaluation_defects_block(writing):
    code, out = submit_write(writing, dict(split_write(), evaluation_defects=["seam signature wrong"]))  # noqa: E501
    assert code == 1 and state_of(writing)["phase"] == "BLOCKED" and "seam signature wrong" in out


# ---------------------------------------------------------------- caps


def test_eval_rounds_reach_blocked(project, monkeypatch):
    """Ten evaluation rounds before the run blocks (human directive 2026-12-12): rounds 1-9 with a
    holding finding each open the next round; a holding finding in round 10 BLOCKs."""
    folder = init_run(project, monkeypatch)
    from conftest import split_evaluation
    for round_no in range(1, 11):
        work = write_json(folder / "evaluation" / f"r{round_no}.json", dict(split_evaluation(), round=round_no))  # noqa: E501
        write_json(folder / "evaluation" / f"r{round_no}.audit.json",
                   audit([finding("F1", "major")], round_no=round_no, target=sha256(work)))
        code, out = advance(folder)
        if round_no < 10:
            state = state_of(folder)
            assert code == 0 and (state["phase"], state["round"]) == ("EVALUATE", round_no + 1), out  # noqa: E501
    state = state_of(folder)
    assert code == 1 and (state["phase"], state["round"]) == ("BLOCKED", 10), out


def test_author_rounds_reach_blocked(writing):
    """Ten write rounds before the run blocks (human directive 2026-12-13): an audit holding a
    finding in rounds 1-9 opens the next write round; one in round 10 BLOCKs."""
    for round_no in range(1, 11):
        doc = split_write(round_no)
        if round_no > 1:
            doc["responses"] = [{"finding": "F1", "action": "disputed", "note": "the test is right"}]  # noqa: E501
        code, out = submit_write(writing, doc, round_no)
        assert code == 0, out
        code, out = submit_audit(writing, [finding("F1", "major", test="T1")], round_no)
        if round_no < 10:
            state = state_of(writing)
            assert code == 0 and (state["phase"], state["round"]) == ("WRITE", round_no + 1), out
    state = state_of(writing)
    assert code == 1 and (state["phase"], state["round"]) == ("BLOCKED", 10), out


def test_refusals_reach_blocked(writing):
    refuse_until_the_cap(writing, dict(split_write(), tests=[]))
    code, out = submit_write(writing, dict(split_write(), tests=[]))
    state = state_of(writing)
    assert code == 1 and (state["phase"], state["attempt"]) == ("BLOCKED", 10), out


def test_a_failed_gate_is_a_refusal(writing):
    write_files(writing.parents[1], {"src/billing/split.py": "def split_bill(total_cents, people):\n    return [0]\n"})  # noqa: E501
    code, out = submit_write(writing)
    assert code == 1 and state_of(writing)["attempt"] == 2 and "NotImplementedError" in out


# ---------------------------------------------------------------- staleness, statelessness, ledger


def test_a_stale_audit_is_refused_even_after_a_support_module_change(writing):
    submit_write(writing)
    target = digest_now(writing)
    write_files(writing.parents[1], {"tests/helpers.py": "LIMIT = 3\n"})
    write_json(writing / "audit" / "r1.audit.json", audit(target=target))
    code, out = advance(writing)
    assert code == 1 and "target_sha256" in out and state_of(writing)["phase"] == "AUDIT"


def test_the_authors_gate_writes_evidence_and_no_state(writing):
    write_json(writing / "write" / "r1.json", split_write())
    before = (writing / "state.json").read_bytes()
    code, out = lt_cli("--run", str(writing), "gate")
    assert code == 0, out
    assert (writing / "state.json").read_bytes() == before
    assert (writing / "evidence" / "red" / "T1.json").is_file()


def test_repeated_status_hands_out_one_agent_per_attempt(writing):
    for _ in range(3):
        status(writing)
    authors = [e for e in ledger(writing) if e.get("task") == "write-tests"]
    assert len(authors) == 1 and authors[0]["attempt"] == 1
    submit_write(writing, dict(split_write(), tests=[]))
    status(writing)
    status(writing)
    assert [e["attempt"] for e in ledger(writing) if e.get("task") == "write-tests"] == [1, 2]


def test_advance_records_the_authors_icaa_audits(writing):
    submit_write(writing, dict(split_write(), icaa_audits=2))
    assert any(e.get("icaa_audits") == 2 for e in ledger(writing))
    assert "agents" in status(writing)[1] and "30" in status(writing)[1]


def test_done_refuses_when_the_pin_is_gone(writing):
    submit_write(writing)
    pyproject = writing.parents[1] / "pyproject.toml"
    pyproject.write_text(pyproject.read_text(encoding="utf-8").split("[dependency-groups]")[0], encoding="utf-8")  # noqa: E501
    code, out = submit_audit(writing)
    assert code == 1 and state_of(writing)["phase"] == "BLOCKED" and "hypothesis==" in out
    assert not (writing / "test_contract.json").exists()


def test_a_cut_id_is_never_reused(writing):
    submit_write(writing)
    submit_audit(writing, [finding("F1", "redundant", test="T2", covered_by=["T1"])])
    doc = split_write(2)
    doc["tests"] = [r for r in doc["tests"] if r["id"] != "T2"]
    doc["tests"][0]["rules"] = ["R1", "R2"]
    doc["responses"] = [{"finding": "F1", "action": "cut", "note": "T1 proves it"}]
    code, out = submit_write(writing, doc, 2)
    assert code == 0, out
    submit_audit(writing, [finding("F2", "major", test="T1")], 2)
    doc3 = split_write(3)
    doc3["responses"] = [{"finding": "F2", "action": "fixed", "note": "n"}]
    code, out = submit_write(writing, doc3, 3)
    assert code == 1 and "T2" in out and "cut" in out


# ---------------------------------------------------------------- Run D audit CP1: C1, C2, M1, M2


def test_non_string_open_findings_are_refused_then_blocked_never_a_crash(writing):
    doc = dict(split_write(), icaa_open=[{"id": "F1", "severity": "major"}])
    code, out = refuse_until_the_cap(writing, doc)
    assert "icaa_open" in out, out
    code, out = submit_write(writing, doc)
    assert code == 1 and state_of(writing)["phase"] == "BLOCKED", out


def test_non_string_evaluation_defects_are_refused_never_a_crash(writing):
    code, out = submit_write(writing, dict(split_write(), evaluation_defects=[{"seam": "x"}]))
    assert code == 1 and state_of(writing)["attempt"] == 2 and "evaluation_defects" in out, out


def test_an_unreadable_evaluation_takes_its_audit_with_it(project, monkeypatch):
    from conftest import split_evaluation
    folder = init_run(project, monkeypatch)
    (folder / "evaluation").mkdir(parents=True, exist_ok=True)
    (folder / "evaluation" / "r1.json").write_text("[1, 2]", encoding="utf-8")
    write_json(folder / "evaluation" / "r1.audit.json", audit(target="0" * 64))
    code, out = advance(folder)
    assert code == 1 and not (folder / "evaluation" / "r1.audit.json").exists(), out
    code, out = status(folder)
    assert "LT_TASK: evaluate" in out, out
    work = write_json(folder / "evaluation" / "r1.json", split_evaluation())
    code, out = status(folder)
    assert "LT_TASK: audit-evaluation" in out, out
    write_json(folder / "evaluation" / "r1.audit.json", audit(target=sha256(work)))
    code, out = advance(folder)
    assert code == 0 and state_of(folder)["phase"] == "WRITE", out


def test_a_write_refusal_and_an_audit_refusal_in_one_round_block(writing):
    """A round's attempts carry from WRITE into AUDIT: nine write refusals then one audit refusal
    reach the ten-attempt cap."""
    refuse_until_the_cap(writing, dict(split_write(), tests=[]))
    code, out = submit_write(writing)
    assert code == 0 and state_of(writing)["phase"] == "AUDIT", out
    write_json(writing / "audit" / "r1.audit.json", audit(target="0" * 64))
    code, out = advance(writing)
    assert code == 1 and state_of(writing)["phase"] == "BLOCKED", out


@pytest.mark.parametrize("outcome", ["INCOMPLETE", "VERIFIED_LOCAL"])
def test_evaluation_defects_block_whatever_the_outcome(writing, outcome):
    doc = dict(split_write(), icaa_outcome=outcome, icaa_open=["major: x"],
               evaluation_defects=["seam signature wrong"])
    code, out = submit_write(writing, doc)
    assert code == 1 and state_of(writing)["phase"] == "BLOCKED" and "seam signature" in out, out


# ---------------------------------------------------------------- measures and digests after a run


def minutes(out: str) -> float:
    return float(re.search(r"Measures: ([0-9.]+) of", out).group(1))


def end_by_done(folder) -> None:
    submit_write(folder)
    submit_audit(folder)


def end_by_block(folder) -> None:
    lt_cli("--run", str(folder), "block", "the spec contradicts itself")


@pytest.mark.parametrize(("end", "phase"), [(end_by_done, "DONE"), (end_by_block, "BLOCKED")])
def test_the_minutes_stop_when_the_run_ends(writing, monkeypatch, end, phase):
    """A finished run reports the minutes it took, not the minutes since it started (root cause a,
    2026-12-13: WC-1 finished in 332 minutes and later showed 607)."""
    import lt_run

    end(writing)
    assert state_of(writing)["phase"] == phase
    at_the_end = minutes(status(writing)[1])
    an_hour_later = lt_run.time.time() + 3600
    monkeypatch.setattr(lt_run.time, "time", lambda: an_hour_later)
    assert minutes(status(writing)[1]) == at_the_end


def test_the_tests_digest_ignores_line_endings_git_may_rewrite(writing):
    """git may store or check out a text file with other line endings; the digest an audit names
    must not change with them (root cause g, 2026-12-13), while any content change still does."""
    submit_write(writing)
    before = digest_now(writing)
    test_file = writing.parents[1] / json.loads((writing / "write" / "r1.json").read_text(
        encoding="utf-8"))["tests"][0]["test_file"]
    lf = test_file.read_bytes().replace(b"\r\n", b"\n")
    for line_endings in (lf, lf.replace(b"\n", b"\r\n")):
        test_file.write_bytes(line_endings)
        assert digest_now(writing) == before
    test_file.write_bytes(lf + b"# changed\n")
    assert digest_now(writing) != before


def test_an_evaluation_audit_holds_whatever_the_evaluations_line_endings(project, monkeypatch):
    from conftest import split_evaluation

    folder = init_run(project, monkeypatch)
    text = json.dumps(split_evaluation(), indent=1)
    (folder / "evaluation").mkdir(parents=True, exist_ok=True)
    (folder / "evaluation" / "r1.json").write_bytes(text.replace("\n", "\r\n").encode())
    write_json(folder / "evaluation" / "r1.audit.json",
               audit(target=hashlib.sha256(text.encode()).hexdigest()))
    code, out = advance(folder)
    assert code == 0 and state_of(folder)["phase"] == "WRITE", out
