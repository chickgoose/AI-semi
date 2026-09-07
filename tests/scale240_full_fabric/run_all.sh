#!/usr/bin/env bash
set -euo pipefail

test_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

python3 -B "$test_dir/test_full_fabric_generator.py"
python3 -B "$test_dir/test_xcelium_runner.py"
echo "SCALE240_FULL_FABRIC_STRUCTURAL_PASS"
