"""Whether the finished tests are as the last done slice left them (SS-9 to SS-12).

INTENT: Discriminate that a scoped start is denied, leaving no row, once a finished test, its
    contract or a conftest.py changed since the run's base commit, was never committed, or was
    weakened and committed between the slices, and that a change of any other file denies nothing.
INPUTS: slice_runs (scratch repositories, the hook in this process).
EXCLUDES: Which tests may be started over and what authorises it.
SOURCE_OF_TRUTH: cc-slicing/slice_run_start.md §5 SS-9 to SS-12, §6, §7.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from code_commander_hook_harness import git
from slice_runs import (
    CONTRACT,
    FINISHED,
    IGNORED,
    build_second_slice,
    commit,
    commit_as_base,
    entry,
    file_of,
    fixed_by_the_last_slice,
    gives,
    init_denial,
    only_the_working_tree_is_as_the_base,
    put,
    put_json,
    read,
    reword_t1,
    run_of,
    set_run_file,
    source_of,
    start_records,
)

from tools.code_commander import slice_start

KEPT = f"{FINISHED}/kept/rows.json"
STATE = f"{FINISHED}/state.json"
CONFTEST = "pkg/sub/conftest.py"
FORCED = "local/conftest.py"  # tracked, though .gitignore names its folder
T1_FILE, T2_FILE = "tests/test_t1.py", "tests/test_t2.py"


def fault_of(root: Path) -> str | None:
    finished = slice_start.finished_tests(run_of(root, "p-S2"))
    assert finished is not None
    return slice_start.start_fault(run_of(root, "p-S2"), finished)


def assert_denied(root: Path, text: str) -> None:
    """The rule and the hook deny the start for `text`."""
    assert gives(fault_of(root), text)
    assert gives(init_denial(root), text)


# --- SS-9, SS-10 --------------------------------------------------------------------------------


@pytest.mark.parametrize("base_commit", [None, "0" * 40], ids=["none", "unknown-to-git"])
def test_a_run_without_a_known_base_commit_is_denied(
        second: Path, base_commit: str | None) -> None:
    set_run_file(second, "p-S2", base_commit=base_commit)
    text = "the run file names no base commit that git knows"

    assert_denied(second, text)
    assert start_records(second) == []
    finished = slice_start.finished_tests(run_of(second, "p-S2"))
    with pytest.raises(slice_start.SliceStartError) as fault:
        slice_start.carried_tests(run_of(second, "p-S2"), finished)
    assert text in str(fault.value)


DAMAGES = {"not-utf-8": (b"T1 holds", b"T1 \xffholds"), "not-json": (b'"tests"', b'"tests'),
           "not-json-and-no-state": (b'"tests"', b'"tests')}
NOT_ADDED = {"test-not-added": (T1_FILE,),
             "neither-state-nor-tests-added": (STATE, T1_FILE, T2_FILE),
             "not-json-and-no-state": (STATE,), "shared-test-not-added": (T1_FILE,)}


@pytest.mark.parametrize("mended", [False, True], ids=["still", "mended-since"])
@pytest.mark.parametrize("case, text", [
    ("never-committed", f"not in the base commit: {STATE}, {CONTRACT}"),
    ("test-not-added", f"not in the base commit: {T1_FILE}"),
    ("neither-state-nor-tests-added",  # the contract lists T2 before T1
     f"not in the base commit: {STATE}, {T1_FILE}, {T2_FILE}"),
    ("not-utf-8", f"cannot be read in the base commit: {CONTRACT}"),
    ("not-json", f"cannot be read in the base commit: {CONTRACT}"),
    ("utf-16", f"cannot be read in the base commit: {CONTRACT}"),
    ("not-json-and-no-state", f"not in the base commit: {STATE}"),
    ("shared-test-not-added", f"not in the base commit: {T1_FILE}"),  # T1 and T10 share it
])
def test_finished_tests_the_base_commit_does_not_give_are_denied(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str, text: str,
        mended: bool) -> None:
    """The working tree holds each file; the contract is damaged in one place, and so committed.
    `mended`: a later commit, the index and the working tree hold every file whole."""
    root = tmp_path / "repo"
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(root))
    build_second_slice(root, ignored=(
        f"{IGNORED}.lean_tests/\n" if case == "never-committed" else IGNORED))
    if case == "shared-test-not-added":
        add_t10_to_t1s_file(root)
        commit(root)
    whole = (root / CONTRACT).read_bytes()
    if case in DAMAGES:
        assert whole.count(DAMAGES[case][0]) == 1
        (root / CONTRACT).write_bytes(whole.replace(*DAMAGES[case]))
        commit_as_base(root)
    if case == "utf-16":
        (root / CONTRACT).write_bytes(whole.decode("utf-8").encode("utf-16"))
        commit_as_base(root)
    if case in NOT_ADDED:
        git(root, "rm", "-q", "--cached", *NOT_ADDED[case])
        git(root, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "without them")
        set_run_file(root, "p-S2", base_commit=git(root, "rev-parse", "HEAD"))
    if mended:
        put(root, ".gitignore", IGNORED)
        (root / CONTRACT).write_bytes(whole)
        commit(root)
        assert git(root, "ls-files", STATE, CONTRACT, T1_FILE, T2_FILE).count("\n") == 3

    assert_denied(root, text)
    finished = slice_start.finished_tests(run_of(root, "p-S2"))
    with pytest.raises(slice_start.SliceStartError) as fault:
        slice_start.carried_tests(run_of(root, "p-S2"), finished)
    assert gives(str(fault.value), text)


# --- SS-11 --------------------------------------------------------------------------------------


# A file of each group SS-11 names; a conftest.py sorts on both sides of the test's file, so the
# groups' own lists joined in any order are not sorted.
EACH_GROUP = (KEPT, "conftest.py", T1_FILE, "zone/conftest.py")


def add_t10_to_t1s_file(root: Path) -> None:
    """The finished contract carries T10 too, in the file of T1."""
    contract = read(root, CONTRACT)
    put_json(root, CONTRACT, {**contract, "tests": [
        *contract["tests"], entry("T10", test_file=T1_FILE)]})
    put(root, T1_FILE, source_of("T1") + source_of("T10"))


def change(root: Path, how: str, path: str) -> list[str]:
    """Change one file; return the paths the denial must name, a rename's new one, which sorts
    before the old one, only where a file added there counts."""
    if how in ("edit", "add", "edit-shared"):
        put(root, path, "CHANGED = 1\n")
        return [path]
    if how == "delete":
        (root / path).unlink()
        return [path]
    renamed = (Path(path).parent / f"a_{Path(path).name}").as_posix()
    (root / path).rename(root / renamed)
    return [renamed, path] if path.startswith(FINISHED) else [path]


IN_EVERY_STAGE = pytest.mark.parametrize("stage", ["unstaged", "staged", "committed"])


def assert_a_change_is_denied(root: Path, how: str, paths: tuple[str, ...], stage: str) -> None:
    """Change these files and bring the change to `stage`: the start is denied, names each of them
    and leaves no row; from the first commit, before the finished run, SS-10 denies it instead."""
    changed = sorted(named for path in paths for named in change(root, how, path))
    if stage == "staged":
        git(root, "add", "-A")
    elif stage == "committed":
        commit(root)

    assert_denied(root, f"changed since the base commit: {', '.join(changed)}")
    assert start_records(root) == []
    first = git(root, "rev-list", "--max-parents=0", "HEAD")
    set_run_file(root, "p-S2", base_commit=first)  # SS-10 fails too, earlier
    assert gives(fault_of(root), f"not in the base commit: {STATE}, {CONTRACT}")


@IN_EVERY_STAGE
@pytest.mark.parametrize("how", ["edit", "delete", "rename"])
@pytest.mark.parametrize("path", [KEPT, T1_FILE, CONFTEST])
def test_any_change_since_the_base_commit_is_denied(
        second: Path, path: str, how: str, stage: str) -> None:
    assert fault_of(second) is None  # so the change alone is what denies the start
    assert_a_change_is_denied(second, how, (path,), stage)


@IN_EVERY_STAGE
@pytest.mark.parametrize("how, paths", [
    ("edit", (CONTRACT,)), ("edit", (STATE,)), ("edit", ("conftest.py",)),
    ("add", (f"{FINISHED}/kept/extra.json",)), ("add", ("docs/deep/conftest.py",)),
    ("edit", EACH_GROUP), ("edit", (FORCED,)), ("edit-shared", (T1_FILE,)),
    ("add", ("módulo nuevo/conftest.py",))])
def test_each_file_the_finished_tests_rest_on_counts_as_changed(
        second: Path, how: str, paths: tuple[str, ...], stage: str) -> None:
    if FORCED in paths:
        put(second, FORCED, "LIMIT = 1\n")
        git(second, "add", "-f", FORCED)
        commit_as_base(second)
        assert fault_of(second) is None
        assert init_denial(second) is None
    if how == "edit-shared":  # T10 has no row in the last slice's run: SS-12 fails too, later
        add_t10_to_t1s_file(second)
        commit_as_base(second)

    assert_a_change_is_denied(second, how, paths, stage)


def crlf(root: Path, *paths: str) -> None:
    for path in paths:
        (root / path).write_bytes((root / path).read_bytes().replace(b"\n", b"\r\n"))


@pytest.mark.parametrize("differs", [
    "graph", "new-test", "evidence", "ignored-conftest", "no-conftest", "line-ends",
    "folder-named-alike", "only-the-index", "not-in-head", "only-head-and-the-index"])
def test_a_difference_git_does_not_see_or_that_is_no_test_is_allowed(
        second: Path, differs: str) -> None:
    if differs == "graph":
        put(second, ".planning/graphs/graph.json", '{"nodes": []}\n')
    elif differs == "new-test":  # left behind by a scoped run that ended BLOCKED
        put(second, file_of("T3"), source_of("T3"))
    elif differs == "evidence":
        put(second, f"{FINISHED}/evidence/gate-r1.json", '{"errors": []}\n')
    elif differs == "ignored-conftest":
        put(second, "local/conftest.py", "LIMIT = 2\n")
    elif differs == "no-conftest":  # its name only ends like one
        put(second, "pkg/old_conftest.py", "LIMIT = 2\n")
    elif differs == "folder-named-alike":
        put(second, f"{FINISHED}2/state.json", "{}\n")
    elif differs == "only-the-index":  # the file stays on disk as it was committed
        git(second, "rm", "-q", "--cached", T1_FILE)
    elif differs == "not-in-head":
        git(second, "rm", "-q", "--cached", T1_FILE, STATE, "conftest.py")
        git(second, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "without them")
    elif differs == "only-head-and-the-index":
        only_the_working_tree_is_as_the_base(second, T1_FILE, CONTRACT, STATE, "conftest.py")
    else:
        git(second, "config", "core.autocrlf", "true")
        crlf(second, T1_FILE, "conftest.py")
        assert git(second, "diff", "--name-only") == ""

    assert fault_of(second) is None
    assert init_denial(second) is None


# --- SS-12 --------------------------------------------------------------------------------------


def without_rows_of_t1(root: Path) -> None:
    log = run_of(root, "p-S1").expectations
    log.write_bytes(b"\n".join(line for line in log.read_bytes().split(b"\n")
                               if b"\tclaim\tT1\t" not in line))


LEFT = "not as the last done slice left them: "


@pytest.mark.parametrize("between, named", [
    ("t1-weakened", "T1"), ("t2-weakened", "T2"), ("contract-changed", "T1, T2"),
    ("no-row-of-t1", "T1"), ("fixed", None), ("fix-undone", "T1"),
    ("t10-added-to-t1s-file", "T1, T10, T2")])
def test_a_test_changed_and_committed_between_the_slices_is_denied(
        second: Path, between: str, named: str | None) -> None:
    if between in ("t1-weakened", "t2-weakened"):
        weakened = between[:2].upper()
        put(second, file_of(weakened), source_of(weakened, "True"))
    elif between == "contract-changed":
        reword_t1(second)
    elif between == "t10-added-to-t1s-file":  # as text, T10 stands before T2
        add_t10_to_t1s_file(second)
    elif between == "no-row-of-t1":
        without_rows_of_t1(second)
        put(second, "pkg/a.py", "VALUE = 2\n")
    else:
        fixed_by_the_last_slice(second)
    if between == "fix-undone":
        put(second, file_of("T1"), source_of("T1"))
    commit_as_base(second)
    only_the_working_tree_is_as_the_base(second, T1_FILE, T2_FILE, CONTRACT)

    if named is None:
        assert fault_of(second) is None
        assert init_denial(second) is None
    else:
        assert_denied(second, f"{LEFT}{named}")
