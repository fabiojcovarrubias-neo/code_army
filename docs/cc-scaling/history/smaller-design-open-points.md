# Smaller design, on hold since 26 December 2026

Two versions (only the second and its audit are kept) by a fresh author, both audits by a separate auditor. The coordinator stopped it: an estimated 18% on one of three recorded runs is under the coordinator's line of about 20%.

Open points of version 2 (smaller-design-v2-audit.md):
1. After any exception from the copies, look for a copy that could not be ended (`refuse_if_blocked`) before going on with one worker.
2. An outdated confirmation must not stop `init`, `resume` or `stub-check`; it only leaves the tests unjoined.
3. A confirmation must be renewable: `--accept` replaces the key, and the rounds count per confirmation. After a judged file changes, the workers come back only with a new confirmation and then a new run.
