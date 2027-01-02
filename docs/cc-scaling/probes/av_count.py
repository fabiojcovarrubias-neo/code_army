"""Files and bytes in the temp folders and mirrors that recorded mutation runs left, and the files one pytest start opens."""
import pathlib,sys
for d in sys.argv[1:]:
    n=b=0
    for p in pathlib.Path(d).rglob("*"):
        if p.is_file(): n+=1; b+=p.stat().st_size
    print(d, n, "files", b//2**20, "MB")
