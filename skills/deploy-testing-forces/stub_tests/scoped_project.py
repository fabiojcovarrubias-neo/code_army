"""Target projects for the scoped-run stub tests: a finished deploy run on disk, the slice built
after it, and scoped runs started from it.

INTENT: Reach each arrangement of CS-1 §10 through the production CLI (`lt_run.main`), so a test
    states only what its scoped run changes and what must come out.
OWNS: The project of §10 (`tax.py`, `split.py`) with a few more older files; its three finished
    runs (FINISHED) and what happened before a scoped run started (STARTS); the evaluation, rows
    and audits the agents would write; the templates (`Templates`), each built once per session
    and copied for a test, a copy's run folders pointed at the copy.
EXCLUDES: Calling the seams under test and judging what they return (the test files).
SOURCE_OF_TRUTH: cc-slicing/scoped_run_stubs.md §3, §10.
"""

from __future__ import annotations

import ast
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import textwrap
from collections.abc import Iterator
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from unittest import mock

import lt_kept
import lt_run

TAX, SPLIT, OTHER = "src/billing/tax.py", "src/billing/split.py", "src/other/split.py"
RATES, FEES, PACKAGE = "src/billing/rates.py", "src/billing/fees.py", "src/billing/__init__.py"
NEW_TEST, SPLIT_TEST, RECEIPT_TEST = "tests/test_new.py", "tests/test_split.py", \
    "tests/test_receipt.py"

TAX_CODE = '''RATE = 8
NOTE = """a

b"""
def tip_bill(total, percent):
    return 0
def helper(x):
    return x  # pragma: no cover
class Tax:
    def rate(self):
        return RATE
'''
SPLIT_CODE = """def split_bill(total, people):
    return [total // people] * people
class Invoice:
    total = 3
"""
RATES_CODE = """import os
import xml.dom
from decimal import Decimal  # exact to the cent
from functools import cache
def due(total, at=Decimal("1")):
    return round(total * at)
class Toll:
    def paid(self):  # as billed
        return 3
class Levy:
    @staticmethod
    @cache
    def share(total):
        return total
# duties are owed whole
class Duty:
    def paid(self):
        return 2
    def paid_late(self):
        return os.sep
class Cess:
    def paid(self):
        return 4
# one for each levy
def dues():
    def inner():
        return 1
    return inner()
"""
FEES_CODE = """# fees of the house
# in whole cents
def fee():
    return 1
async def settle(total: range(9)):
    return total
class Slip:
    total: int  # in cents
# end of fees
"""
RECEIPT_CODE = """from dataclasses import dataclass
def split_bill(total, people):
    return [total // people] * people
@dataclass
class Receipt:
    total: int
class Invoice:
    total = 3
    def paid(self):
        return self.total
"""
OTHER_STUBS = """class Levy:
    @staticmethod
    def share(total):
        raise NotImplementedError
async def settle(total):
    raise NotImplementedError
"""
OTHER_CODE = """from functools import cache
class Levy:
    rate = 8
    @staticmethod
    @cache
    def share(total):
        return total
async def settle(total):
    return total
"""
SHARED_HELPER = "def shares(total):\n    return [total]\n"
LOAD_TIME_CALL = SPLIT_CODE + "HALVES = split_bill(4, 2)\n"
FRESH = "def fresh(x):\n    raise NotImplementedError\n"
SPLIT_STUB = "def split_bill(total, people):\n    raise NotImplementedError\n"
SPLIT_TEST_CODE = ("from billing.split import split_bill\n\n\n"
                   "def test_two_people_share_four():\n    assert split_bill(4, 2) == [2, 2]\n")


def edited(text: str, *changes: tuple[str, str]) -> str:
    """`text` with each (old, new) applied; an `old` it does not hold once is a mistake here."""
    for old, new in changes:
        if text.count(old) != 1:
            raise ValueError(f"{old!r} occurs {text.count(old)} times")
        text = text.replace(old, new)
    return text


def normalized(code: str) -> str:
    """The code without layout and comments."""
    return ast.unparse(ast.parse(code))


def pytest_file(imports: str, name: str, expression: str) -> str:
    return f"{imports}\n\n\ndef {name}():\n    assert {expression}\n"


# ---------------------------------------------------------------- what the agents write


def stub(path: str, code: str, owner: str = "") -> dict:
    """The `stubs` entry of the last definition in `code`, a method of `owner` when given."""
    node = ast.parse(textwrap.dedent(code)).body[-1]
    if isinstance(node, ast.ClassDef):
        signature = f"class {node.name}"
    else:
        returns = f" -> {ast.unparse(node.returns)}" if node.returns else ""
        kind = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
        signature = f"{kind} {node.name}({ast.unparse(node.args)}){returns}"
    return {"path": path, "symbol": f"{owner}.{node.name}" if owner else node.name,
            "signature": signature}


def row(test_id: str, test_file: str, test_name: str, stubs: list[dict],
        then: str = "the stated outcome") -> dict:
    return {"id": test_id, "rules": ["R1"], "kind": "example", "seam": _seam_name(stubs[0]),
            "given": "the inputs", "when": "the seam is called", "then": [then],
            "anti_gaming": ["the value is computed"], "boundaries": [], "test_file": test_file,
            "test_name": test_name, "stubs": stubs, "in_process": True}


def _seam_name(entry: dict) -> str:
    return f"{entry['path'].removesuffix('.py').replace('/', '.')}.{entry['symbol']}"


def evaluation(rows: list[dict]) -> dict:
    """One rule all the rows test, and a state-free seam for each of their stubs."""
    seams = {_seam_name(s): dict(s, name=_seam_name(s), resources=[])
             for r in rows for s in r["stubs"]}
    rule = {"id": "R1", "statement": "the bills add up", "source": "spec rule 1", "budget": 9,
            "risk": "medium", "risk_reason": "the rule's form", "budget_reason": "many cases"}
    return {"round": 1, "rules": [rule], "seams": list(seams.values()), "boundaries": [],
            "open_questions": []}


# ---------------------------------------------------------------- files, git and the CLI


def write(project: Path, files: dict[str, str]) -> None:
    """Each file with exactly the line ends of its text."""
    for rel, text in files.items():
        (project / rel).parent.mkdir(parents=True, exist_ok=True)
        (project / rel).write_bytes(text.encode("utf-8"))


def commit(project: Path) -> None:
    for argv in (["add", "-A"], ["commit", "-q", "--allow-empty", "-m", "slice"]):
        subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *argv], cwd=project,
                       capture_output=True, check=True)


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, doc: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc), encoding="utf-8")


def cli(project: Path, *argv: str) -> str:
    """One lt_run.py command that must succeed; its output."""
    out = io.StringIO()
    with mock.patch.dict(os.environ, {"CLAUDE_PROJECT_DIR": str(project)}), \
            contextlib.redirect_stdout(out):
        code = lt_run.main(list(argv))
    if code != 0:
        raise RuntimeError(f"lt_run.py {argv} exited {code}:\n{out.getvalue()}")
    return out.getvalue()


@contextlib.contextmanager
def recorded_pytest_runs() -> Iterator[list[str]]:
    """The command lines started meanwhile that run pytest."""
    runs, start = [], subprocess.Popen

    def record(command, *args, **kwargs):
        line = command if isinstance(command, str) else subprocess.list2cmdline(map(str, command))
        if "-m pytest" in line:
            runs.append(line)
        return start(command, *args, **kwargs)

    with mock.patch.object(subprocess, "Popen", record):
        yield runs


# ---------------------------------------------------------------- runs


@dataclass(frozen=True)
class Scoped:
    """A scoped run of a target project and the finished run it scopes."""

    project: Path
    folder: Path
    parent: Path

    @property
    def run(self) -> lt_run.Run:
        return lt_run.Run(self.folder)

    def accept_evaluation(self, rows: list[dict]) -> None:
        named = {r["id"] for r in rows}
        kept = [r for r in lt_kept.kept_rows(self.parent) if r["id"] not in named]
        _accept_evaluation(self.project, self.folder, evaluation(kept + rows))

    def finish(self, rows: list[dict]) -> None:
        """From EVALUATE to the end of the run, through every gate and the merge."""
        self.accept_evaluation(rows)
        _pass_tests(self.project, self.folder, rows)


def start_scoped(project: Path, entries: str, run_id: str = "s1") -> Scoped:
    parent = project / ".lean_tests" / "r1"
    _init(project, run_id, "--scope", str(parent), "--entries", entries)
    return Scoped(project, project / ".lean_tests" / run_id, parent)


def kept_code(folder: Path, rel: str) -> str:
    return (folder / "kept" / "stubs" / rel).read_text(encoding="utf-8")


def not_red_at_kept_stubs(folder: Path) -> list[str]:
    """What the skill's red check finds wrong with each test of the run's contract, alone in a
    copy that holds its own kept stub files."""
    state, errors = read_json(folder / "state.json"), []
    for entry in read_json(folder / "test_contract.json")["tests"]:
        errors += lt_kept.red_at_kept_stubs(Path(state["project"]), folder, state, [entry],
                                            f"after-{entry['id']}")
    return errors


def persisted(folder: Path) -> dict[str, bytes]:
    """The bytes of every file in a run's folder: its contract, state, evaluations, kept files and
    evidence."""
    return {p.relative_to(folder).as_posix(): p.read_bytes()
            for p in folder.rglob("*") if p.is_file()}


def _init(project: Path, run_id: str, *scope: str) -> None:
    cli(project, "init", run_id, "--spec", str(project / "spec.md"), "--python", sys.executable,
        *scope)


def _accept_evaluation(project: Path, folder: Path, doc: dict) -> None:
    write_json(folder / "evaluation" / "r1.json", doc)
    _advance_with_clean_audit(project, folder, "evaluation")


def _pass_tests(project: Path, folder: Path, rows: list[dict]) -> None:
    write_json(folder / "write" / "r1.json", {
        "round": 1, "tests": rows, "icaa_outcome": "VERIFIED_LOCAL", "icaa_open": [],
        "icaa_audits": 1, "evaluation_defects": []})
    cli(project, "--run", str(folder), "advance")
    _advance_with_clean_audit(project, folder, "audit")


def _advance_with_clean_audit(project: Path, folder: Path, kind: str) -> None:
    digest = cli(project, "--run", str(folder), "digest").strip()
    write_json(folder / kind / "r1.audit.json", {
        "round": 1, "target_sha256": digest, "verdict": "CLEAN", "findings": []})
    cli(project, "--run", str(folder), "advance")


# ---------------------------------------------------------------- the finished runs


@dataclass(frozen=True)
class Finished:
    """A finished run: its rows, the stub and test files it wrote, and the slice built after it."""

    rows: list[dict]
    stubs: dict[str, str]
    tests: dict[str, str]
    built: dict[str, str]


T1 = row("T1", SPLIT_TEST, "test_two_people_share_four", [stub(SPLIT, SPLIT_STUB)])
RATES_TEST, HELPER_TEST = "checks/test_rates.py", "checks/test_helper.py"
RECEIPT_STUBS = SPLIT_STUB + """class Receipt:
    def __init__(self, total):
        raise NotImplementedError
class Invoice:
    def paid(self):
        raise NotImplementedError
"""
FINISHED = {
    "one-test": Finished([T1], {SPLIT: SPLIT_STUB}, {SPLIT_TEST: SPLIT_TEST_CODE},
                         {SPLIT: SPLIT_CODE}),
    # Tests of older functions, whose code slice 1 built back as it was.
    "older-tested": Finished(
        [T1, row("T3", HELPER_TEST, "test_helper", [stub(TAX, "def helper(x): ...")]),
         row("T4", RATES_TEST, "test_share", [stub(RATES, "class Levy: ...")]),
         row("T5", RATES_TEST, "test_dues", [stub(RATES, "def inner(): ...", "dues")]),
         row("T6", RATES_TEST, "test_paid", [stub(RATES, "def paid(self): ...", "Duty")])],
        {SPLIT: SPLIT_STUB,
         TAX: edited(TAX_CODE, ("return x  # pragma: no cover", "raise NotImplementedError")),
         RATES: edited(RATES_CODE, ("        return total", "        raise NotImplementedError"),
                       ("        return 1", "        raise NotImplementedError"),
                       ("        return 2", "        raise NotImplementedError"))},
        {SPLIT_TEST: SPLIT_TEST_CODE,
         HELPER_TEST: pytest_file("from billing.tax import helper", "test_helper",
                                   "helper(3) == 3"),
         RATES_TEST: "from billing.rates import Duty, Levy, dues\n\n\n"
            "def test_share():\n    assert Levy.share(4) == 4\n\n\n"
            "def test_dues():\n    assert dues() == 1\n\n\n"
            "def test_paid():\n    assert Duty().paid() == 2\n"},
        {SPLIT: SPLIT_CODE, TAX: TAX_CODE, RATES: RATES_CODE}),
    "receipt": Finished(
        [T1, row("T4", RECEIPT_TEST, "test_receipt", [stub(SPLIT, "class Receipt: ...")]),
         row("T5", "tests/test_paid.py", "test_paid",
             [stub(SPLIT, "def paid(self): ...", "Invoice")])],
        {SPLIT: RECEIPT_STUBS},
        {SPLIT_TEST: SPLIT_TEST_CODE,
         RECEIPT_TEST: pytest_file("from billing.split import Receipt", "test_receipt",
                                   "Receipt(5).total == 5"),
         "tests/test_paid.py": pytest_file("from billing.split import Invoice", "test_paid",
                                           "Invoice().paid() == 3")},
        {SPLIT: RECEIPT_CODE}),
    # Two files of one name; T3 stubs a function in each and reaches split_bill first.
    "two-files": Finished(
        [T1, row("T3", "tests/test_levy.py", "test_levy",
                 [stub(SPLIT, SPLIT_STUB), stub(OTHER, "def share(total): ...", "Levy")]),
         row("T4", "tests/test_settle.py", "test_settle",
             [stub(OTHER, "async def settle(total): ...")])],
        {SPLIT: SPLIT_STUB, OTHER: OTHER_STUBS},
        {SPLIT_TEST: SPLIT_TEST_CODE,
         "tests/test_levy.py": pytest_file(
             "from billing.split import split_bill\nfrom other.split import Levy", "test_levy",
             "split_bill(4, 2) == [Levy.share(2)] * 2"),
         "tests/test_settle.py": pytest_file(
             "import asyncio\n\nfrom billing.fees import fee\nfrom other.split import settle",
             "test_settle", "asyncio.run(settle(fee())) == 1")},
        {SPLIT: SPLIT_CODE, OTHER: OTHER_CODE}),
}


@dataclass(frozen=True)
class Start:
    """What a scoped run starts from: a finished run, then files committed, then files not."""

    finished: str
    committed: dict[str, str]
    uncommitted: dict[str, str]


HELPER_CHANGED = edited(TAX_CODE, ("return x  #", "return 1  #"))
# Slice 1 changed tip_bill, a comment in Tax.rate alone, and added late_bill; helper is as it was.
UNTESTED_SLICE = edited(TAX_CODE, ("return 0", "return 1"), (
    "return RATE", "return RATE  # in percent")) + "def late_bill(x):\n    return x\n"
# In rates.py it changed the body of Duty.paid and only the decorators of Duty.paid_late.
DECORATED_SLICE = edited(RATES_CODE, ("return 2", "return 5"), (
    "    def paid_late", "    @property\n    def paid_late"))
# And it built half_bill, which no test stubs, in the split.py it created.
HALF_BILL = "def half_bill(total):\n    return total // 2\n"
# In "two-files" it built fee on split_bill, which T4 so reaches before the stub of its own.
FEE_BY_SPLIT = edited(FEES_CODE, (
    "def fee():\n    return 1\n",
    "from billing.split import split_bill\ndef fee():\n    return split_bill(2, 2)[0]\n"))
LATE, LATE_CODE = "src/billing/late.py", "def late(total):\n    return total\n"
STARTS = {
    **{name: Start(name, {}, {}) for name in FINISHED},
    "untested-slice": Start("one-test", {
        TAX: UNTESTED_SLICE, RATES: DECORATED_SLICE, SPLIT: SPLIT_CODE + HALF_BILL}, {}),
    "fee-by-split": Start("two-files", {FEES: FEE_BY_SPLIT}, {}),
    "uncommitted-change": Start("one-test", {}, {TAX: HELPER_CHANGED}),
    "untracked-file": Start("one-test", {}, {LATE: LATE_CODE}),
    "crlf": Start("one-test", {}, {TAX: TAX_CODE.replace("\n", "\r\n")}),
    "load-time-call": Start("one-test", {SPLIT: LOAD_TIME_CALL}, {}),
    "package-import": Start("one-test", {PACKAGE: "from billing.tax import tip_bill\n"}, {}),
}


@cache
def _older_files() -> dict[str, str]:
    """The project before the finished run, with the Hypothesis pin `init` asks for."""
    version = subprocess.run(
        [sys.executable, "-c", "import hypothesis; print(hypothesis.__version__)"],
        capture_output=True, text=True, check=True).stdout.strip()
    return {
        "pyproject.toml": '[tool.pytest.ini_options]\npythonpath = ["src"]\n\n'
                          f'[dependency-groups]\ndev = ["hypothesis=={version}"]\n',
        "spec.md": "# Bills\n", "notes.txt": "older notes\n",
        ".gitignore": ".lean_tests/\n.hypothesis/\n__pycache__/\n",
        PACKAGE: 'LOCALE = "en"\n', TAX: TAX_CODE, RATES: RATES_CODE, FEES: FEES_CODE,
        **{f"{folder}/expect.py": SHARED_HELPER for folder in (
            "tests", "tests/support", "checks", "checks/older", "more", "src/billing/tests",
            "src/contests")}}


class Templates:
    """Finished and started projects, each built once and copied for every test that needs it."""

    def __init__(self, root: Path) -> None:
        self._root = root
        self._built: dict[tuple[str, ...], Path] = {}

    def scoped(self, start: str, entries: str, target: Path) -> Scoped:
        """A fresh copy, in `target`, of the scoped run over `entries` begun at `start`."""
        project = _copy(self._started(start, entries), target)
        runs = project / ".lean_tests"
        return Scoped(project, runs / "s1", runs / "r1")

    def _started(self, start: str, entries: str) -> Path:
        key = (start, entries)
        if key not in self._built:
            origin = STARTS[start]
            project = _copy(self._finished(origin.finished), self._new_folder())
            write(project, origin.committed)
            commit(project)
            write(project, origin.uncommitted)
            start_scoped(project, entries)
            self._built[key] = project
        return self._built[key]

    def _finished(self, name: str) -> Path:
        if (name,) not in self._built:
            project, finished = self._new_folder(), FINISHED[name]
            write(project, _older_files())
            subprocess.run(["git", "init", "-q"], cwd=project, capture_output=True, check=True)
            commit(project)
            _init(project, "r1")
            folder = project / ".lean_tests" / "r1"
            _accept_evaluation(project, folder, evaluation(finished.rows))
            write(project, finished.stubs | finished.tests)
            _pass_tests(project, folder, finished.rows)
            write(project, finished.built)
            commit(project)
            self._built[(name,)] = project
        return self._built[(name,)]

    def _new_folder(self) -> Path:
        return self._root / f"p{len(list(self._root.iterdir()))}"


def _copy(project: Path, target: Path) -> Path:
    """A copy of the project whose run folders name the copy, as if it had been made there."""
    shutil.copytree(project, target)
    for path in (target / ".lean_tests").glob("*/state.json"):
        state = read_json(path)
        state["project"] = target.as_posix()
        if "scope" in state:
            state["scope"]["parent"] = (target / ".lean_tests" / "r1").as_posix()
        write_json(path, state)
    return target
