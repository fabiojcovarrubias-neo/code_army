# cc-scaling: intended behaviors (the contract for this design)

cc-scaling makes cc-testing's test and mutant runs as fast and cheap as possible, first on the local computer, then on a larger AWS machine when that pays off.
**By**: F = the owner said it or approved it in answer to a question. Not independently audited; see README.md. T = added by a thread or the coordinator. F behaviors stay. T behaviors may be left out with a reason. Dates are UTC, 2026 unless stated.
Sources: *chat* = the project's private chat, not kept here; *facts* = `findings/facts.md`; *runner-plan* = `aws/runner-plan.md`; *aws-roles* = `aws/roles.md`; *handoff* = the plan of 18 December; its parts cited here are in `older-plan-extracts.md`; *ADR* = a decision record of 19 December; its rows cited here are in `older-plan-extracts.md`; *scope evaluation* = `findings/scope-evaluation.md`.

## Concurrent batches

| Id | Behavior | By | Source |
|---|---|---|---|
| B01 | Tests and mutants run in the largest batches possible. Batches follow one another; everything inside a batch runs concurrently. Nothing runs alone in sequence by default. | F | chat 14 Dec 22:41, 25 Dec 23:59, 26 Dec 00:03 |
| B02 | The processors are the limit on a batch's size. | F | chat 26 Dec 00:03 |
| B03 | A busy computer makes the batch smaller, never one test at a time. | F | standing rule on parallel runs, recorded by earlier threads |
| B04 | Mutation tests that use a shared resource run in the full batches after an audit has confirmed that they can. A finished contract is opened again for this confirmation alone. | F | chat 26 Dec 04:49 and the option pressed |
| B05 | Before a shared-resource test joins: its copies have run together on the real code, and the results match the recorded ones. | T | facts §1 |
| B06 | If free memory is the tighter limit, the batch is smaller and the run says so; never silently. | T | facts §2.3 |
| B07 | The number of processors a run may use is a setting, because other threads use the same computer. | T | coordinator 26 Dec 00:03 |
| B08 | Tests that truly conflict are never in the same batch. | T | coordinator 26 Dec 00:03 |
| B09 | Copies of a test that uses only its own temporary folder overlap, and the suite runs beside them. | T, from B01 | facts §3; scope evaluation item 15 |
| B10 | All runs on one computer share one processor and memory budget, kept in a ledger. | T | handoff §7.14, §9.2; ADR Q-11 |

## Running only what has to run

| Id | Behavior | By | Source |
|---|---|---|---|
| B11 | Tests run only when they have to. After a fix, only the tests relevant to it run again. | F | chat 14 Dec 22:34, 19 Dec |
| B12 | The whole suite runs last, through execute-testing-forces. | F | 19 Dec |
| B13 | After a stopped run, a test is reused only if its three copies all passed and its files have not changed. Each reuse is logged. | F | chat 22 Dec 23:25 |
| B14 | `--full` reruns everything. | F | chat 22 Dec 23:25 |
| B15 | A mutant whose saved result is still valid does not run again, and no mutation session starts when none is left to run. | T, from B11 | facts §3; scope evaluation item 13 |
| B16 | The final round does not repeat the test round when no file changed since. | T, from B11 | facts §3; scope evaluation item 14 (its author advises against) |

## Choosing the machine

| Id | Behavior | By | Source |
|---|---|---|---|
| B17 | Before each run, an estimate decides whether the larger AWS machine is worth starting: only when the time it saves clearly beats the time to start it. Otherwise the run stays local. | F | chat 16 Dec 18:32 to 18:42 |
| B18 | The choice minimizes total time and cost, with as many processors as the tests need. 32 is not a ceiling. | F | chat 25 Dec 23:56, 26 Dec 01:13 |
| B19 | Coding and writing never run on the large machine. It is up only for tests and mutants. | F | chat 16 Dec 18:01, 18:41 |
| B20 | It does not scale up and down in quick succession. | F | chat 16 Dec 18:06 |
| B21 | The estimate uses recorded times of each test and mutant, and the longest single one. With no recorded times the run stays local and says so. | T | coordinator 26 Dec 01:13; `ptm_scale.py` |
| B22 | A run with a mutant whose time limit is over 9 minutes stays local. | T | runner-plan 7 |
| B23 | Runs inside a Code Commander run stay local until its contract changes. | T | `history/report-23-to-25-december.md`, item 15 |

## Scaling up and down

| Id | Behavior | By | Source |
|---|---|---|---|
| B24 | The larger machine is a separate AWS test machine, stopped when idle. It is resized while stopped, started, used and stopped. The computer and its session are never touched. Vertical scaling. | F | chat 21 Dec 01:14, 01:26 |
| B25 | The machine is on-demand, not spot, and there is a list of other sizes for when AWS has none of the first. | F | chat 21 Dec 01:18 to 01:26 |
| B26 | If AWS has no machine or cannot be reached, the run is done locally and says so. Falling back is never silent. | F (never silent), T (the rest) | 19 Dec; the same report, item 9 |
| B27 | Scaling up and down is reliable: nothing is lost. Results are saved as they finish, and a run that was cut off continues with only what is missing. | F | chat 16 Dec 18:32, 18:42 |
| B28 | The machine switches off when the tests end. Idle time is unacceptable. | F | chat 26 Dec 01:11 |
| B29 | The results are saved and checked before it switches off. A failed copy is repeated for at most 5 minutes; then it switches off anyway and the next start copies first. | T | runner-plan 4, 5 |
| B30 | The switch-off has several independent layers, so it happens even if the computer, the connection or the test command fails. | F (layers), T (values) | chat 16 Dec 18:42; runner-plan 5 to 8 |
| B31 | Layer values: 5 minutes with no command; 10 minutes under 1% of a processor; the computer asks AWS to stop after 5 minutes without an answer. | T | runner-plan 6 to 8 |
| B32 | At most 1 hour and $1 for a run, whichever comes first. | F | chat 26 Dec 01:11 |
| B33 | All starts of the machine for one run count together. A start with too little time or money left is refused. | T | runner-plan 1 |
| B34 | The aim is under 5 minutes and under $0.10. An aim, not a limit. | F | chat 26 Dec 01:11 |
| B35 | The source is sent as exact files with a checksum list, checked on arrival. Results come back as files, checked the same way. | T | handoff §7.6, §9.3 |
| B36 | One pass runs on one machine. | T | the same report, rule at the start of the plan; handoff §7.7 |
| B37 | Each run records its times, processor time and cost. | T | scope evaluation item 8; handoff §7.10 |

## Trust in the results

| Id | Behavior | By | Source |
|---|---|---|---|
| B38 | No check gets weaker because of scaling. Tests stay game-proof and on the right seams. Verdicts do not depend on batch size or machine. | F | chat 14 Dec 22:41; project rule |
| B39 | A test that fails only from overload counts as a pass if its whole file passes alone. One repeat; every case is reported. | F | chat 23 Dec 15:34 |
| B40 | A mutant stopped only by a time limit caused by crowding does not count as killed. | T | coordinator 26 Dec |
| B41 | A coverage scan that was cut short is never used as complete. | T | facts §2.1 |
| B42 | A mutant that looks killed only because its module could not start does not count as killed (`python -m`). | T | facts §2.4 |
| B43 | A test past its own limit is ended with its whole process tree. | T | `ptm_item_tree.py`; ADR Q-17 |
| B44 | No test or requirement contains a short wall-time limit. Concurrency is proven by overlap. | F | standing rule |

## Ownership and safety

| Id | Behavior | By | Source |
|---|---|---|---|
| B45 | The runner sits under execute-testing-forces, which stays the only thing that runs tests and mutants. Code Commander uses it through that skill. | F | 19 Dec; chat 21 Dec 01:26 to 04:22 |
| B46 | Only deploy-testing-forces writes or repairs tests. | F | 19 Dec |
| B47 | Secret files are never opened or sent. A test that needs one is reported and not sent. | F (never opened), T (the report) | project rule; the same report, item 13 |
| B48 | The AWS user may do only what a run needs; the test machine itself cannot start, resize or stop machines. Files in the bucket are deleted after 7 days. Budget alert at $50. | F | AWS setup answers, 25 Dec; aws-roles |
| B49 | No inbound port: commands go through AWS Systems Manager and files through a private bucket. | T, in the setup the owner approved | aws-roles |
| B50 | With AWS not set up or switched off, local runs work the same. | T | handoff §8.8 |

## Not behaviors of the design

- Dev Drive (the owner, 26 Dec 00:52): a setup step for the computer, measured before any work moves. It stays open.
- Trial run on AWS: a build step, waiting for the owner's sign-in.
- Linux process and memory readings (ADR Q-17 to Q-20, handoff PH-6b): facts for the coding stage.
