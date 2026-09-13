"""Score-free, single-pass replay of frozen pose predictors.

This assay uses native geometric CAV, not the old cycle/receipt campaign.
All candidates are attempted only when that same CAV selects CAV; otherwise
their output is the identical baseline fallback. Resource limits abort a run,
never change the query set. No truth, labels, or scoring imports belong here.
"""

from collections import deque
from dataclasses import asdict, dataclass
import hashlib
import json
import math
from typing import Iterable, Mapping

from benchmarks.redred_mc_wtb_pose_recovery import (
    PoseSample, RecoveryMode, normalize_quaternion_xyzw, recover_causal_cav,
    rotate_sensor_ray_to_world,
)
from benchmarks.redred_mc_wtb_predictor_stage3.rg3 import RG3_POLICY, RG3Error, recover_rg3_cav
from benchmarks.redred_mc_wtb_predictor_stage3.dspb import (
    DSPBConfig, DSPBError, DSPBModel, EventRecord, SuppliedPose,
)
from benchmarks.redred_mc_wtb_predictor_stage3.so3_pll import (
    SO3PLLConfig, SO3PLLError, SO3PLLModel,
)
from . import ASSAY

PREROLL_NS = 50_000_000
MAX_POSES_PER_WINDOW = 256
METHODS = ("sensor_fixed", "CAV", "RG3", "DSPB", "SO3_PLL")


class ReplayError(ValueError):
    """Input or assay invariants failed; an incomplete run cannot be sealed."""


def canonical_bytes(value):
    return (json.dumps(value, sort_keys=True, separators=(",", ":"),
                       allow_nan=False, ensure_ascii=True) + "\n").encode("ascii")


def integer(value, name, minimum=0):
    if type(value) is not int or not minimum <= value < 2**63 - 1:
        raise ReplayError(f"{name} must be an integer in [{minimum}, 2**63-2]")
    return value


def unit_ray(value):
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise ReplayError("ray_xyz must contain three finite numbers")
    if any(type(x) not in (int, float) or not math.isfinite(x) for x in value):
        raise ReplayError("ray_xyz must contain three finite numbers")
    norm = math.hypot(*value)
    if not math.isfinite(norm) or norm == 0:
        raise ReplayError("ray_xyz must have finite nonzero norm")
    return tuple(x / norm for x in value)


@dataclass
class Window:
    window_id: str
    query_start_ns: int
    query_end_ns: int
    events: Iterable[Mapping]
    poses: Iterable[Mapping]


def frozen_configuration():
    return {
        "assay": ASSAY, "preroll_ns": PREROLL_NS,
        "max_poses_per_window": MAX_POSES_PER_WINDOW,
        "CAV": {"max_horizon_ns": 5_000_000, "zoh_max_age_ns": 1_000_000},
        "RG3": asdict(RG3_POLICY), "DSPB": asdict(DSPBConfig()),
        "SO3_PLL": asdict(SO3PLLConfig()),
        "candidate_gate": "native_geometric_CAV_only",
        "pose_visibility": "commit_cycle < decision_cycle and measurement <= event",
        "truth_access": "post_prediction_seal_only",
        "warmup_event_processing": "validated_native_DSPB_advance_without_prediction",
        "waste_comparison": ">= (ties count)", "strict_worse_comparison": ">",
        "selection_tie_tolerance": None, "selection_authority": "not_implemented_root_owned",
    }


class WindowEngine:
    def __init__(self, window):
        if not isinstance(window, Window):
            raise ReplayError("window must be a Window")
        if type(window.window_id) is not str or not window.window_id:
            raise ReplayError("window_id must be nonempty text")
        integer(window.query_start_ns, "query_start_ns", PREROLL_NS)
        integer(window.query_end_ns, "query_end_ns", window.query_start_ns + 1)
        self.window = window
        self.dspb = DSPBModel()
        if not callable(getattr(self.dspb, "advance_event_without_prediction", None)):
            raise ReplayError("warmup replay requires the native DSPB advance_event_without_prediction API")
        self.pll = SO3PLLModel()
        self.poses = deque(maxlen=3)
        self.disabled = {}
        self.pose_count = self.event_count = self.query_count = 0
        self.last_pose = self.last_event = None
        self.input_hash = hashlib.sha256()
        self.input_hash.update(canonical_bytes({"window_id": window.window_id,
            "query_start_ns": window.query_start_ns, "query_end_ns": window.query_end_ns}))

    def _timestamp(self, value):
        ts = integer(value, "timestamp_ns")
        if not self.window.query_start_ns - PREROLL_NS <= ts < self.window.query_end_ns:
            raise ReplayError("record lies outside the 50ms preroll/query interval")
        return ts

    def _pose_stream(self):
        for row in self.window.poses:
            allowed = {"timestamp_ns", "commit_cycle", "q_xyzw", "pose_id", "window_id"}
            if set(row) - allowed or not {"timestamp_ns", "commit_cycle", "q_xyzw"} <= set(row):
                raise ReplayError("pose fields differ from production allowlist")
            if row.get("window_id", self.window.window_id) != self.window.window_id:
                raise ReplayError("pose window_id differs")
            ts = self._timestamp(row["timestamp_ns"])
            cycle = integer(row["commit_cycle"], "commit_cycle")
            identifier = integer(row.get("pose_id", self.pose_count), "pose_id")
            if self.last_pose is not None and any(
                now <= old for now, old in zip((ts, cycle, identifier), self.last_pose)
            ):
                raise ReplayError("pose timestamps, commits and IDs must strictly increase")
            q = tuple(normalize_quaternion_xyzw(row["q_xyzw"]))
            self.last_pose = (ts, cycle, identifier)
            self.pose_count += 1
            if self.pose_count > MAX_POSES_PER_WINDOW:
                raise ReplayError("pose resource limit exceeded; no query filtering allowed")
            normalized = {"timestamp_ns": ts, "commit_cycle": cycle,
                          "pose_id": identifier, "q_xyzw": q}
            self.input_hash.update(canonical_bytes({"pose": normalized}))
            yield normalized

    def _event(self, row):
        if set(row) != {"window_id", "event_id", "timestamp_ns", "decision_cycle", "ray_xyz"}:
            raise ReplayError("event fields differ from score-free production allowlist")
        if row["window_id"] != self.window.window_id:
            raise ReplayError("event window_id differs")
        ts = self._timestamp(row["timestamp_ns"])
        cycle = integer(row["decision_cycle"], "decision_cycle")
        identifier = integer(row["event_id"], "event_id")
        if self.last_event is not None:
            old_ts, old_cycle, old_id = self.last_event
            if ts < old_ts or cycle < old_cycle or identifier <= old_id:
                raise ReplayError("event timestamps/cycles must not regress; IDs must increase")
            if ts == old_ts and cycle != old_cycle:
                raise ReplayError("equal timestamps must share one decision cycle/state")
        self.last_event = (ts, cycle, identifier)
        self.event_count += 1
        event = dict(row, ray_xyz=unit_ray(row["ray_xyz"]))
        self.input_hash.update(canonical_bytes({"event": event}))
        return event

    def _commit(self, pose):
        sample = PoseSample(pose["timestamp_ns"], pose["commit_cycle"], pose["q_xyzw"])
        self.poses.append(sample)
        if "DSPB" not in self.disabled:
            try:
                self.dspb.commit_pose(SuppliedPose(pose["pose_id"], sample.measurement_timestamp_ns,
                                                  sample.commit_cycle, sample.quaternion_xyzw))
                self.dspb._pose_receipts = ()
            except DSPBError as exc:
                self.disabled["DSPB"] = f"native_commit_error:{exc}"
        if "SO3_PLL" not in self.disabled:
            try:
                receipt = self.pll.commit_pose(pose["pose_id"], sample.measurement_timestamp_ns,
                                               sample.commit_cycle, sample.quaternion_xyzw)
                if not receipt.accepted:
                    self.disabled["SO3_PLL"] = f"native_commit_rejected:{receipt.fault_reason}"
                self.pll._receipts.clear()
            except SO3PLLError as exc:
                self.disabled["SO3_PLL"] = f"native_commit_error:{exc}"

    @staticmethod
    def _output(q, ray, route, used=False, reason=None, **evidence):
        return {"q_xyzw": q, "world_ray": ray if q is None else
                rotate_sensor_ray_to_world(q, ray), "route": route,
                "candidate_used": used, "reason": reason, **evidence}

    def _predict(self, event):
        ts, cycle, ray = event["timestamp_ns"], event["decision_cycle"], event["ray_xyz"]
        history = tuple(self.poses)
        baseline = recover_causal_cav(history, ts, cycle)
        route = baseline.mode.value
        output = {"sensor_fixed": self._output(None, ray, "sensor_fixed"),
                  "CAV": self._output(baseline.quaternion_xyzw, ray, route,
                      reason=baseline.reason,
                      used_measurement_timestamps_ns=baseline.used_measurement_timestamps_ns,
                      used_commit_cycles=baseline.used_commit_cycles)}
        for name in METHODS[2:]:
            output[name] = dict(output["CAV"], candidate_attempted=baseline.mode is RecoveryMode.CAV)
            if name in self.disabled:
                output[name]["reason"] = self.disabled[name]
        # DSPB receives every chronological event (including warmup) but retains
        # no event diagnostics. Strict increasing IDs above replace its ID set.
        dspb = None
        if "DSPB" not in self.disabled:
            try:
                dspb = self.dspb.predict_event(EventRecord(event["event_id"], ts, cycle - 1, cycle))
            except DSPBError as exc:
                self.disabled["DSPB"] = f"native_event_error:{exc}"
                output["DSPB"]["reason"] = self.disabled["DSPB"]
            finally:
                self.dspb._event_decisions = ()
                self.dspb._seen_event_ids.clear()
        if baseline.mode is RecoveryMode.CAV:
            rg3 = None
            if "RG3" not in self.disabled:
                try:
                    rg3 = recover_rg3_cav(history, ts, cycle)
                    output["RG3"]["reason"] = rg3.reason
                except RG3Error as exc:
                    self.disabled["RG3"] = f"native_event_error:{exc}"
                    output["RG3"]["reason"] = self.disabled["RG3"]
            if rg3 is not None and rg3.candidate_used:
                output["RG3"] = self._output(rg3.quaternion_xyzw, ray, "candidate", True,
                    rg3.reason, candidate_attempted=True,
                    used_measurement_timestamps_ns=rg3.used_measurement_timestamps_ns,
                    used_commit_cycles=rg3.used_commit_cycles)
            if dspb is not None:
                output["DSPB"]["reason"] = dspb.fallback_reason
                output["DSPB"]["state_version"] = dspb.state_version
                if dspb.candidate_used:
                    output["DSPB"] = self._output(dspb.output_quaternion_xyzw, ray,
                        "candidate", True, dspb.fallback_reason, candidate_attempted=True,
                        state_version=dspb.state_version, expert_id=dspb.geometry_expert_id,
                        used_measurement_timestamps_ns=dspb.used_pose_timestamps_ns,
                        used_commit_cycles=dspb.used_pose_commit_cycles)
            if "SO3_PLL" not in self.disabled:
                pll = None
                try:
                    pll = self.pll.predict(ts, cycle)
                    output["SO3_PLL"]["reason"] = pll.reason
                    output["SO3_PLL"]["state_version"] = pll.state_version
                except SO3PLLError as exc:
                    self.disabled["SO3_PLL"] = f"native_event_error:{exc}"
                    output["SO3_PLL"]["reason"] = self.disabled["SO3_PLL"]
                if pll is not None and pll.candidate_used:
                    output["SO3_PLL"] = self._output(pll.quaternion_xyzw, ray, "candidate",
                        True, pll.reason, candidate_attempted=True, state_version=pll.state_version,
                        anchor_pose_id=pll.anchor_pose_id, dependency_pose_count=len(self.pll._poses))
        return {**event, "methods": output}

    def _advance_warmup_event(self, event):
        """Preserve native event publication/validation without unscored math.

        The caller has already validated and hashed the event and committed
        every newly visible pose. No candidate formulas or learned state are
        approximated here; the native API owns DSPB's timing/identity checks.
        """
        if "DSPB" in self.disabled:
            return
        try:
            self.dspb.advance_event_without_prediction(EventRecord(
                event["event_id"], event["timestamp_ns"],
                event["decision_cycle"] - 1, event["decision_cycle"],
            ))
        except DSPBError as exc:
            self.disabled["DSPB"] = f"native_event_error:{exc}"
        finally:
            self.dspb._event_decisions = ()
            self.dspb._seen_event_ids.clear()

    def rows(self):
        source = iter(self._pose_stream())
        pending = next(source, None)
        for raw in self.window.events:
            event = self._event(raw)
            while pending is not None and pending["commit_cycle"] < event["decision_cycle"]:
                if pending["timestamp_ns"] > event["timestamp_ns"]:
                    raise ReplayError("future measurement committed before event: unsupported input schedule")
                self._commit(pending)
                pending = next(source, None)
            if event["timestamp_ns"] < self.window.query_start_ns:
                self._advance_warmup_event(event)
                continue
            prediction = self._predict(event)
            self.query_count += 1
            yield prediction
        # Validate all supplied pose records, including those after the final query.
        for _ in source:
            pass
        if self.query_count == 0:
            raise ReplayError("window has no query events")

    def summary(self):
        return {"window_id": self.window.window_id, "pose_count": self.pose_count,
                "event_count": self.event_count, "query_count": self.query_count,
                "warmup_event_count": self.event_count - self.query_count,
                "normalized_input_sha256": self.input_hash.hexdigest(),
                "candidate_errors": dict(self.disabled)}
