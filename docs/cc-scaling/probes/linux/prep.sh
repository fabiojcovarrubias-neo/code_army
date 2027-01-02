# usage: prep.sh <vendor folder>: adds this Linux's own native packages to the pure-Python ones; installs nothing
A=$HOME/.cache/uv/archive-v0; V=$1
rm -rf "$V/coverage" "$V/hypothesis"
cp -rL $A/pEDMRJBUzgyIo7R7/coverage "$V/"; cp -rL $A/MhK273Y2qeBXbA4d/hypothesis "$V/"
ls -d $A/*/_hypothesis_* $A/MhK273Y2qeBXbA4d/* $A/pEDMRJBUzgyIo7R7/* 2>/dev/null
for f in $A/MhK273Y2qeBXbA4d/*; do case $f in *.dist-info|*hypothesis) ;; *) cp -rL "$f" "$V/";; esac; done
for d in $A/MhK273Y2qeBXbA4d/*.dist-info $A/pEDMRJBUzgyIo7R7/*.dist-info; do cp -rL "$d" "$V/"; done
cd /tmp; PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$V $HOME/.local/bin/python3.12 -c "
import coverage, coverage.tracer, hypothesis, pytest, importlib.metadata as m
print(coverage.__version__, hypothesis.__version__, pytest.__version__, [e.name for e in m.entry_points(group='pytest11')])"
