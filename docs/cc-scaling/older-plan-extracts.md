# Extracts of the older plan

Only the parts that behaviors.md cites. The plan (18 December 2026) and the decision record (19 December) are not public. Line numbers and section numbers
that lead elsewhere point into the unpublished text. Where the owner's later rules in findings/facts.md differ, those win: for example, one test
machine is stopped and kept, not terminated after each run.

## Plan, section 7.6 Transfer and integrity

**S3 and SSM facts** [VERIFIED: https://docs.aws.amazon.com/AmazonS3/latest/userguide/checking-object-integrity-upload.html].
- Algorithms: CRC64NVME (default), CRC32, CRC32C, SHA-1, SHA-256, MD5, XXHash64/3/128 and SHA-512. A mismatch is rejected with `BadDigest`.
- Multipart full-object checksums exist **only for CRC64NVME, CRC32 and CRC32C**. SHA-256 is composite only for multipart uploads.
- CopyObject of a multipart object changes its checksum value.
- A single PUT holds up to 5 GB.
- SSM Run Command returns only the first **24 000 characters** of output by default. Full output needs an S3 bucket or CloudWatch Logs, set when the command is sent; CloudWatch receives it every 30 s or 200 KB (https://docs.aws.amazon.com/systems-manager/latest/userguide/sysman-rc-setting-up-cwlogs.html).

**Proposed transfer chain** [PROPOSED].
- **Up.** Build the source snapshot from `git archive` of a named commit, plus the run's contract and state files. Compute a SHA-256 manifest locally, using the same file digests ptm already records (§4.A.6). Upload the archive and the manifest separately, and recompute on the instance before any step.
- **Down.** Return the whole run folder as one archive with its manifest. The local side recomputes the hashes; S3's composite value is never taken as an object SHA-256.
- **Verdicts.** Never read a verdict from Run Command stdout. Verdicts come only from the run folder's own files.
- S3 Object Lock for receipts is [OPEN: lead S45, not re-verified].

## Plan, section 7.7 Evidence across local and remote runs

§4 ties evidence to one root and one machine [VERIFIED in §4, the derivations marked there].
- **Gremlin ids** carry the md5 of the file's absolute path. They are mapped back only for mirrors of the same run (§4.B.2, D.3).
- **Coverage artifacts** are current only while their recorded file digests hold (`current_artifact`, §4.A.6). Coverage data also records file paths. ptm's `coverage.rc` holds only `[run]` `source =` absolute paths and no `[paths]` section (`write_coverage_rc`, `ptm_baseline.py:439-449`) [VERIFIED], so data from another root is not remapped.
- **Line endings.** `.gitattributes` on main forces `eol=lf` only for `.specs/**`, `.planning/assurance/**`, `tests/**` and `.claude/hooks/*.sh` [VERIFIED]. Production files and the skills follow `core.autocrlf`. A Windows checkout and a Linux checkout can therefore give different digests and `code_sha256` for the same commit, and no artifact carries over [derivation].
- **Timing limits** (`plain_seconds`, suite seconds) carry the measuring machine's load (§4.B.4).

**Proposed rule** [PROPOSED]. One execute-testing-forces run, BASELINE to FINAL, runs wholly on one host. A remote run returns its complete run folder and is never merged with local evidence. Code Commander's independent re-execution (`cc-completion-auditor`) stays a separate run on its own host and does not reuse the remote run's artifacts. This keeps I-2 (deterministic attribution), I-3 (mutation identity) and I-4 (evidence provenance) from §6.

## Plan, section 7.10 Release and cost

**AWS facts** [VERIFIED].
- **Shutdown behaviour** (https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/Using_ChangingInstanceInitiatedShutdownBehavior.html):
  - an OS-initiated shutdown of an EBS-backed instance stops it by default;
  - `InstanceInitiatedShutdownBehavior=terminate` changes that;
  - the attribute does not apply to `StopInstances` or the console;
  - `halt` does not shut down the instance, which keeps running.
- **Termination** is permanent. Instance charges end at `shutting-down` / `terminated`. A stopped instance bills EBS (stop/start page above).
- **Budgets** data updates "up to three times a day", typically 8–12 hours apart. Charges can exceed a threshold before any notification (https://docs.aws.amazon.com/cost-management/latest/userguide/budgets-managing-costs.html).
- **Budget actions** can apply an IAM policy or SCP, or target specific EC2 or RDS instances (https://docs.aws.amazon.com/cost-management/latest/userguide/budgets-controls.html). Which instance operations they run was not read [OPEN].

**Release design** [PROPOSED].
- Budgets cannot be the kill switch. Two independent releases are needed, and **neither may destroy an unreturned run folder**:
  - **on the instance**: a lifetime timer started at boot. At its deadline it stops starting units, uploads the run folder with its manifest (§7.6), and then shuts the OS down. `InstanceInitiatedShutdownBehavior` stays `stop`, so a failed upload leaves the EBS volumes, and the evidence, in place;
  - **from the laptop**: a reaper in the AWS resource manager. It terminates a tagged instance **only after** it has downloaded the run folder and verified it against the manifest. A stopped instance whose folder has not been verified is reported, never terminated.
  - **hung instance**: a tagged instance still `running` past its deadline, with no verified run folder (the boot timer did not act), is stopped by the reaper with `StopInstances`. That API shuts the instance down, gracefully by default, and the stopped instance "retains its root volume and any data volumes"; instance usage is no longer charged, volume usage is; `Force` is for an instance stuck in `stopping`, forces the stop after the graceful timeout and is not recommended for Windows; instance store-backed instances cannot be stopped (https://docs.aws.amazon.com/AWSEC2/latest/APIReference/API_StopInstances.html) [VERIFIED]. So the image must be EBS-backed [derivation]. The run folder is then recovered from the stopped instance's volume, by a start in a recovery mode that only uploads, or by attaching the volume to a recovery instance [PROPOSED; the choice is OPEN], and the verified-return-then-terminate path above follows. No path terminates first.
- Both releases are needed because the laptop can sleep and the instance can hang. The worst case is a stopped instance that bills EBS and any Elastic IP (§7.4) until the user decides.
- **Deadline length.** It comes from the user's time budget for the run [OPEN, §7.2]. It bounds billing only. It is never a test or verdict bound and never a short wall-time limit (`a standing rule`) [USER-DECISION].
- An OS shutdown or termination ends every process, so it is also the backstop for the POSIX and timeout gaps of §4.B.4 and D.2 [derivation].

**Cost** [PROPOSED; the rates are OPEN].
- Estimate = instance hourly rate × seconds (60-second minimum) + EBS GB-months pro rata + S3 + transfer.
- Windows adds the licence-included rate of **$0.046 per vCPU-hour** [VERIFIED: https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/optimize-cpu.html]. That is $2.944/h on 64 vCPU and $8.832/h on 192 vCPU on top of the Linux-equivalent rate [derivation].
- Read the rate at launch from the Price List API [OPEN: lead S40, not re-verified] and write it into the run record with the measured seconds.
- Reconcile later with billing data. Cost-allocation-tag timing is [OPEN: lead S39].
- The limit per run is a user decision [OPEN].

## Plan, section 7.14 A unified global resource controller [PROPOSED throughout]

**Goal.** One budget covers, on each host:
- ordinary per-test processes (layer A1);
- suite batches (A2);
- Gremlins sessions and their `--gremlin-workers` (B);
- Code Commander's own proof re-executions, which today sit outside every budget (§3.0, §4.D.1);
- the decision to place a whole run on AWS capacity.

**Constraints, binding on every option.**
- **ptm's formulas stay authoritative.** A grant may lower a pool to what is free in the shared budget, never raise it above `size_workers`, `batch_count` or `workers_for`.
- **Floors and caps are kept.** The D22 floor (N ≥ 2 when S ≥ 2, a user ruling) and the beside-mode cap (§4.A.4) stay. The floor can exceed the free budget, so it must count as a reserved minimum that may oversubscribe, as it does today.
- **Gremlins.** Serial groups keep one worker. `split_budget` keeps its rule (§4.B.2).
- **Evidence.** It stays start and end stamps; a grant record is not evidence of parallelism (§4.D.5).
- **Ownership** follows the brief's split [USER-DECISION per the brief]:
  - the lease call belongs in the testing-forces shared runtime, where `size_workers` lives (`tf_tests_phase.py:279-286`);
  - provisioning and placement belong to the AWS resource manager;
  - Code Commander requests and reports but computes no budget.
- **Failure handling.** An unreadable or corrupt budget must give an explicit status, never a silent fallback to unshared sizing (a standing rule). Whether that status refuses the step or runs at the floor is a routine technical choice (13.B Q-14) [OPEN].

**Options.**

| Option | How it works | For | Against |
|---|---|---|---|
| **A. Host lease ledger** | One file per host with CPU tokens = `os.cpu_count()` and memory in M units, under a cross-process lock (`msvcrt` / `fcntl`, the pattern Code Commander's `ledger.tsv` already uses, `run_state.py:42-58`, §6.1). Each pool reads its formula result, leases min(result, free tokens), and releases on exit. Stale leases are reclaimed by PID liveness. | Smallest change; single host; reuses the historical slot-ledger proposal (`parallel-state-evaluation.md` §3.6) [HISTORICAL] | Per host only; stale-lease edge cases; the Gremlins pool's internal processes (about 1 + 3w) are invisible beyond `w` |
| **B. Controller service** | A long-lived local process answers grant requests over a socket, can pre-empt, and calls the AWS resource manager to add capacity. | Global view; queueing and priorities | New daemon and single point of failure; more code and state; liveness across laptop sleep |
| **C. Hierarchical: A per host + run placement** | Every host, laptop or EC2, runs option A. The AWS resource manager places whole runs (never shards, §7.7) on a host whose ledger has room, or launches a fresh instance (§7.4) under the user's cost ceiling. | ptm's formulas unchanged on each host; no cross-host evidence merge; matches "one run per host" | Placement is coarse (a whole run); quota and launch latency gate the first remote run |
| **D. Static shares** | The coordinator gives each concurrent run a fixed CPU share through a new cap input to `size_workers`. | No lock, no daemon | Idle shares are wasted; it needs a new input in the shared runtime; a share below 3 meets the `split_budget` oversubscription (§4.B.2) |

**Trade-off summary** [derivation]. A or C fixes the observed contention: WC-1 got N = 2 at busy 13.94 (§7.1). C is the only option that also covers remote capacity without breaking I-2 to I-4. B adds what neither needs at one-user scale.

The choice is a routine technical choice (13.B Q-11) [OPEN]. The recommendation of this section is **C, built in two steps**: A first, then the placement layer [PROPOSED].

## Plan, section 8.8 What does not change

- PARALLEL rules, W and N formulas, the D22 floor, Gremlins groups, waves and mirrors, attribution, triage verdicts, caps, and the evidence-record rules all stay as they are [EXISTS].
- Code Commander's implementer, diagnoser, proof author and auditor keep their contracts. The new pieces are the runner adapter, the state mapping, digest binding and receipts.
- The AWS resource manager never sees a test id, mutant or verdict. It moves whole runs, commands and files.

## Plan, section 9.2 Lease ledger (8.3.1, §7.14 option A)

**File.** `<host lease dir>/ledger.json`, guarded by an exclusive cross-process lock (`msvcrt.locking` / `fcntl.flock`, the pattern of `run_state.py:42-58` [E]). Every field below is **N**.

| Field | Type | Meaning |
|---|---|---|
| `schema` | `"lease_ledger/1"` | |
| `host` | string | host id: the instance id, or the machine name locally |
| `capacity` | `{cpu_tokens: int, memory_units: int, unit_bytes: int}` | `cpu_tokens` = `os.cpu_count()`; `memory_units` = ⌊the `available_memory()` reading / `unit_bytes`⌋ when the ledger is created. Capacity refresh is [OPEN] |
| `leases[]` | list | one entry per held lease |
| `leases[].id` | uuid | |
| `leases[].pid`, `leases[].started` | int, float | holder process id and its start time, for PID-reuse safety |
| `leases[].site` | enum `L-1`…`L-5`, `lease-run` | 8.3.1 |
| `leases[].run` | string | the run folder, or `cc:<run>` for the wrapper |
| `leases[].requested`, `leases[].floor`, `leases[].granted` | int | 8.3.1 grant rule |
| `leases[].booked_tokens` | int | what was launched: `granted`, or Σ budget for L-5 |
| `leases[].booked_memory` | int | `booked_tokens` × ⌈M / `unit_bytes`⌉ |
| `leases[].acquired` | ISO time | |
| `overshoot` | int | max(0, Σ `booked_tokens` − `cpu_tokens`), recomputed at every write |

**Protocol.**
1. **Acquire at sizing**, under the lock, in one step: reap stale leases (step 5); free = capacity − Σ booked; `granted = max(floor, min(requested, free))`; append the lease; write atomically (temp file, then `os.replace`, as `tf_evidence.py:34-39` [E]); unlock. Return `granted`.
2. **Grant feeds launch.** The caller partitions or launches with `granted` (8.3.1), and sets `booked_tokens` before the launch if it differs, as with L-5's Σ budget.
3. **Hold** for the pool's lifetime. No heartbeat is needed while the PID lives.
4. **Release** on scope exit, including exceptions: remove the entry under the lock.
5. **Reap.** An entry whose `pid` is not alive, or whose process start time differs from `started`, is removed. A reaped lease is logged with the reaper's pid, and never silently.
6. **Failure.** A ledger that cannot be locked, read or parsed raises a named error. Whether the step then refuses or runs at its floor is [OPEN, §13] (§7.14).
7. **Floor wait or overshoot** is [OPEN, §13] (8.3.1). A-064 stays unresolved (8.3.1).

## Plan, section 9.3 Run identity, snapshot manifest, artifact manifest

**`run_identity/1`** (written by the AWS resource manager at launch and by Code Commander for a local run; all **N** unless marked):

| Field | Source | Meaning |
|---|---|---|
| `run_id` | E: `state.json` `run_id` | |
| `host`, `instance_type`, `region`, `image_digest` | AWS resource manager | `local` for a laptop run |
| `project_root` | E: `state.json` `project` | the absolute root the evidence is bound to (§7.7) |
| `source_commit` | `git rev-parse HEAD` | |
| `source_tree_sha256` | SHA-256 over the snapshot manifest's sorted `path\0sha256\n` lines | git-ignored inputs included explicitly (R-4) |
| `python` | E: `state.json` `python` | |
| `python_version`, `platform`, `start_method` | interpreter probe | `multiprocessing.get_start_method()` (§7.12) |
| `uv_lock_sha256`, `requirements_dev_sha256` | file hashes | |
| `gremlins_version` | E: `GREMLINS_VERSION` "1.15.1", enforced at INIT (`ptm_run.py:100, 200-210`) | |
| `bundle` | `{version, sha256, skills: {testing-forces: sha256, deploy-testing-forces: sha256, execute-testing-forces: sha256}}` | **C-1**: each skill's sha256 is taken over its installed folder's sorted file manifest. `bundle.sha256` is taken over the three, so the unit is one id |
| `rate_at_launch`, `seconds` | AWS resource manager | cost record (§7.10) |

**`snapshot_manifest/1`** (upload) and **`artifact_manifest/1`** (download) share one shape:

| Field | E/N | Meaning |
|---|---|---|
| `schema`, `run_identity_sha256` | N | binds the manifest to 9.3 |
| `kind` | N | `snapshot` or `artifact` |
| `archive` | N | `{name, sha256, bytes}`: a locally computed SHA-256 of the whole archive, never S3's composite value (§7.6) |
| `files[]` | N | `{path, sha256, bytes}`: POSIX relative path, sorted |
| `excluded_names[]` | N | name patterns refused without opening: `.env`, `.env.*`, `*.env` (§7.11; matches `NOT_MIRRORED`, §4.B.2 [E]) |

**Coverage-context rules kept** [E, §4.A.6], and verified on download:
- An artifact manifest carries the run folder unchanged: `measure/`, `coverage.rc`, the per-test artifacts and their records, and `evidence/`.
- Every per-test artifact keeps its static context `PTM_TEST_<sha256(node id)>` (`ptm_depmap.artifact_key` / `artifact_context`, `:52-59`), its data file, and its published digests (`publish_artifact`, `:76-87`).
- Nothing is renamed, recombined or path-remapped. Suite `coverage.data` stays timing-only (D23).
- **Refusal rules on download.** A manifest that lists a combined `.coverage` from another host's root, or whose `project_root` differs from the run identity, is refused.

## Plan, phase PH-6b Runtime hardening for Linux (local code, tested locally and later on the PH-9 host)

- **Goal.** Fix the Linux-specific gaps in how the runtime reads resources and kills processes.
- **Owner.** The testing-forces runtime and execute-testing-forces, in **the source repository `main`**.
- **Inputs.** the 13.B choices Q-17 to Q-19, and **Q-5 (the extent of K-27)**. If the user rules these fixes are portability, they go to code_army only, and this phase moves there (PH-2's owner). Otherwise they go to source `main`. PH-6b runs after PH-6, because both change the testing-forces runtime and only one writer may change a skill at a time.
- **Closes.**
  - C-6: the Windows ≤ 61 clamp, which only lowers counts.
  - C-7: the POSIX kill of gremlin process groups [design OPEN].
  - C-8: MemAvailable and cgroup quotas.
- **Exit gate.** Tests use fixture readings from the real reader functions, fed by files in the `/proc` format.
  - Broken variants the suite must kill:
    - MemFree read instead of MemAvailable;
    - a clamp that raises a count;
    - a kill that misses a child's own session.
  - Mutants reach ≥ 85 % killed.
  - **Sync.** Gated as in PH-1.
- **Must not touch.** The scheduling rules.

## Decision record, rows on scaling

| Question | Result | Decision | Audit | Phase |
|---|---|---|---|---|
| Q-11 | adopt default | Option C in two steps: PH-6 builds only the per-host lease ledger, and run placement waits for PH-8 / Q-23 / Q-24. The Windows liveness probe uses ctypes (`OpenProcess` + exit time, and access-denied counts as alive), never `os.kill(pid,0)`. macOS is refused (AC-23). | G2 r3 PASS | PH-6, PH-8 |
| Q-12 | adopt default (widened) | Release W and apply L-2 then L-4 on **every** `plan is None` path inside a W lease, including an `EnvironmentFailure` from the first `_suite_plan`. | G2 r3 PASS | PH-6 |
| Q-14 | **escalated to user** | Fail closed is settled. How lock contention ends is the user's choice: (a) wait without a limit, with AC-5(e) reading "locked" as a non-contention error, or (b) wait under a generous safety bound. | G2 r3 PASS | PH-6 |
| Q-15 | adopt (corrected) | Stored capacity is total physical memory. Each acquire grants from the fresh free-memory reading minus all booked memory, and never writes the reading back. A failed reading raises `EnvironmentFailure`. Open minor: on a memory-bound host this drops L-1/L-2 to 1 worker sooner, which is put to the user with Q-13. | G2 r3 PASS | PH-6 |
| Q-39 | adopt default | Add `granted_workers` beside the record-only re-sample. | G2 r3 PASS | PH-6 |
| Q-17 | adopt default (corrected) | The POSIX `_kill_tree` stops the session group and walks descendants to collect their groups. SIGKILL runs in a `finally` and skips vanished pids. A walk error raises `SessionKillFailure` after the kill. Mutant: "SIGKILL skipped". | G3 r2 PASS | PH-6b |
| Q-18 | adopt default (wording corrected) | Linux reads MemAvailable, which can *raise* counts versus MemFree. AC-32(a) requires this, so the plan's "lowering only" applies to the cgroup and affinity readings alone. `cpu.max` and `memory.max` are read at every level, and a missing file means no limit at that level. The quota is rounded down, minimum 1. A missing MemAvailable raises a typed error with no fallback to MemFree. The platform choice keys on Linux. | G3 r2 PASS | PH-6b |
| Q-19 | adopt default (extended) | Clamp Gremlins workers to 61 on Windows, and `--gremlin-prescan-workers` to min(W, 64) on every platform. The clamps sit where W is decided, with table tests on both sides of each limit. The A-035 drift at `ptm_improve.py:330` is left open and unrouted. | G3 r2 PASS | PH-6b |
| Q-20 | adopt alternative | Pin `text eol=lf` on the three testing-forces skill folders only. The snapshot builder reads raw blobs (`ls-tree -r -z` + `cat-file --batch`) and refuses gitlinks, `filter` attributes (read from the commit) and `.env` names. Tar metadata is fixed so the archive digest is reproducible. | G4 r2 PASS | PH-8 |
| Q-41 | **escalated to user** | Recovering a hung instance's run folder changes AC-14's pre-registered event order and the Q-23/Q-24 cost and role scope. Recommended route: a dedicated data volume, copied with `CopyVolumes` (tagged, explicit type) and attached read-only to an upload-only helper. Also for the user: which manifest AC-14 checks after a mid-unit hang. | G4 r2 (escalation sound) | PH-8 |
