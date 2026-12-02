"""CC-8 static check SC-5 (B-11): the create-contract rules the tool imports are unchanged by it.

The tool ships a pinned, unmodified copy of create-contract's `encyclopedia.py`, `complexity.py` and
`query_encyclopedia.py` in `create_contract_scripts/`. The file name makes this the last module pytest
collects, so in the owning suite this check sees the folder after the whole suite ran; the recorded
SHA-256 values below are the copied files' bytes, so the before is fixed, not read from the folder itself.
Run alone with `-k test_sc5_`, the test drives `build`, `find` and `select` itself, the commands that reach
the rules, and checks either side of them.
"""
import hashlib
from pathlib import Path

from conftest import REAL, run
from select_support import SSSP_NONNEG, _request_file, request_for

RULES = Path(__file__).resolve().parents[1] / "create_contract_scripts"
PINNED_SHA256 = {
    "complexity.py": "55ceddbc0530ffcb2a3ce4c53c7abed3bd3be5dae250db53e0ff0ec90978747f",
    "encyclopedia.py": "63e06a77855f4eb3ec41cee17d8eb0b598f0e00e273620c8ed152e732e2cfcdf",
    "query_encyclopedia.py": "0399d498a4f140ff3a5df4dabcffd5383c8b1201b5613fbf303bbb53100b9c9f",
}


def file_hashes():
    return {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in RULES.rglob("*") if path.is_file()}


def drive_the_tool(folder):
    root = folder / "snapshot"
    assert run("build", "--catalogue", REAL, "--snapshot-root", root)[0] == 0
    assert run("find", "--text", "shortest path", "--snapshot-root", root)[0] == 0
    request_file = _request_file(folder, request_for(problem=SSSP_NONNEG))
    code, out = run("select", "--request", request_file, "--snapshot-root", root)
    assert (code, out["outcome"]) == (0, "trace")


def test_sc5_the_rules_equal_the_pinned_copy_before_and_after_the_tool_runs(tmp_path):
    before = file_hashes()
    drive_the_tool(tmp_path)
    assert (before, file_hashes()) == (PINNED_SHA256, PINNED_SHA256)


def test_sc5_no_pycache_folder_beside_the_rules_after_the_tool_runs(tmp_path):
    drive_the_tool(tmp_path)
    assert list(RULES.rglob("__pycache__")) == []
