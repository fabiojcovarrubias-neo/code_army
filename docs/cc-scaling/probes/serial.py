import json, glob, sys, os
sys.path[:0] = ["<WORK>/cc-scaling-vm/.claude/skills/execute-testing-forces/scripts", "<WORK>/cc-scaling-vm/.claude/skills/testing-forces/scripts"]
from ptm_gremlins import group_key
for r in ["cc-slicing-core-returns/.proving_tests/return-rules-2","cc-slicing-core/.proving_tests/plan-check-1","cctf-a-01-launcher/.proving_tests/cctf-a-01-ptm","cctf-a-05-identity/.proving_tests/cctf-a-05-ptm","wc1-lean-neo4j/.proving_tests/wc1-runnable-subset-2","wc2-lean-neo4j/.proving_tests/wc2-sp-ptm4"]:
    d="<WORK>/"+r; c=json.load(open(d+"/contract.json",encoding="utf-8")); s=json.load(open(d+"/state.json",encoding="utf-8")); ps=s.get("plain_seconds",{})
    m=json.load(open(d+"/mutants.json",encoding="utf-8")); m=m if isinstance(m,list) else m.get("mutants",m)
    print("\n##",r,"mutants",len(m), "tests",len(c["tests"]), "sum plain s", round(sum(v for v in ps.values() if isinstance(v,(int,float)))))
    g={}
    for t in c["tests"]:
        k=group_key(t); sec=ps.get(t["id"]); g.setdefault(k,[]).append(sec if isinstance(sec,(int,float)) else 0)
        if k.startswith("serial"):
            print("  ",t["id"],k,"plain",sec if not isinstance(sec,float) else round(sec,1), json.dumps((t.get("forces") or {}).get("parallel") or t.get("parallel"))[:700])
    print({k:(len(v),round(sum(v)),round(max(v))) for k,v in g.items()})
    k0=os.listdir(d+"/gremlins/killlog"); print("killlog",k0[:4])
