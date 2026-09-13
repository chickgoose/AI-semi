from __future__ import annotations

from dataclasses import dataclass, FrozenInstanceError
import math
from types import MappingProxyType
from typing import Tuple
import unittest

from benchmarks.redred_mc_wtb_pose_recovery import (
    PoseSample,
    RecoveryMode,
    recover_causal_cav,
)
from benchmarks.redred_mc_wtb_predictor_stage3.dspb import (
    DSPBConfig,
    DSPBModel,
    EventRecord,
    SuppliedPose,
)
from benchmarks.redred_mc_wtb_predictor_stage3.rg3 import (
    RG3_POLICY,
    recover_rg3_cav,
)
from benchmarks.redred_mc_wtb_predictor_stage3.so3_pll import (
    SO3PLLConfig,
    SO3PLLModel,
)


IDENTITY = (0.0, 0.0, 0.0, 1.0)
CYCLE_NS = 100_000

# These gates and analytic samples are fixed before any outcome is evaluated.
STABILITY_GATES = MappingProxyType({
    "unit_norm_tolerance": 1.0e-9,
    "maximum_pll_acquisition_commits": 10,
    "maximum_pll_relock_commits": 10,
    "dropout_duration_ns": 28_000_000,
})


@dataclass(frozen=True)
class PoseSpec:
    pose_id: int
    timestamp_ns: int
    commit_cycle: int
    degrees: float


@dataclass(frozen=True)
class EventSpec:
    event_id: int
    timestamp_ns: int
    decision_cycle: int
    label: str


@dataclass(frozen=True)
class Scenario:
    name: str
    poses: Tuple[PoseSpec, ...]
    events: Tuple[EventSpec, ...]


def _pose_series(timestamps_ms, angles_degrees):
    return tuple(
        PoseSpec(index, timestamp_ms * 1_000_000, timestamp_ms * 10 + 1, angle)
        for index, (timestamp_ms, angle) in enumerate(
            zip(timestamps_ms, angles_degrees)
        )
    )


def _events_after_poses(poses, first_event_id=0):
    return tuple(
        EventSpec(
            first_event_id + index,
            pose.timestamp_ns + 500_000,
            pose.commit_cycle + 5,
            "after_pose_%d" % pose.pose_id,
        )
        for index, pose in enumerate(poses)
    )


_STOP_POSES = _pose_series(
    tuple(range(21)),
    tuple(0.2 * index if index <= 5 else 1.0 for index in range(21)),
)
STOP_SCENARIO = Scenario("stop", _STOP_POSES, _events_after_poses(_STOP_POSES))

_REVERSAL_ANGLES = tuple(
    0.2 * index if index <= 5 else 1.0 - 0.2 * (index - 5)
    for index in range(21)
)
_REVERSAL_POSES = _pose_series(tuple(range(21)), _REVERSAL_ANGLES)
REVERSAL_SCENARIO = Scenario(
    "reversal", _REVERSAL_POSES, _events_after_poses(_REVERSAL_POSES, 100)
)

_DROPOUT_TIMESTAMPS_MS = (0, 1, 2) + tuple(range(30, 41))
_DROPOUT_ANGLES = (0.0, 0.1, 0.2) + tuple(
    3.0 + 0.1 * (timestamp_ms - 30)
    for timestamp_ms in range(30, 41)
)
_DROPOUT_POSES = _pose_series(_DROPOUT_TIMESTAMPS_MS, _DROPOUT_ANGLES)
_DROPOUT_EVENT_SCHEDULE = tuple(sorted(
    _events_after_poses(_DROPOUT_POSES, 200)
    + (
        EventSpec(900, 25_000_000, 251, "inside_dropout"),
        EventSpec(901, 30_000_000, 301, "dropout_pose_same_edge"),
        EventSpec(902, 30_100_000, 302, "dropout_pose_next_edge"),
    ),
    key=lambda item: (item.decision_cycle, item.event_id),
))
_DROPOUT_EVENTS = tuple(
    EventSpec(200 + index, item.timestamp_ns, item.decision_cycle, item.label)
    for index, item in enumerate(_DROPOUT_EVENT_SCHEDULE)
)
DROPOUT_SCENARIO = Scenario(
    "dropout_28ms", _DROPOUT_POSES, _DROPOUT_EVENTS
)

FROZEN_SCENARIOS = (STOP_SCENARIO, REVERSAL_SCENARIO, DROPOUT_SCENARIO)


def z_rotation(degrees):
    half = math.radians(degrees) / 2.0
    return (0.0, 0.0, math.sin(half), math.cos(half))


def assert_quaternion_equivalent(test, observed, expected, places=11):
    if expected is None:
        test.assertIsNone(observed)
        return
    test.assertIsNotNone(observed)
    dot = math.fsum(left * right for left, right in zip(observed, expected))
    test.assertAlmostEqual(abs(dot), 1.0, places=places)


def assert_finite_unit(test, value):
    if value is None:
        return
    test.assertTrue(all(math.isfinite(component) for component in value))
    norm = math.sqrt(math.fsum(component * component for component in value))
    test.assertLessEqual(
        abs(norm - 1.0), STABILITY_GATES["unit_norm_tolerance"]
    )


@dataclass(frozen=True)
class Replay:
    baseline: tuple
    rg3: tuple
    dspb: tuple
    pll: tuple
    dspb_receipts: tuple
    pll_receipts: tuple


def replay(scenario):
    samples = tuple(
        PoseSample(pose.timestamp_ns, pose.commit_cycle, z_rotation(pose.degrees))
        for pose in scenario.poses
    )
    dspb = DSPBModel()
    pll = SO3PLLModel()
    pose_cursor = 0
    baseline_decisions = []
    rg3_decisions = []
    dspb_decisions = []
    pll_decisions = []
    dspb_receipts = []
    pll_receipts = []

    def commit(pose):
        quaternion = z_rotation(pose.degrees)
        dspb_receipts.append(dspb.commit_pose(SuppliedPose(
            pose.pose_id,
            pose.timestamp_ns,
            pose.commit_cycle,
            quaternion,
        )))
        pll_receipts.append(pll.commit_pose(
            pose.pose_id,
            pose.timestamp_ns,
            pose.commit_cycle,
            quaternion,
        ))

    for event in scenario.events:
        while (
            pose_cursor < len(scenario.poses)
            and scenario.poses[pose_cursor].commit_cycle < event.decision_cycle
        ):
            commit(scenario.poses[pose_cursor])
            pose_cursor += 1
        baseline_decisions.append(
            recover_causal_cav(samples, event.timestamp_ns, event.decision_cycle)
        )
        rg3_decisions.append(
            recover_rg3_cav(samples, event.timestamp_ns, event.decision_cycle)
        )
        dspb_decisions.append(dspb.predict_event(EventRecord(
            event.event_id,
            event.timestamp_ns,
            event.decision_cycle - 1,
            event.decision_cycle,
        )))
        pll_decisions.append(pll.predict(event.timestamp_ns, event.decision_cycle))

    while pose_cursor < len(scenario.poses):
        commit(scenario.poses[pose_cursor])
        pose_cursor += 1
    return Replay(
        tuple(baseline_decisions),
        tuple(rg3_decisions),
        tuple(dspb_decisions),
        tuple(pll_decisions),
        tuple(dspb_receipts),
        tuple(pll_receipts),
    )


def event_by_label(scenario, label):
    for index, event in enumerate(scenario.events):
        if event.label == label:
            return index, event
    raise AssertionError("missing frozen event label %s" % label)


class FrozenProtocolTests(unittest.TestCase):
    def test_scenarios_and_gates_are_immutable_and_defaults_are_untuned(self):
        self.assertEqual(
            tuple(scenario.name for scenario in FROZEN_SCENARIOS),
            ("stop", "reversal", "dropout_28ms"),
        )
        self.assertEqual(
            STABILITY_GATES["dropout_duration_ns"],
            DROPOUT_SCENARIO.poses[3].timestamp_ns
            - DROPOUT_SCENARIO.poses[2].timestamp_ns,
        )
        with self.assertRaises(FrozenInstanceError):
            STOP_SCENARIO.poses[0].degrees = 99.0
        with self.assertRaises(TypeError):
            STABILITY_GATES["maximum_pll_relock_commits"] = 99
        self.assertIn("body_transport3", RG3_POLICY.candidate_id)
        self.assertEqual(DSPBModel().config, DSPBConfig())
        self.assertEqual(SO3PLLModel().config, SO3PLLConfig())


class CommonStabilityTests(unittest.TestCase):
    def test_all_scenarios_are_causal_finite_and_conserve_every_event(self):
        for scenario in FROZEN_SCENARIOS:
            observed = replay(scenario)
            expected_count = len(scenario.events)
            self.assertEqual(len(observed.baseline), expected_count)
            self.assertEqual(len(observed.rg3), expected_count)
            self.assertEqual(len(observed.dspb), expected_count)
            self.assertEqual(len(observed.pll), expected_count)
            pose_by_id = {pose.pose_id: pose for pose in scenario.poses}

            for index, event in enumerate(scenario.events):
                baseline = observed.baseline[index]
                rg3 = observed.rg3[index]
                dspb = observed.dspb[index]
                pll = observed.pll[index]
                for quaternion in (
                    baseline.quaternion_xyzw,
                    rg3.quaternion_xyzw,
                    dspb.output_quaternion_xyzw,
                    pll.quaternion_xyzw,
                ):
                    assert_finite_unit(self, quaternion)

                for timestamp in baseline.used_measurement_timestamps_ns:
                    self.assertLessEqual(timestamp, event.timestamp_ns)
                for cycle in baseline.used_commit_cycles:
                    self.assertLess(cycle, event.decision_cycle)
                for timestamp in rg3.used_measurement_timestamps_ns:
                    self.assertLessEqual(timestamp, event.timestamp_ns)
                for cycle in rg3.used_commit_cycles:
                    self.assertLess(cycle, event.decision_cycle)
                for timestamp in dspb.used_pose_timestamps_ns:
                    self.assertLessEqual(timestamp, event.timestamp_ns)
                for cycle in dspb.used_pose_commit_cycles:
                    self.assertLess(cycle, event.decision_cycle)
                if pll.candidate_used:
                    anchor = pose_by_id[pll.anchor_pose_id]
                    self.assertLessEqual(anchor.timestamp_ns, event.timestamp_ns)
                    self.assertLess(anchor.commit_cycle, event.decision_cycle)

                if not rg3.candidate_used:
                    assert_quaternion_equivalent(
                        self, rg3.quaternion_xyzw, baseline.quaternion_xyzw
                    )
                if not dspb.candidate_used:
                    assert_quaternion_equivalent(
                        self, dspb.output_quaternion_xyzw, baseline.quaternion_xyzw
                    )
                if not pll.candidate_used:
                    self.assertEqual(pll.fallback_decision, baseline)
                    assert_quaternion_equivalent(
                        self, pll.quaternion_xyzw, baseline.quaternion_xyzw
                    )

    def test_stop_and_reversal_prefixes_cannot_see_future_poses(self):
        for scenario in (STOP_SCENARIO, REVERSAL_SCENARIO):
            full = replay(scenario)
            transition = 5
            prefix_event = scenario.events[transition]
            prefix_poses = tuple(
                pose for pose in scenario.poses
                if pose.commit_cycle < prefix_event.decision_cycle
            )
            prefix = Scenario(
                scenario.name + "_prefix",
                prefix_poses,
                scenario.events[:transition + 1],
            )
            truncated = replay(prefix)
            with self.subTest(scenario=scenario.name):
                self.assertEqual(full.baseline[:transition + 1], truncated.baseline)
                self.assertEqual(full.rg3[:transition + 1], truncated.rg3)
                self.assertEqual(full.dspb[:transition + 1], truncated.dspb)
                self.assertEqual(full.pll[:transition + 1], truncated.pll)

    def test_dropout_and_same_edge_use_exact_sensor_fixed_fallback(self):
        observed = replay(DROPOUT_SCENARIO)
        for label in ("inside_dropout", "dropout_pose_same_edge"):
            index, event = event_by_label(DROPOUT_SCENARIO, label)
            baseline = observed.baseline[index]
            with self.subTest(label=label):
                self.assertIs(baseline.mode, RecoveryMode.BYPASS)
                self.assertIsNone(baseline.quaternion_xyzw)
                for decision in (
                    observed.rg3[index],
                    observed.dspb[index],
                    observed.pll[index],
                ):
                    candidate_used = decision.candidate_used
                    quaternion = getattr(
                        decision,
                        "output_quaternion_xyzw",
                        getattr(decision, "quaternion_xyzw", None),
                    )
                    self.assertFalse(candidate_used)
                    self.assertIsNone(quaternion)
                self.assertNotIn(301, baseline.used_commit_cycles)
                self.assertLess(event.timestamp_ns, 30_100_000)

        next_index, _ = event_by_label(
            DROPOUT_SCENARIO, "dropout_pose_next_edge"
        )
        next_baseline = observed.baseline[next_index]
        self.assertIs(next_baseline.mode, RecoveryMode.CAV)
        self.assertIn(301, next_baseline.used_commit_cycles)


class PLLLockRecoveryTests(unittest.TestCase):
    def assert_lock_bound(self, scenario):
        receipts = replay(scenario).pll_receipts
        first_lock = next(
            (index + 1 for index, receipt in enumerate(receipts) if receipt.locked_after),
            None,
        )
        self.assertIsNotNone(first_lock)
        self.assertLessEqual(
            first_lock, STABILITY_GATES["maximum_pll_acquisition_commits"]
        )

        for fault_index, fault in enumerate(receipts):
            if fault.update_kind != "unlock_reset":
                continue
            accepted_after = 0
            recovered_after = None
            for receipt in receipts[fault_index + 1:]:
                if not receipt.accepted:
                    continue
                accepted_after += 1
                if receipt.locked_after:
                    recovered_after = accepted_after
                    break
            self.assertIsNotNone(
                recovered_after,
                "%s never relocked after %s" % (scenario.name, fault.fault_reason),
            )
            self.assertLessEqual(
                recovered_after,
                STABILITY_GATES["maximum_pll_relock_commits"],
            )

    def test_initial_lock_and_observed_fault_relocks_meet_frozen_bound(self):
        for scenario in FROZEN_SCENARIOS:
            with self.subTest(scenario=scenario.name):
                self.assert_lock_bound(scenario)

    def test_dropout_pose_gap_unlocks_falls_back_and_relocks(self):
        observed = replay(DROPOUT_SCENARIO)
        gap_index = next(
            index for index, receipt in enumerate(observed.pll_receipts)
            if receipt.fault_reason == "pose_gap"
        )
        gap = observed.pll_receipts[gap_index]
        self.assertEqual(gap.update_kind, "unlock_reset")
        self.assertFalse(gap.locked_after)

        next_index, _ = event_by_label(
            DROPOUT_SCENARIO, "dropout_pose_next_edge"
        )
        decision = observed.pll[next_index]
        self.assertFalse(decision.candidate_used)
        self.assertEqual(decision.fallback_decision, observed.baseline[next_index])

        subsequent = [
            receipt for receipt in observed.pll_receipts[gap_index + 1:]
            if receipt.accepted
        ]
        relock_count = next(
            index + 1 for index, receipt in enumerate(subsequent)
            if receipt.locked_after
        )
        self.assertEqual(relock_count, 2)
        self.assertLessEqual(
            relock_count, STABILITY_GATES["maximum_pll_relock_commits"]
        )


if __name__ == "__main__":
    unittest.main()

