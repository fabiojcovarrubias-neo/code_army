> From runs recorded before the short mutant lists of 30 December 2026.

# Why tests and mutants run one at a time (25 December 2026)

Measured from the recorded runs on this computer unless marked as an estimate. "Extra time" is how long the
one-at-a-time session kept the pass going after the side-by-side session had ended, or ran by itself.

| # | Reason the work ran alone | Tests | Extra time | Is there a real conflict between mutants? |
|---|---|---|---|---|
| 1 | The test changes only its own process (audit hook, patched `Popen`, patched environment, `functools.cache`) | return-rules T1-T3; launcher T1, T2, T5-T11; wc2 T14 | return-rules 387 + 388 s; wc2 0 s; launcher: see 2 | No: every mutant is its own pytest process |
| 2 | The test has its own temporary folder, but the folder is still named as a shared thing | launcher T12, T14-T19; b3-a T2, T7 | launcher 11,745 s in five sessions, together with 1 and 3 (the log cannot split them) | No, if the folder is really pytest's `tmp_path` |
| 3 | The value reaches the code only as an argument | launcher T13 | in 2 | No |
| 4 | The test reads a project file and never writes it | plan-check T19; wc1 T20 | 817 s; wc1 T20 never reached mutants | No |
| 5 | The test uses port 127.0.0.1:9 | wc1 T7, T21 | 4,417 s | Not if nothing listens there (the test wants a refused connection); to be checked in the test |
| 6 | No `determined_by` value | wc2 first contract 35, wc1-standalone 9, split-bill 6 | their recorded mutation sessions still ran side by side (group safe-in, older runner); today's runner would run all 50 alone | No finding either way: nobody judged them |

Total: 17,754 s of 44,227 s in seven passes, 40%.

Other places where work waits its turn:
- Targeted sessions run one after another, and each runs every mutant of the file: launcher sessions 3-5 ran 22
  mutants each to settle 10, 1 and 3 (6,837 s); wc2 session 3 ran 86 to settle 11 (4,173 s).
- `split_waves`: at most one serial group per wave; sessions of a project whose import path points into the project
  (wc1) cannot use copies, so its two groups ran one after the other (in the 4,417 s above).
- Baseline: a test with any resource or any isolation other than `none` repeats one copy at a time, and the suite's
  serial tests run in one process after the batches. Baselines took 181-1,634 s; the share of this is not recorded.
- One very long test: launcher T19 takes 183 s, so no pass that runs it can be shorter than that per mutant.

What the workers of one session share (read in pytest-gremlins 1.15.1): the project copy, the home and temporary
folders, the environment they inherit, ports. What they do not share: the process (`parallel/pool.py`,
`_run_gremlin_test` starts one bootstrap pytest per mutant).

Contracts checked: 21. Part 05's contract has 15 tests and none with a resource or partner, so the "7 tests" are
not in its recorded contract.
