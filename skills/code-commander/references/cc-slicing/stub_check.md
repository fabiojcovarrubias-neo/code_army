# Spec: the stub-check command

Authority: `CODE_COMMANDER_CONTRACT_V3.2.md` §3.6.1 ("A stub is **replaced** when the skill's own stub check no longer finds it unbuilt"). Lands in `execute-testing-forces`.

## Purpose

After each return of an implementer, a Code Commander hook must know which stubs now hold real code. The skill already decides this
for its built-pieces mode, but only inside a run. A second definition in the hook could disagree with it, and then a test would count as built
in one place and not in the other. This command lets the hook ask the skill.

## Behaviour

`ptm_run.py stub-check <test_contract.json> [--project <root>]` prints one JSON object and exits 0:

```json
{"replaced": ["src/bill.py::split"], "unbuilt": ["src/bill.py::tip"]}
```

| # | Requirement |
|---|---|
| R1 | Each stub that a test of the contract names SHALL stand once, as `<path>::<symbol>`, in exactly one of the two lists, in the order the contract first names it. |
| R2 | A stub SHALL be `unbuilt` exactly when the check that built-pieces mode uses finds its body still `raise NotImplementedError`. Every other stub is `replaced`, one with another signature, in a file that does not parse or no longer there included: that is a defect of a built piece, which its tests show. |
| R3 | The stubs SHALL be read under `--project`; without it, under `CLAUDE_PROJECT_DIR`, else the current folder, as `init` does. |
| R4 | A contract that `init` would refuse for its shape, or a project root that is not a folder, SHALL give the reason and exit 1, and no JSON. Under a missing root every file is missing, and R2 would call every stub replaced. |
| R5 | The command SHALL need no run folder, write nothing, import no project code and start no process. |

**For callers.** R4 refuses only a root that is not a folder. Under a wrong folder that exists every stub file is missing, and by R2 every stub is `replaced`. A caller SHALL pass `--project` itself, as a non-empty absolute path, and
check first that it is the contract's own project.

**Not here:** what an implementer's return means (contract §12.4); wrong signatures as defects (`INIT` reports
them); the run-start probe, which does not ask for the command: the hooks do, where they use it.

## Evidence

A contract with an unbuilt function, a built one and a built one named by two tests; a class with one unbuilt method; a changed
signature; a missing file; `--project` against the current folder; a contract with a wrong schema; a project root that does not exist; the project's files unchanged and no run folder made.
Mutants that must die: every defect counted as unbuilt; repeats kept; `--project` ignored.
