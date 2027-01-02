"""The trial's work on the VM: the project's exact tools, then one recorded run's tests and mutants, each step timed.

INTENT: Show on real work how long a pass takes on N processors, what processor time it uses, and that its verdicts
    are those recorded on the computer.
OWNS: The order of the steps, `steps.jsonl` (per step: exit code, seconds, processor seconds, both also of the time
    in the kernel).
INPUTS: The unpacked package: `versions.txt`, `skills/`, `project/` with `contract.json`; the folder it lies in.
OUTPUTS: `results/`, and the run folder `project/.proving_tests/trial`; exit code 0 only when the mutants were run and classified.
INVARIANTS: A finished step's line and output are on disk before the next step starts, so a cut-off keeps them. The
    run stops at the first phase that needs an agent. Processor time is the whole service's, children included.
EXCLUDES: Saving both folders to the bucket, limits and switching off (trial.sh, the VM's own timer); judging the results
    (compare.py, on the computer).
SOURCE_OF_TRUTH: the owner, 2026-12-26 (limits per run); the coordinator's order of the same day (one trial, processor time).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

ON_ITS_OWN = ("BASELINE", "MUTATION")  # the phases `advance` works through without an agent
MOST_ADVANCES = 8
CGROUP = Path("/sys/fs/cgroup")


def processor_seconds() -> dict[str, float]:
    """What this service has used since it started, from the kernel's own count."""
    own = Path("/proc/self/cgroup").read_text(encoding="utf-8").strip().rpartition(":")[2]
    lines = (CGROUP / own.lstrip("/") / "cpu.stat").read_text(encoding="utf-8").splitlines()
    used = dict(line.split() for line in lines)
    return {"cpu": int(used["usage_usec"]) / 1e6, "cpu_kernel": int(used["system_usec"]) / 1e6}


class Steps:
    def __init__(self, results: Path) -> None:
        self.results, self.count = results, 0

    def run(self, name: str, command: list[str], cwd: Path) -> int:
        self.count += 1
        before, began = processor_seconds(), time.monotonic()
        with (self.results / f"{self.count:02d}-{name}.txt").open("w", encoding="utf-8") as output:
            code = subprocess.run(command, cwd=cwd, stdout=output, stderr=subprocess.STDOUT, check=False).returncode
        used = {key: round(value - before[key], 2) for key, value in processor_seconds().items()}
        line = {"step": name, "code": code, "seconds": round(time.monotonic() - began, 2), **used,
                "processors": os.cpu_count()}
        with (self.results / "steps.jsonl").open("a", encoding="utf-8") as log:
            log.write(json.dumps(line) + "\n")
        print(json.dumps(line), flush=True)
        return code


def phase(run: Path) -> str:
    return json.loads((run / "state.json").read_text(encoding="utf-8"))["phase"]


def work(home: Path, steps: Steps) -> int:
    python = home / "tools" / "bin" / "python"
    project, run = home / "project", home / "project" / ".proving_tests" / "trial"
    pass_2 = [sys.executable, "-I", str(home / "skills" / "execute-testing-forces" / "scripts" / "ptm_run.py")]
    for name, command in (
            ("environment", [sys.executable, "-m", "venv", str(home / "tools")]),
            ("tools", [str(python), "-m", "pip", "install", "--no-deps", "--only-binary=:all:", "--no-cache-dir",
                       "--requirement", str(home / "versions.txt")]),
            ("init", [*pass_2, "init", "trial", "--contract", str(project / "contract.json"), "--python", str(python)])):
        if code := steps.run(name, command, project):
            return code
    for _ in range(MOST_ADVANCES):
        if (now := phase(run)) not in ON_ITS_OWN:
            break
        steps.run(f"advance-{now.lower()}", [*pass_2, "--run", str(run), "advance"], project)
    print("phase reached:", phase(run), flush=True)
    return 0 if (run / "mutants.json").is_file() and phase(run) not in ON_ITS_OWN else 1


def main(home: Path) -> int:
    os.environ["CLAUDE_PROJECT_DIR"] = str(home / "project")
    return work(home, Steps(home / "results"))


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
