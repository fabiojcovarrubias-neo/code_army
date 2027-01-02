# code_army

A set of Claude Code skills, subagents and hooks for contract-driven development: turn an idea into
goals, write a development contract a coding agent can implement without guessing, choose the
algorithms it needs, then drive the implementation to a verified finish under independent audits.

Each skill also works on its own. Install once with `install.py`; it copies everything into your
Claude Code folder and wires the hooks.

## Contents

### Skills you call

| Skill | What it does | Starts when |
|---|---|---|
| [use-code-army](skills/use-code-army/SKILL.md) | Takes an idea all the way to a C4 design: runs capturing-architecture-intent to DONE, then designing-c4-architecture from its goals, constraints and choices. Its only hook keeps that order. You still approve the brief with `approve brief`. | You want to be interviewed about an idea and then get its architecture designed. |
| [capturing-architecture-intent](skills/capturing-architecture-intent/SKILL.md) | Captures the whole intent behind a system architecture idea. Two evaluators assess it (goals, constraints, hard and soft choices; scale, deployment, integrations, trade-offs), then it questions you one registered question at a time until a fresh evaluation leaves nothing open. An author-auditor pair writes the general description, and distilling-goals turns that into goals, constraints and choices, reviewed against your own words. Its hooks enforce every step and log your answers verbatim. Writes `user_architecture_design_responses.md`, `architecture_general_description.md` and `architecture_design_gchs.md` in `.specs/architecture/<run-id>/`. | You have a system idea and want to be interviewed until its intent is complete. |
| [distilling-goals](skills/distilling-goals/SKILL.md) | Questions feature wishes or a product brief down to fundamental goals, hard constraints and architecture choices, from two independent drafts merged and audited. Writes `goal_model.json` and `brief.json`. | You ask for the real goals behind an idea or brief. |
| [designing-c4-architecture](skills/designing-c4-architecture/SKILL.md) | Designs a system's architecture at the C4 container and component levels from its goals, constraints and architecture choices, with every container, component and integration reviewed by an independent agent, and the container design challenged up to twice by a devil's-advocate pair that researches slimmer alternatives. Its hooks enforce the phase gates. Writes `architecture.md`, `architecture.html` and `architecture-model.json`. How it works, for any reader: [docs/designing-c4-architecture-explained.html](docs/designing-c4-architecture-explained.html). | You ask for a system's architecture to be designed from its goals and constraints. |
| [human-semantic-first](skills/human-semantic-first/SKILL.md) | Writes, revises or reviews a development contract, spec or plan so its meaning survives an independent reading. Only an independent reconstruction can declare it ready. | You write, patch, review or call ready a contract for a coding agent. |
| [select-algorithm](skills/select-algorithm/SKILL.md) | Splits a behaviour into ranked needs, classifies each against a bundled algorithms ontology, and decides each with independent judges, writing a decision record. Runs the bundled `dsa_selection` tool. | A defined behaviour needs algorithms, data structures or agentic methods chosen, with libraries. |
| [testing-forces](skills/testing-forces/SKILL.md) | Designs and writes a component's tests before its production code exists. An evaluator-auditor pair assesses the spec's behaviours and seams; author-auditor pairs, one item at a time, build a JSON test contract and make each test hard to game; an evaluator-auditor pair then records, per test, its incremental tier, whether it needs mutation testing, whether to watch it for improvement and what it may run in parallel with; author-auditor pairs design the code each test needs, the pytest-gremlins mutants it must kill and its test file (at most 10 tests per file). code-commander then writes signature-only seam stubs and one test per phase, and an evaluator-auditor pair checks each test against the contract. A test is accepted only when it fails for the right reason (a `NotImplementedError` from its stubs); the final gate re-checks every test concurrently, following the parallel determinations. Writes `test_contract.json` in `.testing_forces/<run-id>/`. Running the tests against real code and mutation testing are left to execute-testing-forces. Its `tf_*` scripts are also the shared library that deploy-testing-forces and execute-testing-forces import, so keep it installed. | You want a component's failing tests and test contract ready before anyone builds it. |
| [execute-testing-forces](skills/execute-testing-forces/SKILL.md) | Formerly proving-tests-with-mutants. Pass 2 of testing-forces or deploy-testing-forces, once the real code exists. Runs every contract test three times on the real code in parallel worker processes (respecting each test's parallel determination); a red or flaky test is diagnosed by an evaluator-auditor pair as a code defect for the builder or a test defect that deploy-testing-forces' repair-one-test step fixes. Mutants are planted only on request: `--mutants <list>` plants the critical mutants an evaluator-auditor pair chose, `--mutants all` plants every one, and without it none is planted and the report says so. It runs pytest-gremlins 1.15.1, one session per group, and classifies every mutant from a kill guard's log (a crash, collection error or timeout is never a kill). It binds each test's expected kills to the gremlins on the lines that test really ran, helpers included, and compares them with what it really killed. Each surviving mutant and missed kill is triaged, a stronger test is designed and written by the repair-one-test step, and a new session must show it killed. `--improvement-scope risk` (the default) improves the survivors of high-risk tests; `all` improves every survivor and stops at WAITING_SPEC for you to settle any behaviour the spec leaves undefined, by amending it or by ruling that it permits the change (`permitted_by_spec`). After a change only the tests and mutants it can affect run again, and every group's Gremlins session runs at once. Writes `report.json` with the score, the comparison, the improvements, the tests that never ran the code they claim to test and the executed lines no gremlin mutates, in `.proving_tests/<run-id>/`. | The code behind a testing-forces contract now exists and its tests must be proven. |
| [deploy-testing-forces](skills/deploy-testing-forces/SKILL.md) | Formerly writing-lean-tests. A faster tests-first pass: an evaluator-auditor pair tags each spec rule by risk (high, medium, low) and sets its test budget (2, 1, 1); an author writes Hypothesis properties and parametrised tables against signature-only stubs through master-coder-ICAA; one batched audit can add, change or cut tests. A script proves every test red for the right reason, binds each stated boundary to one seam call, refuses Hypothesis settings changes statically, and reruns each red check under a pytest plugin that checks every Hypothesis run against the lean profile. Writes a `lean-tests/1` `test_contract.json` in `.lean_tests/<run-id>/`, which execute-testing-forces accepts. A finished run's `amend-parallel` records the resources its seams and tests share, so execute-testing-forces can run them in parallel; `repair-test` fixes or adds one test; and a scoped run (`init --scope`) writes only the new or changed entries of a finished contract. | You want a component's failing tests quickly, before anyone builds it ("write the tests first"). |
| [code-commander](skills/code-commander/SKILL.md) | Drives one contract, or one phase of it, to its exit gate: tests before code through deploy-testing-forces, implementation, proof on the real code through execute-testing-forces, diagnosis of failures, and a fresh completion audit. A failure gets an 8-round repair cycle whose last round asks you. A request for a whole contract is first divided into slices, each audited, built, committed and proven in its own run. Governed by [its contract](skills/code-commander/references/CODE_COMMANDER_CONTRACT_V3.2.md); how slicing works: [docs/code-commander/cc-slicing-architecture.md](docs/code-commander/cc-slicing-architecture.md). | You say "Implement `<contract>` [phase `<id>`]". |
| [master-coder-ICAA](skills/master-coder-ICAA/SKILL.md) | Production-coding workflow: classifies the change, sizes the run, and reviews it with incremental and cumulative adversarial audits. | You name it, or code-commander's implementer enters it. |
| [informed-recommendation](skills/informed-recommendation/SKILL.md) | Judges the current session against its objective and gives the best course of action. Evaluator-auditor pairs check for drift; on critical or major drift they plan a correction, otherwise they find the next step, researching current docs and forums first when it is uncertain. Reports in 150 words or less. Its hook blocks file edits outside its run folder until you have answered a drift report or a standing rule of yours covers the fix. Writes its work in `.informed_recommendation/<run-id>/`. | You ask whether the session is on track or what to do next. |

### Supporting skills (used by code-commander, not called directly)

[create-verification](skills/create-verification/SKILL.md),
[maintain-verification](skills/maintain-verification/SKILL.md) and
[diagnose-failed-proof](skills/diagnose-failed-proof/SKILL.md). The first two are adapted from
pstack, the third from obra/superpowers' `systematic-debugging`; each keeps its MIT license file.

[tdd](skills/tdd/SKILL.md) and [codebase-design](skills/codebase-design/SKILL.md), used by
testing-forces' author, are copied from mattpocock/skills and keep their MIT license files.

### Subagents (`agents/`)

| Agent | Used by |
|---|---|
| `intent-behavior-evaluator`, `intent-architecture-evaluator`, `intent-description-author`, `intent-description-auditor`, `intent-gchs-author`, `intent-gchs-evaluator`, `intent-gchs-auditor` | capturing-architecture-intent |
| `goal-drafter`, `goal-model-auditor` | distilling-goals, also run by capturing-architecture-intent |
| `c4-architect`, `c4-container-auditor`, `c4-challenge-evaluator`, `c4-challenge-auditor`, `c4-component-designer`, `c4-component-auditor`, `c4-container-integrator`, `c4-global-integrator` | designing-c4-architecture |
| `tf-evaluator`, `tf-author`, `tf-auditor` | testing-forces |
| `ptm-evaluator`, `ptm-author`, `ptm-auditor` | execute-testing-forces |
| `lt-evaluator`, `lt-author`, `lt-auditor` | deploy-testing-forces |
| `ir-evaluator`, `ir-auditor` | informed-recommendation |
| `cc-implementer`, `cc-proof-author`, `cc-diagnoser`, `cc-completion-auditor`, `cc-pair-evaluator`, `cc-pair-auditor`, `cc-slice-auditor` | code-commander |
| `icaa-auditor` | master-coder-ICAA |

## How the skills fit together

1. **capturing-architecture-intent** interviews you about a system idea and records its whole intent, using
   **distilling-goals** for the goals, constraints and choices. Or run **distilling-goals** alone on a
   one-off text: it turns an idea into goals and constraints (`brief.json`).
2. **designing-c4-architecture** designs the containers and components from those goals and constraints, or you use any method you like.
   **use-code-army** runs steps 1 and 2 as one chain.
3. **human-semantic-first** governs writing the development contract.
4. **select-algorithm** chooses the algorithm and library for each need and records the decision in the contract.
5. **testing-forces** turns a component's spec into a test contract and failing tests before the code exists;
   **deploy-testing-forces** does the same faster, with fewer risk-budgeted property and table tests.
6. **code-commander** implements the contract, slice by slice when you give it a whole one. It runs steps 5
   (deploy-testing-forces) and 7 itself; its implementer writes code through **master-coder-ICAA**.
7. **execute-testing-forces** proves those tests on the real code with pytest-gremlins and strengthens each one a mutant survives.

## Requirements

- Claude Code with the Skill, Agent and SendMessage tools; 2.1.295 or later for code-commander, whose
  hooks block a call when they fail to run (`onFailure: "block"`).
- code-commander also uses skills that are not part of code_army: `graphify` (and its `graphify` command
  on `PATH`, which slicing needs) and `systematic-debugging` (obra/superpowers).
- git, and Python 3.10 or later for `install.py` and the hooks (standard library only).
- select-algorithm's tool: Python 3.12 with `pyarrow`, `duckdb` and `pytest` (pinned in its `requirements.txt`).
- testing-forces, deploy-testing-forces and execute-testing-forces: Python 3.12 or later as the
  install interpreter (`--python`), because their scripts run with it (standard library only). The
  project whose tests they write needs its own interpreter with `pytest`; see "Using the
  testing-forces skills" for what each skill adds.
- Optional: `ruff`, for the lint report of the optional master-coder gate; `pytest`, to run the tests.

## Get the repository

On Windows, some files sit about 153 characters deep in the repository, and Windows limits a full
path to 260 characters. Either clone into a short folder (for example `C:\src\code_army`), or enable
long paths in git before cloning:

```bash
git config --global core.longpaths true
git clone <this repository's URL>
```

## Install

From a clone of this repository:

```bash
python install.py --dry-run          # show what would be installed; writes nothing
python install.py --write-settings   # install into ~/.claude and wire the hooks
```

- `--project DIR` installs into `DIR/.claude` instead of `~/.claude`. Hook paths then use
  `$CLAUDE_PROJECT_DIR`, and `--write-settings` writes to `.claude/settings.local.json`, which stays
  on your machine. The interpreter path is still absolute, so each teammate runs the install. To
  commit the installed files for a team, add `--python python3` so no machine path is recorded.
- Without `--write-settings`, the installer prints the `settings.json` hooks block for you to add by
  hand. With it, the block is merged into the target `settings.json` after a timestamped backup;
  earlier code_army entries are replaced, and so are older entries of the same hooks that run
  `~/.claude/lib`. Everything else is kept.
- A user-level install stands down, hook by hook, in a project whose settings run their own copy: a
  code_army project install, or its own `.claude/hooks/code-commander.sh`, `.claude/hooks/master-coder.sh` or
  `tools/code_commander/plan_gate.py`.
- `--with-master-coder-gate` also wires the optional master-coder gate (see Hooks).
- `--python PATH` sets the interpreter the hooks and the testing-forces scripts run with (default:
  the one running `install.py`). The installer warns when it is older than Python 3.12, which those
  scripts need; the hooks themselves still work with Python 3.10 or 3.11.
- The installer refuses to overwrite a file that differs from the repository's. After you update the
  clone, re-run with `--force`; replaced files are kept under `code_army/backup-<time>/`.

Restart Claude Code after installing. code_army installs by copying, not as a plugin, because the
hooks and skills match skill and agent names exactly and plugins prefix them.

What lands in the target folder: `skills/<name>/`, `agents/<name>.md` and `code_army/hooks/`. The
installer fills the hook and interpreter paths into the installed skill and agent files. There is
no separate manifest: every folder under `skills/`, every `agents/*.md` and `hooks/` (without its
tests and caches) is installed.

## Using the skills

- **use-code-army**: give it your idea. You go through the capture as below, then see the C4 brief
  written from its goals, constraints and choices, and reply `approve brief`; the design then runs
  on its own. Both runs use one run id: `.specs/architecture/<run-id>/` and `.c4_design/<run-id>/`.
  It needs capturing-architecture-intent, distilling-goals and designing-c4-architecture installed.
  Its only hook refuses to start the design before the capture is DONE; it never changes the other
  skills or their hooks.
- **capturing-architecture-intent**: give it your idea, then reply `approve idea` once the `idea.md` it shows
  you is your text. Answer its questions one at a time; reply `end questions` to stop being asked. Every
  message you send during the run is logged verbatim. Its gates are hooks in its own `SKILL.md`, active only
  while the skill runs. It needs distilling-goals installed. A run lives in
  `<project>/.specs/architecture/<run-id>/` and ends with the goals, constraints and choices; it never starts
  the design.
- **distilling-goals**: give it the idea text. Its checker, `scripts/goal_model.py`, needs only Python 3.
- **designing-c4-architecture**: give it the goals, constraints and any architecture choices, then
  reply `approve brief` once the brief it shows you is right; that is the only sign-off, and the
  rest runs on its own. Its gates are hooks declared in its own `SKILL.md`, so they need no
  settings entry and are active only while the skill runs. Scripts need only the Python 3 standard
  library. It keeps each run in `<project>/.c4_design/<run-id>/`. The installed skill and its agents
  name the install folder by absolute path, so after a `--project` install each teammate runs the
  install rather than committing the installed files.
- **human-semantic-first**: use it whenever a contract or plan is written or revised.
- **informed-recommendation**: ask it mid-session whether the work is on track. On a drift report, reply
  in your next message: approve it, give your own plan, or neither. If your standing instructions already let such fixes go
  ahead, it carries on and says so. Until then its hook (in its own
  `SKILL.md`, active only once the skill runs) blocks Edit and Write outside `.informed_recommendation/`.
  An approved plan is carried out with `/writing-plans`, `/graphify` and master-coder-ICAA; the first two
  are not part of code_army (obra/superpowers and graphify), so install them separately.
  Its script needs only the Python 3 standard library.
- **select-algorithm**: the first run creates a venv inside the installed skill's `dsa_selection/`
  folder (the SKILL.md gives the commands for macOS, Linux and Windows). The ontology snapshot ships
  with the tool, so no build is needed. On Windows without long paths enabled, keep the install path
  short: snapshot files sit about 130 characters below the skill folder.
- **testing-forces**: give it the component's spec file. It needs code-commander (with its hooks),
  tdd and codebase-design installed, and the project's `pytest`; it uses the project's `.venv`
  interpreter when there is one, otherwise pass `--python` at `init`. It keeps each run in
  `<project>/.testing_forces/<run-id>/` and ends with the contract, the stubs and the failing tests;
  it needs no hook of its own, because its script gates every step.
- **deploy-testing-forces** (formerly writing-lean-tests): give it the component's spec file. It needs testing-forces (it reuses its
  scripts) and master-coder-ICAA installed, and an interpreter with `pytest` and Hypothesis, pinned
  exactly as `hypothesis==<version>` in the project's `pyproject.toml` dev dependencies; `init` refuses
  without the pin. Pass the interpreter with `--python` at `init`. It keeps each run in
  `<project>/.lean_tests/<run-id>/` and needs no hook of its own.
- **execute-testing-forces** (formerly proving-tests-with-mutants): give it a testing-forces or deploy-testing-forces `test_contract.json` whose stubs the builder
  has replaced with real code. It needs testing-forces (it reuses its scripts) and code-commander (with
  its hooks) installed, and an interpreter with `pytest`, `coverage` and exactly `pytest-gremlins==1.15.1`:
  the project's `.venv`, or pass `--python` at `init`; `init` refuses any other Gremlins version. It keeps
  each run in `<project>/.proving_tests/<run-id>/`, never changes production code (a code defect goes back
  to you as `defects.json`), and needs no hook of its own. It fixes or adds a test through deploy-testing-forces, so keep that installed. Some of its steps run the whole suite or a
  Gremlins session and can take minutes; the skill runs them in the background.
- **Using the testing-forces skills, step by step**: install code_army with a Python 3.12+
  `--python` and restart Claude Code. In the project to test, create its interpreter, for example
  `python -m venv .venv`, and install what the skill you use needs:
  - testing-forces: `pytest`;
  - deploy-testing-forces: `pytest` and `hypothesis`, and pin it exactly in `pyproject.toml`, for
    example under `[project.optional-dependencies]` `dev = ["hypothesis==6.140.0"]`;
  - execute-testing-forces: `pytest`, `coverage` and `pytest-gremlins==1.15.1`.

  The skills pick the project's `.venv` up on their own; pass `--python <path>` at `init` for
  another interpreter. Then ask Claude, for example, "use testing-forces on `src/split_bill_spec.md`"
  or "deploy-testing-forces on `<spec>`", and later "execute-testing-forces on
  `.lean_tests/<run-id>/test_contract.json`" once the code exists.
- **code-commander**: run it inside a git repository. At start it checks that its skills, agents and
  hooks are installed and stops with instructions if not. It keeps its run state in
  `.code_commander/`, which it git-ignores. To slice a whole contract, the project's `.gitignore` must
  end with these lines, committed, and must not ignore `.lean_tests/` whole; the skill checks this
  first and offers the change:

  ```gitignore
  __pycache__/
  .pytest_cache/
  .coverage
  .coverage.*
  .hypothesis/
  .gremlins_cache/
  coverage/gremlins/
  .proving_tests/
  .code_commander/
  graphify-out/
  !.lean_tests/*/kept/**
  .lean_tests/*/evidence/
  .lean_tests/current
  ```
- **master-coder-ICAA**: works without any hook; the gate below only enforces its entry.

## Hooks

The hooks run from `code_army/hooks/` through one dispatcher, `global_hooks.py`.

| Hook | Needed by | What it does |
|---|---|---|
| Code Commander gates | code-commander (required) | During a run: records the ledger and verdicts, blocks a stop until the exit gate passes, caps questions, counts the 8 repair rounds, enforces the time budget and the auditor's command allowlist, keeps the implementer on master-coder-ICAA, holds the order of tests before code, and records the slice plan auditor's verdict. During a run they fail closed: a hook that cannot decide blocks the call. Outside a run they do nothing. |
| master-coder gate | nothing (optional) | Denies edits to production Python until master-coder-ICAA is entered in that session, and reports lint results after each edit when `ruff` is installed. Test folders are exempt; add more non-production folders, one per line, in `.claude/master-coder-non-production.txt`. |

## Traces

`traces/cc_trace.py` shows where a Code Commander run goes wrong. It reads the records the runs
already write (standard library only), so there is nothing to install and no hook is involved:

```bash
python -I traces/cc_trace.py <project> [<project> ...] --watch 60
```

It prints each run as a tree of spans and marks with `!!` what needs attention: silence, a run that
stopped itself or waits for a person, test writing or proofs that go round or are left unfinished, an
audit without an accepted verdict, and slicing that does not advance. With `--watch` it then prints
only new warnings, each with the terminal bell. Without it, it looks once.

The traces are in `<project>/.code_commander/traces/<run>.json` and hold no prompts, code or other
free text. They need no viewer. To see one in a local [Phoenix](https://github.com/Arize-ai/phoenix),
post the file once, after its run has closed:

```bash
curl -H "Content-Type: application/json" --data-binary @<run>.json http://localhost:6006/v1/projects/code-commander/spans
```

The slicing part has only been tested on made-up records, since no whole slicing run exists yet.
Posting to Phoenix follows its source code and has not been tried on a running server.

## Tests

```bash
cd hooks && python -m pytest tests -p no:cacheprovider
python -m pytest traces -p no:cacheprovider
python -m pytest skills/distilling-goals/tests
python -m pytest skills/capturing-architecture-intent/tests -p no:cacheprovider
python -m pytest skills/designing-c4-architecture/tests -p no:cacheprovider
python -m pytest skills/use-code-army/tests -p no:cacheprovider
python -m pytest skills/testing-forces/tests -p no:cacheprovider
<python with hypothesis> -m pytest skills/deploy-testing-forces/tests -p no:cacheprovider
<python with hypothesis> -m pytest skills/deploy-testing-forces/stub_tests -p no:cacheprovider
<python with pytest-gremlins 1.15.1, coverage, pytest-randomly 5.0.0 and pytest-timeout 2.4.0> -m pytest skills/execute-testing-forces/tests -p no:cacheprovider
cd skills/select-algorithm/dsa_selection && <its venv python> -m pytest -c pytest.ini tests -q
```

The hooks tests need the packages of the execute-testing-forces line plus `hypothesis` and `setuptools`;
they skip their ruff cases when `ruff` is absent. A few select-algorithm checks skip
outside a git checkout.

## Known limits

- **Not a plugin.** Install with `install.py`.
- **Renamed skills.** writing-lean-tests is now deploy-testing-forces and proving-tests-with-mutants is
  now execute-testing-forces. `install.py` never deletes files, so after upgrading remove the old
  `skills/writing-lean-tests` and `skills/proving-tests-with-mutants` folders from your Claude folder;
  `install.py` names any it finds.
  Run folders keep their names (`.lean_tests/`, `.proving_tests/`).
- **Windows path length.** See "Get the repository" and select-algorithm above.
- **Older Claude Code versions** that name the subagent tool `Task` instead of `Agent` are not supported.
- **Without `ruff`**, the master-coder gate still gates but gives no lint feedback.

## License

MIT. See [LICENSE](LICENSE). The three adapted supporting skills keep their upstream MIT license
files.
