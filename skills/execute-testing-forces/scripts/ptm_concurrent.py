"""Several Gremlins sessions at once: each group's own root, a shared worker budget, and waves.

INTENT: Start every group's session at the same time within the machine's worker budget, without
    two sessions sharing a report file or a cache, and without two groups whose tests may conflict
    running together.
OWNS: The session root of a group (the project for the run's project group, pinned in state the
    first time a root is asked for; for every other group a
    mirror of the project under `gremlins/mirror/<group>`, re-copied before each session, because
    pytest-gremlins 1.15.1 writes its JSON report to `<rootdir>/coverage/gremlins/gremlins.json`
    (plugin.py `_write_json_report`) and its cache to `<rootdir>/.gremlins_cache`, so two sessions in
    one root overwrite each other); splitting the budget (a group that is not mutant-parallel-safe
    gets 1 worker, the safe groups share the rest); the waves (every safe group and at most one
    serial group per wave); running one wave's sessions concurrently, launched in group order; the
    id a mutation has in another root (`gremlin_id_at`). Secrets (`.env*`, `*.env`) are never mirrored.
    On Windows a mirror is built and emptied through extended-length paths (`\\\\?\\`), so a project
    file within MAX_PATH is mirrored even when its mirror path is not (WC-2, 2026-12-16); which of a
    session's own files its mirror puts beyond MAX_PATH while the machine's long paths are off
    (`beyond_max_path`), since the session's interpreter opens them through ordinary paths.
INPUTS: The run's groups; the budget W; one callable per session that runs it to its end.
OUTPUTS: Roots, worker counts, waves, and each session's result in launch order.
INVARIANTS: The project group always runs in the project, every other group always in its own
    mirror, so each root keeps its own cache from session to session; a mirror's rows are reported
    under the project's ids. No mirror is used when the project's code is importable from the
    interpreter's own path (`mirrors_isolated`): then every group runs in the project, one at a
    time. Two serial groups never share a wave. A lone session runs on the calling thread, so an interruption reaches the caller as is.
    Sessions of one wave start in group order, LAUNCH_GAP seconds apart.
EXCLUDES: The session's command, marker, purge and classification (ptm_gremlins.py,
    ptm_mutation.py); which groups need a session (ptm_mutation.py, ptm_final.py).
DEPENDS_ON: ptm_gremlins.py (GROUP_ORDER); the standard library.
SOURCE_OF_TRUTH: SPEC-parallel-by-default rev 2 "Concurrency of sessions", user stories 14-17;
    design §4 "Running mutants" (a group that is not mutant-parallel-safe gets 1 worker).
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TypeVar

from ptm_gremlins import GROUP_ORDER

MAX_PATH = 260  # Windows' limit on an ordinary path while LongPathsEnabled is 0
LAUNCH_GAP = 1.0  # seconds between two launches of one wave: a deterministic start order
# Never copied into a mirror: version control, the runs of either pass, caches, reports and
# virtual environments; a mirror needs the sources, tests and pytest configuration only.
NOT_MIRRORED = {".git", ".proving_tests", ".testing_forces", ".lean_tests", ".gremlins_cache",
                ".hypothesis", "coverage", "__pycache__", ".venv", "venv", "node_modules",
                ".code_commander"}
Result = TypeVar("Result")


def is_safe(key: str) -> bool:
    return key.startswith("safe")


def first_group(keys: list[str]) -> str:
    return min(keys, key=GROUP_ORDER.index)


def session_root(project: Path, run_folder: Path, project_group: str, key: str) -> Path:
    return project if key == project_group else run_folder / "gremlins" / "mirror" / key


def gremlin_id_at(gremlin_id: str, rel: str, root: Path) -> str:
    """The id Gremlins gives the same mutation when its file sits at `root / rel`.

    Why: pytest-gremlins 1.15.1 names a gremlin `<stem>_<md5 of the file's path>[:4]_g<NNN>`
    (instrumentation/transformer.py `gremlin_file_prefix`), so one mutation has another id in a
    mirror; the counter `g<NNN>` is the mutation itself."""
    path = str(root / rel)
    digest = hashlib.md5(path.encode(), usedforsecurity=False).hexdigest()[:4]
    return f"{Path(rel).stem}_{digest}_{gremlin_id.rsplit('_', 1)[1]}"


def extended(path: Path) -> Path:
    """The same location in Windows' extended-length form, which MAX_PATH (260) does not bound when
    the machine's LongPathsEnabled is 0; elsewhere the path as given."""
    if os.name != "nt":
        return path
    absolute = os.path.abspath(path)
    if absolute.startswith("\\\\?\\"):
        return Path(absolute)
    if absolute.startswith("\\\\"):  # a UNC share: \\server\share -> \\?\UNC\server\share
        return Path("\\\\?\\UNC\\" + absolute[2:])
    return Path("\\\\?\\" + absolute)


def long_paths_enabled() -> bool:
    """Whether this machine opens ordinary paths beyond MAX_PATH: always outside Windows; on Windows
    only when LongPathsEnabled is 1 (absent means 0, Windows' default)."""
    if os.name != "nt":
        return True
    import winreg  # Windows only

    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\FileSystem") as key:
            return winreg.QueryValueEx(key, "LongPathsEnabled")[0] == 1
    except OSError:
        return False


def beyond_max_path(root: Path, rels: list[str]) -> list[str]:
    """The files of `rels` that a session in `root` could not open by an ordinary path."""
    if long_paths_enabled():
        return []
    return [rel for rel in rels if len(os.path.abspath(root / rel)) >= MAX_PATH]


def sync_mirror(project: Path, mirror: Path) -> None:
    """Make `mirror` a fresh copy of the project's files, keeping only its own Gremlins cache."""
    project, mirror = extended(project), extended(mirror)
    mirror.mkdir(parents=True, exist_ok=True)
    for entry in mirror.iterdir():
        if entry.name != ".gremlins_cache":
            shutil.rmtree(entry) if entry.is_dir() else entry.unlink()
    for entry in project.iterdir():
        if entry.name in NOT_MIRRORED or entry.name.startswith(".env") or entry.name.endswith(".env"):
            continue
        if entry.is_dir():
            shutil.copytree(entry, mirror / entry.name, ignore=shutil.ignore_patterns(*NOT_MIRRORED, ".env*", "*.env"))
        else:
            shutil.copy2(entry, mirror / entry.name)


def mirrors_isolated(python: str, project: Path, cwd: Path) -> bool:
    """Whether a mirror's tests would import the mirror's code: no entry of the project interpreter's
    own import path (an editable install's `.pth`, a PYTHONPATH entry) points into the project.
    Otherwise a mirror session would mutate files its tests never import, so no mirror is used."""
    probe = "import json, sys; print(json.dumps([p for p in sys.path if p]))"
    try:  # Popen, not run: the probe is no test or session, and is never mistaken for one
        with subprocess.Popen([python, "-c", probe], cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              stdin=subprocess.DEVNULL, text=True) as probe_process:
            stdout, _ = probe_process.communicate(timeout=120)
        entries = [Path(p).resolve() for p in json.loads(stdout)]
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
        return False  # unknown: fail closed, never a mirror
    return not any(entry.is_relative_to(project.resolve()) for entry in entries)


def split_budget(total: int, keys: list[str]) -> dict[str, int]:
    """1 worker per serial group; the safe groups share what is left, at least 1 each."""
    serial = [k for k in keys if not is_safe(k)]
    safe = [k for k in keys if is_safe(k)]
    share = max(1, (total - len(serial)) // len(safe)) if safe else 0  # at least 1: a session needs one
    return {k: 1 for k in serial} | {k: share for k in safe}


def waves(keys: list[str]) -> list[list[str]]:
    """Every safe group in the first wave with the first serial group; each further serial group
    in a wave of its own: two serial groups may share a resource their isolation does not cover."""
    ordered = sorted(keys, key=GROUP_ORDER.index)
    serial = [k for k in ordered if not is_safe(k)]
    first = [k for k in ordered if is_safe(k)] + serial[:1]
    return [w for w in [first] + [[k] for k in serial[1:]] if w]


def run_wave(jobs: list[Callable[[], Result]]) -> list[Result]:
    """Run the jobs at once, launched in order LAUNCH_GAP apart; a lone job on this thread."""
    if len(jobs) == 1:
        return [jobs[0]()]
    with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
        futures = []
        for index, job in enumerate(jobs):
            if index:
                time.sleep(LAUNCH_GAP)
            futures.append(pool.submit(job))
        return [future.result() for future in futures]
