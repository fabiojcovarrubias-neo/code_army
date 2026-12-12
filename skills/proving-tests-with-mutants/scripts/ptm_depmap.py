"""The recorded dependency map of a run: what each test depended on and ran, kept for selection.

INTENT: Keep, at every suite checkpoint, the facts the affected-set rule needs later: each test's
    dependency files with their digests, the production lines it ran, and the text of those files
    then, so a later change can be compared with what the test really measured.
OWNS: `depmap.json` (per test: `files` {rel: sha}, `lines` {rel: [lines]} or None while unmeasured,
    `in_process`, `test_file`, `test_name`; `production` {rel: sha}); the content-addressed
    `snapshots/<sha>` of every mapped file; marking a test unmeasured after its file changed without
    a checkpoint; the tests a change affects since their green (`affected_since_green`); the test
    digests mutant cells are stamped with (`test_digests`: the test and every file it depends on).
INPUTS: The run folder and project; the run's tests, dependency files and reached lines; the
    production file list (ptm_baseline.py passes it, so this module never imports it).
OUTPUTS: depmap.json and snapshots; affected test ids with their reasons; test digests.
INVARIANTS: A snapshot is stored before the map names its digest; an entry whose test changed
    outside a checkpoint has `lines` None, so the rule never trusts lines of another test version;
    a test with no entry is always affected.
EXCLUDES: The rule itself (ptm_affected.py); running tests and the coverage behind the lines
    (ptm_baseline.py); when selection is disabled (`--full`, the callers).
DEPENDS_ON: ptm_affected.py; tf_evidence.py, tf_loop.py of the testing-forces skill.
SOURCE_OF_TRUTH: SPEC-parallel-by-default rev 2, "Dependency map" and "Affected-set rule"; user
    stories 13, 26-28.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from ptm_affected import affected_tests, test_digest
from tf_evidence import write_json_atomic
from tf_loop import sha256_file

DEPMAP = "depmap.json"
SNAPSHOTS = "snapshots"


def _sha(path: Path) -> str | None:
    return sha256_file(path) if path.is_file() else None


def read_depmap(folder: Path) -> dict:
    try:
        return json.loads((folder / DEPMAP).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"production": {}, "tests": {}}


def _snapshot(folder: Path, project: Path, rels: set[str]) -> dict[str, str | None]:
    """Each file's digest now, its text kept under snapshots/<digest>."""
    digests = {}
    for rel in sorted(rels):
        path, sha = project / rel, _sha(project / rel)
        if sha is not None and not (folder / SNAPSHOTS / sha).is_file():
            (folder / SNAPSHOTS).mkdir(parents=True, exist_ok=True)
            (folder / SNAPSHOTS / sha).write_bytes(path.read_bytes())
        digests[rel] = sha
    return digests


def save_measured(folder: Path, project: Path, tests: list[dict], deps: dict[str, list[str]],
                  reached: dict[str, dict[str, set[int]]], production: list[str]) -> None:
    """A checkpoint's map: the measured tests replace their entries; the others keep theirs."""
    depmap = read_depmap(folder)
    depmap["production"] = _snapshot(folder, project, set(production))
    for test in tests:
        depmap["tests"][test["id"]] = {
            "files": _snapshot(folder, project, set(deps[test["id"]])), "test_file": test["test_file"],
            "test_name": test["test_name"], "in_process": test.get("in_process", True),
            "lines": {rel: sorted(lines) for rel, lines in reached.get(test["id"], {}).items() if rel in production}}
    write_json_atomic(folder / DEPMAP, depmap)


def mark_unmeasured(folder: Path, project: Path, test: dict, files: list[str]) -> None:
    """A test made green again without a checkpoint (a fix, an accepted test): its files are taken
    now, and its lines are unknown until the next checkpoint measures them."""
    depmap = read_depmap(folder)
    depmap["tests"][test["id"]] = {"files": _snapshot(folder, project, set(files)), "test_file": test["test_file"],
                                   "test_name": test["test_name"], "in_process": test.get("in_process", True),
                                   "lines": None}
    write_json_atomic(folder / DEPMAP, depmap)


def measured(folder: Path, test_ids: list[str]) -> bool:
    """Every test has an entry whose lines a checkpoint measured."""
    entries = read_depmap(folder)["tests"]
    return all(entries.get(t, {}).get("lines") is not None for t in test_ids)


def affected_since_green(folder: Path, project: Path, test_ids: list[str], production: list[str]) -> dict[str, str]:
    """Of `test_ids` (green, with a changed dependency key), those the change can affect, with why."""
    depmap = read_depmap(folder)
    entries = {t: dict(depmap["tests"][t], siblings=_siblings(depmap["tests"], depmap["tests"][t]))
               for t in test_ids if t in depmap["tests"]}
    rels = {rel for e in entries.values() for rel in e["files"]} | set(production) | set(depmap["production"])
    now = {rel: _sha(project / rel) for rel in rels}
    texts = {rel: (project / rel).read_text(encoding="utf-8") for rel in rels if now[rel] is not None}
    wanted = {sha for e in entries.values() for sha in e["files"].values()} | set(depmap["production"].values())
    snapshots = {sha: (folder / SNAPSHOTS / sha).read_text(encoding="utf-8") for sha in wanted
                 if sha and (folder / SNAPSHOTS / sha).is_file()}
    found = affected_tests(entries, now, snapshots, texts, set(production), depmap["production"])
    return found | {t: "not mapped by any checkpoint" for t in test_ids if t not in entries}


def _siblings(entries: dict[str, dict], entry: dict) -> set[str]:
    """The other mapped tests of the entry's test file: the functions its digest leaves out."""
    return {e["test_name"] for e in entries.values() if e["test_file"] == entry["test_file"]}


def test_digests(project: Path, tests: list[dict], deps: dict[str, list[str]]) -> dict[str, str | None]:
    """Each test's digest now: its file without its sibling tests (ptm_affected.test_digest), and
    every other file it depends on (conftests, helper modules, data, the code it ran). None when the
    test cannot be found: a cell stamped with None is always rerun."""
    out = {}
    for test in tests:
        path = project / test["test_file"]
        siblings = {t["test_name"] for t in tests if t["test_file"] == test["test_file"]}
        own = test_digest(path.read_text(encoding="utf-8"), test["test_name"], siblings) if path.is_file() else None
        others = sorted(f"{rel}={_sha(project / rel)}" for rel in deps.get(test["id"], []) if rel != test["test_file"])
        out[test["id"]] = None if own is None else hashlib.sha256("|".join([own, *others]).encode()).hexdigest()
    return out
