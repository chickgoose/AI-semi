import hashlib
import json
import math
from pathlib import Path
import tempfile
import unittest

from benchmarks.redred_mc_wtb_pose_recovery import (
    PoseSample, RecoveryMode, normalize_quaternion_xyzw, recover_causal_cav, rotate_sensor_ray_to_world,
)
from benchmarks.redred_mc_wtb_predictor_stage3.dspb import DSPBModel, EventRecord, SuppliedPose
from benchmarks.redred_mc_wtb_predictor_stage3.so3_pll import SO3PLLModel, SO3PLLError
from benchmarks.redred_mc_wtb_predictor_stage3.rg3 import recover_rg3_cav
from benchmarks.redred_predictor_comparison_v1.continuous import (
    ContinuousReplay, ContinuousReplayError, write_replay,
)


def multiply(a, b):
    x, y, z, w = a
    X, Y, Z, W = b
    return (w*X+x*W+y*Z-z*Y, w*Y-x*Z+y*W+z*X,
            w*Z+x*Y-y*X+z*W, w*W-x*X-y*Y-z*Z)


def exponential(v):
    angle = math.hypot(*v)
    if angle == 0:
        return (0.0, 0.0, 0.0, 1.0)
    scale = math.sin(angle/2)/angle
    return (*tuple(x*scale for x in v), math.cos(angle/2))


def fixture(count=1200):
    """Six-second mechanism exercise, >4x old 256-pose window cap.

    Includes moving axes, stop/reversal, dropout gap, phase/near-pi jumps,
    flagged-invalid poses, sign-flipped equivalent quaternions, same-edge
    events and arbitrary equal-time cluster sizes (two here).
    """
    poses, events = [], []
    q = (0.0, 0.0, 0.0, 1.0)
    for i in range(count):
        ts = i*5_000_000 + (30_000_000 if i >= 600 else 0)
        if i:
            speed = 0.0 if 150 <= i < 190 else (-1.0 if 190 <= i < 250 else 1.0)
            step = (0.002*math.sin(i/21)*speed, 0.001*math.cos(i/17)*speed, 0.008*speed)
            if i == 400:
                step = (0.0, 0.0, math.radians(50))
            if i == 800:
                step = (0.0, 0.0, math.pi)
            q = multiply(q, exponential(step))
        poses.append({"pose_id": i, "timestamp_ns": ts, "commit_cycle": 10+i*100,
                      "q_xyzw": tuple(-v for v in q) if i % 3 == 0 else q,
                      "valid": i not in (300, 301)})
        for dt, dc in ((0, 0), (1000, 1), (1000, 1), (2_500_000, 20)):
            events.append({"window_id": "synthetic", "event_id": len(events),
                           "timestamp_ns": ts+dt, "decision_cycle": 10+i*100+dc,
                           "ray_xyz": (0.0, 0.0, 1.0)})
    return events, poses, poses[-1]["timestamp_ns"] + 5_000_000


def replay(events, poses, end, finalists=("DSPB", "SO3_PLL"), **kwargs):
    return ContinuousReplay("synthetic", iter(events), iter(poses), finalists=finalists,
                            start_ns=0, end_ns=end,
                            expected_event_count=kwargs.pop("expected_event_count", len(events)),
                            expected_pose_count=kwargs.pop("expected_pose_count", len(poses)), **kwargs)


def numeric_epoch(state):
    if state is None:
        return None
    # Only excluded fields are explicitly non-equivalent ancestral provenance.
    out = dict(state)
    out["expert_functions"] = [
        {key: value for key, value in function.items()
         if key not in ("source_pose_ids", "source_timestamps_ns", "source_commit_cycles")}
        for function in state["expert_functions"]]
    return out


class ContinuousTests(unittest.TestCase):
    def test_long_stream_matches_independent_unpruned_native_models(self):
        from dataclasses import asdict

        events, poses, end = fixture()
        bounded = replay(events, poses, end)
        # Independent unpruned oracle uses native constructors, full history,
        # and its own chronological merge, not ContinuousReplay subclasses.
        dspb, pll, history = DSPBModel(), SO3PLLModel(), []
        pose_index = event_index = 0
        second_total = 0
        seconds = []
        saw_guard = saw_relock = False
        was_unlocked_after_fault = False

        def oracle_commit(pose):
            # Match the documented normalized production inputs before calling
            # either native model; normalization itself is not retention.
            quaternion = normalize_quaternion_xyzw(pose["q_xyzw"])
            if pose["valid"]:
                history.append(PoseSample(pose["timestamp_ns"], pose["commit_cycle"], quaternion))
            dr = dspb.commit_pose(SuppliedPose(pose["pose_id"], pose["timestamp_ns"],
                pose["commit_cycle"], quaternion, value_valid=pose["valid"]))
            pr = pll.commit_pose(pose["pose_id"], pose["timestamp_ns"], pose["commit_cycle"],
                                 quaternion, valid=pose["valid"])
            return dr, pr

        # Expected commit order is built independently by comparing source
        # commit cycles with each event edge; tail commits are not omitted.
        expected_order = []
        p = 0
        for event in events:
            while p < len(poses) and poses[p]["commit_cycle"] < event["decision_cycle"]:
                expected_order.append(("pose", p))
                p += 1
            expected_order.append(("prediction", event["event_id"]))
        expected_order.extend(("pose", i) for i in range(p, len(poses)))
        order_index = 0

        for record in bounded.records():
            if record["kind"] == "second":
                seconds.append(record["second_index"])
                second_total += record["event_count"]
                for counts in record["methods"].values():
                    self.assertEqual(sum(counts.values()), record["event_count"])
                continue
            expected_kind, expected_index = expected_order[order_index]
            order_index += 1
            self.assertEqual(record["kind"], expected_kind)
            if record["kind"] == "pose":
                self.assertEqual(record["pose_id"], expected_index)
                dr, pr = oracle_commit(poses[pose_index])
                pose_index += 1
                self.assertEqual(record["transitions"]["SO3_PLL"]["receipt"], asdict(pr))
                self.assertEqual(record["transitions"]["SO3_PLL"]["state"], asdict(pll.current_state))
                self.assertEqual(numeric_epoch(record["transitions"]["DSPB"]["state"]),
                                 numeric_epoch(asdict(dspb.pending_state)))
                if pr.update_kind == "unlock_reset":
                    saw_guard = was_unlocked_after_fault = True
                if was_unlocked_after_fault and pr.locked_after:
                    saw_relock = True
            else:
                event = events[event_index]
                event_index += 1
                self.assertEqual(record["event_id"], expected_index)
                ts, cycle = event["timestamp_ns"], event["decision_cycle"]
                baseline = recover_causal_cav(history, ts, cycle)
                self.assertEqual(record["methods"]["CAV"]["q_xyzw"], baseline.quaternion_xyzw)
                dd = dspb.predict_event(EventRecord(event["event_id"], ts, cycle-1, cycle))
                pd = pll.predict(ts, cycle)
                for name, native, q in (("DSPB", dd, dd.output_quaternion_xyzw),
                                        ("SO3_PLL", pd, pd.quaternion_xyzw)):
                    actual = record["methods"][name]
                    used = native.candidate_used and baseline.mode is RecoveryMode.CAV
                    self.assertEqual(actual["candidate_used"], used)
                    expected_q = q if used else baseline.quaternion_xyzw
                    self.assertEqual(actual["q_xyzw"], expected_q)
                    self.assertEqual(actual["state_version"], native.state_version)
                    expected_ray = event["ray_xyz"] if expected_q is None else rotate_sensor_ray_to_world(
                        expected_q, event["ray_xyz"])
                    self.assertEqual(actual["world_ray"], expected_ray)
                self.assertEqual(record["methods"]["DSPB"]["selected_expert_id"], dd.selected_expert_id)
                self.assertLessEqual(len(bounded.models["DSPB"]._valid_poses), 3)
                self.assertLessEqual(len(bounded.models["SO3_PLL"]._states), 2)
                self.assertEqual(bounded.models["DSPB"]._event_decisions, ())
                self.assertEqual(bounded.models["DSPB"]._seen_event_ids, set())
        summary = bounded.summary()
        self.assertEqual(summary["candidate_errors"], {})
        self.assertEqual(summary["event_count"], len(events))
        self.assertEqual(summary["committed_pose_count"], len(poses))
        self.assertEqual(summary["reset_count"], 1)
        self.assertEqual(second_total, len(events))
        self.assertEqual(seconds, list(range(math.ceil(end / 1_000_000_000))))
        self.assertTrue(saw_guard and saw_relock)
        self.assertEqual(summary["maximum_retained"], {
            "baseline_poses": 3, "DSPB_poses": 3, "DSPB_function_sources": 3,
            "PLL_poses": 3, "PLL_states": 2})
        # Oracle actually remained unpruned throughout the differential.
        self.assertEqual(len(dspb._event_decisions), len(events))
        self.assertEqual(len(pll._states), len(poses)-2)

    def test_same_edge_cluster_and_tail_poses(self):
        events, poses, end = fixture(12)
        events = events[:12]  # remaining nine poses must still commit at EOF
        model = replay(events, poses, end)
        records = list(model.records())
        predictions = [r for r in records if r["kind"] == "prediction"]
        self.assertEqual(len([r for r in records if r["kind"] == "pose"]), 12)
        self.assertEqual(model.models["SO3_PLL"].current_state.anchor_pose_id, 11)
        self.assertEqual(predictions[1]["methods"], predictions[2]["methods"])
        for i in range(0, len(predictions), 4):
            expected_version = None if i == 0 else i//4-1
            self.assertEqual(predictions[i]["methods"]["SO3_PLL"]["state_version"], expected_version)

    def test_no_reset_at_seconds_and_empty_seconds_are_emitted(self):
        events, poses, _ = fixture(4)
        model = replay(events, poses, 3_000_000_000, finalists=("SO3_PLL",))
        records = list(model.records())
        seconds = [r for r in records if r["kind"] == "second"]
        self.assertEqual([r["event_count"] for r in seconds], [16, 0, 0])
        self.assertEqual(model.models["SO3_PLL"].current_state.state_version, 3)
        self.assertEqual(model.summary()["reset_count"], 1)

    def test_bad_order_future_pose_and_missing_source_fail_closed(self):
        events, poses, end = fixture(4)
        cases = [
            (events[:2]+[dict(events[2], event_id=events[1]["event_id"])]+events[3:], poses, {}),
            (events[:2]+[dict(events[2], decision_cycle=12)]+events[3:], poses, {}),
            (events, [dict(poses[0], timestamp_ns=2000, commit_cycle=0)]+poses[1:], {}),
            (events, poses, {"expected_event_count": len(events)+1}),
            (events, poses, {"expected_pose_count": len(poses)+1}),
            (events, [poses[0], dict(poses[1], pose_id=0)]+poses[2:], {}),
            ([dict(events[0], truth=1)]+events[1:], poses, {}),
        ]
        for ev, po, args in cases:
            with self.subTest(args=args, first_event=ev[0]):
                model = replay(ev, po, end, **args)
                with self.assertRaises(ContinuousReplayError):
                    list(model.records())
                with self.assertRaises(ContinuousReplayError):
                    model.summary()

    def test_finalist_limit_and_single_use(self):
        events, poses, end = fixture(4)
        for finalists in ((), ("UNKNOWN",), ("DSPB", "DSPB"), ("DSPB", "SO3_PLL", "RG3")):
            with self.assertRaises(ContinuousReplayError):
                replay(events, poses, end, finalists=finalists)
        model = replay(events, poses, end)
        list(model.records())
        with self.assertRaises(ContinuousReplayError):
            list(model.records())

    def test_rg3_continuity_matches_unpruned_history(self):
        events, poses, end = fixture(700)
        model = replay(events, poses, end, finalists=("RG3",))
        history = []
        count = 0
        for record in model.records():
            if record["kind"] == "pose" and record["valid"]:
                history.append(PoseSample(record["timestamp_ns"], record["commit_cycle"], record["q_xyzw"]))
            elif record["kind"] == "prediction":
                native = recover_rg3_cav(history, record["timestamp_ns"], record["decision_cycle"])
                actual = record["methods"]["RG3"]
                self.assertEqual(actual["q_xyzw"], native.quaternion_xyzw)
                self.assertEqual(actual["candidate_used"], native.candidate_used)
                self.assertIsNone(actual["native_locked"])
                self.assertEqual(set(record["methods"]), {"sensor_fixed", "CAV", "RG3"})
                count += 1
        self.assertEqual(count, len(events))
        self.assertEqual(model.summary()["candidate_errors"], {})
        self.assertEqual(model.summary()["maximum_retained"]["baseline_poses"], 3)

    def test_seal_is_eof_only_and_failed_attempt_is_preserved(self):
        events, poses, end = fixture(4)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/"all.jsonl"
            seal = write_replay(replay(events, poses, end), path)
            self.assertEqual(seal["output_sha256"], hashlib.sha256(path.read_bytes()).hexdigest())
            self.assertEqual(seal["event_count"], len(events))
            self.assertIn("HOLD", seal["stability_verdict"])
            self.assertFalse(seal["source_coverage_attested"])
            with self.assertRaises(ContinuousReplayError):
                write_replay(replay(events, poses, end), path)
            failed = Path(directory)/"failed.jsonl"
            with self.assertRaises(ContinuousReplayError):
                write_replay(replay(events, poses, end, expected_event_count=17), failed)
            self.assertTrue(failed.exists())
            self.assertFalse(Path(str(failed)+".seal.json").exists())
            receipt = json.loads(Path(str(failed)+".failed.json").read_text())
            self.assertEqual(receipt["status"], "FAILED")

    def test_native_exception_keeps_every_event_on_exact_baseline(self):
        from unittest.mock import patch

        events, poses, end = fixture(5)
        model = replay(events, poses, end, finalists=("SO3_PLL",))
        with patch.object(model.models["SO3_PLL"], "predict", side_effect=SO3PLLError("injected failure")):
            records = list(model.records())
        predictions = [r for r in records if r["kind"] == "prediction"]
        self.assertEqual([r["event_id"] for r in predictions], [r["event_id"] for r in events])
        for record in predictions:
            self.assertEqual(record["methods"]["SO3_PLL"]["q_xyzw"], record["methods"]["CAV"]["q_xyzw"])
            self.assertFalse(record["methods"]["SO3_PLL"]["candidate_used"])
        self.assertIn("SO3_PLL", model.summary()["candidate_errors"])


if __name__ == "__main__":
    unittest.main()

