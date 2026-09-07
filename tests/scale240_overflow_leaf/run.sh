#!/usr/bin/env bash
set -euo pipefail

repo_root=$(cd "$(dirname "$0")/../.." && pwd)
run_dir=$(mktemp -d)
trap 'rm -rf "$run_dir"' EXIT
cd "$repo_root"

top=scale240_hybrid_overflow_leaf_4x4_tb
filelist=tests/scale240_overflow_leaf/files.f

if command -v iverilog >/dev/null 2>&1 && command -v vvp >/dev/null 2>&1; then
  iverilog -g2012 -DSYNTHESIS -s "$top" -o "$run_dir/tb.vvp" -f "$filelist"
  vvp "$run_dir/tb.vvp"
elif command -v verilator >/dev/null 2>&1; then
  verilator --binary --timing --assert -Wall -Wno-fatal \
    --top-module "$top" -Mdir "$run_dir/obj" -f "$filelist"
  "$run_dir/obj/V${top}"
elif command -v xrun >/dev/null 2>&1; then
  xrun -64bit -sv -clean -top "$top" -f "$filelist" \
    -xmlibdirname "$run_dir/xcelium.d"
else
  echo "SKIP: no supported SystemVerilog simulator found" >&2
  exit 77
fi
