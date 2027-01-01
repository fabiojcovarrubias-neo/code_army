"""A stand-in for the graphify command, found on PATH as the real one is.

INTENT: Let a test see how often graphify ran and with what, and choose how it ends.
OWNS: The program itself; its installation in a folder of PATH; its orders and its log, both in the
    checkout's ignored `.code_commander/`, so no state is shared between two tests.
INPUTS: `order`: the exit code, whether `built_at_commit` stays, the text left as the result, and
    whether its output holds a byte that is no UTF-8.
OUTPUTS: `graphify-out/graph.json` with the links of the map it found there; one log line per run.
EXCLUDES: graphify's own analysis; removing the real command from PATH (conftest.py).
SOURCE_OF_TRUTH: slicing_step.md ST-23, ST-24; step-sequencer.json `integrations`, graphify.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import sysconfig
from pathlib import Path

from slicing_repo import Repo

LOG = ".code_commander/graphify-log.jsonl"
ORDER = ".code_commander/graphify-order.json"
MESSAGE = "graphify cannot read the sources"
PROGRAM = f'''
import json, subprocess, sys
from pathlib import Path

def load(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None

print("graphify writes to standard output")
print("graphify writes to standard error", file=sys.stderr)
order = load("{ORDER}") or {{}}
if order.get("odd_bytes"):
    for output in (sys.stdout, sys.stderr):
        output.flush()
        output.buffer.write(b"\\xfc")
        output.flush()
result = Path("graphify-out/graph.json")
given = load(result)
record = load(".code_commander/slicing/r1/slicing_record.json") or {{"slices": []}}
with open("{LOG}", "a", encoding="utf-8") as log:
    log.write(json.dumps({{"arguments": sys.argv[1:], "given": given,
                          "recorded": [entry["slice_id"] for entry in record["slices"]]}}) + "\\n")
head = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
given = given if isinstance(given, dict) else {{}}
built = given.get("built_at_commit") if order.get("keeps_commit") else head
result.parent.mkdir(exist_ok=True)
result.write_text(order.get("leaves", json.dumps(
    {{"built_at_commit": built, "nodes": ["mapped"], "links": given.get("links", [])}})),
    encoding="utf-8")
if order.get("removes"):
    result.unlink()
if order.get("exit"):
    print("{MESSAGE}", file=sys.stderr)
sys.exit(order.get("exit", 0))
'''


def install(folder: Path) -> None:
    """Make `graphify` a command of `folder`: on Windows the launcher setuptools ships, which runs
    `graphify-script.py` beside it, so that a call without a shell finds it too."""
    source = f"#!{sys.executable}\n{PROGRAM}"
    if os.name == "nt":
        launcher = Path(sysconfig.get_path("purelib")) / "setuptools" / "cli-64.exe"
        shutil.copyfile(launcher, folder / "graphify.exe")
        (folder / "graphify-script.py").write_text(source, encoding="utf-8")
    else:
        (folder / "graphify").write_text(source, encoding="utf-8")
        (folder / "graphify").chmod(0o755)


def order(repo: Repo, **options: object) -> None:
    """How graphify ends from now on in this checkout: `exit`, `keeps_commit`, `leaves` (the
    result's text), `removes` (no result) or `odd_bytes` (a byte that is no UTF-8 in both outputs);
    with no option, well."""
    repo.put(ORDER, json.dumps(options))


def runs(repo: Repo) -> list[dict]:
    """Each run in the checkout's root: its arguments, the map given and the recorded slices."""
    log = (repo.content(LOG) or b"").decode("utf-8")
    return [json.loads(line) for line in log.splitlines()]
