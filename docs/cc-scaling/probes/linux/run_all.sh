# usage: run_all.sh <folder with skills/ and vendor/> <cores> <output folder>. Installs nothing; works in its own /tmp folder.
set -u
PY=$HOME/.local/bin/python3.12
W=$(mktemp -d /tmp/ccscale.XXXX); cp -r "$1/skills" "$1/vendor" "$W/"; cd "$W/skills/execute-testing-forces" || exit 2
# A private interpreter folder, so the packages are found without PYTHONPATH, which some tests replace.
$PY -m venv --without-pip "$W/venv" && echo "$W/vendor" > "$W/venv/lib/python3.12/site-packages/vendor.pth" || exit 2
PY=$W/venv/bin/python; export PYTHONDONTWRITEBYTECODE=1
mkdir -p "$3" "$W/out"
one() { f=$(basename "$1" .py); s=$(date +%s); timeout 2700 $PY -m pytest -p no:cacheprovider -q -rs -m "$2" --basetemp="$W/bt_$f$3" "$1" > "$W/out/$f$3.txt" 2>&1; echo "$f$3 exit $? $(( $(date +%s) - s ))s $(tail -1 "$W/out/$f$3.txt" | cut -c1-120)"; }
export -f one; export PY W
(cd tests; ls ${FILES:-test_*.py}) | sed "s,^,tests/," | taskset -c "0-$(( $2 - 1 ))" xargs -P 4 -I{} bash -c 'one {} "not serial_timing" ""'
for f in $(cd tests; grep -l serial_timing ${FILES:-test_*.py} | sed "s,^,tests/,"); do one "$f" serial_timing _serial; done
cp "$W"/out/*.txt "$3/"; rm -rf "$W"
