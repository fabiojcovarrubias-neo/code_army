"""Pass time, longest command, wall clock and pauses between steps in real run logs; estimates for 8, 16, 32 and 64 workers."""
import glob, json, sys
from datetime import datetime
sys.path[:0] = ["<WORK>/cc-scaling-vm/.claude/skills/execute-testing-forces/scripts", "<WORK>/cc-scaling-vm/.claude/skills/testing-forces/scripts"]
from ptm_scale import pass_seconds, _steps
for p in sorted({p.replace("\\", "/") for p in glob.glob("<WORK>/*/.proving_tests/*/evidence/runs.jsonl") + glob.glob("<SOURCE_REPO>/.proving_tests/*/evidence/runs.jsonl")}):
    log = [json.loads(x) for x in open(p, encoding="utf-8") if x.strip()]
    here = pass_seconds(log)
    if here < 600: continue
    steps = sorted(_steps(log), key=lambda s: s.start)
    end, gaps = steps[0].end, []
    for s in steps[1:]:
        if s.start > end: gaps.append((s.start - end) / 60)
        end = max(end, s.end)
    print(p[7:-31], "here", round(here), "s |", {w: round(pass_seconds(log, w)) for w in (8, 16, 32, 64)}, "| longest step", round(max(s.end - s.start for s in steps)), "s | workers", sorted({s.workers for s in steps}), "| wall h", round((end - steps[0].start) / 3600, 1), "| pauses min", [round(g) for g in gaps if g >= 1])
