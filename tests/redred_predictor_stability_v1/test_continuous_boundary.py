from __future__ import annotations

import unittest

from benchmarks.redred_predictor_comparison_v1.continuous import (
    ContinuousReplay,
    ContinuousReplayError,
)
from tests.redred_predictor_stability_v1.test_stability import (
    DROPOUT_SCENARIO,
    FROZEN_SCENARIOS,
    assert_finite_unit,
    assert_quaternion_equivalent,
    replay as native_replay,
    z_rotation,
)


FINALISTS = ("DSPB", "SO3_PLL")
RAY = (1.0, 0.0, 0.0)


def continuous_replay(scenario):
    events = tuple({
        "window_id": scenario.name,
        "event_id": event.event_id,
        "timestamp_ns": event.timestamp_ns,
        "decision_cycle": event.decision_cycle,
        "ray_xyz": RAY,
    } for event in scenario.events)
    poses = tuple({
        "window_id": scenario.name,
        "pose_id": pose.pose_id,
        "timestamp_ns": pose.timestamp_ns,
        "commit_cycle": pose.commit_cycle,
        "q_xyzw": z_rotation(pose.degrees),
    } for pose in scenario.poses)
    end_ns = max(
        max(event.timestamp_ns for event in scenario.events),
        max(pose.timestamp_ns for pose in scenario.poses),
    ) + 1
    instance = ContinuousReplay(
        scenario.name,
        iter(events),
        iter(poses),
        finalists=FINALISTS,
        start_ns=0,
        end_ns=end_ns,
        expected_event_count=len(events),
        expected_pose_count=len(poses),
    )
    records = tuple(instance.records())
    predictions = tuple(
        record for record in records if record["kind"] == "prediction"
    )
    return instance, records, predictions, instance.summary()


class ContinuousBoundaryTests(unittest.TestCase):
    def test_continuous_outputs_match_independent_unpruned_native_replay(self):
        for scenario in FROZEN_SCENARIOS:
            native = native_replay(scenario)
            _, _, predictions, summary = continuous_replay(scenario)
            self.assertEqual(len(predictions), len(scenario.events))
            self.assertEqual(summary["candidate_errors"], {})

            for index, row in enumerate(predictions):
                with self.subTest(scenario=scenario.name, event=row["event_id"]):
                    expected = {
                        "DSPB": native.dspb[index],
                        "SO3_PLL": native.pll[index],
                    }
                    for name, decision in expected.items():
                        actual = row["methods"][name]
                        quaternion = getattr(
                            decision,
                            "output_quaternion_xyzw",
                            getattr(decision, "quaternion_xyzw", None),
                        )
                        self.assertEqual(
                            actual["candidate_used"], decision.candidate_used, name
                        )
                        assert_quaternion_equivalent(
                            self, actual["q_xyzw"], quaternion
                        )
                        assert_finite_unit(self, actual["q_xyzw"])

    def test_summary_proves_one_reset_complete_counts_and_bounded_retention(self):
        for scenario in FROZEN_SCENARIOS:
            _, records, predictions, summary = continuous_replay(scenario)
            with self.subTest(scenario=scenario.name):
                self.assertEqual(summary["reset_count"], 1)
                self.assertEqual(summary["event_count"], len(scenario.events))
                self.assertEqual(summary["pose_count"], len(scenario.poses))
                self.assertEqual(
                    summary["committed_pose_count"], len(scenario.poses)
                )
                self.assertEqual(len(predictions), len(scenario.events))
                self.assertEqual(
                    sum(record["kind"] == "pose" for record in records),
                    len(scenario.poses),
                )
                self.assertLessEqual(
                    summary["maximum_retained"]["baseline_poses"], 3
                )
                self.assertLessEqual(summary["maximum_retained"]["DSPB_poses"], 3)
                self.assertLessEqual(summary["maximum_retained"]["PLL_poses"], 3)
                self.assertLessEqual(summary["maximum_retained"]["PLL_states"], 2)
                self.assertFalse(summary["source_coverage_attested"])
                self.assertEqual(
                    summary["stability_verdict"],
                    "HOLD_POST_OUTPUT_ACCURACY_AND_POSE_INTERVAL_GATES_REQUIRED",
                )
                for name in FINALISTS:
                    counts = summary["operational_counts"][name]
                    self.assertEqual(
                        counts["candidate_events"] + counts["fallback_events"],
                        len(scenario.events),
                    )

    def test_dropout_same_edge_stays_bypass_in_continuous_replay(self):
        _, _, predictions, _ = continuous_replay(DROPOUT_SCENARIO)
        rows = {row["event_id"]: row for row in predictions}
        labels = {event.label: event.event_id for event in DROPOUT_SCENARIO.events}
        for label in ("inside_dropout", "dropout_pose_same_edge"):
            row = rows[labels[label]]
            self.assertEqual(row["methods"]["CAV"]["route"], "sensor_fixed_bypass")
            for name in FINALISTS:
                self.assertFalse(row["methods"][name]["candidate_used"])
                self.assertIsNone(row["methods"][name]["q_xyzw"])

        next_row = rows[labels["dropout_pose_next_edge"]]
        self.assertEqual(next_row["methods"]["CAV"]["route"], "causal_cav")
        self.assertFalse(next_row["methods"]["SO3_PLL"]["candidate_used"])

    def test_summary_is_unavailable_before_complete_eof(self):
        scenario = DROPOUT_SCENARIO
        instance = ContinuousReplay(
            scenario.name,
            iter(()),
            iter(()),
            finalists=FINALISTS,
            start_ns=0,
            end_ns=1,
            expected_event_count=1,
            expected_pose_count=0,
        )
        with self.assertRaisesRegex(ContinuousReplayError, "before complete EOF"):
            instance.summary()


if __name__ == "__main__":
    unittest.main()

