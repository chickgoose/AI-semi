"""Run integrated native and comparator suites; issue a current-code receipt."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from benchmarks.redred_predictor_comparison_v1.campaign import implementation, write

SUITES = (
    "redred_mc_wtb_predictor_stage3_rg3", "redred_mc_wtb_predictor_stage3_dspb",
    "redred_mc_wtb_predictor_stage3_so3_pll", "redred_predictor_runner_v1",
    "redred_predictor_comparison_v1", "redred_predictor_inputs_v1",
    "redred_predictor_independent_v1", "redred_predictor_warmup_v1",
    "redred_predictor_selection_v1",
)
CONTINUOUS_SUITES = (
    "redred_predictor_continuous_v1", "redred_predictor_stability_v1",
    "redred_predictor_continuous_inputs_v1", "redred_predictor_continuous_evidence_v1",
    "redred_predictor_continuous_gates_v1", "redred_predictor_continuous_campaign_v1",
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--continuous", action="store_true",
                        help="Also require integrated continuous replay, evidence, and independent gate tests")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    before = implementation()
    suite = unittest.TestSuite()
    names = SUITES + (CONTINUOUS_SUITES if args.continuous else ())
    for name in names:
        path = ROOT / "tests" / name
        if not path.is_dir():
            raise RuntimeError(f"required integrated suite missing: {name}")
        # Each directory gets a loader to avoid cross-directory discover state.
        suite.addTests(unittest.TestLoader().discover(str(path)))
    with (args.output / "tests.log").open("x") as stream:
        result = unittest.TextTestRunner(stream=stream, verbosity=2).run(suite)
    unchanged = implementation() == before
    receipt = {"status": "PASS" if result.wasSuccessful() and not result.skipped and unchanged else "FAIL",
               "timestamp_utc": datetime.now(timezone.utc).isoformat(), "test_count": result.testsRun,
               "failures": len(result.failures), "errors": len(result.errors),
               "skips": len(result.skipped), "implementation_unchanged": unchanged,
               "implementation_sha256": before, "suites": list(names)}
    write(args.output / "correctness.json", receipt)
    print(json.dumps({k: v for k,v in receipt.items() if k != "implementation_sha256"}, sort_keys=True))
    if receipt["status"] != "PASS":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
