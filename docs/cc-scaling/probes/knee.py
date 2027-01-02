"""ESTIMATE, from model.py's data after steps 1 and 2: per pass, the processors beyond which the longest mutant decides
the length, and minutes and dollars at each size with BOOT seconds (assumed) paid for start-up and shut-down."""
import contextlib, io
with contextlib.redirect_stdout(io.StringIO()): from model import *
BOOT=120
for r,(c,ws) in RUNS.items():
    waves=[ws[0]+ws[1]] if r=="wc1" else ws; k=[]
    for wv in waves:
        jobs=[job(s,False,True) for s in wv]; k.append(round(sum(a*m*(SLOW if g=="ser" else 1) for g,a,m,P,L in jobs)/max(L for *_,L in jobs)))
    row=[]
    for n in (8,16,32,48,64,96,192):
        t=pass_time(r,n,par=True,narrow=True)[0]+BOOT; row.append(f"{n}:{t/60:.0f}m/${t/3600*(PRICE*n+IP):.2f}")
    print(f"{r:15} knee per wave {k}  "+"  ".join(row))
