# Probes

One-off scripts from 24 to 26 December 2026, kept as they were except for private paths. They are not maintained. Results marked * were reported in the work thread; no separate record was kept.

| Files | Question | What came out |
|---|---|---|
| `speed.py`, `reasons.py`, `serial.py`, `confirm.py` | Why do tests and mutants run one at a time? | 40% of the time of seven older runs was one-at-a-time work: `../findings/why-work-waits.md` |
| `model.py`, `knee.py`, `hours.py`, `limits.py`, `estimate.py` | What would more processors bring, and at what cost? | Estimates only, in `../aws/roles.md`: 32 processors about 40% faster than 16 on two large runs, almost nothing on small ones |
| `startup.py`, `startup2.py`, `startup3.py`, `startup.sh` | What does starting one pytest process cost? | * 6.2 to 7.2 processor seconds; 4.9 to 5.1 without langsmith; 3.7 to 3.8 also without the Gremlins plugin |
| `mutant_start/` | The same for a real mutant's process | Never run; see its README |
| `t19.py`, `many.py`, `av_files.py`, `av_count.py` | Why is one launcher test so slow? | * Writing and first reading 10,000 new files; antivirus is the likely cause, not proven |
| `turn.py` to `turn5.py`, `names.py`, `one.py` | Tests and broken variants for `../code/cc-scaling-vm.patch` | At an earlier commit every broken variant was caught, except that one path rule had no test. The money limit added last has no variant |
| `linux/` | Do the skill's tests pass on Linux? | Yes, under WSL on 24 December, with 7 tests skipped by design |
