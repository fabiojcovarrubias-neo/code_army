import turn
F = "test_ptm_vm_files.py"
print("REAL", *turn.run(turn.copy("real"), "real", ["test_ptm_scale.py", "test_ptm_scale_pass.py", "test_ptm_vm.py", F]))
for v in [turn.VARIANTS[-1], ("nopack", "ptm_vm_files", "root, listing = extended(root), {}", "listing = {}", F)]:
    name, (code, failed, last) = turn.variant(v)
    print("CAUGHT" if code == 1 else f"NOT CAUGHT ({code})", name, *last, *failed, sep="\n  ")
