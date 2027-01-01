# Run files of testing-forces

`tf_run.py check <kind> <file>` checks each format below; its messages name the field at fault.
`<n>` is the round. Every agent writes exactly the file its `TF_OUT` line names, and nothing else.

## Run folder

```
<project>/.testing_forces/
  current                        the active run id
  <run-id>/
    state.json                   tf_run.py only
    test_contract.json           tf_run.py only: the accepted contract, grown item by item
    cc_contract.md               tf_run.py only: the contract code-commander implements
    evaluation/r<n>.json         tf-evaluator (evaluate-component)
    contract/r<n>.json           tf-author (write-contract)
    behaviours/B<k>/r<n>.json    tf-author (write-behaviour)
    forces/<ITEM>/r<n>.json      tf-evaluator (evaluate-forces); ITEM is INCREMENTAL, MUTATION,
                                 IMPROVEMENT or PARALLEL
    design/T<k>/r<n>.json        tf-author (write-design)
    checks/T<k>/r<n>.json        tf-evaluator (check-test)
    <any of those>/r<n>.audit.json   tf-auditor
```

## Evaluation (`evaluation/r<n>.json`)

```json
{
  "round": 1,
  "behaviours": [{"statement": "What the component must do, one observable behaviour",
                  "source": "the spec passage it comes from, quoted or located"}],
  "seams": [{"name": "cart.total", "kind": "function | class | endpoint | message | file",
             "why": "why a test can drive and observe the behaviour here"}],
  "dependencies": ["a collaborator the component calls, and whether it is a boundary"],
  "risks": ["a behaviour that is easy to fake or easy to miss"],
  "open_questions": ["something the spec leaves undecided"]
}
```

`dependencies`, `risks` and `open_questions` may be absent or empty.

## Contract (`contract/r<n>.json`)

```json
{
  "round": 1,
  "component": "cart",
  "behaviours": [{"id": "B1", "statement": "…", "source": "…", "from_evaluation": [0]}],
  "dropped": [{"index": 1, "reason": "why the evaluation's behaviour 1 is not a behaviour of the spec"}]
}
```

- Ids are `B1`, `B2`, … in order, none repeated.
- `from_evaluation` is required: the 0-based indices of the accepted evaluation's `behaviours`
  this entry comes from. It may be empty for a behaviour the spec states but the evaluation missed.
- `dropped` may be absent or empty. Every evaluation index appears in some `from_evaluation` or in
  `dropped`, never in both, and none is out of range. The contract keeps `dropped`.

## Test contract (`test_contract.json`)

`tf_run.py` writes it: the component, the behaviours, `dropped`, the tests as they are accepted, and
`"mutation_tool": {"name": "pytest-gremlins", "min_version": "1.15.1"}`. The mutation tool is named
for the second pass, whose targets are the stub files; nothing installs or runs it in this pass.

## Forces (`forces/<ITEM>/r<n>.json`)

```json
{
  "round": 1,
  "item": "PARALLEL",
  "tests": [{"test": "T1", "resources": ["the orders table"], "isolation": "tmp_dir", "serial_with": ["T2"]},
            {"test": "T2", "resources": ["the orders table"], "isolation": "tmp_dir", "serial_with": ["T1"]}]
}
```

One item per diagram box, in this order. Each lists every test id of the contract exactly once,
with the item's fields. These are determinations recorded for the second pass; `MUTATION` is also
read in this pass by the design check (`expected_kills`), and `PARALLEL` by the final gate ("The red
check").

| Item | Fields per test |
|---|---|
| `INCREMENTAL` | `tier`: `every_change` (cheap, runs on every change) or `checkpoint` (slow or integration, runs at integration checkpoints); `impact_note`: a dependency the stubs will not show (a config file, a data file, an env-driven branch), may be absent or empty |
| `MUTATION` | `mutation`: `required` or `not_required` (pure wiring, class-only); `reason` |
| `IMPROVEMENT` | `improvement`: `watch` (its kills look weak or fragile: an assertion on a derived value, a loose comparison, an out-of-process seam) or `none`; `reason`. No survivors exist yet, so no pardons |
| `PARALLEL` | `resources`: what it touches that another test may also touch (a database, a file path, a port, an env var, global state), may be empty; `isolation`: `none`, `tmp_dir` (its own temporary directory) or `own_process`; `serial_with`: the tests it must not run beside, may be empty |

`serial_with` names only other tests of the contract, and is symmetric: if T1 lists T2, T2 lists T1.
`tf_run.py` merges each item into the contract as `tests[].forces.<item in lower case>`.

## Behaviour (`behaviours/B<k>/r<n>.json`)

```json
{
  "round": 1,
  "behaviour": "B1",
  "tests": [{
    "title": "two lines sum",
    "seam": "cart.total",
    "given": "a cart with lines priced 2 and 3",
    "when": "its total is asked",
    "then": ["the total is 5"],
    "anti_gaming": ["returning a constant 5 fails, because a second case uses prices 4 and 7"]
  }]
}
```

`tf_run.py` numbers the tests `T1`, `T2`, … across the whole contract when it accepts them.

## Design (`design/T<k>/r<n>.json`)

```json
{
  "round": 1,
  "test": "T1",
  "test_file": "tests/unit/test_cart.py",
  "test_name": "test_total_sums_line_prices",
  "stubs": [{"path": "src/cart.py", "symbol": "total", "signature": "def total(lines: list[Line]) -> Money"}],
  "fixtures": ["a cart built through Cart.from_lines, the production constructor"],
  "doubles": ["a fake price feed at the PriceFeed boundary"],
  "shared_resources": ["none"],
  "in_process": true,
  "added_then": ["an empty cart totals 0"],
  "expected_kills": [{"symbol": "total", "operator": "arithmetic",
                      "mutation": "the + of the running sum becomes -",
                      "killed_by": "the assertion that 2 + 3 gives 5 fails, since the mutant gives -1"}]
}
```

- `test_file` is project-relative. `test_name` is the pytest name, `TestCart::test_x` for a method.
  No two tests share one `test_file::test_name`.
- Tests are grouped in files by behaviour or concern, and one `test_file` holds at most 10 tests
  of the contract (`MAX_TESTS_PER_FILE`): a design whose `test_file` already holds 10 other
  tests is refused. At about 25 lines a test, that keeps a file well under the 500 lines
  code-commander allows an edited file.
- `stubs` lists every production symbol the test calls: a function, a method as `Class.method`,
  or a class whose `signature` is a `class` line. A stub another test already declares must carry
  the same signature. A stub `path` is never a `test_*.py`, `*_test.py` or `conftest.py` file:
  pytest would collect it as a test or test configuration.
- `fixtures`, `doubles` and `shared_resources` may be absent or empty. `shared_resources` names the
  concrete resources and agrees with the test's PARALLEL determination.
- `in_process` is required: `true` when the test calls the production code inside the pytest
  process; `false` tells the mutation pass to disable coverage-guided selection for it.
- `added_then` may be absent or empty: observable outcomes the spec states for this behaviour that
  the design adds so a mutant is killed. `tf_run.py` appends them to the test's `then`.
- `expected_kills` lists the mutants of the production code this test must kill once that code
  exists: `symbol` is one of this test's stub symbols, `operator` the pytest-gremlins operator that
  makes the mutation (`comparison`, `boundary`, `boolean`, `arithmetic` or `return`), `mutation` the
  change that operator makes there, and `killed_by` the assertion that fails on it. It must not be
  empty unless the test's FORCES MUTATION determination is `not_required` or the design gives
  `no_kill_reason`. A cheat that no operator
  makes stays in `anti_gaming`. An equivalent mutant is left out. A later mutation-testing pass treats
  a listed mutant that survives as a defect of this test.
- `no_kill_reason` may be absent; when present it is a non-empty string, `expected_kills` is empty,
  and it says why no operator mutant of the code behind this test's stubs changes an outcome this
  test can observe through its seam and `given`, even with an `added_then` outcome. It replaces a
  contrived or order-dependent kill; the design auditor judges the reason. `tf_run.py` copies it
  into the contract.

## Check (`checks/T<k>/r<n>.json`)

```json
{
  "round": 1,
  "test": "T1",
  "test_file_sha256": "<tf_run.py digest of the test file>",
  "verdict": "MATCH",
  "findings": [{"id": "F1", "severity": "major", "issue": "…", "evidence": "the test line and the contract field"}]
}
```

`MISMATCH` needs at least one finding.

## Audit (`r<n>.audit.json`, beside the file it audits)

```json
{
  "round": 1,
  "target_sha256": "<tf_run.py digest of the audited file>",
  "verdict": "ISSUES",
  "findings": [{"id": "F1", "severity": "major", "issue": "…", "evidence": "…", "target": "test"}]
}
```

- `verdict` is `ISSUES` exactly when a finding is critical or major, otherwise `CLEAN`.
- `target` appears only in an audit of a check: `"test"` when the test file breaks its contract,
  `"check"` when the evaluator's check is wrong (missed a mismatch, invented one, misread the
  contract).

## Severities

- **critical**: the work would let a broken or cheating implementation pass, or loses a behaviour.
- **major**: a behaviour, seam, outcome or anti-gaming case is missing, wrong or unprovable as written.
- **minor**: wording or clarity; never holds the loop. When a clean audit accepts an
  author-auditor item, `tf_run.py` keeps its minor findings in `state.json` as `minors` (the
  item, the audit file, the findings) for the next writer, until the next item is accepted or
  the run leaves DESIGN for TESTS, which has no author-auditor writer to read them.

## Caps in `state.json`

- `capped`: at a block caused by a cap, the `cap` (`rounds` or `refusals`), `phase`, `item`, `round`
  and `reason`. Only a block with `capped` may be continued by `standing-rule`.
- `standing_rules`: every cap continued so: its `capped` entry with the `rule`, `why` and
  `applied_at`. The cap stays recorded as reached; the findings that led to it stay open.
- `cap_base`: the `phase`, `item` and `round` a continued item's rounds are counted from.

## The red check

A test is red for the right reason when all of these hold:
- its stubs pass the stub check;
- its function holds an `assert` or a `pytest.raises`;
- every pytest case of it fails, each with its raising frame a `NotImplementedError` in one of the
  test's declared stub files. An `AssertionError` in the test file counts only when every stub the
  test declares is a class: a test that calls a function stub hits its `NotImplementedError` first,
  so an assertion failure means it never drove the stub.

A pass, skip, xfail, error (collection, import, fixture) or any other exception is not red. The red
result is keyed on one digest of the test file plus its stub files; a change to any of them makes
the test not red until it is checked again. A check's `test_file_sha256` covers the test file
alone. The two are built differently, never equal and never compared: a test's check stays valid
while its own test file is unchanged, even when a shared stub file or another test's phase has
made its red record stale. For the current test, `advance` re-runs the red check; a test already
accepted is caught only before DONE, when the final gate runs the stub check again and
re-checks every test (its red check) whose record is stale.

Every red check that runs writes `evidence/red/T<k>.json`:

```json
{"kind": "red-check", "item": "T3",
 "digests": {"red_key": "<sha256>", "test_file": "<sha256>", "stubs": {"src/cart.py": "<sha256>"},
             "conftests": {"tests/conftest.py": "<sha256>"}, "support": {"tests/factories.py": "<sha256>"},
             "contract_entry": "<sha256 of the test's contract entry>"},
 "command": ["<python>", "-m", "pytest", "tests/test_cart.py::test_total", "..."],
 "selected": ["tests/test_cart.py::test_total"], "outcome": "red", "errors": [],
 "exception": "NotImplementedError", "output": "<the run's trimmed output>",
 "workers": 1, "seconds": 0.8}
```

A record holds while every digest it names equals the digest now. Then `red-check`, `advance` and
the final gate read it instead of running pytest again, a failing record (`outcome` `not_red`)
included, so code-commander's focused verification and completion audit re-execute the exit gate
without a second run. A run that could not execute (a timeout, no report) is never recorded.
Every run and every reuse is a line of `evidence/runs.jsonl` (`kind`, `item`, `ran`, `why`), and
the final gate writes `evidence/final-gate.json` (`selected`: the tests it ran, `reused`,
`workers`, `memory_measured`, `seconds`). `tf_run.py --full <command>` reuses no record.

The final gate runs the stub check first, then the stale tests' red checks concurrently, each still its own
pytest subprocess with its own report file and timeout, on one worker per CPU, fewer when
available memory is below 200 MiB per worker (`red_workers`, `tf_tests_phase.py`). Where the platform
cannot measure free memory (macOS), the workers follow the CPUs alone: the gate prints a notice and
records `memory_measured` false. It reads
each test's `forces.parallel`:
- two tests where either lists the other in `serial_with` never run at the same time;
- a test with isolation `none` and a non-empty `resources` runs alone: nothing keeps what it
  touches apart from another test. `tmp_dir` and `own_process` tests run beside others (each red
  check is already its own process); a resource their isolation does not cover is the evaluator's
  `serial_with`, as in the example above;
- a test without `forces.parallel` (a contract older than FORCES) runs alone.

Its errors are reported in contract order, whatever order the runs finish in, so the gate's output
and its BLOCKED reason stay the same from run to run. `advance`'s red check of the current test is
one run, as before.
