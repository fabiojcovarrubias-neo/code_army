"""is_secret on the names the two tests list: a look at the rule, not a test run."""
import ast, sys
sys.path[:0] = sys.argv[1:3]
from ptm_vm_files import is_secret
tree = ast.parse(open(sys.argv[3], encoding="utf-8").read())
for f in tree.body:
    if isinstance(f, ast.FunctionDef) and f.name in ("test_a_secret_name_is_recognised", "test_ordinary_source_is_no_secret"):
        names = ast.literal_eval(f.decorator_list[0].args[1])
        want = f.name.startswith("test_a_secret")
        print(f.name, len(names), "wrong:", [n for n in names if is_secret(n) != want])
