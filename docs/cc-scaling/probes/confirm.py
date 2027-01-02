"""One-worker mutation sessions of recorded runs: mutant seconds by result, i.e. what 'confirm each kill alone' would still run one by one."""
import json, glob, os
from collections import defaultdict
def rows(o):
    if isinstance(o, dict):
        if "execution_time_ms" in o: yield o
        for v in o.values(): yield from rows(v)
    elif isinstance(o, list):
        for v in o: yield from rows(v)
tot = defaultdict(float)
for p in sorted(glob.glob("<WORK>/*/.proving_tests/*/evidence/runs.jsonl")):
    p = p.replace("\\", "/"); base = p[:-len("/evidence/runs.jsonl")]
    for line in open(p, encoding="utf-8"):
        r = json.loads(line) if line.strip() else {}
        if r.get("kind") != "session" or not str(r.get("group", "")).startswith("serial"): continue
        f = f"{base}/gremlins/session-{r['session']}.json"
        if not os.path.exists(f): continue
        n, s = defaultdict(int), defaultdict(float)
        for x in rows(json.load(open(f, encoding="utf-8"))):
            k = x.get("status"); n[k] += 1; s[k] += (x["execution_time_ms"] or 0) / 1000; tot[k] += (x["execution_time_ms"] or 0) / 1000
        print(base[7:], r["session"], r["group"], "seconds", round(r["seconds"]), {k: (n[k], round(s[k])) for k in n})
print({k: round(v) for k, v in tot.items()})
