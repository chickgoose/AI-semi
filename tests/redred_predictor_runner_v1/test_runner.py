import json
import hashlib
import math
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from contextlib import redirect_stdout
from io import StringIO

from benchmarks.redred_predictor_comparison_v1.engine import ReplayError, Window, WindowEngine, canonical_bytes
from benchmarks.redred_predictor_comparison_v1.runner import predict, jsonl, main
from benchmarks.redred_predictor_comparison_v1.metrics import score
from benchmarks.redred_mc_wtb_predictor_stage3.dspb import DSPBError, DSPBModel, EventRecord, SuppliedPose
from benchmarks.redred_mc_wtb_predictor_stage3.so3_pll import SO3PLLModel


def q(timestamp):
    angle = timestamp * 1e-9 * 2.0
    return (0.0, 0.0, math.sin(angle / 2), math.cos(angle / 2))


def fixture(window_id="w", n=70):
    poses = [{"timestamp_ns": i * 1_000_000, "commit_cycle": i * 10,
              "pose_id": i, "q_xyzw": q(i * 1_000_000)} for i in range(n)]
    events = [{"window_id": window_id, "event_id": i,
               "timestamp_ns": i * 1_000_000 + 200_000, "decision_cycle": i * 10 + 2,
               "ray_xyz": (1.0, 0.0, 0.0)} for i in range(n)]
    return Window(window_id, 50_000_000, n * 1_000_000, iter(events), iter(poses))


def truth(rows):
    return ({"window_id": row["window_id"], "event_id": row["event_id"],
             "q_xyzw": q(row["timestamp_ns"]), "truth_kind": "synthetic_analytic"} for row in rows)


class RunnerTests(unittest.TestCase):
    def test_smoke_sealed_then_scored_same_q(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "run"
            seal = predict(iter([fixture()]), out)
            self.assertEqual(seal["prediction_count"], 20)
            rows = list(jsonl(out / "predictions.jsonl"))
            result = score(out, truth(rows))
            self.assertEqual(result["aggregate"]["query_count"], 20)
            self.assertEqual(result["assay"], "NEW_DEVELOPMENT_V1")
            self.assertFalse(result["winner_selected"])
            self.assertLess(result["aggregate"]["mean_angular_error_rad"]["CAV"], 1e-12)
            self.assertEqual(set(rows[0]["methods"]), {"CAV", "sensor_fixed", "RG3", "DSPB", "SO3_PLL"})

    def test_native_differential_and_bounded_event_retention(self):
        # Compare every query to native unpruned DSPB/PLL with identical commits.
        engine = WindowEngine(fixture())
        rows = list(engine.rows())
        dspb, pll = DSPBModel(), SO3PLLModel()
        expected = {}
        for i in range(70):
            ts, cycle = i * 1_000_000, i * 10
            dspb.commit_pose(SuppliedPose(i, ts, cycle, q(ts)))
            pll.commit_pose(i, ts, cycle, q(ts))
            d = dspb.predict_event(EventRecord(i, ts + 200_000, cycle + 1, cycle + 2))
            p = pll.predict(ts + 200_000, cycle + 2)
            expected[i] = (d, p)
        for row in rows:
            d, p = expected[row["event_id"]]
            for name, native_q, used in (("DSPB", d.output_quaternion_xyzw, d.candidate_used),
                                         ("SO3_PLL", p.quaternion_xyzw, p.candidate_used)):
                actual = row["methods"][name]
                self.assertEqual(actual["candidate_used"], used)
                for left, right in zip(actual["q_xyzw"], native_q):
                    self.assertAlmostEqual(left, right, places=14)
        self.assertEqual(engine.dspb.event_decisions, ())
        self.assertEqual(engine.dspb._seen_event_ids, set())
        self.assertEqual(engine.dspb.pose_receipts, ())
        self.assertEqual(engine.pll.update_receipts, ())
        self.assertLessEqual(len(engine.pll._states), 256)

    def test_same_edge_hidden_and_equal_timestamp_state(self):
        pose = {"timestamp_ns": 50_000_000, "commit_cycle": 7, "q_xyzw": q(50_000_000)}
        events = [{"window_id": "w", "event_id": i, "timestamp_ns": 50_000_000,
                   "decision_cycle": 7, "ray_xyz": (1, 0, 0)} for i in range(2)]
        rows = list(WindowEngine(Window("w", 50_000_000, 51_000_000, events, [pose])).rows())
        self.assertEqual(rows[0]["methods"], rows[1]["methods"])
        self.assertIsNone(rows[0]["methods"]["CAV"]["q_xyzw"])

    def test_reset_deterministic_across_windows(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "one"
            predict([fixture("a"), fixture("b")], out)
            rows = list(jsonl(out / "predictions.jsonl"))
            self.assertEqual([r["methods"] for r in rows[:20]], [r["methods"] for r in rows[20:]])
            out2 = Path(tmp) / "two"
            predict([fixture("a"), fixture("b")], out2)
            self.assertEqual((out / "predictions.jsonl").read_bytes(), (out2 / "predictions.jsonl").read_bytes())

    def test_mutation_rejected_before_truth_iterator(self):
        class ForbiddenTruth:
            def __iter__(self):
                raise AssertionError("truth touched before seal verification")
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "run"
            predict([fixture()], out)
            with (out / "predictions.jsonl").open("ab") as target:
                target.write(b" ")
            with self.assertRaisesRegex(ReplayError, "digest mismatch"):
                score(out, ForbiddenTruth())

    def test_truth_cannot_enter_production(self):
        window = fixture()
        events = list(window.events)
        events[0]["truth_q_xyzw"] = (0, 0, 0, 1)
        window.events = events
        with self.assertRaisesRegex(ReplayError, "allowlist"):
            list(WindowEngine(window).rows())

    def test_query_digest_mutation_rejected_before_truth(self):
        class ForbiddenTruth:
            def __iter__(self):
                raise AssertionError("truth must stay closed")
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "run"
            predict([fixture()], out)
            path = out / "predictions.seal.json"
            seal = json.loads(path.read_text())
            seal["query_sha256"] = "0" * 64
            path.write_text(json.dumps(seal))
            with self.assertRaisesRegex(ReplayError, "query digest"):
                score(out, ForbiddenTruth())

    def test_native_error_retains_q_but_holds_selection(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "run"
            with patch.object(DSPBModel, "predict_event", side_effect=DSPBError("injected_native_failure")):
                seal = predict([fixture()], out)
            rows = list(jsonl(out / "predictions.jsonl"))
            result = score(out, truth(rows))
            self.assertEqual(len(rows), 20)
            self.assertEqual(seal["candidate_failed_window_counts"]["DSPB"], 1)
            self.assertEqual(result["selection_status"], "HOLD_CANDIDATE_ERRORS")
            self.assertTrue(all(row["methods"]["DSPB"]["q_xyzw"] == row["methods"]["CAV"]["q_xyzw"] for row in rows))

    def test_rehashed_configuration_mutations_rejected_before_truth(self):
        class ForbiddenTruth:
            def __iter__(self):
                raise AssertionError("truth touched before exact frozen-default validation")
        mutations = {
            "changed_candidate_gain": lambda c: c["DSPB"].update(ewma_rate_alpha=0.5),
            "changed_preroll": lambda c: c.update(preroll_ns=40_000_000),
            "changed_numeric_type": lambda c: c["CAV"].update(max_horizon_ns=5_000_000.0),
            "extra_configuration_field": lambda c: c.update(unfrozen_option=True),
            "missing_configuration_field": lambda c: c.pop("candidate_gate"),
        }
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "run"
            predict([fixture()], out)
            path = out / "predictions.seal.json"
            original = path.read_text()
            for name, mutate in mutations.items():
                with self.subTest(mutation=name):
                    seal = json.loads(original)
                    mutate(seal["configuration"])
                    seal["configuration_sha256"] = hashlib.sha256(
                        canonical_bytes(seal["configuration"])).hexdigest()
                    path.write_text(json.dumps(seal))
                    with self.assertRaisesRegex(ReplayError, "exact frozen defaults"):
                        score(out, ForbiddenTruth())

    def test_resource_cap_aborts_without_seal(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "run"
            with self.assertRaisesRegex(ReplayError, "resource limit"):
                predict([fixture(n=258)], out)
            self.assertFalse((out / "predictions.seal.json").exists())

    def test_future_measurement_rejected(self):
        event = {"window_id": "w", "event_id": 0, "timestamp_ns": 50_000_000,
                 "decision_cycle": 10, "ray_xyz": (1, 0, 0)}
        pose = {"timestamp_ns": 50_500_000, "commit_cycle": 1, "q_xyzw": q(50_500_000)}
        with self.assertRaisesRegex(ReplayError, "future measurement"):
            list(WindowEngine(Window("w", 50_000_000, 51_000_000, [event], [pose])).rows())

    def test_no_pose_fallback_and_zero_denominator(self):
        event = {"window_id": "w", "event_id": 0, "timestamp_ns": 50_000_000,
                 "decision_cycle": 10, "ray_xyz": (1, 0, 0)}
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "run"
            predict([Window("w", 50_000_000, 51_000_000, [event], [])], out)
            result = score(out, [{"window_id": "w", "event_id": 0, "q_xyzw": (0, 0, 0, 1),
                                  "truth_kind": "synthetic_analytic"}])
            self.assertIsNone(result["aggregate"]["CAV_vs_sensor_fixed"])
            self.assertEqual(result["aggregate"]["strict_worse_fraction"]["CAV"]["RG3"], 0)
            self.assertEqual(result["aggregate"]["tie_counting_waste_fraction"]["CAV"]["RG3"], 1)

    def test_truth_cardinality_and_query_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "run"
            predict([fixture()], out)
            with self.assertRaisesRegex(ReplayError, "truth missing"):
                score(out, [])
            rows = list(jsonl(out / "predictions.jsonl"))
            labels = list(truth(rows))
            labels[0]["event_id"] = 999
            with self.assertRaisesRegex(ReplayError, "identity"):
                score(out, labels)

    def test_cli_predict_and_score_with_normalized_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            window = fixture()
            for filename, rows in (("events.jsonl", window.events), ("poses.jsonl", window.poses)):
                with (base / filename).open("w") as target:
                    for row in rows:
                        target.write(json.dumps(row) + "\n")
            manifest = {"window_id": "w", "query_start_ns": 50_000_000,
                        "query_end_ns": 70_000_000, "events_path": "events.jsonl",
                        "poses_path": "poses.jsonl"}
            (base / "manifest.jsonl").write_text(json.dumps(manifest) + "\n")
            out = base / "output"
            with redirect_stdout(StringIO()):
                main(["predict", "--manifest", str(base / "manifest.jsonl"), "--output", str(out)])
            rows = list(jsonl(out / "predictions.jsonl"))
            with (base / "truth.jsonl").open("w") as target:
                for row in truth(rows):
                    target.write(json.dumps(row) + "\n")
            with redirect_stdout(StringIO()):
                main(["score", "--output", str(out), "--truth", str(base / "truth.jsonl")])
            self.assertEqual(json.loads((out / "scores.json").read_text())["aggregate"]["query_count"], 20)

    def test_duplicate_query_and_window_rejected(self):
        window = fixture()
        events = list(window.events)
        events[1]["event_id"] = events[0]["event_id"]
        window.events = events
        with self.assertRaisesRegex(ReplayError, "IDs must increase"):
            list(WindowEngine(window).rows())
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "duplicate"
            with self.assertRaisesRegex(ReplayError, "duplicate window_id"):
                predict([fixture(), fixture()], out)
            self.assertFalse((out / "predictions.seal.json").exists())

    def test_equal_window_statistics_differ_from_pooled(self):
        def one_window(name, rays):
            return Window(name, 50_000_000, 51_000_000,
                          [{"window_id": name, "event_id": i, "timestamp_ns": 50_000_000,
                            "decision_cycle": 1, "ray_xyz": ray} for i, ray in enumerate(rays)], [])
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "run"
            predict([one_window("a", [(1, 0, 0)]), one_window("b", [(0, 0, 1)] * 3)], out)
            rows = list(jsonl(out / "predictions.jsonl"))
            result = score(out, truth(rows))
            self.assertAlmostEqual(result["aggregate"]["mean_angular_error_rad"]["CAV"], 0.025)
            self.assertAlmostEqual(result["equal_window"]["mean_of_window_mean_angular_error_rad"]["CAV"], 0.05)


if __name__ == "__main__":
    unittest.main()
