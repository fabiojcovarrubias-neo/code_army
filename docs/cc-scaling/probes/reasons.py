"""Every proving run on this computer: which tests ran one at a time, the reason recorded for each, and the time."""
import glob, json, os
runs = [p for p in glob.glob("<WORK>/*/.proving_tests/*/state.json") if "/ccs/" not in p.replace("\\", "/")]
for p in sorted(runs):
    d = os.path.dirname(p)
    try:
        s = json.load(open(p, encoding="utf-8")); c = json.load(open(d + "/contract.json", encoding="utf-8"))
    except (OSError, ValueError) as e:
        print("##", d, "unreadable", type(e).__name__); continue
    log = d + "/evidence/runs.jsonl"
    L = [json.loads(x) for x in open(log, encoding="utf-8")] if os.path.exists(log) else []
    ses = [l for l in L if l.get("kind") == "session"]
    print("\n##", d[7:], "| phase", s.get("phase"), "| mirrors", s.get("mirrors"), "| sessions", [(l["phase"][:5], l["group"], l["workers"], l["tests"], round(l["seconds"])) for l in ses])
    tests = c["tests"]; tests = tests if isinstance(tests, list) else list(tests.values())
    n = 0
    for t in tests:
        f = (t.get("forces") or {}).get("parallel") or {}
        why = []
        if not f.get("determined_by"): why.append("NOT DETERMINED")
        for r in f.get("resources") or []: why.append(f"{r}" if isinstance(r, str) else json.dumps(r))
        if f.get("serial_with"): why.append(f"serial_with {f['serial_with']}")
        if why:
            n += 1; print("  ", t.get("id"), f"{(s.get('plain_seconds') or {}).get(t.get('id'), 0):.0f}s", "| isolation:", f.get("isolation"), "|", "; ".join(why)[:260])
    print("   alone:", n, "of", len(tests))
