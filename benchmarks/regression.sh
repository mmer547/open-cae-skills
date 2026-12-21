#!/usr/bin/env bash
set -eu
prefix=$(realpath "$1")
out=$2
mkdir -p "$out"
failed=0
for profile in 1912 2412 ccx elmer su2; do
  (source "$prefix/$profile.sh"; python benchmarks/solvers.py "$profile" "$out/$profile") || failed=1
done
python benchmarks/deltas.py "$out" || failed=1
exit "$failed"
