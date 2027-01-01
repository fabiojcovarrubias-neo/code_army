"""Re-reading a changed source test contract into a run at DONE.

INTENT: Let a run at DONE go on when a scoped deploy run changed its source `test_contract.json`, proving
    again exactly what changed: the new and changed tests and their mutants, on no evidence taken before.
OWNS: The kept sources `sources/<sha256>.json` (the source file as the run read it, byte for byte, named by
    its digest); whether the source changed since (`source_changed`); its re-read and validation as at init,
    and the merge into the run's contract (`reread_source`, `merge`); marking the re-read tests stale; state
    `reread` (`{"tests", "out_of_process"}`, from the re-read until the next green BASELINE); the mutants a
    re-read test covered or covers now, whose Gremlins cache entries and settled closures are dropped
    before MUTATION, with every item of a file no longer mutated (`forget_reread_mutants`).
INPUTS: A run (ptm_run.Run) at DONE, its state `contract_source` and `contract_sha256`; the source file; after
    the BASELINE that measured the re-read tests, `mutants.json` and the dependency map.
OUTPUTS: The run's `contract.json`; state changes the caller saves; GateError on a refusal.
INVARIANTS: Entries are compared with the source as last read, never with the run's own, whose `then` an
    accepted `strengthen` extended. Every refusal comes before the first write. The new source is kept
    first and the caller saves the state last, so an interrupted re-read is repeated whole on the same
    source and refused on any other, whose merge would need the run's lost entries. A run folder without the
    source it last read is refused, never guessed at. A re-read test loses its green key,
    plain seconds, dependency files and fix record, so no held run of it is reused.
EXCLUDES: When `resume` asks (ptm_run.py); the contract's shape and pins (ptm_init.py); selecting and running
    the stale tests (ptm_checkpoint.py); sessions and classification (ptm_mutation.py); a change of the
    production code, which voids every kill log and closure (ptm_mutation.enter_mutation).
DEPENDS_ON: ptm_concurrent.py, ptm_final.py, ptm_gremlins.py, ptm_improve.py, ptm_init.py, ptm_mutation.py;
    tf_loop.py of the testing-forces skill.
SOURCE_OF_TRUTH: CODE_COMMANDER_CONTRACT_V3.2 §3.6.3 item 9 and §10 "Contract re-read"; references/schema.md D25.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import TYPE_CHECKING

from ptm_chosen import session_targets
from ptm_concurrent import gremlin_id_at
from ptm_final import _covering_now
from ptm_gremlins import GROUP_ORDER, forget_gremlins
from ptm_improve import NO_TEST, split_item
from ptm_init import contract_errors, dependency_errors
from ptm_mutation import root_of
from tf_loop import GateError, read_json, sha256_file

if TYPE_CHECKING:
    from ptm_run import Run

SOURCES = "sources"  # the kept source contracts, relative to the run folder


def kept_source(folder: Path, digest: str) -> Path:
    return folder / SOURCES / f"{digest}.json"


def keep_source(folder: Path, source: Path) -> str:
    """Keep the source as it is read now; its digest, which state `contract_sha256` names."""
    digest = sha256_file(source)
    kept_source(folder, digest).parent.mkdir(exist_ok=True)
    shutil.copyfile(source, kept_source(folder, digest))
    return digest


def source_changed(run: Run) -> bool:
    """Whether the source differs from the one the run last read; refused when that cannot be told: the
    source is missing, or an interrupted re-read merged a source that is no longer there."""
    source = Path(run.state["contract_source"])
    if not source.is_file():
        raise GateError(f"the source contract {source} is missing, so the run cannot tell whether it changed")
    now, last, merged = sha256_file(source), run.state["contract_sha256"], run.contract["source_sha256"]
    if merged not in (now, last):
        raise GateError(f"a re-read of the source contract was interrupted and the source has changed since; put "
                        f"{kept_source(run.folder, merged)} back as {source} and resume, or start a new run")
    return now != last


def reread_source(run: Run) -> None:
    """The changed source validated as at init and merged into the run's contract, its new, changed and
    dropped tests stripped of their evidence; the caller saves the state, which commits the re-read."""
    source = Path(run.state["contract_source"])
    new, own, last = read_json(source), run.contract, _last_read(run)
    if errors := _source_errors(run, new, own, last):
        raise GateError("the changed source contract is refused:\n" + "\n".join(errors))
    merged, reread = merge(own, last, new)
    digest = keep_source(run.folder, source)
    versions = last["tests"] + own["tests"] + own["added_tests"] + new["tests"]
    run.save_contract(dict(merged, source_sha256=digest))
    run.state["contract_sha256"] = digest
    run.state["reread"] = {"tests": sorted(reread), "out_of_process": any(
        t["id"] in reread and not t.get("in_process", True) for t in versions)}
    _strip_evidence(run, reread)


def _last_read(run: Run) -> dict:
    kept = kept_source(run.folder, run.state["contract_sha256"])
    if not kept.is_file():
        raise GateError("the source contract changed, and this run folder keeps no copy of the one it last read "
                        "(it was made before runs kept one), so its changed entries cannot be told from the "
                        "tests the run strengthened; start a new run")
    return read_json(kept)


def _source_errors(run: Run, new: dict, own: dict, last: dict) -> list[str]:
    """What init checks of a contract, then what only a merge needs: one id per test, and no other test
    under the id of an improvement test this run added."""
    if errors := contract_errors(new) or dependency_errors(run.state["python"], new.get("test_deps", {})):
        return errors
    ids = [t.get("id") for t in new["tests"]]
    if repeated := sorted({str(i) for i in ids if i is None or ids.count(i) > 1}):
        return [f"tests: each test needs an id of its own ({', '.join(repeated)})"]
    nodes = {t["id"]: _node(t) for t in own["added_tests"]}
    return [f"{t['id']}: the source gives this id to {'::'.join(_node(t))}, but the run added "
            f"{'::'.join(nodes[t['id']])} under it" for t in _first_seen(new, last)
            if t["id"] in nodes and nodes[t["id"]] != _node(t)]


def _node(test: dict) -> tuple[str, str]:
    return test["test_file"], test["test_name"]


def _first_seen(new: dict, last: dict) -> list[dict]:
    known = {t["id"] for t in last["tests"]}
    return [t for t in new["tests"] if t["id"] not in known]


def merge(own: dict, last: dict, new: dict) -> tuple[dict, set[str]]:
    """The run's contract after the re-read, and the ids whose evidence is void: the source's new and changed
    entries, which replace the run's, and the entries gone from the source, which are dropped. Every
    other entry keeps the run's version; an improvement test the source holds for the first time is the
    one the run added, so it stays in `added_tests` alone. All but the tests is the new source's."""
    was, now = ({t["id"]: t for t in doc["tests"]} for doc in (last, new))
    written_back = {t["id"] for t in own["added_tests"]} & {t["id"] for t in _first_seen(new, last)}
    replaced = {i for i, test in now.items() if was.get(i) != test} - written_back
    reread = replaced | (was.keys() - now.keys())
    added = [t for t in own["added_tests"] if t["id"] not in reread]
    held = {t["id"]: t for t in own["tests"]}
    apart = {t["id"] for t in added}
    tests = [t if i in replaced else held[i] for i, t in now.items() if i not in apart]
    return dict(new, tests=tests, added_tests=added), reread


def _strip_evidence(run: Run, reread: set[str]) -> None:
    """Nothing recorded for a re-read test stands: its green key and plain seconds (so the INCREMENTAL
    selection runs it and no held run of it is reused), its dependency files, its fix phase and the
    improvement items that are its missed kill or that its earlier version closed."""
    for key in ("green", "plain_seconds", "deps", "fixes"):
        run.state[key] = {t: value for t, value in run.state.get(key, {}).items() if t not in reread}
    run.state["improved_tests"] = [t for t in run.state.get("improved_tests", []) if t not in reread]
    _drop_items(run, {item for item, record in run.state.get("improvement", {}).items()
                      if split_item(item)[1] in reread or record.get("test") in reread})


def _drop_items(run: Run, items: set[str]) -> None:
    """The settlements of `items`, and the recheck counts that counted their proofs (ptm_improve.recheck)."""
    for item in items:
        for gremlin in run.state["improvement"].pop(item).get("proof", {}).get("covers", []):
            run.state.get("rechecked", {}).pop(gremlin, None)


def forget_reread_mutants(run: Run) -> None:
    """After the BASELINE that measured the re-read tests: every mutant one of them covered or covers now
    loses its Gremlins cache entries, whose keys know the tests' nodes and files but no contract entry, so
    the next session reruns it; and its closure without a test, judged on the earlier tests. A mutant of a
    file no test's stub names any more gets no row in that session, so its items go whole."""
    reread = run.state.pop("reread", None)
    if not reread or not reread["tests"]:
        return
    rows = read_json(run.folder / "mutants.json")["mutants"]
    reached = _reached(run, rows, reread)
    for root in {root_of(run, key) for key in GROUP_ORDER}:
        forget_gremlins(root, [gremlin_id_at(m["id"], m["file"], root) for m in rows if m["id"] in reached])
    targets = session_targets(run, run.tests()).split(",")
    mutated = {m["id"] for m in rows if m["file"] in targets}
    _drop_items(run, {item for item, record in run.state.get("improvement", {}).items()
                      if split_item(item)[0] not in mutated
                      or split_item(item)[0] in reached and record.get("verdict") in NO_TEST})


def _reached(run: Run, rows: list[dict], reread: dict) -> set[str]:
    """The mutants a re-read test covered in the last accepted table or covers by its lines now; every
    mutant when one of them runs out of process, whose covering set is unknown."""
    if reread["out_of_process"]:
        return {m["id"] for m in rows}
    tests = set(reread["tests"])
    now = _covering_now(run, rows, [t for t in run.tests() if t["id"] in tests])
    return now.keys() | {m["id"] for m in rows if tests & set(m["covering"] or [])}
