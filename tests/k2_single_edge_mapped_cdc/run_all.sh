#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$repo_root"
PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest \
  tests.k2_single_edge_mapped_cdc.test_verify -v
