# deploy-testing-forces: run files, checks and caps

The owner of every format, check and cap of a lean run. `scripts/lt_run.py` enforces it; the agents
read it. Design: `writing-lean-tests` design revision 3 with audit 3's findings settled here
(owner rulings of 2026-12-11; decisions Q1–Q5).

## Run folder

`<project>/.lean_tests/<run-id>/`:

| File | Written by | Holds |
|---|---|---|
| `state.json` | `lt_run.py` only | phase, round, attempt, refusals, the accepted evaluation, the interpreter, base commit, Hypothesis version |
| `evaluation/r<n>.json`, `evaluation/r<n>.audit.json` | `lt-evaluator`, `lt-auditor` | the rules, boundaries, seams, open questions; their audit |
| `write/r<n>.json` | `lt-author` | the test rows and the ICAA outcome |
| `audit/r<n>.audit.json` | `lt-auditor` | the batched audit of round `n`'s tests |
| `*.refused-<a>.json` | `lt_run.py` | a refused file of attempt `a`, renamed, kept as evidence |
| `evidence/red/T<k>.json` | `lt_run.py` | the red check of one test (testing-forces' record, reused) |
| `evidence/gate-r<n>.json`, `evidence/final-gate.json` | `lt_run.py` | what the gate checked and ran, the boundary bindings |
| `evidence/ledger.jsonl` | `lt_run.py` | one line per agent handed out, one per author's ICAA audit count |
| `evidence/runs.jsonl` | `lt_run.py` | every red check run or reused |
| `test_contract.json` | `lt_run.py` at DONE; `lt_amend.py` at an accepted amendment | the pass-2 input |
| `amend/r<n>.json`, `amend/r<n>.audit.json` | `lt-evaluator`, `lt-auditor` | a parallel amendment of a DONE run and its audit |
| `amend/test_contract.before.json` | `lt_amend.py`, once, at an accepted amendment | the contract's bytes before the amendment |
| `state.json` `amendment` | `lt_amend.py`, saved through `lt_run.py` | the amendment's round, attempt and last refusal; then its accepted and audit files, contract sha256 before and after and widened ids, or its block reason |

## Evaluation: `evaluation/r<n>.json`

```json
{"round": 1,
 "rules": [{"id": "R1", "statement": "...", "source": "spec rule 1, quoted", "risk": "high",
            "risk_reason": "...", "budget": 2, "budget_reason": "only when budget is above the tier default"}],
 "seams": [{"name": "billing.split.split_bill", "path": "src/billing/split.py", "symbol": "split_bill",
            "signature": "def split_bill(total_cents: int, people: int) -> list[int]",
            "resources": []}],
 "boundaries": [{"id": "BD1", "rule": "R4", "seam": "billing.split.split_bill",
                 "args": {"total_cents": 10, "people": 0}, "expect": "ValueError"}],
 "open_questions": ["..."]}
```

- One rule per stated spec rule, never split; ids `R<n>`, unique.
- `risk` is the tier of the rule's own form (below); `budget` is at least 1, and above the tier's
  default only with a non-empty `budget_reason`.
- A seam's `signature` parses as one `def` or `class` line; `symbol` is the name in `path`
  (`Class.method` for a method).
- A seam's `resources` (required, a list of non-empty strings, may be empty) names the state its
  call reaches that another test process could also reach (a file at a fixed path, an environment
  variable, a database, a network service, a module- or process-level global or cache that
  persists between calls), as the spec or signature states it. `[]` says the seam is state-free:
  an audited claim, never a default. A doubt goes to `open_questions`, never into `resources`.
- A boundary names one rule and one seam; its `args` are keyed by that seam's parameter names
  (each a JSON literal) and supply the values one call takes together.
- A seam's `signature` keeps the spec's annotations. The return annotation and every stated clause
  about the output's type or shape join the `statement` of the rule describing the output; when
  no stated rule describes it, they join the highest-tier rule whose statement concerns that seam (the lowest id on a
  tie), whose `source` then also cites the signature. This is not a new rule, and not a split. A
  seam no rule concerns keeps its annotations in its stub signature only, which must fit the
  spec; no lost clause follows.
- `open_questions` are listed, never resolved; a question the spec's text or signature answers is
  not open.

### Tiers (Q2)

| Tier | The rule's form | Default budget |
|---|---|---|
| high | computes or conserves a value callers rely on (money, quantities, permissions, persisted data) | 2 |
| medium | a stated rejection of in-domain values, or an accepted boundary (a range or count rule) | 1 |
| low | a type or shape guard, or wiring | 1 |

The evaluator raises a tier only with a `risk_reason` the evaluation audit accepts.

## Tests: `write/r<n>.json`

```json
{"round": 1,
 "tests": [{"id": "T1", "rules": ["R1"], "kind": "property", "title": "shares sum to the total",
            "seam": "billing.split.split_bill", "given": "...", "when": "...", "then": ["..."],
            "anti_gaming": ["generated inputs defeat constants and lookups"], "boundaries": [],
            "test_file": "tests/test_split_properties.py", "test_name": "test_shares_sum_to_total",
            "stubs": [{"path": "src/billing/split.py", "symbol": "split_bill",
                       "signature": "def split_bill(total_cents: int, people: int) -> list[int]"}],
            "in_process": true, "resources": [], "isolation": "none", "serial_with": [],
            "tier": "every_change", "fixtures": [], "doubles": []}],
 "icaa_outcome": "VERIFIED_LOCAL", "icaa_open": [], "icaa_audits": 1, "evaluation_defects": [],
 "responses": [{"finding": "F2", "action": "fixed", "note": "..."}]}
```

- Required per row: `id`, `rules`, `kind` (`property`, `table`, `example`), `seam`, `given`, `when`,
  `then`, `anti_gaming` (non-empty on a row of a high-tier rule), `boundaries`, `test_file`,
  `test_name`, `stubs`, `in_process`. Optional: `title`, `resources`, `isolation` (`none`,
  `tmp_dir`, `own_process`), `serial_with`, `tier` (`every_change`, `checkpoint`), `fixtures`,
  `doubles`.
- Required at the top: `round`, `tests`, `icaa_outcome`, `icaa_open` (every critical and major
  finding of ICAA's last audit, unfixed or fixed after it, a fix marked
  `fixed after audit <n>, unaudited`), `icaa_audits` (how many `icaa-auditor` calls the author made),
  `evaluation_defects`. `responses` is required from round 2.

### Format and coverage (`lt_formats.py`)

- Every rule appears in some row's `rules`; no rule has more rows than its `budget` (a row counts
  toward every rule it lists).
- `T<k>` ids are unique and never reuse an id cut in an earlier round; `test_file::test_name` is
  unique; no `test_file` holds more than 10 rows; no stub path is a file pytest collects.
- A shared stub has one signature; a stub at a seam's `path` and `symbol` has the seam's signature;
  `seam` names an evaluation seam.
- Every boundary is claimed by some row's `boundaries`; the claiming row lists the boundary's rule
  and a stub at the boundary's seam.
- From round 2, every critical, major or redundant finding of the previous audit has a `responses`
  entry (`fixed`, `cut`, `merged`, `disputed`); a `cut` finding's test is absent.

### ICAA outcome (checked first)

| `icaa_outcome` | `advance` |
|---|---|
| `VERIFIED_LOCAL`, `READY_FOR_PR_REVIEW` with empty `icaa_open` | runs the gate |
| `VERIFIED_LOCAL`, `READY_FOR_PR_REVIEW` with a non-empty `icaa_open` | refusal: a verified outcome leaves no open finding |
| `VERIFIED_LOCAL`, `READY_FOR_PR_REVIEW` with `icaa_audits` 0 | refusal: a verified outcome needs an audit |
| `INCOMPLETE`, `BLOCKED`, `FAILED` | refusal; the next attempt reads `icaa_open` |
| `WRITER_COLLISION` | BLOCKED at once |
| missing or another value | refusal: an invalid file |

A non-empty `evaluation_defects` (for example a wrong seam signature) BLOCKs the run whatever the
outcome, checked right after `WRITER_COLLISION`; v1 has no reopen of the evaluation. `icaa_open` and
`evaluation_defects` are lists of non-empty strings.

## The gate

`advance` on a write file runs in order and stops at the first group that fails: ICAA outcome and
formats, the source checks (boundaries, then Hypothesis), the stub check, the red check of every
test under the profile guard. The author's own `gate` runs the same groups without the ICAA outcome
(the author runs it before its own ICAA review ends); it writes evidence records but never
`state.json`.

### Boundary binding (`lt_source_checks.py`)

For a boundary claimed by a row, the check finds, in the row's test function, each call to the
boundary seam's symbol (its last dotted part, as a name or attribute) and maps the seam's parameters
to the call's arguments by position or keyword (`self`/`cls` skipped for a method). The boundary is
**bound** when one call's arguments supply all its `args` jointly:

- a literal argument equals its value (types kept: `True` is not `1`; tuples equal lists);
- the arguments that are test parameters take their values together from **one row** of one
  `pytest.mark.parametrize` (rows of stacked `parametrize` decorators combine as pytest's product
  does) or from **one** `@example(...)` (positional arguments mapped onto the parameters `@given`
  fills, keyword arguments by name). A `property` row claims a boundary only this way.

When no call to the symbol is found, or the call passes `*`/`**` or another expression, the check
falls back to **presence**: every boundary value appears as a literal in the test function's
decorators or body. A presence binding is recorded in the gate evidence for the auditor, who checks
it as a major item. Anything else is refused: `boundary BD<k>: value not found in <test>`.

### Hypothesis settings: an allow-list (`lt_source_checks.py`)

**Scope:** every file pytest can load for the run's tests, plus every `.py` file created or changed
since `init`'s base commit (`git diff --name-only <base>` and untracked files not ignored, the run
folder excluded), stub files included:
- every `conftest.py` from each test file's folder up to the project root;
- every non-test `.py` file under each test file's folder (support modules, `__init__.py`);
- every project module named by `pytest_plugins` in an in-scope file, or by `-p` in the pytest
  configuration (`pytest.ini`, `pyproject.toml` `[tool.pytest.ini_options]` or `[tool.pytest]`,
  `setup.cfg` `[tool:pytest]`, `tox.ini` `[pytest]`), resolved against the project root and the
  configured `pythonpath`.

**The root conftest** is `conftest.py` in the deepest folder holding every row's test file. Every
other conftest, a project-root one included, is ordinary scope.

**Permitted Hypothesis access, and nothing else:**
- `from hypothesis import ...` of names in `given`, `example`, `assume`, `note`, `event`, `target`;
- `from hypothesis import strategies as st`, `import hypothesis.strategies as st` (any alias),
  `from hypothesis.strategies import ...`;
- in the root conftest only, also `from hypothesis import settings, Phase` and, at module level,
  exactly this pair (any profile name, the same in both; keywords in any order):

```python
settings.register_profile(
    "lean",
    derandomize=True,
    database=None,
    deadline=None,
    phases=[Phase.explicit, Phase.reuse, Phase.generate, Phase.target, Phase.shrink],
)
settings.load_profile("lean")
```

The pair is required when any row is a `property`. Refused anywhere in scope: a bare
`import hypothesis` or `from hypothesis import *`; any other imported Hypothesis name; any other use
of `settings` or `Phase` in the root conftest, a local binding of either there included (a class,
function, argument, alias, assignment, or the name imported from another module); an attribute
named `settings` or `Phase`, or starting with `_`, reached from a name bound to Hypothesis
(`st._internal...`, `given.settings`); any name, attribute or string holding `_hypothesis`; a dunder attribute
(`x.__globals__`, `x.__dict__`, ...); a call of `getattr`, `setattr`, `delattr`, `vars`, `globals`,
`locals`, `__import__`, `eval`, `exec` or `compile`; importing `importlib`; `sys.modules`; a
`hypothesis` token in the configuration's `addopts`. In a test file, an argument of `@given` whose
only strategy is `just(x)` or `sampled_from` of one literal value is refused (resolved through a
module-level name). Narrower strategies (tight ranges, a few literals) are the auditor's major
"vacuous or too-narrow property", not a script guarantee.

**The profile guard** (`scripts/guard/lt_profile_guard.py`). The static list refuses the known
patterns early; it cannot be complete against Python (`inspect.getmembers`, a rebound `getattr`,
`pkgutil.resolve_name` reach `settings` past any list). The guarantee is the guard. The gate first
computes the lean baseline, the lean profile's material values on `settings.default` as
Hypothesis sets it at import (`default`, or `ci` under a CI variable: what the root pair builds
on), in the project's interpreter with the tests' own import resolution but outside the project
(`-P`, cwd the guard folder) and with no pytest, conftest or plugin loaded, so none of those
redefines "lean"; a Hypothesis entry-point plugin of the environment is loaded on both sides.
`init` refuses an interpreter that cannot compute it. It then loads the guard into every red check (`-p
lt_profile_guard` added to `PYTEST_ADDOPTS`, its folder on `PYTHONPATH`, the baseline in
`LT_GUARD_LEAN`, the log folder in `LT_GUARD_LOG`). The guard wraps Hypothesis's run seam
(`hypothesis.core.StateForActualGivenExecution`, pinned 6.148.7), which receives the settings a
run really uses, so it checks every Hypothesis run of every test, table rows included, whatever
the pytest item shows. It compares those settings with the baseline on `backend`, `database`,
`deadline`, `derandomize`, `max_examples`, `phases`, `suppress_health_check`,
`stateful_step_count` and `report_multiple_bugs`, with its values and its measuring function
bound when the seam is wrapped.
A difference raises `ProfileViolation`, which the red judge counts as not red. Each run is logged
to `evidence/guard/<label>/` with its node, problems, the guard's file and the baseline it used.
A test the gate reran is a gate error, and a red record of it is deleted so the same files are
rerun under the guard, when it has a line with problems, from another guard file or against
another baseline, when the log is unreadable, or, for a property, when it has no line at all
(the plugin unregistered or never loaded). An unavailable baseline fails the gate. The static
list also refuses, in scope, a string, import or name naming the guard or its environment
(`lt_profile_guard` anywhere in it, `LT_GUARD` as its prefix), and anywhere on a folder pytest
imports from first (the project, its `pythonpath`, a test file's folder) a module
named `lt_profile_guard`. Known limits: the guard and the test share a process, so test code that
rebinds the seam again, or detaches the plugin and forges a full log line, through dynamic access
defeats it; that code is in the test source, and the auditor's cheat search treats it as
critical. A profile loaded after a test module is imported (inside a test body, or by a hook
after collection) does not reach that module's runs: `@given` captures `settings.default` when it
decorates, and the guard checks the settings the run really uses.

Why the profile: derandomized examples make the red check, pass 2's BASELINE and its kill logs
reproducible; `deadline=None` stops timing flakes under Gremlins load; dropping `explain` avoids
tracing each failure under coverage contexts. Derandomized draws are reproducible, not stable:
the seed hashes the test's name, body and signature (decorators and comments stripped), so any
edit of its name, body or strategies draws other inputs, and no gate can see before the code
exists which draws a kill needs. A kill of a wrong algorithm, type or shape, cap or early return
therefore counts only through an explicit example or a table row ("How a cheat's kills count",
below); the gate runs the lean profile alone (item 6 of the
2026-12-12 review, decided by an evaluator-auditor pair: no explicit-only gate run).
`database=None` does not keep `.hypothesis/` out of the project: a failing run still writes
`.hypothesis/patches/` and `.hypothesis/constants/`. The
human ignores `.hypothesis/` in the target's `.gitignore`; pass 2 never copies it into a Gremlins
mirror.

### Stub and red checks

Reused from testing-forces unchanged: `tf_code_checks.stub_check` and the red judge
(testing-forces `references/schema.md`, "The red check"). A test calling a function stub is red
only on that stub's `NotImplementedError`; a failure raised inside Hypothesis (an ExceptionGroup,
`Flaky`, a health check) is not red. Each test runs in its own pytest process; its record
`evidence/red/T<k>.json` is keyed on the test file, its stubs, its conftests, its support modules
and its projected contract entry, so an unchanged test is never rerun (`--full` overrides). The gate
runs the checks concurrently through `run_red_checks` with each projected row's `forces.parallel`.
`evidence/gate-r<n>.json` holds `selected`, `reused`, `workers`, `seconds`, `boundaries`
(`BD<k>` → test and `joint` or `presence`) and `errors`.

## Audit: `evaluation/r<n>.audit.json`, `audit/r<n>.audit.json`

```json
{"round": 1, "target_sha256": "<lt_run.py digest>", "verdict": "ISSUES",
 "findings": [{"id": "F1", "severity": "redundant", "rule": "R2", "test": "T3", "covered_by": ["T1"],
               "issue": "...", "evidence": "test line or cheat sketch"}]}
```

- `target_sha256` is `lt_run.py digest` at audit time. For an evaluation it hashes the evaluation
  file; for tests it hashes the write file, the accepted evaluation and, for every row, the test
  file, its stubs, its conftests and its support modules. A changed helper makes the audit stale.
  Every file is hashed with CRLF read as LF (as is `spec_sha256`), so git's line-ending rewrite on
  commit or checkout never changes a recorded digest; any other byte change does.
- `verdict` is `ISSUES` exactly when a finding is critical, major or redundant.
- A `redundant` finding names its `test` and a non-empty `covered_by` of existing tests; an
  evaluation audit has none.

### Severities

- **critical:** a cheat or broken implementation passes every test of a high rule (evidence: a
  code sketch; how kills count is below); a rule lost; a lost clause of a
  high rule; a test asserting what the spec contradicts. A **lost clause** is a clause of a
  rule's statement, its output type or shape included, that none of the rule's own tests
  asserts, or that the evaluation parks as an open question although the spec's text,
  signature or annotations answer it.
- **major:** an invented rule; a vacuous or too-narrow property; properties leaving the output
  undetermined with no example pin; a lost clause of a medium or low rule; nondeterminism; a stub
  signature not fitting the spec; coupling to the implementation; a passing cheat on a medium or
  low rule (kills counted as below); a `presence` boundary binding
  that does not run the boundary; in `audit-evaluation`, a wrong tier, a missing seam or boundary
  (a meeting of rules the spec decides included), a split or merged rule, a wrong boundary
  literal, a seam `resources` that misses a shared state the spec or signature names or names
  one they do not; in `audit-tests`, a test or fixture touching shared state its row's projected
  `resources` lack; in `audit-resources`, a seam or test whose `resources` misses a shared state
  its evidence sources show (a fixed path outside `tmp_path`, `os.environ` written without
  `monkeypatch`, a module global or cache, a database, network or port), a resource no source
  shows, or `evidence` that does not support its claim.
- **redundant:** a test, row or property proving nothing beyond the tests in `covered_by`, or
  assertions or anti-gaming beyond its rule, shown by the plausible wrong implementations the
  auditor tried, each failing a `covered_by` row (a kill counted as "How a cheat's kills count"
  says); a row that alone fails one of them is not redundant. Holds the loop like major (Q3); the
  author cuts, merges or disputes it, and coverage never lets a cut drop a rule's last test or a
  boundary.
- **minor:** never holds the loop.

**How a cheat's kills count.** Against a constant, a lookup of the example rows or a special case
on test inputs, a property's generated draws count: they defeat those under any seed. Against every
other plausible wrong implementation (a wrong algorithm; the right values in the wrong type or
shape; an answer capped or changed beyond the largest tested input; an early return that skips a
rejection) only explicit examples and table rows count, since generated draws change with any edit
of the test (above, "Why the profile") and nothing records which ran. A wrong branch is plausible
when it is keyed on a value or condition the spec, the signature or a natural algorithm names (a
spec special case, a type, `None` or a falsy value, zero or one, a size or overflow limit), and
arbitrary when keyed on an in-domain value nothing names; an arbitrary branch off the test inputs
is neither a cheat nor a broken implementation, and an answer changed beyond the largest tested
input counts only at such a named limit. A branch keyed on a named value is plausible even when a
test input has that value; "a special case on test inputs" means a branch on an arbitrary test
input. The same test of plausibility decides redundancy. Why: no finite set of rows kills every
arbitrary branch, so without this line no tests audit could close (2026-12-12 review fixes). A
cheat is judged as one kind, never stacked: one that combines a lookup or special case on test
inputs with another wrong implementation is judged as that other implementation alone, as if the
lookup were absent.

## `test_contract.json` (DONE only)

```json
{"schema": "lean-tests/1", "run_id": "...",
 "component": {"name": "billing.split", "spec": "spec.md", "spec_sha256": "..."},
 "rules": ["<accepted rules>"], "seams": ["..."], "boundaries": ["..."], "open_questions": ["..."],
 "test_deps": {"hypothesis": "6.148.7"},
 "mutation_tool": {"name": "pytest-gremlins", "min_version": "1.15.1"},
 "tests": [{"<every required row field>": "...", "risk": "high", "behaviour": "R1",
            "forces": {"incremental": {"tier": "every_change", "impact_note": ""},
                       "parallel": {"resources": [], "isolation": "none", "serial_with": [],
                                    "determined_by": "lean evaluation"}}}]}
```

A row is projected by `lt_contract.project_row`: `risk` is the highest tier of its rules,
`behaviour` its first rule, `forces` built from its optional `tier`, `resources`, `isolation` and
`serial_with`, which leave the row. `tier`, `isolation` and `serial_with` default to
`every_change`, `none` and `[]`. `forces.parallel.resources` has no default: it is the sorted,
de-duplicated union of the row's own `resources` (shared state the test itself introduces) and the
`resources` of its `seam` and of every evaluation seam one of its stubs sits at (same `path` and
`symbol`). Every `forces.parallel` carries `"determined_by": "lean evaluation"`, so pass 2 tells
this audited determination from a contract made before seams carried `resources`. An accepted
evaluation with a seam lacking `resources` never projects: `project_row` raises
`UndeterminedSeamResources` and the gate reports it as an error naming the seam (in WRITE, re-run
EVALUATE; a DONE run made before seams carried `resources` is upgraded by `amend-parallel`,
"Parallel amendment" below).
A row whose resources are empty with isolation `none` may run beside other tests; one with a
resource and isolation `none` runs alone. No
`expected_kills` or `no_kill_reason` (ruling 1); no `forces.mutation` or `forces.improvement`. The
gate keys red records on the same projection, so DONE reuses them. `component.name` is the first
seam's module (its name without the last part).

### The Hypothesis pin (Q4)

`init` refuses, and DONE re-checks, unless the target pins `hypothesis==<the interpreter's
version>` in one of:
- `pyproject.toml` `[dependency-groups].<any group>` (no `[project]` table needed);
- `pyproject.toml` `[project.optional-dependencies].<any extra>`;
- a `requirements*dev*.txt` file in the project root, one line.

The requirement is exactly `hypothesis==<version>` (spaces allowed around `==`; no extras, markers
or other operators). The human adds it before `init`, for example
`[dependency-groups]` `dev = ["hypothesis==6.148.7"]`.

## Parallel amendment: `amend/r<n>.json`

A DONE run whose contract has a test without `forces.parallel.determined_by` (made before seams
carried `resources`) makes pass 2 run every test serially. `amend-parallel` upgrades it without
touching a test or a red check:

```json
{"round": 1,
 "seams": [{"name": "billing.split.split_bill", "resources": [], "evidence": "spec ...; code src/billing/split.py:3-20"}],
 "tests": [{"id": "T1", "resources": [], "evidence": "tests/test_split_properties.py; tests/conftest.py"}]}
```

- `seams` lists every seam of the accepted evaluation once; `tests` lists every row of the last
  write round once. A missing, unknown or repeated name or id, a `resources` that is not a list of
  non-empty strings, an empty `evidence` and an unknown field are errors (`check amendment`,
  which refuses a run with no accepted evaluation).
- A seam's `resources` has the "Evaluation" meaning. Its sources are the spec, the signature and,
  where the code at `path` is no longer a stub, that code and what it calls, including every
  module the disk contract's stubs name.
- A test's `resources` holds the shared state the test itself introduces: its test file, fixtures,
  conftests and support modules. Why tests are included: `determined_by` vouches for the union of
  seam and row resources, and a pre-R4 tests audit never looked for row state.
- `[]` is a claim the audit checks, never a default.
- The audit `amend/r<n>.audit.json` (`audit-resources`) has the "Audit" format, as an evaluation
  audit: no test ids, no redundant findings; `target_sha256` is `digest` in AMEND, the amendment
  file's hash. Its major findings are under "Severities".
- On a CLEAN audit, `lt_contract.amend_contract` merges the amendment into copies of the accepted
  evaluation and rows (never written back) and projects them with `build_contract`. **Drift
  check:** without seam `resources`, `forces.parallel.resources` and `determined_by`, and ignoring
  each entry's `stubs`, the projection must equal the disk contract, test order included, and
  each disk entry's `stubs` must hold every stub of its projected entry. A human may widen the
  stubs pass 2 mutates, never drop one the red check ran against; any other difference blocks.
  **Rebuild:** the disk contract with the projection's seams and each entry's `forces.parallel`
  recomputed by `lt_contract.parallel_determination` over the entry's disk stubs, the function
  `project_row` uses. The old bytes go to `amend/test_contract.before.json`, written once and
  atomically and never overwritten (a second `advance` after a crash keeps the first copy); red
  records' `contract_entry` match that copy, never the new contract.
- An amendment never writes `evaluation/`, `write/`, `audit/` or `evidence/red`, the gate files,
  or a project file, and never moves `state.round`, `attempt`, `evaluation`, `ended` or `cut`; at
  DONE `digest` prints the tests digest as before.

## States, caps and ledger

```
INIT(health, pin, base) -> EVALUATE(r1..10) -> WRITE(r1) -> AUDIT(r1) -CLEAN-> final gate + pin -> DONE
                                                ^  | refusal: attempt+1    | ISSUES
                                                +--+                       v
                                            WRITE(r2..10, fix-tests) -> AUDIT -CLEAN-> ... -> DONE
round cap, refusal cap, evaluation_defects, WRITER_COLLISION, failed final gate or pin -> BLOCKED
DONE -amend-parallel-> AMEND(r1..10) -CLEAN+drift ok-> DONE (contract rebuilt)
```

- `amend-parallel` is accepted on a DONE run whose contract has a test without `determined_by`,
  unless an earlier amendment ended blocked; otherwise it exits 1 and changes nothing. In AMEND,
  `status` hands out `lt-evaluator` (`determine-resources`, `LT_ITEM: parallel`), then
  `lt-auditor` (`audit-resources`). The amendment keeps its own round and attempt in
  `state.amendment`: `AMEND_ROUNDS = 10`, `REFUSALS = 10` attempts per round, refusals as in
  EVALUATE (an invalid amendment with its audit, an invalid or stale audit alone).
- **Blocked amendment:** the round cap, the refusal cap, a failed drift check, a contract on disk
  that is not a JSON object, or `block` in AMEND
  return the run to DONE with the reason in `state.amendment`, exit 1, and leave
  `test_contract.json` byte-identical with no before-copy. `status` prints it, and
  `amend-parallel` refuses from then on: the cap is the human's. The DONE contract stays valid;
  pass 2 runs its tests serially.

- `EVAL_ROUNDS = 10` (ten rounds before the spec itself is suspected), `AUTHOR_ROUNDS = 10`
  (one write, nine fixes), `REFUSALS = 10` attempts per round: a tenth refusal in one round
  BLOCKs, and a round's attempts carry from its WRITE into its AUDIT.
  A refusal is an invalid or stale file, a failed gate, or a non-verified ICAA outcome; an
  unreadable evaluation is refused with its audit; the refused file is renamed
  `*.refused-<a>.json` and the next agent reads `state.json` `last_refusal`.
- **Health (init):** the interpreter runs `-m pytest --version`, a `--collect-only -q` of a
  temporary one-test project (every autoloaded plugin loads), and `import hypothesis` (its version
  is recorded). The project must be a git work tree; its `HEAD` is the base commit.
- **Ledger:** `status` alone names agents. The first `status` of a (task, round, attempt) appends
  one line to `evidence/ledger.jsonl`; repeated calls reprint the same hand-out. `advance`, on
  reading a write file, appends its `icaa_audits`. `status` and DONE print elapsed minutes (from
  `init` to DONE or BLOCKED, which stop the clock, or to now while the run is live) and
  agents handed out (hand-outs plus ICAA audits) against 30 minutes and 10 agents: acceptance
  measures, never a stop.

Commands: `init <run-id> --spec <path> [--python <interp>]`, `status`, `advance`,
`check <evaluation|write|audit|amendment> <file>`, `digest`, `gate` (author; writes no state),
`amend-parallel` (DONE only), `block "<reason>"`; options `--run <folder>` and `--full` before the
command.
