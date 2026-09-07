#!/usr/bin/env bash
set -euo pipefail

test_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
project_root="$(cd "$test_dir/../.." && pwd)"
output_dir="$(mktemp -d /tmp/scale240-merge2.XXXXXX)"
trap 'rm -rf "$output_dir"' EXIT

python3 "$test_dir/test_reference.py"

iverilog_bin="${IVERILOG:-iverilog}"
vvp_bin="${VVP:-vvp}"
verilator_bin="${VERILATOR:-verilator}"
xrun_bin="${XRUN:-xrun}"
simulator="${SCALE240_SIMULATOR:-auto}"

if [[ "$simulator" == auto ]]; then
  if command -v "$iverilog_bin" >/dev/null 2>&1 && \
     command -v "$vvp_bin" >/dev/null 2>&1; then
    simulator=iverilog
  elif command -v "$verilator_bin" >/dev/null 2>&1; then
    simulator=verilator
  elif command -v "$xrun_bin" >/dev/null 2>&1; then
    simulator=xrun
  else
    echo "HOLD_SIMULATOR: no supported SystemVerilog simulator found" >&2
    exit 77
  fi
fi

cd "$project_root"
if [[ "$simulator" == iverilog ]]; then
  command -v "$iverilog_bin" >/dev/null 2>&1
  command -v "$vvp_bin" >/dev/null 2>&1
  "$iverilog_bin" -g2012 -Wall -s scale240_merge2_tb \
    -o "$output_dir/scale240_merge2.vvp" \
    rtl/scale240/scale240_merge2.sv \
    tests/scale240_merge2/scale240_merge2_tb.sv
  "$vvp_bin" "$output_dir/scale240_merge2.vvp" | tee "$output_dir/simulation.log"
elif [[ "$simulator" == verilator ]]; then
  command -v "$verilator_bin" >/dev/null 2>&1
  "$verilator_bin" --binary --timing --assert -Wall -Wno-fatal \
    --top-module scale240_merge2_tb \
    --Mdir "$output_dir/obj_dir" \
    rtl/scale240/scale240_merge2.sv \
    tests/scale240_merge2/scale240_merge2_tb.sv
  "$output_dir/obj_dir/Vscale240_merge2_tb" | tee "$output_dir/simulation.log"
elif [[ "$simulator" == xrun ]]; then
  command -v "$xrun_bin" >/dev/null 2>&1
  "$xrun_bin" -64bit -sv -clean -timescale 1ns/1ps \
    -top scale240_merge2_tb \
    -xmlibdirname "$output_dir/xcelium.d" \
    rtl/scale240/scale240_merge2.sv \
    tests/scale240_merge2/scale240_merge2_tb.sv \
    | tee "$output_dir/simulation.log"
else
  printf 'unsupported SCALE240_SIMULATOR=%s\n' "$simulator" >&2
  exit 64
fi
grep -q '^SCALE240_MERGE2_PASS ' "$output_dir/simulation.log"

printf 'SCALE240_MERGE2_TEST_PASS simulator=%s\n' "$simulator"
