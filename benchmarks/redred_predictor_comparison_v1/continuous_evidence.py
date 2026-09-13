"""Compact DSPB continuous evidence; NEW DEVELOPMENT, never automatic promotion.

The production entry points accept a4's replay or a7's score-free inputs. Truth
is opened only by a caller-supplied factory after the binary/sidecar seal checks.
Early service/acquisition counterexamples produce FAIL_PREFIX, not divergence,
full accuracy, or a winner. E0 remains valid bank lock and baseline fallback.
"""

from collections import deque
from dataclasses import asdict
import hashlib
import json
import math
from pathlib import Path
import shutil
import struct

from benchmarks.redred_mc_wtb_predictor_stage3.dspb import DSPBConfig, E0, E1, E2, E3
from .engine import canonical_bytes
from .runner import _bindings, jsonl

ASSAY = "NEW_DEVELOPMENT_CONTINUOUS_V1"
SCHEMA = "redred.continuous_compact_evidence/v1"
MAGIC = b"RDPCEV1\n"
HEADER = struct.Struct("<8sII")
# ID, ns, decision cycle; sensor/CAV/DSPB rays; use/lock flags, selected,
# delivered expert, baseline route; native state version (-1 means unavailable).
ROW = struct.Struct("<QQq9dBBBBq")
EXPERTS = (None, E0, E1, E2, E3)
ROUTES = ("sensor_fixed_bypass", "zoh_fallback", "causal_cav", "sensor_fixed")
NATIVE_USE, SERVICE_USE, BANK_LOCK, AFTER_FIRST_LOCK, NATIVE_LOCK = 1, 2, 4, 8, 16
MAX_BYTES = 4_000_000_000
TEMP_LIMIT = 64 * 1024 * 1024


class EvidenceError(ValueError):
    """Invalid/incomplete evidence cannot establish continuous confirmation."""


def configuration():
    return {"finalists": ["DSPB"], "DSPB": asdict(DSPBConfig()),
            "lock_deadline_subsequent_valid_commits": 10,
            "maximum_consecutive_observed_no_service_intervals": 10,
            "maximum_fallback_fraction_after_first_lock": 0.10,
            "pooled_improvement_minimum_exclusive": 0.0,
            "one_second_improvement_minimum_inclusive": -0.01,
            "interval": "[pose.commit_cycle+1,next_valid_pose.commit_cycle+1)",
            "exclude_acquisition_and_reacquisition_interval": True,
            "eventless_or_invalid_interval_breaks_chain": True,
            "service": "delivered_non_E0_candidate_only",
            "bank_lock": "valid_published_selected_expert_including_E0",
            "truth_domain": "common_bracket_available_same_source_GT",
            "max_artifact_bytes": MAX_BYTES, "binary_format": ROW.format,
            "binary_record_bytes": ROW.size, "binary_header_bytes": HEADER.size}


def _sha(path):
    result = hashlib.sha256()
    with Path(path).open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            result.update(chunk)
    return result.hexdigest()


def _json(path, value):
    with Path(path).open("xb") as target:
        target.write(canonical_bytes(value))


def _storage_preflight(path, events, poses):
    expected = HEADER.size + events * ROW.size
    if expected > MAX_BYTES:
        raise EvidenceError("declared binary exceeds fixed resource budget")
    if expected <= TEMP_LIMIT:
        return
    resolved = Path(path).resolve()
    if any(resolved == root or root in resolved.parents
           for root in (Path("/tmp"), Path("/dev/shm"))):
        raise EvidenceError("large evidence requires durable disk, not /tmp or /dev/shm")
    existing = resolved
    while not existing.exists():
        existing = existing.parent
    # Also reject a tmpfs mounted at a different caller-chosen location.
    mounts = []
    with Path("/proc/mounts").open() as source:
        for line in source:
            fields = line.split()
            mount = Path(fields[1].replace("\\040", " "))
            if mount == resolved or mount in resolved.parents:
                mounts.append((len(mount.parts), fields[2]))
    if mounts and max(mounts)[1] in ("tmpfs", "ramfs"):
        raise EvidenceError("large evidence requires durable disk, not memory-backed storage")
    required = expected + poses * 65536 + 256 * 1024 * 1024
    if shutil.disk_usage(existing).free < required:
        raise EvidenceError("insufficient durable space for binary, pose evidence and reserve")


def _vector(value):
    if len(value) != 3 or any(type(v) not in (float, int) or not math.isfinite(v) for v in value):
        raise EvidenceError("nonfinite or malformed serialized world ray")
    if math.hypot(*value) == 0:
        raise EvidenceError("zero serialized world ray")
    return tuple(value)


class ServiceGates:
    """Constant-space operational gate evidence, independent of accuracy."""

    def __init__(self):
        self.current = None
        self.first_lock_cycle = None
        self.last_locked = False
        self.acquisition_anchor = None
        self.valid_pose_count = 0
        self.acquisition_count = 0
        self.max_acquisition_wait = 0
        self.chain = deque(maxlen=11)
        self.observed_intervals = self.eventless_intervals = self.invalid_intervals = 0
        self.excluded_intervals = self.serviced_intervals = 0
        self.max_no_service_streak = 0
        self.events = self.service_events = self.events_after_lock = self.fallback_after_lock = 0
        self.failure = None

    @staticmethod
    def _boundary(pose):
        return {"pose_id": pose["pose_id"], "timestamp_ns": pose["timestamp_ns"],
                "effective_cycle": pose["commit_cycle"] + 1}

    def _fail(self, criterion, evidence):
        if self.failure is None:
            self.failure = {"criterion": criterion, "interpretation": "promotion_service_gate_failure",
                            "numerical_divergence_inferred": False, "evidence": evidence}

    def pose(self, record):
        transition = record["transitions"]["DSPB"]
        if "error" in transition:
            self._fail("zero_correctness_or_numerical_errors", {"pose_id": record["pose_id"],
                                                              "error": transition["error"]})
        boundary = self._boundary(record)
        state = transition.get("state")
        selected = None if state is None else state["selected_expert_id"]
        function = None if state is None else next(
            (item for item in state["expert_functions"] if item["expert_id"] == selected), None)
        locked = selected in EXPERTS[1:] and function is not None and function["valid"] is True
        if state is not None and state["effective_cycle"] != boundary["effective_cycle"]:
            raise EvidenceError("native publication and pose boundary differ")
        if not record["valid"]:
            self.chain.clear()
            if self.current is not None:
                self.current["invalid_pose_seen"] = True
                self.current["bank_locked"] = bool(locked)
            if self.last_locked and not locked and self.acquisition_anchor is None:
                self.acquisition_anchor = {**boundary, "valid_pose_ordinal": self.valid_pose_count}
            self.last_locked = bool(locked)
            return None
        completed = None
        if self.current is not None:
            completed = {**self.current, "end": boundary}
            if completed["start"]["effective_cycle"] >= boundary["effective_cycle"]:
                raise EvidenceError("pose interval effective cycles must increase")
            if completed["invalid_pose_seen"]:
                self.invalid_intervals += 1
                self.chain.clear()
            elif not completed["event_count"]:
                self.eventless_intervals += 1
                self.chain.clear()
            elif not completed["eligible_full_post_lock_interval"]:
                self.excluded_intervals += 1
                self.chain.clear()
            else:
                self.observed_intervals += 1
                if completed["non_E0_service_events"]:
                    self.serviced_intervals += 1
                    self.chain.clear()
                else:
                    self.chain.append(completed)
                    self.max_no_service_streak = max(self.max_no_service_streak, len(self.chain))
                    if len(self.chain) == 11:
                        intervals = list(self.chain)
                        self._fail("eleven_consecutive_observed_clean_intervals_without_non_E0_service",
                                   {"intervals": intervals,
                                    "boundary_poses": [intervals[0]["start"]] + [x["end"] for x in intervals]})
        self.valid_pose_count += 1
        acquisition = locked and not self.last_locked
        if locked:
            if self.first_lock_cycle is None:
                self.first_lock_cycle = boundary["effective_cycle"]
            if acquisition:
                self.acquisition_count += 1
                if self.acquisition_anchor is not None:
                    waited = self.valid_pose_count - self.acquisition_anchor["valid_pose_ordinal"]
                    self.max_acquisition_wait = max(self.max_acquisition_wait, waited)
                    if waited > 10:
                        self._fail("acquisition_reacquisition_exceeds_ten_subsequent_valid_commits",
                                   {"anchor": self.acquisition_anchor, "endpoint": boundary, "waited": waited})
            self.acquisition_anchor = None
        else:
            if self.acquisition_anchor is None:
                self.acquisition_anchor = {**boundary, "valid_pose_ordinal": self.valid_pose_count}
            waited = self.valid_pose_count - self.acquisition_anchor["valid_pose_ordinal"]
            self.max_acquisition_wait = max(self.max_acquisition_wait, waited)
            if waited >= 10:
                self._fail("acquisition_reacquisition_exceeds_ten_subsequent_valid_commits",
                           {"anchor": self.acquisition_anchor, "endpoint": boundary,
                            "subsequent_valid_commits_without_lock": waited})
        if acquisition:
            self.chain.clear()
        self.current = {"start": boundary, "bank_locked": bool(locked),
                        "contains_acquisition_or_reacquisition": acquisition,
                        "eligible_full_post_lock_interval": self.first_lock_cycle is not None and not acquisition,
                        "invalid_pose_seen": False, "event_count": 0,
                        "non_E0_service_events": 0, "native_candidate_use_events": 0,
                        "E0_selection_events": 0}
        self.last_locked = bool(locked)
        return completed

    def event(self, record):
        item = record["methods"]["DSPB"]
        cycle = record["decision_cycle"]
        if self.current is not None and cycle < self.current["start"]["effective_cycle"]:
            raise EvidenceError("event emitted after a pose whose state is not yet visible")
        service = (item["candidate_used"] is True and item.get("geometry_expert_id") in EXPERTS[2:]
                   and item.get("selected_expert_id") in EXPERTS[2:])
        locked = bool(self.current is not None and self.current["bank_locked"])
        after = self.first_lock_cycle is not None and cycle >= self.first_lock_cycle
        self.events += 1
        self.service_events += service
        if after:
            self.events_after_lock += 1
            self.fallback_after_lock += not service
        if self.current is not None:
            self.current["event_count"] += 1
            self.current["non_E0_service_events"] += service
            self.current["native_candidate_use_events"] += bool(item["candidate_used"])
            self.current["E0_selection_events"] += item.get("selected_expert_id") == E0
        reason = item.get("reason") or ""
        if reason.startswith(("native_event_error:", "native_commit_error:")):
            self._fail("zero_correctness_or_numerical_errors", {"event_id": record["event_id"], "error": reason})
        return (NATIVE_USE * bool(item["candidate_used"]) | SERVICE_USE * service | BANK_LOCK * locked
                | AFTER_FIRST_LOCK * after | NATIVE_LOCK * bool(item.get("native_locked")))

    def summary(self, eof):
        fraction = None if not self.events_after_lock else self.fallback_after_lock / self.events_after_lock
        if self.failure is not None:
            status = "FAIL_FULL" if eof else "FAIL_PREFIX"
        elif not eof:
            status = "INCOMPLETE"
        elif self.first_lock_cycle is None or not self.events_after_lock or not self.observed_intervals:
            status = "HOLD_OPERATIONAL_SUPPORT"
        elif self.acquisition_anchor is not None:
            status = "HOLD_UNFINISHED_REACQUISITION"
        elif fraction > 0.10:
            status = "FAIL_FULL"
        else:
            status = "OPERATIONAL_GATES_PASS_ACCURACY_PENDING"
        return {"status": status, "counterexample": self.failure, "source_eof": eof,
                "events": self.events, "actual_non_E0_service_events": self.service_events,
                "first_lock_effective_cycle": self.first_lock_cycle,
                "events_after_first_lock": self.events_after_lock,
                "fallback_events_after_first_lock": self.fallback_after_lock,
                "fallback_fraction_observed_domain": fraction,
                "whole_stream_fallback_gate_evaluated": eof,
                "whole_stream_fallback_gate_pass": None if not eof or fraction is None else fraction <= 0.10,
                "valid_pose_commits": self.valid_pose_count, "acquisitions": self.acquisition_count,
                "maximum_acquisition_wait_subsequent_valid_commits": self.max_acquisition_wait,
                "observed_full_post_lock_intervals": self.observed_intervals,
                "serviced_intervals": self.serviced_intervals,
                "eventless_intervals": self.eventless_intervals, "invalid_intervals": self.invalid_intervals,
                "excluded_acquisition_or_prelock_intervals": self.excluded_intervals,
                "maximum_consecutive_observed_no_service_intervals": self.max_no_service_streak,
                "open_tail_interval_not_completed": self.current is not None,
                "numerical_divergence_inferred": False}


def _pack(record, flags):
    methods = record["methods"]
    if set(methods) != {"sensor_fixed", "CAV", "DSPB"}:
        raise EvidenceError("compact frozen protocol requires exactly DSPB plus both baselines")
    ray = _vector(record["ray_xyz"])
    if _vector(methods["sensor_fixed"]["world_ray"]) != ray:
        raise EvidenceError("sensor_fixed world ray must be exactly the retained sensor ray")
    item = methods["DSPB"]
    version = item.get("state_version")
    return ROW.pack(record["event_id"], record["timestamp_ns"], record["decision_cycle"],
                    *ray, *_vector(methods["CAV"]["world_ray"]), *_vector(item["world_ray"]),
                    flags, EXPERTS.index(item.get("selected_expert_id")),
                    EXPERTS.index(item.get("geometry_expert_id")), ROUTES.index(methods["CAV"]["route"]),
                    -1 if version is None else version)


def binary_records(path):
    """Decode fixed-size blocks, retaining at most about one MiB of bytes."""
    with Path(path).open("rb") as source:
        if source.read(HEADER.size) != HEADER.pack(MAGIC, 1, ROW.size):
            raise EvidenceError("binary prediction header differs")
        while True:
            block = source.read(ROW.size * 8192)
            if not block:
                return
            if len(block) % ROW.size:
                raise EvidenceError("truncated binary prediction record")
            for row in ROW.iter_unpack(block):
                if row[12] & ~31 or row[13] >= len(EXPERTS) or row[14] >= len(EXPERTS) or row[15] >= len(ROUTES):
                    raise EvidenceError("binary flags/expert/route code differs")
                yield {"event_id": row[0], "timestamp_ns": row[1], "decision_cycle": row[2],
                       "ray_xyz": row[3:6], "CAV_world_ray": row[6:9], "DSPB_world_ray": row[9:12],
                       "flags": row[12], "selected_expert_id": EXPERTS[row[13]],
                       "geometry_expert_id": EXPERTS[row[14]], "CAV_route": ROUTES[row[15]],
                       "state_version": None if row[16] == -1 else row[16]}


def write_evidence(replay, output_dir, *, bindings=None, coverage=None, early_stop=True):
    """Consume a4 records without opening any scoring target or truth factory."""
    if tuple(replay.finalists) != ("DSPB",):
        raise EvidenceError("frozen continuous protocol explicitly selects DSPB only")
    if type(early_stop) is not bool:
        raise EvidenceError("early_stop must be a boolean")
    bindings = _bindings(bindings)
    output = Path(output_dir)
    _storage_preflight(output, replay.expected_events, replay.expected_poses)
    output.mkdir(parents=True, exist_ok=False)
    gates = ServiceGates()
    paths = {"predictions": output / "predictions.bin", "poses": output / "poses.jsonl",
             "seconds": output / "seconds.jsonl"}
    digests = {name: hashlib.sha256() for name in paths}
    event_count = pose_count = second_count = total_bytes = 0
    source = iter(replay.records())
    eof = False
    try:
        with paths["predictions"].open("xb") as binary, paths["poses"].open("xb") as poses, \
                paths["seconds"].open("xb") as seconds:
            header = HEADER.pack(MAGIC, 1, ROW.size)
            binary.write(header)
            digests["predictions"].update(header)
            total_bytes += len(header)
            for record in source:
                kind = record["kind"]
                if kind == "prediction":
                    data = _pack(record, gates.event(record))
                    binary.write(data)
                    digests["predictions"].update(data)
                    event_count += 1
                elif kind == "pose":
                    interval = gates.pose(record)
                    data = canonical_bytes({**record, "completed_interval": interval})
                    poses.write(data)
                    digests["poses"].update(data)
                    pose_count += 1
                elif kind == "second":
                    # Retain producer counts with their original native-use
                    # semantics; operational gate counts are separately named.
                    data = canonical_bytes(record)
                    seconds.write(data)
                    digests["seconds"].update(data)
                    second_count += 1
                else:
                    raise EvidenceError("unknown continuous replay record kind")
                total_bytes += len(data)
                if total_bytes > MAX_BYTES:
                    raise EvidenceError("continuous artifacts exceed fixed disk budget")
                if early_stop and gates.failure is not None:
                    break
            else:
                eof = True
        if not eof and hasattr(source, "close"):
            source.close()
        summary = replay.summary() if eof else None
        source_coverage = coverage() if eof and coverage is not None else None
        if eof and (event_count != replay.expected_events or pose_count != replay.expected_poses):
            raise EvidenceError("serialized counts differ from full replay source counts")
        config = configuration()
        body = {"schema": SCHEMA, "assay": ASSAY, "stream_id": replay.stream_id,
                "start_ns": replay.start_ns, "end_ns": replay.end_ns,
                "event_count": event_count, "pose_count": pose_count, "second_count": second_count,
                "expected_event_count": replay.expected_events, "expected_pose_count": replay.expected_poses,
                "source_eof": eof, "status": "PREDICTIONS_SEALED" if eof else "FAIL_PREFIX",
                "output_sha256": digests["predictions"].hexdigest(),
                "poses_sha256": digests["poses"].hexdigest(), "seconds_sha256": digests["seconds"].hexdigest(),
                "configuration": config, "configuration_sha256": hashlib.sha256(canonical_bytes(config)).hexdigest(),
                "bindings": bindings, "binding_status": "ROOT_SUPPLIED" if bindings else "UNBOUND",
                "source_coverage": source_coverage, "producer_summary": summary,
                "operational_gates": gates.summary(eof), "artifact_bytes": total_bytes,
                "producer_event_read_ahead_count": replay.event_count - event_count,
                "producer_last_observed_event": replay.last_event,
                "full_stream_score_available": False, "winner_selected": False,
                "stability_status": "FAIL_PREFIX" if not eof else "HOLD_POSTSEAL_ACCURACY_REQUIRED"}
        body["seal_sha256"] = hashlib.sha256(canonical_bytes(body)).hexdigest()
        _json(output / "predictions.bin.seal.json", body)
        return body
    except Exception as exc:
        if hasattr(source, "close"):
            source.close()
        _json(output / "failed.json", {"status": "ERROR_PREFIX", "source_eof": False,
              "events_serialized": event_count, "poses_serialized": pose_count,
              "error": f"{type(exc).__name__}:{exc}", "full_stream_score_available": False})
        raise


def write_inputs(inputs, output_dir, *, finalists=("DSPB",), bindings=None, early_stop=True):
    """Connect a7 production inputs to a4 replay without a truth dependency."""
    from .continuous import ContinuousReplay
    replay = ContinuousReplay(finalists=finalists, **inputs.replay_arguments())
    return write_evidence(replay, output_dir, bindings=bindings,
                          coverage=inputs.coverage_attestation, early_stop=early_stop)


def _verified_seal(output):
    seal = json.loads((output / "predictions.bin.seal.json").read_text())
    body = dict(seal)
    digest = body.pop("seal_sha256", None)
    if hashlib.sha256(canonical_bytes(body)).hexdigest() != digest:
        raise EvidenceError("continuous seal digest differs")
    if seal.get("schema") != SCHEMA or seal.get("assay") != ASSAY:
        raise EvidenceError("continuous seal schema differs")
    if canonical_bytes(seal.get("configuration")) != canonical_bytes(configuration()):
        raise EvidenceError("continuous configuration differs from frozen defaults")
    if seal.get("configuration_sha256") != hashlib.sha256(canonical_bytes(configuration())).hexdigest():
        raise EvidenceError("continuous configuration digest differs")
    bindings = _bindings(seal.get("bindings"))
    if seal.get("binding_status") != ("UNBOUND" if bindings is None else "ROOT_SUPPLIED"):
        raise EvidenceError("continuous binding status differs from root-supplied metadata")
    for filename, key in (("predictions.bin", "output_sha256"), ("poses.jsonl", "poses_sha256"),
                          ("seconds.jsonl", "seconds_sha256")):
        if _sha(output / filename) != seal.get(key):
            raise EvidenceError(f"sealed artifact differs: {filename}")
    expected_size = HEADER.size + seal["event_count"] * ROW.size
    if (output / "predictions.bin").stat().st_size != expected_size:
        raise EvidenceError("binary prediction count differs")
    if seal.get("source_eof") is not True or seal.get("status") != "PREDICTIONS_SEALED":
        raise EvidenceError("FAIL_PREFIX/incomplete evidence has no full-stream score; truth remains closed")
    if seal["event_count"] != seal["expected_event_count"] or seal["pose_count"] != seal["expected_pose_count"]:
        raise EvidenceError("full source counts differ")
    return seal


class _Loss:
    def __init__(self):
        self.available = self.unavailable = 0
        self.total = [0.0, 0.0, 0.0]
        self.correction = [0.0, 0.0, 0.0]

    def add(self, errors):
        if errors is None:
            self.unavailable += 1
            return
        self.available += 1
        for i, value in enumerate(errors):
            adjusted = value - self.correction[i]
            result = self.total[i] + adjusted
            self.correction[i] = (result - self.total[i]) - adjusted
            self.total[i] = result

    def result(self):
        sensor, cav, dspb = self.total
        improvement = None if not self.available or cav == 0 else 1 - dspb / cav
        return {"truth_available_count": self.available, "truth_unavailable_count": self.unavailable,
                "sum_angle_rad": dict(zip(("sensor_fixed", "CAV", "DSPB"), self.total)),
                "mean_angle_rad": dict(zip(("sensor_fixed", "CAV", "DSPB"),
                    [x / self.available if self.available else None for x in self.total])),
                "DSPB_vs_CAV": improvement,
                "CAV_vs_sensor_fixed": None if sensor == 0 else 1 - cav / sensor,
                "DSPB_vs_sensor_fixed": None if sensor == 0 else 1 - dspb / sensor}


def score_evidence(output_dir, truth_factory):
    """Full EOF only; truth_factory(seal_path) may call a7's post-seal API.

    Keep all event IDs, including explicit missing-bracket rows. Source target
    quaternions must be same-source GT SLERP or clearly named synthetic truth.
    This function reports gates, never selects a winner or promotes hardware.
    """
    from .metrics import angle_rad
    from benchmarks.redred_mc_wtb_pose_recovery import rotate_sensor_ray_to_world
    output = Path(output_dir)
    seal = _verified_seal(output)
    if not callable(truth_factory):
        raise EvidenceError("post-seal truth must be supplied as a delayed factory")
    truth_source = truth_factory(output / "predictions.bin.seal.json")
    truth = iter(truth_source)
    aggregate, second = _Loss(), _Loss()
    second_index = 0
    count = undefined_seconds = 0
    accuracy_failure = False
    truth_kind = None
    truth_hash = hashlib.sha256()
    unavailable_reasons = {"no_left_bracket": 0, "no_right_bracket": 0}
    second_path = output / "accuracy.seconds.jsonl"
    second_hash = hashlib.sha256()
    with second_path.open("xb") as second_file:
        def flush():
            nonlocal undefined_seconds, accuracy_failure
            result = second.result()
            improvement = result["DSPB_vs_CAV"]
            undefined_seconds += improvement is None
            accuracy_failure |= improvement is not None and improvement < -0.01
            payload = canonical_bytes({"second_index": second_index, **result})
            second_file.write(payload)
            second_hash.update(payload)
        for prediction in binary_records(output / "predictions.bin"):
            target = next(truth, None)
            if target is None:
                raise EvidenceError("missing truth-status row for retained event")
            if (target.get("window_id"), target.get("event_id"), target.get("timestamp_ns")) != (
                    seal["stream_id"], prediction["event_id"], prediction["timestamp_ns"]):
                raise EvidenceError("truth/event identity, timestamp or order differs")
            kind = target.get("truth_kind")
            if kind not in ("independent_gt", "synthetic_analytic") or truth_kind not in (None, kind):
                raise EvidenceError("truth provenance differs or mixes real and synthetic domains")
            truth_kind = kind
            if kind == "independent_gt" and (seal["bindings"] is None or not
                    (seal.get("source_coverage") or {}).get("source_coverage_complete")):
                raise EvidenceError("real GT scoring requires root bindings and complete source coverage")
            available = target.get("truth_available")
            if type(available) is not bool:
                raise EvidenceError("truth_available must be explicit boolean for every event")
            errors = None
            if available:
                if target.get("q_xyzw") is None or target.get("unavailable_reason") is not None:
                    raise EvidenceError("available truth requires quaternion and no missing-bracket reason")
                ray = rotate_sensor_ray_to_world(target["q_xyzw"], prediction["ray_xyz"])
                errors = [angle_rad(prediction[key], ray) for key in ("ray_xyz", "CAV_world_ray", "DSPB_world_ray")]
            else:
                reason = target.get("unavailable_reason")
                if target.get("q_xyzw") is not None or reason not in unavailable_reasons:
                    raise EvidenceError("unavailable truth must have null quaternion and explicit bracket reason")
                unavailable_reasons[reason] += 1
            index = (prediction["timestamp_ns"] - seal["start_ns"]) // 1_000_000_000
            if index < second_index:
                raise EvidenceError("binary event timestamps regressed")
            while second_index < index:
                flush()
                second_index += 1
                second = _Loss()
            second.add(errors)
            aggregate.add(errors)
            truth_hash.update(canonical_bytes(target))
            count += 1
        if next(truth, None) is not None or count != seal["event_count"]:
            raise EvidenceError("truth/binary full event cardinality differs")
        total_seconds = (seal["end_ns"] - seal["start_ns"] + 999_999_999) // 1_000_000_000
        while second_index < total_seconds:
            flush()
            second_index += 1
            second = _Loss()
    # Reject edits during target consumption; score receipt is written last.
    if _verified_seal(output)["seal_sha256"] != seal["seal_sha256"]:
        raise EvidenceError("prediction seal changed during scoring")
    result = aggregate.result()
    pooled = result["DSPB_vs_CAV"]
    operational = seal["operational_gates"]["status"]
    failed = operational.startswith("FAIL") or accuracy_failure or (pooled is not None and pooled <= 0)
    supported = (not undefined_seconds and pooled is not None
                 and operational == "OPERATIONAL_GATES_PASS_ACCURACY_PENDING")
    status = "FAIL_FULL" if failed else "ALL_DECLARED_GATES_PASS" if supported else "HOLD_SUPPORT"
    receipt = {"assay": ASSAY, "status": status, "source_eof": True,
               "metric": "common_bracket_available_world_ray_angle_rad",
               "truth_kind": truth_kind, "independent_sensing_claim": False,
               "truth_unavailable_rows_retained": True, "unavailable_reasons": unavailable_reasons,
               "event_count": count, "aggregate": result, "undefined_second_count": undefined_seconds,
               "one_second_accuracy_gate_failed": accuracy_failure,
               "operational_gates": seal["operational_gates"],
               "output_sha256": seal["output_sha256"], "prediction_seal_sha256": seal["seal_sha256"],
               "truth_sha256": truth_hash.hexdigest(), "seconds_sha256": second_hash.hexdigest(),
               "truth_eof_receipt": truth_source.summary() if hasattr(truth_source, "summary") else None,
               "full_stream_score_available": True, "winner_selected": False,
               "numerical_divergence_inferred": False, "RTL_PPA_generalization_status": "HOLD"}
    _json(output / "accuracy.json", receipt)
    return receipt
