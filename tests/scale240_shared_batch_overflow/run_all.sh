#!/usr/bin/env bash
set -euo pipefail

test_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo_root="$(cd "${test_dir}/../.." && pwd)"
rtl="${repo_root}/rtl/scale240/scale240_shared_batch_overflow.sv"
tb="${test_dir}/scale240_shared_batch_overflow_tb.sv"
build_dir="$(mktemp -d /tmp/scale240-batch-overflow.XXXXXX)"
trap 'rm -rf "${build_dir}"' EXIT

python3 "${test_dir}/model_check.py"

simulator="${SCALE240_SIMULATOR:-auto}"
if [[ "${simulator}" == "auto" ]]; then
  if command -v xrun >/dev/null 2>&1; then
    simulator=xrun
  elif command -v iverilog >/dev/null 2>&1 && command -v vvp >/dev/null 2>&1; then
    simulator=iverilog
  else
    printf '%s\n' \
      "HOLD_SIMULATOR: deterministic model passed; no xrun or iverilog/vvp available" >&2
    exit 77
  fi
fi

for depth in 1 3 5; do
  exhaustive=0
  if [[ "${depth}" == "1" ]]; then
    exhaustive=1
  fi
  case "${simulator}" in
    xrun)
      snapshot="scale240_batch_overflow_d${depth}"
      xrun -64bit -sv -timescale 1ns/1ps \
        -top scale240_shared_batch_overflow_tb \
        -snapshot "${snapshot}" -elaborate \
        -xmlibdirname "${build_dir}/xcelium-depth-${depth}.d" \
        -defparam "scale240_shared_batch_overflow_tb.OV_DEPTH=${depth}" \
        -defparam "scale240_shared_batch_overflow_tb.EXHAUSTIVE=${exhaustive}" \
        "${rtl}" "${tb}" -l "${build_dir}/elaborate-depth-${depth}.log"
      xrun -64bit -R -snapshot "${snapshot}" \
        -xmlibdirname "${build_dir}/xcelium-depth-${depth}.d" \
        -l "${build_dir}/run-depth-${depth}.log"
      ;;
    iverilog)
      iverilog -g2012 -Wall \
        -s scale240_shared_batch_overflow_tb \
        -Pscale240_shared_batch_overflow_tb.OV_DEPTH="${depth}" \
        -Pscale240_shared_batch_overflow_tb.EXHAUSTIVE="${exhaustive}" \
        -o "${build_dir}/sim-depth-${depth}" "${rtl}" "${tb}"
      vvp "${build_dir}/sim-depth-${depth}"
      ;;
    *)
      printf 'HOLD_SIMULATOR: unsupported SCALE240_SIMULATOR=%s\n' \
        "${simulator}" >&2
      exit 77
      ;;
  esac
done

if command -v yosys >/dev/null 2>&1; then
  yosys -q -p "read_verilog -sv ${rtl}; chparam -set TAG_W 32 -set OV_DEPTH 3 scale240_shared_batch_overflow; prep -top scale240_shared_batch_overflow; check"
else
  echo "SKIP_SYNTHESIS_TOOL: yosys is not available"
fi

echo "SCALE240_BATCH_OVERFLOW_RTL_PASS simulator=${simulator}"
