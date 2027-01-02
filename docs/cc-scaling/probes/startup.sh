# one processor, no bytecode or cache written into the copy
PY=<SOURCE_REPO>/.venv/Scripts/python.exe
T=tests/unit/slice_plan/test_slice_plan_module.py
t() { local n=$1; shift; for i in 1 2 3; do s=$(date +%s.%N); "$@" > <WORK>/ccs/sp_$n.txt 2>&1; c=$?; e=$(date +%s.%N); printf "%s exit %s %.1fs\n" "$n" $c $(echo "$e - $s" | bc 2>/dev/null || python3.12 -c "print($e-$s)"); done; }
cd <WORK>/ccs/sp
t bare $PY -c pass
t import_pytest $PY -c "import pytest"
t normal $PY -m pytest -q -p no:cacheprovider $T
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 t noautoload $PY -m pytest -q -p no:cacheprovider $T
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 t noconftest $PY -m pytest -q -p no:cacheprovider --noconftest $T
$PY -X importtime -m pytest -q -p no:cacheprovider $T 2> <WORK>/ccs/sp_imp.txt > /dev/null
