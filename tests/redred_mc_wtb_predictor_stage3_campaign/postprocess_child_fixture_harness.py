"""Test-only screen fixture around the real postprocess request protocol."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from benchmarks.redred_mc_wtb_predictor_stage3 import campaign108  # noqa: E402
from benchmarks.redred_mc_wtb_predictor_stage3 import (  # noqa: E402
    campaign_postprocess_child,
)
from benchmarks.redred_mc_wtb_stage4_contract import canonical_sha256  # noqa: E402


def _screen(unused_dataset, output_path, executable_path, config_path, cncp):
    del unused_dataset
    output = json.loads(Path(output_path).read_text(encoding="utf-8"))
    body = {
        "schema": "fixture-isolated-screen-result/v1",
        "candidate_id": output["candidate_id"],
        "cncp": {"declared_values": cncp},
        "provenance": {
            "candidate_output_sha256": output["aggregate_sha256"],
            "candidate_executable_sha256": hashlib.sha256(
                Path(executable_path).read_bytes()
            ).hexdigest(),
            "candidate_config_sha256": hashlib.sha256(
                Path(config_path).read_bytes()
            ).hexdigest(),
        },
        "labels_accessed": True,
        "screen_process_id": os.getpid(),
    }
    return dict(body, result_sha256=canonical_sha256(body))


def main():
    campaign108.screen108.run_locked_screen108 = _screen
    campaign108.screen108.verify_screen108_result_envelope = (
        lambda value: value["result_sha256"]
    )
    return campaign_postprocess_child.main()


if __name__ == "__main__":
    raise SystemExit(main())
