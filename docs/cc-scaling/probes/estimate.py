"""One look at the estimate on real run logs: ptm_scale on each named runs.jsonl."""
import json, sys
sys.path.insert(0, sys.argv[1])
from ptm_scale import Machine, decide_pass, pass_seconds
for p in sys.argv[2:]:
    log = [json.loads(x) for x in open(p, encoding="utf-8") if x.strip()]
    plan = decide_pass(log, Machine("local", 16, 0.0), [Machine("32", 32), Machine("64", 64)])
    print(p.split("/")[-4], len(log), "lines", round(pass_seconds(log)), "s here", plan and (plan.machine.name, round(plan.estimate_s), round(plan.saved_s)))
