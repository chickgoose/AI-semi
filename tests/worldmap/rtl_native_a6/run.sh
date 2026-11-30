#!/usr/bin/env bash
set -u

task_root=$(CDPATH= cd -- "$(dirname -- "$0")/../../.." && pwd)
test_dir="$task_root/tests/worldmap/rtl_native_a6"
build_dir="${TMPDIR:-/tmp}/worldmap-erp-a6-${USER:-user}"
mkdir -p "$build_dir"

python3 -B "$task_root/worldmap/erp_constants.py" --check || exit 1
python3 -B "$test_dir/generate_vectors.py" --check || exit 1

simulator=${WORLDMAP_SIMULATOR:-auto}
if [[ "$simulator" == auto ]]; then
  if command -v xrun >/dev/null 2>&1; then simulator=xrun
  elif command -v iverilog >/dev/null 2>&1; then simulator=iverilog
  elif command -v verilator >/dev/null 2>&1; then simulator=verilator
  else
    echo "HOLD_NO_LOCAL_SIMULATOR constants_and_vectors_check_passed"
    exit 77
  fi
fi

configs=("2 1" "3 2" "9 8" "11 10")
for config in "${configs[@]}"; do
  read -r width_log2 height_log2 <<<"$config"
  vectors="$test_dir/vectors_w${width_log2}_h${height_log2}.mem"
  count=$(wc -l < "$vectors")
  tag="w${width_log2}_h${height_log2}"
  case "$simulator" in
    xrun)
      run_dir="$build_dir/xrun_$tag"
      mkdir -p "$run_dir"
      (cd "$run_dir" && xrun -64bit -sv -timescale 1ns/1ps \
        -incdir "$task_root/rtl/worldmap" \
        -define "WM_WIDTH_LOG2=$width_log2" \
        -define "WM_HEIGHT_LOG2=$height_log2" \
        "$task_root/rtl/worldmap/wm_erp_mapper.sv" \
        "$test_dir/wm_erp_mapper_tb.sv" \
        +VECTORS="$vectors" +COUNT="$count") || exit 1
      ;;
    iverilog)
      image="$build_dir/erp_$tag.vvp"
      iverilog -g2012 -s wm_erp_mapper_tb \
        -I "$task_root/rtl/worldmap" \
        -D "WM_WIDTH_LOG2=$width_log2" \
        -D "WM_HEIGHT_LOG2=$height_log2" \
        -o "$image" "$task_root/rtl/worldmap/wm_erp_mapper.sv" \
        "$test_dir/wm_erp_mapper_tb.sv" || exit 1
      vvp "$image" +VECTORS="$vectors" +COUNT="$count" || exit 1
      ;;
    verilator)
      obj_dir="$build_dir/verilator_$tag"
      verilator --binary --timing --top-module wm_erp_mapper_tb \
        -I"$task_root/rtl/worldmap" \
        -DWM_WIDTH_LOG2="$width_log2" \
        -DWM_HEIGHT_LOG2="$height_log2" \
        --Mdir "$obj_dir" \
        "$task_root/rtl/worldmap/wm_erp_mapper.sv" \
        "$test_dir/wm_erp_mapper_tb.sv" || exit 1
      "$obj_dir/Vwm_erp_mapper_tb" +VECTORS="$vectors" +COUNT="$count" || exit 1
      ;;
    *)
      echo "unsupported WORLDMAP_SIMULATOR=$simulator" >&2
      exit 2
      ;;
  esac
done

echo "PASS_WM_ERP_NATIVE simulator=$simulator configs=${#configs[@]}"
