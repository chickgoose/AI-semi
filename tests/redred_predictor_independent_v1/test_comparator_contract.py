from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import tempfile
import unittest

from benchmarks.redred_predictor_comparison_v1 import ASSAY
from benchmarks.redred_predictor_comparison_v1.engine import (
    METHODS,
    ReplayError,
    Window,
    WindowEngine,
    canonical_bytes,
    frozen_configuration,
)
from benchmarks.redred_predictor_comparison_v1.metrics import score
from benchmarks.redred_predictor_comparison_v1.runner import jsonl, predict


def _ray(angle: float):
    return [math.cos(angle), math.sin(angle), 0.0]


def _method(angle: float, *, used: bool = False):
    return {
        "q_xyzw": None,
        "world_ray": _ray(angle),
        "route": "candidate" if used else "current_cav",
        "candidate_used": used,
        "reason": None if used else "fixture_fallback",
    }


def _write_scoring_fixture(output: Path, prediction_rows):
    output.mkdir()
    prediction_payloads = [canonical_bytes(row) for row in prediction_rows]
    prediction_bytes = b"".join(prediction_payloads)
    window_bytes = canonical_bytes({
        "window_id": "w0",
        "pose_count": 0,
        "event_count": len(prediction_rows),
        "query_count": len(prediction_rows),
        "warmup_event_count": 0,
        "normalized_input_sha256": "1" * 64,
        "candidate_errors": {},
    })
    (output / "predictions.jsonl").write_bytes(prediction_bytes)
    (output / "windows.jsonl").write_bytes(window_bytes)
    query_digest = hashlib.sha256()
    for row in prediction_rows:
        query_digest.update(canonical_bytes({
            key: row[key]
            for key in (
                "window_id", "event_id", "timestamp_ns",
                "decision_cycle", "ray_xyz",
            )
        }))
    configuration = frozen_configuration()
    seal = {
        "assay": ASSAY,
        "status": "PREDICTIONS_SEALED",
        "legacy_campaign_authority": False,
        "configuration": configuration,
        "configuration_sha256": hashlib.sha256(
            canonical_bytes(configuration)
        ).hexdigest(),
        "bindings": None,
        "binding_status": "UNBOUND",
        "candidate_failed_window_counts": {
            "RG3": 0, "DSPB": 0, "SO3_PLL": 0,
        },
        "technical_comparison_status": "NO_NATIVE_ERRORS_OBSERVED",
        "selection_status": "NOT_EVALUATED",
        "prediction_count": len(prediction_rows),
        "window_count": 1,
        "predictions_sha256": hashlib.sha256(prediction_bytes).hexdigest(),
        "windows_sha256": hashlib.sha256(window_bytes).hexdigest(),
        "query_sha256": query_digest.hexdigest(),
        "maximum_poses_per_window": 0,
        "retained_event_history": 0,
        "source_coverage_attested": False,
        "source_freeze_authority": "root_owned",
    }
    (output / "predictions.seal.json").write_bytes(canonical_bytes(seal))
    return seal


def _prediction(event_id: int, angles):
    methods = {
        "sensor_fixed": _method(angles[0]),
        "CAV": _method(angles[1]),
        "RG3": _method(angles[2], used=True),
        "DSPB": _method(angles[3]),
        "SO3_PLL": _method(angles[4], used=True),
    }
    assert tuple(methods) == METHODS
    return {
        "window_id": "w0",
        "event_id": event_id,
        "timestamp_ns": 50_000_000 + event_id,
        "decision_cycle": 10 + event_id,
        "ray_xyz": [1.0, 0.0, 0.0],
        "methods": methods,
    }


def _truth(event_id: int, stratum: str = "MID"):
    return {
        "window_id": "w0",
        "event_id": event_id,
        "q_xyzw": [0.0, 0.0, 0.0, 1.0],
        "stratum": stratum,
        "truth_kind": "synthetic_analytic",
    }


def _engine_window(extra_poses=()):
    events = [
        {
            "window_id": "w0", "event_id": 0, "timestamp_ns": 0,
            "decision_cycle": 0, "ray_xyz": [1.0, 0.0, 0.0],
        },
        {
            "window_id": "w0", "event_id": 1,
            "timestamp_ns": 50_000_000, "decision_cycle": 4,
            "ray_xyz": [1.0, 0.0, 0.0],
        },
    ]
    poses = [
        {
            "window_id": "w0", "pose_id": 0, "timestamp_ns": 1,
            "commit_cycle": 1, "q_xyzw": [0.0, 0.0, 0.0, 1.0],
        },
        {
            "window_id": "w0", "pose_id": 1, "timestamp_ns": 2,
            "commit_cycle": 2,
            "q_xyzw": [0.0, 0.0, math.sin(0.01), math.cos(0.01)],
        },
        *extra_poses,
    ]
    return Window("w0", 50_000_000, 50_000_010, events, poses)


class ComparatorContractTests(unittest.TestCase):
    def test_candidate_improvement_uses_cav_denominator_and_fallback_is_included(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "out"
            rows = [
                _prediction(0, (1.0, 0.5, 0.25, 0.5, 0.75)),
                _prediction(1, (1.0, 0.5, 0.25, 0.5, 0.75)),
            ]
            # DSPB is an explicit fallback in both rows. It remains in Q and
            # contributes exact CAV loss; it is not dropped from the metric.
            _write_scoring_fixture(output, rows)
            result = score(output, [_truth(0), _truth(1)])
        aggregate = result["aggregate"]
        self.assertEqual(aggregate["query_count"], 2)
        self.assertAlmostEqual(aggregate["CAV_vs_sensor_fixed"], 0.5)
        expected = {"RG3": 0.5, "DSPB": 0.0, "SO3_PLL": -0.5}
        for name, value in expected.items():
            self.assertAlmostEqual(aggregate["predictor_vs_CAV"][name], value)
        self.assertEqual(aggregate["candidate_used_counts"]["DSPB"], 0)
        self.assertIs(result["winner_selected"], False)
        self.assertIs(result["legacy_metric_equivalence"], False)

    def test_zero_cav_denominator_is_undefined_not_a_percentage(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "out"
            row = _prediction(0, (0.0, 0.0, 0.0, 0.0, 0.0))
            _write_scoring_fixture(output, [row])
            result = score(output, [_truth(0)])
        self.assertIsNone(result["aggregate"]["CAV_vs_sensor_fixed"])
        self.assertEqual(result["aggregate"]["predictor_vs_CAV"], {
            "RG3": None, "DSPB": None, "SO3_PLL": None,
        })

    def test_truth_must_match_every_serialized_query_exactly(self):
        truth_cases = ([], [_truth(1)], [_truth(0), _truth(1)])
        for truth in truth_cases:
            with self.subTest(truth=truth), tempfile.TemporaryDirectory() as directory:
                output = Path(directory) / "out"
                _write_scoring_fixture(
                    output, [_prediction(0, (1.0, 0.5, 0.25, 0.5, 0.75))]
                )
                with self.assertRaisesRegex(ReplayError, "truth|identity|extra"):
                    score(output, truth)

    def test_prediction_hash_is_checked_before_truth_iterator_is_touched(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "out"
            _write_scoring_fixture(
                output, [_prediction(0, (1.0, 0.5, 0.25, 0.5, 0.75))]
            )
            with (output / "predictions.jsonl").open("ab") as stream:
                stream.write(b" ")

            class ForbiddenTruth:
                def __iter__(self):
                    raise AssertionError(
                        "truth was touched before prediction verification"
                    )

            with self.assertRaisesRegex(ReplayError, "digest mismatch"):
                score(output, ForbiddenTruth())

    def test_query_digest_mutation_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "out"
            seal = _write_scoring_fixture(
                output, [_prediction(0, (1.0, 0.5, 0.25, 0.5, 0.75))]
            )
            seal["query_sha256"] = "0" * 64
            (output / "predictions.seal.json").write_bytes(canonical_bytes(seal))
            with self.assertRaisesRegex(ReplayError, "query|seal"):
                score(output, [_truth(0)])

    def test_rehashed_configuration_mutation_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "out"
            seal = _write_scoring_fixture(
                output, [_prediction(0, (1.0, 0.5, 0.25, 0.5, 0.75))]
            )
            seal["configuration"]["preroll_ns"] = 1
            seal["configuration_sha256"] = hashlib.sha256(
                canonical_bytes(seal["configuration"])
            ).hexdigest()
            (output / "predictions.seal.json").write_bytes(canonical_bytes(seal))
            with self.assertRaisesRegex(ReplayError, "configuration|preroll|seal"):
                score(output, [_truth(0)])

    def test_root_supplied_bindings_are_metadata_not_verified_external_evidence(self):
        bindings = {
            "source_sha256": {"fixture": "1" * 64},
            "implementation_sha256": {"fixture": "2" * 64},
            "protocol_sha256": "3" * 64,
        }
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "out"
            seal = predict([_engine_window()], output, bindings=bindings)
            rows = list(jsonl(output / "predictions.jsonl"))
            result = score(output, [_truth(rows[0]["event_id"])])
            self.assertEqual(seal["binding_status"], "ROOT_SUPPLIED")
            self.assertEqual(result["binding_status"], "ROOT_SUPPLIED")
            self.assertEqual(result["bindings"], bindings)
            self.assertIs(result["winner_selected"], False)
            self.assertEqual(result["selection_status"], "NOT_EVALUATED")
            self.assertFalse({
                "binding_verified", "external_evidence_verified",
                "promotion_authorized",
            }.intersection(result))

            changed = json.loads(
                (output / "predictions.seal.json").read_text(encoding="ascii")
            )
            changed["binding_status"] = "VERIFIED_EXTERNAL"
            (output / "predictions.seal.json").write_bytes(
                canonical_bytes(changed)
            )
            with self.assertRaisesRegex(ReplayError, "binding|status|seal"):
                score(output, [_truth(rows[0]["event_id"])])

    def test_same_edge_pose_is_invisible_to_every_method(self):
        base = list(WindowEngine(_engine_window()).rows())[0]
        same_edge_pose = {
            "window_id": "w0", "pose_id": 2, "timestamp_ns": 3,
            "commit_cycle": 4,
            "q_xyzw": [0.0, 0.0, math.sin(0.4), math.cos(0.4)],
        }
        with_same_edge = list(
            WindowEngine(_engine_window((same_edge_pose,))).rows()
        )[0]
        self.assertEqual(with_same_edge["methods"], base["methods"])

    def test_committed_future_measurement_fails_instead_of_leaking(self):
        future_measurement = {
            "window_id": "w0", "pose_id": 2,
            "timestamp_ns": 50_000_001, "commit_cycle": 3,
            "q_xyzw": [0.0, 0.0, math.sin(0.4), math.cos(0.4)],
        }
        with self.assertRaisesRegex(ReplayError, "future measurement"):
            list(WindowEngine(_engine_window((future_measurement,))).rows())

    def test_two_prediction_replays_are_byte_identical(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = root / "first"
            second = root / "second"
            seal_a = predict([_engine_window()], first)
            seal_b = predict([_engine_window()], second)
            self.assertEqual(
                (first / "predictions.jsonl").read_bytes(),
                (second / "predictions.jsonl").read_bytes(),
            )
            self.assertEqual(
                (first / "windows.jsonl").read_bytes(),
                (second / "windows.jsonl").read_bytes(),
            )
            self.assertEqual(seal_a, seal_b)


if __name__ == "__main__":
    unittest.main()
