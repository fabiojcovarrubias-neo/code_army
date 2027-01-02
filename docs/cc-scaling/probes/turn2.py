import turn
OFF = ("from ptm_concurrent import extended\n", "def extended(path):\n    return path\n\n\n")
F = "test_ptm_vm_files.py"
for v in [("nolong", "ptm_vm_files", *OFF, F),
          ("nodigest", "ptm_vm_files", "    root = extended(root)\n    return {path", "    return {path", F),
          ("nopack", "ptm_vm_files", "root, listing = extended(root), {}", "listing = {}", F)]:
    name, (code, failed, last) = turn.variant(v)
    print("CAUGHT" if code == 1 else f"NOT CAUGHT ({code})", name, *last, *failed, sep="\n  ")
