import glob, json, sys
from datetime import datetime
for p in sorted({p.replace("\\", "/") for p in glob.glob("<WORK>/*/.proving_tests/*/evidence/runs.jsonl") + glob.glob("<SOURCE_REPO>/.proving_tests/*/evidence/runs.jsonl")}):
    log = [json.loads(x) for x in open(p, encoding="utf-8") if x.strip()]
    if sum(l.get("seconds") or 0 for l in log) < 600: continue
    print("\n##", p[7:-22], len(log))
    for l in log:
        if not l.get("seconds"): continue
        print("  ", l.get("ts"), l.get("kind"), l.get("group", ""), "s", round(l["seconds"]), "w", l.get("workers"), {k: (v if not isinstance(v, (list, dict)) else f"{type(v).__name__}{len(v)}") for k, v in l.items() if k not in ("ts", "kind", "group", "seconds", "workers", "command", "ran", "log")})
