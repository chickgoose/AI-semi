"""NEW DEVELOPMENT continuous replay; no truth or ranking inputs.

Use only root-selected passing finalists. This module does not authorize a real
run or award FULL_STREAM_STABILITY_PASS. Native af2294a arithmetic is unchanged.
All records are consumed, state is initialized once, and there is no pose cap.
Compact historical diagnostics are explicitly not legacy receipt equivalence.
"""

from collections import deque
from dataclasses import asdict, replace
import hashlib
import json
import math
from pathlib import Path

from benchmarks.redred_mc_wtb_pose_recovery import (
    GeometryError, PoseSample, RecoveryMode, normalize_quaternion_xyzw,
    recover_causal_cav, rotate_sensor_ray_to_world,
)
from benchmarks.redred_mc_wtb_predictor_stage3.dspb import (
    DSPBModel, DSPBError, EventRecord, SuppliedPose,
)
from benchmarks.redred_mc_wtb_predictor_stage3.so3_pll import SO3PLLModel, SO3PLLError
from benchmarks.redred_mc_wtb_predictor_stage3.rg3 import RG3_POLICY, recover_rg3_cav

ASSAY = "NEW_DEVELOPMENT_CONTINUOUS_V1"
SECOND_NS = 1_000_000_000
FINALISTS = ("RG3", "DSPB", "SO3_PLL")
NATIVE_ERRORS = (DSPBError, SO3PLLError, GeometryError, ArithmeticError, ValueError)


class ContinuousReplayError(ValueError):
    """Incomplete or invalid input cannot produce a completed replay seal."""


def _bytes(value):
    return (json.dumps(value, sort_keys=True, separators=(",", ":"),
                       allow_nan=False) + "\n").encode("utf-8")


def _integer(value, name, minimum=0):
    if type(value) is not int or not minimum <= value < (1 << 63) - 1:
        raise ContinuousReplayError(f"invalid {name}")
    return value


def _ray(value):
    if (not isinstance(value, (tuple, list)) or len(value) != 3
            or any(type(x) not in (int, float) or not math.isfinite(x) for x in value)):
        raise ContinuousReplayError("invalid ray_xyz")
    norm = math.hypot(*value)
    if not math.isfinite(norm) or norm == 0:
        raise ContinuousReplayError("invalid ray norm")
    return tuple(x / norm for x in value)


class _RetainedPLL(SO3PLLModel):
    """Allocate original monotonically increasing versions after pruning.

    Only the diagnostic version allocator differs from the native method;
    super()._new_state and all commit/predict arithmetic remain native.
    """

    def __init__(self):
        super().__init__()
        self._next_version = 0

    def _new_state(self, *args, **kwargs):
        state = replace(super()._new_state(*args, **kwargs),
                        state_version=self._next_version)
        self._next_version += 1
        return state


def _dspb_state(state):
    # Complete numerical controller state; source lists are compact metadata.
    return asdict(state) if state is not None else None


class ContinuousReplay:
    """Single-use score-free full-recording replay with streaming aggregates.

    events use a5's exact five fields with window_id == stream_id. poses use
    timestamp_ns/commit_cycle/q_xyzw plus optional pose_id/window_id/valid.
    IDs strictly increase; timestamps/cycles do not regress; equal-time events
    share a cycle. All poses have strictly increasing measurement/commit times.
    Future measurements committed before an event are rejected, not deferred.

    records() yields tagged pose, prediction, and second records. The second
    records contain operational counts only, never loss or selection. Zero-event
    seconds are represented. summary() is available only after complete EOF and
    exact count checks. No source hashes/coverage are inferred from these counts.
    """

    def __init__(self, stream_id, events, poses, *, finalists, start_ns, end_ns,
                 expected_event_count, expected_pose_count):
        if type(stream_id) is not str or not stream_id:
            raise ContinuousReplayError("stream_id must be nonempty")
        if (not isinstance(finalists, (tuple, list)) or not 1 <= len(finalists) <= 2
                or any(name not in FINALISTS for name in finalists)
                or len(set(finalists)) != len(finalists)):
            raise ContinuousReplayError("supply one or two distinct passing finalists")
        self.stream_id, self.events, self.poses = stream_id, events, poses
        self.finalists = tuple(finalists)
        self.start_ns = _integer(start_ns, "start_ns")
        self.end_ns = _integer(end_ns, "end_ns", self.start_ns + 1)
        self.expected_events = _integer(expected_event_count, "expected_event_count", 1)
        self.expected_poses = _integer(expected_pose_count, "expected_pose_count")
        self.models = {name: (None if name == "RG3" else
                             DSPBModel() if name == "DSPB" else _RetainedPLL())
                       for name in self.finalists}
        self.history = deque(maxlen=3)
        self.last_event = self.last_pose = None
        self.event_count = self.pose_count = self.committed_pose_count = 0
        self.started = self.complete = False
        self.errors = {}
        self.ever_locked = {name: False for name in self.finalists}
        self.stats = {name: {"candidate_events": 0, "fallback_events": 0,
                            "events_after_first_lock": 0,
                            "fallback_events_after_first_lock": 0}
                      for name in self.finalists}
        self.maximum_retained = {"baseline_poses": 0, "DSPB_poses": 0,
                                 "DSPB_function_sources": 0, "PLL_poses": 0,
                                 "PLL_states": 0}
        self.second_index = 0
        self.second_counts = self._new_second()
        self.input_hash = hashlib.sha256()

    def _new_second(self):
        return {"event_count": 0, "methods": {
            name: {"candidate_events": 0, "fallback_events": 0}
            for name in self.finalists}}

    def _timestamp(self, value):
        value = _integer(value, "timestamp_ns")
        if not self.start_ns <= value < self.end_ns:
            raise ContinuousReplayError("record outside declared recording boundary")
        return value

    def _pose_stream(self):
        for raw in self.poses:
            required = {"timestamp_ns", "commit_cycle", "q_xyzw"}
            if not isinstance(raw, dict) or not required <= set(raw) or set(raw) - (
                    required | {"pose_id", "window_id", "valid"}):
                raise ContinuousReplayError("pose production fields differ")
            if raw.get("window_id", self.stream_id) != self.stream_id:
                raise ContinuousReplayError("pose stream identity differs")
            valid = raw.get("valid", True)
            if type(valid) is not bool:
                raise ContinuousReplayError("valid must be bool")
            pose = {"pose_id": _integer(raw.get("pose_id", self.pose_count), "pose_id"),
                    "timestamp_ns": self._timestamp(raw["timestamp_ns"]),
                    "commit_cycle": _integer(raw["commit_cycle"], "commit_cycle", -(1 << 63)),
                    "q_xyzw": normalize_quaternion_xyzw(raw["q_xyzw"]), "valid": valid}
            key = (pose["timestamp_ns"], pose["commit_cycle"], pose["pose_id"])
            if self.last_pose is not None and any(a <= b for a, b in zip(key, self.last_pose)):
                raise ContinuousReplayError("pose timestamp/cycle/ID must strictly increase")
            self.last_pose = key
            self.pose_count += 1
            if self.pose_count > self.expected_poses:
                raise ContinuousReplayError("pose source count exceeds declared count")
            self.input_hash.update(_bytes({"pose": pose}))
            yield pose

    def _event(self, raw):
        if not isinstance(raw, dict) or set(raw) != {
                "window_id", "event_id", "timestamp_ns", "decision_cycle", "ray_xyz"}:
            raise ContinuousReplayError("event production fields differ")
        if raw["window_id"] != self.stream_id:
            raise ContinuousReplayError("event stream identity differs")
        event = dict(raw, timestamp_ns=self._timestamp(raw["timestamp_ns"]),
                     decision_cycle=_integer(raw["decision_cycle"], "decision_cycle"),
                     event_id=_integer(raw["event_id"], "event_id"), ray_xyz=_ray(raw["ray_xyz"]))
        key = (event["timestamp_ns"], event["decision_cycle"], event["event_id"])
        if self.last_event is not None:
            t, c, i = self.last_event
            if key[0] < t or key[1] < c or key[2] <= i or (key[0] == t and key[1] != c):
                raise ContinuousReplayError("event order/identity/equal-time state differs")
        self.last_event = key
        self.event_count += 1
        if self.event_count > self.expected_events:
            raise ContinuousReplayError("event source count exceeds declared count")
        self.input_hash.update(_bytes({"event": event}))
        return event

    def _retain(self, name):
        model = self.models[name]
        if name == "RG3":
            return
        if name == "DSPB":
            model._valid_poses = model._valid_poses[-3:]
            model._pose_receipts = model._event_decisions = ()
            model._seen_pose_ids.clear()
            model._seen_event_ids.clear()
            self.maximum_retained["DSPB_poses"] = max(
                self.maximum_retained["DSPB_poses"], len(model._valid_poses))
            for state in (model.published_state, model.pending_state):
                if state is not None:
                    for function in state.expert_functions:
                        self.maximum_retained["DSPB_function_sources"] = max(
                            self.maximum_retained["DSPB_function_sources"], len(function.source_pose_ids))
        else:
            del model._poses[:-3]
            del model._pose_ids[:-3]
            del model._states[:-2]
            model._receipts.clear()
            self.maximum_retained["PLL_poses"] = max(
                self.maximum_retained["PLL_poses"], len(model._poses))
            self.maximum_retained["PLL_states"] = max(
                self.maximum_retained["PLL_states"], len(model._states))

    def _commit(self, pose):
        self.committed_pose_count += 1
        if pose["valid"]:
            self.history.append(PoseSample(pose["timestamp_ns"], pose["commit_cycle"], pose["q_xyzw"]))
        self.maximum_retained["baseline_poses"] = max(
            self.maximum_retained["baseline_poses"], len(self.history))
        transitions = {}
        for name, model in self.models.items():
            if name == "RG3":
                transitions[name] = {"state": None, "valid_pose_history_count": len(self.history),
                                     "lock_semantics": "call_stateless_no_native_lock"}
                continue
            if name in self.errors:
                transitions[name] = {"error": self.errors[name]}
                continue
            try:
                if name == "DSPB":
                    # E1 consumes its prior published numerical state and latest
                    # pair; E2/E3 require three poses. Only ancestry metadata uses
                    # the full tuple. Trim before append to bound that metadata.
                    if pose["valid"]:
                        model._valid_poses = model._valid_poses[-2:]
                    receipt = model.commit_pose(SuppliedPose(
                        pose["pose_id"], pose["timestamp_ns"], pose["commit_cycle"],
                        pose["q_xyzw"], value_valid=pose["valid"]))
                    state = model.pending_state
                    transitions[name] = {"receipt": asdict(receipt), "state": _dspb_state(state)}
                    self.ever_locked[name] |= state.selected_expert_id is not None
                else:
                    receipt = model.commit_pose(pose["pose_id"], pose["timestamp_ns"],
                                                pose["commit_cycle"], pose["q_xyzw"], valid=pose["valid"])
                    if pose["valid"] and not receipt.accepted:
                        raise SO3PLLError(f"valid pose rejected: {receipt.fault_reason}")
                    transitions[name] = {"receipt": asdict(receipt),
                                         "state": asdict(model.current_state) if model.current_state else None}
                    self.ever_locked[name] |= receipt.locked_after
            except NATIVE_ERRORS as exc:
                self.errors[name] = f"native_commit_error:{type(exc).__name__}:{exc}"
                transitions[name] = {"error": self.errors[name]}
            finally:
                self._retain(name)
        return {"kind": "pose", "stream_id": self.stream_id, **pose, "transitions": transitions}

    @staticmethod
    def _output(q, ray, route, used=False, reason=None, **fields):
        return {"q_xyzw": q, "world_ray": ray if q is None else rotate_sensor_ray_to_world(q, ray),
                "route": route, "candidate_used": used, "reason": reason, **fields}

    def _predict(self, event):
        ts, cycle, ray = event["timestamp_ns"], event["decision_cycle"], event["ray_xyz"]
        baseline = recover_causal_cav(tuple(self.history), ts, cycle)
        output = {"sensor_fixed": self._output(None, ray, "sensor_fixed"),
                  "CAV": self._output(baseline.quaternion_xyzw, ray, baseline.mode.value,
                                      reason=baseline.reason)}
        for name, model in self.models.items():
            item = dict(output["CAV"], native_locked=False, state_version=None,
                        candidate_attempted=baseline.mode is RecoveryMode.CAV)
            if name in self.errors:
                item["reason"] = self.errors[name]
            else:
                try:
                    if name == "RG3":
                        decision = recover_rg3_cav(tuple(self.history), ts, cycle)
                        q, used, reason = decision.quaternion_xyzw, decision.candidate_used, decision.reason
                        locked, version = None, None
                        item["lock_semantics"] = "first_candidate_use_for_operational_count_only"
                    elif name == "DSPB":
                        decision = model.predict_event(EventRecord(event["event_id"], ts, cycle - 1, cycle))
                        q, used, reason = (decision.output_quaternion_xyzw,
                                           decision.candidate_used, decision.fallback_reason)
                        locked = model.published_state.selected_expert_id is not None
                        version = decision.state_version
                        item.update(selected_expert_id=decision.selected_expert_id,
                                    geometry_expert_id=decision.geometry_expert_id)
                    else:
                        decision = model.predict(ts, cycle)
                        q, used, reason = decision.quaternion_xyzw, decision.candidate_used, decision.reason
                        state = model._state_visible_at(cycle)
                        locked = state is not None and state.locked
                        version = decision.state_version
                    item.update(native_locked=locked, state_version=version)
                    if baseline.mode is RecoveryMode.CAV:
                        item["reason"] = reason
                        if used:
                            item.update(self._output(q, ray, "candidate", True, reason))
                    self.ever_locked[name] |= bool(used if name == "RG3" else locked)
                except NATIVE_ERRORS as exc:
                    self.errors[name] = f"native_event_error:{type(exc).__name__}:{exc}"
                    item["reason"] = self.errors[name]
                finally:
                    self._retain(name)
            output[name] = item
            count = "candidate_events" if item["candidate_used"] else "fallback_events"
            self.stats[name][count] += 1
            self.second_counts["methods"][name][count] += 1
            if self.ever_locked[name]:
                self.stats[name]["events_after_first_lock"] += 1
                self.stats[name]["fallback_events_after_first_lock"] += int(not item["candidate_used"])
        self.second_counts["event_count"] += 1
        return {"kind": "prediction", **event, "methods": output}

    def _second(self):
        record = {"kind": "second", "stream_id": self.stream_id,
                  "second_index": self.second_index,
                  "start_ns": self.start_ns + self.second_index * SECOND_NS,
                  "end_ns": min(self.end_ns, self.start_ns + (self.second_index + 1) * SECOND_NS),
                  **self.second_counts}
        self.second_index += 1
        self.second_counts = self._new_second()
        return record

    def records(self):
        if self.started:
            raise ContinuousReplayError("continuous stream can only be consumed once")
        self.started = True
        poses = iter(self._pose_stream())
        pending = next(poses, None)
        for raw in self.events:
            event = self._event(raw)
            while pending is not None and pending["commit_cycle"] < event["decision_cycle"]:
                if pending["timestamp_ns"] > event["timestamp_ns"]:
                    raise ContinuousReplayError("future measurement committed before event; unsupported schedule")
                yield self._commit(pending)
                pending = next(poses, None)
            while event["timestamp_ns"] >= self.start_ns + (self.second_index + 1) * SECOND_NS:
                yield self._second()
            yield self._predict(event)
        # Pose-only tail still updates the state; no hidden last-event truncation.
        while pending is not None:
            yield self._commit(pending)
            pending = next(poses, None)
        if self.event_count != self.expected_events or self.pose_count != self.expected_poses:
            raise ContinuousReplayError("source EOF counts differ; incomplete replay")
        while self.start_ns + self.second_index * SECOND_NS < self.end_ns:
            yield self._second()
        self.complete = True

    def summary(self):
        if not self.complete:
            raise ContinuousReplayError("summary unavailable before complete EOF")
        return {"assay": ASSAY, "stream_id": self.stream_id, "finalists": self.finalists,
                "start_ns": self.start_ns, "end_ns": self.end_ns,
                "event_count": self.event_count, "pose_count": self.pose_count,
                "committed_pose_count": self.committed_pose_count, "reset_count": 1,
                "normalized_input_sha256": self.input_hash.hexdigest(),
                "configuration": {name: asdict(RG3_POLICY if name == "RG3" else model.config)
                                  for name, model in self.models.items()},
                "candidate_errors": dict(self.errors), "operational_counts": self.stats,
                "operational_lock_definition": {
                    "RG3": "first_candidate_use_no_native_lock",
                    "DSPB": "first_selected_expert_including_E0",
                    "SO3_PLL": "first_native_locked_pose_state"},
                "maximum_retained": self.maximum_retained,
                "candidate_gate": "native_geometric_CAV_only",
                "provenance": "compact_history_not_legacy_receipt_equivalent",
                "source_coverage_attested": False,
                "stability_verdict": "HOLD_POST_OUTPUT_ACCURACY_AND_POSE_INTERVAL_GATES_REQUIRED"}


def write_replay(replay, output_path):
    """Small synthetic JSONL utility; full source needs root's compact writer.

    Exclusively serialize all records and seal at EOF; no scorer is called.
    Root must separately bind protocol/source/configuration hashes and source
    coverage. A completed serialization seal is not a stability PASS receipt.
    Failures leave partial bytes and a failure sidecar, never a success seal.
    """
    path = Path(output_path)
    seal_path = Path(str(path) + ".seal.json")
    failure_path = Path(str(path) + ".failed.json")
    if path.exists() or seal_path.exists() or failure_path.exists():
        raise ContinuousReplayError("output attempt already exists")
    digest = hashlib.sha256()
    record_count = 0
    try:
        with path.open("xb") as output:
            for record in replay.records():
                data = _bytes(record)
                output.write(data)
                digest.update(data)
                record_count += 1
        seal = {"output_sha256": digest.hexdigest(), "record_count": record_count,
                **replay.summary(), "binding_status": "ROOT_BINDINGS_REQUIRED"}
        with seal_path.open("xb") as output:
            output.write(_bytes(seal))
        return seal
    except Exception as exc:
        with failure_path.open("xb") as output:
            output.write(_bytes({"status": "FAILED", "records_written": record_count,
                                 "error": f"{type(exc).__name__}:{exc}"}))
        raise

