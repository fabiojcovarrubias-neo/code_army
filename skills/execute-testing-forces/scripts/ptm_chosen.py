"""Which mutants a run plants: none, unless it was started with an approved list or with `all`.

INTENT: Spend mutants only on critical behaviour (the Architect's ruling, schema D26): an evaluator chooses them,
    an auditor passes the list and the tests, and the run plants the listed mutants and no other. A run
    with a list ends only when each is caught.
OWNS: The list's and its audit's shape and checks (`take_chosen`): the audit passed this very list with
    nothing critical or major open, the listed files and the run's test files are the audited ones, and
    each entry names exactly one mutation Gremlins makes, resolved to its gremlin counter; the files a run
    mutates (`session_targets`); the store's CHOSEN file the kill guard filters by (`place_chosen`); the
    check that a session planted exactly the listed mutants (`planted_errors`); whether each was caught
    (`uncaught`); the improvement items of such a run and its part of report.json.
INPUTS: State `mutants_file`: `none`, `all` or the list's path; null or absent in a run started before
    `none` was the default, which planted every mutant. The list `{"files": {path: sha256},
    "mutants": [{"file", "line", "change", "nth"?, "behavior", "tests"}]}`; its audit, `<name>.audit.json`
    beside it, `{"list_sha256", "verdict", "critical_or_major", "test_files": {path: sha256}}`.
OUTPUTS: State `chosen`, null for every mutant and empty for none, and `chosen_waiting`; CHOSEN files;
    refusals as GateError.
INVARIANTS: Any doubt refuses, never plants another set. A mutant none of whose expected tests is built
    yet waits with them and is reported (built-pieces mode). A mutant counts as caught only by a test the list
    expects, or by an accepted improvement test.
EXCLUDES: Choosing and auditing the mutants and the tests (the caller's pair); running and classifying
    them (ptm_mutation.py, ptm_gremlins.py).
DEPENDS_ON: pytest-gremlins 1.15.1's `transform_source`, in the project's interpreter; ptm_concurrent.py
    (gremlin_id_at), ptm_gremlins.py (targets_of), ptm_kill_guard.py (CHOSEN); tf_loop.py.
SOURCE_OF_TRUTH: references/schema.md D26; CODE_COMMANDER_CONTRACT_V3.2 §3.6.1; ADR-CCTF-CC-TEST-FLOW,
    ruling of 2027-01-01 02:25 UTC.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

from ptm_concurrent import gremlin_id_at
from ptm_gremlins import targets_of
from ptm_kill_guard import CHOSEN
from tf_loop import GateError, read_json, sha256_file

if TYPE_CHECKING:
    from ptm_run import Run

NONE, ALL = "none", "all"  # the values of `--mutants` that name no list
FIELDS = {"file": str, "line": int, "change": str, "behavior": str, "tests": list}
PROBE = ("import json, sys\nfrom pathlib import Path\n"
         "from pytest_gremlins.instrumentation.transformer import transform_source\n"
         "print(json.dumps({p: [[g.gremlin_id, g.line_number, g.description] for g in "
         "transform_source(Path(p).read_text(encoding='utf-8'), p)[0]] for p in sys.argv[1:]}))\n")


# ---------------------------------------------------------------- the list and its audit


def take_chosen(run: Run) -> None:
    """State `chosen`: the approved entries with a built expected test, each with its project gremlin id;
    None for every mutant, empty for none. State `chosen_waiting`: the others. Read again at every INIT, so
    changed code needs a list audited on it."""
    wanted = run.state.get("mutants_file") or ALL  # a run started before the default was NONE
    run.state.update(chosen=[] if wanted == NONE else None, chosen_waiting=[])
    if wanted in (NONE, ALL):
        return
    path = Path(wanted)
    doc, audit = read_json(path), read_json(path.with_name(f"{path.stem}.audit.json"))
    if errors := _list_errors(run, doc) or _audit_errors(run, audit, sha256_file(path)):
        raise GateError(f"the list of mutants {path} is refused:\n" + "\n".join(errors))
    built = {t["id"] for t in run.tests()}
    entries = [m for m in doc["mutants"] if built & set(m["tests"])]
    made = _gremlins_of(run, sorted({m["file"] for m in entries}))
    run.state.update(chosen=[dict(m, id=_resolve(run, m, made[m["file"]])) for m in entries],
                     chosen_waiting=[m for m in doc["mutants"] if m not in entries])


def _list_errors(run: Run, doc: dict) -> list[str]:
    files, mutants = doc.get("files"), doc.get("mutants")
    if not isinstance(files, dict) or not isinstance(mutants, list):
        return ["it needs `files` (path to sha256) and `mutants` (a list)"]
    known, errors = {t["id"] for t in run.all_tests()}, []
    for number, entry in enumerate(mutants, start=1):
        if not isinstance(entry, dict) or not all(
                isinstance(entry.get(key), kind) and entry[key] for key, kind in FIELDS.items()):
            errors.append(f"mutant {number}: it needs {', '.join(FIELDS)}, none of them empty")
        elif entry["file"] not in files:
            errors.append(f"mutant {number}: {entry['file']} has no digest in `files`")
        elif unknown := sorted(set(entry["tests"]) - known):
            errors.append(f"mutant {number}: the contract has no test {', '.join(unknown)}")
    return errors + _changed(run, files)


def _audit_errors(run: Run, audit: dict, list_sha256: str) -> list[str]:
    if audit.get("list_sha256") != list_sha256:
        return ["its audit is of another version of the list"]
    if audit.get("verdict") != "PASS" or audit.get("critical_or_major") != []:
        return ["its audit did not pass with nothing critical or major open"]
    audited = audit.get("test_files")
    if not isinstance(audited, dict):
        return ["its audit names no `test_files`, so it does not show the tests were audited"]
    missing = sorted({t["test_file"] for t in run.tests()} - audited.keys())
    return [f"{path}: the audit does not cover this test file" for path in missing] + _changed(run, audited)


def _changed(run: Run, files: dict[str, str]) -> list[str]:
    return [f"{path}: it is missing or not the audited version" for path, digest in sorted(files.items())
            if not (run.project / path).is_file() or sha256_file(run.project / path) != digest]


def _gremlins_of(run: Run, files: list[str]) -> dict[str, list]:
    """Every mutation Gremlins makes in `files`: its id, line and description, in Gremlins' order."""
    if not files:
        return {}
    done = subprocess.run([run.state["python"], "-c", PROBE, *files], cwd=run.project, capture_output=True,
                          text=True, timeout=120, stdin=subprocess.DEVNULL)
    if done.returncode != 0:
        raise GateError(f"Gremlins cannot list the mutations of {', '.join(files)}: {done.stderr[-800:]}")
    return json.loads(done.stdout)


def _resolve(run: Run, entry: dict, made: list) -> str:
    """The project's gremlin id of the one mutation the entry names."""
    same = [gremlin for gremlin, line, change in made if (line, change) == (entry["line"], entry["change"])]
    where, nth = f"{entry['file']}:{entry['line']} ({entry['change']})", entry.get("nth")
    if len(same) > 1 and nth is None:
        raise GateError(f"{where}: Gremlins makes this change {len(same)} times there; say which with `nth`")
    if not isinstance(nth or 1, int) or not 1 <= (nth or 1) <= len(same):
        raise GateError(f"{where}: Gremlins makes no such mutant; on that line it makes "
                        f"{[change for _, line, change in made if line == entry['line']]}")
    return gremlin_id_at(same[(nth or 1) - 1], entry["file"], run.project)


# ---------------------------------------------------------------- planting


def session_targets(run: Run, tests: list[dict]) -> str:
    """The files a whole-group session mutates: the listed mutants', whether or not a test entry names
    them, or with `all` the files of the tests' stubs."""
    chosen = run.state.get("chosen")
    return targets_of(tests) if chosen is None else ",".join(sorted({m["file"] for m in chosen}))


def code_paths(run: Run) -> set[str]:
    """The files whose packages are the run's production code: the tests' stubs' and the listed mutants'."""
    return {s["path"] for t in run.tests() for s in t.get("stubs", [])} | {
        f.relative_to(run.project).as_posix() for f in listed_files(run)}


def listed_files(run: Run) -> set[Path]:
    """The listed mutants' files that exist; one deleted leaves the code digest, which then refuses."""
    return {f for m in run.state.get("chosen") or [] if (f := run.project / m["file"]).is_file()}


def place_chosen(run: Run, root: Path, store: Path) -> None:
    """The ids the kill guard keeps in a session at `root`; no file when every mutant is planted."""
    chosen = run.state.get("chosen")
    (store / CHOSEN).unlink(missing_ok=True)
    if chosen is not None:
        store.mkdir(parents=True, exist_ok=True)
        ids = [gremlin_id_at(m["id"], m["file"], root) for m in chosen]
        (store / CHOSEN).write_text(json.dumps(ids), encoding="utf-8")


def planted_errors(run: Run, rows: list[dict], whole: bool) -> list[str]:
    """A session's rows (project ids) against the list: nothing else planted and, in a session over every
    listed file (`whole`), nothing left out."""
    if run.state.get("chosen") is None:
        return []
    wanted = {(m["id"], m["line"], m["change"]) for m in run.state["chosen"]}
    planted = {(r["id"], r["line"], r["description"]) for r in rows}
    return [f"{m[0]} at line {m[1]} ({m[2]}): {why}" for why, found in
            (("listed but not planted", wanted - planted if whole else set()), ("planted but not listed", planted - wanted))
            for m in sorted(found)]


# ---------------------------------------------------------------- caught or not


def _caught(run: Run, entry: dict, row: dict) -> bool:
    return row["class"] == "killed" and bool(
        set(row["killed_by"]) & {*entry["tests"], *run.state.get("improved_tests", [])})


def uncaught(run: Run, mutants: list[dict]) -> list[str]:
    """The listed mutants no expected test killed, each with what happened to it."""
    rows = {m["id"]: m for m in mutants}
    return [f"{m['id']} at {m['file']}:{m['line']} ({m['change']}): {rows[m['id']]['class']} by "
            f"{rows[m['id']]['killed_by'] or 'no test'}, expected {m['tests']}"
            for m in run.state.get("chosen") or [] if not _caught(run, m, rows[m["id"]])]


def chosen_items(run: Run, mutants: list[dict]) -> list[str]:
    """The improvement items: each listed survivor, and each one killed only by tests the list does not
    expect, as the missed kill of its first built expected test. One that was neither killed nor
    survived cannot be proven: it is refused here, before any improvement work."""
    rows, built = {m["id"]: m for m in mutants}, {t["id"] for t in run.tests()}
    items, unproven = [], []
    for entry in run.state["chosen"]:
        row = rows[entry["id"]]
        if row["class"] not in ("killed", "survived"):
            unproven.append(f"{entry['id']} at {entry['file']}:{entry['line']}: {row['class']}")
        elif row["class"] == "survived":
            items.append(entry["id"])
        elif not _caught(run, entry, row):
            items.append(f"{entry['id']}@{next(t for t in entry['tests'] if t in built)}")
    if unproven:
        raise GateError("a listed mutant ended without a verdict, so no test can be shown to catch it; replace "
                        "it in the list, have the list audited again and start a new run:\n" + "\n".join(unproven))
    return items


def chosen_report(run: Run, tests_without_kills: list[str]) -> dict | None:
    """report.json `chosen_mutants`; None when every mutant was planted."""
    chosen = run.state.get("chosen")
    if chosen is None:
        return None
    if run.state["mutants_file"] == NONE:
        return {"list": NONE, "mutants": []}
    return {"list": run.state["mutants_file"],
            "mutants": [{k: m[k] for k in ("id", "file", "line", "change", "behavior", "tests")} for m in chosen],
            "waiting": run.state["chosen_waiting"], "audited_not_proven_with_mutants": tests_without_kills}


def chosen_summary(report: dict) -> list[str]:
    chosen = report["chosen_mutants"]
    if chosen is not None and chosen["list"] == NONE:
        return ["No mutant was planted: this run shows that its tests are green, not that they catch a bug."]
    return [] if chosen is None else [
        *(f"Not planted yet, none of its tests is built: {m['file']}:{m['line']} ({m['change']})."
          for m in chosen["waiting"]),
        f"Only the {len(chosen['mutants'])} approved critical mutants were planted, and every one was caught.",
        "These tests were audited and are not proven with mutants: "
        f"{', '.join(chosen['audited_not_proven_with_mutants']) or 'none'}."]
