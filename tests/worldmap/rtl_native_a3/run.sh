#!/usr/bin/env bash
set -uo pipefail

repo_root=$(cd "$(dirname "$0")/../../.." && pwd)
run_tmp=$(mktemp -d /tmp/worldmap-native-a3.XXXXXX)
trap 'rm -rf -- "$run_tmp"' EXIT

cd "$repo_root"

if command -v xrun >/dev/null 2>&1; then
  set +e
  xrun -64bit -sv -f tests/worldmap/rtl_native_a3/worldmap_native_a3.f \
    -top wm_mapper_native_tb -R \
    -xmlibdirname "$run_tmp/xcelium.d" -l "$run_tmp/xrun.log"
  result=$?
  set -e
elif command -v iverilog >/dev/null 2>&1 && command -v vvp >/dev/null 2>&1; then
  set +e
  iverilog -g2012 -s wm_mapper_native_tb -o "$run_tmp/wm_native_a3.vvp" \
    -f tests/worldmap/rtl_native_a3/worldmap_native_a3.f
  result=$?
  if [ "$result" -eq 0 ]; then
    vvp "$run_tmp/wm_native_a3.vvp" | tee "$run_tmp/native.log"
    result=${PIPESTATUS[0]}
  fi
  set -e
elif [ -x /tmp/worldmap_tools_a9/root/usr/bin/iverilog ] &&
     [ -x /tmp/worldmap_tools_a9/root/usr/bin/vvp ]; then
  # Coordinated a9 tool staging: extracted Debian packages, not a system install.
  a9_tool_root=/tmp/worldmap_tools_a9/root
  set +e
  "$a9_tool_root/usr/bin/iverilog" \
    -B "$a9_tool_root/usr/lib/x86_64-linux-gnu/ivl" \
    -g2012 -s wm_mapper_native_tb -o "$run_tmp/wm_native_a3.vvp" \
    -f tests/worldmap/rtl_native_a3/worldmap_native_a3.f
  result=$?
  if [ "$result" -eq 0 ]; then
    LD_LIBRARY_PATH="$a9_tool_root/usr/lib/x86_64-linux-gnu${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}" \
      "$a9_tool_root/usr/bin/vvp" "$run_tmp/wm_native_a3.vvp" |
      tee "$run_tmp/native.log"
    result=${PIPESTATUS[0]}
  fi
  set -e
elif command -v verilator >/dev/null 2>&1; then
  set +e
  verilator --binary --timing --top-module wm_mapper_native_tb \
    --Mdir "$run_tmp/obj" -f tests/worldmap/rtl_native_a3/worldmap_native_a3.f
  result=$?
  if [ "$result" -eq 0 ]; then
    "$run_tmp/obj/Vwm_mapper_native_tb" | tee "$run_tmp/native.log"
    result=${PIPESTATUS[0]}
  fi
  set -e
else
  echo "HOLD_SIMULATOR: xrun, iverilog/vvp, and verilator are unavailable"
  exit 77
fi

if [ "$result" -ne 0 ]; then
  echo "FAIL_WORLDMAP_NATIVE_A3 simulator_exit=$result"
  exit "$result"
fi

log_path="$run_tmp/native.log"
if [ -f "$run_tmp/xrun.log" ]; then
  log_path="$run_tmp/xrun.log"
fi
if ! rg -q "PASS_WORLDMAP_NATIVE_A3" "$log_path"; then
  echo "FAIL_WORLDMAP_NATIVE_A3 missing_pass_marker"
  exit 1
fi

echo "PASS_WORLDMAP_NATIVE_A3 runner_verified_marker"
