"""Synthetic gate examples only, never candidate performance evidence."""
import copy
import unittest
from benchmarks.redred_predictor_comparison_v1.engine import METHODS, ReplayError
from benchmarks.redred_predictor_comparison_v1.selection import select_screen


def fixture():
    sums = dict(zip(METHODS, (100.0, 10.0, 8.0, 9.0, 10.0)))
    strata = {f"X|POSITIVE|{motion}": {"query_count": 10, "sum_angular_error_rad": dict(sums)}
              for motion in ("LOW", "MID", "HIGH")}
    return {"metric": "independent_truth_world_ray_angle_rad", "truth_kind": "independent_gt",
            "binding_status": "ROOT_SUPPLIED",
            "candidate_failed_window_counts": dict.fromkeys(METHODS[2:], 0),
            "aggregate": {"query_count": 30, "sum_angular_error_rad": {k: v*3 for k,v in sums.items()},
                          "tie_counting_waste_fraction": {"sensor_fixed": dict.fromkeys(METHODS, 0.1)}},
            "strata_offline_only": strata}


def change(scores, candidate, motion, value):
    key = f"X|POSITIVE|{motion}"
    before = scores["strata_offline_only"][key]["sum_angular_error_rad"][candidate]
    scores["strata_offline_only"][key]["sum_angular_error_rad"][candidate] = value
    scores["aggregate"]["sum_angular_error_rad"][candidate] += value-before


def run(scores, coverage=True, correct=True):
    return select_screen(scores, source_coverage_verified=coverage, correctness_verified=correct)


class SelectionTests(unittest.TestCase):
    def test_rank_is_not_final_winner(self):
        result = run(fixture())
        self.assertEqual(result["screen_leader"], "RG3")
        self.assertEqual(result["continuous_finalists"], ["RG3", "DSPB"])
        self.assertIsNone(result["final_winner"])
        self.assertIsNone(result["hardware_winner"])

    def test_low_harm_cannot_be_compensated(self):
        scores = fixture()
        change(scores, "RG3", "LOW", 10.03)
        result = run(scores)
        self.assertFalse(result["candidates"]["RG3"]["screen_pass"])
        self.assertIn("low_floor", result["candidates"]["RG3"]["failed_checks"])
        self.assertEqual(result["screen_leader"], "DSPB")

    def test_both_mid_high_required(self):
        scores = fixture()
        change(scores, "RG3", "HIGH", 10.0)
        self.assertFalse(run(scores)["candidates"]["RG3"]["screen_pass"])

    def test_waste_and_candidate_error_are_hard_gates(self):
        scores = fixture()
        scores["aggregate"]["tie_counting_waste_fraction"]["sensor_fixed"]["RG3"] = 0.2
        scores["candidate_failed_window_counts"]["DSPB"] = 1
        result = run(scores)
        self.assertEqual(result["screen_status"], "NO_CANDIDATE_PASSED")

    def test_unverified_evidence_cannot_promote(self):
        self.assertEqual(run(fixture(), coverage=False)["continuous_finalists"], [])
        self.assertEqual(run(fixture(), correct=False)["continuous_finalists"], [])

    def test_zero_denominator_is_hold(self):
        scores = fixture()
        for motion in ("LOW", "MID", "HIGH"):
            change(scores, "CAV", motion, 0.0)
        self.assertEqual(run(scores)["screen_status"], "NO_CANDIDATE_PASSED")

    def test_tie_does_not_use_candidate_name_to_select(self):
        scores = fixture()
        for name in ("DSPB", "SO3_PLL"):
            for motion in ("LOW", "MID", "HIGH"):
                change(scores, name, motion, 8.0)
        result = run(scores)
        self.assertIsNone(result["screen_leader"])
        self.assertEqual(result["screen_status"], "HOLD_RANKING_TIE")
        self.assertEqual(result["continuous_finalists"], [])

    def test_inconsistent_or_nonfinite_data_rejected(self):
        scores = fixture()
        scores["aggregate"]["query_count"] += 1
        with self.assertRaises(ReplayError):
            run(scores)
        scores = fixture()
        change(scores, "RG3", "HIGH", float("nan"))
        with self.assertRaises(ReplayError):
            run(scores)


if __name__ == "__main__":
    unittest.main()
