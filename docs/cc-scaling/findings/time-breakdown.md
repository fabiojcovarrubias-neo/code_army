# Where three full runs spent their time

The full runs of cc-slicing pieces 3, 5 and 1 (`cs3-full-4`, `cs5-full-1`, `cs1-full-1`), 31 December 2026 and 1 January 2027, on 16
processors. Minutes, rounded.

| Step | Piece 3 | Piece 5 | Piece 1 |
|---|---|---|---|
| 1. Every test three times, then the whole suite once | 16 | 10 | 12 |
| 2. All tests once without a mutant, one by one, and a scan of which test reaches which line | 16 | 8 | 10 |
| 3. The mutants | 6 | 10 | 6 |
| 4. Step 1 again | 16 | 10 | 12 |
| 5. Step 2 again | 16 | 8 | 9 |
| **Total** | **71** | **47** | **50** |

**Protects trust:** step 1 (unstable tests, and tests that only fail together), step 2 (the tests pass without a mutant, and the right
tests are found for each one), step 3, and partly step 4: no file had changed, but three more copies can still expose an unstable test.

**Looks like waste:**
- Step 5: every mutant's result came from the saved ones. A written rule (schema D15) requires the step under `--full`.
- Waiting inside steps 1 and 4: a test with its own temporary folder runs its three copies one after another, and the suite starts after
  the last copy. In piece 3's step 4 the copies took 12 minutes and the suite 3. Overlapping them could save about 6 minutes each time. It
  is not proven safe, and accepted tests fix today's behavior.

Memory did not hold these runs back: all 16 workers were granted.

**Measured:** steps 1, 4 and 5; steps 2 and 3 together; the 12 and 3 minutes; the workers. **Worked out from file times:** the split
between steps 2 and 3. **Estimated:** the 6 minutes. **From reading the code:** the purpose of each step, and what is called waste.
