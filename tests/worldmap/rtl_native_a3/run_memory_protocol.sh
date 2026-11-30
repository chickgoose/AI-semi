#!/usr/bin/env bash
set -uo pipefail

repo_root=$(cd "$(dirname "$0")/../../.." && pwd)
memory_rtl="$repo_root/rtl/worldmap/wm_world_count_memory.sv"
if [ ! -f "$memory_rtl" ]; then
  memory_rtl=/home/chickgoose/projects/a1/rtl/worldmap/wm_world_count_memory.sv
fi
if [ ! -f "$memory_rtl" ]; then
  echo "HOLD_MEMORY_RTL: wm_world_count_memory.sv unavailable"
  exit 77
fi

run_tmp=$(mktemp -d /tmp/worldmap-memory-a3.XXXXXX)
trap 'rm -rf -- "$run_tmp"' EXIT
cd "$repo_root"

if command -v xrun >/dev/null 2>&1; then
  set +e
  xrun -64bit -sv "$memory_rtl" \
    tests/worldmap/rtl_native_a3/memory_protocol_tb.sv \
    -top memory_protocol_tb -R \
    -xmlibdirname "$run_tmp/xcelium.d" -l "$run_tmp/xrun.log"
  result=$?
  log_path="$run_tmp/xrun.log"
  set -e
elif command -v iverilog >/dev/null 2>&1 && command -v vvp >/dev/null 2>&1; then
  set +e
  iverilog -g2012 -s memory_protocol_tb -o "$run_tmp/memory.vvp" \
    "$memory_rtl" tests/worldmap/rtl_native_a3/memory_protocol_tb.sv
  result=$?
  if [ "$result" -eq 0 ]; then
    vvp "$run_tmp/memory.vvp" | tee "$run_tmp/native.log"
    result=${PIPESTATUS[0]}
  fi
  log_path="$run_tmp/native.log"
  set -e
elif [ -x /tmp/worldmap_tools_a9/root/usr/bin/iverilog ] &&
     [ -x /tmp/worldmap_tools_a9/root/usr/bin/vvp ]; then
  a9_tool_root=/tmp/worldmap_tools_a9/root
  set +e
  "$a9_tool_root/usr/bin/iverilog" \
    -B "$a9_tool_root/usr/lib/x86_64-linux-gnu/ivl" \
    -g2012 -s memory_protocol_tb -o "$run_tmp/memory.vvp" \
    "$memory_rtl" tests/worldmap/rtl_native_a3/memory_protocol_tb.sv
  result=$?
  if [ "$result" -eq 0 ]; then
    LD_LIBRARY_PATH="$a9_tool_root/usr/lib/x86_64-linux-gnu${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}" \
      "$a9_tool_root/usr/bin/vvp" "$run_tmp/memory.vvp" |
      tee "$run_tmp/native.log"
    result=${PIPESTATUS[0]}
  fi
  log_path="$run_tmp/native.log"
  set -e
else
  echo "HOLD_SIMULATOR: xrun and iverilog/vvp are unavailable"
  exit 77
fi

if [ "$result" -ne 0 ]; then
  echo "FAIL_WORLDMAP_MEMORY_PROTOCOL_A3 simulator_exit=$result"
  exit "$result"
fi
if ! rg -q "PASS_WORLDMAP_MEMORY_PROTOCOL_A3" "$log_path"; then
  echo "FAIL_WORLDMAP_MEMORY_PROTOCOL_A3 missing_pass_marker"
  exit 1
fi
echo "PASS_WORLDMAP_MEMORY_PROTOCOL_A3 runner_verified_marker"
