import hashlib
import json
import math
from pathlib import Path
import tempfile
import unittest

from worldmap.uzh_workload import (
    UZHDatasetPins,
    UZHWorkloadError,
    load_uzh_geometry_window,
    write_case_json,
)


CALIBRATION = b"100 100 120 90 0 0 0 0 0\n"
GROUNDTRUTH = (
    b"0.000000000 0 0 0 0 0 0 1\n"
    b"1.000000000 0 0 0 0 0.7071067811865475 0 0.7071067811865476\n"
    b"2.000000000 0 0 0 0 1 0 0\n"
)
EVENTS = (
    b"0.100000000 10 10 0\n"
    b"0.500000000 120 90 1\n"
    b"1.000000000 120 90 0\n"
    b"1.500000000 120 90 1\n"
    b"1.900000000 239 179 0\n"
)


def digest(payload):
    return hashlib.sha256(payload).hexdigest()


class UZHWorkloadTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        (self.root / "events.txt").write_bytes(EVENTS)
        (self.root / "groundtruth.txt").write_bytes(GROUNDTRUTH)
        (self.root / "calib.txt").write_bytes(CALIBRATION)
        self.pins = UZHDatasetPins(
            "fixture_rotation",
            digest(EVENTS), len(EVENTS),
            digest(GROUNDTRUTH), len(GROUNDTRUTH),
            digest(CALIBRATION), len(CALIBRATION),
        )

    def tearDown(self):
        self.temporary.cleanup()

    def load(self, **kwargs):
        return load_uzh_geometry_window(
            self.root,
            "fixture_rotation",
            "0.500000000",
            "1.600000000",
            pins=self.pins,
            **kwargs,
        )

    def test_occurrence_time_slerp_rotation_and_chronology(self):
        case = self.load(verify_event_file_sha256=True)
        self.assertEqual(case["family"], "real_uzh_rotation_supporting")
        self.assertEqual(len(case["rays"]), 3)
        first = case["rays"][0]
        self.assertAlmostEqual(first[0], math.sqrt(0.5), 12)
        self.assertAlmostEqual(first[1], 0.0, 12)
        self.assertAlmostEqual(first[2], math.sqrt(0.5), 12)
        second = case["rays"][1]
        self.assertAlmostEqual(second[0], 1.0, 12)
        self.assertAlmostEqual(second[2], 0.0, 12)
        provenance = case["metadata"]["sample_provenance"]
        self.assertEqual([row[0] for row in provenance], [1, 2, 3])
        self.assertEqual([row[1] for row in provenance], sorted(row[1] for row in provenance))
        self.assertEqual(provenance[0][5:9], [0, 1, 500_000_000, 1_000_000_000])
        self.assertEqual(provenance[1][5:9], [1, 1, 0, 1])

    def test_metadata_is_self_bound_and_conventions_are_explicit(self):
        metadata = self.load()["metadata"]
        supplied = metadata.pop("metadata_sha256")
        payload = (json.dumps(
            metadata, sort_keys=True, separators=(",", ":"),
            ensure_ascii=True, allow_nan=False,
        ) + "\n").encode("ascii")
        self.assertEqual(supplied, digest(payload))
        self.assertEqual(
            metadata["pose_convention"],
            "normalized_xyzw_active_camera_to_world_R_WC",
        )
        self.assertEqual(
            metadata["pose_alignment"],
            "offline_occurrence_time_shortest_arc_bracket_slerp",
        )
        self.assertFalse(metadata["causal_runtime_pose_claim"])
        self.assertFalse(metadata["fixed_center_truth_claim"])
        self.assertIn("not_rehashed_this_run", metadata["events_source_verification"])
        self.assertIsNone(metadata["events_source_actual_sha256"])

    def test_full_event_hash_mode_and_selected_raw_hash(self):
        metadata = self.load(verify_event_file_sha256=True)["metadata"]
        self.assertEqual(metadata["events_source_actual_sha256"], digest(EVENTS))
        self.assertEqual(
            metadata["selected_raw_event_lines_sha256"],
            digest(b"".join(EVENTS.splitlines(keepends=True)[1:4])),
        )

    def test_event_window_is_never_silently_truncated(self):
        with self.assertRaisesRegex(UZHWorkloadError, "not truncated"):
            self.load(max_events=2)

    def test_malformed_event_fails_closed_even_without_full_hash(self):
        malformed = EVENTS.replace(b"120 90 0\n", b"120 90 2\n")
        self.assertEqual(len(malformed), len(EVENTS))
        (self.root / "events.txt").write_bytes(malformed)
        with self.assertRaisesRegex(UZHWorkloadError, "not canonical"):
            self.load()

    def test_small_source_hashes_and_sizes_are_mandatory(self):
        (self.root / "calib.txt").write_bytes(CALIBRATION[:-2] + b"1\n")
        with self.assertRaisesRegex(UZHWorkloadError, "SHA-256"):
            self.load()

    def test_bad_event_hash_is_caught_when_requested(self):
        pins = UZHDatasetPins(
            "fixture_rotation", "0" * 64, len(EVENTS),
            digest(GROUNDTRUTH), len(GROUNDTRUTH),
            digest(CALIBRATION), len(CALIBRATION),
        )
        with self.assertRaisesRegex(UZHWorkloadError, "events.txt SHA-256"):
            load_uzh_geometry_window(
                self.root, "fixture_rotation", "0.500000000", "1.600000000",
                pins=pins, verify_event_file_sha256=True,
            )

    def test_output_is_canonical_hash_bound_and_exclusive(self):
        case = self.load()
        path = self.root / "case.json"
        output_sha = write_case_json(case, path)
        self.assertEqual(output_sha, digest(path.read_bytes()))
        decoded = json.loads(path.read_text("ascii"))
        self.assertEqual(decoded["case"]["metadata"]["event_count"], 3)
        with self.assertRaisesRegex(UZHWorkloadError, "already exists"):
            write_case_json(case, path)

    def test_window_and_pose_coverage_validation(self):
        with self.assertRaisesRegex(UZHWorkloadError, "nonempty"):
            load_uzh_geometry_window(
                self.root, "fixture_rotation", "1.000000000", "1.000000000",
                pins=self.pins,
            )
        outside = b"2.100000000 120 90 1\n"
        (self.root / "events.txt").write_bytes(outside)
        outside_pins = UZHDatasetPins(
            "fixture_rotation", digest(outside), len(outside),
            digest(GROUNDTRUTH), len(GROUNDTRUTH),
            digest(CALIBRATION), len(CALIBRATION),
        )
        with self.assertRaisesRegex(UZHWorkloadError, "pose bracketing"):
            load_uzh_geometry_window(
                self.root, "fixture_rotation", "2.000000000", "2.200000000",
                pins=outside_pins,
            )


if __name__ == "__main__":
    unittest.main()
