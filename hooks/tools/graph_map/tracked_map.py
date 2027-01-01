"""Write the tracked Graphify map from the map graphify built.

INTENT: Keep the tracked map (`.planning/graphs/graph.json`) under GitHub's 100 MiB file limit by
    writing graphify's built map (`graphify-out/graph.json`, indented by graphify) with every
    record of a top-level list (`nodes`, `links`, `hyperedges`) as one compact JSON line, so git
    diffs stay line-based.
OWNS: The tracked copy's layout and its two refusals.
INPUTS: The built map's path and the tracked map's path.
OUTPUTS: The tracked map, written whole or not at all; the number of bytes written.
INVARIANTS: The tracked map parses to exactly the built map's content, checked by re-reading the
    rendered text before anything is written. A rendering of `SIZE_LIMIT_BYTES` or more is
    refused before anything is written. The file is UTF-8 with LF line ends.
ASSUMES: The built map is graphify's node-link JSON object (graphify 0.9.44 `export.to_json`),
    with no NaN and no unpaired surrogate.
PRESERVES: Every key and value of the built map, and the order of keys and records.
EXCLUDES: Building or updating the map (graphify's `update`), GRAPH_REPORT.md, graph.html,
    manifest.json and the build cache, which are copied as they are; committing.
DEPENDS_ON: The standard library only.
SOURCE_OF_TRUTH: ruling of 2026-12-26 (one record per line; the same content
    after re-reading; refuse 95 MiB or more); GitHub's 100 MiB hard file limit.

Usage, after `graphify update .`, from the repository root:
    python -m tools.graph_map.tracked_map graphify-out/graph.json .planning/graphs/graph.json
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

# 5 MiB under GitHub's hard limit of 100 MiB per file: room for one more rebuild's growth.
SIZE_LIMIT_BYTES = 95 * 1024 * 1024


class TrackedMapError(RuntimeError):
    """The tracked map cannot be written: its content would differ, or it is too large."""


def _compact(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _render(graph: dict) -> str:
    """The map as text: one line per key, and one line per record of a list-valued key."""
    entries = []
    for key, value in graph.items():
        if isinstance(value, list) and value:
            records = ",\n".join(_compact(record) for record in value)
            entries.append(f"{_compact(key)}:[\n{records}\n]")
        else:
            entries.append(f"{_compact(key)}:{_compact(value)}")
    return "{\n" + ",\n".join(entries) + "\n}\n"


def _checked(graph: dict, text: str) -> bytes:
    """Return the text's bytes, or refuse it if it changes the content or reaches the limit.
    Content is compared in its compact form, so key order and `1` against `1.0` count too."""
    if _compact(json.loads(text)) != _compact(graph):
        raise TrackedMapError("the rendered map does not parse to the built map's content")
    rendered_bytes = text.encode("utf-8")
    if len(rendered_bytes) >= SIZE_LIMIT_BYTES:
        raise TrackedMapError(f"the tracked map would be {len(rendered_bytes):,} bytes, at or "
                              f"over the {SIZE_LIMIT_BYTES:,}-byte limit")
    return rendered_bytes


def write_tracked_map(built: Path, tracked: Path) -> int:
    """Write `built`'s content to `tracked` one record per line; return the bytes written."""
    graph = json.loads(built.read_text(encoding="utf-8"))
    rendered_bytes = _checked(graph, _render(graph))
    tracked.parent.mkdir(parents=True, exist_ok=True)
    partial = tracked.with_name(tracked.name + ".partial")
    try:
        partial.write_bytes(rendered_bytes)
        os.replace(partial, tracked)  # whole or not at all
    except BaseException:  # a failed write leaves no stray copy beside the tracked map
        partial.unlink(missing_ok=True)
        raise
    return len(rendered_bytes)


def main(argv: list[str]) -> int:
    """Write the tracked map from the command line; exit 1 on a refusal, 2 on bad usage."""
    if len(argv) != 2:
        print("usage: python -m tools.graph_map.tracked_map <built graph.json> "
              "<tracked graph.json>", file=sys.stderr)
        return 2
    try:
        written = write_tracked_map(Path(argv[0]), Path(argv[1]))
    except TrackedMapError as error:
        print(f"refused: {error}", file=sys.stderr)
        return 1
    print(f"wrote {argv[1]}: {written:,} bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
