"""The `stub-check` command: which stubs of a test contract hold real code now.

Spec: cc-slicing/stub_check.md; CODE_COMMANDER_CONTRACT_V3.2 §3.6.1. Each test
calls the command on real files; no test is run and nothing is stubbed out.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from conftest import ptm_cli

UNBUILT = "    raise NotImplementedError\n"
SOURCE = {
    "src/bill.py": "def split(total):\n" + UNBUILT
                   + "\n\ndef tip(total):\n    return total // 10\n",
    "src/cart.py": "class Cart:\n    def add(self, item):\n        self.item = item\n\n"
                   "    def total(self):\n    " + UNBUILT,
}
SPLIT = {"path": "src/bill.py", "symbol": "split", "signature": "def split(total)"}
TIP = {"path": "src/bill.py", "symbol": "tip", "signature": "def tip(total)"}
CART = {"path": "src/cart.py", "symbol": "Cart", "signature": "class Cart"}
ADD = {"path": "src/cart.py", "symbol": "Cart.add", "signature": "def add(self, item)"}
GONE = {"path": "src/gone.py", "symbol": "pay", "signature": "def pay()"}


def contract_of(*stubs_per_test: list[dict], schema: str = "testing-forces/1") -> dict:
    return {"schema": schema, "tests": [
        {"id": f"T{n}", "test_file": "tests/test_bill.py", "test_name": f"test_{n}", "stubs": stubs,
         "forces": {}} for n, stubs in enumerate(stubs_per_test, 1)]}


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A project with the source above; neither the current folder nor CLAUDE_PROJECT_DIR is it."""
    root = tmp_path / "project"
    for name, text in SOURCE.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    return root


def written(project: Path, contract: dict) -> str:
    path = project.parent / "test_contract.json"
    path.write_text(json.dumps(contract), encoding="utf-8")
    return str(path)


def answer(project: Path, contract: dict) -> dict:
    code, out = ptm_cli("stub-check", written(project, contract), "--project", str(project))
    assert code == 0, out
    return json.loads(out)


def test_each_stub_stands_once_in_its_list_in_contract_order(project: Path) -> None:
    """R1, R2: a stub is listed once, where first named: neither sorted nor where last named."""
    contract = contract_of([ADD, CART], [TIP, SPLIT], [ADD, CART])
    assert answer(project, contract) == {"replaced": ["src/cart.py::Cart.add", "src/bill.py::tip"],
                                         "unbuilt": ["src/cart.py::Cart", "src/bill.py::split"]}


@pytest.mark.parametrize("stub, text", [
    (TIP | {"signature": "def tip(total, rate)"}, None),
    (SPLIT | {"signature": "def split(total, people)"}, None),
    (GONE, None),
    (SPLIT | {"symbol": "share"}, None),
    (SPLIT, "def split(total:\n" + UNBUILT),
], ids=["signature", "signature-still-raising", "no-file", "no-symbol", "does-not-parse"])
def test_only_a_stub_the_skill_finds_unbuilt_is_unbuilt(
        project: Path, stub: dict, text: str | None) -> None:
    """R2: any other defect belongs to a built piece."""
    if text is not None:
        (project / stub["path"]).write_text(text, encoding="utf-8")
    assert answer(project, contract_of([stub])) == {
        "replaced": [f"{stub['path']}::{stub['symbol']}"], "unbuilt": []}


def test_the_answer_follows_the_code(project: Path) -> None:
    """R2: replacing the body moves the stub, and putting a stub back, in any form the skill
    counts as one, moves it back."""
    contract, path = contract_of([SPLIT]), project / "src/bill.py"
    noted = '    """Split."""\n    raise NotImplementedError("later")\n'
    for body, listed in ((UNBUILT, "unbuilt"), ("    return [total]\n", "replaced"),
                         (noted, "unbuilt")):
        path.write_text("def split(total):\n" + body, encoding="utf-8")
        assert answer(project, contract)[listed] == ["src/bill.py::split"]


@pytest.mark.parametrize("by", ["environment", "current folder"])
def test_without_project_the_root_is_found_as_init_finds_it(
        project: Path, monkeypatch: pytest.MonkeyPatch, by: str) -> None:
    """R3: under a wrong root the file is missing, so `unbuilt` shows the right one was read."""
    path = written(project, contract_of([SPLIT]))
    if by == "environment":
        monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(project))
    else:
        monkeypatch.chdir(project)
    code, out = ptm_cli("stub-check", path)
    assert code == 0 and json.loads(out)["unbuilt"] == ["src/bill.py::split"]


def test_project_wins_over_the_environment(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """R3: CLAUDE_PROJECT_DIR names a folder without the file, which would read as replaced."""
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(project.parent / "elsewhere"))
    assert answer(project, contract_of([SPLIT]))["unbuilt"] == ["src/bill.py::split"]


@pytest.mark.parametrize("contract, reason", [
    (contract_of([SPLIT], schema="other/1"), "schema"),
    (contract_of(), "tests"),
    ({"schema": "testing-forces/1", "tests": [{"id": "T1"}]}, "T1"),
], ids=["schema", "no-test", "no-stubs"])
def test_a_contract_init_would_refuse_is_refused(
        project: Path, contract: dict, reason: str) -> None:
    """R4: exit 1 with the reason, and nothing a caller could read as an answer."""
    code, out = ptm_cli("stub-check", written(project, contract), "--project", str(project))
    assert code == 1 and reason in out
    with pytest.raises(json.JSONDecodeError):
        json.loads(out)


def test_a_missing_project_root_is_refused(project: Path) -> None:
    """R4: under it every file is missing, so an answer would call every stub replaced."""
    missing = project.parent / "nowhere"
    path = written(project, contract_of([SPLIT]))
    code, out = ptm_cli("stub-check", path, "--project", str(missing))
    assert code == 1 and "nowhere" in out and "replaced" not in out


def test_it_only_reads(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """R5: no run folder, no changed file, no process, and the project's code is not executed."""
    (project / "src/bill.py").write_text(
        "raise SystemExit('imported')\n" + SOURCE["src/bill.py"], encoding="utf-8")
    path = written(project, contract_of([SPLIT]))

    def files() -> dict:
        return {p: p.read_bytes() for p in project.parent.rglob("*") if p.is_file()}

    def no_process(*args: object, **kwargs: object) -> None:
        raise AssertionError(f"started a process: {args}")

    before = files()
    monkeypatch.setattr("subprocess.Popen", no_process)
    code, out = ptm_cli("stub-check", path, "--project", str(project))
    assert code == 0 and json.loads(out)["unbuilt"] == ["src/bill.py::split"]
    assert files() == before
