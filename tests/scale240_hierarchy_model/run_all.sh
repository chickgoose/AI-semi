#!/usr/bin/env bash
set -euo pipefail

repo_root=$(cd "$(dirname "$0")/../.." && pwd)
cd "$repo_root"

python3 -B -m unittest discover -s tests/scale240_hierarchy_model -p 'test_*.py' -v
python3 -B -m tests.scale240_hierarchy_model.run_model --geometry all --fan-in all \
  --output /tmp/scale240-hierarchy-model-report.json
python3 -B -m tests.scale240_hierarchy_model.run_integrated_8x8 \
  --output /tmp/scale240-integrated-8x8-report.json
python3 -B -m tests.scale240_hierarchy_model.run_integrated_scale240 \
  --output /tmp/scale240-integrated-full-report.json
echo "SCALE240_HIERARCHY_PYTHON_PASS rtl_status=NOT_EVALUATED physical_status=NOT_EVALUATED"
