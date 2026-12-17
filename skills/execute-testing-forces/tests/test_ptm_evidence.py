"""Gates that run once: the cheap IMPROVE and FIX gates, the one targeted proof session, and the
recorded failure text agents read instead of running a test.

Runs are observed independently of the runner: a `conftest.py` in the project root appends one
line per real pytest session to `pytest_runs.log`, naming its nodes and whether it is a Gremlins
main session (`--gremlins`), one gremlin's subprocess (`ACTIVE_GREMLIN`) or a process of Gremlins'
coverage pre-scan (`prescan`), else `plain`.
"""

from __future__ import annotations

import json
from pathlib import Path

from conftest import ptm_cli, ptm_state
from test_ptm_diagnosis import WRONG, diagnose, diagnosis, red_run
from test_ptm_improve import DESIGN, EDGE, WEAK_ADULT, round_file, triage
from test_ptm_mutation import mutation_run
from test_ptm_run import ADULT, TOTAL, run_folder

SKILL = Path(__file__).resolve().parents[1]
# Why `prescan` is told apart: a pre-scan sharded across processes runs one node per shard under
# `-p no:gremlins`, which would otherwise log exactly like one of the test's own repeats. Every
# pre-scan process, sharded or not, is `coverage run -m pytest_gremlins.coverage.prescan_main`, and
# coverage sets `sys.argv[0]` to that module's file (coverage/execfile.py `_prepare2`).
OBSERVER = ("import os\nimport sys\n\n\ndef pytest_sessionstart(session):\n"
            "    kind = 'gremlin' if os.environ.get('ACTIVE_GREMLIN') else "
            "('main' if getattr(session.config.option, 'gremlins', False) else "
            "('prescan' if os.path.basename(sys.argv[0]) == 'prescan_main.py' else 'plain'))\n"
            "    with open(os.path.join(os.path.dirname(__file__), 'pytest_runs.log'), 'a') as log:\n"
            "        log.write(kind + ' ' + ' '.join(session.config.args) + '\\n')\n")


def sessions(project: Path, kind: str, node: str = "") -> list[str]:
    log = project / "pytest_runs.log"
    lines = log.read_text(encoding="utf-8").splitlines() if log.is_file() else []
    return [line for line in lines if line.startswith(kind + " ") and node in line]


def repeats(project: Path, node: str) -> int:
    """The test's own runs: a plain session of that node alone (a pre-scan process is `prescan`)."""
    return sessions(project, "plain").count(f"plain {node}")


def record_kept(project: Path, item: str) -> list[str]:
    return json.loads((run_folder(project) / "evidence" / "prove" / f"{item}.json").read_text(encoding="utf-8"))["kept"]


def written_item(tmp_path, monkeypatch) -> tuple[Path, str]:
    """An IMPROVEMENT item whose new test code-commander has just written (step `write`)."""
    project = mutation_run(tmp_path, monkeypatch, dict(WEAK_ADULT, **{"conftest.py": OBSERVER}),
                           tests=(ADULT, TOTAL))
    while ptm_state(project)["phase"] in ("MUTATION", "COMPARISON"):
        assert ptm_cli("advance")[0] == 0
    ptm_cli("advance")
    items = ptm_state(project)["improvement_items"]
    triage(project, "unspecified")
    triage(project, "weak_assertion", test="T1")
    assert round_file(project, "design", DESIGN | {"mutant": items[1]})[0] == 0
    (project / "tests" / "test_edge.py").write_text(EDGE, encoding="utf-8")
    return project, items[1]


def test_the_improve_gate_is_cheap_and_the_proof_runs_one_targeted_session(tmp_path, monkeypatch):
    project, item = written_item(tmp_path, monkeypatch)
    main_before = len(sessions(project, "main"))
    for _ in range(2):  # code-commander's focused verification, then its completion audit
        code, out = ptm_cli("improve-check", item)
        assert code == 0 and "evidence/green/T3.json" in out, out
    assert repeats(project, "tests/test_edge.py::test_eighteen") == 3  # REPEATS, once
    assert len(sessions(project, "main")) == main_before  # the gate runs no Gremlins session
    code, out = ptm_cli("advance")  # the one proof session runs here
    assert code == 0 and ptm_state(project)["step"] == "check", out
    assert len(sessions(project, "main")) == main_before + 1
    assert ptm_cli("prove", item)[0] == 0  # an old-style gate afterwards reads the proof's record
    proofs = sessions(project, "main")[main_before:]
    assert len(proofs) == 1  # one proof session for the item, in all
    assert repeats(project, "tests/test_edge.py::test_eighteen") == 3
    proof = ptm_state(project)["improvement"][item]["proof"]
    rows = json.loads((run_folder(project) / "gremlins" / proof["classes"]).read_text(encoding="utf-8"))["rows"]
    proved = {r["id"]: r for r in rows}
    assert item in proved and "T3" in proved[item]["killed_by"] and set(proved) == set(record_kept(project, item))
    assert "tests/test_edge.py::test_eighteen" in proofs[0] and "tests/test_total.py" not in proofs[0]
    record = json.loads((run_folder(project) / "evidence" / "prove" / f"{item}.json").read_text(encoding="utf-8"))
    assert record["outcome"] == "pass" and record["mutants"] == [item]
    assert record["selected"] == ["tests/test_adult.py::test_adult", "tests/test_edge.py::test_eighteen"]
    assert record["workers"] >= 1 and record["seconds"] >= 0


def test_the_code_commander_contract_gates_an_improvement_on_the_cheap_check(tmp_path, monkeypatch):
    project, item = written_item(tmp_path, monkeypatch)
    contract = (run_folder(project) / "cc_contract.md").read_text(encoding="utf-8")
    phase = contract.split(f"## Phase IMPROVE-{item}", 1)[1]
    gate = next(line for line in phase.splitlines() if line.startswith("- Exit gate:"))
    assert f"improve-check {item}` exits 0" in gate and f" prove {item}" not in gate
    assert "Never run pytest yourself" in contract
    out = ptm_cli("status")[1]
    assert f"Phase IMPROVE-{item}" in out or f"IMPROVE-{item}" in out
    assert "targeted proof session" in out


def test_a_fix_gate_runs_its_repeats_once_and_advance_reads_the_record(tmp_path, monkeypatch):
    project = red_run(tmp_path, monkeypatch, dict(WRONG, **{"conftest.py": OBSERVER}))
    assert diagnose(project, diagnosis())[0] == 0 and ptm_state(project)["step"] == "fix"
    before = repeats(project, "tests/test_adult.py::test_adult")
    (project / "tests" / "test_adult.py").write_text(
        "from calc.core import is_adult\n\n\ndef test_adult():\n    assert is_adult(30) is True\n"
        "    assert is_adult(3) is False\n", encoding="utf-8")
    assert ptm_cli("green-check", "T1")[0] == 0 and ptm_cli("green-check", "T1")[0] == 0
    assert ptm_cli("advance")[0] == 0 and ptm_state(project)["step"] == "check"
    assert repeats(project, "tests/test_adult.py::test_adult") == before + 3


def test_a_red_test_carries_its_failure_text_for_the_diagnosis(tmp_path, monkeypatch):
    project = red_run(tmp_path, monkeypatch)
    state = ptm_state(project)
    record = json.loads((run_folder(project) / "runs" / f"checkpoint-{state['checkpoint']}.json")
                        .read_text(encoding="utf-8"))
    assert "is_adult(3) is True" in record["tests"]["T1"]["output"]
    assert "output" not in record["tests"]["T2"]  # a green test's record is unchanged


def doc_text(path: Path) -> str:
    return " ".join(path.read_text(encoding="utf-8").split())


def test_no_agent_is_told_to_run_tests_or_mutants():
    agents = SKILL.parents[1] / "agents"
    for name in ("ptm-evaluator.md", "ptm-auditor.md", "ptm-author.md"):
        text = doc_text(agents / name)
        assert "Never run pytest, pytest-gremlins or a copy of the code" in text, name
        assert "-m pytest" not in text, name
    diagnose_red = doc_text(agents / "ptm-evaluator.md").split("## Task `diagnose-red`", 1)[1]
    assert "`output`" in diagnose_red.split("## Task", 1)[0]


def test_a_changed_test_makes_its_green_record_stale(tmp_path, monkeypatch):
    project, item = written_item(tmp_path, monkeypatch)
    assert ptm_cli("improve-check", item)[0] == 0
    edge = project / "tests" / "test_edge.py"
    edge.write_text(EDGE + "    assert is_adult(19) is True\n", encoding="utf-8")
    assert ptm_cli("improve-check", item)[0] == 0
    assert repeats(project, "tests/test_edge.py::test_eighteen") == 6


def test_a_new_support_module_beside_the_test_makes_its_green_record_stale(tmp_path, monkeypatch):
    project, item = written_item(tmp_path, monkeypatch)
    assert ptm_cli("improve-check", item)[0] == 0
    (project / "tests" / "ages.py").write_text("ADULT = 18\n", encoding="utf-8")  # a helper the test may import
    assert ptm_cli("improve-check", item)[0] == 0
    assert repeats(project, "tests/test_edge.py::test_eighteen") == 6
