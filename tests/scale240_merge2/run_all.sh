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

cd "$project_root"
if command -v "$iverilog_bin" >/dev/null 2>&1 && \
   command -v "$vvp_bin" >/dev/null 2>&1; then
  "$iverilog_bin" -g2012 -Wall -s scale240_merge2_tb \
    -o "$output_dir/scale240_merge2.vvp" \
    rtl/scale240/scale240_merge2.sv \
    tests/scale240_merge2/scale240_merge2_tb.sv
  "$vvp_bin" "$output_dir/scale240_merge2.vvp" | tee "$output_dir/simulation.log"
elif command -v "$verilator_bin" >/dev/null 2>&1; then
  "$verilator_bin" --binary --timing --assert -Wall -Wno-fatal \
    --top-module scale240_merge2_tb \
    --Mdir "$output_dir/obj_dir" \
    rtl/scale240/scale240_merge2.sv \
    tests/scale240_merge2/scale240_merge2_tb.sv
  "$output_dir/obj_dir/Vscale240_merge2_tb" | tee "$output_dir/simulation.log"
else
  printf 'no RTL simulator found (tried %s/%s and %s)\n' \
    "$iverilog_bin" "$vvp_bin" "$verilator_bin" >&2
  exit 2
fi
grep -q '^SCALE240_MERGE2_PASS ' "$output_dir/simulation.log"

printf 'SCALE240_MERGE2_TEST_PASS\n'
