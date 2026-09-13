from __future__ import annotations

from collections import Counter
from copy import deepcopy
import math
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from benchmarks.redred_mc_wtb_predictor_stage3.dspb import (
    DSPBError,
    DSPBModel,
    EventRecord,
    SuppliedPose,
)
from benchmarks.redred_predictor_comparison_v1.engine import (
    ReplayError,
    Window,
    WindowEngine,
)
from benchmarks.redred_predictor_comparison_v1.runner import predict


def _q(timestamp_ns):
    angle = 2.0 * timestamp_ns * 1.0e-9
    return (0.0, 0.0, math.sin(0.5 * angle), math.cos(0.5 * angle))


def _event(window_id, event_id, timestamp_ns, decision_cycle):
    return {
        "window_id": window_id,
        "event_id": event_id,
        "timestamp_ns": timestamp_ns,
        "decision_cycle": decision_cycle,
        "ray_xyz": (1.0, 0.01 * ((event_id % 5) - 2), 0.02),
    }


def _records(window_id="differential"):
    pose_points = (
        (0, 0),
        (1_000_000, 2),
        (10_000_000, 10),
        (20_000_000, 20),
        (30_000_000, 30),
        (40_000_000, 40),
        (45_000_000, 45),
        (49_000_000, 49),
        (52_000_000, 52),
    )
    poses = [
        {
            "window_id": window_id,
            "pose_id": pose_id,
            "timestamp_ns": timestamp_ns,
            "commit_cycle": commit_cycle,
            "q_xyzw": _q(timestamp_ns),
        }
        for pose_id, (timestamp_ns, commit_cycle) in enumerate(pose_points)
    ]
    warmup_edges = (
        (0, 0),
        (100, 1),
        (1_000_000, 2),
        (1_000_100, 3),
        (10_000_000, 10),
        (10_000_000, 10),
        (10_000_100, 11),
        (20_000_000, 20),
        (20_000_100, 21),
        (30_000_000, 30),
        (30_000_100, 31),
        (40_000_000, 40),
        (40_000_100, 41),
        (45_000_000, 45),
        (45_000_100, 46),
        (49_000_000, 49),
        (49_000_100, 50),
    )
    events = [
        _event(window_id, event_id, timestamp_ns, decision_cycle)
        for event_id, (timestamp_ns, decision_cycle) in enumerate(warmup_edges)
    ]
    events.extend(
        _event(window_id, len(events) + offset, timestamp_ns, decision_cycle)
        for offset, (timestamp_ns, decision_cycle) in enumerate((
            (50_000_000, 51),
            (51_000_000, 52),
            (52_000_000, 52),
            (53_000_000, 53),
        ))
    )
    return events, poses


def _window(window_id="differential", *, events=None, poses=None):
    default_events, default_poses = _records(window_id)
    return Window(
        window_id,
        50_000_000,
        54_000_000,
        deepcopy(default_events if events is None else events),
        deepcopy(default_poses if poses is None else poses),
    )


def _model_projection(model):
    return {
        "published": model.published_state,
        "pending": model.pending_state,
        "valid_poses": tuple(model._valid_poses),
        "seen_pose_ids": frozenset(model._seen_pose_ids),
        "seen_event_ids": frozenset(model._seen_event_ids),
        "last_pose_commit_cycle": model._last_pose_commit_cycle,
        "last_stream_cycle": model._last_stream_cycle,
        "last_event_timestamp_ns": model._last_event_timestamp_ns,
    }


def _engine_projection(engine):
    return {
        "poses": tuple(engine.poses),
        "disabled": dict(engine.disabled),
        "dspb": _model_projection(engine.dspb),
        "dspb_pose_receipts": tuple(engine.dspb.pose_receipts),
        "dspb_event_decisions": tuple(engine.dspb.event_decisions),
        "pll_poses": engine.pll.pose_history,
        "pll_pose_ids": tuple(engine.pll._pose_ids),
        "pll_states": engine.pll.state_versions,
        "pll_receipts": engine.pll.update_receipts,
        "counts": (engine.pose_count, engine.event_count, engine.query_count),
        "last_pose": engine.last_pose,
        "last_event": engine.last_event,
        "normalized_input_sha256": engine.input_hash.hexdigest(),
    }


def _route_counts(rows):
    return Counter(
        (
            name,
            method["route"],
            method["candidate_used"],
            method["reason"],
        )
        for row in rows
        for name, method in row["methods"].items()
    )


class FullWarmupReference(WindowEngine):
    """The pre-optimization behavior: compute and discard every warmup row."""

    def _advance_warmup_event(self, event):
        self._predict(event)


class BoundaryFastEngine(WindowEngine):
    def __init__(self, window):
        super().__init__(window)
        self.query_boundary = None

    def _predict(self, event):
        if self.query_boundary is None:
            self.query_boundary = deepcopy(_engine_projection(self))
        return super()._predict(event)


class BoundaryFullEngine(FullWarmupReference):
    def __init__(self, window):
        super().__init__(window)
        self.query_boundary = None

    def _predict(self, event):
        if (
            self.query_boundary is None
            and event["timestamp_ns"] >= self.window.query_start_ns
        ):
            self.query_boundary = deepcopy(_engine_projection(self))
        return super()._predict(event)


class CountedFastEngine(WindowEngine):
    def __init__(self, window):
        super().__init__(window)
        self.full_prediction_calls = 0
        self.lightweight_warmup_calls = 0

    def _predict(self, event):
        self.full_prediction_calls += 1
        return super()._predict(event)

    def _advance_warmup_event(self, event):
        self.lightweight_warmup_calls += 1
        return super()._advance_warmup_event(event)


def _run(engine_type, window):
    engine = engine_type(window)
    rows = tuple(engine.rows())
    return engine, rows, engine.summary()


def _rejection(engine_type, window):
    try:
        tuple(engine_type(window).rows())
    except Exception as exc:
        return type(exc), str(exc)
    return None


class NativeLightweightAdvanceTests(unittest.TestCase):
    def test_same_edge_hidden_next_edge_published_and_next_query_exact(self):
        full = DSPBModel()
        fast = DSPBModel()
        supplied = SuppliedPose(0, 10_000_000, 7, _q(10_000_000))
        self.assertEqual(
            full.commit_pose(supplied).to_mapping(),
            fast.commit_pose(supplied).to_mapping(),
        )

        same_edge = EventRecord(10, 10_000_000, 6, 7)
        full_same = full.predict_event(same_edge)
        fast.advance_event_without_prediction(same_edge)
        self.assertEqual(full_same.state_version, 0)
        self.assertEqual(full.published_state.state_version, 0)
        self.assertEqual(fast.published_state.state_version, 0)
        self.assertEqual(full.pending_state.state_version, 1)
        self.assertEqual(fast.pending_state.state_version, 1)
        self.assertEqual(_model_projection(full), _model_projection(fast))

        next_edge = EventRecord(11, 10_000_000, 7, 8)
        full_next = full.predict_event(next_edge)
        fast.advance_event_without_prediction(next_edge)
        self.assertEqual(full_next.state_version, 1)
        self.assertEqual(full.published_state.state_version, 1)
        self.assertEqual(fast.published_state.state_version, 1)
        self.assertIsNone(full.pending_state)
        self.assertIsNone(fast.pending_state)
        self.assertEqual(_model_projection(full), _model_projection(fast))

        query = EventRecord(12, 10_500_000, 8, 9)
        self.assertEqual(
            full.predict_event(query).to_mapping(),
            fast.predict_event(query).to_mapping(),
        )

    def test_lightweight_path_omits_prediction_geometry_and_credits(self):
        model = DSPBModel()
        model.commit_pose(SuppliedPose(0, 0, 0, _q(0)))
        credits = model.pending_state.credits
        functions = model.pending_state.expert_functions
        with patch.object(
            model,
            "_predict_from_state",
            side_effect=AssertionError("warmup forecast must not run"),
        ):
            model.advance_event_without_prediction(EventRecord(0, 1, 1, 2))
        self.assertEqual(model.published_state.credits, credits)
        self.assertEqual(model.published_state.expert_functions, functions)
        self.assertEqual(model.event_decisions, ())

    def test_native_rejections_and_failed_call_atomicity_match(self):
        cases = (
            ("duplicate", EventRecord(0, 10, 9, 10), "exact-once"),
            ("timestamp regression", EventRecord(1, 9, 10, 11), "timestamps"),
            ("cycle regression", EventRecord(1, 11, 8, 9), "cycles"),
        )
        for label, invalid, message in cases:
            with self.subTest(label=label):
                full, fast = DSPBModel(), DSPBModel()
                initial = EventRecord(0, 10, 9, 10)
                full.predict_event(initial)
                fast.advance_event_without_prediction(initial)
                full_before = deepcopy(_model_projection(full))
                fast_before = deepcopy(_model_projection(fast))
                with self.assertRaisesRegex(DSPBError, message) as full_error:
                    full.predict_event(invalid)
                with self.assertRaisesRegex(DSPBError, message) as fast_error:
                    fast.advance_event_without_prediction(invalid)
                self.assertEqual(str(full_error.exception), str(fast_error.exception))
                self.assertEqual(full_before, _model_projection(full))
                self.assertEqual(fast_before, _model_projection(fast))
                self.assertEqual(_model_projection(full), _model_projection(fast))


class EngineWarmupDifferentialTests(unittest.TestCase):
    def test_every_warmup_prefix_has_exact_boundary_query_and_hash(self):
        all_events, poses = _records("prefix")
        warmup = [row for row in all_events if row["timestamp_ns"] < 50_000_000]
        first_query = next(
            row for row in all_events if row["timestamp_ns"] >= 50_000_000
        )
        for length in range(len(warmup) + 1):
            with self.subTest(warmup_prefix_length=length):
                events = warmup[:length] + [first_query]
                full, full_rows, full_summary = _run(
                    BoundaryFullEngine,
                    _window("prefix", events=events, poses=poses),
                )
                fast, fast_rows, fast_summary = _run(
                    BoundaryFastEngine,
                    _window("prefix", events=events, poses=poses),
                )
                self.assertEqual(fast.query_boundary, full.query_boundary)
                self.assertEqual(fast_rows, full_rows)
                self.assertEqual(fast_summary, full_summary)
                self.assertEqual(_engine_projection(fast), _engine_projection(full))

    def test_full_window_outputs_state_hash_and_fallback_counts_are_exact(self):
        full, full_rows, full_summary = _run(
            BoundaryFullEngine, _window("complete")
        )
        fast, fast_rows, fast_summary = _run(
            BoundaryFastEngine, _window("complete")
        )
        self.assertEqual(fast_rows, full_rows)
        self.assertEqual(_route_counts(fast_rows), _route_counts(full_rows))
        self.assertEqual(fast_summary, full_summary)
        self.assertEqual(
            fast_summary["normalized_input_sha256"],
            full_summary["normalized_input_sha256"],
        )
        self.assertEqual(fast.query_boundary, full.query_boundary)
        self.assertEqual(_engine_projection(fast), _engine_projection(full))
        self.assertEqual(fast_summary["candidate_errors"], {})

    def test_only_query_events_run_full_prediction(self):
        engine, rows, summary = _run(CountedFastEngine, _window("calls"))
        self.assertEqual(engine.full_prediction_calls, summary["query_count"])
        self.assertEqual(
            engine.lightweight_warmup_calls, summary["warmup_event_count"]
        )
        self.assertEqual(len(rows), summary["query_count"])
        self.assertGreater(summary["warmup_event_count"], 0)

    def test_rejected_warmup_inputs_match_full_reference(self):
        def mutation(label, change):
            events, poses = _records("rejected")
            change(events, poses)
            return label, events, poses

        cases = (
            mutation("duplicate ID", lambda events, poses:
                     events[2].__setitem__("event_id", events[1]["event_id"])),
            mutation("cycle regression", lambda events, poses:
                     events[2].__setitem__("decision_cycle", 0)),
            mutation("unequal equal-time cycle", lambda events, poses:
                     events[5].__setitem__("decision_cycle", 11)),
            mutation("nonfinite ray", lambda events, poses:
                     events[1].__setitem__("ray_xyz", (math.nan, 0.0, 1.0))),
            mutation("wrong event window", lambda events, poses:
                     events[1].__setitem__("window_id", "wrong")),
            mutation("pose commit regression", lambda events, poses:
                     poses[2].__setitem__("commit_cycle", poses[1]["commit_cycle"])),
            mutation("wrong pose window", lambda events, poses:
                     poses[1].__setitem__("window_id", "wrong")),
            mutation("future measurement", lambda events, poses:
                     (poses[0].__setitem__("timestamp_ns", 500),
                      poses[0].__setitem__("commit_cycle", 0))),
        )
        for label, events, poses in cases:
            with self.subTest(label=label):
                full = _rejection(
                    FullWarmupReference,
                    _window("rejected", events=events, poses=poses),
                )
                fast = _rejection(
                    WindowEngine,
                    _window("rejected", events=events, poses=poses),
                )
                self.assertIsNotNone(full)
                self.assertEqual(fast, full)

    def test_warmup_native_error_has_exact_fallback_and_error_counts(self):
        target_id = 6
        original_predict = DSPBModel.predict_event
        original_advance = DSPBModel.advance_event_without_prediction

        def failing_predict(model, event):
            if event.event_id == target_id:
                raise DSPBError("injected_warmup_failure")
            return original_predict(model, event)

        def failing_advance(model, event):
            if event.event_id == target_id:
                raise DSPBError("injected_warmup_failure")
            return original_advance(model, event)

        with patch.object(DSPBModel, "predict_event", new=failing_predict):
            full, full_rows, full_summary = _run(
                FullWarmupReference, _window("error")
            )
        with patch.object(
            DSPBModel, "advance_event_without_prediction", new=failing_advance
        ):
            fast, fast_rows, fast_summary = _run(WindowEngine, _window("error"))

        self.assertEqual(fast_rows, full_rows)
        self.assertEqual(_route_counts(fast_rows), _route_counts(full_rows))
        self.assertEqual(fast_summary, full_summary)
        self.assertEqual(
            fast_summary["candidate_errors"],
            {"DSPB": "native_event_error:injected_warmup_failure"},
        )
        self.assertTrue(all(
            row["methods"]["DSPB"]["q_xyzw"] == row["methods"]["CAV"]["q_xyzw"]
            and not row["methods"]["DSPB"]["candidate_used"]
            for row in fast_rows
        ))
        self.assertEqual(_engine_projection(fast), _engine_projection(full))

    def test_prediction_seal_counts_fast_warmup_error_without_scoring(self):
        original = DSPBModel.advance_event_without_prediction

        def failing_one_window(model, event):
            if event.event_id == 6:
                raise DSPBError("injected_warmup_failure")
            return original(model, event)

        query_only = Window(
            "query-only",
            50_000_000,
            51_000_000,
            [_event("query-only", 0, 50_000_000, 1)],
            [],
        )
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "prediction"
            with patch.object(
                DSPBModel,
                "advance_event_without_prediction",
                new=failing_one_window,
            ):
                seal = predict([_window("error-count"), query_only], output)
            self.assertEqual(
                seal["candidate_failed_window_counts"],
                {"RG3": 0, "DSPB": 1, "SO3_PLL": 0},
            )
            self.assertEqual(seal["technical_comparison_status"], "HOLD_CANDIDATE_ERRORS")
            self.assertEqual(seal["selection_status"], "HOLD_CANDIDATE_ERRORS")
            self.assertFalse((output / "scores.json").exists())


if __name__ == "__main__":
    unittest.main()

