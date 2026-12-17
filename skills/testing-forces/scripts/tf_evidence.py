"""Evidence records: what one run of code measured, written once and read by every later reader.

INTENT: Make the runner the only thing that runs code, so every agent and every code-commander
    re-execution of a gate reads one recorded result instead of producing its own.
OWNS: The evidence folder of a run (`evidence/`); atomic JSON writes, so concurrent runs never
    leave a half-written state or record; a record's validity (its digests equal the digests of
    the files now); the run log `evidence/runs.jsonl`, one line per run or reuse with its reason;
    trimming a run's output for a record.
INPUTS: A run folder; a record and the digests it was taken on; the digests of the files now.
OUTPUTS: Record files and log lines; a valid record or None.
INVARIANTS: A record counts only while every digest it names equals the digest now; a write
    replaces the whole file or nothing; log lines from concurrent threads never interleave.
EXCLUDES: What a record holds and which digests key it (each pass's runner: tf_tests_phase.py,
    execute-testing-forces' ptm_evidence.py); running code; judging a result.
DEPENDS_ON: the standard library only.
SOURCE_OF_TRUTH: SPEC-parallel-by-default rev 2, "Implementation Decisions": "Evidence
    records", "One runner of code per pass"; user stories 4, 9, 29 and 37.
"""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

EVIDENCE = "evidence"
RUN_LOG = "runs.jsonl"
OUTPUT_TAIL = 4000  # characters of a run's output kept in its record
_LOG_LOCK = threading.Lock()


def write_json_atomic(path: Path, value: dict) -> None:
    """Write `value` to a sibling temporary file, then replace `path` with it in one step."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    temporary.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def evidence_path(run_folder: Path, *parts: str) -> Path:
    return run_folder.joinpath(EVIDENCE, *parts)


def valid_record(path: Path, digests: dict) -> dict | None:
    """The record at `path` when it was taken on exactly `digests`; None when absent or stale."""
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return record if isinstance(record, dict) and record.get("digests") == digests else None


def log_run(run_folder: Path, **entry: object) -> None:
    """Append one run or reuse to the run log, stamped with the wall-clock time."""
    line = json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), **entry}, ensure_ascii=False)
    path = evidence_path(run_folder, RUN_LOG)
    with _LOG_LOCK:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as log:
            log.write(line + "\n")


def trim(text: str) -> str:
    return text[-OUTPUT_TAIL:]
