"""Estimated machine time of seven recorded passes on n processors, as they are and after changes.
MEASURED: S seconds, w workers, M mutants run, need = mutants the step had to settle, P = seconds before the first
mutant finished (from kill-log times; * = assumed), C = checkpoint seconds. ASSUMED: one VM processor does as much as
one processor here at full load; a one-at-a-time test slows by half on a full machine; no mutant is shorter to finish
than twice the average (250 s where a 183 s test runs); P stays; half of a checkpoint shrinks with processors."""
import sys
SLOW, PRICE, IP = 1.5, 0.044625, 0.005
# wave = list of (group, S, w, M, need, P, longest or None)
RUNS = {
 "return-rules-1": ([188], [[("safe",338,15,68,68,107,None),("ser",725,1,68,68,50,None)]]),
 "return-rules-2": ([181], [[("safe",332,15,68,68,101,None),("ser",720,1,68,68,45,None)]]),
 "plan-check": ([362], [[("safe",511,15,68,68,237,None),("ser",1328,1,68,68,146,None)]]),
 "launcher": ([954,37,38,255], [[("safe",107,15,33,33,53,None),("ser",2751,1,33,33,787,250)],
     [("ser",2445,1,22,10,300,250)], [("ser",2364,1,22,1,300,250)], [("ser",2028,1,22,3,300,250)], [("ser",2264,1,33,33,500,250)]]),
 "identity": ([595], [[("safe",5447,16,257,257,434,None)]]),
 "wc1": ([421], [[("safe",6457,16,400,400,300,None)], [("ser",4417,1,400,400,49,None)]]),   # one after the other: no copy possible
 "wc2": ([421,24,23,8,12], [[("safe",5442,15,116,116,1084,None),("ser",786,1,116,116,47,None)], [("safe",4173,16,86,11,600,None)], [("safe",147,16,4,3,60,None)]]),
}
def job(s, light, narrow):
    g, S, w, M, need, P, longest = s
    a = (S - P) * w / M
    if light: a = max(a - 1.7, a / 2)
    return g, a, (need if narrow else M), P, max(longest or 2 * a, a)
def pass_time(run, n, par=False, light=False, narrow=False):
    checks, waves = RUNS[run]
    t = sum(c * (0.5 + 0.5 * 16 / n) for c in checks); work = sum(c * 8 for c in checks)
    if par and run == "wc1": waves = [waves[0] + waves[1]]
    for wave in waves:
        jobs = [job(s, light, narrow) for s in wave]
        ser = [j for j in jobs if j[0] == "ser"]; safe = [j for j in jobs if j[0] == "safe"]
        if par:
            total = sum(a * m * (SLOW if g == "ser" else 1) for g, a, m, P, L in jobs)
            t += max(P for *_, P, L in jobs) + max(total / n, max(L for *_, L in jobs)); work += total
        else:
            ends = [P + a * m for g, a, m, P, L in ser] + [P + max(a * m / max(1, n - len(ser)), L) for g, a, m, P, L in safe]
            t += max(ends); work += sum(a * m for g, a, m, P, L in jobs)
    return t, work
N = (16, 32, 64, 96)
CASES = [("today", {}), ("1 side by side", dict(par=1)), ("1+2 needed mutants only", dict(par=1, narrow=1)), ("1+2+3 lighter start", dict(par=1, narrow=1, light=1)), ("2 alone", dict(narrow=1)), ("3 alone", dict(light=1))]
print("recorded here:", {r: round(sum(c) + sum(max(s[1] for s in w) for w in ws)) for r, (c, ws) in RUNS.items()})
for name, kw in CASES:
    print(f"\n{name}")
    tot = {n: 0 for n in N}
    for r in RUNS:
        ts = {n: pass_time(r, n, **kw)[0] for n in N}
        for n in N: tot[n] += ts[n]
        print(f"  {r:16}", {n: round(ts[n] / 60) for n in N}, "min")
    print("  sum", {n: f"{tot[n]/3600:.1f} h, ${tot[n]/3600*(PRICE*n+IP):.2f}" for n in N})
    both = {}
    for n in (14, *N):
        path = max(pass_time(r, 96, **kw)[0] for r in RUNS); work = sum(pass_time(r, max(n, 16), **kw)[1] for r in RUNS)
        # all seven at once: no faster than the slowest pass alone, nor than the work divided by the processors
        both[n] = max(path, work / n)
    print("  seven at once", {n: f"{v/3600:.1f} h" + ("" if n == 14 else f", ${v/3600*(PRICE*n+IP):.2f}") for n, v in both.items()})
