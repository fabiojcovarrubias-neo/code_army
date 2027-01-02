> Kept as history. Steps 7 to 15 are the older AWS plan; aws/runner-plan.md is newer. The quota named here is out of date. `step4/aws-roles.md` is now aws/roles.md, and `step4/linux/` is probes/linux/.

# cc-scaling: report and plan, updated 23 December 2026

**Step 3 is committed** in the source repository on `claude/cc-scaling` as `8e9bfe08` (worktree `<WORK>/cc-scaling-gr`), not pushed, merged or installed. See "Step 3" below. The next three sections describe the runner before Step 3, as it stood on the morning of 22 December.

## The runner before Step 3
- The runner patch is applied in its own worktree, `<WORK>/cc-scaling` (branch `claude/cc-scaling` of code_army). Nothing is committed, pushed, merged or installed, and nothing was done on AWS.
- Ten audits by the real master-coder-ICAA auditor found 3 critical and 25 major problems. All are fixed, within the small limits listed below. The last audit found nothing critical or major.
- After the first version of this report, leftover-process detection was added. It is **provisional**: you can still turn it down.
- **All new tests pass on this computer and on Linux** (59 passed on Windows with 4 Linux-only skipped, 61 on Linux with 2 Windows-only skipped). They were first run at 3:20 AM, once the other thread's runs had finished, and passed without a change to the code.
- **Mutants:** 125 were made on Windows and 34 more on Linux. They showed no fault in the code, but gaps in the tests. I added tests for each real gap and confirmed that the mutants behind them are now caught. By my reading, the mutants still alive do not change what the runner does (for example, whether a record type is read-only), or belong to the other system.
- The skill's other tests were not rerun. The only existing file changed is `tests/conftest.py`, which gained two fixtures.
- The drift check found no critical or major drift.
- The Graphify code map was rebuilt from the final code. It is in `<NOTES>/graphify-out`, outside the repository.

## What the audits changed
- Results are filed only after a check confirms the source did not change while they ran. Before, a crash or a failed check could leave results from the wrong source.
- Ctrl-C on Windows could record a killed test as a real result. It cannot now.
- If a process cannot be ended, every later run is refused and told which processes to end.
- A machine that briefly runs out of memory no longer stores a permanent "could not start" result.
- `.env` files are no longer copied into git's object store when the source is identified. I found this one myself.
- Several tests could pass without proving their claim, or fail on a busy machine. They were rewritten.

## Leftover processes (provisional)
Stopping the runner hard, or a test that starts a separate session of its own, could leave processes running unseen. A resumed run could then start the same test beside them. Now:
- **Windows:** every test runs inside a Windows job. The system ends everything in it when the runner dies or the test times out.
- **Linux:** the runner records each running test. The next run refuses to start while any of its processes are alive, and names them. A timeout also ends processes in separate sessions.

Small limits remain on Linux, and the module states them. The main one: a process with a session of its own whose parent has already ended is not found. Both halves are tested on their own system.

If you turn it down, `ptm_item_tree.py` and its tests go, and the two gaps return as stated limits.

## The three ignore lines
They tell git not to treat the test tools' own output as part of the project:
- `.proving_tests/`: the run folders with each run's state and evidence.
- `.gremlins_cache/`: saved mutant results.
- `coverage/`: the mutation and coverage reports.

They are committed in the source repository as `db9c1948`. The runner no longer refuses to start without them, because Step 3 identifies the source by the files the tests depend on.

## Plan for the next steps

Rule behind the plan: one execute-testing-forces pass, from `init` to its last step, runs on one machine. Its time limits for mutants are measured on that machine, and its run folder holds that machine's paths.

Two things differ from the first design:
- **No separate AWS backend.** The VM you chose runs the whole skill, with the local backend inside it, instead of receiving tests one by one.
- **`ptm_gremlins` stays unwired for now.** Full group sessions already resume through their own cache (targeted proof sessions start again, as today), and your decision C2 does not let a stored session count as complete.

### Step 3: run test copies through the local backend (done)
1. The three modules are ported to the source repository. The new `scripts/ptm_copies.py` owns `per_test_runs`, moved out of `ptm_baseline.py`. The suite run stays as it was.
2. A copy that passes its time limit ends with its whole process tree. If the tree cannot be ended, the run is blocked and a new run starts with its own store.
3. After a stopped run, on the same commands and files and never under `--full`, only a test whose three copies all passed is reused, and each reuse is logged in `evidence/runs.jsonl`. Every other test runs again whole.
4. The source identity is a digest of the files the tests depend on, not a check of the whole git tree, so it also works where there is no git. It does not see changes to installed packages, settings, data files or the environment. Item 3 is the accepted correction for that.
5. Cost of the check on the source repository's 1,371 Python files: 85 seconds on the first read, about 2 seconds after that. The slow first read is not explained. The whole-tree check took 12 to 14 seconds each time.
6. Evidence: the last audit found nothing critical or major, 12 of 12 broken variants were caught, and the whole suite plus the two outside test files that use these scripts passed on Windows.
7. The Linux run needed before Step 4 was done on 24 December on the Step 4 branch, which contains this version. Not done: an old-against-new comparison on a project without git (the hard-kill proof there passed, on the version before the last small fixes).

### Step 4: run a whole pass on the test VM
Status, 24 December, 6:20 AM: Step 3 is merged into local main (`0b5bce29`, not pushed). On `claude/cc-scaling-vm` (`8abfb23b`), items 8 and 13 and the local side of 9 to 11 are written and audited until a round found nothing critical or major (eight rounds on the code, two on a later change to one test). On `8abfb23b` the four small test files passed (166 tests) and every broken variant is caught, except that the long-path handling in `project_files` has no long-path test. `test_ptm_mutation.py` passed on Windows (22 tests, 25.5 minutes). All 23 test files of the skill passed on Linux (Ubuntu 22.04 under WSL, Python 3.12), with 7 tests skipped that apply to Windows only or to a stated limit; files that first failed did so because the test setup lacked plugins or folders, and passed once it had them. The other Windows files were not rerun on this branch: only their Linux run covers them here. `step4/linux/` holds the scripts. Drafts of item 7's setup script and of the two roles are in `<NOTES>/`. Still to write: sending the skills with each run (the VM does not hold them, unlike item 7's list), the check from this computer that stops a VM left on, the AWS side of `Cloud`, the command launcher on the VM, and the use of these modules in `ptm_run.py`.
25 December: the AWS account exists (REGION, vCPU quota 5, 32 requested). `step4/aws-roles.md` holds the fitted roles, settings, proposed limits and the plan for a smaller quota. Still to write as well: the refusal of a start that could pass the money limit, and treating a quota refusal like a lack of capacity.
Known limits: secret files are recognised by name only, so the first real run (item 14) first shows the owner the list of files to be sent. A secret inside an ignored folder with an ordinary name is neither sent nor reported. Pressing Ctrl-C while the VM is being stopped gives no warning that it may still be on. Where sessions run side by side the estimate can be too long, so some passes stay local that would gain. The caller must list only sizes that beat this computer, pass only logs of local passes, and put an inner folder before its outer one in `PathMap`. Before sending agents' files, the caller must let `bring_back` repair a replacement that stopped halfway. Numbered copies such as `server.key2` are not recognised as secret, and `my_sacred.json` is held back. An error other than a lost connection while following a command does not say that the VM is still on. The estimate assumes half of each step cannot be sped up until item 14 measures it. If this computer sleeps while it follows a command, one failed check on waking stops the VM. Relative Windows paths in command arguments are not translated. A Windows file lock while the run folder is replaced shows a raw error, and the next return repairs it.

7. Build the VM once: operating system, Python 3.12, packages outside the project, pytest-gremlins, git, the skills, the AWS agent and CLI. Prove there that a process and all its children are really ended.
8. Add a whole-pass estimate to `ptm_scale`, read from the seconds and workers in `evidence/runs.jsonl` of earlier runs. Without earlier runs the pass stays local and says so.
9. Start: resize while stopped, start the VM, send the exact source files with a checksum list, run `init` there. If AWS has no capacity, other sizes with the same processor type are tried only before `init`; if none starts, say so and run locally. A pass whose VM was stopped restarts at the same size, or waits and says so.
10. The VM's run folder is the only authoritative one; the copy here is read-only except for the files agents write. Every `ptm_run.py` command after `init` runs on the VM: send the changed project and agent files, run it (detached if it can run tests), poll a status file, bring back the run folder and check its list. Paths in what it prints are translated both ways.
11. Stop the VM after the last step or the idle window. A timer on the VM enforces the idle window and the maximum lifetime, a running command is never idle, and a check from this computer stops a VM left on. Shutdown is set to stop, not terminate.
12. Transport: AWS Systems Manager and one storage bucket, no inbound port, outbound HTTPS allowed, an explicit time limit per command. Results come from files, never from command output.
13. Secret files are never sent. A test that needs one is reported.
14. First real run: one small fixture project on a small size, compared with the local verdicts. Then one scaling measurement to calibrate item 8.

### Later: Code Commander
15. Code Commander's hooks read only `ptm_run.py` commands and run folders on this computer, and its audit reuses that run's interpreter path. Until they accept remote runs, every execute-testing-forces run inside a Code Commander run stays local. Step 4 serves runs started outside it. Changing that needs a contract change you approve.

### Needed from the owner
For Step 3: a yes to merging `claude/cc-scaling` to main, and then to refreshing the installed skill.

Only before Step 4:
- AWS account and Region, and a vCPU quota for the largest size wanted (a new account starts at 5).
- A sign-in method (`aws login` is the simplest for one account), and Linux or Windows on the VM (Linux recommended).
- Limits: maximum cost and time per run, and the idle window. The disk is charged while the VM is stopped.
- A yes to sending the project's source to AWS, to the exact text of the two roles, and to creating the first resource.
- If you use auto mode: the bucket's entry in `autoMode.environment`, which you add yourself.

### Time (Claude's working time)
- Step 4: about 5 to 6 hours after the account is ready. Also a guess, with nothing to compare with.

## Files
In `<WORK>/cc-scaling-gr/.claude/skills/execute-testing-forces/`: `scripts/ptm_backend.py`, `ptm_item_tree.py`, `ptm_scale.py` and `ptm_copies.py`, with their tests. The code map of the committed skill is in `<NOTES>/step3/graphify-out`.

The plan was checked by an evaluator-auditor pair against the Code Commander contract, the skill's code, and the current AWS and Claude Code pages. Round 1 asked for 5 major corrections; round 2 passed. Its last wording corrections, and item 5, came after that round.

## Minor findings left open, by rule
- If the disk is full, the block that follows a failed kill cannot be written.
- Finding duplicate items is slow for requests of about 10,000 items.
- Past run times are read by parsing every stored result in full.
- A brief antivirus lock on Windows can drop unfiled results, which then run again.
- A git failure is reported without git's own message.
- Very long commands on Linux and wrong-architecture programs on Windows fail the run instead of becoming a result.
- One test needs two Python starts within 20 seconds, so extreme load could fail it falsely.
- `ptm_concurrent.py`, existing code, skips `.env` files only in lower case when it copies a project.
- On Linux, a new process started in the very moment its tree is being stopped could still be missed.
- Two of the new tests are weaker or slower than they could be when the code is broken: one can miss its defect on a very busy machine, one would hang instead of failing.
- `_kill_tree` is a private function used across modules.
- From Step 3: `ptm_final.py` counts a reused test both as reused and as run.
- Some non-English test output may be garbled on Windows.
- A report file held by another program raises a raw error out of `advance` instead of a counted refusal.
- The case where the copies folder cannot be emptied has no test.
- The test of a timed-out copy could prove less on a very slow computer, and one test helper can race with itself, as it could before.
- The refusal after a failed kill names `clear_block`, which no command offers.
- The header of `ptm_loop.py` still names `ptm_baseline.py` as the owner of the green runs.
- `ptm_scale.py`, `stored_keys` and `clear_block` have no production caller yet.
- One call in `ptm_copies.py` passes the same information twice.
