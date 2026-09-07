#!/usr/bin/env bash
set -euo pipefail

test_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
project_root="$(cd "$test_dir/../.." && pwd)"
run_dir="$(mktemp -d /tmp/scale240-wrapper-8x8.XXXXXX)"
trap 'rm -rf "$run_dir"' EXIT

python3 -B "$test_dir/test_structure.py"

sources=(
  "$project_root/rtl/scale240/scale240_hybrid_overflow_leaf_4x4.sv"
  "$project_root/rtl/scale240/scale240_merge2.sv"
  "$project_root/rtl/scale240/scale240_wrapper_8x8.sv"
  "$project_root/tests/scale240_wrapper_8x8/scale240_wrapper_8x8_tb.sv"
)

simulator="${SCALE240_SIMULATOR:-auto}"
if [[ "$simulator" == auto ]]; then
  if command -v xrun >/dev/null 2>&1; then
    simulator=xrun
  elif command -v iverilog >/dev/null 2>&1 && command -v vvp >/dev/null 2>&1; then
    simulator=iverilog
  elif command -v verilator >/dev/null 2>&1; then
    simulator=verilator
  else
    echo "HOLD_SIMULATOR: structural/mapping tests passed; no xrun, iverilog/vvp, or verilator available" >&2
    exit 77
  fi
fi

case "$simulator" in
  xrun)
    command -v xrun >/dev/null 2>&1 || {
      echo "HOLD_SIMULATOR: requested xrun is unavailable" >&2
      exit 77
    }
    ;;
  iverilog)
    command -v iverilog >/dev/null 2>&1 && command -v vvp >/dev/null 2>&1 || {
      echo "HOLD_SIMULATOR: requested iverilog/vvp is unavailable" >&2
      exit 77
    }
    ;;
  verilator)
    command -v verilator >/dev/null 2>&1 || {
      echo "HOLD_SIMULATOR: requested verilator is unavailable" >&2
      exit 77
    }
    ;;
esac

cd "$run_dir"
case "$simulator" in
  xrun)
    xrun -64bit -sv -clean -timescale 1ns/1ps -top scale240_wrapper_8x8_tb \
      "${sources[@]}" \
      -xmlibdirname "$run_dir/xcelium.d" | tee "$run_dir/simulation.log"
    ;;
  iverilog)
    iverilog -g2012 -DSYNTHESIS -Wall -s scale240_wrapper_8x8_tb \
      -o "$run_dir/tb.vvp" "${sources[@]}"
    vvp "$run_dir/tb.vvp" | tee "$run_dir/simulation.log"
    ;;
  verilator)
    verilator --binary --timing --assert -Wall -Wno-fatal \
      --top-module scale240_wrapper_8x8_tb \
      --Mdir "$run_dir/obj_dir" "${sources[@]}"
    "$run_dir/obj_dir/Vscale240_wrapper_8x8_tb" | tee "$run_dir/simulation.log"
    ;;
  *)
    printf 'HOLD_SIMULATOR: unsupported SCALE240_SIMULATOR=%s\n' "$simulator" >&2
    exit 77
    ;;
esac

grep -q '^SCALE240_WRAPPER_8X8_PASS ' "$run_dir/simulation.log"
echo "SCALE240_WRAPPER_8X8_TEST_PASS simulator=$simulator"
