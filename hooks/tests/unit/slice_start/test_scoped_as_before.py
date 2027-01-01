"""A scoped deploy run without `new` keeps the rules it had before `--entries new` (CS-3).

INTENT: Discriminate the start, budget, test-file, changed-item, split and gate rules of such a run
    that test_scoped_new_entries.py passes through without a case in which they decide.
INPUTS: deploy_runs (a DONE run made by the deploy scripts of this work tree, a small project).
EXCLUDES: `new` itself (test_scoped_new_entries.py); the choice of a stub file (CS-1).
SOURCE_OF_TRUTH: cc-slicing/slice_run_start.md §6, §7; deploy-testing-forces
    references/schema.md "Scoped deploy run".
"""

from __future__ import annotations

import copy
import hashlib
from pathlib import Path

import lt_kept
import pytest
from deploy_runs import evaluation, lt, row, scoped_run, start, write_round, write_tests
from lt_run import Run
from lt_scope import open_scope, write_errors
from slice_runs import commit, file_of, put, put_json, read
from tf_loop import GateError

SEVEN = ["T3", "T4", "T5", "T6", "T7", "T8", "T10"]  # new ids, as T9 is cut
TABLE = ("@pytest.mark.parametrize('n', [{}])\ndef test_{}(n):\n"
         "    assert add(n, 1) == n + 1\n\n\n")


def refusal(folder: Path, project: Path, entries: str | None, split: str | None = None) -> str:
    """Why no scoped run over `folder` starts."""
    with pytest.raises(GateError) as refused:
        open_scope(str(folder), entries, project, "spec.md", split)
    return str(refused.value)


def test_a_scope_needs_a_done_run_and_watches_all_but_its_own_functions(finished: Path) -> None:
    project, done = finished.parents[1], read(finished, "state.json")
    contract = finished / "test_contract.json"
    text = contract.read_bytes().replace(b"\r\n", b"\n")
    digest = hashlib.sha256(text).hexdigest()
    contract.write_bytes(text.replace(b"\n", b"\r\n"))  # as git may check it out
    put_json(finished, "state.json", {**done, "project": f"{project.as_posix()}/tests/.."})
    put(project, file_of("T2"), "def test_t1():\n    pass\n\n\ndef test_t2():\n    pass\n")
    for home, watched in (("T1", {"test_t1", "test_t2"}), ("T2", {"test_t2"})):
        put_json(finished, "kept/rows.json", {
            "rows": [{**row("T1"), "test_file": file_of(home)}, row("T2")]})
        scope = open_scope(f"{finished}/../a", " T3 , ,T1", project, "spec.md")
        assert (scope["parent"], scope["parent_sha256"]) == (finished.as_posix(), digest)
        assert (scope["entries"], set(scope["files"])) == (["T3", "T1"], {file_of("T2")})
        assert set(scope["files"][file_of("T2")]) - {lt_kept.NAMES_USED} == watched

    other, state = (project / project.name).as_posix(), done
    for fault, told in (  # each joins the faults above it, and is the one named
            ({"spec": "docs/spec.md"}, "--spec spec.md: the DONE run's spec is docs/spec.md"),
            ({"project": other}, f"--scope {finished} belongs to another project, {other}"),
            *(({"phase": phase}, f"a DONE run that keeps its stubs; {finished} is in {phase} (")
              for phase in ("AMEND", "REPAIR", "BLOCKED")),
            ({"scope": {"parent": "x/a"}},
             f"--scope {finished} is a merged scoped run; scope its DONE run x/a")):
        state = {**state, **fault}
        put_json(finished, "state.json", state)
        assert told in refusal(finished, project, " ,")
    put_json(finished, "state.json", done)
    assert f"{finished.parent} is not a run folder" in refusal(finished.parent, project, "T1")
    assert {refusal(finished, project, e) for e in (None, " ,")} == {"--entries names no entry"}
    assert refusal(finished, project, "T1x,T0,T9,T3,T1,T3,T1").splitlines() == [
        "T1x: not a test id T<k>", "T0: not a test id T<k>", "T1: named twice", "T3: named twice",
        "T9: a cut id of the DONE run"]
    for kept in ("kept/rows.json", "kept/expectations.json"):
        (finished / kept).rename(finished / "away")
        assert "needs a DONE run that keeps its stubs" in refusal(finished, project, "T1")
        (finished / "away").rename(finished / kept)


def test_a_malformed_write_round_gives_errors(finished: Path) -> None:
    other = "tests/test_other.py"  # a test of the project that is none of the contract's
    put(finished.parents[1], other, "def test_other():\n    pass\n")
    put_json(finished, "state.json", {**read(finished, "state.json"), "repairs": [
        {"test": "T3", "kind": "improve", "outcome": "accepted"}]})  # the budgets read its rules
    run = Run(scoped_run(finished, "T2,T3"))
    may_not = ("T3.test_file: {} is neither a new test_*.py file nor an existing test file of this "
               "contract it may change")

    for tests, error in (
            ("T3", "write.tests: must be list"),
            ([], "tests: the write round holds []; the scope names ['T2', 'T3']"),
            ([row("T2"), row("T3"), row("T4")],
             "tests: the write round holds ['T2', 'T3', 'T4']; the scope names ['T2', 'T3']"),
            (["T3"], "tests[0]: must be an object"),
            ([row("T2"), {}], "tests[1]: missing field 'id'"),
            *(([{k: v for k, v in row("T3").items() if k != field}],
               f"tests[0]: missing field '{field}'")
              for field in ("id", "rules", "test_file", "stubs")),
            *(([{**row("T3"), field: 5}], f"tests[0].{field}: must be {kind}")
              for field, kind in (("rules", "list"), ("test_file", "str"), ("stubs", "list"))),
            *(([row("T2"), {**row("T3"), "test_file": path}], may_not.format(path))
              for path in ("pkg/a.py", "pkg/new.py", "tests/test_t3.txt", other, file_of("T2")))):
        errors = write_errors(run, {**write_round(), "tests": tests}, None, frozenset())
        assert type(errors) is list and error in errors
    assert "write: missing field 'tests'" in write_errors(run, {}, None, frozenset())
    beside_t1 = {**write_round(), "tests": [
        row("T2"), {**row("T3"), "test_file": file_of("T1")}]}
    assert write_errors(run, beside_t1, None, frozenset()) == []


def test_accepted_improvements_raise_budgets_and_a_changed_boundary_names_its_test(
        finished: Path) -> None:
    """T1 and T11 stay outside the scope and T2 is rewritten; T1 and T2 are improvements."""
    put_json(finished, "state.json", {
        **read(finished, "state.json"), "evaluation": "evaluation/older.json", "repairs": [
            {"test": i, "kind": kind, "outcome": outcome} for i, kind, outcome in (
                ("T1", "improve", "accepted"), ("T2", "improve", "accepted"),
                ("T3", "improve", "refused"), ("T4", "fix", "accepted"))]})
    put_json(finished, "kept/rows.json", {"rows": [
        {**row("T1"), "rules": ["R1", "R2"], "boundaries": ["BD1", "BD2"]}, row("T2"),
        {**row("T11"), "rules": ["R2"]}]})
    folder = scoped_run(finished, ",".join(["T2", *SEVEN]))
    new = {**evaluation(), "boundaries": [
        {"id": bound, "rule": "R1", "seam": "calc.add", "args": {"left": 1}, "expect": "2"}
        for bound in ("BD1", "BD2")]}
    put_json(folder, "evaluation/r1.json", new)
    doc = {**write_round("T2"), "tests": [
        row("T2"), *({**row(i), "rules": ["R1", "R2"]} for i in SEVEN)]}

    for cited, changes in (
            (("R2", "BD2", "calc.add"),
             [("rules", "statement"), ("boundaries", "args"), ("seams", "signature")]),
            ((), [("seams", "resources"), *(("rules", field) for field in (
                "source", "risk", "risk_reason", "budget", "budget_reason"))]),
            *((("BD2",), [("boundaries", field)]) for field in ("rule", "seam", "args", "expect")),
            *((("calc.add",), [("seams", field)]) for field in ("path", "symbol", "signature"))):
        older = copy.deepcopy(new)
        for items, field in changes:
            older[items][-1][field] = "as it was"
        older["rules"].insert(0, {**older["rules"][0], "id": "R0"})  # a rule the new one lacks
        put_json(finished, "evaluation/older.json", older)
        assert write_errors(Run(folder), doc, None, frozenset()) == [
            "R1: 8 tests exceed the rule's budget of 7",
            "R2: 10 tests exceed the rule's budget of 8",
            *(f"{i} is outside the scope but cites {item}, which changed; name {i} in the scope"
              for i, cites in (("T1", ("R2", "BD2", "calc.add")), ("T11", ("R2", "calc.add")))
              for item in cites if item in cited)]


def test_a_split_has_room_for_its_tests_and_must_move_them_unchanged(finished: Path) -> None:
    project, head = finished.parents[1], "import pytest\nfrom calc import add\n\n\n"
    put(project, file_of("T1"), head + TABLE.format("1, 2, 3, 4, 5, 6, 7", "t1"))
    put_json(finished, "kept/expectations.json", {"T1": lt_kept.expectations(project, row("T1"))})
    put_json(finished, "kept/rows.json", {
        "rows": [{**row("T1"), "rules": ["R1", "R3"]},
                 *({**row(i), "rules": ["R1", "R2"]} for i in ("T2", "T11", "T12"))]})
    state, full = read(finished, "state.json"), evaluation()
    full["rules"] = [{**full["rules"][0], "id": i, "budget": 1} for i in ("R1", "R2", "R3")]
    put_json(finished, state["evaluation"], full)
    put_json(project, "split.json", {
        "source": "T1", "approval": {"quote": "yes", "message_id": "m", "time": "t"},
        "tests": [{"id": i, "cases": [str(n)]} for n, i in enumerate(SEVEN, 1)]})
    split = str(project / "split.json")
    assert "T1,T2 must name the source 'T1' alone" in refusal(finished, project, "T1,T2", split)
    code, printed = start(finished, "T1", "--split", split)
    assert code == 0, printed
    run = Run(finished.parent / "s")
    entries, watched = run.state["scope"]["entries"], run.state["scope"]["files"]
    assert entries == SEVEN and list(watched) == [file_of(i) for i in ("T1", "T11", "T12", "T2")]
    assert "test_t1" not in watched[file_of("T1")]  # the source's function moves, the rest stays
    assert "import pytest" in watched[file_of("T1")]
    moved = head + "".join(TABLE.format(n, i.lower()) for n, i in enumerate(SEVEN, 1))
    doc = {**write_round(), "tests": [
        {**row("T1"), "rules": ["R1", "R3"], "id": i, "test_name": f"test_{i.lower()}"}
        for i in SEVEN]}

    put(project, file_of("T1"), moved)
    assert "tests[0]: missing field 'rules'" in write_errors(
        run, {**doc, "tests": [{"id": "T3"}]}, None, frozenset())
    for improved, errors in (  # an improvement stands beyond the budget
            (("T11",), ["R1: 10 tests exceed the rule's budget of 8",
                        "R2: 3 tests exceed the rule's budget of 2"]), (("T1", "T11", "T12"), [])):
        put_json(finished, "state.json", {**state, "repairs": [
            {"test": i, "kind": "improve", "outcome": "accepted"} for i in improved]})
        assert write_errors(run, doc, None, frozenset()) == errors
    put(project, file_of("T1"), moved.replace("n + 1", "n + 2", 1))
    errors = write_errors(run, doc, None, frozenset())
    assert {error.split(":")[0] for error in errors} == {"SPLIT_ASSERTION", "SPLIT_BODY"}


def test_the_gate_of_a_scoped_run_keeps_the_allow_list(finished: Path) -> None:
    project, settings = finished.parents[1], "from hypothesis import settings\n"
    put(project, file_of("T1"), settings + (project / file_of("T1")).read_text(encoding="utf-8"))
    commit(project)  # T1's import is older than the scoped run
    folder = scoped_run(finished, "T4,T5")
    write_tests(project, "T4", "T5")
    put(project, file_of("T5"), settings + (project / file_of("T5")).read_text(encoding="utf-8"))
    put_json(finished, "kept/rows.json", {
        "rows": [{**row("T1"), "boundaries": ["BD2"]}, row("T2")]})

    for left, refused in (
            (7, ["boundary BD1: value not found in tests/test_t5.py::test_t5"]),
            (5, ["tests/test_t5.py:1: from hypothesis import settings is outside the Hypothesis "
                 "allow-list",
                 "tests/conftest.py: the lean profile pair is required when a row is a property"])):
        put_json(folder, "evaluation/r1.json", {**evaluation(), "boundaries": [
            {"id": bound, "rule": "R1", "seam": "calc.add", "args": {"left": value},
             "expect": "6"} for bound, value in (("BD1", left), ("BD2", 8))]})
        put_json(folder, "write/r1.json", {**write_round(), "tests": [
            row("T4"), {**row("T5"), "kind": "property", "boundaries": ["BD1"]}]})
        code, printed = lt("--run", str(folder), "advance")
        assert (code, printed.splitlines()[1:-1]) == (1, refused)
