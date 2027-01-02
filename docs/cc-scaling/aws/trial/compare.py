"""Compares a trial's mutants with the recorded run, mutant by mutant: `compare.py <recorded mutants.json> <new one>...`.

Gremlins puts the file's absolute path into a mutant's id, so mutants are matched by file, operator, description and
their order on the line. Exit code 0 only when every table holds the same mutants with the same class and the same tests
that killed each one: any difference counts until it is explained (the coordinator, 25 December 2026)."""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path


def table(path: str) -> dict[tuple, dict]:
    seen, found = Counter(), {}
    rows = json.loads(Path(path).read_text(encoding="utf-8"))["mutants"]
    for row in sorted(rows, key=lambda r: (r["file"], r["line"], int(r["id"].rpartition("g")[2]))):
        place = (row["file"], row["line"], row["operator"], row["description"])
        seen[place] += 1
        found[(*place, seen[place])] = row
    return found


def verdict(row: dict | None) -> str:
    return "absent" if row is None else f"{row['class']} by {sorted(row['killed_by'])}"


def main(recorded: str, *others: str) -> int:
    old, different = table(recorded), 0
    print("recorded:", dict(Counter(row["class"] for row in old.values())))
    for path in others:
        new = table(path)
        print(path, dict(Counter(row["class"] for row in new.values())))
        for place in sorted(old.keys() | new.keys()):
            was, now = verdict(old.get(place)), verdict(new.get(place))
            if was != now:
                different += 1
                print("  DIFFERENT", place, was, "->", now)
    return 1 if different or not old or not others else 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
