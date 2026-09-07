#!/usr/bin/env bash
set -euo pipefail

test_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

python3 -B "$test_dir/test_sparse_structure.py"
exec "$test_dir/run_xcelium_functional.sh"
