# DSA Selection Implementation Plan

> **Published copy.** This is the design record of the tool as first built in the Architect's own repository, where it lived at `.claude/dsa_selection/` beside `.claude/skills/select-algorithm/`. In this skill the tool is `dsa_selection/` beside `SKILL.md`; `<create-contract>` stands for the create-contract skill folder, whose catalogue (`catalogue/algorithms.json`) and three rule scripts (`create_contract_scripts/`) the tool now ships as pinned copies; machine paths, run ids and private project names are replaced by neutral wording. SC-4 (the work touched only allowed paths of the source repository) is not shipped, and SC-5 checks the pinned rule scripts instead of the installed create-contract folder.

> **Status 2026-11-01:** tasks below built the first version. `dsa_selection_contract.md` (CQ-42 to CQ-44) replaced its selection flow, and the contract wins where they differ. Added since: `classes`, `patterns`, `check-record` (T-33 to T-35), the revised skill, and the process replay (T-36, SC-8), run once so far.

> **For agentic workers:** REQUIRED SUB-SKILL: Use subagent-driven-development (recommended) or executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Use the `master-coder` skill for the production code.

**Goal:** Build the ontology snapshot builder and the `find` and `select` selector from `algorithms.json`, under `.claude/`.

**Architecture:** One command line, `dsa.py`, sits over two deep modules: `ontology_build` (with `ontology_mapping` and the shared `snapshot_store`) and `selection` (with `selection_trace` and the `create_contract_rules` adapter). Tests run only the three subcommands as subprocesses, plus file checks.

**Tech Stack:** Python 3.12, `pyarrow`, `duckdb`, `pytest`.

**Spec:** `.claude/dsa_selection/dsa_selection_contract.md`. CC-2 to CC-4 own behaviour, CC-6 the seams, CC-8 each test's expected values, CC-10 the design. CC-12's `minor` lines record details the implementer settles as written there.

## Global Constraints

- Each script is at most 500 lines (TRD-1). Split out `request_validation.py` from `selection.py` if needed (CC-12).
- Build at most 60 s, selection at most 2 s (TRD-1).
- Nothing changes outside `.claude/dsa_selection` and `.claude/skills/select-algorithm`.
- No LLM, web or graph-database client in either module (CC-1).
- Test command (`T` below): `.claude/dsa_selection/.venv/Scripts/python.exe -m pytest -c .claude/dsa_selection/pytest.ini .claude/dsa_selection/tests -q`
- Commit only the task's files, with `git add <paths>`, since the worktree holds unrelated changes. End each commit message with the session's attribution line.

Every test task has these steps unless it says otherwise: write the test from its CC-8 row, using `conftest.py`'s helpers; run `T -k <name>` and see it fail; write only the code named; run it and see it pass; commit. A **guard** task instead writes the test, sees it pass, applies the named wrong variant, sees it fail, and reverts. A **mutant** task applies the mutation, sees the named test fail, and reverts.

---

### Task 1: Toolchain and start records

**Files:** Create `requirements.txt`, `pytest.ini`, `.gitignore`, `tests/conftest.py`, `tests/start_state.json`, all under `.claude/dsa_selection/`.

**Produces:** the `run`, `catalogue_copy` and `table` test helpers.

- [ ] **Step 1:** Write `requirements.txt`:

```text
pyarrow==21.0.0
duckdb==1.3.2
pytest==9.0.2
```

- [ ] **Step 2:** Write `pytest.ini` holding only `[pytest]`, and `.gitignore`:

```text
snapshot/
.venv/
.build-*/
__pycache__/
```

- [ ] **Step 3:** Create the environment:

```bash
python3.12 -m venv .claude/dsa_selection/.venv
.claude/dsa_selection/.venv/Scripts/python.exe -m pip install -r .claude/dsa_selection/requirements.txt
```

- [ ] **Step 4:** Record `git rev-parse HEAD`, and a SHA-256 over every file path and its bytes in `<create-contract>`, in `tests/start_state.json`, for SC-4 and SC-5.

- [ ] **Step 5:** Write `tests/conftest.py`:

```python
import copy, json, os, subprocess, sys
from pathlib import Path
import pyarrow.parquet as pq
import pytest

TOOL = Path(__file__).resolve().parents[1] / "dsa.py"
REAL = Path("<create-contract>/data/algorithms.json")

def run(*args, env=None):
    """Run one subcommand; return (exit code, parsed stdout)."""
    full_env = {**os.environ, **(env or {})}
    p = subprocess.run([sys.executable, str(TOOL), *map(str, args)],
                       capture_output=True, text=True, encoding="utf-8", env=full_env)
    return p.returncode, (json.loads(p.stdout) if p.stdout.strip() else None)

def table(root, name):
    folder = Path(root) / (Path(root) / "current").read_text(encoding="utf-8").strip()
    return pq.read_table(folder / f"{name}.parquet").to_pylist()

@pytest.fixture(scope="session")
def real_catalogue():
    return json.loads(REAL.read_text(encoding="utf-8"))

@pytest.fixture(scope="session")
def real_root(tmp_path_factory):
    root = tmp_path_factory.mktemp("real") / "snapshot"
    code, _ = run("build", "--catalogue", REAL, "--snapshot-root", root)
    assert code == 0
    return root

@pytest.fixture
def catalogue_copy(real_catalogue, tmp_path):
    """Return write(change) -> path: deep-copies the real catalogue, applies one recorded change."""
    def write(change):
        data = copy.deepcopy(real_catalogue)
        change(data)
        path = tmp_path / "catalogue.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        return path
    return write
```

- [ ] **Step 6:** Run `T`; expect "no tests ran". Commit.

### Task 2: T-1 builder writes the snapshot

**Files:** Create `dsa.py`, `ontology_build.py`, `ontology_mapping.py`, `snapshot_store.py`, `tests/test_build.py`.

**Produces:** `ontology_build.build(catalogue_path, snapshot_root) -> BuildResult`; `snapshot_store.write_tables`, `validate_folder(folder)`, `publish(temp_folder, snapshot_root, catalogue_hash, logical_hash)`, `logical_hash(tables, report)`; `ontology_mapping.map_catalogue(catalogue) -> (tables, report)`.

Follow CC-8's T-1 row. Code: the four record mappings (B-18) with `catalogue_record_json` in canonical JSON, the eight tables CC-10 names with `UNKNOWN` for absent properties and for `created_at` and `updated_at`, the `problem_class_behavioral_patterns`, `behavioral_pattern_dsa_concepts`, `dsa_concept_software_artifacts` and `dsa_concept_uses` tables, SHA-256 of the file's bytes as the folder name, `snapshot/current` as a text file, `manifest.json` with `schema_version`, and the `build` subcommand printing `{"outcome": "published", ...}`. Canonical JSON is `json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))`. `dsa.py` also owns the defaults for `--catalogue` (the installed catalogue path) and `--snapshot-root` (`snapshot/` beside `dsa.py`), and one table mapping each outcome to its exit code, which later tasks extend. Later tasks that add an outcome therefore include `dsa.py` in their commit.

### Task 3: T-2 logical hash is stable

**Files:** Modify `snapshot_store.py`, `tests/test_build.py`.

Follow T-2. Code: `logical_hash`, sorting each table on its whole canonical row, in fixed table order, then the report, and recording it in the manifest. The test sleeps past one second between builds so timestamps differ.

### Task 4: M-5 clock in the hash

Mutant: in `snapshot_store.logical_hash`, include the manifest timestamp. T-2 fails. Revert.

### Task 5: T-3 record rejection and coverage

**Files:** Modify `ontology_mapping.py`, `tests/test_build.py`.

Follow T-3. Code: required-field and vocabulary checks by record kind (B-18), a rejection report with kind, id, reason and touching edges, edge derivation (`IMPLEMENTED_BY` rows from implementations, native implementations and `rejected` items, and `USES` rows from `relations.uses`), own patterns `<entry-id>:behaviour` for a concept left with no problem, and a fixed-point loop that repeats rejection until no record changes, including libraries left with no edge. These are written here because reporting touching edges and T-3's library-with-no-`ecosystem` case need them. Records lacking `id` are reported by section and position (CC-12).

### Task 6: T-4 cascade (guard)

**Files:** Modify `tests/test_build.py`.

Guard: wrong variant is libraries not re-checked after entries are rejected. See it pass, apply the variant in `ontology_mapping.map_catalogue`, see it fail, revert. Task 5 wrote the own patterns and edges this relies on.

### Task 7: T-5 aborting a build

**Files:** Modify `ontology_build.py`, `snapshot_store.py`, `tests/test_build.py`.

Follow T-5, snapshotting the root's listing and bytes before each case. Code: a referential check over `solves`, every `relations` key, implementation and native `library_id`, before mapping; `validate_folder` per ontology §17.8 with duplicate ids failing; `publish` in order validate, move, replace `current` with `os.replace`; exit 1 printing `{"outcome": "build_error", "reason": ...}`. A dangling `class` or `problem_class` is a referential failure too.

### Task 8: M-1 pointer before validation

Mutant: in `snapshot_store.publish`, update `current` before `validate_folder`. T-5's duplicate-id case fails. Revert.

### Task 9: T-6 same-hash rebuilds

**Files:** Modify `snapshot_store.py`, `tests/test_build.py`.

Follow T-6. Code: when the target folder exists, recompute its logical hash from its stored tables and report; equal discards the new copy and still updates `current`; different exits 1 and changes nothing.

### Task 10: T-7 concept types

**Files:** Modify `ontology_mapping.py`, `tests/test_build.py`. Follow T-7. Code: B-13's mapping, checking one entry from each of the five agentic classes.

### Task 11: T-8 claim provenance

**Files:** Modify `ontology_mapping.py`, `tests/test_build.py`. Follow T-8. Code: `strengths_catalog` and `weaknesses_catalog`, each item `{"claim": ..., "verification": "unverified"}`; `strengths_repo` and `weaknesses_repo` empty lists.

### Task 12: T-9 pattern splits

**Files:** Modify `ontology_mapping.py`, `tests/test_build.py`. Follow T-9, with literal expected ids. The test also asserts that each split pattern's `name` in `behavioral_patterns` holds its family and mode words; Task 14's test asserts `find` hits it on such a word. Code: B-15 and B-16 in the order CQ-23.2 gives; split pattern names carrying their family and mode words (CC-2); `support_mode`; `<p>` keeps its id when unsplit; `not_applicable` concepts join every family and do not cause a split; no-mode concepts go to batch or the unsplit pattern; absent exactness joins every family like `not_applicable`, with `support_mode` `UNKNOWN`.

### Task 13: T-10 connections

**Files:** Modify `ontology_mapping.py`, `tests/test_build.py`. Follow T-10. Code: whatever stays red after Task 5, namely the own pattern's name, aliases and definition from the entry (CQ-19.1), and one row per concept and library with `REJECTED` winning. Pin 23 no-link libraries and 843 `USES` edges against the unchanged catalogue measured on 2026-10-30, as CC-12 allows, updating them only by re-measuring.

### Task 14: T-11 find

**Files:** Create `selection.py`, `tests/test_find.py`. Modify `dsa.py`, `snapshot_store.py`.

**Produces:** `selection.find(text, snapshot_root, snapshot, catalogue_path) -> dict`, `snapshot_store.read(folder, sql)`.

Follow T-11. Code: `snapshot_store.read` via DuckDB, reading `current` under the root, the word rule and stop-word tuple from B-4, the hit payload from CC-2, and a `knowledge_gap` result when no hit remains. The test also asserts a family or mode word reaches a split pattern, using a catalogue copy like Task 12's.

### Task 15: T-12 no hits (guard)

Guard: wrong variant is `find` returning all patterns on no match. Test in `tests/test_find.py`. See it pass, apply the variant in `selection.find`, see it fail, revert.

### Task 16: T-14 assumptions and the walk

**Files:** Create `create_contract_rules.py`, `selection_trace.py`, `tests/test_select.py`. Modify `selection.py`, `dsa.py`.

**Produces:** `selection.select(request_path, snapshot_root, snapshot, catalogue_path) -> dict`, `selection.assumption_outcome(term, request) -> "satisfied" | "denied" | "unresolved"`.

Follow T-14. Code: parse the request file, resolve ids with split expansion, walk class to patterns to concepts (B-17), reject concepts supporting no chosen pattern, `assumption_outcome`, a denied term as a rejection reason on any reached concept (including a sibling-rejected one, alongside non-support), a minimal `trace`. The whole walk is written here because every reached concept must land as rejected or candidate.

### Task 17: M-2 unknown as satisfied

Mutant: `selection.assumption_outcome` returns satisfied when a term is listed in neither field. T-14 fails. Revert.

### Task 18: T-13 sibling rejection (guard)

Guard: wrong variant is non-support only added to candidates already rejected by a constraint. This is CC-1's success case. Test in `tests/test_select.py`. See it pass, apply the variant in `selection.select`, see it fail, revert.

### Task 19: T-15 hard constraints

**Files:** Modify `selection.py`, `create_contract_rules.py`, `tests/test_select.py`.

**Produces:** `create_contract_rules.cost_outcome(entry, bound, relations, class_rows)`, `distributed_outcome`, `usable_implementation(entry, artifacts)`, `score_entry(entry, weights)`.

Follow T-15. Code: B-5's full list collecting every failure, including the concrete-choice and all-lower-bound rules, which T-16 then guards; the lazy adapter, with `sys.dont_write_bytecode = True` before importing, the folder from `CREATE_CONTRACT_SCRIPTS` or the skill's default; operation resolution over class rows.

### Task 20: T-16 concrete choice (guard)

Guard: wrong variant is the check reading `concept_type` instead of the original `kind`. Test in `tests/test_select.py`. See it pass, apply the variant in `selection.select`, see it fail, revert.

### Task 21: T-17 missing data stays unresolved

**Files:** Modify `create_contract_rules.py`, `selection.py`, `tests/test_select.py`.

Follow T-17 with CC-12's `from_scratch` correction. Code: CC-6's decidability test inside `cost_outcome`, accepting a record's variables in the bound before or after substitution; the absent-key and nested-key guards; a null or absent field is unresolved.

### Task 22: M-3 missing cost data rejects

Mutant: `create_contract_rules.cost_outcome` calls `_cost_ok` with no decidability test. T-17 fails. Revert.

### Task 23: T-18 free-text preconditions

**Files:** Modify `selection.py`, `tests/test_select.py`. Follow T-18. Code: each precondition is an unresolved condition.

### Task 24: T-19 ranking

**Files:** Modify `selection.py`, `tests/test_select.py`. Follow T-19 with hand-computed values. Code: sort per CC-10; a `None` score last, tie-tolerance flag from the top numeric score.

### Task 25: T-20 trace content

**Files:** Modify `selection_trace.py`, `tests/test_select.py`. Follow T-20. Code: every B-8 field; each reason names its source field; canonical output so two runs match byte for byte. Output keys: `outcome`, `snapshot`, `warnings`, `problem_classes`, `patterns`, `eligible`, `ineligible_nearest`, `unresolved`.

### Task 26: T-21 absent ids

**Files:** Modify `selection.py`, `tests/test_select.py`. Follow T-21, including `patterns: [<present>, <absent>]`. Code: any absent id gives `knowledge_gap` with no candidates.

### Task 27: T-22 shortlist output

**Files:** Modify `selection_trace.py`, `create_contract_rules.py`, `tests/test_select.py`. Follow T-22 using a block with every CC-2 field. Code: score, flag, verdicts, warnings capped at 4, native lines and rejected libraries via `_verdict`, `_warnings`, `_native_line`.

### Task 28: T-23 malformed requests

**Files:** Modify `selection.py`, `tests/test_select.py`. Follow T-23. Code: each EDGE-10 condition as `request_error`, exit 2, checked after the framework check; `framework` is an accepted field; the denied-term universe is the snapshot's assumption terms.

### Task 29: T-24 framework components

**Files:** Modify `selection.py`, `tests/test_select.py`. Follow T-24, plus `framework: false` running normally. Code: the check straight after JSON parsing, before the snapshot is opened.

### Task 30: T-25 split ids (guard)

Guard: wrong variant is the id expanding to its first split pattern only. Run through both `problem` and `patterns`, in `tests/test_select.py`. See it pass, apply the variant in `selection.select`, see it fail, revert.

### Task 31: T-26 libraries

**Files:** Modify `create_contract_rules.py`, `selection_trace.py`, `tests/test_select.py`.

Follow T-26 and add CC-12's four CQ-40 cases, with an estimate over `loc_budget`: an only-implementation of low maturity, and one marked `substitute`, are flagged and rejected; an `exact` native with an existing binding is neither; an exact native with no binding is flagged, rejected and has the native listed. Code: `usable_implementation` filters, then calls `_has_library`.

### Task 32: M-4 filter skipped

Mutant: `create_contract_rules.usable_implementation` skips the filter. T-26 fails. Revert.

### Task 33: T-27 staleness

**Files:** Modify `selection.py`, `tests/test_select.py`, `tests/test_find.py`. Follow T-27 for both commands, comparing the tree's hash before and after. Code: `snapshot_error`, stale and unknown warnings.

### Task 34: T-28 named snapshot

**Files:** Modify `selection.py`, `dsa.py`, `tests/test_select.py`. Follow T-28, changing one rating so the score proves the source. Code: `--snapshot`, a folder path, wins over `current`, for both `find` and `select`.

### Task 35: T-29 all rejected

**Files:** Modify `selection.py`, `tests/test_select.py`. Follow T-29, including a chosen pattern with no concepts. If the test passes at once, apply this wrong variant, see it fail, and revert: return `knowledge_gap` when `eligible` is empty. Otherwise code: `trace` with empty `eligible`.

### Task 36: T-30 rules unavailable

**Files:** Modify `create_contract_rules.py`, `tests/test_select.py`. Follow T-30, setting `CREATE_CONTRACT_SCRIPTS` to an empty folder. Code: `rules_unavailable`, exit 2, decided after other outcomes.

### Task 37: SC-1 the skill

**Files:** Create `.claude/skills/select-algorithm/SKILL.md`, `tests/test_static.py`.

Test: the text names `find` and `select`, the venv interpreter and `build` prerequisite, and tells the agent to choose patterns, add denials, and report a gap without calling `select`. Also run `dsa.py find --text "shortest path"` with no path flags against a default-root build, which proves the defaults. See it fail, write the skill, see it pass. Commit.

### Task 38: T-31 pre-defined intents

**Files:** Create `tests/intents.json`, `tests/test_intents.py`.

Write at least: Dijkstra kept, Dijkstra rejected, unresolved, gap, malformed and framework, each with `find` text, a `select` request and an expected outcome written from CC-1 and CC-2, not from tool output. Each non-gap intent asserts its chosen pattern is among the hits. See any mismatch fail first by running before the last selector detail is corrected, or apply a guard variant if all pass at once: `find` ignoring `definition`.

### Task 39: T-32 timing

**Files:** Create `tests/test_timing.py`. Follow T-32. If it fails, optimise only the slow path. Keep it out of inner loops with `-k "not timing"`.

### Task 40: SC-2 line counts

**Files:** Modify `tests/test_static.py`. Each tool script is at most 500 lines. A check that passes at once is confirmed by trying a limit of 10 lines.

### Task 41: SC-3 ignore rules and pins

**Files:** Modify `tests/test_static.py`. `git check-ignore` matches a snapshot path and the venv; `requirements.txt` pins `pyarrow`, `duckdb` and `pytest` with `==`.

### Task 42: SC-4 change scope

**Files:** Modify `tests/test_static.py`. `git diff --name-only <start>..HEAD` from `start_state.json` holds only this work's paths and no `pyproject.toml`. Only this work's commits may be in the range, so run it on the work's own branch.

### Task 43: SC-5 skill unchanged

**Files:** Modify `tests/test_static.py`. The create-contract digest equals `start_state.json`'s.

### Task 44: SC-6 selector imports and writes

**Files:** Modify `tests/test_static.py`. No import of an LLM, HTTP or graph-database client in the tool's source. A `select` run with the snapshot root made read-only succeeds, and the root's tree hash is unchanged. Since a read-only attribute may not stop file creation on Windows, the tree hash is the deciding evidence.

### Task 45: SC-7 atomic pointer

**Files:** Modify `tests/test_static.py`. `snapshot_store.publish`'s source calls `os.replace` for `current`.

### Task 46: Owning suite

- [ ] Run `T`, including timing. Expected: all pass.
- [ ] Run the build on the real catalogue. Check CC-1's success measures in the printed output.
- [ ] Report results as run. Don't claim anything not shown by this run.
