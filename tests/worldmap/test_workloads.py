import math
import unittest

from worldmap.workloads import (
    DEFAULT_RAY_LIMIT,
    DEFAULT_SEED,
    EXPANDED_RAY_LIMIT,
    HELD_OUT_SEED,
    WorkloadError,
    geometry_cases,
    geometry_cases_expanded,
    geometry_suite_sha256,
)


DEV_SHA256 = "37840f3d58a1dcb34534b69056aa8b9f2c133779bcb08046db29cf518500eba5"
HELD_OUT_SHA256 = "2ceb349d0764a93ada2a9ceb29550e5af40004f8d9ac110bc81a7c6b33dbf52a"
EXPANDED_DEV_SHA256 = "c1b5bd5e941ca9d618adc6bfaa15c8df6c575e7aae0f175fc1925a1e7d89943a"


class GeometryWorkloadsTest(unittest.TestCase):
    def test_frozen_dev_and_held_out_fingerprints(self):
        self.assertEqual(geometry_suite_sha256(geometry_cases(DEFAULT_SEED)), DEV_SHA256)
        self.assertEqual(
            geometry_suite_sha256(geometry_cases(HELD_OUT_SEED)), HELD_OUT_SHA256
        )
        self.assertNotEqual(DEV_SHA256, HELD_OUT_SHA256)

    def test_exact_schema_families_and_default_bound(self):
        cases = geometry_cases()
        self.assertEqual(len(cases), 8)
        self.assertEqual(len({case["name"] for case in cases}), len(cases))
        self.assertLessEqual(sum(len(case["rays"]) for case in cases), DEFAULT_RAY_LIMIT)
        self.assertEqual(
            {case["family"] for case in cases},
            {
                "axes_poles", "dense_sphere", "adversarial_boundaries",
                "calibrated_camera", "angular_motion_low", "angular_motion_mid",
                "angular_motion_high", "angular_motion_reversal",
            },
        )
        for case in cases:
            self.assertEqual(set(case), {"name", "rays", "family", "metadata"})
            self.assertTrue(case["metadata"]["candidate_outcome_blind"])

    def test_every_default_ray_is_finite_unit_direction(self):
        for case in geometry_cases():
            for ray in case["rays"]:
                self.assertEqual(len(ray), 3)
                self.assertTrue(all(math.isfinite(value) for value in ray))
                self.assertAlmostEqual(math.sqrt(math.fsum(v * v for v in ray)), 1.0, 14)

    def test_signed_axes_are_exact_and_camera_suite_is_all_axis(self):
        by_name = {case["name"]: case for case in geometry_cases()}
        self.assertEqual(
            set(by_name["signed_axes"]["rays"]),
            {
                (1.0, 0.0, 0.0), (-1.0, 0.0, 0.0),
                (0.0, 1.0, 0.0), (0.0, -1.0, 0.0),
                (0.0, 0.0, 1.0), (0.0, 0.0, -1.0),
            },
        )
        schedule = by_name["calibrated_camera_all_axis"]["metadata"][
            "pose_schedule_yaw_pitch_roll_degrees"
        ]
        self.assertTrue(any(row[0] and row[1] and row[2] for row in schedule))
        for axis in range(3):
            self.assertTrue(any(row[axis] > 0 for row in schedule))
            self.assertTrue(any(row[axis] < 0 for row in schedule))

    def test_reversal_revisits_identity_and_prior_pose(self):
        reversal = next(
            case for case in geometry_cases()
            if case["family"] == "angular_motion_reversal"
        )
        schedule = reversal["metadata"]["pose_schedule_yaw_pitch_roll_degrees"]
        self.assertEqual(schedule[0], schedule[4])
        self.assertEqual(schedule[1], schedule[3])

    def test_expanded_cohort_is_separate_bounded_and_frozen(self):
        expanded = geometry_cases_expanded()
        total = sum(len(case["rays"]) for case in expanded)
        self.assertGreater(total, DEFAULT_RAY_LIMIT)
        self.assertLessEqual(total, EXPANDED_RAY_LIMIT)
        self.assertEqual(geometry_suite_sha256(expanded), EXPANDED_DEV_SHA256)

    def test_bad_seed_and_mutated_schema_fail_closed(self):
        with self.assertRaises(WorkloadError):
            geometry_cases(True)
        cases = geometry_cases()
        cases[0]["unexpected"] = 1
        with self.assertRaisesRegex(WorkloadError, "field set"):
            geometry_suite_sha256(cases)


if __name__ == "__main__":
    unittest.main()
