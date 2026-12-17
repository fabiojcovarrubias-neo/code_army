"""Shared builders for the deploy-testing-forces suite: the split_bill run files an agent
writes, and a real target project on disk (a git work tree with the Hypothesis pin, a spec, stubs
and tests).

The JSON builders return the documents the evaluator and the author write for the split_bill spec
(`C:/tmp/tf-live-1` `master:spec.md`); each test changes one thing in them.
"""

from __future__ import annotations

import copy
import json
import subprocess
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
PASS1_SCRIPTS = Path(__file__).resolve().parents[2] / "testing-forces" / "scripts"
for _path in (SCRIPTS, PASS1_SCRIPTS):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

import hypothesis  # noqa: E402

HYPOTHESIS_VERSION = hypothesis.__version__
SIGNATURE = "def split_bill(total_cents, people)"
SEAM = {
    "name": "billing.split.split_bill",
    "path": "src/billing/split.py",
    "symbol": "split_bill",
    "signature": SIGNATURE,
    "resources": [],
}
STUB = {"path": "src/billing/split.py", "symbol": "split_bill", "signature": SIGNATURE}
RULES = [
    ("R1", "high"),
    ("R2", "high"),
    ("R3", "medium"),
    ("R4", "medium"),
    ("R5", "medium"),
    ("R6", "low"),
]


def split_evaluation() -> dict:
    """The evaluation of the split_bill spec: six rules, one seam, four boundaries."""
    budgets = {"high": 2, "medium": 1, "low": 1}
    return {
        "round": 1,
        "rules": [
            {
                "id": rid,
                "statement": f"spec rule {rid[1:]}",
                "source": f"spec rule {rid[1:]}, quoted",
                "risk": tier,
                "risk_reason": "the rule's form",
                "budget": budgets[tier],
            }
            for rid, tier in RULES
        ],
        "seams": [dict(SEAM)],
        "boundaries": [
            {
                "id": "BD1",
                "rule": "R4",
                "seam": SEAM["name"],
                "args": {"total_cents": 10, "people": 0},
                "expect": "ValueError",
            },
            {
                "id": "BD2",
                "rule": "R4",
                "seam": SEAM["name"],
                "args": {"total_cents": 10, "people": 1},
                "expect": "[10]",
            },
            {
                "id": "BD3",
                "rule": "R5",
                "seam": SEAM["name"],
                "args": {"total_cents": -1, "people": 2},
                "expect": "ValueError",
            },
            {
                "id": "BD4",
                "rule": "R3",
                "seam": SEAM["name"],
                "args": {"total_cents": 0, "people": 3},
                "expect": "[0, 0, 0]",
            },
        ],
        "open_questions": [],
    }


def _row(
    test_id: str,
    rules: list[str],
    kind: str,
    test_file: str,
    test_name: str,
    boundaries: list[str] = (),
) -> dict:
    return {
        "id": test_id,
        "rules": rules,
        "kind": kind,
        "title": f"{test_name}",
        "seam": SEAM["name"],
        "given": "the inputs",
        "when": "split_bill is called",
        "then": ["the stated outcome"],
        "anti_gaming": ["generated inputs defeat constants"],
        "boundaries": list(boundaries),
        "test_file": test_file,
        "test_name": test_name,
        "stubs": [dict(STUB)],
        "in_process": True,
    }


def split_write(round_no: int = 1) -> dict:
    """The author's round: properties for the high rules, tables for the rest, all boundaries claimed."""  # noqa: E501
    rows = [
        _row(
            "T1", ["R1"], "property", "tests/test_split_properties.py", "test_shares_sum_to_total"
        ),
        _row("T2", ["R2"], "property", "tests/test_split_properties.py", "test_shares_are_even"),
        _row(
            "T3",
            ["R3", "R4", "R5"],
            "table",
            "tests/test_split_rejections.py",
            "test_edges",
            ["BD1", "BD2", "BD3", "BD4"],
        ),
        _row("T4", ["R6"], "table", "tests/test_split_types.py", "test_non_int_raises_type_error"),
    ]
    doc = {
        "round": round_no,
        "tests": rows,
        "icaa_outcome": "VERIFIED_LOCAL",
        "icaa_open": [],
        "icaa_audits": 1,
        "evaluation_defects": [],
    }
    if round_no > 1:
        doc["responses"] = []
    return doc


def audit(findings: list[dict] = (), round_no: int = 1, target: str = "0" * 64) -> dict:
    holding = any(f["severity"] in ("critical", "major", "redundant") for f in findings)
    return {
        "round": round_no,
        "target_sha256": target,
        "verdict": "ISSUES" if holding else "CLEAN",
        "findings": [copy.deepcopy(f) for f in findings],
    }


def finding(fid: str, severity: str, **extra: object) -> dict:
    return dict(
        {"id": fid, "severity": severity, "rule": "R1", "issue": "an issue", "evidence": "a line"},
        **extra,
    )


# ---------------------------------------------------------------- a target project on disk

PYPROJECT = (
    '[tool.pytest.ini_options]\npythonpath = ["src"]\ntestpaths = ["tests"]\n\n'
    f'[dependency-groups]\ndev = ["hypothesis=={HYPOTHESIS_VERSION}"]\n'
)
STUB_SOURCE = "def split_bill(total_cents, people):\n    raise NotImplementedError\n"
PROFILE = (
    "from hypothesis import settings, Phase\n\n"
    'settings.register_profile("lean", derandomize=True, database=None, deadline=None,\n'
    "                          phases=[Phase.explicit, Phase.reuse, Phase.generate, Phase.target, "
    "Phase.shrink])\n"
    'settings.load_profile("lean")\n'
)
TEST_FILES = {
    "tests/test_split_properties.py": (
        "from hypothesis import example, given, strategies as st\n\nfrom billing.split import split_bill\n\n\n"  # noqa: E501
        "@given(st.integers(0, 10**6), st.integers(1, 50))\n@example(7, 3)\n"
        "def test_shares_sum_to_total(total, people):\n    assert sum(split_bill(total, people)) == total\n\n\n"  # noqa: E501
        "@given(st.integers(0, 10**6), st.integers(1, 50))\n"
        "def test_shares_are_even(total, people):\n    shares = split_bill(total, people)\n"
        "    assert max(shares) - min(shares) <= 1\n"
    ),
    "tests/test_split_rejections.py": (
        "import pytest\n\nfrom billing.split import split_bill\n\n\n"
        '@pytest.mark.parametrize("total_cents, people, expected", [\n'
        "    (10, 0, ValueError), (-1, 2, ValueError), (10, 1, [10]), (0, 3, [0, 0, 0])])\n"
        "def test_edges(total_cents, people, expected):\n"
        "    if isinstance(expected, type):\n        with pytest.raises(expected):\n"
        "            split_bill(total_cents, people)\n    else:\n"
        "        assert split_bill(total_cents, people) == expected\n"
    ),
    "tests/test_split_types.py": (
        "import pytest\n\nfrom billing.split import split_bill\n\n\n"
        '@pytest.mark.parametrize("total, people", [(1.5, 2), ("1", 2), (True, 2), (10, 2.0), (10, False)])\n'  # noqa: E501
        "def test_non_int_raises_type_error(total, people):\n    with pytest.raises(TypeError):\n"
        "        split_bill(total, people)\n"
    ),
}


def git(project: Path, *argv: str) -> str:
    done = subprocess.run(["git", *argv], cwd=project, capture_output=True, text=True, check=True)
    return done.stdout.strip()


def make_split_project(root: Path, with_tests: bool = True, pyproject: str = PYPROJECT) -> Path:
    """A git work tree as the human hands it over (spec, pin, package), committed as the base; then,
    uncommitted, what the author writes: the stub, the root conftest profile and the test files."""
    root.mkdir(parents=True, exist_ok=True)
    files = {
        "pyproject.toml": pyproject,
        "spec.md": "# Bill splitting\nSix rules.\n",
        "src/billing/__init__.py": "",
        ".gitignore": ".lean_tests/\n.hypothesis/\n",
    }
    write_files(root, files)
    git(root, "init", "-q")
    git(root, "-c", "user.email=t@t", "-c", "user.name=t", "add", "-A")
    git(root, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", "base")
    if with_tests:
        write_files(
            root, {"src/billing/split.py": STUB_SOURCE, "tests/conftest.py": PROFILE, **TEST_FILES}
        )
    return root


def write_files(root: Path, files: dict[str, str]) -> None:
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def write_json(path: Path, doc: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


# ---------------------------------------------------------------- driving a run through lt_run.py


def lt_cli(*argv: str) -> tuple[int, str]:
    import contextlib
    import io

    import lt_run

    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = lt_run.main(list(argv))
    return code, out.getvalue()


def run_folder_of(project: Path, run_id: str = "r1") -> Path:
    return project / ".lean_tests" / run_id


def state_of(folder: Path) -> dict:
    return json.loads((folder / "state.json").read_text(encoding="utf-8"))


def sha256(path: Path) -> str:
    import hashlib

    return hashlib.sha256(path.read_bytes()).hexdigest()


def init_run(project: Path, monkeypatch, run_id: str = "r1") -> Path:
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(project))
    code, out = lt_cli("init", run_id, "--spec", str(project / "spec.md"), "--python", sys.executable)  # noqa: E501
    assert code == 0, out
    return run_folder_of(project, run_id)


def accept_evaluation(folder: Path, evaluation: dict | None = None) -> None:
    """The evaluator's file and a clean audit of it, then `advance` into WRITE."""
    work = write_json(folder / "evaluation" / "r1.json", evaluation or split_evaluation())
    write_json(folder / "evaluation" / "r1.audit.json", audit(target=sha256(work)))
    code, out = lt_cli("--run", str(folder), "advance")
    assert code == 0 and state_of(folder)["phase"] == "WRITE", out


def digest_now(folder: Path) -> str:
    code, out = lt_cli("--run", str(folder), "digest")
    assert code == 0, out
    return out.strip()


# ---------------------------------------------------------- a DONE run and its parallel amendment


def reach_done(folder: Path, evaluation: dict | None = None, write: dict | None = None) -> None:
    """From EVALUATE to DONE through the production clean path: the evaluation and its clean audit,
    the author's round through the gate, then a clean tests audit."""
    accept_evaluation(folder, evaluation)
    write_json(folder / "write" / "r1.json", write or split_write())
    code, out = lt_cli("--run", str(folder), "advance")
    assert code == 0 and state_of(folder)["phase"] == "AUDIT", out
    write_json(folder / "audit" / "r1.audit.json", audit(target=digest_now(folder)))
    code, out = lt_cli("--run", str(folder), "advance")
    assert code == 0 and state_of(folder)["phase"] == "DONE", out


def pre_r4_done(folder: Path, evaluation: dict | None = None, write: dict | None = None) -> None:
    """A DONE run as a run made before R4 left it (the WC-2 shape, WP-amend probe_target.out):
    reach DONE, then apply the exact inverse of R4's output, no seam `resources` in the accepted
    evaluation or the contract and no `forces.parallel.determined_by`."""
    reach_done(folder, evaluation, write)
    accepted_path = folder / state_of(folder)["evaluation"]
    accepted = json.loads(accepted_path.read_text(encoding="utf-8"))
    contract = json.loads((folder / "test_contract.json").read_text(encoding="utf-8"))
    for seam in accepted["seams"] + contract["seams"]:
        del seam["resources"]
    for test in contract["tests"]:
        del test["forces"]["parallel"]["determined_by"]
    write_json(accepted_path, accepted)
    write_json(folder / "test_contract.json", contract)


def widen_stubs(folder: Path, extra: dict[str, list[dict]]) -> None:
    """A human's post-DONE edit of the contract (WC-1 c967c160): more stubs on named entries."""
    contract = json.loads((folder / "test_contract.json").read_text(encoding="utf-8"))
    for test in contract["tests"]:
        test["stubs"] = test["stubs"] + [dict(s) for s in extra.get(test["id"], [])]
    write_json(folder / "test_contract.json", contract)


def amendment(folder: Path, seams: dict[str, list[str]] | None = None,
              tests: dict[str, list[str]] | None = None, round_no: int = 1) -> dict:
    """The evaluator's amendment of the run: every accepted seam and every row of the last write
    round, each with `[]` unless `seams` (name) or `tests` (id) give its resources."""
    state = state_of(folder)
    accepted = json.loads((folder / state["evaluation"]).read_text(encoding="utf-8"))
    rows = json.loads((folder / "write" / f"r{state['round']}.json").read_text(encoding="utf-8"))
    seams, tests = seams or {}, tests or {}
    return {
        "round": round_no,
        "seams": [{"name": s["name"], "resources": list(seams.get(s["name"], [])),
                   "evidence": "spec: no shared state stated; code: the seam is a stub"}
                  for s in accepted["seams"]],
        "tests": [{"id": r["id"], "resources": list(tests.get(r["id"], [])),
                   "evidence": f"{r['test_file']}: uses only its arguments"}
                  for r in rows["tests"]],
    }
