"""INTENT: the command line: parse arguments, call one module, print one JSON object, set the exit code.

EXCLUDES: every rule; those live in the modules it calls.
SOURCE_OF_TRUTH: dsa_selection_contract CC-10 "Modules and interfaces", "Outcomes".
"""

import argparse
import json
import sys
from pathlib import Path

# B-8: the selector writes nothing, so the flag must precede the first local import below.
sys.dont_write_bytecode = True

import decision_record  # noqa: E402
import ontology_build  # noqa: E402
import selection  # noqa: E402
from snapshot_store import SnapshotLocation  # noqa: E402

TOOL_DIR = Path(__file__).resolve().parent
# The catalogue ships beside the tool, so the staleness check and `build` work wherever the skill is installed.
DEFAULT_CATALOGUE = TOOL_DIR / "catalogue" / "algorithms.json"
DEFAULT_SNAPSHOT_ROOT = TOOL_DIR / "snapshot"
EXIT_CODES = {
    "published": 0,
    "build_error": 1,
    "classes": 0,
    "patterns": 0,
    "record_ok": 0,
    "record_violations": 1,
    "hits": 0,
    "trace": 0,
    "knowledge_gap": 0,
    "not_selected": 0,
    "snapshot_error": 2,
    "request_error": 2,
    "rules_unavailable": 2,
}


def _run_build(arguments):
    return ontology_build.build(arguments.catalogue, arguments.snapshot_root).as_output()


def _run_classes(arguments):
    return selection.classes(SnapshotLocation(arguments.snapshot_root, arguments.snapshot), arguments.catalogue)


def _run_patterns(arguments):
    snapshot = SnapshotLocation(arguments.snapshot_root, arguments.snapshot)
    return selection.patterns(arguments.class_id, snapshot, arguments.catalogue)


def _run_check_record(arguments):
    return decision_record.check(arguments.record, arguments.snapshot_root, arguments.snapshot, arguments.catalogue)


def _run_find(arguments):
    snapshot = SnapshotLocation(arguments.snapshot_root, arguments.snapshot)
    return selection.find(arguments.text, snapshot, arguments.catalogue)


def _run_select(arguments):
    snapshot = SnapshotLocation(arguments.snapshot_root, arguments.snapshot)
    return selection.select(arguments.request, snapshot, arguments.catalogue)


def _parser():
    parser = argparse.ArgumentParser(prog="dsa.py")
    subcommands = parser.add_subparsers(dest="command", required=True)
    build = subcommands.add_parser("build", help="publish a snapshot from the catalogue")
    build.set_defaults(run=_run_build)
    classes = subcommands.add_parser("classes", help="list every problem class")
    classes.set_defaults(run=_run_classes)
    patterns = subcommands.add_parser("patterns", help="list one problem class's behavioural patterns")
    patterns.set_defaults(run=_run_patterns)
    patterns.add_argument("--class", dest="class_id", required=True)
    check_record = subcommands.add_parser("check-record", help="report a decision record's violations")
    check_record.set_defaults(run=_run_check_record)
    check_record.add_argument("--record", type=Path, required=True)
    find = subcommands.add_parser("find", help="look up behavioural patterns by word")
    find.set_defaults(run=_run_find)
    find.add_argument("--text", required=True)
    select = subcommands.add_parser("select", help="evaluate one request's chosen patterns into a trace")
    select.set_defaults(run=_run_select)
    select.add_argument("--request", type=Path, required=True)
    for command in (classes, patterns, check_record, find, select):
        command.add_argument("--snapshot", help="one snapshot folder; wins over the root's `current`")
    for command in (build, classes, patterns, check_record, find, select):
        command.add_argument("--catalogue", type=Path, default=DEFAULT_CATALOGUE)
        command.add_argument("--snapshot-root", type=Path, default=DEFAULT_SNAPSHOT_ROOT)
    return parser


def main():
    # A lone surrogate from a request's JSON cannot encode; escaped, it still prints as valid JSON (CC-10).
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    arguments = _parser().parse_args()
    result = arguments.run(arguments)
    print(json.dumps(result, ensure_ascii=False))
    return EXIT_CODES[result["outcome"]]


if __name__ == "__main__":
    sys.exit(main())
