# usage: run_heavy.sh <folder with skills/ and vendor/> <cores> <output folder> <files at once> <limit in seconds> <file>...
# Files start in the given order; none runs past the limit. The serial lane runs alone at the end. Installs nothing.
set -u
BASE=$HOME/.local/bin/python3.12; SRC=$1 CORES=$2 OUT=$3 ATONCE=$4 END=$(( $(date +%s) + $5 )); shift 5
W=$(mktemp -d /tmp/ccscale.XXXX); cp -r "$SRC/skills" "$SRC/agents" "$SRC/vendor" "$W/"; cd "$W/skills/execute-testing-forces" || exit 2
$BASE -m venv --without-pip "$W/venv" && echo "$W/vendor" > "$W/venv/lib/python3.12/site-packages/vendor.pth" || exit 2
PY=$W/venv/bin/python; export PYTHONDONTWRITEBYTECODE=1 PY W OUT END; mkdir -p "$OUT"; taskset -cp "0-$((CORES - 1))" $$ > /dev/null
one() { # <file> <marker expression> <suffix>
  left=$(( END - $(date +%s) )); [ $left -gt 60 ] || { echo "$1$3 NOT STARTED"; return; }
  s=$(date +%s); timeout -k 20 $left $PY -m pytest -p no:cacheprovider -v -rs --durations=5 -m "$2" --basetemp="$W/bt_$1$3" "tests/test_ptm_$1.py" > "$OUT/$1$3.txt" 2>&1
  echo "$(date +%T) $1$3 exit $? $(( $(date +%s) - s ))s $(tail -1 "$OUT/$1$3.txt" | cut -c1-120)"; }
export -f one
printf '%s\n' "$@" | xargs -P "$ATONCE" -I{} bash -c 'one {} "not serial_timing" ""'
for f in "$@"; do grep -q serial_timing "tests/test_ptm_$f.py" && one "$f" serial_timing _serial; done
rm -rf "$W"
