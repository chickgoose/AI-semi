import math
import hashlib
from pathlib import Path
import tempfile
import unittest
from benchmarks.redred_mc_wtb_predictor_stage3.dspb import E0, E1, E2, E3

from benchmarks.redred_predictor_comparison_v1.continuous_evidence import (
    AFTER_FIRST_LOCK, BANK_LOCK, EvidenceError, HEADER, ROW, SERVICE_USE,
    ServiceGates, binary_records, score_evidence, write_evidence, write_inputs,
)


def pose(i, expert=E0, valid=True):
    return {"kind": "pose", "stream_id": "synthetic", "pose_id": i,
            "timestamp_ns": i * 1_000_000, "commit_cycle": i * 10,
            "q_xyzw": (0, 0, 0, 1), "valid": valid,
            "transitions": {"DSPB": {"state": {
                "effective_cycle": i * 10 + 1, "selected_expert_id": expert,
                "expert_functions": [] if expert is None else [{"expert_id": expert, "valid": True}]}}}}


def event(i, expert=E0, cycle=None):
    ray = (1.0, 0.0, 0.0)
    baseline = (math.cos(0.1), math.sin(0.1), 0.0)
    service = expert in (E1, E2, E3)
    item = {"candidate_used": service, "native_locked": expert is not None,
            "selected_expert_id": expert, "geometry_expert_id": expert,
            "reason": "fixture_non_E0" if service else "selected_e0_baseline",
            "world_ray": ray if service else baseline, "state_version": i}
    return {"kind": "prediction", "window_id": "synthetic", "event_id": i,
            "timestamp_ns": i * 1_000_000 + 100,
            "decision_cycle": i * 10 + 1 if cycle is None else cycle, "ray_xyz": ray,
            "methods": {"sensor_fixed": {"world_ray": ray},
                        "CAV": {"world_ray": baseline, "route": "causal_cav"}, "DSPB": item}}


class TinyReplay:
    finalists = ("DSPB",)
    stream_id = "synthetic"
    start_ns = 0

    def __init__(self, count=15, expert=E0):
        self.expected_events = count - 1
        self.expected_poses = count
        self.end_ns = (count - 1) * 1_000_000 + 1
        self.expert = expert
        self.event_count = 0
        self.last_event = None
        self.complete = False

    def records(self):
        for i in range(self.expected_poses):
            yield pose(i, self.expert)
            if i < self.expected_events:
                row = event(i, self.expert)
                self.event_count += 1
                self.last_event = (row["timestamp_ns"], row["decision_cycle"], row["event_id"])
                yield row
        self.complete = True

    def summary(self):
        if not self.complete:
            raise AssertionError("EOF summary requested for prefix")
        return {"event_count": self.event_count, "pose_count": self.expected_poses,
                "operational_counts": {"DSPB": {"intentionally_non_authoritative": True}}}


class GateTests(unittest.TestCase):
    def test_e0_lock_is_not_service_and_acquisition_interval_excluded(self):
        gate = ServiceGates()
        gate.pose(pose(0))
        flags = gate.event(event(0))
        self.assertTrue(flags & BANK_LOCK)
        self.assertTrue(flags & AFTER_FIRST_LOCK)
        self.assertFalse(flags & SERVICE_USE)
        completed = gate.pose(pose(1))
        self.assertTrue(completed["contains_acquisition_or_reacquisition"])
        self.assertFalse(completed["eligible_full_post_lock_interval"])
        self.assertEqual(gate.summary(False)["maximum_consecutive_observed_no_service_intervals"], 0)

    def test_eleven_interval_counterexample_has_twelve_boundary_poses(self):
        gate = ServiceGates()
        for i in range(12):
            gate.pose(pose(i))
            gate.event(event(i))
        self.assertIsNone(gate.failure)  # Only ten eligible intervals completed.
        gate.pose(pose(12))
        proof = gate.failure["evidence"]
        self.assertEqual(len(proof["intervals"]), 11)
        self.assertEqual([row["pose_id"] for row in proof["boundary_poses"]], list(range(1, 13)))
        self.assertTrue(all(row["event_count"] == 1 and row["non_E0_service_events"] == 0
                            for row in proof["intervals"]))
        self.assertEqual(gate.summary(False)["status"], "FAIL_PREFIX")
        self.assertFalse(gate.summary(False)["numerical_divergence_inferred"])

    def test_same_edge_next_pose_event_belongs_to_old_interval(self):
        gate = ServiceGates()
        gate.pose(pose(0))
        gate.event(event(0))
        gate.pose(pose(1))
        gate.event(event(1, E1, cycle=20))  # Next pose commits at 20, effective21.
        completed = gate.pose(pose(2))
        self.assertEqual(completed["start"]["effective_cycle"], 11)
        self.assertEqual(completed["end"]["effective_cycle"], 21)
        self.assertEqual(completed["non_E0_service_events"], 1)
        self.assertEqual(gate.summary(False)["maximum_consecutive_observed_no_service_intervals"], 0)

    def test_eventless_and_invalid_intervals_break_chain(self):
        for invalid in (False, True):
            with self.subTest(invalid=invalid):
                gate = ServiceGates()
                for i in range(15):
                    gate.pose(pose(i, valid=not (invalid and i == 7)))
                    if i != 7:
                        gate.event(event(i))
                self.assertIsNone(gate.failure)
                result = gate.summary(False)
                self.assertGreater(result["invalid_intervals"] if invalid else result["eventless_intervals"], 0)
                self.assertLessEqual(result["maximum_consecutive_observed_no_service_intervals"], 7)

    def test_acquire_by_tenth_subsequent_commit_and_failure_without_lock(self):
        for last_expert in (E0, None):
            gate = ServiceGates()
            for i in range(10):
                gate.pose(pose(i, None))
                gate.event(event(i, None))
            self.assertIsNone(gate.failure)
            gate.pose(pose(10, last_expert))
            if last_expert == E0:
                self.assertIsNone(gate.failure)
                self.assertEqual(gate.summary(False)["maximum_acquisition_wait_subsequent_valid_commits"], 10)
            else:
                self.assertIn("ten_subsequent", gate.failure["criterion"])

    def test_reacquisition_interval_is_excluded(self):
        gate = ServiceGates()
        for i, expert in enumerate((E0, E0, None, E0)):
            gate.pose(pose(i, expert))
            gate.event(event(i, expert))
        completed = gate.pose(pose(4))
        self.assertTrue(completed["contains_acquisition_or_reacquisition"])
        self.assertEqual(len(gate.chain), 0)
        self.assertEqual(gate.summary(False)["acquisitions"], 2)

    def test_prefix_fallback_fraction_alone_never_fails(self):
        gate = ServiceGates()
        for i in range(3):
            gate.pose(pose(i))
            gate.event(event(i))
        result = gate.summary(False)
        self.assertEqual(result["fallback_fraction_observed_domain"], 1.0)
        self.assertIsNone(gate.failure)
        self.assertIsNone(result["whole_stream_fallback_gate_pass"])
        self.assertEqual(gate.summary(True)["status"], "FAIL_FULL")


class EvidenceTests(unittest.TestCase):
    def test_prefix_writer_seals_binary_and_never_opens_truth_or_coverage(self):
        def forbidden(*args):
            raise AssertionError("prefix must not open truth/EOF coverage")
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "evidence"
            seal = write_evidence(TinyReplay(), output, coverage=forbidden)
            self.assertEqual(seal["status"], "FAIL_PREFIX")
            self.assertFalse(seal["source_eof"])
            self.assertFalse(seal["full_stream_score_available"])
            self.assertEqual(seal["event_count"], 12)
            rows = list(binary_records(output / "predictions.bin"))
            self.assertEqual([row["event_id"] for row in rows], list(range(12)))
            self.assertEqual(rows[2]["CAV_world_ray"], event(2)["methods"]["CAV"]["world_ray"])
            self.assertEqual((output / "predictions.bin").stat().st_size, HEADER.size + 12 * ROW.size)
            with self.assertRaisesRegex(EvidenceError, "FAIL_PREFIX"):
                score_evidence(output, forbidden)

    def test_complete_writer_and_common_available_truth_scoring(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "evidence"
            seal = write_evidence(TinyReplay(5, E1), output)
            self.assertTrue(seal["source_eof"])
            self.assertEqual(seal["operational_gates"]["status"], "OPERATIONAL_GATES_PASS_ACCURACY_PENDING")
            def truth_factory(path):
                self.assertTrue(path.is_file())
                for row in binary_records(output / "predictions.bin"):
                    available = row["event_id"] != 0
                    yield {"window_id": "synthetic", "event_id": row["event_id"],
                           "timestamp_ns": row["timestamp_ns"], "truth_kind": "synthetic_analytic",
                           "truth_available": available, "q_xyzw": (0, 0, 0, 1) if available else None,
                           "unavailable_reason": None if available else "no_left_bracket"}
            result = score_evidence(output, truth_factory)
            self.assertEqual(result["event_count"], 4)
            self.assertEqual(result["aggregate"]["truth_available_count"], 3)
            self.assertEqual(result["aggregate"]["truth_unavailable_count"], 1)
            self.assertEqual(result["aggregate"]["DSPB_vs_CAV"], 1.0)
            self.assertEqual(result["status"], "ALL_DECLARED_GATES_PASS")
            self.assertFalse(result["winner_selected"])

    def test_binary_mutation_rejected_before_truth_factory(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "evidence"
            write_evidence(TinyReplay(5, E1), output)
            with (output / "predictions.bin").open("ab") as target:
                target.write(b"x")
            def forbidden(path):
                raise AssertionError("unverified predictions must not open truth")
            with self.assertRaisesRegex(EvidenceError, "artifact differs"):
                score_evidence(output, forbidden)

    def test_large_tmp_run_rejected_before_creating_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "large"
            replay = TinyReplay()
            replay.expected_events = 23_126_288
            replay.expected_poses = 11_883
            with self.assertRaisesRegex(EvidenceError, "durable disk"):
                write_evidence(replay, output)
            self.assertFalse(output.exists())

    def test_real_continuous_api_bounded_synthetic_writer(self):
        from benchmarks.redred_predictor_comparison_v1.continuous import ContinuousReplay
        poses = [{"timestamp_ns": i * 1_000_000, "commit_cycle": i * 10,
                  "pose_id": i, "q_xyzw": (0, 0, math.sin(i * 0.001), math.cos(i * 0.001))}
                 for i in range(20)]
        events = [{"window_id": "synthetic", "timestamp_ns": i * 1_000_000 + 100,
                   "decision_cycle": i * 10 + 1, "event_id": i, "ray_xyz": (1, 0, 0)}
                  for i in range(19)]
        replay = ContinuousReplay("synthetic", iter(events), iter(poses), finalists=("DSPB",),
                                  start_ns=0, end_ns=20_000_000,
                                  expected_event_count=19, expected_pose_count=20)
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "native"
            seal = write_evidence(replay, output, early_stop=False)
            self.assertTrue(seal["source_eof"])
            self.assertEqual(seal["event_count"], 19)
            self.assertEqual(seal["pose_count"], 20)
            self.assertEqual(len(list(binary_records(output / "predictions.bin"))), 19)
            self.assertEqual(seal["producer_summary"]["candidate_errors"], {})

    def test_a7_to_a4_to_binary_and_postseal_truth_with_tiny_source_files(self):
        from benchmarks.redred_mc_wtb_stage4_assay.source import SourcePins
        from benchmarks.redred_predictor_comparison_v1.continuous_inputs import (
            ContinuousMetadata, open_continuous_inputs, open_postseal_continuous_truth,
            prepare_continuous_sources,
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            event_times = (0, 10_000_000, 20_000_000, 30_000_000)
            pose_times = (5_000_000, 15_000_000, 25_000_000, 31_000_000)
            events = b"".join(f"0.{t:09d} 120 90 1\n".encode() for t in event_times)
            poses = b"".join(f"0.{t:09d} 0 0 0 0 0 0 1\n".encode() for t in pose_times)
            calibration = b"200 200 120 90 0 0 0 0 0\n"
            for name, data in (("events.txt", events), ("groundtruth.txt", poses), ("calib.txt", calibration)):
                (root / name).write_bytes(data)
            hashes = [hashlib.sha256(data).hexdigest() for data in (events, poses, calibration)]
            pins = SourcePins(*hashes, len(events), 4)
            metadata = ContinuousMetadata("fixture/full", 0, 31_000_001, 4, 0, 30_000_000,
                                          4, 5_000_000, 31_000_000, len(events), len(poses), len(calibration))
            sources = prepare_continuous_sources(root, pins=pins, metadata=metadata)
            bindings = {"source_sha256": dict(zip(("events", "poses", "calibration"), hashes)),
                        "implementation_sha256": {"fixture_test": hashlib.sha256(Path(__file__).read_bytes()).hexdigest()},
                        "protocol_sha256": hashlib.sha256(b"bounded synthetic a7/a4 compact interface fixture").hexdigest()}
            output = root / "evidence"
            seal = write_inputs(open_continuous_inputs(sources), output, bindings=bindings, early_stop=False)
            self.assertTrue(seal["source_coverage"]["source_coverage_complete"])
            result = score_evidence(output, lambda path: open_postseal_continuous_truth(sources, path))
            self.assertEqual(result["event_count"], 4)
            self.assertEqual(result["aggregate"]["truth_unavailable_count"], 1)
            self.assertEqual(result["aggregate"]["truth_available_count"], 3)
            self.assertEqual(result["unavailable_reasons"]["no_left_bracket"], 1)
            self.assertEqual(result["truth_eof_receipt"]["event_count"], 4)
            self.assertEqual(result["status"], "HOLD_SUPPORT")


if __name__ == "__main__":
    unittest.main()
