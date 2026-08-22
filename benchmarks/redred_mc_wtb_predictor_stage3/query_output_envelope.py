"""Generic compact query-only Stage-3 envelope -- production HOLD.

The generic HOLD builder in this module never accepts a materialized native
candidate output.  Warmup is authenticated separately from a one-pass native
decision iterator.  That pass recomputes a closed transcript receipt and the
bounded causal-reference snapshot, then discards every warmup decision.  The
envelope builder accepts only the resulting verified token and a query-only
decision iterator.

Candidate identity is not caller-defined: the native schema, candidate ID,
configuration bytes, executable artifact, and dependency closure are checked
through ``candidate_authority`` against the current RG3, DSPB, or PLL adapter.
The source-adapter seal and execution-input seal deliberately remain distinct.
No label, score, selector, or full-output compatibility path exists here.

Production integration is intentionally held at this baseline: the public
execution-input verifier rejects the selector's real
``shapes_rotation/query_start_ns=<ns>`` window IDs.  This module does not
bypass or reimplement that source-locked verifier.  Consequently it exports
only explicitly named ``*_generic_*_hold`` envelope APIs.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import re
from typing import Deque, Iterable, Iterator, Mapping, Optional, Sequence, Tuple

from benchmarks.redred_mc_wtb_pose_recovery import (
    GeometryError,
    PoseSample,
    RecoveryMode,
    recover_causal_cav,
    rotate_sensor_ray_to_world,
)
from benchmarks.redred_mc_wtb_stage4_contract import (
    canonical_json_bytes,
    canonical_sha256,
)

from . import candidate_authority, dspb_output, pll_output, rg3_output
from .execution_authority import (
    Stage3ExecutionAuthorityError,
    verify_stage3_execution_input,
)


NATIVE_STREAM_AUTHORITY_SCHEMA = (
    "redred.mc_wtb_predictor_stage3.native_query_stream_authority/v1"
)
WARMUP_TRANSCRIPT_SCHEMA = (
    "redred.mc_wtb_predictor_stage3.warmup_transcript_receipt/v1"
)
REFERENCE_SNAPSHOT_SCHEMA = (
    "redred.mc_wtb_predictor_stage3.reference_snapshot/v1"
)
WARMUP_EVIDENCE_SCHEMA = (
    "redred.mc_wtb_predictor_stage3.warmup_evidence/v1"
)
GENERIC_QUERY_OUTPUT_ENVELOPE_HOLD_SCHEMA = (
    "redred.mc_wtb_predictor_stage3.generic_query_output_envelope_hold/v1"
)
PRODUCTION_STATUS = "HOLD_EXECUTION_AUTHORITY_REJECTS_SELECTOR_WINDOW_IDS"

REFERENCE_CAPACITY_PER_POLARITY = 256
REFERENCE_MAX_AGE_NS = 2_000_000
_REFERENCE_CONFIG = {
    "schema": "redred.mc_wtb_causal_reference.prime_config/v1",
    "capacity_per_polarity": REFERENCE_CAPACITY_PER_POLARITY,
    "max_age_ns": REFERENCE_MAX_AGE_NS,
}

_SHA256 = re.compile(r"[0-9a-f]{64}\Z")
_ROUTES = frozenset(("CANDIDATE", "CURRENT_CAV", "FRESH_ZOH", "SENSOR_FIXED"))
_FORBIDDEN_KEYS = frozenset((
    "axis", "label", "labels", "loss", "losses", "motion_bin",
    "motion_proxy", "purity", "rank", "rank_sha256", "score", "scores",
    "selector", "selector_labels_sidecar_sha256", "sign",
))

_NATIVE_SCHEMAS = {
    "RG3": rg3_output.CANDIDATE_OUTPUT_SCHEMA,
    "DSPB": dspb_output.CANDIDATE_OUTPUT_SCHEMA,
    "PLL": pll_output.CANDIDATE_OUTPUT_SCHEMA,
}

_STREAM_AUTHORITY_FIELDS = frozenset((
    "schema", "candidate", "native_output_schema", "native_candidate_id",
    "source_adapter_aggregate_sha256", "source_events_authority_sha256",
    "execution_input_aggregate_sha256", "execution_neutral_input_sha256",
    "candidate_authority_sha256", "candidate_executable_sha256",
    "candidate_config_sha256", "candidate_dependency_aggregate_sha256",
    "authority_sha256",
))
_STREAM_ROW_FIELDS = frozenset(("window_id", "decision"))

_COMMON_EVENT_FIELDS = frozenset((
    "event_id", "event_content_sha256", "occurrence_cycle", "decision_cycle",
    "model_id", "predictor_state_version", "used_pose_ids", "route",
    "candidate_attempted", "candidate_used", "fallback_reason", "world_ray",
))
_RG3_EVENT_FIELDS = _COMMON_EVENT_FIELDS | frozenset(("decision_sha256",))
_PLL_EVENT_FIELDS = frozenset((
    "event_id", "event_content_sha256", "occurrence_cycle", "decision_cycle",
    "model_id", "configuration_sha256", "reset_generation",
    "predictor_state_version", "predictor_state_is_reset", "state_sha256",
    "state_parent_sha256", "state_effective_cycle", "state_publication_cycle",
    "state_transition_reason", "state_dependency_pose_ids", "used_pose_ids",
    "candidate_attempted", "candidate_used", "candidate_failure_reason", "route",
    "fallback_reason", "candidate_quaternion_xyzw", "world_ray",
    "decision_sha256",
))
_DSPB_EVENT_FIELDS = frozenset((
    "event_id", "event_content_sha256", "event_timestamp_ns", "is_query",
    "occurrence_cycle", "decision_cycle", "model_id", "geometry_expert_id",
    "predictor_state_version", "predictor_state_sha256",
    "state_dependency_pose_ids", "pose_receipt_chain_sha256", "used_pose_ids",
    "used_pose_evidence", "route", "route_reason", "candidate_attempted",
    "candidate_used", "candidate_failure_reason", "fallback_reason",
    "output_quaternion_xyzw", "world_ray", "ray_derivation_receipt",
    "native_decision_sha256", "prior_decision_sha256", "decision_sha256",
))
_DSPB_RAY_FIELDS = frozenset((
    "event_content_sha256", "route", "sensor_ray", "output_quaternion_xyzw",
    "world_ray", "ray_derivation_sha256",
))
_DSPB_USED_POSE_FIELDS = frozenset((
    "pose_id", "measurement_timestamp_ns", "commit_cycle",
    "pose_content_sha256", "value_valid", "arithmetic_valid",
))

_TRANSCRIPT_FIELDS = frozenset((
    "schema", "window_id", "native_output_schema", "native_candidate_id",
    "candidate_authority_sha256", "candidate_config_sha256",
    "candidate_dependency_aggregate_sha256", "warmup_event_count",
    "ordered_warmup_event_ids_sha256", "warmup_decisions_sha256",
    "transcript_sha256",
))
_OBSERVATION_FIELDS = frozenset((
    "event_id", "timestamp_ns", "polarity", "ray",
))
_REFERENCE_FIELDS = frozenset((
    "schema", "window_id", "reference_config", "reference_config_sha256",
    "candidate_authority_sha256", "candidate_config_sha256",
    "candidate_dependency_aggregate_sha256", "observation_count",
    "first_timestamp_ns", "last_timestamp_ns", "observations_sha256",
    "occupancy", "banks", "warmup_decisions_sha256", "snapshot_sha256",
))
_WARMUP_FIELDS = frozenset((
    "schema", "window_id", "source_adapter_aggregate_sha256",
    "execution_input_aggregate_sha256", "execution_window_neutral_inputs_sha256",
    "current_cav_window_trace_sha256", "candidate_authority_sha256",
    "candidate_config_sha256", "candidate_dependency_aggregate_sha256",
    "transcript", "reference_snapshot", "evidence_sha256",
))

_QUERY_RECORD_FIELDS = frozenset((
    "event_id", "event_timestamp_ns", "event_content_sha256",
    "current_cav_decision", "current_cav_decision_sha256",
    "candidate_decision", "candidate_decision_sha256", "record_sha256",
))
_WINDOW_FIELDS = frozenset((
    "window_id", "execution_window_neutral_inputs_sha256",
    "current_cav_window_trace_sha256", "warmup_evidence_sha256",
    "warmup_transcript_sha256", "reference_snapshot_sha256",
    "query_event_count", "ordered_query_event_ids_sha256", "query_records",
    "query_records_sha256",
))
_ENVELOPE_FIELDS = frozenset((
    "schema", "native_output_schema", "native_candidate_id",
    "source_adapter_aggregate_sha256", "source_events_authority_sha256",
    "execution_input_aggregate_sha256", "execution_neutral_input_sha256",
    "current_cav_trace_sha256", "candidate_authority_sha256",
    "candidate_executable_sha256", "candidate_config_sha256",
    "candidate_dependency_aggregate_sha256", "native_stream_authority_sha256",
    "warmup_evidence_aggregate_sha256", "ordered_window_ids_sha256",
    "ordered_query_event_ids_sha256", "window_count", "query_event_count",
    "windows", "windows_sha256", "aggregate_sha256",
))


class QueryOutputEnvelopeError(ValueError):
    """An authority, native row, warmup artifact, or envelope failed closed."""


_VERIFIED_TAG = object()


@dataclass(frozen=True)
class VerifiedWarmupEvidence:
    """Opaque result of replay-verifying actual warmup evidence artifacts."""

    execution_input_aggregate_sha256: str
    native_stream_authority_sha256: str
    artifacts: Tuple[Mapping[str, object], ...]
    aggregate_sha256: str
    _tag: object


class _CanonicalArrayDigest:
    """Compute canonical SHA-256 of a JSON array without retaining its rows."""

    def __init__(self) -> None:
        self._hash = hashlib.sha256()
        self._hash.update(b"[")
        self._first = True

    def add(self, value: object) -> None:
        if not self._first:
            self._hash.update(b",")
        self._hash.update(canonical_json_bytes(value))
        self._first = False

    def hexdigest(self) -> str:
        copy = self._hash.copy()
        copy.update(b"]")
        return copy.hexdigest()


def _mapping(value: object, where: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        raise QueryOutputEnvelopeError("%s must be an object" % where)
    return value


def _exact(value: object, fields: frozenset, where: str) -> Mapping[str, object]:
    row = _mapping(value, where)
    if frozenset(row) != fields:
        raise QueryOutputEnvelopeError("%s field schema differs" % where)
    return row


def _sequence(value: object, where: str, *, nonempty: bool = False) -> Sequence[object]:
    if isinstance(value, (str, bytes)) or not isinstance(value, Sequence):
        raise QueryOutputEnvelopeError("%s must be an ordered array" % where)
    if nonempty and not value:
        raise QueryOutputEnvelopeError("%s must be nonempty" % where)
    return value


def _iterator(value: object, where: str) -> Iterator[object]:
    if isinstance(value, (str, bytes, Mapping)):
        raise QueryOutputEnvelopeError("%s must be an iterator" % where)
    try:
        return iter(value)  # type: ignore[arg-type]
    except TypeError as exc:
        raise QueryOutputEnvelopeError("%s must be an iterator" % where) from exc


def _text(value: object, where: str) -> str:
    if type(value) is not str or not value:
        raise QueryOutputEnvelopeError("%s must be nonempty text" % where)
    return value


def _sha(value: object, where: str) -> str:
    if type(value) is not str or _SHA256.fullmatch(value) is None:
        raise QueryOutputEnvelopeError("%s must be lowercase SHA-256" % where)
    return value


def _integer(value: object, where: str, *, signed: bool = False) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise QueryOutputEnvelopeError("%s must be an integer" % where)
    if not signed and value < 0:
        raise QueryOutputEnvelopeError("%s must be nonnegative" % where)
    return value


def _snapshot(value: object, where: str) -> object:
    try:
        return json.loads(canonical_json_bytes(value).decode("ascii"))
    except (TypeError, ValueError, UnicodeError) as exc:
        raise QueryOutputEnvelopeError("%s is not canonical JSON" % where) from exc


def _seal(body: Mapping[str, object], field: str) -> Mapping[str, object]:
    return dict(body, **{field: canonical_sha256(body)})


def _verify_seal(row: Mapping[str, object], field: str, where: str) -> str:
    supplied = _sha(row.get(field), "%s %s" % (where, field))
    body = {key: value for key, value in row.items() if key != field}
    if supplied != canonical_sha256(body):
        raise QueryOutputEnvelopeError("%s seal differs" % where)
    return supplied


def _score_free(value: object, where: str) -> None:
    if isinstance(value, Mapping):
        for key, child in value.items():
            if type(key) is not str:
                raise QueryOutputEnvelopeError("%s has a non-text field" % where)
            if key.lower() in _FORBIDDEN_KEYS:
                raise QueryOutputEnvelopeError("%s contains label or score data" % where)
            _score_free(child, where)
    elif isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
        for child in value:
            _score_free(child, where)


def _unit_ray(value: object, where: str) -> Tuple[float, float, float]:
    row = _sequence(value, where)
    if len(row) != 3:
        raise QueryOutputEnvelopeError("%s cardinality differs" % where)
    converted = []
    for component in row:
        if isinstance(component, bool) or not isinstance(component, (int, float)):
            raise QueryOutputEnvelopeError("%s must be finite" % where)
        number = float(component)
        if not math.isfinite(number):
            raise QueryOutputEnvelopeError("%s must be finite" % where)
        converted.append(number)
    norm = math.sqrt(math.fsum(item * item for item in converted))
    if abs(norm - 1.0) > 1.0e-9:
        raise QueryOutputEnvelopeError("%s must be a unit ray" % where)
    return converted[0], converted[1], converted[2]


def _int_list(value: object, where: str) -> Tuple[int, ...]:
    return tuple(_integer(item, where) for item in _sequence(value, where))


def _authority_mapping(value: object) -> Mapping[str, object]:
    if type(value) is candidate_authority.CandidateAuthority:
        return value.to_mapping()  # type: ignore[union-attr]
    return _mapping(value, "candidate authority")


def build_native_stream_authority(
    execution_input: object,
    candidate_manifest: object,
    *,
    source_adapter_aggregate_sha256: str,
    repo_root: Optional[Path] = None,
) -> Mapping[str, object]:
    """Bind one native stream to exact adapter exports and execution input."""

    try:
        verify_stage3_execution_input(execution_input, repo_root=repo_root)
        manifest = _authority_mapping(candidate_manifest)
        manifest_sha = candidate_authority.verify_candidate_authority(
            manifest, repo_root,
        )
    except (Stage3ExecutionAuthorityError, candidate_authority.CandidateAuthorityError) as exc:
        raise QueryOutputEnvelopeError("stream authority verification failed") from exc
    execution = _mapping(execution_input, "execution input")
    candidate = manifest.get("candidate")
    if candidate not in _NATIVE_SCHEMAS:
        raise QueryOutputEnvelopeError("native candidate is not allowlisted")
    body = {
        "schema": NATIVE_STREAM_AUTHORITY_SCHEMA,
        "candidate": candidate,
        "native_output_schema": _NATIVE_SCHEMAS[candidate],
        "native_candidate_id": manifest["native_candidate_id"],
        "source_adapter_aggregate_sha256": _sha(
            source_adapter_aggregate_sha256, "source-adapter aggregate",
        ),
        "source_events_authority_sha256": canonical_sha256(
            execution["source_events_authority"]
        ),
        "execution_input_aggregate_sha256": execution["aggregate_sha256"],
        "execution_neutral_input_sha256": execution["neutral_input_sha256"],
        "candidate_authority_sha256": manifest_sha,
        "candidate_executable_sha256": manifest["executable_sha256"],
        "candidate_config_sha256": manifest["config_sha256"],
        "candidate_dependency_aggregate_sha256": manifest[
            "dependency_aggregate_sha256"
        ],
    }
    return _seal(body, "authority_sha256")


def verify_native_stream_authority(
    value: object,
    execution_input: object,
    candidate_manifest: object,
    *,
    source_adapter_aggregate_sha256: str,
    repo_root: Optional[Path] = None,
) -> str:
    supplied = _exact(value, _STREAM_AUTHORITY_FIELDS, "native stream authority")
    if supplied.get("schema") != NATIVE_STREAM_AUTHORITY_SCHEMA:
        raise QueryOutputEnvelopeError("native stream authority schema differs")
    digest = _verify_seal(supplied, "authority_sha256", "native stream authority")
    expected = build_native_stream_authority(
        execution_input,
        candidate_manifest,
        source_adapter_aggregate_sha256=source_adapter_aggregate_sha256,
        repo_root=repo_root,
    )
    if supplied != expected:
        raise QueryOutputEnvelopeError("native stream authority differs from HEAD")
    return digest


def _checked_authority(
    value: object, execution: Mapping[str, object],
    source_adapter_aggregate_sha256: str, repo_root: Optional[Path],
) -> Mapping[str, object]:
    row = _exact(value, _STREAM_AUTHORITY_FIELDS, "native stream authority")
    candidate = row.get("candidate")
    if candidate not in _NATIVE_SCHEMAS:
        raise QueryOutputEnvelopeError("native candidate is not allowlisted")
    manifest = candidate_authority.build_candidate_authority(candidate, repo_root)
    verify_native_stream_authority(
        row,
        execution,
        manifest,
        source_adapter_aggregate_sha256=_sha(
            source_adapter_aggregate_sha256, "expected source-adapter aggregate",
        ),
        repo_root=repo_root,
    )
    return row


def _native_event_fields(candidate: str) -> frozenset:
    if candidate == "RG3":
        return _RG3_EVENT_FIELDS
    if candidate == "DSPB":
        return _DSPB_EVENT_FIELDS
    if candidate == "PLL":
        return _PLL_EVENT_FIELDS
    raise QueryOutputEnvelopeError("native candidate is not allowlisted")


def _validate_pose_use(
    decision: Mapping[str, object], event: Mapping[str, object],
    window: Mapping[str, object],
) -> None:
    used = _int_list(decision.get("used_pose_ids"), "used pose IDs")
    poses = {
        pose["pose_id"]: pose
        for pose in _sequence(window.get("poses"), "execution poses")
    }
    edge = _integer(decision.get("decision_cycle"), "decision cycle", signed=True)
    timestamp = _integer(event.get("timestamp_ns"), "event timestamp")
    for pose_id in used:
        pose = poses.get(pose_id)
        if (
            pose is None
            or pose["commit_cycle"] >= edge
            or pose["timestamp_ns"] > timestamp
        ):
            raise QueryOutputEnvelopeError("native decision uses a noncausal pose")


def _validate_dspb_details(
    decision: Mapping[str, object], event: Mapping[str, object], authority: Mapping[str, object],
) -> None:
    if decision.get("event_timestamp_ns") != event.get("timestamp_ns"):
        raise QueryOutputEnvelopeError("DSPB event timestamp differs")
    if decision.get("is_query") is not event.get("is_query"):
        raise QueryOutputEnvelopeError("DSPB query membership differs")
    if decision.get("model_id") != authority.get("native_candidate_id"):
        raise QueryOutputEnvelopeError("DSPB model ID differs")
    _sha(decision.get("predictor_state_sha256"), "DSPB state digest")
    _sha(decision.get("pose_receipt_chain_sha256"), "DSPB pose-chain digest")
    _sha(decision.get("native_decision_sha256"), "DSPB native decision digest")
    prior = decision.get("prior_decision_sha256")
    if prior is not None:
        _sha(prior, "DSPB prior decision digest")
    ray = _exact(decision.get("ray_derivation_receipt"), _DSPB_RAY_FIELDS, "DSPB ray receipt")
    if (
        ray.get("event_content_sha256") != event.get("event_content_sha256")
        or ray.get("route") != decision.get("route")
        or ray.get("world_ray") != decision.get("world_ray")
        or ray.get("output_quaternion_xyzw") != decision.get("output_quaternion_xyzw")
        or ray.get("sensor_ray") != event.get("sensor_ray")
    ):
        raise QueryOutputEnvelopeError("DSPB ray derivation binding differs")
    _verify_seal(ray, "ray_derivation_sha256", "DSPB ray receipt")
    for evidence in _sequence(decision.get("used_pose_evidence"), "DSPB pose evidence"):
        pose = _exact(evidence, _DSPB_USED_POSE_FIELDS, "DSPB used-pose evidence")
        _integer(pose.get("pose_id"), "DSPB pose ID")
        _integer(pose.get("measurement_timestamp_ns"), "DSPB pose timestamp")
        _integer(pose.get("commit_cycle"), "DSPB pose cycle", signed=True)
        _sha(pose.get("pose_content_sha256"), "DSPB pose digest")
        if type(pose.get("value_valid")) is not bool or type(pose.get("arithmetic_valid")) is not bool:
            raise QueryOutputEnvelopeError("DSPB pose validity differs")


def _native_decision(
    raw: object,
    expected_event: Mapping[str, object],
    expected_window: Mapping[str, object],
    authority: Mapping[str, object],
) -> Mapping[str, object]:
    stream = _exact(raw, _STREAM_ROW_FIELDS, "native stream row")
    if stream.get("window_id") != expected_window.get("window_id"):
        raise QueryOutputEnvelopeError("native stream window order differs")
    candidate = authority["candidate"]
    decision = _exact(
        stream.get("decision"), _native_event_fields(candidate), "%s decision" % candidate,
    )
    if (
        decision.get("event_id") != expected_event.get("event_id")
        or decision.get("event_content_sha256") != expected_event.get("event_content_sha256")
    ):
        raise QueryOutputEnvelopeError("native event identity or order differs")
    _verify_seal(decision, "decision_sha256", "%s decision" % candidate)
    occurrence = _integer(decision.get("occurrence_cycle"), "occurrence cycle", signed=True)
    decision_cycle = _integer(decision.get("decision_cycle"), "decision cycle", signed=True)
    if decision_cycle != occurrence + 1:
        raise QueryOutputEnvelopeError("native occurrence/decision cycles differ")
    _integer(decision.get("predictor_state_version"), "predictor state version")
    if type(decision.get("candidate_attempted")) is not bool or type(decision.get("candidate_used")) is not bool:
        raise QueryOutputEnvelopeError("native candidate flags differ")
    route = decision.get("route")
    if route not in _ROUTES:
        raise QueryOutputEnvelopeError("native route differs")
    used = decision["candidate_used"]
    attempted = decision["candidate_attempted"]
    if (used and (not attempted or route != "CANDIDATE")) or (not used and route == "CANDIDATE"):
        raise QueryOutputEnvelopeError("native route/use semantics differ")
    world = decision.get("world_ray")
    if world is not None:
        _unit_ray(world, "native world ray")
    if used and world is None:
        raise QueryOutputEnvelopeError("used candidate has no world ray")
    _validate_pose_use(decision, expected_event, expected_window)
    if candidate == "DSPB":
        _validate_dspb_details(decision, expected_event, authority)
    else:
        expected_model = authority["native_candidate_id"] if used else "CURRENT_CAV"
        if decision.get("model_id") != expected_model:
            raise QueryOutputEnvelopeError("native model ID differs")
        if not used and world is not None:
            raise QueryOutputEnvelopeError("native fallback replaces geometry")
        if candidate == "PLL":
            if decision.get("configuration_sha256") != authority.get("candidate_config_sha256"):
                raise QueryOutputEnvelopeError("PLL event config binding differs")
            _sha(decision.get("state_sha256"), "PLL state digest")
            parent = decision.get("state_parent_sha256")
            if parent is not None:
                _sha(parent, "PLL parent-state digest")
    _score_free(decision, "native decision")
    return _mapping(_snapshot(decision, "native decision"), "native decision snapshot")


def _baseline_ray(
    event: Mapping[str, object], current: Mapping[str, object], window: Mapping[str, object],
) -> Tuple[float, float, float]:
    pose_by_id = {
        pose["pose_id"]: pose
        for pose in _sequence(window.get("poses"), "execution poses")
    }
    occurrence = _sequence(current.get("occurrence_pose_ids"), "occurrence pose IDs")
    if not occurrence:
        raise QueryOutputEnvelopeError("reference snapshot lacks occurrence pose")
    try:
        if current.get("disposition_reason") == "causal_cav":
            selected = occurrence[-2:]
            if len(selected) != 2:
                raise QueryOutputEnvelopeError("causal CAV lacks two poses")
            samples = tuple(PoseSample(
                pose_by_id[pose_id]["timestamp_ns"],
                pose_by_id[pose_id]["commit_cycle"],
                tuple(pose_by_id[pose_id]["quaternion_xyzw"]),
            ) for pose_id in selected)
            recovered = recover_causal_cav(
                samples, event["timestamp_ns"], current["occurrence_cycle"],
            )
            if recovered.mode is not RecoveryMode.CAV or recovered.quaternion_xyzw is None:
                raise QueryOutputEnvelopeError("current-CAV geometry differs")
            quaternion = recovered.quaternion_xyzw
        else:
            quaternion = pose_by_id[occurrence[-1]]["quaternion_xyzw"]
        return rotate_sensor_ray_to_world(quaternion, event["sensor_ray"])
    except (KeyError, GeometryError) as exc:
        raise QueryOutputEnvelopeError("reference snapshot geometry failed") from exc


def _reference_observation(
    event: Mapping[str, object], current: Mapping[str, object], decision: Mapping[str, object],
    window: Mapping[str, object],
) -> Mapping[str, object]:
    ray = (
        _unit_ray(decision["world_ray"], "candidate reference ray")
        if decision["candidate_used"]
        else _baseline_ray(event, current, window)
    )
    return {
        "event_id": event["event_id"],
        "timestamp_ns": event["timestamp_ns"],
        "polarity": event["polarity"],
        "ray": list(ray),
    }


def _reference_insert(
    banks: Tuple[Deque[Mapping[str, object]], Deque[Mapping[str, object]]],
    observation: Mapping[str, object],
) -> None:
    cutoff = observation["timestamp_ns"] - REFERENCE_MAX_AGE_NS
    for bank in banks:
        while bank and bank[0]["timestamp_ns"] < cutoff:
            bank.popleft()
    target = banks[observation["polarity"]]
    target.append(observation)
    while len(target) > REFERENCE_CAPACITY_PER_POLARITY:
        target.popleft()


def _window_trace_records(
    execution: Mapping[str, object], index: int,
) -> Sequence[object]:
    trace = _mapping(execution.get("score_free_current_cav_trace"), "current-CAV trace")
    windows = _sequence(trace.get("windows"), "current-CAV trace windows")
    trace_window = _mapping(windows[index], "current-CAV trace window")
    simulation = _mapping(trace_window.get("simulation"), "current-CAV simulation")
    return _sequence(simulation.get("records"), "current-CAV decisions")


def _build_warmup_artifacts(
    execution: Mapping[str, object], authority: Mapping[str, object], rows: object,
) -> Tuple[Mapping[str, object], ...]:
    iterator = _iterator(rows, "warmup native rows")
    result = []
    windows = _sequence(execution.get("windows"), "execution windows", nonempty=True)
    for window_index, raw_window in enumerate(windows):
        window = _mapping(raw_window, "execution window")
        events = _sequence(window.get("events"), "execution events", nonempty=True)
        current_rows = _window_trace_records(execution, window_index)
        warmup_pairs = [
            (event, current)
            for event, current in zip(events, current_rows)
            if event["is_query"] is False  # type: ignore[index]
        ]
        transcript_digest = _CanonicalArrayDigest()
        observation_digest = _CanonicalArrayDigest()
        banks = (deque(), deque())  # type: Tuple[Deque[Mapping[str, object]], Deque[Mapping[str, object]]]
        event_ids = []
        first_timestamp = None
        last_timestamp = None
        for event_raw, current_raw in warmup_pairs:
            event = _mapping(event_raw, "warmup execution event")
            current = _mapping(current_raw, "warmup current-CAV decision")
            try:
                raw = next(iterator)
            except StopIteration as exc:
                raise QueryOutputEnvelopeError("warmup native stream ended early") from exc
            decision = _native_decision(raw, event, window, authority)
            transcript_digest.add(decision)
            observation = _reference_observation(event, current, decision, window)
            observation_digest.add(observation)
            _reference_insert(banks, observation)
            event_ids.append(event["event_id"])
            if first_timestamp is None:
                first_timestamp = event["timestamp_ns"]
            if last_timestamp is not None and event["timestamp_ns"] < last_timestamp:
                raise QueryOutputEnvelopeError("warmup timestamp moved backwards")
            last_timestamp = event["timestamp_ns"]
        if len(event_ids) != window.get("warmup_event_count"):
            raise QueryOutputEnvelopeError("warmup execution count differs")
        if canonical_sha256(event_ids) != window.get("ordered_warmup_event_ids_sha256"):
            raise QueryOutputEnvelopeError("warmup execution order differs")
        transcript_body = {
            "schema": WARMUP_TRANSCRIPT_SCHEMA,
            "window_id": window["window_id"],
            "native_output_schema": authority["native_output_schema"],
            "native_candidate_id": authority["native_candidate_id"],
            "candidate_authority_sha256": authority["candidate_authority_sha256"],
            "candidate_config_sha256": authority["candidate_config_sha256"],
            "candidate_dependency_aggregate_sha256": authority[
                "candidate_dependency_aggregate_sha256"
            ],
            "warmup_event_count": len(event_ids),
            "ordered_warmup_event_ids_sha256": canonical_sha256(event_ids),
            "warmup_decisions_sha256": transcript_digest.hexdigest(),
        }
        transcript = _seal(transcript_body, "transcript_sha256")
        reference_body = {
            "schema": REFERENCE_SNAPSHOT_SCHEMA,
            "window_id": window["window_id"],
            "reference_config": dict(_REFERENCE_CONFIG),
            "reference_config_sha256": canonical_sha256(_REFERENCE_CONFIG),
            "candidate_authority_sha256": authority["candidate_authority_sha256"],
            "candidate_config_sha256": authority["candidate_config_sha256"],
            "candidate_dependency_aggregate_sha256": authority[
                "candidate_dependency_aggregate_sha256"
            ],
            "observation_count": len(event_ids),
            "first_timestamp_ns": first_timestamp,
            "last_timestamp_ns": last_timestamp,
            "observations_sha256": observation_digest.hexdigest(),
            "occupancy": [len(banks[0]), len(banks[1])],
            "banks": [list(banks[0]), list(banks[1])],
            "warmup_decisions_sha256": transcript["warmup_decisions_sha256"],
        }
        reference = _seal(reference_body, "snapshot_sha256")
        evidence_body = {
            "schema": WARMUP_EVIDENCE_SCHEMA,
            "window_id": window["window_id"],
            "source_adapter_aggregate_sha256": authority[
                "source_adapter_aggregate_sha256"
            ],
            "execution_input_aggregate_sha256": execution["aggregate_sha256"],
            "execution_window_neutral_inputs_sha256": window["neutral_inputs_sha256"],
            "current_cav_window_trace_sha256": window[
                "current_cav_window_trace_sha256"
            ],
            "candidate_authority_sha256": authority["candidate_authority_sha256"],
            "candidate_config_sha256": authority["candidate_config_sha256"],
            "candidate_dependency_aggregate_sha256": authority[
                "candidate_dependency_aggregate_sha256"
            ],
            "transcript": transcript,
            "reference_snapshot": reference,
        }
        result.append(_seal(evidence_body, "evidence_sha256"))
    try:
        next(iterator)
    except StopIteration:
        return tuple(result)
    raise QueryOutputEnvelopeError("warmup native stream has extra rows")


def build_warmup_evidence_artifacts(
    execution_input: object,
    native_stream_authority: object,
    warmup_rows: Iterable[object],
    *,
    source_adapter_aggregate_sha256: str,
    repo_root: Optional[Path] = None,
) -> Tuple[Mapping[str, object], ...]:
    """Build bounded artifacts from a one-pass warmup-only native iterator."""

    try:
        verify_stage3_execution_input(execution_input, repo_root=repo_root)
    except Stage3ExecutionAuthorityError as exc:
        raise QueryOutputEnvelopeError("execution input verification failed") from exc
    execution = _mapping(execution_input, "execution input")
    authority = _checked_authority(
        native_stream_authority, execution, source_adapter_aggregate_sha256,
        repo_root,
    )
    return _build_warmup_artifacts(execution, authority, warmup_rows)


def _validate_warmup_artifact(value: object) -> Mapping[str, object]:
    evidence = _exact(value, _WARMUP_FIELDS, "warmup evidence")
    if evidence.get("schema") != WARMUP_EVIDENCE_SCHEMA:
        raise QueryOutputEnvelopeError("warmup evidence schema differs")
    _verify_seal(evidence, "evidence_sha256", "warmup evidence")
    transcript = _exact(evidence.get("transcript"), _TRANSCRIPT_FIELDS, "warmup transcript")
    if transcript.get("schema") != WARMUP_TRANSCRIPT_SCHEMA:
        raise QueryOutputEnvelopeError("warmup transcript schema differs")
    _verify_seal(transcript, "transcript_sha256", "warmup transcript")
    reference = _exact(
        evidence.get("reference_snapshot"), _REFERENCE_FIELDS, "reference snapshot",
    )
    if reference.get("schema") != REFERENCE_SNAPSHOT_SCHEMA:
        raise QueryOutputEnvelopeError("reference snapshot schema differs")
    _verify_seal(reference, "snapshot_sha256", "reference snapshot")
    if reference.get("reference_config") != _REFERENCE_CONFIG:
        raise QueryOutputEnvelopeError("reference snapshot config differs")
    if reference.get("reference_config_sha256") != canonical_sha256(_REFERENCE_CONFIG):
        raise QueryOutputEnvelopeError("reference snapshot config seal differs")
    banks = _sequence(reference.get("banks"), "reference banks")
    occupancy = _sequence(reference.get("occupancy"), "reference occupancy")
    if len(banks) != 2 or len(occupancy) != 2:
        raise QueryOutputEnvelopeError("reference bank cardinality differs")
    for polarity, raw_bank in enumerate(banks):
        bank = _sequence(raw_bank, "reference bank")
        if len(bank) != occupancy[polarity] or len(bank) > REFERENCE_CAPACITY_PER_POLARITY:
            raise QueryOutputEnvelopeError("reference occupancy differs")
        for raw_observation in bank:
            observation = _exact(raw_observation, _OBSERVATION_FIELDS, "reference observation")
            if observation.get("polarity") != polarity:
                raise QueryOutputEnvelopeError("reference bank polarity differs")
            _integer(observation.get("event_id"), "reference event ID")
            _integer(observation.get("timestamp_ns"), "reference timestamp")
            _unit_ray(observation.get("ray"), "reference ray")
    return evidence


def verify_warmup_evidence_artifacts(
    value: object,
    execution_input: object,
    native_stream_authority: object,
    warmup_rows: Iterable[object],
    *,
    source_adapter_aggregate_sha256: str,
    repo_root: Optional[Path] = None,
) -> VerifiedWarmupEvidence:
    """Replay warmup once and return the only token accepted by the builder."""

    supplied_rows = _sequence(value, "warmup evidence artifacts", nonempty=True)
    supplied = tuple(_validate_warmup_artifact(row) for row in supplied_rows)
    expected = build_warmup_evidence_artifacts(
        execution_input, native_stream_authority, warmup_rows,
        source_adapter_aggregate_sha256=source_adapter_aggregate_sha256,
        repo_root=repo_root,
    )
    if supplied != expected:
        raise QueryOutputEnvelopeError("warmup artifacts differ from native replay")
    execution = _mapping(execution_input, "execution input")
    authority = _mapping(native_stream_authority, "native stream authority")
    aggregate = canonical_sha256(supplied)
    return VerifiedWarmupEvidence(
        execution["aggregate_sha256"], authority["authority_sha256"], supplied,
        aggregate, _VERIFIED_TAG,
    )


def _checked_verified_warmup(
    value: object, execution: Mapping[str, object], authority: Mapping[str, object],
) -> VerifiedWarmupEvidence:
    if type(value) is not VerifiedWarmupEvidence or value._tag is not _VERIFIED_TAG:
        raise QueryOutputEnvelopeError("warmup evidence is not replay-verified")
    if (
        value.execution_input_aggregate_sha256 != execution.get("aggregate_sha256")
        or value.native_stream_authority_sha256 != authority.get("authority_sha256")
        or value.aggregate_sha256 != canonical_sha256(value.artifacts)
    ):
        raise QueryOutputEnvelopeError("verified warmup binding differs")
    windows = _sequence(execution.get("windows"), "execution windows", nonempty=True)
    if len(value.artifacts) != len(windows):
        raise QueryOutputEnvelopeError("verified warmup cardinality differs")
    for artifact, window in zip(value.artifacts, windows):
        checked = _validate_warmup_artifact(artifact)
        if (
            checked.get("window_id") != window.get("window_id")
            or checked.get("execution_input_aggregate_sha256") != execution.get("aggregate_sha256")
            or checked.get("source_adapter_aggregate_sha256")
            != authority.get("source_adapter_aggregate_sha256")
            or checked.get("candidate_authority_sha256")
            != authority.get("candidate_authority_sha256")
            or checked.get("candidate_config_sha256")
            != authority.get("candidate_config_sha256")
            or checked.get("candidate_dependency_aggregate_sha256")
            != authority.get("candidate_dependency_aggregate_sha256")
        ):
            raise QueryOutputEnvelopeError("verified warmup authority differs")
    return value


def _query_record(
    event: Mapping[str, object], current: Mapping[str, object], decision: Mapping[str, object],
) -> Mapping[str, object]:
    current_sha = _verify_seal(current, "decision_sha256", "current-CAV decision")
    candidate_sha = _verify_seal(decision, "decision_sha256", "native decision")
    body = {
        "event_id": event["event_id"],
        "event_timestamp_ns": event["timestamp_ns"],
        "event_content_sha256": event["event_content_sha256"],
        "current_cav_decision": _snapshot(current, "current-CAV decision"),
        "current_cav_decision_sha256": current_sha,
        "candidate_decision": _snapshot(decision, "native decision"),
        "candidate_decision_sha256": candidate_sha,
    }
    return _seal(body, "record_sha256")


def build_generic_query_output_envelope_hold(
    execution_input: object,
    native_stream_authority: object,
    query_rows: Iterable[object],
    verified_warmup: VerifiedWarmupEvidence,
    *,
    source_adapter_aggregate_sha256: str,
    repo_root: Optional[Path] = None,
) -> Mapping[str, object]:
    """Consume query rows only under the explicitly non-production HOLD."""

    try:
        verify_stage3_execution_input(execution_input, repo_root=repo_root)
    except Stage3ExecutionAuthorityError as exc:
        raise QueryOutputEnvelopeError("execution input verification failed") from exc
    execution = _mapping(execution_input, "execution input")
    authority = _checked_authority(
        native_stream_authority, execution, source_adapter_aggregate_sha256,
        repo_root,
    )
    verified = _checked_verified_warmup(verified_warmup, execution, authority)
    iterator = _iterator(query_rows, "query native rows")
    envelope_windows = []
    all_query_ids = []
    seen = set()
    windows = _sequence(execution.get("windows"), "execution windows", nonempty=True)
    for index, (raw_window, warmup) in enumerate(zip(windows, verified.artifacts)):
        window = _mapping(raw_window, "execution window")
        events = _sequence(window.get("events"), "execution events", nonempty=True)
        current_rows = _window_trace_records(execution, index)
        records = []
        query_ids = []
        for event_raw, current_raw in zip(events, current_rows):
            event = _mapping(event_raw, "execution event")
            if event.get("is_query") is not True:
                continue
            try:
                raw = next(iterator)
            except StopIteration as exc:
                raise QueryOutputEnvelopeError("query native stream ended early") from exc
            decision = _native_decision(raw, event, window, authority)
            event_id = _integer(event.get("event_id"), "query event ID")
            if event_id in seen:
                raise QueryOutputEnvelopeError("query event ID is not exact-once")
            seen.add(event_id)
            query_ids.append(event_id)
            all_query_ids.append(event_id)
            records.append(_query_record(
                event, _mapping(current_raw, "current-CAV decision"), decision,
            ))
        if not records or canonical_sha256(query_ids) != window.get("ordered_query_event_ids_sha256"):
            raise QueryOutputEnvelopeError("query execution order differs")
        transcript = _mapping(warmup["transcript"], "warmup transcript")
        reference = _mapping(warmup["reference_snapshot"], "reference snapshot")
        envelope_windows.append({
            "window_id": window["window_id"],
            "execution_window_neutral_inputs_sha256": window["neutral_inputs_sha256"],
            "current_cav_window_trace_sha256": window["current_cav_window_trace_sha256"],
            "warmup_evidence_sha256": warmup["evidence_sha256"],
            "warmup_transcript_sha256": transcript["transcript_sha256"],
            "reference_snapshot_sha256": reference["snapshot_sha256"],
            "query_event_count": len(records),
            "ordered_query_event_ids_sha256": canonical_sha256(query_ids),
            "query_records": records,
            "query_records_sha256": canonical_sha256(records),
        })
    try:
        next(iterator)
    except StopIteration:
        pass
    else:
        raise QueryOutputEnvelopeError("query native stream has extra rows")
    if (
        len(all_query_ids) != execution.get("query_event_count")
        or canonical_sha256(all_query_ids) != execution.get("ordered_query_event_ids_sha256")
    ):
        raise QueryOutputEnvelopeError("global query exact-once proof differs")
    body = {
        "schema": GENERIC_QUERY_OUTPUT_ENVELOPE_HOLD_SCHEMA,
        "native_output_schema": authority["native_output_schema"],
        "native_candidate_id": authority["native_candidate_id"],
        "source_adapter_aggregate_sha256": authority["source_adapter_aggregate_sha256"],
        "source_events_authority_sha256": authority["source_events_authority_sha256"],
        "execution_input_aggregate_sha256": execution["aggregate_sha256"],
        "execution_neutral_input_sha256": execution["neutral_input_sha256"],
        "current_cav_trace_sha256": execution["score_free_current_cav_trace_sha256"],
        "candidate_authority_sha256": authority["candidate_authority_sha256"],
        "candidate_executable_sha256": authority["candidate_executable_sha256"],
        "candidate_config_sha256": authority["candidate_config_sha256"],
        "candidate_dependency_aggregate_sha256": authority[
            "candidate_dependency_aggregate_sha256"
        ],
        "native_stream_authority_sha256": authority["authority_sha256"],
        "warmup_evidence_aggregate_sha256": verified.aggregate_sha256,
        "ordered_window_ids_sha256": execution["ordered_window_ids_sha256"],
        "ordered_query_event_ids_sha256": canonical_sha256(all_query_ids),
        "window_count": len(envelope_windows),
        "query_event_count": len(all_query_ids),
        "windows": envelope_windows,
        "windows_sha256": canonical_sha256(envelope_windows),
    }
    _score_free(body, "query envelope")
    return _seal(body, "aggregate_sha256")


def _validate_envelope(value: object) -> Mapping[str, object]:
    row = _exact(value, _ENVELOPE_FIELDS, "query output envelope")
    if row.get("schema") != GENERIC_QUERY_OUTPUT_ENVELOPE_HOLD_SCHEMA:
        raise QueryOutputEnvelopeError("query output envelope schema differs")
    _verify_seal(row, "aggregate_sha256", "query output envelope")
    windows = _sequence(row.get("windows"), "query envelope windows", nonempty=True)
    if row.get("window_count") != len(windows) or row.get("windows_sha256") != canonical_sha256(windows):
        raise QueryOutputEnvelopeError("query envelope window binding differs")
    window_ids = []
    query_ids = []
    seen = set()
    for raw_window in windows:
        window = _exact(raw_window, _WINDOW_FIELDS, "query envelope window")
        window_ids.append(_text(window.get("window_id"), "window ID"))
        records = _sequence(window.get("query_records"), "query records", nonempty=True)
        if window.get("query_event_count") != len(records) or window.get("query_records_sha256") != canonical_sha256(records):
            raise QueryOutputEnvelopeError("query-record binding differs")
        local = []
        for raw_record in records:
            record = _exact(raw_record, _QUERY_RECORD_FIELDS, "query record")
            _verify_seal(record, "record_sha256", "query record")
            event_id = _integer(record.get("event_id"), "query event ID")
            if event_id in seen:
                raise QueryOutputEnvelopeError("query event ID is not exact-once")
            seen.add(event_id)
            local.append(event_id)
            query_ids.append(event_id)
            current = _mapping(record.get("current_cav_decision"), "current-CAV decision")
            candidate = _mapping(record.get("candidate_decision"), "native decision")
            if (
                record.get("current_cav_decision_sha256")
                != _verify_seal(current, "decision_sha256", "current-CAV decision")
                or record.get("candidate_decision_sha256")
                != _verify_seal(candidate, "decision_sha256", "native decision")
                or current.get("event_id") != event_id
                or candidate.get("event_id") != event_id
                or candidate.get("event_content_sha256") != record.get("event_content_sha256")
            ):
                raise QueryOutputEnvelopeError("query record identity differs")
        if window.get("ordered_query_event_ids_sha256") != canonical_sha256(local):
            raise QueryOutputEnvelopeError("window query order differs")
    if len(set(window_ids)) != len(window_ids):
        raise QueryOutputEnvelopeError("query envelope window repeats")
    if row.get("ordered_window_ids_sha256") != canonical_sha256(window_ids):
        raise QueryOutputEnvelopeError("query envelope window order differs")
    if row.get("query_event_count") != len(query_ids) or row.get("ordered_query_event_ids_sha256") != canonical_sha256(query_ids):
        raise QueryOutputEnvelopeError("global query proof differs")
    _score_free(row, "query envelope")
    return row


def verify_generic_query_output_envelope_hold(
    value: object,
    execution_input: object,
    native_stream_authority: object,
    query_rows: Iterable[object],
    verified_warmup: VerifiedWarmupEvidence,
    *,
    source_adapter_aggregate_sha256: str,
    expected_aggregate_sha256: Optional[str] = None,
    repo_root: Optional[Path] = None,
) -> str:
    supplied = _validate_envelope(value)
    aggregate = supplied["aggregate_sha256"]
    if expected_aggregate_sha256 is not None and aggregate != _sha(
        expected_aggregate_sha256, "expected envelope digest",
    ):
        raise QueryOutputEnvelopeError("expected envelope digest differs")
    expected = build_generic_query_output_envelope_hold(
        execution_input, native_stream_authority, query_rows, verified_warmup,
        source_adapter_aggregate_sha256=source_adapter_aggregate_sha256,
        repo_root=repo_root,
    )
    if supplied != expected:
        raise QueryOutputEnvelopeError("query envelope differs from native replay")
    return aggregate


__all__ = (
    "NATIVE_STREAM_AUTHORITY_SCHEMA",
    "GENERIC_QUERY_OUTPUT_ENVELOPE_HOLD_SCHEMA",
    "REFERENCE_SNAPSHOT_SCHEMA",
    "WARMUP_EVIDENCE_SCHEMA",
    "WARMUP_TRANSCRIPT_SCHEMA",
    "PRODUCTION_STATUS",
    "QueryOutputEnvelopeError",
    "VerifiedWarmupEvidence",
    "build_native_stream_authority",
    "build_generic_query_output_envelope_hold",
    "build_warmup_evidence_artifacts",
    "verify_native_stream_authority",
    "verify_generic_query_output_envelope_hold",
    "verify_warmup_evidence_artifacts",
)
