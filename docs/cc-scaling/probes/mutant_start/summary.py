"""Summarise replay.jsonl: seconds per part and case, and whether every case judged every mutant alike.

INTENT: turn the raw repetitions into the table the coordinator asked for. EXCLUDES: running anything.
INPUTS: WORK/replay.jsonl (mutant_start.py) and the recorded run's kill logs, both only read.
SOURCE_OF_TRUTH: none: throwaway measurement asked for by the coordinator on 2026-12-26, 13:27 UTC.
"""
import json
from pathlib import Path
from statistics import quantiles

from pytest_gremlins.parallel.exit_codes import GREMLIN_COLLECTION_FAILED_EXIT_CODE

from mutant_start import RUN, WORK

PARTS = ("python started", "pytest loaded", "plugins loaded", "tests collected", "tests run")


def outcome(row):
    """What must be equal: exit code, tests selected in order, tests failed with their phase."""
    result = row["result"] or {}
    return row["exit"], result.get("selected"), result.get("failed")


def judged_as_recorded(status, exit_code):
    """Gremlins counts exit 0 as survived, and 1 or a suite that no longer loads as zapped."""
    return exit_code in {"survived": (0,), "zapped": (1, GREMLIN_COLLECTION_FAILED_EXIT_CODE)}.get(status, ())


def spread(values):
    low, middle, high = quantiles(values, n=4) if len(values) > 1 else values * 3
    return f"{middle:6.2f} ({low:.2f}-{high:.2f})"


rows = [json.loads(line) for line in Path(WORK, "replay.jsonl").read_text(encoding="utf-8").splitlines()]
for case in dict.fromkeys(row["case"] for row in rows):
    mine = [row for row in rows if row["case"] == case and row["marks"]]
    print(f"\n{case}: {len(mine)} of {sum(row['case'] == case for row in rows)} with marks")
    print("  elapsed        ", spread([r["ended"] - r["started"] for r in mine]))
    print("  processor      ", spread([r["processor_seconds"] for r in mine]))
    before = "started"
    for part in PARTS:
        begun = [r["started"] if before == "started" else r["marks"][before][0] for r in mine]
        print(f"  {part:15}", spread([r["marks"][part][0] - b for r, b in zip(mine, begun, strict=True)]))
        before = part
    print("  ended          ", spread([r["ended"] - r["marks"]["tests run"][0] for r in mine]))
    print("  load           ", spread([r["load"] for r in mine]))

by_mutant = {}
for row in rows:
    by_mutant.setdefault(row["mutant"], {})[row["case"]] = outcome(row)
complete = {m: c for m, c in by_mutant.items() if len(c) == 3}
missing = {row["mutant"] for row in rows if row["result"] is None}
unequal = [m for m, c in complete.items() if m in missing or len({json.dumps(o) for o in c.values()}) > 1]
print(f"\nmutants run in all three cases: {len(complete)}; unequal between cases: {unequal}")
stored = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in (RUN / "gremlins/killlog/serial-in").glob("*.json")}
recorded = json.loads((RUN / "gremlins/session-2.json").read_text(encoding="utf-8"))["results"]
status = {r["gremlin_id"]: r["status"] for r in recorded}
unlike = [m for m, c in complete.items()
          if m not in stored or not judged_as_recorded(status[m], c["normal"][0]) or list(c["normal"][1:]) != [stored[m]["selected"], stored[m]["failed"]]]
print("normal case unlike the recorded run:", unlike)
