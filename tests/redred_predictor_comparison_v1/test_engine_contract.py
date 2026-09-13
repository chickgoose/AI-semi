from __future__ import annotations

import math
import unittest
from unittest import mock

from benchmarks.redred_mc_wtb_pose_recovery import PoseSample, recover_causal_cav
from benchmarks.redred_mc_wtb_predictor_stage3.dspb import (
    DSPBError,
    DSPBModel,
    EventRecord,
    SuppliedPose,
)
from benchmarks.redred_mc_wtb_predictor_stage3.rg3 import recover_rg3_cav
from benchmarks.redred_mc_wtb_predictor_stage3.so3_pll import SO3PLLModel
from benchmarks.redred_predictor_comparison_v1.engine import (
    METHODS,
    ReplayError,
    Window,
    WindowEngine,
)


QUERY_START_NS = 100_000_000
QUERY_END_NS = 110_000_000
RAY = (1.0, 0.0, 0.0)


def z_rotation(degrees: float):
    half = math.radians(degrees) / 2.0
    return (0.0, 0.0, math.sin(half), math.cos(half))


def pose(timestamp_ns: int, commit_cycle: int, degrees: float, pose_id: int):
    return {
        "timestamp_ns": timestamp_ns,
        "commit_cycle": commit_cycle,
        "q_xyzw": z_rotation(degrees),
        "pose_id": pose_id,
    }


def event(window_id: str, event_id: int, timestamp_ns: int, decision_cycle: int):
    return {
        "window_id": window_id,
        "event_id": event_id,
        "timestamp_ns": timestamp_ns,
        "decision_cycle": decision_cycle,
        "ray_xyz": RAY,
    }


def window(window_id: str, events, poses=()):
    return Window(
        window_id,
        QUERY_START_NS,
        QUERY_END_NS,
        iter(events),
        iter(poses),
    )


def rows(value):
    engine = WindowEngine(value)
    return tuple(engine.rows()), engine.summary()


def method_geometry(row):
    """Discard candidate diagnostics while retaining the geometry decision."""

    return {
        name: {
            key: row["methods"][name][key]
            for key in ("q_xyzw", "world_ray", "route", "candidate_used")
        }
        for name in METHODS
    }


def assert_quaternion_equivalent(test, observed, expected, places=12):
    if expected is None:
        test.assertIsNone(observed)
        return
    test.assertIsNotNone(observed)
    dot = math.fsum(left * right for left, right in zip(observed, expected))
    test.assertAlmostEqual(abs(dot), 1.0, places=places)


class CausalityTests(unittest.TestCase):
    def test_same_edge_pose_is_old_state_for_every_method(self):
        window_id = "same-edge"
        query = event(window_id, 10, QUERY_START_NS, 100)
        old = (
            pose(80_000_000, 80, 0.0, 0),
            pose(90_000_000, 90, 10.0, 1),
        )
        same_edge = pose(QUERY_START_NS, 100, 80.0, 2)

        without, _ = rows(window(window_id, (query,), old))
        with_pose, _ = rows(window(window_id, (query,), old + (same_edge,)))

        self.assertEqual(method_geometry(with_pose[0]), method_geometry(without[0]))
        for name in METHODS:
            self.assertNotIn(
                100,
                with_pose[0]["methods"][name].get("used_commit_cycles", ()),
                name,
            )

    def test_same_edge_pose_becomes_visible_only_on_a_later_edge(self):
        window_id = "edge-promotion"
        events = (
            event(window_id, 10, QUERY_START_NS, 100),
            event(window_id, 11, QUERY_START_NS + 1, 101),
        )
        poses = (
            pose(80_000_000, 80, 0.0, 0),
            pose(90_000_000, 90, 10.0, 1),
            pose(QUERY_START_NS, 100, 80.0, 2),
        )

        observed, _ = rows(window(window_id, events, poses))

        self.assertNotIn(100, observed[0]["methods"]["CAV"]["used_commit_cycles"])
        self.assertIn(100, observed[1]["methods"]["CAV"]["used_commit_cycles"])

    def test_future_measurement_cannot_enter_an_earlier_decision(self):
        window_id = "future-measurement"
        query = event(window_id, 10, QUERY_START_NS, 100)
        old = (
            pose(80_000_000, 80, 0.0, 0),
            pose(90_000_000, 90, 10.0, 1),
        )
        future_same_edge = pose(QUERY_START_NS + 1, 100, 80.0, 2)

        without, _ = rows(window(window_id, (query,), old))
        with_future, _ = rows(
            window(window_id, (query,), old + (future_same_edge,))
        )

        self.assertEqual(method_geometry(with_future[0]), method_geometry(without[0]))

    def test_future_measurement_committed_before_event_aborts_assay(self):
        window_id = "unsupported-two-clock"
        query = event(window_id, 10, QUERY_START_NS, 100)
        future = (pose(QUERY_START_NS + 1, 99, 80.0, 0),)

        with self.assertRaisesRegex(ReplayError, "future measurement"):
            rows(window(window_id, (query,), future))


class FallbackAndQuerySetTests(unittest.TestCase):
    def test_candidates_preserve_zoh_and_sensor_fixed_fallback(self):
        window_id = "fallback"
        events = (
            event(window_id, 10, QUERY_START_NS, 100),
            event(window_id, 11, QUERY_START_NS + 1_500_001, 101),
        )
        poses = (pose(QUERY_START_NS - 500_000, 90, 12.0, 0),)

        observed, _ = rows(window(window_id, events, poses))

        self.assertEqual(observed[0]["methods"]["CAV"]["route"], "zoh_fallback")
        self.assertEqual(
            observed[1]["methods"]["CAV"]["route"], "sensor_fixed_bypass"
        )
        self.assertIsNone(observed[1]["methods"]["CAV"]["q_xyzw"])
        self.assertEqual(observed[1]["methods"]["CAV"]["world_ray"], RAY)
        for row in observed:
            baseline = row["methods"]["CAV"]
            for name in METHODS[2:]:
                candidate = row["methods"][name]
                self.assertFalse(candidate["candidate_attempted"], name)
                self.assertFalse(candidate["candidate_used"], name)
                self.assertEqual(candidate["q_xyzw"], baseline["q_xyzw"], name)
                self.assertEqual(candidate["world_ray"], baseline["world_ray"], name)
                self.assertEqual(candidate["route"], baseline["route"], name)

    def test_all_five_methods_share_exactly_one_half_open_query_set(self):
        window_id = "matched-q"
        events = (
            event(window_id, 1, QUERY_START_NS - 1, 90),
            event(window_id, 2, QUERY_START_NS, 100),
            event(window_id, 3, QUERY_END_NS - 1, 101),
        )

        observed, summary = rows(window(window_id, events))

        self.assertEqual([row["event_id"] for row in observed], [2, 3])
        self.assertEqual(summary["event_count"], 3)
        self.assertEqual(summary["warmup_event_count"], 1)
        self.assertEqual(summary["query_count"], 2)
        for row in observed:
            self.assertEqual(tuple(row["methods"]), METHODS)
            self.assertEqual(len(row["methods"]), 5)

    def test_candidate_failure_stays_on_q_as_cav_fallback(self):
        window_id = "candidate-failure"
        poses = (
            pose(QUERY_START_NS - 2_000_000, 80, 0.0, 0),
            pose(QUERY_START_NS - 1_000_000, 90, 1.0, 1),
        )
        events = (event(window_id, 10, QUERY_START_NS, 100),)

        with mock.patch(
            "benchmarks.redred_predictor_comparison_v1.engine."
            "DSPBModel.commit_pose",
            side_effect=DSPBError("injected candidate-local fault"),
        ):
            observed, summary = rows(window(window_id, events, poses))

        self.assertEqual(summary["query_count"], 1)
        self.assertEqual(len(observed), 1)
        baseline = observed[0]["methods"]["CAV"]
        failed = observed[0]["methods"]["DSPB"]
        self.assertFalse(failed["candidate_used"])
        self.assertEqual(failed["q_xyzw"], baseline["q_xyzw"])
        self.assertEqual(failed["world_ray"], baseline["world_ray"])
        self.assertRegex(failed["reason"], "native_commit_error")
        self.assertRegex(
            summary["candidate_errors"]["DSPB"], "native_commit_error"
        )


class ResetTests(unittest.TestCase):
    def test_new_window_has_no_previous_window_pose_or_candidate_state(self):
        first_id = "stateful-first"
        first_poses = tuple(
            pose(60_000_000 + index * 10_000_000, 10 + index * 10,
                 float(index * 10), index)
            for index in range(5)
        )
        first_events = (event(first_id, 10, QUERY_START_NS, 100),)
        first, _ = rows(window(first_id, first_events, first_poses))
        self.assertEqual(len(first), 1)

        second_id = "empty-second"
        second_events = (event(second_id, 10, QUERY_START_NS, 100),)
        second, summary = rows(window(second_id, second_events))

        self.assertEqual(summary["pose_count"], 0)
        self.assertEqual(summary["candidate_errors"], {})
        for name in METHODS[1:]:
            self.assertIsNone(second[0]["methods"][name]["q_xyzw"], name)
            self.assertFalse(second[0]["methods"][name]["candidate_used"], name)
        for name in METHODS[2:]:
            self.assertFalse(
                second[0]["methods"][name]["candidate_attempted"], name
            )


class NativeDifferentialTests(unittest.TestCase):
    def test_runner_matches_independent_native_core_replay(self):
        fixtures = (
            ("accelerating", (0.0, 10.0, 25.0, 45.0, 70.0), 5_000_000),
            ("constant", (0.0, 1.0, 2.0), 1_000_000),
        )
        candidate_used = dict.fromkeys(METHODS[2:], False)
        for window_id, angles, spacing_ns in fixtures:
            native_poses = tuple(
                pose(
                    QUERY_START_NS - spacing_ns * (len(angles) - 1 - index),
                    10 + index * 10,
                    degrees,
                    index,
                )
                for index, degrees in enumerate(angles)
            )
            query = event(window_id, 10, QUERY_START_NS, 100)
            observed, _ = rows(window(window_id, (query,), native_poses))
            methods = observed[0]["methods"]

            samples = tuple(
                PoseSample(item["timestamp_ns"], item["commit_cycle"], item["q_xyzw"])
                for item in native_poses
            )
            baseline = recover_causal_cav(samples, QUERY_START_NS, 100)
            rg3 = recover_rg3_cav(samples, QUERY_START_NS, 100)
            dspb = DSPBModel()
            pll = SO3PLLModel()
            for item in native_poses:
                dspb.commit_pose(
                    SuppliedPose(
                        item["pose_id"],
                        item["timestamp_ns"],
                        item["commit_cycle"],
                        item["q_xyzw"],
                    )
                )
                pll.commit_pose(
                    item["pose_id"],
                    item["timestamp_ns"],
                    item["commit_cycle"],
                    item["q_xyzw"],
                )
            dspb_decision = dspb.predict_event(
                EventRecord(10, QUERY_START_NS, 99, 100)
            )
            pll_decision = pll.predict(QUERY_START_NS, 100)

            expected = {
                "CAV": (baseline.quaternion_xyzw, False),
                "RG3": (rg3.quaternion_xyzw, rg3.candidate_used),
                "DSPB": (
                    dspb_decision.output_quaternion_xyzw,
                    dspb_decision.candidate_used,
                ),
                "SO3_PLL": (pll_decision.quaternion_xyzw, pll_decision.candidate_used),
            }
            for name, (quaternion, used) in expected.items():
                with self.subTest(window_id=window_id, method=name):
                    assert_quaternion_equivalent(
                        self, methods[name]["q_xyzw"], quaternion
                    )
                    self.assertEqual(methods[name]["candidate_used"], used)
                    if name in candidate_used:
                        candidate_used[name] |= used

        self.assertEqual(candidate_used, dict.fromkeys(METHODS[2:], True))


if __name__ == "__main__":
    unittest.main()
