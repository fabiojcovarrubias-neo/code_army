When creating or materially editing production code, enter the `master-coder-ICAA` Skill (Skill tool) first.
A skill named `master-coder`, if you have one installed, counts as entry too.

The skill classifies realized work as:
- `LOCAL_MODIFICATION`
- `MATERIAL_REDESIGN`
- `NEW_MODULE`

Session-long invariants:
- reclassify against the realized diff before completion;
- never silently downgrade;
- only one active writer may own a writable branch or worktree at a time;
- the worker cannot self-certify its own acceptance;
- never force-push through an unexpected non-fast-forward rejection;
- if the skill's procedure state is uncertain after compaction or handoff, re-enter the skill
  before continuing governed production work.

The master-coder gate denies Edit, Write, MultiEdit and NotebookEdit on governed Python files
(`.py`, `.pyi`, `.ipynb` outside tests, docs and other non-production folders) until this session
or subagent has entered the skill since its start or last compaction. Edits made through Bash are
not observed by the gate; lint and reclassify them yourself.
