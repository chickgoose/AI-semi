from __future__ import annotations

import hashlib
import math
from pathlib import Path
import tempfile
import unittest

from benchmarks.redred_mc_wtb_stage4_assay.source import SourcePins
from benchmarks.redred_mc_wtb_stage4_contract import canonical_json_bytes, canonical_sha256
from benchmarks.redred_mc_wtb_stage4_cyclemodel import CLOCK_PERIOD_PS
from benchmarks.redred_predictor_comparison_v1.continuous_inputs import (
    ASSAY,
    ContinuousInputError,
    ContinuousMetadata,
    OFFICIAL_METADATA,
    open_continuous_inputs,
    open_postseal_continuous_truth,
    prepare_continuous_sources,
)


def _time(ns: int) -> str:
    return "%d.%09d" % divmod(ns, 1_000_000_000)


class Fixture:
    event_times = (0, 10_000_000, 20_000_000, 30_000_000)
    pose_times = (5_000_000, 15_000_000, 25_000_000, 31_000_000)

    def __init__(self, root: Path) -> None:
        self.root = root
        events = b"".join(
            ("%s 120 90 %d\n" % (_time(timestamp), index % 2)).encode("ascii")
            for index, timestamp in enumerate(self.event_times)
        )
        poses = b"".join(
            ("%s 0 0 0 0 0 0 1\n" % _time(timestamp)).encode("ascii")
            for timestamp in self.pose_times
        )
        calibration = b"200 200 120 90 0 0 0 0 0\n"
        (root / "events.txt").write_bytes(events)
        (root / "groundtruth.txt").write_bytes(poses)
        (root / "calib.txt").write_bytes(calibration)
        self.pins = SourcePins(
            hashlib.sha256(events).hexdigest(),
            hashlib.sha256(poses).hexdigest(),
            hashlib.sha256(calibration).hexdigest(),
            len(events),
            len(self.event_times),
        )
        self.metadata = ContinuousMetadata(
            stream_id="fixture/full",
            start_ns=0,
            end_ns_exclusive=31_000_001,
            event_count=len(self.event_times),
            first_event_timestamp_ns=self.event_times[0],
            last_event_timestamp_ns=self.event_times[-1],
            pose_count=len(self.pose_times),
            first_pose_timestamp_ns=self.pose_times[0],
            last_pose_timestamp_ns=self.pose_times[-1],
            events_size_bytes=len(events),
            poses_size_bytes=len(poses),
            calibration_size_bytes=len(calibration),
        )

    def prepare(self):
        return prepare_continuous_sources(
            self.root, pins=self.pins, metadata=self.metadata
        )

    def write_sealed_output(self) -> Path:
        output = self.root / "continuous.jsonl"
        output.write_bytes(b'{"kind":"fixture"}\n')
        seal = {
            "assay": ASSAY,
            "stream_id": self.metadata.stream_id,
            "start_ns": self.metadata.start_ns,
            "end_ns": self.metadata.end_ns_exclusive,
            "event_count": self.metadata.event_count,
            "pose_count": self.metadata.pose_count,
            "output_sha256": hashlib.sha256(output.read_bytes()).hexdigest(),
        }
        seal_path = Path(str(output) + ".seal.json")
        seal_path.write_bytes(canonical_json_bytes(seal))
        return seal_path


class ContinuousInputTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.fixture = Fixture(Path(self.temporary.name))

    def tearDown(self):
        self.temporary.cleanup()

    def test_official_metadata_exposes_exact_locked_full_recording(self):
        self.assertEqual(OFFICIAL_METADATA.event_count, 23_126_288)
        self.assertEqual(OFFICIAL_METADATA.pose_count, 11_883)
        self.assertEqual(OFFICIAL_METADATA.start_ns, 0)
        self.assertEqual(OFFICIAL_METADATA.end_ns_exclusive, 59_807_415_761)
        self.assertEqual(OFFICIAL_METADATA.first_event_timestamp_ns, 0)
        self.assertEqual(OFFICIAL_METADATA.last_event_timestamp_ns, 59_798_386_001)
        self.assertEqual(OFFICIAL_METADATA.first_pose_timestamp_ns, 21_819_287)
        self.assertEqual(OFFICIAL_METADATA.last_pose_timestamp_ns, 59_807_415_760)
        self.assertEqual(OFFICIAL_METADATA.to_mapping()["clock_period_ps"], 6_500)
        self.assertEqual(CLOCK_PERIOD_PS, 6_500)

    def test_replay_arguments_match_a4_and_production_is_score_blind(self):
        inputs = open_continuous_inputs(self.fixture.prepare())
        arguments = inputs.replay_arguments()
        self.assertEqual(
            set(arguments),
            {
                "stream_id",
                "events",
                "poses",
                "start_ns",
                "end_ns",
                "expected_event_count",
                "expected_pose_count",
            },
        )
        events = list(arguments["events"])
        self.assertFalse(inputs.coverage_complete)
        poses = list(arguments["poses"])
        self.assertTrue(inputs.coverage_complete)
        self.assertEqual(len(events), 4)
        self.assertEqual(len(poses), 4)
        self.assertEqual(
            set(events[0]),
            {"window_id", "event_id", "timestamp_ns", "decision_cycle", "ray_xyz"},
        )
        self.assertEqual(
            set(poses[0]),
            {"window_id", "pose_id", "timestamp_ns", "commit_cycle", "q_xyzw"},
        )
        forbidden = {"score", "truth", "loss", "stratum", "finalist", "label"}
        self.assertTrue(all(not forbidden.intersection(row) for row in events + poses))
        self.assertEqual(events[0]["decision_cycle"], 0)
        expected_cycle = math.ceil(10_000_000 * 1_000 / 6_500)
        self.assertEqual(events[1]["decision_cycle"], expected_cycle)
        self.assertEqual(poses[0]["commit_cycle"], math.ceil(5_000_000 * 1_000 / 6_500))
        self.assertTrue(all(abs(math.hypot(*row["ray_xyz"]) - 1.0) < 1e-12 for row in events))

        receipt = inputs.coverage_attestation()
        self.assertTrue(receipt["source_coverage_complete"])
        self.assertFalse(receipt["score_truth_or_labels_present"])
        self.assertEqual(set(receipt["members"]), {"events", "poses"})
        unsigned = {key: value for key, value in receipt.items() if key != "aggregate_sha256"}
        self.assertEqual(receipt["aggregate_sha256"], canonical_sha256(unsigned))

    def test_coverage_requires_both_eof_members_and_arguments_are_single_use(self):
        inputs = open_continuous_inputs(self.fixture.prepare())
        arguments = inputs.replay_arguments()
        list(arguments["poses"])
        with self.assertRaisesRegex(ContinuousInputError, "event and pose EOF"):
            inputs.coverage_attestation()
        list(arguments["events"])
        self.assertTrue(inputs.coverage_complete)
        with self.assertRaisesRegex(ContinuousInputError, "single-use"):
            inputs.replay_arguments()

    def test_event_mutation_outside_geometry_fails_only_at_complete_eof(self):
        sources = self.fixture.prepare()
        path = self.fixture.root / "events.txt"
        payload = bytearray(path.read_bytes())
        x_offset = payload.index(b"120")
        payload[x_offset + 2] = ord("1")
        path.write_bytes(payload)
        inputs = open_continuous_inputs(sources)
        arguments = inputs.replay_arguments()
        with self.assertRaisesRegex(ContinuousInputError, "hash differs at EOF"):
            list(arguments["events"])
        list(arguments["poses"])
        self.assertFalse(inputs.coverage_complete)

    def test_pose_mutation_fails_at_complete_eof(self):
        sources = self.fixture.prepare()
        path = self.fixture.root / "groundtruth.txt"
        payload = bytearray(path.read_bytes())
        payload[payload.index(b"0 0 0 1") + 6] = ord("0")
        path.write_bytes(payload)
        inputs = open_continuous_inputs(sources)
        arguments = inputs.replay_arguments()
        list(arguments["events"])
        with self.assertRaises(ContinuousInputError):
            list(arguments["poses"])
        self.assertFalse(inputs.coverage_complete)

    def test_postseal_truth_retains_unbracketed_events_and_interpolates(self):
        sources = self.fixture.prepare()
        truth = open_postseal_continuous_truth(
            sources, self.fixture.write_sealed_output()
        )
        with self.assertRaisesRegex(ContinuousInputError, "complete EOF"):
            truth.summary()
        rows = list(truth)
        self.assertEqual([row["event_id"] for row in rows], [0, 1, 2, 3])
        self.assertFalse(rows[0]["truth_available"])
        self.assertIsNone(rows[0]["q_xyzw"])
        self.assertEqual(rows[0]["unavailable_reason"], "no_left_bracket")
        self.assertTrue(all(row["truth_available"] for row in rows[1:]))
        self.assertTrue(all(row["truth_kind"] == "independent_gt" for row in rows))
        self.assertTrue(all(row["window_id"] == "fixture/full" for row in rows))
        summary = truth.summary()
        self.assertEqual(summary["truth_available_count"], 3)
        self.assertEqual(summary["truth_unavailable_count"], 1)
        self.assertTrue(summary["unavailable_rows_retained"])

    def test_postseal_truth_rejects_mutated_output_before_source_read(self):
        sources = self.fixture.prepare()
        seal_path = self.fixture.write_sealed_output()
        output_path = Path(str(seal_path)[: -len(".seal.json")])
        output_path.write_bytes(b'{"kind":"changed"}\n')
        with self.assertRaisesRegex(ContinuousInputError, "differs from its seal"):
            open_postseal_continuous_truth(sources, seal_path)

    def test_metadata_rejects_truncated_span(self):
        with self.assertRaisesRegex(ContinuousInputError, "one ns past"):
            ContinuousMetadata(
                stream_id="bad",
                start_ns=0,
                end_ns_exclusive=31_000_000,
                event_count=4,
                first_event_timestamp_ns=0,
                last_event_timestamp_ns=30_000_000,
                pose_count=4,
                first_pose_timestamp_ns=5_000_000,
                last_pose_timestamp_ns=31_000_000,
                events_size_bytes=1,
                poses_size_bytes=1,
                calibration_size_bytes=1,
            )


if __name__ == "__main__":
    unittest.main()
