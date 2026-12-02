"""CC-8 row T-31 (B-12, TRD-1): the pre-defined intents run through `classes`, `patterns` and `select`, and `find`
stays a working lookup beside them (seams S-2, S-3, S-4).

`intents.json` sits here because CC-10's file map places it under `tests/`. Its expected results come
from the contract and the raw catalogue, never from tool output, and B-12 passes only when all match.

"No LLM and no create-contract process" is observed, not assumed: each command runs `dsa.py` under a
Python audit hook that ends the process with EXIT_FORBIDDEN on any socket or process-start event.
Importing the skill's rule functions is allowed, as CC-10 defines "no create-contract" as not running it.
"""
import json
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import TOOL
from select_support import conditions_of, failed, ids, row_of

INTENTS = json.loads((Path(__file__).parent / "intents.json").read_text(encoding="utf-8"))["intents"]
REQUIRED_KINDS = {"kept", "rejected", "unresolved", "gap", "malformed", "framework"}
EXIT_FORBIDDEN = 97
AUDITED = """
import os, runpy, sys
FORBIDDEN = ("socket.connect", "socket.getaddrinfo", "socket.sendto", "socket.bind", "subprocess.Popen",
             "os.system", "os.exec", "os.spawn", "os.posix_spawn", "os.startfile", "urllib.Request")
def guard(event, arguments):
    if event in FORBIDDEN:
        sys.stderr.write("FORBIDDEN " + event)
        sys.stderr.flush()
        os._exit(%d)
sys.addaudithook(guard)
tool = sys.argv[1]
sys.argv = sys.argv[1:]
sys.path.insert(0, os.path.dirname(tool))
runpy.run_path(tool, run_name="__main__")
""" % EXIT_FORBIDDEN


def drive(*arguments):
    """Run one `dsa.py` subcommand under the audit hook; return (exit code, parsed stdout)."""
    done = subprocess.run([sys.executable, "-c", AUDITED, str(TOOL), *map(str, arguments)],
                          capture_output=True, text=True, encoding="utf-8")
    assert done.returncode != EXIT_FORBIDDEN, done.stderr
    assert done.stdout.strip(), f"no JSON, exit {done.returncode}: {done.stderr}"
    return done.returncode, json.loads(done.stdout)


def condition_terms(row, outcome):
    return {condition["term"] for condition in conditions_of(row, outcome)}


def assert_lists_reach_the_pattern(intent, root, real_catalogue):
    """B-4: the intent's pattern is reachable from the closed lists, by the class the catalogue records."""
    if "chosen_pattern" not in intent:
        return
    problem = intent["chosen_pattern"].split(":")[0]
    problem_class = real_catalogue["vocab"]["problems"][problem]["class"]
    _, listed_classes = drive("classes", "--snapshot-root", root)
    assert problem_class in [row["id"] for row in listed_classes["classes"]]
    _, listed_patterns = drive("patterns", "--class", problem_class, "--snapshot-root", root)
    assert intent["chosen_pattern"] in [row["id"] for row in listed_patterns["patterns"]]


def assert_find_matches(intent, root):
    code, out = drive("find", "--text", intent["find_text"], "--snapshot-root", root)
    assert code == 0, out
    assert out["outcome"] == intent["find_outcome"], out["outcome"]
    if "chosen_pattern" in intent:
        assert intent["chosen_pattern"] in [hit["id"] for hit in out["hits"]]
    else:
        assert not out.get("hits")


def assert_select_matches(intent, root, folder):
    request_file = folder / "request.json"
    request_file.write_text(json.dumps(intent["request"]), encoding="utf-8")
    code, out = drive("select", "--request", request_file, "--snapshot-root", root)
    expected = intent["expected"]
    assert (code, out["outcome"]) == (expected["exit"], expected["outcome"]), out
    if "condition" in expected:
        assert out["condition"] == expected["condition"]
    if expected.get("no_candidates"):
        assert not out.get("eligible")
    for concept in expected.get("candidates", []):
        assert concept in ids(out["eligible"])
    for concept in expected.get("not_candidates", []):
        assert concept not in ids(out["eligible"])
    for concept, constraints in expected.get("rejected", {}).items():
        assert set(constraints) <= failed(row_of(out["ineligible_nearest"], concept))
    for concept, constraints in expected.get("not_rejected_for", {}).items():
        assert not set(constraints) & failed(row_of(out["ineligible_nearest"], concept))
    for concept, terms in expected.get("satisfied", {}).items():
        assert set(terms) <= condition_terms(row_of(out["eligible"], concept), "satisfied")
    for concept, terms in expected.get("unresolved", {}).items():
        assert set(terms) <= condition_terms(row_of(out["eligible"], concept), "unresolved")
    for concept, terms in expected.get("not_unresolved", {}).items():
        assert not set(terms) & condition_terms(row_of(out["eligible"], concept), "unresolved")


@pytest.mark.parametrize("intent", INTENTS, ids=[intent["id"] for intent in INTENTS])
def test_t31_the_intent_matches_through_the_lists_and_select(intent, real_root, real_catalogue, tmp_path):
    assert_lists_reach_the_pattern(intent, real_root, real_catalogue)
    assert_find_matches(intent, real_root)
    assert_select_matches(intent, real_root, tmp_path)


def test_t31_the_intents_hold_every_required_kind():
    assert REQUIRED_KINDS <= {intent["kind"] for intent in INTENTS}
    for kind in ("kept", "rejected"):
        for intent in (i for i in INTENTS if i["kind"] == kind):
            mentioned = {*intent["expected"].get("candidates", []), *intent["expected"].get("rejected", {})}
            assert "dijkstra" in mentioned


def test_t31_one_intent_reaches_its_pattern_only_through_a_definition_word(real_catalogue):
    """CC-12 CP6: otherwise a `find` that ignored definitions would still pass every intent."""
    intent = next(i for i in INTENTS if "definition_only_word" in i)
    word = intent["definition_only_word"]
    pattern = intent["chosen_pattern"]
    assert word in intent["find_text"].split()
    assert word in real_catalogue["vocab"]["problems"][pattern]["definition"].split()
    assert word not in pattern
