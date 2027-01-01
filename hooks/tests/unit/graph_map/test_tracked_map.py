"""Tests of the tracked Graphify map's writer (`tools.graph_map.tracked_map`).

INTENT: Show that the tracked copy holds exactly the built map's content, one record per line,
    that a copy whose content would differ is refused, and that a copy of 95 MiB or more is
    refused before anything is written.
SOURCE_OF_TRUTH: ruling of 2026-12-26 (one record per line; same content
    after re-reading; refuse 95 MiB or more); GitHub's 100 MiB file limit.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from tools.graph_map import tracked_map
from tools.graph_map.tracked_map import TrackedMapError, write_tracked_map

SLICE = Path(__file__).resolve().parents[2] / "fixtures" / "graph_map" / "graph_slice.json"


@pytest.fixture
def built(tmp_path: Path) -> Path:
    """A built map as graphify writes it (indented)."""
    path = tmp_path / "graphify-out" / "graph.json"
    path.parent.mkdir()
    shutil.copyfile(SLICE, path)
    return path


def test_the_tracked_copy_holds_the_built_content_one_record_per_line(built: Path,
                                                                      tmp_path: Path) -> None:
    tracked = tmp_path / "graphs" / "graph.json"
    written = write_tracked_map(built, tracked)
    original = json.loads(built.read_text(encoding="utf-8"))
    text = tracked.read_bytes().decode("utf-8")
    assert json.loads(text) == original
    assert written == len(text.encode("utf-8"))
    assert b"\r\n" not in tracked.read_bytes()
    lines = text.splitlines()
    for key in ("nodes", "links"):
        for record in original[key]:
            compact = json.dumps(record, ensure_ascii=False, separators=(",", ":"))
            assert any(line.rstrip(",") == compact for line in lines), (key, record)
    assert len(text) < len(built.read_text(encoding="utf-8"))


def test_a_copy_whose_content_would_differ_is_refused_and_nothing_is_written(
        built: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    tracked = tmp_path / "graphs" / "graph.json"
    real = tracked_map._render
    monkeypatch.setattr(tracked_map, "_render", lambda graph: real(graph).replace('"cites"',
                                                                                  '"calls"', 1))
    with pytest.raises(TrackedMapError):
        write_tracked_map(built, tracked)
    assert not tracked.parent.exists() or not any(tracked.parent.iterdir())


def test_a_copy_of_95_mib_or_more_is_refused_and_nothing_is_written(
        built: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    tracked = tmp_path / "graphs" / "graph.json"
    size = len(tracked_map._render(json.loads(built.read_text(encoding="utf-8"))).encode("utf-8"))
    monkeypatch.setattr(tracked_map, "SIZE_LIMIT_BYTES", size)
    with pytest.raises(TrackedMapError):
        write_tracked_map(built, tracked)
    assert not tracked.parent.exists() or not any(tracked.parent.iterdir())
    monkeypatch.setattr(tracked_map, "SIZE_LIMIT_BYTES", size + 1)
    assert write_tracked_map(built, tracked) == size


def test_the_limit_is_95_mib() -> None:
    assert tracked_map.SIZE_LIMIT_BYTES == 95 * 1024 * 1024
