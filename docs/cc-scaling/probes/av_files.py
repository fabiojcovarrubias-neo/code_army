"""First and second read of new files, and their write; medians in ms, on this process's one processor."""
import os, statistics as s, tempfile, time, shutil, sys, pathlib
def t(f):
    a=time.perf_counter(); f(); return (time.perf_counter()-a)*1000
root=pathlib.Path(tempfile.mkdtemp(dir="<WORK>/ccs"))
for name,body in (("json",b'{"a": 1}\n'),("py",b"def f(x):\n    return x + %d\n"),("txt",b"x\n")):
    w,r1,r2=[],[],[]
    for i in range(60):
        p=root/f"f{i}.{name}"; data=body.replace(b"%d",str(i).encode())+b"# "+os.urandom(8).hex().encode()+b"\n"
        w.append(t(lambda: p.write_bytes(data))); r1.append(t(p.read_bytes)); r2.append(t(p.read_bytes))
    print(name, *(f"{k} median {s.median(v):.1f} mean {s.mean(v):.1f} p90 {sorted(v)[53]:.1f};" for k,v in (("write",w),("read1",r1),("read2",r2))))
src=root/"copy"; print("copytree of the 180 files, ms:", round(t(lambda: shutil.copytree(root, root.with_name(root.name+"_c")))))
shutil.rmtree(root); shutil.rmtree(root.with_name(root.name+"_c"))
