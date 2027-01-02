"""Turn the records of cc-slicing and cc-testing runs into traces that show what goes wrong.

Usage:
    python -I traces/cc_trace.py PROJECT [PROJECT ...] [--watch SECONDS] [--out DIR]

INTENT: Show at once when a run stalls, stops itself, waits for a person, goes round in rework,
    gets no usable audit verdict, or when slicing does not advance. A warning is a span with
    status ERROR and a short message; nothing else is a warning.
OWNS: The spans of a run and the rules that mark one as a warning; `<project>/.code_commander/
    traces/<run>.json`, or `<DIR>/<run>.json` with --out.
INPUTS: The project folders. In each: `.code_commander/runs/*/` (`ledger.tsv`, `run.json`, the
    time of `last_event`), `.code_commander/current`, `.code_commander/slicing/*/`
    (`slicing_record.json`, `slice_plan.json`) and the `state.json` of the testing skills' runs.
OUTPUTS: One JSON file per trace, in the body format of Phoenix's
    `POST /v1/projects/{project}/spans`; the span tree on stdout. With --watch, after the first
    look only warnings that are new, each with the terminal bell.
INVARIANTS: Copies no free text: only numbers, times, and names and fixed words that pass `_word`;
    `evidence` and `question` cells are used as numbers or to join rows, never copied. Reads a file
    its writer replaces only when it changed and has been still for SETTLED_SECONDS, because on
    Windows an open reader makes that replace fail. Nothing in a run imports or waits for this.
ASSUMES: The ledger is only ever appended to, so the order of a run's spans, and with it their
    ids, stays the same from one look to the next.
EXCLUDES: Judging the work; tokens, cost and tool errors (Claude Code's own telemetry has them);
    sending anything anywhere.
DEPENDS_ON: The standard library only.
SOURCE_OF_TRUTH: The row kinds and files that `hooks/tools/code_commander` writes (`run_state`,
    `claude_hook`, `slicing_record`); Phoenix's `Span` model (server `routers/v1/spans.py`).
"""

from __future__ import annotations

import argparse
import calendar
import hashlib
import json
import os
import re
import sys
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SETTLED_SECONDS = 5
SHORTEST_WATCH_SECONDS = 30
TOUCHING_SECONDS = 60  # rows further apart than this had work between them
IDLE_SECONDS = 15 * 60  # the gap from which the hook itself writes an `idle` row
LONG_SILENCE_SECONDS = 30 * 60
MANY_TEST_ROUNDS = 5
MANY_PLANNING_ROUNDS = 4
GATE_STOPS = ("block", "no-progress")
RUN_STOPS = ("no-progress", "hook-anomaly", "budget-stop", "round-8", "skill-blocked",
             "final-failed")
RUN_ENDS = ("closed", "stop", "released")
WAITING_PHASES = ("HUMAN_DECISION", "BLOCKED")
VERDICTS = ("ACCEPTED", "REJECTED", "INCONCLUSIVE")
_WORD = re.compile(r"[A-Za-z0-9._-]{1,80}")

Row = dict[str, str]


@dataclass
class Span:
    """One span; a `warning` gives it status ERROR."""

    name: str
    kind: str
    start: float
    end: float
    attributes: dict[str, Any] = field(default_factory=dict)
    warning: str = ""
    status: str = "UNSET"
    children: list[Span] = field(default_factory=list)

    @property
    def minutes(self) -> int:
        return int(self.end - self.start) // 60


class ReplacedFiles:
    """Reads the files their writers replace, without getting in a writer's way."""

    def __init__(self) -> None:
        self._seen: dict[Path, tuple[float, str | None]] = {}
        self.damaged: list[Path] = []

    def text(self, path: Path) -> str:
        """Return the file's text, its last settled text while it is changing, or ''."""
        try:
            changed = path.stat().st_mtime
        except OSError:
            return ""
        last, text = self._seen.get(path, (None, ""))
        if changed != last and time.time() - changed >= SETTLED_SECONDS:
            try:
                text = path.read_bytes().decode("utf-8")
            except (OSError, UnicodeDecodeError):
                text = None
            self._seen[path] = (changed, text)
        if text is None:
            self.damaged.append(path)
        return text or ""

    def mapping(self, path: Path) -> dict[str, Any]:
        """Return the JSON object in the file; {} when it is absent, changing or damaged."""
        text = self.text(path)
        if not text:
            return {}
        try:
            content = json.loads(text)
        except ValueError:
            content = None
        if isinstance(content, dict):
            return content
        self.damaged.append(path)
        return {}


def _word(value: object) -> str:
    """Return a name or fixed word as it is, and anything that could be free text as 'other'."""
    return value if isinstance(value, str) and _WORD.fullmatch(value) else "other"


def _number(value: object) -> float:
    return float(value) if isinstance(value, (int, float)) else 0.0


def _list(value: object) -> list[dict[str, Any]]:
    return [one for one in value if isinstance(one, dict)] if isinstance(value, list) else []


def _modified(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


def ledger_rows(path: Path) -> list[Row]:
    """Return the complete rows that have a time, with it in seconds under `at`."""
    try:
        lines = path.read_bytes().decode("utf-8", errors="replace").split("\n")[:-1]
    except OSError:
        return []
    rows = []
    for line in lines[1:]:
        row = dict(zip(lines[0].rstrip("\r").split("\t"), line.rstrip("\r").split("\t")))
        try:
            row["at"] = str(calendar.timegm(time.strptime(row["ts"], "%Y-%m-%dT%H:%M:%SZ")))
        except (KeyError, ValueError):
            continue
        rows.append(row)
    return rows


def _at(row: Row) -> float:
    return float(row["at"])


def _of_kind(rows: list[Row], *kinds: str) -> list[Row]:
    return [row for row in rows if row.get("kind") in kinds]


def silences(rows: list[Row]) -> Iterator[Span]:
    """Yield the gaps in the run's activity; `idle` rows that touch are one silence."""
    before, silence, after_stop = {"kind": "start", "at": "0"}, None, False
    for row in [*rows, {"kind": "now"}]:
        kind, seconds = row.get("kind", ""), row.get("evidence", "")
        idle = kind == "idle" and seconds.isdigit()
        if idle and silence and _at(row) - int(seconds) - silence.end <= TOUCHING_SECONDS:
            silence.end = max(silence.end, _at(row))
            continue
        if silence:
            silence.attributes["cc.ended_by"] = _word(kind)
            if after_stop or silence.end - silence.start >= LONG_SILENCE_SECONDS:
                silence.warning = f"nothing moved after {silence.attributes['cc.after']}"
            yield silence
        silence = None
        if idle:
            silence = Span("silence", "CHAIN", _at(row) - int(seconds), _at(row),
                           {"cc.after": _word(before.get("kind"))})
            after_stop = (before.get("kind") in GATE_STOPS
                          and silence.start - _at(before) <= TOUCHING_SECONDS)
        before = row


def run_stops(rows: list[Row]) -> Iterator[Span]:
    """Yield the points where the run stopped itself."""
    for row in _of_kind(rows, *RUN_STOPS):
        yield Span(f"stop: {row['kind']}", "CHAIN", _at(row), _at(row),
                   warning=f"the run stopped itself: {row['kind']}")


def audits(rows: list[Row], over: bool) -> Iterator[Span]:
    """Yield the completion audits: launched ones with their verdict, then foreground ones."""
    launches, verdicts = _of_kind(rows, "audit-launch"), _of_kind(rows, "verdict")
    for position, launch in enumerate(launches):
        agent, partition = launch.get("evidence", ""), launch.get("claim", "")
        answer = next((row for row in verdicts if agent and agent in row.get("evidence", "")), None)
        if answer:
            verdicts.remove(answer)
            yield _audit(partition, _at(launch), _at(answer), answer.get("verdict", ""))
            continue
        later = [row for row in launches[position + 1:] if row.get("claim") == partition]
        end = _at(later[0]) if later else _at(rows[-1])
        yield _audit(partition, _at(launch), end, "LOST" if later or over else "running")
    for row in verdicts:
        yield _audit(row.get("claim", ""), _at(row), _at(row), row.get("verdict", ""))


def _audit(partition: str, start: float, end: float, verdict: str) -> Span:
    known = verdict if verdict in (*VERDICTS, "LOST", "running") else "other"
    return Span("completion-audit", "EVALUATOR", start, end,
                {"cc.partition": _word(partition), "cc.verdict": known},
                "" if known in ("ACCEPTED", "running") else f"audit verdict: {known}",
                "OK" if known == "ACCEPTED" else "UNSET")


def test_writing(root: Path, files: ReplacedFiles, start: float, end: float) -> list[Span]:
    """Return the deploy-testing-forces runs that began while this run was open."""
    spans = []
    for path in root.glob(".lean_tests/*/state.json"):
        state = files.mapping(path)
        began = _number(state.get("started"))
        if start <= began <= end:
            spans.append(Span(_word(path.parent.name), "TOOL", began,
                              _number(state.get("ended")) or end,
                              {"cc.phase": _word(state.get("phase")),
                               "cc.round": int(_number(state.get("round")))}))
    return _until_next(sorted(spans, key=lambda span: span.start), end)


def proofs(root: Path, files: ReplacedFiles, rows: list[Row], end: float) -> list[Span]:
    """Return the execute-testing-forces runs the ledger names."""
    spans: dict[str, Span] = {}
    for row in _of_kind(rows, "skill-run", "report-digest"):
        name = Path(row.get("claim", "")).name
        if row["kind"] == "report-digest":
            if name in spans:
                spans[name].end = _at(row)
        elif name not in spans:
            state = files.mapping(root / ".proving_tests" / name / "state.json")
            failures = state.get("failures")
            refused = sum(map(_number, failures.values())) if isinstance(failures, dict) else 0
            spans[name] = Span(_word(name), "TOOL", _at(row), end,
                               {"cc.phase": _word(state.get("phase")),
                                "cc.refused": int(refused)})
    return _until_next(list(spans.values()), end)


def _until_next(runs: list[Span], end: float) -> list[Span]:
    """Return the runs of one skill; one without an end of its own lasts until the next starts."""
    for run, later in zip(runs, runs[1:]):
        if run.end == end:
            run.end = later.start
    return runs


def rework(skill: str, runs: list[Span], over: bool) -> Iterator[Span]:
    """Yield one span over a testing skill's runs; it warns of unfinished and repeated work."""
    if not runs:
        return
    superseded = runs if over else runs[:-1]
    unfinished = [run for run in runs if run.attributes["cc.phase"] not in ("DONE", "other")
                  and (run in superseded or run.attributes["cc.phase"] == "BLOCKED")]
    rounds = max(run.attributes.get("cc.round", 0) for run in runs)
    found = [f"runs not finished: {len(unfinished)}"] if unfinished else []
    if rounds >= MANY_TEST_ROUNDS:
        found.append("many rounds")
    yield Span(skill, "CHAIN", runs[0].start, max(run.end for run in runs),
               {"cc.runs": len(runs), "cc.most_rounds": rounds}, ", ".join(found), children=runs)


def testing_run(root: Path, folder: Path, files: ReplacedFiles, now: float) -> Span:
    """Return the trace of one cc-testing run."""
    name = f"cc-testing {_word(folder.name)}"
    rows = ledger_rows(folder / "ledger.tsv")
    if not rows:
        made = _modified(folder)
        missing = now - made >= IDLE_SECONDS
        return Span(name, "CHAIN", made, made,
                    warning="no ledger: the hooks are not recording" if missing else "")
    over = bool(_of_kind(rows, *RUN_ENDS))
    live = not over and files.text(root / ".code_commander" / "current").strip() == folder.name
    waiting = live and files.mapping(folder / "run.json").get("phase") in WAITING_PHASES
    quiet = now - (_modified(folder / "last_event") or _at(rows[-1]))
    activity = rows
    if live and not waiting and quiet > IDLE_SECONDS:  # the silence the hook has yet to record
        activity = [*rows, {"kind": "idle", "at": str(now), "evidence": str(int(quiet))}]
    start, end = _at(rows[0]), now if live else _at(rows[-1])
    span = Span(name, "CHAIN", start, end, {"cc.running": live},
                status="OK" if _of_kind(rows, "closed") else "UNSET")
    span.children = [
        *rework("deploy-testing-forces", test_writing(root, files, start, end), over),
        *rework("execute-testing-forces", proofs(root, files, rows, end), over),
        *audits(rows, over), *silences(activity), *run_stops(rows)]
    if waiting:
        asked = _modified(folder / "run.json")
        span.children.append(Span("stop: needs human", "CHAIN", asked, now,
                                  warning="the run waits for a person"))
    span.children.sort(key=lambda child: child.start)
    return span


def slicing_run(root: Path, folder: Path, files: ReplacedFiles, now: float
                ) -> tuple[Span, set[str]]:
    """Return the trace of one cc-slicing run and the names of the cc-testing runs in it."""
    record = files.mapping(folder / "slicing_record.json")
    planned = _list(files.mapping(folder / "slice_plan.json").get("slices"))
    slices = _list(record.get("slices"))
    written = max(map(_modified, (folder, folder / "slicing_record.json",
                                  folder / "slice_plan.json")))
    span = Span(f"cc-slicing {_word(folder.name)}", "CHAIN", written, written)
    span.children, accepted = _planning(record, written)
    owned, moved = set(), written
    for run in sorted((root / ".code_commander" / "runs").glob(f"{folder.name}-S*")):
        name = re.fullmatch(r"-(S[1-9][0-9]*)-[1-9][0-9]*", run.name[len(folder.name):])
        if name:  # an earlier run of a slice stays here after the record names a newer one
            owned.add(run.name)
            moved = max(moved, _modified(run / "last_event"))
            built = testing_run(root, run, files, now)
            built.name = f"slice {name[1]}: {built.name}"
            span.children.append(built)
    done = sum(one.get("state") == "done" for one in slices)
    finished = accepted and done == len(slices) and done >= len(planned)
    span.attributes = {"cc.slices_done": done, "cc.slices_started": len(slices),
                       "cc.slices_planned": len(planned)}
    span.status = "OK" if finished else "UNSET"
    if not finished and now - moved >= LONG_SILENCE_SECONDS:
        span.children.append(Span("slicing stalled", "CHAIN", moved, now,
                                  warning="slicing is not finished and nothing moves"))
    span.start = min([written, *(child.start for child in span.children)])
    span.end = max([written, *(child.end for child in span.children)])
    return span, owned


def _planning(record: dict[str, Any], written: float) -> tuple[list[Span], bool]:
    """Return the plan audits under one span, and whether the last audited plan was accepted.

    The record holds no times, so these spans sit at the time it was last written.
    """
    rounds, children = int(_number(record.get("planning_rounds"))), []
    for number, one in enumerate(_list(record.get("verdicts")), 1):
        verdict = one["verdict"] if one.get("verdict") in VERDICTS else "other"
        defects = len(_list(one.get("defects")))
        children.append(Span(f"plan-audit {number}", "EVALUATOR", written, written,
                             {"cc.verdict": verdict, "cc.defects": defects},
                             "" if verdict == "ACCEPTED" else f"plan verdict: {verdict}",
                             "OK" if verdict == "ACCEPTED" else "UNSET"))
    many = "many planning rounds" if rounds >= MANY_PLANNING_ROUNDS else ""
    accepted = bool(children) and children[-1].status == "OK"
    planning = Span("planning", "CHAIN", written, written,
                    {"cc.planning_rounds": rounds, "cc.time": "unknown"}, many, children=children)
    return ([planning] if children or rounds else []), accepted


def project_traces(root: Path, files: ReplacedFiles, now: float) -> Iterator[tuple[Path, Span]]:
    """Yield each run folder of a project that is a trace of its own, with its root span."""
    owned: set[str] = set()
    for folder in sorted((root / ".code_commander" / "slicing").glob("*/")):
        files.damaged.clear()
        span, names = slicing_run(root, folder, files, now)
        owned |= names
        yield folder, _with_damaged(span, files)
    for folder in sorted((root / ".code_commander" / "runs").glob("*/")):
        if folder.name not in owned:
            files.damaged.clear()
            yield folder, _with_damaged(testing_run(root, folder, files, now), files)


def _with_damaged(span: Span, files: ReplacedFiles) -> Span:
    for path in dict.fromkeys(files.damaged):
        span.children.append(Span(f"unreadable: {path.name}", "CHAIN", span.start, span.start,
                                  warning=f"damaged record in {_word(path.parent.name)}"))
    return span


def identified(span: Span, trace_id: str, session: str, parent: str | None = None, place: str = ""
               ) -> Iterator[tuple[int, Span, dict[str, Any]]]:
    """Yield depth, span and its Phoenix form for a span and all below it."""
    path = f"{place}/{span.name}"
    span_id = hashlib.sha256(f"{trace_id}{path}".encode()).hexdigest()[:16]
    yield path.count("/") - 1, span, {
        "name": span.name, "context": {"trace_id": trace_id, "span_id": span_id},
        "span_kind": span.kind, "parent_id": parent,
        "start_time": _utc(span.start), "end_time": _utc(max(span.start, span.end)),
        "status_code": "ERROR" if span.warning else span.status, "status_message": span.warning,
        "attributes": {"session.id": session, **span.attributes}}
    seen: dict[str, int] = {}
    for child in span.children:
        seen[child.name] = seen.get(child.name, 0) + 1
        yield from identified(child, trace_id, session, span_id, f"{path}#{seen[child.name]}")


def _utc(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat()


def _save(spans: list[dict[str, Any]], target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    staged = target.with_suffix(".tmp")
    staged.write_text(json.dumps({"data": spans}, indent=1), encoding="utf-8")
    try:
        os.replace(staged, target)
    except OSError:  # a viewer has the old trace open; the next look replaces it
        print(f"{target.name} is open elsewhere and was not updated", file=sys.stderr)


def _line(depth: int, span: Span) -> str:
    facts = " ".join(f"{key[3:]}={value}" for key, value in span.attributes.items())
    warning = f"  <- {span.warning}" if span.warning else ""
    return (f"{time.strftime('%m-%d %H:%M', time.localtime(span.start))} {span.minutes:5d} min "
            f"{'!!' if span.warning else '  '} {'  ' * depth}{span.name}  {facts}{warning}")


def look(projects: list[Path], out: Path | None, files: ReplacedFiles
         ) -> tuple[list[str], dict[tuple[str, str], str]]:
    """Trace every run once; return the lines of the trees and the line of each warning."""
    lines: list[str] = []
    warnings: dict[tuple[str, str], str] = {}
    for root in projects:
        for folder, top in project_traces(root, files, time.time()):
            trace_id = hashlib.sha256(str(folder.resolve()).encode()).hexdigest()[:32]
            spans = []
            for depth, span, form in identified(top, trace_id, _word(folder.name)):
                spans.append(form)
                lines.append(_line(depth, span))
                if span.warning:
                    key = (form["context"]["span_id"], span.warning)
                    warnings[key] = f"{_word(folder.name)}: {_line(0, span)}"
            _save(spans, (out or root / ".code_commander" / "traces") / f"{folder.name}.json")
    return lines, warnings


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Trace cc-slicing and cc-testing runs.")
    parser.add_argument("projects", nargs="+", type=Path, metavar="PROJECT")
    parser.add_argument("--watch", type=int, metavar="SECONDS",
                        help=f"look again every SECONDS (at least {SHORTEST_WATCH_SECONDS})")
    parser.add_argument("--out", type=Path, metavar="DIR", help="write the traces here instead")
    options = parser.parse_args(argv)
    for project in options.projects:
        if not project.is_dir():
            parser.error(f"no such folder: {project}")
    files = ReplacedFiles()
    lines, warned = look(options.projects, options.out, files)
    print("\n".join([*lines, f"{len(warned)} warnings"]), flush=True)
    while options.watch:
        time.sleep(max(options.watch, SHORTEST_WATCH_SECONDS))
        _, found = look(options.projects, options.out, files)
        for key in found.keys() - warned.keys():
            print(f"\a{found[key]}", flush=True)
        warned = found
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv[1:]))
    except KeyboardInterrupt:
        raise SystemExit(0) from None
