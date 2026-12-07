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
  "behaviours": [{"id": "B1", "statement": "…", "source": "…"}]
}
```

Ids are `B1`, `B2`, … in order, none repeated.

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
  "covers_components": ["cart"],
  "shared_resources": ["none"]
}
```

- `test_file` is project-relative. `test_name` is the pytest name, `TestCart::test_x` for a method.
  No two tests share one `test_file::test_name`.
- `stubs` lists every production symbol the test calls: a function, a method as `Class.method`,
  or a class whose `signature` is a `class` line. A stub another test already declares must carry
  the same signature.
- `fixtures`, `doubles` and `shared_resources` may be absent or empty.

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
- **minor**: wording or clarity; never holds the loop.

## The red check

A test is red for the right reason when all of these hold:
- its stubs pass the stub check;
- its function holds an `assert` or a `pytest.raises`;
- every pytest case of it fails, each with its raising frame a `NotImplementedError` in one of the
  test's declared stub files. An `AssertionError` in the test file counts only when every stub the
  test declares is a class: a test that calls a function stub hits its `NotImplementedError` first,
  so an assertion failure means it never drove the stub.

A pass, skip, xfail, error (collection, import, fixture) or any other exception is not red. The red
result is tied to the digests of the test file and its stub files; a change to either makes the
test not red until it is checked again. Before DONE every stub and every test is checked again.
