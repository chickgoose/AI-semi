#!/usr/bin/env bash
set -euo pipefail

repo_root=$(cd "$(dirname "$0")/../.." && pwd)
run_dir=$(mktemp -d /tmp/scale240-overflow-leaf.XXXXXX)
trap 'rm -rf "$run_dir"' EXIT
cd "$repo_root"

top=scale240_hybrid_overflow_leaf_4x4_tb
filelist=tests/scale240_overflow_leaf/files.f
simulator=${SCALE240_SIMULATOR:-auto}

python3 -B tests/scale240_overflow_leaf/model_check.py

if [[ "$simulator" == auto ]]; then
  if command -v xrun >/dev/null 2>&1; then
    simulator=xrun
  elif command -v verilator >/dev/null 2>&1; then
    simulator=verilator
  elif command -v iverilog >/dev/null 2>&1 && command -v vvp >/dev/null 2>&1; then
    simulator=iverilog
  else
    echo "HOLD_SIMULATOR: model passed; no supported SystemVerilog simulator found" >&2
    exit 77
  fi
fi

case "$simulator" in
  xrun)
    if ! command -v xrun >/dev/null 2>&1; then
      echo "HOLD_SIMULATOR: requested SCALE240_SIMULATOR=xrun is unavailable" >&2
      exit 77
    fi
    ;;
  verilator)
    if ! command -v verilator >/dev/null 2>&1; then
      echo "HOLD_SIMULATOR: requested SCALE240_SIMULATOR=verilator is unavailable" >&2
      exit 77
    fi
    ;;
  iverilog)
    if ! command -v iverilog >/dev/null 2>&1 || ! command -v vvp >/dev/null 2>&1; then
      echo "HOLD_SIMULATOR: requested SCALE240_SIMULATOR=iverilog is unavailable" >&2
      exit 77
    fi
    ;;
  *)
    echo "error: SCALE240_SIMULATOR must be auto, xrun, verilator, or iverilog" >&2
    exit 2
    ;;
esac

for depth in 1 2 3 5; do
  case "$simulator" in
    xrun)
      snapshot="scale240_overflow_leaf_d${depth}"
      library="$run_dir/xcelium-depth-${depth}.d"
      xrun -64bit -sv -timescale 1ns/1ps -top "$top" \
        -snapshot "$snapshot" -elaborate -xmlibdirname "$library" \
        -defparam "${top}.OV_DEPTH=${depth}" -f "$filelist" \
        -l "$run_dir/elaborate-depth-${depth}.log"
      xrun -64bit -R -snapshot "$snapshot" -xmlibdirname "$library" \
        -l "$run_dir/run-depth-${depth}.log"
      ;;
    verilator)
      verilator --binary --timing --assert -Wall -Wno-fatal \
        --top-module "$top" -GOV_DEPTH="$depth" \
        -Mdir "$run_dir/obj-depth-${depth}" -f "$filelist"
      "$run_dir/obj-depth-${depth}/V${top}"
      ;;
    iverilog)
      iverilog -g2012 -DSYNTHESIS -Wall -s "$top" \
        -P"${top}.OV_DEPTH=${depth}" \
        -o "$run_dir/tb-depth-${depth}.vvp" -f "$filelist"
      vvp "$run_dir/tb-depth-${depth}.vvp"
      ;;
  esac
done

if [[ "$simulator" == iverilog ]]; then
  echo "HOLD_REDUCED_ASSERTIONS: Icarus TB passed, but RTL SVA was excluded" >&2
  exit 77
fi

echo "SCALE240_OVERFLOW_LEAF_RTL_PASS simulator=${simulator} assertions=enabled depths=1,2,3,5"
