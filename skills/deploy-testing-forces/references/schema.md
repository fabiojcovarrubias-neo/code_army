# deploy-testing-forces: run files, checks and caps

The owner of every format, check and cap of a lean run: `scripts/lt_run.py` enforces it, agents read
it. Design: `writing-lean-tests` revision 3, audit 3's findings settled here (owner rulings of
2026-12-11; decisions Q1–Q5).

## Run folder: `<project>/.lean_tests/<run-id>/`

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
| `kept/stubs/<path>`, `kept/rows.json`, `kept/expectations.json` | `lt_run.py` at DONE; `lt_repair.py` at an accepted improvement | the stubs and expectations a repair is checked against ("Repair one test") |
| `repair/r<n>.json`, `repair/r<n>.design*`, `repair/r<n>/before/`, `repair/r<n>/refused/` | `lt-author`; `lt_repair.py` | one repair round: the author's file, the design, the snapshot, what a refused round wrote |
| `amend/test_contract.before.json` | `lt_amend.py`, once, at an accepted amendment | the contract's bytes before the amendment |
| `state.json` `amendment` | `lt_amend.py`, saved through `lt_run.py` | the amendment's round, attempt and last refusal; then its accepted and audit files, contract sha256 before and after and widened ids, or its block reason |

## Evaluation: `evaluation/r<n>.json`

```json
{"round": 1,
 "rules": [{"id": "R1", "statement": "...", "source": "spec rule 1, quoted", "risk": "high",
            "risk_reason": "...", "budget": 2, "budget_reason": "only when budget is above the tier default"}],
 "seams": [{"name": "billing.split.split_bill", "path": "src/billing/split.py", "symbol": "split_bill",
            "signature": "def split_bill(total_cents: int, people: int) -> list[int]", "resources": []}],
 "boundaries": [{"id": "BD1", "rule": "R4", "seam": "billing.split.split_bill",
                 "args": {"total_cents": 10, "people": 0}, "expect": "ValueError"}], "open_questions": ["..."]}
```

- One rule per stated spec rule, never split; ids `R<n>`, unique.
- `risk` is the tier of the rule's own form (below); `budget` is at least 1, and above the tier's
  default only with a non-empty `budget_reason`.
- A seam's `signature` parses as one `def` or `class` line; `symbol` is the name in `path`
  (`Class.method` for a method).
- A seam's `resources` (required, a list of non-empty strings, may be empty) names the state its
  call reaches that another test process could also reach (a file at a fixed path, an environment
  variable, a database, a network service, a module- or process-level global or cache that persists
  between calls), as the spec or signature states it. `[]` says the seam is state-free: an audited
  claim, never a default. A doubt goes to `open_questions`, never into `resources`.
- A boundary names one rule and one seam; its `args` are keyed by that seam's parameter names (each
  a JSON literal) and supply the values one call takes together.
- A seam's `signature` keeps the spec's annotations. The return annotation and every stated clause
  about the output's type or shape join the `statement` of the rule describing the output; when no
  stated rule describes it, they join the highest-tier rule whose statement concerns that seam (the
  lowest id on a tie), whose `source` then also cites the signature. This is not a new rule, and not
  a split. A seam no rule concerns keeps its annotations in its stub signature only, which must fit
  the spec; no lost clause follows.
- `open_questions` are listed, never resolved; one the spec's text or signature answers is not open.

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
  `then`, `anti_gaming` (non-empty on a high-tier rule's row), `boundaries`, `test_file`,
  `test_name`, `stubs`, `in_process`. Optional: `title`, `resources`, `isolation` (`none`,
  `tmp_dir`, `own_process`), `serial_with`, `tier` (`every_change`, `checkpoint`), `fixtures`,
  `doubles`.
- Required at the top: `round`, `tests`, `icaa_outcome`, `icaa_open` (every critical and major
  finding of ICAA's last audit, unfixed or fixed after it, a fix marked
  `fixed after audit <n>, unaudited`), `icaa_audits` (how many `icaa-auditor` calls the author
  made), `evaluation_defects`. `responses` is required from round 2.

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
(run before the author's own ICAA review ends); it writes evidence records, never `state.json`.

### Boundary binding (`lt_boundaries.py`)

For a boundary claimed by a row, the check finds, in the row's test function, each call to the
boundary seam's symbol (its last dotted part, as a name or attribute) and maps the seam's parameters
to the call's arguments by position or keyword (`self`/`cls` skipped for a method). The boundary is
**bound** when one call's arguments supply all its `args` jointly:

- a literal argument equals its value (types kept: `True` is not `1`; tuples equal lists);
- the arguments that are test parameters take their values together from **one row** of one
  `pytest.mark.parametrize` (rows of stacked `parametrize` decorators combine as pytest's product
  does) or from **one** `@example(...)` (positional arguments mapped onto the parameters `@given`
  fills, keyword arguments by name). A `property` row claims a boundary only this way;
- a `HookEvent` argument also as exactly `read_event(json.dumps(<dict literal>).encode("utf-8"))`,
  if this file imports `read_event` (from `host_events`) and `json` once each, plainly, only calls
  them, binds no `host_events` package, imports or uses no reflection, and holds no string
  containing the `host_events` path or with a `.`-separated part `json` or `read_event` (a patch
  target such as `"json.dumps"`); a last `json` after a part that is non-empty, not the test
  module's name and free of `{}%$` is a file name's extension (`run.json`), not counted. Nothing
  else unwraps.

When no call to the symbol is found, or the call passes `*`/`**` or another expression, the check
falls back to **presence**: every boundary value appears as a literal in the test function's
decorators or body. A presence binding is recorded in the gate evidence for the auditor, who checks
it as a major item. Anything else is refused: `boundary BD<k>: value not found in <test>`.

### Hypothesis settings: an allow-list (`lt_source_checks.py`)

**Scope:** every file pytest can load for the run's tests, plus every `.py` file created or changed
since `init`'s base commit (`git diff --name-only <base>` and untracked files not ignored, the run
folder excluded), stub files included. Pytest can load, and the list grades whole:
- each row's test file;
- every `conftest.py` from each test file's folder up to the project root;
- every non-test `.py` file under each test file's folder (support modules, `__init__.py`);
- every project module named by `pytest_plugins` in an in-scope file, or by `-p` in the pytest
  configuration (`pytest.ini`, `pyproject.toml` `[tool.pytest.ini_options]` or `[tool.pytest]`,
  `setup.cfg` `[tool:pytest]`, `tox.ini` `[pytest]`), resolved against the project root and the
  configured `pythonpath`.

Any other changed file not named as pytest collects (`test_*.py`, `*_test.py`, `conftest.py`) is
production code, compared with its text at the base (the raw blob,
`git cat-file blob <base>:<path>`, read with Python's newlines). The statements a run writes there
are addable: imports, docstrings, `__all__ =` or `+=` a list or tuple of strings,
`if TYPE_CHECKING:` blocks of imports, and stub functions and classes by the stub rule of "Stub and
red checks", none holding a call, lambda or walrus outside a stub function's own body. When the two
syntax trees are equal with every addable statement left out of both, every addable statement of the
base keeps its block, its place among that block's other statements and its kind (an import its
module, a stub its name), in order (a new statement may share an old one's kind, as a second import
of a module does), and every name it binds with the same source (an import's module and name, a
plain `import a.b` binding `a` to module `a`, and each part of its module path, which a package's
`__init__` binds to its submodules; a stub function's whole definition; a stub class's decorators,
bases, keywords and body other than its methods; a docstring statement `__doc__`), and no added or
edited statement applies a decorator, base or class keyword naming a name the base text holds,
imports the module itself (its name in an import's path or names, or `from . import`), binds a name
holding a double underscore other than `__all__` (`__len__`, `__doc__`: Python reads a special name
unnamed; `__x`, `_C__x`: it mangles a private one), or binds anew a name the base text binds, uses
or reads as an attribute (a star import binds any; a module-path name every base binding of which is
that same module excepted), and the file holds no refused star import (whose names no use could be
refused by), only the file's addable statements that the base text does not hold are graded, an
edited one whole: the module's older code is the project's, not the run's, so a stub added to an
existing module is not refused for that module's own `getattr` or `super().__init__`. In them, a use
of a name bound through an imported name refused below (Hypothesis beyond the list, `importlib`,
`sys.modules`, the profile guard; each name of an import judged alone) is also refused, since an
older import is not graded. Any other change (code added or rewritten, an addable statement moved,
reordered or deleted, code revived by deleting lines, a binding that changes what an older name
holds), a file with no base text, or a base text that does not parse grades the whole file, and its
refusals end with `<file>: changed beyond stubs, imports, docstrings and `__all__` since the base,
so the whole file is graded`. Older code that reaches Hypothesis by string (`globals()["given"]`),
through its own helpers (an attribute, subscript or operator in an added statement reading an older
object included) or from another module, enumerating the module's own namespace
(`globals().values()`, `vars()`, `dir()`), which reaches an added object without naming it, a name a
builtin or library reads by protocol under a name that is not special (`keys` for `dict(x)`, an
Enum's `_missing_`, an inherited hook such as `run`), and the code an added import runs, are beyond
this check; the profile guard covers them. A PEP 263 coding declaration is not honoured: the check
reads both texts as UTF-8, so code hidden by another encoding is also beyond it.

**The root conftest** is `conftest.py` in the deepest folder holding every row's test file. Every
other conftest, a project-root one included, is ordinary scope.

**Permitted Hypothesis access, and nothing else:**
- `from hypothesis import ...` of names in `given`, `example`, `assume`, `note`, `event`, `target`;
- `from hypothesis import strategies as st`, `import hypothesis.strategies as st` (any alias),
  `from hypothesis.strategies import ...`;
- in the root conftest only, also `from hypothesis import settings, Phase` and, at module level,
  exactly this pair (any profile name, the same in both; keywords in any order):

```python
settings.register_profile("lean", derandomize=True, database=None, deadline=None,
                          phases=[Phase.explicit, Phase.reuse, Phase.generate, Phase.target, Phase.shrink])
settings.load_profile("lean")
```

The pair is required when any row is a `property`. Refused anywhere in scope: a bare
`import hypothesis` or `from hypothesis import *`; any other imported Hypothesis name; any other use
of `settings` or `Phase` in the root conftest, a local binding of either there included (a class,
function, argument, alias, assignment, or the name imported from another module); an attribute named
`settings` or `Phase`, or starting with `_`, reached from a name bound to Hypothesis
(`st._internal...`, `given.settings`); any name, attribute or string holding `_hypothesis`; a dunder
attribute (`x.__globals__`, `x.__dict__`, ...); a call of `getattr`, `setattr`, `delattr`, `vars`,
`globals`, `locals`, `__import__`, `eval`, `exec` or `compile`; importing `importlib`;
`sys.modules`; a `hypothesis` token in the configuration's `addopts`. In a test file, an argument of
`@given` whose only strategy is `just(x)` or `sampled_from` of one literal value is refused
(resolved through a module-level name). Narrower strategies (tight ranges, a few literals) are the
auditor's major "vacuous or too-narrow property", not a script guarantee.

**The profile guard** (`scripts/guard/lt_profile_guard.py`). The static list refuses the known
patterns early; it cannot be complete against Python (`inspect.getmembers`, a rebound `getattr`,
`pkgutil.resolve_name` reach `settings` past any list). The guarantee is the guard. The gate first
computes the lean baseline, the lean profile's material values on `settings.default` as Hypothesis
sets it at import (`default`, or `ci` under a CI variable: what the root pair builds on), in the
project's interpreter with the tests' own import resolution but outside the project (`-P`, cwd the
guard folder) and with no pytest, conftest or plugin loaded, so none of those redefines "lean"; a
Hypothesis entry-point plugin of the environment is loaded on both sides. `init` refuses an
interpreter that cannot compute it. It then loads the guard into every red check
(`-p lt_profile_guard` added to `PYTEST_ADDOPTS`, its folder on `PYTHONPATH`, the baseline in
`LT_GUARD_LEAN`, the log folder in `LT_GUARD_LOG`). The guard wraps Hypothesis's run seam
(`hypothesis.core.StateForActualGivenExecution`, pinned 6.148.7), which receives the settings a run
really uses, so it checks every Hypothesis run of every test, table rows included, whatever the
pytest item shows. It compares those settings with the baseline on `backend`, `database`,
`deadline`, `derandomize`, `max_examples`, `phases`, `suppress_health_check`, `stateful_step_count`
and `report_multiple_bugs`, with its values and its measuring function bound when the seam is
wrapped. A difference raises `ProfileViolation`, which the red judge counts as not red. Each run is
logged to `evidence/guard/<label>/` with its node, problems, the guard's file and the baseline it
used. A test the gate reran is a gate error, and a red record of it is deleted so the same files are
rerun under the guard, when it has a line with problems, from another guard file or against another
baseline, when the log is unreadable, or, for a property, when it has no line at all (the plugin
unregistered or never loaded). An unavailable baseline fails the gate. The static list also refuses,
in scope, a string, import or name naming the guard or its environment (`lt_profile_guard` anywhere
in it, `LT_GUARD` as its prefix), and anywhere on a folder pytest imports from first (the project,
its `pythonpath`, a test file's folder) a module named `lt_profile_guard`. Known limits: the guard
and the test share a process, so test code that rebinds the seam again, or detaches the plugin and
forges a full log line, through dynamic access defeats it; that code is in the test source, and the
auditor's cheat search treats it as critical. A profile loaded after a test module is imported
(inside a test body, or by a hook after collection) does not reach that module's runs: `@given`
captures `settings.default` when it decorates, and the guard checks the settings the run uses.

Why the profile: derandomized examples make the red check, pass 2's BASELINE and its kill logs
reproducible; `deadline=None` stops timing flakes under Gremlins load; dropping `explain` avoids
tracing each failure under coverage contexts. Derandomized draws are reproducible, not stable: the
seed hashes the test's name, body and signature (decorators and comments stripped), so any edit of
its name, body or strategies draws other inputs, and no gate can see before the code exists which
draws a kill needs. A kill of a wrong algorithm, type or shape, cap or early return therefore counts
only through an explicit example or a table row ("How a cheat's kills count", below); the gate runs
the lean profile alone (2026-12-12 review item 6, an evaluator-auditor pair's decision: no
explicit-only gate run). `database=None` does not keep `.hypothesis/` out of the project: a failing
run still writes `.hypothesis/patches/` and `.hypothesis/constants/`. The human ignores
`.hypothesis/` in the target's `.gitignore`; pass 2 never copies it into a Gremlins mirror.

### Stub and red checks

Reused from testing-forces unchanged: `tf_code_checks.stub_check` and the red judge (testing-forces
`references/schema.md`, "The red check"). A test calling a function stub is red only on that stub's
`NotImplementedError`; a failure raised inside Hypothesis (an ExceptionGroup, `Flaky`, a health
check) is not red. Each test runs in its own pytest process; its record `evidence/red/T<k>.json` is
keyed on the test file, its stubs, its conftests, its support modules and its projected contract
entry, so an unchanged test is never rerun (`--full` overrides). The gate runs the checks
concurrently through `run_red_checks` with each projected row's `forces.parallel`.
`evidence/gate-r<n>.json` holds `selected`, `reused`, `workers`, `seconds`, `boundaries` (`BD<k>` →
test and `joint` or `presence`) and `errors`.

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

- **critical:** a cheat or broken implementation passes every test of a high rule (evidence: a code
  sketch; how kills count is below); a rule lost; a lost clause of a high rule; a test asserting
  what the spec contradicts. A **lost clause** is a clause of a rule's statement, its output type or
  shape included, that none of the rule's own tests asserts, or that the evaluation parks as an open
  question although the spec's text, signature or annotations answer it.
- **major:** an invented rule; a vacuous or too-narrow property; properties leaving the output
  undetermined with no example pin; a lost clause of a medium or low rule; nondeterminism; a stub
  signature not fitting the spec; coupling to the implementation; a passing cheat on a medium or low
  rule (kills counted as below); a `presence` boundary binding that does not run the boundary; in
  `audit-evaluation`, a wrong tier, a missing seam or boundary (a meeting of rules the spec decides
  included), a split or merged rule, a wrong boundary literal, a seam `resources` that misses a
  shared state the spec or signature names or names one they do not; in `audit-tests`, a test or
  fixture touching shared state its row's projected `resources` lack; in `audit-resources`, a seam
  or test whose `resources` misses a shared state its evidence sources show (a fixed path outside
  `tmp_path`, `os.environ` written without `monkeypatch`, a module global or cache, a database,
  network or port), a resource no source shows, or `evidence` that does not support its claim.
- **redundant:** a test, row or property proving nothing beyond the tests in `covered_by`, or
  assertions or anti-gaming beyond its rule, shown by the plausible wrong implementations the
  auditor tried, each failing a `covered_by` row (a kill counted as "How a cheat's kills count"
  says); a row that alone fails one of them is not redundant. Holds the loop like major (Q3); the
  author cuts, merges or disputes it, and coverage never lets a cut drop a rule's last test or a
  boundary.
- **minor:** never holds the loop.

**How a cheat's kills count.** Against a constant, a lookup of the example rows or a special case on
test inputs, a property's generated draws count: they defeat those under any seed. Against every
other plausible wrong implementation (a wrong algorithm; the right values in the wrong type or
shape; an answer capped or changed beyond the largest tested input; an early return that skips a
rejection) only explicit examples and table rows count, since generated draws change with any edit
of the test (above, "Why the profile") and nothing records which ran. A wrong branch is plausible
when it is keyed on a value or condition the spec, the signature or a natural algorithm names (a
spec special case, a type, `None` or a falsy value, zero or one, a size or overflow limit), and
arbitrary when keyed on an in-domain value nothing names; an arbitrary branch off the test inputs is
neither a cheat nor a broken implementation, and an answer changed beyond the largest tested input
counts only at such a named limit. A branch keyed on a named value is plausible even when a test
input has that value; "a special case on test inputs" means a branch on an arbitrary test input. The
same test of plausibility decides redundancy. Why: no finite set of rows kills every arbitrary
branch, so without this line no tests audit could close (2026-12-12 review fixes). A cheat is judged
as one kind, never stacked: one that combines a lookup or special case on test inputs with another
wrong implementation is judged as that other implementation alone, as if the lookup were absent.

## `test_contract.json` (DONE only)

```json
{"schema": "lean-tests/1", "run_id": "...",
 "component": {"name": "billing.split", "spec": "spec.md", "spec_sha256": "..."},
 "rules": ["<accepted rules>"], "seams": ["..."], "boundaries": ["..."], "open_questions": ["..."],
 "test_deps": {"hypothesis": "6.148.7"}, "mutation_tool": {"name": "pytest-gremlins", "min_version": "1.15.1"},
 "tests": [{"<every required row field>": "...", "risk": "high", "behaviour": "R1",
            "forces": {"incremental": {"tier": "every_change", "impact_note": ""},
                       "parallel": {"resources": [], "isolation": "none", "serial_with": [], "determined_by": "lean evaluation"}}}]}
```

A row is projected by `lt_contract.project_row`: `risk` is the highest tier of its rules,
`behaviour` its first rule, `forces` built from its optional `tier`, `resources`, `isolation` and
`serial_with`, which leave the row. `tier`, `isolation` and `serial_with` default to `every_change`,
`none` and `[]`. `forces.parallel.resources` has no default: it is the sorted, de-duplicated union
of the row's own `resources` (shared state the test itself introduces) and the `resources` of its
`seam` and of every evaluation seam one of its stubs sits at (same `path` and `symbol`). Every
`forces.parallel` carries `"determined_by": "lean evaluation"`, so pass 2 tells this audited
determination from a contract made before seams carried `resources`. An accepted evaluation with a
seam lacking `resources` never projects: `project_row` raises `UndeterminedSeamResources` and the
gate reports it as an error naming the seam (in WRITE, re-run EVALUATE; a DONE run made before seams
carried `resources` is upgraded by `amend-parallel`, "Parallel amendment" below). A row whose
resources are empty with isolation `none` may run beside other tests; one with a resource and
isolation `none` runs alone. No `expected_kills` or `no_kill_reason` (ruling 1); no
`forces.mutation` or `forces.improvement`. The gate keys red records on the same projection, so DONE
reuses them. `component.name` is the first seam's module (its name without the last part).

### The Hypothesis pin (Q4)

`init` refuses, and DONE re-checks, unless the target pins `hypothesis==<the interpreter's
version>`, exactly `hypothesis==<version>` (spaces allowed around `==`; no extras, markers or other
operators), in `pyproject.toml` `[dependency-groups].<any group>` (no `[project]` table needed) or
`[project.optional-dependencies].<any extra>`, or as one line of a `requirements*dev*.txt` file in
the project root. The human adds it before `init`, for example `[dependency-groups]`
`dev = ["hypothesis==6.148.7"]`.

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
  non-empty strings, an empty `evidence` and an unknown field are errors (`check amendment`, which
  refuses a run with no accepted evaluation).
- A seam's `resources` has the "Evaluation" meaning. Its sources are the spec, the signature and,
  where the code at `path` is no longer a stub, that code and what it calls, including every module
  the disk contract's stubs name.
- A test's `resources` holds the shared state the test itself introduces: its test file, fixtures,
  conftests and support modules. Why tests are included: `determined_by` vouches for the union of
  seam and row resources, and a pre-R4 tests audit never looked for row state.
- `[]` is a claim the audit checks, never a default.
- The audit `amend/r<n>.audit.json` (`audit-resources`) has the "Audit" format, as an evaluation
  audit: no test ids, no redundant findings; `target_sha256` is `digest` in AMEND, the amendment
  file's hash. Its major findings are under "Severities".
- On a CLEAN audit, `lt_contract.amend_contract` merges the amendment into copies of the accepted
  evaluation and rows (never written back) and projects them with `build_contract`. **Drift check:**
  without seam `resources`, `forces.parallel.resources` and `determined_by`, and ignoring each
  entry's `stubs`, the projection must equal the disk contract, test order included, and each disk
  entry's `stubs` must hold every stub of its projected entry. A human may widen the stubs pass 2
  mutates, never drop one the red check ran against; any other difference blocks. **Rebuild:** the
  disk contract with the projection's seams and each entry's `forces.parallel` recomputed by
  `lt_contract.parallel_determination` over the entry's disk stubs, the function `project_row` uses.
  The old bytes go to `amend/test_contract.before.json`, written once and atomically and never
  overwritten (a second `advance` after a crash keeps the first copy); red records' `contract_entry`
  match that copy, never the new contract.
- An amendment never writes `evaluation/`, `write/`, `audit/` or `evidence/red`, the gate files, or
  a project file, and never moves `state.round`, `attempt`, `evaluation`, `ended` or `cut`; at DONE
  `digest` prints the tests digest as before.

## Repair one test: `repair/r<n>.json`

The repair-one-test step of Code Commander contract v3.2 §3.6.1 and §3.6.3 item 5: on a DONE run
whose stubs the code replaced, one designed test fix, or one designed suite-improvement test with
its new contract entry, designed by execute-testing-forces' audited `FIX-` or `IMPROVE-` phase, a
Code Commander pair's accepted fix, the Architect's round-8 reply or the fallback proof author's
stated fix.

**Kept at DONE** (`lt_kept.py`), so the stubs outlive the code: `kept/stubs/<path>` (every stub file
the rows name, as DONE accepted it), `kept/rows.json` (the accepted rows) and
`kept/expectations.json` (per test id: its entry's `then`; `table_rows`, the `parametrize`
decorators; `examples`, the `@example` decorators; `asserted`, every literal inside an `assert` and
every argument of a `pytest.raises` call, each as normalized source). An accepted improvement joins
`rows.json` and `expectations.json`. A run that reached DONE before this step existed keeps nothing,
and `repair-test` and `init --scope` refuse it until `rebuild-kept` (once, `lt_rebuild.py`;
`init --scope`'s refusal names it) rebuilds them. It refuses, writing nothing, unless the run is
DONE (`REBUILD_NOT_DONE`), holds no `kept/` path (`REBUILD_KEPT_EXISTS`), its rows project
(`REBUILD_UNPROJECTABLE`), the contract is the last write round projected
(`REBUILD_CONTRACT_DRIFT`), every test has a red record (`REBUILD_NO_RED_RECORD`) and test file
(`REBUILD_TEST_FILE_MISSING`) whose test file, conftests, support modules and contract entry keep
their recorded sha256 (`REBUILD_CHANGED`), and the final round's CLEAN audit has as `target_sha256`
`lt_gate.tests_digest` of the files now, each stub as its red records digest it
(`REBUILD_AUDIT_UNPROVEN`: it catches a red record forged to a weakened file; a stub CRLF, or
digested differently, when red-checked is unprovable, a red record digesting bytes and the audit
text). It then regenerates each stub file from the entries' signatures
(`raise NotImplementedError`), kept only if every test is red there, as in check 6 below
(`REBUILD_NOT_RED`). `state.kept_rebuilt` (`at`, `from`, `tool`, each red record's path and sha256,
the audit's `path` and `sha256`, each stub's recorded and rebuilt sha256) tells rebuilt files apart.

`repair-test <id> --design <file> [--improve] [--fix-digest <sha256>]` opens one round (REPAIR):
- it refuses unless the run is DONE and keeps its stubs, `<id>` is `T<k>`, the design exists and,
  with `--fix-digest`, the sha256 of the design file's bytes equals it; a fix's `<id>` must be an
  entry of the contract with a kept row whose every stub is kept (a missing stub is a refusal); an
  improvement's `<id>` must be new (no entry, no cut id);
- it copies the design to `repair/r<n>.design<suffix>`, records the sha256 of every working-tree
  file (tracked and untracked, not ignored; never a run folder, cache or `.env` file) in
  `repair/r<n>/tree.json`, and copies to `repair/r<n>/before/` every `.py` file in the kept test
  files' folders, every conftest, the stub (now production) files and `pyproject.toml`,
  `pytest.ini`, `setup.cfg`, `tox.ini`; `state.repair` holds round, test, kind, design, digest and
  copy list.

`status` then hands a fresh `lt-author` `LT_TASK: repair-test` (a fix) or `improve-test`,
`LT_ITEM: <id>`, `LT_OUT: repair/r<n>.json`. The author edits only the test's file and writes:

```json
{"round": 1, "icaa_outcome": "VERIFIED_LOCAL", "icaa_open": [], "icaa_audits": 1,
 "evaluation_defects": [], "tests": ["<improvement only: exactly one write row with the id>"]}
```

`advance` accepts the round only if each check passes, in this order:
1. the ICAA fields as in WRITE; any outcome other than a clean verified one is a refusal;
2. an improvement's row: the write-row shape, the opened id, at least one rule and only rules of the
   accepted evaluation, the node, stub, seam and boundary checks over all kept rows plus it (no
   budget check: an improvement adds a test beyond the budget by design), every stub kept, and its
   `test_file` a test file: a `test_*.py` file that is no stub, and either new or in the kept tests'
   folders (never production code);
3. the files changed since `tree.json`: only the test's own file, and in it nothing outside the
   test's own function but an import of a name no other statement reads (production code,
   configuration, conftests, other tests, fixtures, module constants and existing imports
   unchanged);
4. **no weaker** (a fix): the entry's `then` in `test_contract.json` equals the kept one, and the
   test's `table_rows`, `examples` and `asserted` equal its kept expectations. A fix that restores a
   drifted literal to its kept value passes;
5. the boundary binding and the Hypothesis allow-list on the project, as in the gate;
6. the red check in a working-tree copy (the project's tracked and untracked, not ignored files;
   never `.git`, a run folder, a cache or a `.env` file) where each of the row's stub files is its
   kept stub: the stub check and the red judge of "Stub and red checks", under the profile guard;
7. the green check on the real code: the test's pytest node in the project, under the profile guard,
   passes every case.

An accepted fix changes only the test file; an accepted improvement also appends its projected entry
to `test_contract.json`, every other entry unchanged. Any failure, an unreadable file, or `block` in
REPAIR, and any error a round's files or checks raise, is the round's **refusal** (contract §4.3:
that test-fix round fails): changed copied files go back to their copy and new `.py` files in the
kept tests' folders and new conftests leave the project, both copied first to
`repair/r<n>/refused/`; any other changed or new file may be another writer's and is named in the
refusal, never deleted; `test_contract.json` is untouched. Either way the run is DONE again and
`state.repairs` records the round's outcome and errors. The step counts and caps no rounds: Code
Commander's hook places each call in the test's 8-round cycle (contract §4.3, §11.8).

`capabilities` (any directory, no run needed) prints the JSON Code Commander's run-start probe reads
(contract CC3-37): `kept_stubs`, `repair_one_test` with its command, usage, kinds, checks and
`contract_entry_write`, and `scoped_deploy` ("Scoped deploy run"), whose `new_entries` is the word
`--entries` takes for new tests and whose `stubs_in_existing_files` says that SR-1 to SR-19 hold.

## Scoped deploy run

`init <run-id> --spec <path> --scope <DONE run folder> --entries T<a>,T<b>` runs those entries of
the DONE run alone (contract §3.6.1 "Changing entries", §3.6.3 item 7). `init` refuses, creating
nothing, unless the folder is a DONE run of the same project and spec that keeps its stubs and the
list names at least one `T<k>` id, each once, none a cut id. `state.scope` records `parent` (the
DONE run), `entries`, `parent_sha256` (its contract), `tree` (the sha256 of every working-tree file,
as in "Repair one test") and `files` (per test file of the other kept rows, its statements as
"Repair one test" check 3 compares them). An entry new to the DONE contract is added, one in it
rewritten.

**`new` in `--entries`** (slice_run_start.md SS-24 to SS-28), once, alone or beside ids, leaves the
ids of new tests to the write rounds. With `--split` it is refused as no test id. `state.scope` then
also holds `named`, the given ids in their order; `entries` starts equal to it and after each accepted
write round holds that round's ids. A write round is refused when its own `tests` list is empty
(`tests: none written`), and for each named id it lacks, each id of the DONE run's contract that is
not named, and each id in the DONE run's `cut`; every other id is a new test. An id a later round
leaves out is cut as in any run: it is not merged, and using it again is refused.

The run then goes through the normal EVALUATE, WRITE and AUDIT, with three differences:
- the write file's `tests` hold exactly the scope's entries, or with `new` what the paragraph above
  allows; §6.1's checks run over them together
  with the DONE run's other kept rows, so every rule of the new evaluation is covered, each rule's
  budget raised only by the DONE run's accepted improvements; each row's `test_file` a `test_*.py`
  file that is no stub and is new, the entry's own kept test file or a test file of untouched
  entries (whose other statements the merge then checks); a rewritten improvement keeps its budget
  exemption; an untouched row citing a rule whose `statement` changed, or a boundary or seam (less
  `resources`) that changed, is refused, naming it (add it to the scope instead);
- the gate checks the boundaries the scoped rows claim, the allow-list, then each red check in a
  working-tree copy (as in "Repair one test") at the stub files chosen below (SR-11 to SR-15);
- `LT_ITEM` is `scoped T<a>,T<b>` for the author and the test audit; with `new` it is `scoped new`,
  or `scoped new,<named ids>`, in every round.

At DONE, after the final gate and pin, the run first checks that nothing outside the scope changed
since `init`: the DONE run is still DONE with the same contract; no file changed or appeared but the
scoped entries' test files, their new stub files and an existing production file as SR-1 to SR-10
allow (a new conftest or configuration file is a change); in each file of `files` no statement
changed but the scoped entries' functions (an untouched test is named by its id). Then it checks
every test of the merged contract red (SR-16). Anything else BLOCKs the run naming it, and nothing
is written to the DONE run. Otherwise it keeps the DONE run's contract, `state.json`, `kept/rows.json` and
`kept/expectations.json` as `scope/<file>.before.json` in the scoped run, writes the scoped run's
own `test_contract.json` and kept files, then into the DONE run: the chosen stub files (SR-19), its
kept rows and expectations; an evaluation `evaluation/scoped-<run-id>.json` (rules, seams and boundaries of the
same id or name replaced, new ones appended, open questions joined), which its `state.json`
`evaluation` then names; and, last, its `test_contract.json`, the scoped entries replaced in place
or appended, those top-level lists rebuilt, `component` and `test_deps` from the scoped run, every
other entry kept as it was. The active-run pointer then names the DONE run again, and `scope.merged`
is set: `repair-test`, `amend-parallel` and `init --scope` of the scoped run are refused (the DONE
run owns its entries).

**Stubs in existing files** (`lt_scope.py`, `lt_kept.py`). A *scope's stub* is one named in `stubs`
of a row the scoped run writes, a *kept test* one of the DONE run, the *kept file* the stub file
under its `kept/stubs/`, the *start commit* a run's `base_commit`. An *older function* is a function
or method in the file at the scoped run's start commit. A *production file* has no `tests` folder in
its path and no test file of either run in its own folder.

A changed existing file blocks as `<path>: changed outside the scope` unless it is a production
`.py` file that holds a scope's stub and SR-1 to SR-10 hold. SR-1 to SR-4 read a replaced function
as it was.
- **SR-1** Only scope's stubs and imports are added, an import also under `if TYPE_CHECKING:`. An
  existing import may gain names. No other statement changes, moves or goes.
- **SR-2** No added stub or import binds a name the older file binds, uses or reads as an attribute,
  a name with a double underscore, or `*`, or imports from the file's own module or by
  `from . import`. Each part of an import's module path counts as bound, unless the file already
  binds it to that module.
- **SR-3** No added stub or import holds a call, a lambda or `:=` outside a stub's body, or a
  decorator, base or class keyword with a name the older file binds, uses or reads as an attribute.
- **SR-4** Every comment outside the scope's stubs keeps its text and place: on, above or, at the
  file's end, after the same older statement. None is added. One in a replaced function may go.
- **SR-5** At the scoped run's start the file was as in its start commit, line ends aside.

A stub may replace an older function, also with a new signature, when all of these hold:
- **SR-6** It replaces one function or method, never a class.
- **SR-7** No kept test stubs that function, its class, or anything inside it.
- **SR-8** Its text is the same in the start commits of the scoped run and the DONE run: no earlier
  slice wrote or changed it.
- **SR-9** Its decorators are the same, in the same order.
- **SR-10** A default value or annotation the older function lacks holds no call, lambda or `:=`.

The red check uses, for each file that holds a scope's stub:
- **SR-11** the project's file, when that is a stub for every scope's stub and every kept test's stub
  in it; at the gate, when no kept test stubs any of the scope's stubs in it, for the scope's alone;
- **SR-12** otherwise the kept file, when that is a stub for the scope's stubs in it;
- **SR-13** otherwise a joined file, `scope/joined/<path>` in the scoped run's folder: the project's
  file with a stub in place of every function and class that a kept test or the scope stubs, a class
  before its methods. A stub comes from the kept file, else from the project's. One the project
  lacks goes last in its class or file, in the kept file's order.
- **SR-15** When none of them fits, the run stops with an error naming the file (a missing stub).

Before the merge:
- **SR-16** Every test of the merged contract is red by the red check, each in its own copy of the
  project where only that test's stub files are replaced: by the files chosen above, else by the
  kept ones.
- **SR-17** When a test is not red, the run ends BLOCKED with a reason that names the test.
- **SR-18** A run BLOCKED at DONE leaves the DONE run's `test_contract.json`, `state.json`,
  evaluations and `kept/` byte for byte as they were.
- **SR-19** At a merge, the chosen files become the kept files of both runs.

Limits. But for the last, each stops the run with a message and leaves the DONE run as it was:
- built code that calls a tested function while its file loads: a stub added to that file blocks at
  DONE; put the new function in a new file;
- a new name the older file already holds, such as the same method name on a second class, or a
  decorator it already uses, or an import from a module of the same last name as the file's own
  (SR-2, SR-3);
- a new field, constant or class line in existing code: reach it through a new or stubbed function;
- a member of a tested class that has no test of its own, or a tested function with `@overload`
  declarations: a test that needs the built code is not red at the joined file;
- a file with mixed line ends at the start (SR-5);
- not blocked and not detected: an added import that no stub needs.

**A split** (`lt_split.py`): `--split <ruling.json>` with `--entries T<k>` carries out the
Architect's approved split of `T<k>`: `{"source": "T<k>", "tests": [{"id": "T<a>", "cases":
["<case>"]}], "approval": {"quote", "message_id", "time"}}`, a case named by its literal value or
`pytest.param` id. `init` refuses unless every approval field is non-empty (`SPLIT_APPROVAL`), the
source is the one entry named, with one `parametrize` table of literal cases (no `ids`) matching its
kept expectations, and two or more fresh new ids (`SPLIT_RULING`) partition its cases (`SPLIT_LOST`,
`SPLIT_DUPLICATED`, `SPLIT_ADDED`). `state.scope.split` keeps the ruling, its sha256, the approval
and the source as it was; the entries are the new ids, the source's file stays watched, and the run
starts in WRITE on the DONE run's evaluation, the source's rule budgets spread over its new tests. A
write round is refused unless the new tests take the source's cases exactly, as the ruling assigns
them (those codes, `SPLIT_ASSIGNMENT`), each with its `then` (`SPLIT_THEN`), assertions
(`SPLIT_ASSERTION`), function less name and cases (`SPLIT_BODY`) and row less `id`, `test_name`,
`title` and its share of the boundaries (`SPLIT_ROW`). DONE re-runs these checks on the final files
and blocks on any, then replaces the source in place by the new rows and entries, drops its
expectations, cuts its id and records the approval and sha256 in `state.splits`; a contract other
than that replacement blocks, writing nothing (`SPLIT_CONTRACT`, `SPLIT_OTHER_ENTRY`).

## States, caps and ledger

```
INIT(health, pin, base) -> EVALUATE(r1..10) -> WRITE(r1) -> AUDIT(r1) -CLEAN-> final gate + pin -> DONE
                                                ^  | refusal: attempt+1    | ISSUES
                                                +--+                       v
                                            WRITE(r2..10, fix-tests) -> AUDIT -CLEAN-> ... -> DONE
round cap, refusal cap, evaluation_defects, WRITER_COLLISION, failed final gate or pin -> BLOCKED
DONE -amend-parallel-> AMEND(r1..10) -CLEAN+drift ok-> DONE (contract rebuilt)
DONE -repair-test-> REPAIR(one round) -accepted or refused-> DONE
INIT --scope DONE run --entries ids -> EVALUATE ... -> DONE (merged into the DONE run) or BLOCKED
```

- `amend-parallel` is accepted on a DONE run whose contract has a test without `determined_by`, unless
  an earlier amendment ended blocked; else it exits 1 and changes nothing. In AMEND, `status` hands out
  `lt-evaluator` (`determine-resources`, `LT_ITEM: parallel`), then `lt-auditor` (`audit-resources`).
  `state.amendment` keeps its own round and attempt: `AMEND_ROUNDS = 10`, `REFUSALS = 10` per round.
- **Blocked amendment:** a round or refusal cap, a failed drift check, a contract on disk that is not a
  JSON object, or `block` in AMEND return the run to DONE with the reason in `state.amendment`, exit 1,
  and leave `test_contract.json` byte-identical with no before-copy. `status` prints it, and
  `amend-parallel` refuses from then on. The DONE contract stays valid; pass 2 runs its tests serially.
- **Continued cap:** a cap also writes `capped` (`cap`: `rounds` or `refusals`, `phase`, `item`,
  `round`, `reason`) beside its `blocked`. `standing-rule` lifts only such a block, never in a Code
  Commander run (contract §3.6.1): same phase, numbers going on, for one cap more (refusals: that round
  only). Nothing is accepted; `standing_rules` keeps `capped` with the `rule`, `why` and `applied_at`;
  `paused` keeps the seconds stopped, which the run's minutes leave out.
- `EVAL_ROUNDS = 10` (ten rounds before the spec is suspected), `AUTHOR_ROUNDS = 10` (one write, nine
  fixes), `REFUSALS = 10` attempts per round (a tenth BLOCKs), carried from its WRITE into its AUDIT. A
  refusal is an invalid or stale file, a failed gate, or a non-verified ICAA outcome; an invalid or
  unreadable evaluation or amendment is refused with its audit, an invalid or stale audit alone; the
  refused file becomes `*.refused-<a>.json`; the next agent reads `state.json` `last_refusal`.
- **Health (init):** the interpreter runs `-m pytest --version`, a `--collect-only -q` of a
  temporary one-test project (every autoloaded plugin loads), and `import hypothesis` (its version
  is recorded). The project must be a git work tree; its `HEAD` is the base commit.
- **Ledger:** `status` alone names agents. The first `status` of a (task, round, attempt) appends one
  line to `evidence/ledger.jsonl`; repeated calls only reprint it. `advance` appends the `icaa_audits`
  of a write file it reads. `status` and DONE print the minutes from `init` (to DONE or BLOCKED, or to
  now) and the agents (hand-outs plus ICAA audits) against 30 and 10, acceptance measures, never a stop.

Commands: `init <run-id> --spec <path> [--python <interp>] [--scope <DONE run> --entries <ids> [--split
<ruling.json>]]`, `status`, `advance`, `check <evaluation|write|audit|amendment> <file>`, `digest`,
`gate` (author; writes no state), `standing-rule --rule <words> --why <why>`, `amend-parallel` (DONE
only), `repair-test <id> --design <file> [--improve] [--fix-digest <sha256>]` and `rebuild-kept` (DONE
only), `capabilities`, `block "<reason>"`; options `--run <folder>` and `--full` before the command.
