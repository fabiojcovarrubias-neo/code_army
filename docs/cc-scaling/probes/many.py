"""The file work of launcher test T19's largest example: write 10,000 small records by a rename, then read each."""
import json, os, tempfile, time
from pathlib import Path
with tempfile.TemporaryDirectory() as d:
    root = Path(d); t = time.perf_counter()
    for i in range(10**4):
        p = root / f"s{i:05d}.json"; q = p.with_name(p.name + ".pending"); q.write_text(json.dumps({"id": i})); os.replace(q, p)
    a = time.perf_counter(); [json.loads(p.read_text()) for p in root.glob("*.json")]; b = time.perf_counter()
    print(f"write and rename {a-t:.1f} s, first read {b-a:.1f} s")
