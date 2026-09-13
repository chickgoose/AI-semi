from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from benchmarks.redred_mc_wtb_stage4_assay.source import SourcePins
from benchmarks.redred_mc_wtb_stage4_contract import canonical_sha256
from benchmarks.redred_predictor_comparison_v1.inputs import (
    InputAdapterError,
    PREROLL_NS,
    prepare_uzh_sources,
    strata_sidecar,
    stream_independent_gt_truth,
    stream_uzh_windows,
)


def _timestamp(ns: int) -> str:
    return "%d.%09d" % divmod(ns, 1_000_000_000)


@dataclass
class FakeWindow:
    window_id: str
    query_start_ns: int
    query_end_ns: int
    events: object
    poses: object


class Fixture:
    EVENT_TIMESTAMPS = (
        0,
        10_000_000,
        39_000_000,
        40_000_000,
        59_000_000,
        60_000_000,
        60_000_000,
        60_500_000,
        61_000_000,
        89_000_000,
        90_000_000,
        90_500_000,
        91_000_000,
        100_000_000,
    )

    def __init__(self, root: Path) -> None:
        self.root = root
        self.event_lines = tuple(
            ("%s 120 90 %d\n" % (_timestamp(timestamp), index % 2)).encode("ascii")
            for index, timestamp in enumerate(self.EVENT_TIMESTAMPS)
        )
        (root / "events.txt").write_bytes(b"".join(self.event_lines))
        pose_lines = []
        for timestamp in range(0, 105_000_000, 5_000_000):
            pose_lines.append(
                "%s 0.0 0.0 0.0 0.0 0.0 0.0 1.0\n" % _timestamp(timestamp)
            )
        (root / "groundtruth.txt").write_text("".join(pose_lines), encoding="ascii")
        (root / "calib.txt").write_text(
            "200.0 200.0 120.0 90.0 0.0 0.0 0.0 0.0 0.0\n", encoding="ascii"
        )
        self.pins = SourcePins(
            self._sha(root / "events.txt"),
            self._sha(root / "groundtruth.txt"),
            self._sha(root / "calib.txt"),
            (root / "events.txt").stat().st_size,
            len(self.event_lines),
        )
        # Deliberately reverse registry order.  The production stream must be
        # chronological without changing the registry's locked population.
        rows = [self._row("w2", 90_000_000), self._row("w1", 60_000_000)]
        registry = {
            "schema": "redred.mc_wtb_so3_axis_audit.cohort_registry/v1",
            "contract": {"fixture": True},
            "bindings": {
                "source_lock_sha256": "f" * 64,
                "selector_py_sha256": "e" * 64,
                "historical_exclusions_sha256": "d" * 64,
                "historical_pose_halo_sha256": "c" * 64,
                "source_member_sha256": {
                    "events": self.pins.events_sha256,
                    "poses": self.pins.groundtruth_sha256,
                    "calibration": self.pins.calibration_sha256,
                },
                "source_member_line_count": {
                    "events": self.pins.events_line_count,
                    "poses": len(pose_lines),
                    "calibration": 1,
                },
            },
            "window_count": len(rows),
            "windows": rows,
        }
        registry["registry_sha256"] = canonical_sha256(registry)
        self.registry = registry

    @staticmethod
    def _sha(path: Path) -> str:
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def _row(self, window_id: str, query_start: int):
        query_end = query_start + 1_000_000
        warmup_ids = [
            index
            for index, timestamp in enumerate(self.EVENT_TIMESTAMPS)
            if query_start - 1_000_000 <= timestamp < query_start
        ]
        query_ids = [
            index
            for index, timestamp in enumerate(self.EVENT_TIMESTAMPS)
            if query_start <= timestamp < query_end
        ]
        selected = b"".join(
            raw
            for raw, timestamp in zip(self.event_lines, self.EVENT_TIMESTAMPS)
            if query_start - 1_000_000 <= timestamp < query_end
        )
        return {
            "candidate_id": window_id,
            "query_start_ns": query_start,
            "warmup_start_ns": query_start - 1_000_000,
            "query_end_ns_exclusive": query_end,
            "axis": "X" if window_id == "w1" else "Y",
            "sign": "POSITIVE",
            "motion_bin": "MID" if window_id == "w1" else "HIGH",
            "rotation_vector_rad": [0.1, 0.0, 0.0],
            "purity": 1.0,
            "motion_proxy": 0.1,
            "axis_pose_support_indices": [1],
            "oracle_pose_support_indices": [1, 2],
            "dataset_pose_support_indices": [1, 2, 3],
            "pose_support_indices": [1, 2, 3],
            "warmup_event_ids": warmup_ids,
            "query_event_ids": query_ids,
            "warmup_event_ids_sha256": self._ids_hash(warmup_ids),
            "query_event_ids_sha256": self._ids_hash(query_ids),
            "selected_raw_event_lines_sha256": hashlib.sha256(selected).hexdigest(),
            "rank_sha256": ("a" if window_id == "w1" else "b") * 64,
        }

    @staticmethod
    def _ids_hash(values):
        return hashlib.sha256(
            b"".join((str(value) + "\n").encode("ascii") for value in values)
        ).hexdigest()


class InputAdapterTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.fixture = Fixture(Path(self.temporary.name))
        self.sources = prepare_uzh_sources(self.fixture.root, self.fixture.pins)

    def tearDown(self):
        self.temporary.cleanup()

    def _stream(self):
        return stream_uzh_windows(
            self.sources,
            self.fixture.registry,
            expected_registry_sha256=self.fixture.registry["registry_sha256"],
            expected_window_count=2,
            window_factory=FakeWindow,
        )

    def test_stream_is_chronological_normalized_and_attested_only_at_eof(self):
        stream = self._stream()
        self.assertFalse(stream.coverage_complete)
        windows = list(stream)
        self.assertTrue(stream.coverage_complete)
        self.assertEqual([window.window_id for window in windows], ["w1", "w2"])

        first_events = list(windows[0].events)
        first_poses = list(windows[0].poses)
        self.assertEqual(first_events[0]["timestamp_ns"], 10_000_000)
        self.assertEqual(first_events[-1]["timestamp_ns"], 60_500_000)
        self.assertEqual(
            set(first_events[0]),
            {"window_id", "event_id", "timestamp_ns", "decision_cycle", "ray_xyz"},
        )
        self.assertEqual(
            set(first_poses[0]),
            {"window_id", "pose_id", "timestamp_ns", "commit_cycle", "q_xyzw"},
        )
        self.assertTrue(all(event["window_id"] == "w1" for event in first_events))
        equal_time = [event for event in first_events if event["timestamp_ns"] == 60_000_000]
        self.assertEqual(len(equal_time), 2)
        self.assertEqual(equal_time[0]["decision_cycle"], equal_time[1]["decision_cycle"])
        self.assertTrue(all(10_000_000 <= pose["timestamp_ns"] < 61_000_000 for pose in first_poses))
        self.assertEqual(first_poses[0]["commit_cycle"], 0)

        receipt = stream.coverage_attestation()
        self.assertEqual(receipt["window_count"], 2)
        self.assertEqual(receipt["pre_roll_ns"], PREROLL_NS)
        self.assertTrue(receipt["source_event_scan_complete"])
        self.assertEqual(receipt["windows"][0]["window_id"], "w1")
        self.assertEqual(receipt["aggregate_sha256"], canonical_sha256({
            key: value for key, value in receipt.items() if key != "aggregate_sha256"
        }))

    def test_attestation_is_unavailable_before_exhaustion(self):
        stream = self._stream()
        first = next(stream)
        self.assertEqual(first.window_id, "w1")
        with self.assertRaisesRegex(InputAdapterError, "not attested"):
            stream.coverage_attestation()
        list(stream)
        self.assertTrue(stream.coverage_complete)

    def test_event_mutation_outside_windows_fails_complete_source_identity(self):
        path = self.fixture.root / "events.txt"
        payload = bytearray(path.read_bytes())
        x_offset = payload.index(b"120")
        payload[x_offset + 2] = ord("1")  # Same byte count, outside selected windows.
        path.write_bytes(payload)
        stream = self._stream()
        with self.assertRaisesRegex(InputAdapterError, "hash differs"):
            list(stream)
        self.assertFalse(stream.coverage_complete)

    def test_registry_label_mutation_cannot_change_locked_population(self):
        mutated = json.loads(json.dumps(self.fixture.registry))
        mutated["windows"][0]["axis"] = "Z"
        stream = stream_uzh_windows(
            self.sources,
            mutated,
            expected_registry_sha256=self.fixture.registry["registry_sha256"],
            expected_window_count=2,
            window_factory=FakeWindow,
        )
        with self.assertRaisesRegex(InputAdapterError, "expected lock"):
            list(stream)

    def test_pose_mutation_after_preparation_is_rejected(self):
        path = self.fixture.root / "groundtruth.txt"
        payload = path.read_text(encoding="ascii")
        path.write_text(payload.replace("0.0 0.0 0.0 1.0", "0.0 0.0 1.0 0.0", 1), encoding="ascii")
        with self.assertRaisesRegex(InputAdapterError, "changed after"):
            list(self._stream())

    def test_production_windows_have_no_truth_or_strata(self):
        windows = list(self._stream())
        for window in windows:
            for event in window.events:
                self.assertFalse({"truth", "q_xyzw", "axis", "sign", "motion_bin"} & set(event))
            for pose in window.poses:
                self.assertFalse({"truth", "axis", "sign", "motion_bin"} & set(pose))

        strata = strata_sidecar(
            self.fixture.registry,
            expected_registry_sha256=self.fixture.registry["registry_sha256"],
            expected_window_count=2,
            pins=self.fixture.pins,
        )
        self.assertEqual(strata["w1"], {"axis": "X", "sign": "POSITIVE", "motion_bin": "MID"})

    def test_independent_truth_is_exact_query_q_and_separate(self):
        truth = list(
            stream_independent_gt_truth(
                self.sources,
                self.fixture.registry,
                expected_registry_sha256=self.fixture.registry["registry_sha256"],
                expected_window_count=2,
            )
        )
        self.assertEqual([row["event_id"] for row in truth], [5, 6, 7, 10, 11])
        self.assertTrue(all(set(row) == {"window_id", "event_id", "q_xyzw", "truth_kind"} for row in truth))
        self.assertTrue(all(row["truth_kind"] == "independent_gt" for row in truth))
        self.assertTrue(all(tuple(row["q_xyzw"]) == (0.0, 0.0, 0.0, 1.0) for row in truth))

    def test_missing_source_is_a_hard_error(self):
        (self.fixture.root / "calib.txt").unlink()
        with self.assertRaisesRegex(InputAdapterError, "missing source: calib.txt"):
            prepare_uzh_sources(self.fixture.root, self.fixture.pins)


if __name__ == "__main__":
    unittest.main()
