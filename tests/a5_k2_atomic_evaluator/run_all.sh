#!/bin/sh
set -eu
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s "$HERE" -p 'test_*.py' -v
PYTHONDONTWRITEBYTECODE=1 python3 "$HERE/run_mutation_suite.py"
PYTHONDONTWRITEBYTECODE=1 python3 "$HERE/verify_actual_fovea_oracle.py"
PYTHONDONTWRITEBYTECODE=1 python3 "$HERE/verify_owner_bindings.py"
printf '%s\n' 'A5_K2_ATOMIC_EVALUATOR_SELF_TEST_PASS no_owner_candidate_pass=1'
