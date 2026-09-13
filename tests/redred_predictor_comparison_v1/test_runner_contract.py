from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import tempfile
import unittest

from benchmarks.redred_predictor_comparison_v1.engine import METHODS, ReplayError, Window
from benchmarks.redred_predictor_comparison_v1.metrics import score
from benchmarks.redred_predictor_comparison_v1.runner import jsonl, predict


QUERY_START_NS = 100_000_000
QUERY_END_NS = 110_000_000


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
        "ray_xyz": (1.0, 0.0, 0.0),
    }


def make_window(window_id: str, events, poses=()):
    return Window(
        window_id,
        QUERY_START_NS,
        QUERY_END_NS,
        iter(events),
        iter(poses),
    )


def deterministic_fixture():
    window_id = "deterministic"
    poses = tuple(
        pose(80_000_000 + index * 5_000_000, 10 + index * 10,
             degrees, index)
        for index, degrees in enumerate((0.0, 10.0, 25.0, 45.0, 70.0))
    )
    events = (
        event(window_id, 1, 85_000_000, 25),
        event(window_id, 2, QUERY_START_NS, 100),
        event(window_id, 3, QUERY_START_NS + 1, 101),
    )
    return make_window(window_id, events, poses)


def constant_rate_fixture():
    window_id = "constant-rate"
    poses = tuple(
        pose(98_000_000 + index * 1_000_000, 10 + index * 10,
             float(index), index)
        for index in range(3)
    )
    events = (event(window_id, 1, QUERY_START_NS, 100),)
    return make_window(window_id, events, poses)


def read_rows(output: Path):
    return tuple(jsonl(output / "predictions.jsonl"))


class ReplayArtifactTests(unittest.TestCase):
    def test_replay_is_byte_identical_and_seal_matches_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            first = root / "first"
            second = root / "second"
            first_seal = predict(
                iter((deterministic_fixture(), constant_rate_fixture())), first
            )
            second_seal = predict(
                iter((deterministic_fixture(), constant_rate_fixture())), second
            )

            for filename in (
                "predictions.jsonl",
                "windows.jsonl",
                "predictions.seal.json",
            ):
                self.assertEqual(
                    (first / filename).read_bytes(),
                    (second / filename).read_bytes(),
                    filename,
                )
            self.assertEqual(first_seal, second_seal)
            self.assertEqual(
                first_seal["predictions_sha256"],
                hashlib.sha256((first / "predictions.jsonl").read_bytes()).hexdigest(),
            )
            self.assertEqual(
                first_seal["windows_sha256"],
                hashlib.sha256((first / "windows.jsonl").read_bytes()).hexdigest(),
            )
            self.assertFalse(first_seal["legacy_campaign_authority"])
            self.assertFalse(first_seal["source_coverage_attested"])
            prediction_rows = read_rows(first)
            for name in METHODS[2:]:
                self.assertTrue(
                    any(row["methods"][name]["candidate_used"] for row in prediction_rows),
                    "%s fixture never reached its native candidate route" % name,
                )

    def test_future_measurement_failure_never_gets_a_seal(self):
        window_id = "future-abort"
        bad = make_window(
            window_id,
            (event(window_id, 1, QUERY_START_NS, 100),),
            (pose(QUERY_START_NS + 1, 99, 1.0, 0),),
        )
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "failed"
            with self.assertRaisesRegex(ReplayError, "future measurement"):
                predict(iter((bad,)), output)
            self.assertFalse((output / "predictions.seal.json").exists())


class WindowResetAndMatchedQTests(unittest.TestCase):
    @staticmethod
    def stateful_first_window():
        window_id = "first"
        poses = tuple(
            pose(60_000_000 + index * 10_000_000, 10 + index * 10,
                 float(index * 10), index)
            for index in range(5)
        )
        return make_window(
            window_id,
            (event(window_id, 1, QUERY_START_NS, 100),),
            poses,
        )

    @staticmethod
    def empty_second_window():
        window_id = "second"
        return make_window(
            window_id,
            (event(window_id, 1, QUERY_START_NS, 100),),
        )

    def test_second_window_matches_standalone_replay_after_reset(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            combined = root / "combined"
            standalone = root / "standalone"
            predict(
                iter((self.stateful_first_window(), self.empty_second_window())),
                combined,
            )
            predict(iter((self.empty_second_window(),)), standalone)

            combined_rows = read_rows(combined)
            standalone_rows = read_rows(standalone)
            self.assertEqual(len(combined_rows), 2)
            self.assertEqual(len(standalone_rows), 1)
            self.assertEqual(combined_rows[1], standalone_rows[0])
            for name in METHODS[1:]:
                self.assertIsNone(combined_rows[1]["methods"][name]["q_xyzw"])

    def test_sealed_rows_and_truth_scoring_share_exactly_matched_q(self):
        window_id = "matched-q-sealed"
        events = (
            event(window_id, 1, QUERY_START_NS - 1, 90),
            event(window_id, 2, QUERY_START_NS, 100),
            event(window_id, 3, QUERY_END_NS - 1, 101),
        )
        truth = (
            {
                "window_id": window_id,
                "event_id": 2,
                "q_xyzw": z_rotation(0.0),
                "truth_kind": "synthetic_analytic",
            },
            {
                "window_id": window_id,
                "event_id": 3,
                "q_xyzw": z_rotation(0.0),
                "truth_kind": "synthetic_analytic",
            },
        )
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "matched"
            seal = predict(iter((make_window(window_id, events),)), output)
            report = score(output, iter(truth))

            observed = read_rows(output)
            self.assertEqual([row["event_id"] for row in observed], [2, 3])
            self.assertEqual(seal["prediction_count"], 2)
            self.assertEqual(report["aggregate"]["query_count"], 2)
            self.assertFalse(report["winner_selected"])
            for row in observed:
                self.assertEqual(set(row["methods"]), set(METHODS))

            with self.assertRaisesRegex(ReplayError, "truth missing"):
                score(output, iter(truth[:1]))
            with self.assertRaisesRegex(ReplayError, "extra truth"):
                score(
                    output,
                    iter(
                        truth
                        + ({
                            "window_id": window_id,
                            "event_id": 4,
                            "q_xyzw": z_rotation(0.0),
                            "truth_kind": "synthetic_analytic",
                        },)
                    ),
                )


if __name__ == "__main__":
    unittest.main()
