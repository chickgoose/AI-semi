#!/bin/sh
set -eu
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest \
  tests.redred_mc_wtb_predictor_stage3_query_output_envelope.test_query_output_envelope
