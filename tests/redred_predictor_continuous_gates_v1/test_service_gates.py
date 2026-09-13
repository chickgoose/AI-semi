from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from benchmarks.redred_predictor_comparison_v1.continuous_evidence import (
    AFTER_FIRST_LOCK,
    BANK_LOCK,
    NATIVE_LOCK,
    NATIVE_USE,
    SERVICE_USE,
    EvidenceError,
    ServiceGates,
    binary_records,
    score_evidence,
    write_evidence,
)
from benchmarks.redred_mc_wtb_predictor_stage3.dspb import E0, E1, E2, E3


NON_E0_EXPERTS = (E1, E2, E3)


def pose(index, *, selected=E0, valid=True, commit_cycle=None):
    commit = index * 10 if commit_cycle is None else commit_cycle
    functions = []
    if selected is not None:
        functions.append({"expert_id": selected, "valid": True})
    return {
        "kind": "pose",
        "pose_id": index,
        "timestamp_ns": index * 1_000,
        "commit_cycle": commit,
        "valid": valid,
        "transitions": {
            "DSPB": {
                "state": {
                    "effective_cycle": commit + 1,
                    "selected_expert_id": selected,
                    "expert_functions": functions,
                }
            }
        },
    }


def event(index, cycle, *, selected=E0, candidate_used=False, geometry=None):
    if geometry is None:
        geometry = selected if selected is not None else E0
    return {
        "kind": "prediction",
        "event_id": index,
        "timestamp_ns": cycle * 100,
        "decision_cycle": cycle,
        "methods": {
            "DSPB": {
                "candidate_used": candidate_used,
                "native_locked": selected is not None,
                "selected_expert_id": selected,
                "geometry_expert_id": geometry,
                "reason": None if candidate_used else "selected_e0_baseline",
            }
        },
    }


def serialized_event(index, cycle, *, selected=E0, candidate_used=False,
                     geometry=None):
    record = event(index, cycle, selected=selected,
                   candidate_used=candidate_used, geometry=geometry)
    ray = (1.0, 0.0, 0.0)
    record["ray_xyz"] = ray
    record["methods"] = {
        "sensor_fixed": {"world_ray": ray},
        "CAV": {"world_ray": ray, "route": "causal_cav"},
        "DSPB": {
            **record["methods"]["DSPB"],
            "world_ray": ray,
            "state_version": index,
        },
    }
    return record


class PrefixReplay:
    finalists = ("DSPB",)
    stream_id = "synthetic-gate-prefix"
    start_ns = 0
    end_ns = 1_000_000
    expected_events = 12
    expected_poses = 13

    def __init__(self):
        self.event_count = 0
        self.last_event = None
        self.summary_called = False

    def records(self):
        yield pose(0)
        first = serialized_event(0, 1)
        self.event_count += 1
        self.last_event = first
        yield first
        yield pose(1)
        for left in range(1, 12):
            item = serialized_event(left, left * 10 + 1)
            self.event_count += 1
            self.last_event = item
            yield item
            yield pose(left + 1)

    def summary(self):
        self.summary_called = True
        raise AssertionError("FAIL_PREFIX must not request an EOF summary")


class ServiceGateBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.event_id = 0

    def add_event(self, gates, cycle, **kwargs):
        record = event(self.event_id, cycle, **kwargs)
        self.event_id += 1
        return gates.event(record)

    def start_first_full_interval(self, gates, selected=E0):
        self.assertIsNone(gates.pose(pose(0, selected=selected)))
        # Make the acquisition interval observed so its exclusion reason is
        # unambiguous rather than also being classified as eventless.
        self.add_event(gates, 1, selected=selected,
                       candidate_used=selected in NON_E0_EXPERTS,
                       geometry=selected)
        excluded = gates.pose(pose(1, selected=selected))
        self.assertTrue(excluded["contains_acquisition_or_reacquisition"])
        self.assertFalse(excluded["eligible_full_post_lock_interval"])

    def close_no_service_intervals(self, gates, first, count):
        completed = []
        for left in range(first, first + count):
            self.add_event(gates, left * 10 + 1)
            completed.append(gates.pose(pose(left + 1)))
        return completed

    def test_e0_is_bank_lock_and_fallback_but_never_non_e0_service(self):
        gates = ServiceGates()
        gates.pose(pose(0, selected=E0))
        flags = self.add_event(gates, 1, selected=E0, candidate_used=False)

        self.assertEqual(flags & (BANK_LOCK | AFTER_FIRST_LOCK | NATIVE_LOCK),
                         BANK_LOCK | AFTER_FIRST_LOCK | NATIVE_LOCK)
        self.assertFalse(flags & NATIVE_USE)
        self.assertFalse(flags & SERVICE_USE)
        summary = gates.summary(False)
        self.assertEqual(summary["acquisitions"], 1)
        self.assertEqual(summary["actual_non_E0_service_events"], 0)
        self.assertEqual(summary["fallback_events_after_first_lock"], 1)
        self.assertEqual(summary["fallback_fraction_observed_domain"], 1.0)
        self.assertFalse(summary["whole_stream_fallback_gate_evaluated"])
        self.assertEqual(summary["status"], "INCOMPLETE")

    def test_effective_cycle_is_half_open_and_same_commit_edge_is_old_interval(self):
        gates = ServiceGates()
        self.start_first_full_interval(gates)

        # Pose 2 has commit cycle 20 and becomes visible at cycle 21.  The
        # cycle-20 event is therefore owned by interval [11, 21).
        self.add_event(gates, 20)
        old = gates.pose(pose(2))
        self.assertEqual(old["start"]["effective_cycle"], 11)
        self.assertEqual(old["end"]["effective_cycle"], 21)
        self.assertEqual(old["event_count"], 1)

        self.add_event(gates, 21, selected=E1, candidate_used=True,
                       geometry=E1)
        new = gates.pose(pose(3))
        self.assertEqual(new["start"]["effective_cycle"], 21)
        self.assertEqual(new["non_E0_service_events"], 1)

    def test_ten_no_service_intervals_are_allowed_and_eleventh_has_12_boundaries(self):
        gates = ServiceGates()
        self.start_first_full_interval(gates)

        first_ten = self.close_no_service_intervals(gates, 1, 10)
        self.assertIsNone(gates.failure)
        self.assertEqual(len(first_ten), 10)
        self.assertEqual(gates.summary(False)[
            "maximum_consecutive_observed_no_service_intervals"], 10)

        self.add_event(gates, 111)
        eleventh = gates.pose(pose(12))
        self.assertEqual(eleventh["event_count"], 1)
        failure = gates.failure
        self.assertEqual(
            failure["criterion"],
            "eleven_consecutive_observed_clean_intervals_without_non_E0_service",
        )
        self.assertFalse(failure["numerical_divergence_inferred"])
        evidence = failure["evidence"]
        self.assertEqual(len(evidence["intervals"]), 11)
        self.assertEqual([item["event_count"] for item in evidence["intervals"]],
                         [1] * 11)
        self.assertEqual([item["non_E0_service_events"]
                          for item in evidence["intervals"]], [0] * 11)
        boundaries = evidence["boundary_poses"]
        self.assertEqual(len(boundaries), 12)
        self.assertEqual([item["pose_id"] for item in boundaries],
                         list(range(1, 13)))
        self.assertEqual([item["effective_cycle"] for item in boundaries],
                         [index * 10 + 1 for index in range(1, 13)])
        summary = gates.summary(False)
        self.assertEqual(summary["status"], "FAIL_PREFIX")
        self.assertFalse(summary["source_eof"])
        self.assertFalse(summary["whole_stream_fallback_gate_evaluated"])

    def test_actual_non_e0_service_resets_the_consecutive_chain(self):
        gates = ServiceGates()
        self.start_first_full_interval(gates)
        self.close_no_service_intervals(gates, 1, 6)

        self.add_event(gates, 71, selected=E1, candidate_used=True,
                       geometry=E1)
        serviced = gates.pose(pose(8))
        self.assertEqual(serviced["non_E0_service_events"], 1)
        self.close_no_service_intervals(gates, 8, 10)

        summary = gates.summary(False)
        self.assertIsNone(gates.failure)
        self.assertEqual(summary["serviced_intervals"], 1)
        self.assertEqual(summary[
            "maximum_consecutive_observed_no_service_intervals"], 10)

    def test_eventless_and_invalid_intervals_each_break_the_chain(self):
        gates = ServiceGates()
        self.start_first_full_interval(gates)
        self.close_no_service_intervals(gates, 1, 6)

        # [71, 81) is eventless.
        eventless = gates.pose(pose(8))
        self.assertEqual(eventless["event_count"], 0)
        self.close_no_service_intervals(gates, 8, 6)

        # The invalid pose at cycle 145 lies inside [141, 151), so that full
        # valid-to-valid interval is not clean and breaks the chain.
        self.add_event(gates, 141)
        gates.pose(pose(100, valid=False, selected=None, commit_cycle=145))
        invalid = gates.pose(pose(15))
        self.assertTrue(invalid["invalid_pose_seen"])
        self.close_no_service_intervals(gates, 15, 6)

        summary = gates.summary(False)
        self.assertIsNone(gates.failure)
        self.assertEqual(summary["eventless_intervals"], 1)
        self.assertEqual(summary["invalid_intervals"], 1)
        self.assertEqual(summary[
            "maximum_consecutive_observed_no_service_intervals"], 6)

    def test_invalid_pose_unlock_requires_reacquisition_and_excludes_its_interval(self):
        gates = ServiceGates()
        self.start_first_full_interval(gates)

        gates.pose(pose(100, valid=False, selected=None, commit_cycle=15))
        unlocked_flags = self.add_event(
            gates, 16, selected=None, candidate_used=False, geometry=E0
        )
        self.assertFalse(unlocked_flags & BANK_LOCK)
        self.assertTrue(unlocked_flags & AFTER_FIRST_LOCK)
        invalid = gates.pose(pose(2, selected=E0))
        self.assertTrue(invalid["invalid_pose_seen"])

        # The invalid commit publishes selected=None at cycle 16.  Pose 2's
        # selected E0 epoch is therefore a reacquisition at cycle 21.
        self.assertEqual(gates.summary(False)["acquisitions"], 2)
        self.add_event(gates, 21)
        reacquired = gates.pose(pose(3, selected=E0))
        self.assertTrue(reacquired["contains_acquisition_or_reacquisition"])
        self.assertFalse(reacquired["eligible_full_post_lock_interval"])

    def test_lock_on_tenth_subsequent_valid_commit_passes_but_no_lock_fails(self):
        passes = ServiceGates()
        passes.pose(pose(0, selected=None))
        for index in range(1, 10):
            passes.pose(pose(index, selected=None))
        self.assertIsNone(passes.failure)
        passes.pose(pose(10, selected=E0))
        self.assertIsNone(passes.failure)
        self.assertEqual(passes.summary(False)[
            "maximum_acquisition_wait_subsequent_valid_commits"], 10)

        fails = ServiceGates()
        for index in range(11):
            fails.pose(pose(index, selected=None))
        self.assertEqual(
            fails.failure["criterion"],
            "acquisition_reacquisition_exceeds_ten_subsequent_valid_commits",
        )
        self.assertEqual(
            fails.failure["evidence"]["subsequent_valid_commits_without_lock"],
            10,
        )
        self.assertEqual(fails.summary(False)["status"], "FAIL_PREFIX")

    def test_writer_seals_only_fail_prefix_and_keeps_truth_closed(self):
        replay = PrefixReplay()
        coverage_called = False
        truth_called = False

        def coverage():
            nonlocal coverage_called
            coverage_called = True
            raise AssertionError("prefix must not claim source EOF coverage")

        with TemporaryDirectory() as temporary:
            output = Path(temporary) / "evidence"
            receipt = write_evidence(
                replay, output, coverage=coverage, early_stop=True
            )
            self.assertEqual(receipt["status"], "FAIL_PREFIX")
            self.assertEqual(receipt["stability_status"], "FAIL_PREFIX")
            self.assertFalse(receipt["source_eof"])
            self.assertFalse(receipt["full_stream_score_available"])
            self.assertFalse(receipt["winner_selected"])
            self.assertIsNone(receipt["producer_summary"])
            self.assertIsNone(receipt["source_coverage"])
            self.assertEqual(receipt["event_count"], 12)
            self.assertEqual(receipt["pose_count"], 13)
            self.assertEqual(len(tuple(binary_records(output / "predictions.bin"))), 12)
            self.assertEqual(
                len(receipt["operational_gates"]["counterexample"]
                    ["evidence"]["boundary_poses"]),
                12,
            )
            self.assertFalse(receipt["operational_gates"]
                             ["whole_stream_fallback_gate_evaluated"])

            def truth_factory(_):
                nonlocal truth_called
                truth_called = True
                raise AssertionError("FAIL_PREFIX must not open truth")

            with self.assertRaisesRegex(EvidenceError, "FAIL_PREFIX"):
                score_evidence(output, truth_factory)

        self.assertFalse(replay.summary_called)
        self.assertFalse(coverage_called)
        self.assertFalse(truth_called)


if __name__ == "__main__":
    unittest.main()
