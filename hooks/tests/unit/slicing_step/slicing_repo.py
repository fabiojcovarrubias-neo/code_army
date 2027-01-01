"""A project under slicing in a real git repository, as CS-2, CS-4 and cc-testing leave its files.

INTENT: Let each slicing-step test state only what it changes: the project, the plan, the slicing
    record, the build contract and the cc-testing runs are built and read back here.
OWNS: The base project and its remote; the hand-made slicing files, in the formats of
    slicing_record_keeper.md §6 and plan_gate.md §6; the readers of git and of those files.
INPUTS: `run_state.append_ledger`, which writes a run's ledger as the hooks do.
EXCLUDES: Assertions; the stand-in for graphify (stand_in_graphify.py). It never imports
    `slicing_record` or `plan_gate`, so a test needs neither to reach the stub under test.
SOURCE_OF_TRUTH: cc-slicing/slicing_step.md §4, §5, §9.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from tools.code_commander.run_state import ActiveRun, append_ledger

CONTRACT = "docs/c.md"
MAP = ".planning/graphs/graph.json"
SLICING = ".code_commander/slicing/r1"
PLAN = f"{SLICING}/slice_plan.json"
RECORD = f"{SLICING}/slicing_record.json"
BUILD = f"{SLICING}/build_contract.json"
RUNS = ".code_commander/runs"
OLD_DIGEST = "0" * 64
DEFECTS = [{"kind": "slice-too-wide", "slice": "S2", "item": "", "detail": "Größe – Í"}]
S1_COMMIT = "r1 S1: accepted in r1-S1-1"
CONTRACT_COMMIT = "r1: contract changed"
S1_STARTED, S1_DONE = ("S1", "started", "r1-S1-1"), ("S1", "done", "r1-S1-1")
S2_STARTED = ("S2", "started", "r1-S2-1")
CLOSED, STOPPED, RELEASED = ("closed",), ("stop",), ("released",)
IGNORED = ".code_commander/\ngraphify-out/\n.lean_tests/*/evidence/\n.lean_tests/current\n"
RULES = "# Contract\nRule 1.\nRule 2.\nRule 3.\nRule 4.\n"
# A commit hook that refuses, naming a file in UTF-8 and with a byte that is none.
REFUSED = "printf 'refused \\303\\215.md \\377\\n' >&2\nexit 1"
REFUSAL = "refused Í.md \ufffd"  # its message as ST-33 reads it
SOURCES = {"src/a.py": "A = 1\n", "src/b.py": "B = 1\n", "src/old.py": "OLD = 1\n"}


def as_json(data: object) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False)


@dataclass(frozen=True)
class Repo:
    """One checkout and what the tests write to it and read from it."""

    root: Path

    # --- files and git ---

    def put(self, relative: str, text: str) -> None:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))

    def content(self, relative: str) -> bytes | None:
        """The file's bytes, or None when it does not exist."""
        path = self.root / relative
        return path.read_bytes() if path.is_file() else None

    def append(self, relative: str, text: str) -> None:
        self.put(relative, (self.content(relative) or b"").decode("utf-8") + text)

    def remove(self, relative: str) -> None:
        (self.root / relative).unlink()

    def load(self, relative: str) -> dict:
        return json.loads((self.root / relative).read_text(encoding="utf-8"))

    def git(self, *arguments: str, **environment: str) -> str:
        return subprocess.run(
            ["git", "-c", "core.quotepath=off", *arguments], cwd=self.root, check=True,
            capture_output=True, encoding="utf-8", env={**os.environ, **environment}).stdout.strip()

    def commit(self, message: str = "work") -> str:
        """Commit every change; return the commit."""
        self.git("add", "-A")
        self.git("commit", "-qm", message)
        return self.head()

    def head(self) -> str:
        return self.git("rev-parse", "HEAD")

    def tree(self, revision: str | None = None) -> str:
        """The tree id of a commit, or of the working tree as it is now."""
        if revision is not None:
            return self.git("rev-parse", f"{revision}^{{tree}}")
        with tempfile.TemporaryDirectory() as scratch:
            index = str(Path(scratch) / "index")
            self.git("add", "-A", GIT_INDEX_FILE=index)
            return self.git("write-tree", GIT_INDEX_FILE=index)

    def commits(self, since: str) -> list[tuple[str, str]]:
        """The message and tree of each commit after `since`, oldest first."""
        lines = self.git("log", "--reverse", "--format=%B%x1f%T%x1e", f"{since}..HEAD")
        entries = [entry.split("\x1f") for entry in lines.split("\x1e") if entry.strip()]
        return [(message.strip(), tree.strip()) for message, tree in entries]

    def committed_paths(self) -> list[str]:
        """The paths the last commit changed."""
        return self.git("diff", "--no-renames", "--name-only", "HEAD~1", "HEAD").splitlines()

    def changed(self) -> set[str]:
        """The changed paths git shows, staged or not, each untracked file by itself."""
        shown = subprocess.run(
            ["git", "status", "--porcelain", "-z", "--untracked-files=all", "--no-renames"],
            cwd=self.root, check=True, capture_output=True, encoding="utf-8").stdout
        return {entry[3:] for entry in shown.split("\0") if entry}

    def files(self) -> dict[str, bytes]:
        """The bytes of every working file git does not ignore."""
        listed = subprocess.run(
            ["git", "ls-files", "-co", "--exclude-standard", "-z"], cwd=self.root, check=True,
            capture_output=True, encoding="utf-8").stdout
        found = {name: self.content(name) for name in listed.split("\0") if name}
        return {name: content for name, content in found.items() if content is not None}

    def remote_refs(self) -> str:
        return self.git("ls-remote", "origin")

    def hook(self, name: str, script: str) -> None:
        """Install a commit hook."""
        self.put(f".git/hooks/{name}", f"#!/bin/sh\n{script}\n")
        (self.root / ".git" / "hooks" / name).chmod(0o755)

    def disturb(self, kind: str, path: str) -> list[str]:
        """Change the working tree in one way; return the changed paths a pause must name."""
        if kind == "contract renamed":  # its old name is the contract's, so only the new one counts
            self.git("mv", CONTRACT, path)
            return [path]
        if kind == "renamed":
            (self.root / path).parent.mkdir(parents=True, exist_ok=True)
            self.git("mv", "src/b.py", path)
            return ["src/b.py", path]
        if kind == "deleted":
            self.remove(path)
        else:
            self.append(path, "\n")
        if kind == "staged":
            self.git("add", path)
        return [path]

    # --- the plan and the two files of CS-2 ---

    def plan(self, *slice_ids: str, contract: str = CONTRACT, texts: dict[str, str] | None = None,
             reasons: tuple[str, ...] = ()) -> str:
        """Write the plan; slice S<k> holds requirement FR-<k>. Return the plan's digest."""
        self.put(PLAN, as_json({
            "contract": contract,
            "requirements": [{"id": f"FR-{k[1:]}", "text": f"Rule {k[1:]}."} for k in slice_ids],
            "slices": [{"id": k, "requirement_ids": [f"FR-{k[1:]}"],
                        "what_to_build": (texts or {}).get(k, f"build {k}"), "depends_on": [],
                        "risk": "low", "estimated_production_lines": 100} for k in slice_ids],
            "replan_reasons": list(reasons)}))
        return self.digest()

    def digest(self) -> str:
        return hashlib.sha256((self.root / PLAN).read_bytes()).hexdigest()

    def record(self, *slices: tuple[str, str, str], standing: str = "accepted", rounds: int = 0,
               audited: str | None = None) -> None:
        """Write the record and the build contract. The plan as it is now stands `accepted`,
        `rejected` with DEFECTS, or `new`: not audited. `audited` is the plan of a last audit that
        has no verdict; without it a judged plan is the last one audited."""
        digest = self.digest()
        verdict = {"plan_digest": digest, "verdict": standing.upper(),
                   "defects": DEFECTS if standing == "rejected" else []}
        self.put(RECORD, as_json({
            "audited_plan_digest": audited or (None if standing == "new" else digest),
            "accepted_plan_digest": digest if standing == "accepted" else None,
            "accepted_replan_reasons": [], "verdicts": [] if standing == "new" else [verdict],
            "planning_rounds": rounds,
            "slices": [dict(zip(("slice_id", "state", "run_name"), entry)) for entry in slices]}))
        self.put(BUILD, as_json({"phases": [phase(entry[0]) for entry in slices]}))

    def update_record(self, **fields: object) -> None:
        self.put(RECORD, as_json({**self.load(RECORD), **fields}))

    def runs(self) -> dict[str, tuple[str, str]]:
        """Each slice of the record, in its order, with its state and run name."""
        return {entry["slice_id"]: (entry["state"], entry["run_name"])
                for entry in self.load(RECORD)["slices"]}

    def rounds(self) -> int:
        return self.load(RECORD)["planning_rounds"]

    def phases(self) -> list[dict]:
        return self.load(BUILD)["phases"]

    # --- the slices' cc-testing runs ---

    def cc_run(self, name: str, *rows: tuple[str, ...], partitions: tuple[str, ...] = ("all",),
               phase: str = "CONVERGING") -> ActiveRun:
        """Write the files of a cc-testing run anew. A ledger row is its kind and, for a verdict,
        its partition, verdict and tree."""
        run = ActiveRun(self.root, self.root / RUNS / name)
        self.put(f"{RUNS}/{name}/run.json", as_json({
            "run_id": name, "contract": CONTRACT, "phase": phase, "inventory": [],
            "audit_partitions": list(partitions), "question": None, "blocker": None}))
        run.ledger.unlink(missing_ok=True)
        for kind, *verdict in rows:
            append_ledger(run, kind, **dict(zip(("claim", "verdict", "state_key"), verdict)))
        return run

    def run_folders(self) -> list[str]:
        folder = self.root / RUNS
        return sorted(path.name for path in folder.iterdir()) if folder.is_dir() else []

    def accept_s1(self) -> str:
        """S1 is started and its run accepted for a tree with a new, a changed and a deleted file
        and a changed contract. Return that tree."""
        self.put("src/new.py", "NEW = 1\n")
        self.put("src/a.py", "A = 2\n")
        self.remove("src/old.py")
        self.append(CONTRACT, "Accepted note.\n")
        accepted = self.tree()
        self.record(S1_STARTED)
        self.cc_run("r1-S1-1", accepted_at(accepted), CLOSED, phase="COMPLETE")
        return accepted

    def finish_s1(self) -> None:
        """S1 is done and its work committed, which leaves the map old."""
        self.put("src/a.py", "A = 2\n")
        self.commit("S1")
        self.record(S1_DONE)

    def renew_map(self) -> None:
        """Put a map file of HEAD in place, uncommitted: the map is current."""
        self.put(MAP, as_json({"built_at_commit": self.head(), "nodes": [], "links": ["hand"]}))


def phase(slice_id: str, text: str | None = None) -> dict:
    """The build contract's phase of a slice as `Repo.plan` plans it."""
    number = slice_id[1:]
    return {"slice_id": slice_id,
            "requirements": [{"requirement_id": f"FR-{number}", "text": f"Rule {number}."}],
            "what_to_build": text or f"build {slice_id}"}


def accepted_at(tree: str, partition: str = "all") -> tuple[str, ...]:
    """The ledger row of an ACCEPTED verdict."""
    return ("verdict", partition, "ACCEPTED", tree)


def step(name: str, states: dict[str, str], slice_id: str = "", defects: object = ()) -> dict:
    """The whole answer for a step that is not `paused`."""
    return {"step": name, "slice": slice_id, "defects": list(defects), "pause_reason": "",
            "slice_states": states}


def build_project(root: Path) -> None:
    """The base project with a current map and an accepted plan S1, S2, pushed to `remote.git`
    beside it with an upstream branch, so that a `git push` would change that remote."""
    repo = Repo(root)
    root.mkdir()
    repo.git("init", "-q", "--bare", "--template=", "-b", "main", "../remote.git")
    repo.git("init", "-q", "--template=", "-b", "main")
    for name, value in (("user.name", "t"), ("user.email", "t@t"), ("core.autocrlf", "false")):
        repo.git("config", name, value)
    for path, text in {".gitignore": IGNORED, CONTRACT: RULES, **SOURCES}.items():
        repo.put(path, text)
    repo.commit("base")
    repo.renew_map()
    repo.commit("map")
    repo.git("remote", "add", "origin", "../remote.git")
    repo.git("push", "-q", "-u", "origin", "main")
    repo.plan("S1", "S2")
    repo.record()
