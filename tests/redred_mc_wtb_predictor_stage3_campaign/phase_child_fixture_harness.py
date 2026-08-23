"""Isolated-process fixture harness for the real campaign phase worker."""

from __future__ import annotations

from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from benchmarks.redred_mc_wtb_predictor_stage3 import campaign108  # noqa: E402
from benchmarks.redred_mc_wtb_predictor_stage3 import campaign_phase_child  # noqa: E402
from tests.redred_mc_wtb_predictor_stage3_campaign.test_campaign108 import (  # noqa: E402
    _fixture,
)


def main() -> int:
    if len(sys.argv) != 2 or sys.argv[1] not in ("production", "verification"):
        return 64
    bundle, baseline = _fixture()
    campaign108.build_locked_stage3_new108_adapter = lambda unused: bundle
    campaign108.verify_stage3_new108_adapter = (
        lambda unused_bundle, unused_root: bundle.provenance_seal[
            "aggregate_sha256"
        ]
    )
    campaign108.evaluate_current_cav_registry_bounded = (
        lambda unused_registry, unused_events, unused_poses: baseline
    )
    response = campaign_phase_child.run_request(
        sys.stdin.buffer.read(), sys.argv[1]
    )
    sys.stdout.buffer.write(response)
    sys.stdout.buffer.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
