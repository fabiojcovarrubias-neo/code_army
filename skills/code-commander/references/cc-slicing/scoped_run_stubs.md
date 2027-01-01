# CS-1 Stubs of a scoped deploy run in existing files

## 1. Identity
- Contract CS-1, version 1.2. Status: accepted 2026-12-30. Owner: the Architect.
- Component: the scoped run of deploy-testing-forces: `lt_scope.py` and `lt_kept.py` in
  `.claude/skills/deploy-testing-forces/scripts/`.
- Rank: below Code Commander contract §3.6.1 "Changing entries", amended by A1 to allow this. Once
  built, `references/schema.md` "Scoped deploy run" owns the rules and this file retires.

## 2. Purpose
A scoped run adds or rewrites named tests of a finished deploy run (the "finished run"). A new test
must first fail at a stub: a function whose body only raises `NotImplementedError`. Today a stub may
stand only in a new file, so a later slice cannot add a function to a file an earlier slice built.
After this change it can, and every test, old and new, can still be shown to fail at stubs.

## 3. Scope and terms
- Changed: which change of an existing production file a scoped run accepts, which stub file the
  finished run keeps, one more check before the merge, and three texts (§9). Nothing else.
- "Scope's stub": one named in `stubs` of a row the scoped run writes. "Kept test": a test of the
  finished run. "Kept file": the stub file under the finished run's `kept/stubs/`. "Start commit":
  the `base_commit` in a run's `state.json`.
- "Production file": one with no `tests` folder in its path, and no test file of either run in its
  own folder. So a helper that tests share is none, and changing it blocks, as today.
- "Older function": a function or method in the file at the scoped run's start commit.

## 4. Dependencies
`lt_base_additions.py` and testing-forces' stub check and red check, used as they are; git; pytest.
Caller: `lt_run.py`, at the gate and at DONE.

## 5. Functional requirements
SR-14 and AC-9 were cut; their numbers are not used again.

**What may change in an existing file.** At DONE, `outside_changes` SHALL give the error
`<path>: changed outside the scope` for a changed existing production file, unless it is a `.py`
file that holds a scope's stub and SR-1 to 10 hold. SR-1 to 4 read a replaced function as it was.
- **SR-1** Every added statement SHALL be a scope's stub or an import, also under
  `if TYPE_CHECKING:`. An existing import may gain names. No other statement changes, moves or goes.
- **SR-2** No added stub or import SHALL bind a name the older file binds, uses or reads as an
  attribute, a name with a double underscore, or `*`, or import from the file's own module or by
  `from . import`. Each part of an import's module path counts as bound, unless the file already
  binds it to that module.
- **SR-3** No added stub or import SHALL hold a call, a lambda or `:=` outside a stub's body, or a
  decorator, base or class keyword that names something of the older file.
- **SR-4** Every comment outside the scope's stubs SHALL keep its text and place: on, above or, at
  the file's end, after the same older statement. None is added. One in a replaced function may go.
- **SR-5** At the scoped run's start the file SHALL be as in its start commit, line ends aside.

**When a stub may replace an older function,** also with a new signature. All of these SHALL hold:
- **SR-6** It replaces one function or method, never a class.
- **SR-7** No kept test stubs that function, its class, or anything inside it.
- **SR-8** Its text in the scoped run's start commit equals its text in the finished run's start
  commit: no earlier slice wrote or changed it.
- **SR-9** Its decorators are the same, in the same order.
- **SR-10** A default value or annotation the older function lacks holds no call, lambda or `:=`.

**Which file the red check uses,** for each file that holds a scope's stub:
- **SR-11** It SHALL be the project's file when that is a stub for every scope's stub and every kept
  test's stub in it. At the gate, when no kept test stubs any of the scope's stubs in it, being a
  stub for the scope's stubs is enough.
- **SR-12** Otherwise it SHALL be the kept file when that is a stub for the scope's stubs in it.
- **SR-13** Otherwise it SHALL be a joined file: the project's file with a stub in place of every
  function and class that a kept test or the scope stubs, a class before its methods. A stub comes
  from the kept file, else from the project's. One the project lacks goes last in its class or file.
  The joined file is written only inside the scoped run's folder, where it may stay.
- **SR-15** When no file fits, the run SHALL stop with an error naming the file (a missing stub).

**Before the merge.**
- **SR-16** Before anything is written to the finished run, every test of the merged contract SHALL
  be red by the skill's red check, in a copy of the project where only that test's own stub files
  are replaced: by the files chosen above, else by the kept ones.
- **SR-17** When a test is not red, the run SHALL end BLOCKED, with a reason that names the test.
- **SR-18** A run BLOCKED at DONE SHALL leave the finished run's `test_contract.json`, `state.json`,
  evaluations and `kept/` byte for byte as they were.
- **SR-19** At a merge, the chosen files SHALL become the kept files of both runs.

## 6. Interfaces
Seams that tests call; `Run` is `lt_run.Run(folder)`. The first two start no pytest.
```python
# lt_scope.py: as today; only stub_sources gains a parameter
def outside_changes(run: Run, rows: list[dict]) -> list[str]
def stub_sources(run: Run, projected: list[dict], at_gate: bool = False
                 ) -> tuple[dict[str, Path], list[str]]   # path -> file used, errors
def gate(run: Run, rows: list[dict], label: str) -> dict   # key "errors": list[str]
def merge(run: Run, rows: list[dict], contract: dict) -> str    # GateError when BLOCKED
# lt_kept.py: new; `sources` as from stub_sources, `parent` the finished run's folder (SR-16)
def merged_errors(project: Path, folder: Path, state: dict, projected: list[dict],
                  sources: dict[str, Path], parent: Path) -> list[str]
```
State outside the process: the project's files, both run folders, git (read), a temporary copy.

## 7. Invariants
- A run without `--scope` gives the same files, states and messages as today. It calls none of the
  seams of §6, so the skill's existing tests show this, unchanged and green, and no new test does.
- Red means, as today: every case fails by reaching a stub, never by an import or setup error.

## 8. Limits
But for the last, each stops the run with a message and leaves the finished run as it was. The
trial's list (`limits_found`, §13) holds further rare shapes that block in the same way.
- **Load-time call.** Built code that calls a tested function while the file loads makes the joined
  file fail, so a stub added to that file blocks at DONE. A new function can go in a new file.
- A new name the file already holds, such as the same method name on a second class (SR-2).
- A new field, constant or class line in existing code: only through a new or stubbed function.
- Not blocked and not detected: an added import that no stub needs.

## 9. The three texts
Changed in the same build, before the proof with real agents. In meaning:
- `references/schema.md` "Scoped deploy run": SR-1 to SR-19 and the limits, in place of the
  sentences on which files may change, which stub file is used and what is kept at DONE.
- `.claude/agents/lt-author.md` step 8: in a test file change nothing else but those functions and
  new imports. In an existing production file add only stubs of the scope's own functions and the
  imports they need, or put a stub in place of an older function that no earlier slice wrote or
  tested. Any other change BLOCKs the run at DONE. A new function may also go in a new file, and
  must when the existing file calls a tested function while it loads.
- `SKILL.md` step 6: one clause: the run may add such stubs to existing files.

## 10. Acceptance scenarios
Every SR number needs a test, and so does every case under `required_cases` of this change in
the slicing design's `model/containers.json` (not distributed), which lists the critical and major ones.
Finished run `r1` has one test, T1: `split_bill(4, 2) == [2, 2]`. It started when `tax.py` was as
below and `split.py` did not exist. Both files are now committed as shown, in `src/billing/`.
```python
# split.py, built by slice 1               # tax.py, older than r1
def split_bill(total, people):             RATE = 8
    return [total // people] * people      NOTE = """a

                                           b"""
class Invoice:                             def tip_bill(total, percent):
    total = 3                                  return 0
                                           def helper(x):
                                               return x  # pragma: no cover
                                           class Tax:
                                               def rate(self):
                                                   return RATE
```
Each case starts anew; a scoped run adds T2 for one stub. `fresh` is `def fresh(x)`. "Blocks" means
BLOCKED, the file named as changed outside the scope, and the finished run's bytes unchanged. For
AC-6 and AC-7 it means that `outside_changes` returns exactly that one error.
- **AC-1** (SR-1, 11, 13, 16, 19) `fresh` added to `tax.py`, or to `split.py` with `from decimal
  import Decimal` above: each DONE, and T1 and T2 are red at the kept files.
- **AC-2** (SR-13; failed before the trial) `def read_invoice(item: Invoice)` added to `split.py`,
  T2 `read_invoice(Invoice()) == 3`: DONE. The kept file holds `Invoice` and two stubs; T1 and T2
  are red by `NotImplementedError`.
- **AC-3** (SR-13; failed before the trial) `def double(self)` added to `Invoice`, T2
  `Invoice().double() == 6`: DONE, with the same result.
- **AC-4** (SR-13) After AC-2 or AC-3 is built, with `class Receipt: total = 5` built untested, a
  further scoped run adds T3, a function or method that uses `Receipt`: DONE, T1 to T3 red.
- **AC-5** (SR-6 to 10) A stub in place of `tip_bill`, of `Tax.rate`, and of `tip_bill` with the
  signature `(total, percent, cap=9)`: each DONE.
- **AC-6** (SR-1 to 4, 9, 10) Beside a scope's stub in `tax.py`, each of these blocks:
  | Change | Rule |
  |---|---|
  | a scope's stub in place of an older function of `tests/expect.py` | §3 |
  | `import os; RATE = 9`; `helper` returns 1; `NOTE` loses its blank line; an unnamed stub | SR-1 |
  | `RATE = 8` moved below `NOTE`; `helper` deleted | SR-1 |
  | `from decimal import Decimal as Tax`; the new stub is named `RATE` | SR-2 |
  | `from __future__ import annotations`; a stub `__len__` on `Tax` | SR-2 |
  | `fresh(x=print(1))`; `@(lambda f: f)` on `fresh`; `@helper` on `fresh` | SR-3 |
  | `# edited` added at the end; the pragma moved from `helper` to `return RATE` | SR-4 |
  | the stub of `tip_bill` gets `@staticmethod`, or the default `percent=print(1)` | SR-9, 10 |
- **AC-7** (SR-5 to 8) Each blocks: `tax.py` changed but not committed when the run starts; a stub
  class in place of `Tax`; a stub in place of `split_bill` (T1 stubs it); one in place of `tip_bill`
  after slice 1 made it return 1, or first added it, without a test; one in place of `helper`, when
  `r1` also has a test that stubs it and slice 1 built it back as it was (only SR-7 blocks this).
- **AC-8** (SR-16 to 18) `split.py` also holds `HALVES = split_bill(4, 2)`; `fresh` is added:
  BLOCKED naming T1, bytes unchanged.
- **AC-10** (SR-16 to 18) `billing/__init__.py` holds `from billing.tax import tip_bill`; the run
  adds `from billing.split import Invoice` and `def owed(item: Invoice)` to `tax.py`: BLOCKED,
  naming T1, bytes unchanged. Checking only the new test T2 fails this. Without that line in
  `__init__.py`: DONE; putting all stub files into one copy fails this.
- **AC-11** (SR-11, 12, 15) T1 rewritten alone, `split_bill` left built: the gate uses the kept
  file. A scope's stub that neither file holds: the gate's error names the file. T1's file also
  holds a tested `Receipt`, built as a dataclass; its test rewritten alone: DONE.
- **AC-12** (SR-13) A tested class `Receipt`, built as a dataclass, gets its stub back in the joined
  file when a later run adds `read_invoice`: DONE, every test red. The same when the later run
  instead adds a method to a tested, built class `Receipt`.

## 11. Verification
- Tests first, through deploy-testing-forces, driven by the installed scripts. AC-6 and AC-7 call
  `outside_changes` directly. The skill's existing tests stay unchanged and green.
- Then the proof with real agents (`build-order-evaluation.json`, `how_we_know_it_worked`). It
  installs nothing: its project holds copies of the three lt agents whose skill path is the build's
  checkout. It counts only if its transcripts show the checkout's `schema.md` and `lt_run.py` in use
  and no path of the installed skill.

## 12. Out of scope
`--entries new`, hooks, slicing files and the probe (CS-3); a kept test weakened before the run
starts (CS-3).

## 13. References
The slicing design's files (not distributed here; its text is code_army's
  `docs/code-commander/cc-slicing-architecture.md`): `model/containers.json` (cc-testing change 1, points 1-3),
`reviews/contract-plan.json` (CS-1, A1), `reviews/trial-joined-stub.json` (`limits_found`).
