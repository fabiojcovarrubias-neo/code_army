"""The code checks of a testing-forces run: seam stubs match the contract, and tests fail first.

INTENT: Decide from the files on disk, never from an agent's word, whether the stubs are
    signature-only and whether a test is red for the right reason.
OWNS: The seam-stub check (AST), the assertion check, the pytest subprocess of one test node
    (`run_pytest_node`, shared with the mutation-testing pass), the red check and
    the judging of its junit report.
INPUTS: A run (its project folder, accepted contract, and the interpreter recorded at `init`);
    the stub and test files in the project.
OUTPUTS: A list of error strings, empty when every stub matches or the test is red; a red check's
    list (`RedResult`) also carries its node, command, raised exception, output and whether the run
    could not execute.
INVARIANTS: A stub body is only `raise NotImplementedError`, optionally after a docstring. A test
    is red only when every one of its pytest cases fails with a NotImplementedError raised in one
    of its declared stub files, or, only when every stub the test declares is a class, with an
    AssertionError raised in the test file; a pass, skip, error or any other failure is not red.
EXCLUDES: Recording a test red and the gates that use these checks (tf_tests_phase.py); the red
    key, its file digests and status (tf_loop.py); state and phase changes (tf_run.py); file
    formats (tf_formats.py); running tests against production code or mutants (a later pass).
SOURCE_OF_TRUTH: references/schema.md, "The red check".
"""

from __future__ import annotations

import ast
import re
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from tf_run import Run

RED_TIMEOUT = 300  # seconds for one test's pytest run

# The last "path:line: ExceptionName" line of a --tb=long report names the raising frame.
TB_FRAME = re.compile(r"^(?P<path>.+?):(?P<line>\d+): (?P<exc>[A-Za-z_][\w.]*)\s*$", re.MULTILINE)


def _parse_def(signature: str) -> ast.AST | None:
    """The def or class node of one signature line, or None if it does not parse as one."""
    try:
        tree = ast.parse(signature.strip().rstrip(":") + ":\n    ...")
    except SyntaxError:
        return None
    node = tree.body[0] if len(tree.body) == 1 else None
    return node if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) else None


def _signature_of(node: ast.AST) -> str:
    """A comparable form: kind, parameters with defaults and annotations, return annotation."""
    if isinstance(node, ast.ClassDef):
        return "class"
    kind = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
    returns = f" -> {ast.unparse(node.returns)}" if node.returns else ""
    return f"{kind}({ast.unparse(node.args)}){returns}"


def _signature_params(signature: str) -> str | None:
    node = _parse_def(signature)
    return None if node is None else _signature_of(node)


def _find_symbol(tree: ast.Module, symbol: str) -> ast.AST | None:
    scope: list[ast.stmt] = tree.body
    found = None
    for part in symbol.split("."):
        found = next((n for n in scope if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                      and n.name == part), None)
        if found is None:
            return None
        scope = found.body
    return found


def _without_docstring(body: list[ast.stmt]) -> list[ast.stmt]:
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
            and isinstance(body[0].value.value, str):
        return body[1:]
    return body


def _is_stub_body(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    body = _without_docstring(fn.body)
    if len(body) != 1 or not isinstance(body[0], ast.Raise) or body[0].exc is None:
        return False
    exc = body[0].exc.func if isinstance(body[0].exc, ast.Call) else body[0].exc
    return isinstance(exc, ast.Name) and exc.id == "NotImplementedError"


def _is_stub_class(cls: ast.ClassDef) -> bool:
    """A stub class holds only a docstring, `pass`, `...`, bare annotations and stub methods."""
    for stmt in _without_docstring(cls.body):
        if isinstance(stmt, ast.Pass) or isinstance(stmt, ast.AnnAssign) and stmt.value is None:
            continue
        if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant) and stmt.value.value is ...:
            continue
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)) and _is_stub_body(stmt):
            continue
        return False
    return True


def stub_check(run: Run, only: str | None = None) -> list[str]:
    errors = []
    seen = set()
    for test in run.contract["tests"]:
        if only and test["id"] != only:
            continue
        for stub in test.get("stubs", []):
            key = (stub["path"], stub["symbol"])
            if key in seen:
                continue
            seen.add(key)
            errors += _check_one_stub(run.project, stub)
    return errors


def _check_one_stub(project: Path, stub: dict) -> list[str]:
    where = f"{stub['path']}::{stub['symbol']}"
    path = project / stub["path"]
    if not path.is_file():
        return [f"{where}: the file does not exist"]
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except SyntaxError as exc:
        return [f"{where}: the file does not parse ({exc})"]
    node = _find_symbol(tree, stub["symbol"])
    if node is None:
        return [f"{where}: the symbol is not defined"]
    errors = []
    wanted, actual = _signature_params(stub["signature"]), _signature_of(node)
    if actual != wanted:
        errors.append(f"{where}: signature {actual} differs from the contract's {wanted}")
    if isinstance(node, ast.ClassDef):
        if not _is_stub_class(node):
            errors.append(f"{where}: a stub class may hold only stub methods, annotations and a docstring")
    elif not _is_stub_body(node):
        errors.append(f"{where}: the body must be only `raise NotImplementedError` (a docstring may precede it)")
    return errors


def _has_assertion(project: Path, test: dict) -> bool:
    """The test function holds an `assert` or a `pytest.raises`; a test with neither proves nothing."""
    try:
        tree = ast.parse((project / test["test_file"]).read_text(encoding="utf-8"))
    except (OSError, SyntaxError):
        return True  # pytest reports the file itself; the red check refuses it there
    node = _find_symbol(tree, test["test_name"].replace("::", "."))
    if node is None:
        return True  # pytest reports the missing node
    for sub in ast.walk(node):
        if isinstance(sub, ast.Assert):
            return True
        if isinstance(sub, ast.Call) and ast.unparse(sub.func).split(".")[-1] == "raises":
            return True
    return False


def pytest_node_command(python: str, node: str, junit_path: Path, extra: tuple[str, ...] = ()) -> list[str]:
    return [python, "-m", "pytest", node, "-p", "no:cacheprovider", "--tb=long", "-q",
            f"--junitxml={junit_path}", *extra]


def run_pytest_node(python: str, project: Path, node: str, junit_path: Path, timeout: int,
                    extra: tuple[str, ...] = (), env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    """One pytest node in its own interpreter, reported to `junit_path`; raises TimeoutExpired.

    Why public: the mutation-testing pass (proving-tests-with-mutants) runs each test the same way,
    with its own plugins in `extra` and `env`.
    """
    command = pytest_node_command(python, node, junit_path, extra)
    return subprocess.run(command, cwd=project, capture_output=True, text=True, timeout=timeout,
                          stdin=subprocess.DEVNULL, env=env)


class RedResult(list):
    """A red check's errors (empty when red), with what the run itself showed: the node it ran,
    its command, the exception of the raising frame, its output, and whether it could not run
    at all (`environment`, a timeout or no report: never evidence about the test)."""

    def __init__(self, errors: list[str], node: str | None = None, command: list[str] | None = None,
                 exception: str | None = None, output: str = "", environment: bool = False) -> None:
        super().__init__(errors)
        self.node, self.command, self.exception = node, command, exception
        self.output, self.environment = output, environment


def red_check(run: Run, test_id: str) -> RedResult:
    """Run one test with pytest and accept it only if every case fails for the right reason."""
    test = run.test(test_id)
    if "test_file" not in test:
        return RedResult([f"{test_id} has no design yet"])
    test_file = run.project / test["test_file"]
    if not test_file.is_file():
        return RedResult([f"{test_id}: {test['test_file']} does not exist"])
    errors = [f"{test_id}: {e}" for e in stub_check(run, test_id)]
    if not _has_assertion(run.project, test):
        errors.append(f"{test_id}: {test['test_name']} has no assert and no pytest.raises")
    node = f"{test['test_file']}::{test['test_name']}"
    with tempfile.TemporaryDirectory() as tmp:
        report = Path(tmp) / "report.xml"
        command = pytest_node_command(run.state["python"], node, report)
        try:
            done = run_pytest_node(run.state["python"], run.project, node, report, RED_TIMEOUT)
        except subprocess.TimeoutExpired:
            return RedResult(errors + [f"{test_id}: pytest did not finish within {RED_TIMEOUT}s"], node, command,
                             environment=True)
        output = done.stdout + done.stderr
        if not report.exists():
            return RedResult(errors + [f"{test_id}: pytest wrote no report (exit {done.returncode}): "
                                       f"{done.stdout[-800:]}{done.stderr[-800:]}"], node, command, output=output,
                             environment=True)
        errors += [f"{test_id}: {e}" for e in judge_report(ET.parse(report).getroot(), run.project, test)]
        frames = list(TB_FRAME.finditer(done.stdout))
        raised = frames[-1]["exc"].rsplit(".", 1)[-1] if frames else None
        return RedResult(errors, node, command, raised, output)


def judge_report(root: ET.Element, project: Path, test: dict) -> list[str]:
    cases = list(root.iter("testcase"))
    if not cases:
        return [f"pytest collected no case for {test['test_file']}::{test['test_name']}"]
    test_path = (project / test["test_file"]).resolve()
    stub_paths = {(project / s["path"]).resolve() for s in test.get("stubs", [])}
    # A test that calls a function stub reaches its NotImplementedError before any assertion on its
    # result; an AssertionError then means the stub was never driven. Only a test whose stubs are all
    # classes may be red by assertion.
    assertion_ok = all(isinstance(_parse_def(s["signature"]), ast.ClassDef) for s in test.get("stubs", []))
    errors = []
    for case in cases:
        name = case.get("name")
        failure = case.find("failure")
        if case.find("error") is not None:
            errors.append(f"{name}: an error, not a failure (setup, collection or fixture)")
        elif case.find("skipped") is not None:
            errors.append(f"{name}: skipped or xfail")
        elif failure is None:
            errors.append(f"{name}: passes before any implementation exists")
        else:
            errors += _judge_failure(name, failure.text or "", project, test_path, stub_paths, assertion_ok)
    return errors


def _judge_failure(name: str, text: str, project: Path, test_path: Path, stub_paths: set[Path],
                   assertion_ok: bool) -> list[str]:
    frames = list(TB_FRAME.finditer(text))
    if not frames:
        return [f"{name}: the failure report names no raising frame"]
    last = frames[-1]
    where = (project / last["path"].strip()).resolve()
    exc = last["exc"].rsplit(".", 1)[-1]
    if exc == "NotImplementedError" and where in stub_paths:
        return []
    if exc == "AssertionError" and where == test_path and assertion_ok:
        return []
    accepted = "a NotImplementedError in one of its stubs" + (
        " or an AssertionError in the test file" if assertion_ok else
        " (an AssertionError does not count: the test declares function stubs, so it never reached them)")
    return [f"{name}: fails with {exc} at {last['path']}:{last['line']}; only {accepted} counts"]
