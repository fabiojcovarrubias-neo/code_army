"""Processor-hours per recorded pass. ALLOTTED: seconds x workers, an upper limit of what was used. Same data as model.py."""
import contextlib, io
with contextlib.redirect_stdout(io.StringIO()): from model import *
USD = 0.044625
for r,(c,ws) in RUNS.items():
    wall=sum(c)+sum(max(s[1] for s in w) for w in ws); full=wall*16/3600
    base=sum(c)*8/3600; safe=sum(s[1]*s[2] for w in ws for s in w if s[0]=="safe")/3600; ser=sum(s[1] for w in ws for s in w if s[0]=="ser")/3600
    need=sum(((s[1]-s[5])*s[2]/s[3])*s[4] for w in ws for s in w)/3600
    alone=sum(max(0,max([s[1] for s in w if s[0]=="ser"],default=0)-max([s[1] for s in w if s[0]=="safe"],default=0)) for w in ws)/3600
    per=[round((s[1]-s[5])*s[2]/s[3]) for w in ws for s in w]
    print(f"{r:15} wall {wall/60:5.0f} min; machine 16x{wall/3600:.2f}={full:5.1f}; allotted base~{base:.2f} safe {safe:.1f} serial {ser:.2f} = {base+safe+ser:5.1f}; needed mutants only {base+need:.1f}; serial-only wall {alone*60:.0f} min; s per mutant {per}; $ allotted {USD*(base+safe+ser):.2f}")
print("proc-h for $0.10:", .10/USD, " for $1:", 1/USD, "; 32 vCPU to $1, min:", 60/(32*USD+.005))
