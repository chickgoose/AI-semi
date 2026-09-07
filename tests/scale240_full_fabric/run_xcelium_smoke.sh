#!/usr/bin/env bash
set -euo pipefail

test_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
project_root="$(cd "$test_dir/../.." && pwd)"
generator="$project_root/rtl/scale240/generate_scale240_full_fabric.py"
manifest="$project_root/rtl/scale240/scale240_full_fabric_manifest.json"
source_filelist="$test_dir/xcelium_sources.f"
run_dir="$(mktemp -d /tmp/scale240-full-fabric-xrun.XXXXXX)"
trap 'rm -rf "$run_dir"' EXIT

generated_rtl="$run_dir/scale240_full_fabric_240x180.sv"
runtime_filelist="$run_dir/xcelium_runtime.f"

python3 -B "$generator" --output "$generated_rtl" --print-sha256
python3 -B "$test_dir/verify_generated_artifact.py" \
  --artifact "$generated_rtl" --manifest "$manifest"

: > "$runtime_filelist"
while IFS= read -r relative_source || [[ -n "$relative_source" ]]; do
  case "$relative_source" in
    ""|'#'*) continue ;;
  esac
  if [[ "$relative_source" = /* || "$relative_source" == *..* ]]; then
    printf 'invalid repository-relative source in %s: %s\n' \
      "$source_filelist" "$relative_source" >&2
    exit 1
  fi
  if [[ ! -f "$project_root/$relative_source" ]]; then
    printf 'missing source from %s: %s\n' "$source_filelist" "$relative_source" >&2
    exit 1
  fi
  printf '%s/%s\n' "$project_root" "$relative_source" >> "$runtime_filelist"
done < "$source_filelist"
printf '%s\n' "$generated_rtl" >> "$runtime_filelist"

xrun_bin="${SCALE240_XRUN:-xrun}"
if ! command -v "$xrun_bin" >/dev/null 2>&1; then
  printf 'HOLD_SIMULATOR: generated artifact and manifest passed; Xcelium xrun is unavailable\n' >&2
  exit 77
fi

snapshot="scale240_full_fabric_240x180_smoke"
(
  cd "$run_dir"
  "$xrun_bin" -64bit -sv -clean -define SYNTHESIS \
    -top scale240_full_fabric_240x180 \
    -snapshot "$snapshot" -elaborate \
    -xmlibdirname "$run_dir/xcelium.d" \
    -f "$runtime_filelist" -l "$run_dir/elaborate.log"
)

echo "SCALE240_FULL_FABRIC_XCELIUM_ELAB_PASS snapshot=$snapshot"
