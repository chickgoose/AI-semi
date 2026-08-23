"""Single-attempt, source-bound Stage-3 campaign orchestration.

The campaign executes one native output adapter twice over the same immutable,
label-free view.  It persists the first rich native receipt, requires the
verifier replay to serialize byte-for-byte identically, and only then invokes
the candidate-neutral screen projection.  Selector labels remain reachable
only by ``screen108`` after every candidate and projection artifact is sealed.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import gc
import hashlib
import json
import math
import os
from pathlib import Path
import re
import selectors
import stat
import subprocess
import sys
import tempfile
import time
from types import MappingProxyType
from typing import Callable, Dict, Iterator, Mapping, Optional, Sequence, Tuple

from benchmarks.redred_mc_wtb_predictor_stage3.logical_cav_evaluator import (
    CAVRegistryEvaluation,
    evaluate_current_cav_registry_bounded,
)
from benchmarks.redred_mc_wtb_so3_axis_audit.new108_adapter import (
    New108AdapterBundle,
)
from benchmarks.redred_mc_wtb_so3_axis_audit.stage3_new108_adapter import (
    build_locked_stage3_new108_adapter,
    verify_stage3_new108_adapter,
)
from benchmarks.redred_mc_wtb_stage4_contract import (
    canonical_json_bytes,
    canonical_sha256,
)

from . import candidate_authority, dspb_output, pll_output, rg3_output, screen108

try:  # The projector is integrated independently of this campaign worker.
    from . import screen_projection as _screen_projection
except ImportError:  # pragma: no cover - exercised through the fail-closed API.
    _screen_projection = None


CAMPAIGN_SCHEMA = "redred.mc_wtb_predictor_stage3.campaign108_receipt/v8"
ATTEMPT_SCHEMA = "redred.mc_wtb_predictor_stage3.campaign108_attempt/v6"
FAILURE_SCHEMA = "redred.mc_wtb_predictor_stage3.campaign108_failure/v8"
_LEGACY_RG3_FAILURE_SCHEMA = (
    "redred.mc_wtb_predictor_stage3.campaign108_failure/v5"
)
_LEGACY_RG3_ATTEMPT_SCHEMA = (
    "redred.mc_wtb_predictor_stage3.campaign108_attempt/v6"
)
_LEGACY_RG3_FAILURE_SHA256_PREFIX = "8d42143b"
GENERATOR_EVIDENCE_SCHEMA = (
    "redred.mc_wtb_predictor_stage3.campaign108_adapter_dispatch/v8"
)
REPLAY_SCHEMA = "redred.mc_wtb_predictor_stage3.campaign108_replay/v4"
EXECUTION_CONTEXT_SCHEMA = (
    "redred.mc_wtb_predictor_stage3.campaign_execution_context/v1"
)
PHASE_AUTHORITY_SCHEMA = (
    "redred.mc_wtb_predictor_stage3.campaign_phase_authority/v1"
)
PHASE_REQUEST_SCHEMA = (
    "redred.mc_wtb_predictor_stage3.campaign_phase_request/v2"
)
PHASE_RESPONSE_SCHEMA = (
    "redred.mc_wtb_predictor_stage3.campaign_phase_response/v2"
)
PHASE_RUNTIME_SCHEMA = (
    "redred.mc_wtb_predictor_stage3.campaign_phase_runtime/v1"
)
POSTPROCESS_AUTHORITY_SCHEMA = (
    "redred.mc_wtb_predictor_stage3.campaign_postprocess_authority/v2"
)
POSTPROCESS_REQUEST_SCHEMA = (
    "redred.mc_wtb_predictor_stage3.campaign_postprocess_request/v2"
)
POSTPROCESS_RESPONSE_SCHEMA = (
    "redred.mc_wtb_predictor_stage3.campaign_postprocess_response/v2"
)

RG3_ID = candidate_authority.candidate_native_id("RG3")
DSPB_ID = candidate_authority.candidate_native_id("DSPB")
SO3_PLL_ID = candidate_authority.candidate_native_id("PLL")
FROZEN_CANDIDATE_IDS = (RG3_ID, DSPB_ID, SO3_PLL_ID)

_SHA256 = re.compile(r"[0-9a-f]{64}\Z")
_PHASE_WORKER_PATH = Path(__file__).resolve().with_name(
    "campaign_phase_child.py"
)
_POSTPROCESS_WORKER_PATH = Path(__file__).resolve().with_name(
    "campaign_postprocess_child.py"
)
_PHASE_TIMEOUT_SECONDS = 3600
_PHASE_REQUEST_MAX_BYTES = 64 * 1024
_PHASE_STDOUT_MAX_BYTES = 64 * 1024
_PHASE_STDERR_MAX_BYTES = 8 * 1024
_PHASE_ENVIRONMENT = {"LANG": "C", "LC_ALL": "C", "TZ": "UTC"}
_PHASE_RESPONSE_FIELDS = frozenset((
    "schema", "mode", "candidate_id", "adapter_aggregate_sha256",
    "neutral_input_sha256", "execution_context_sha256",
    "native_output_size_bytes",
    "native_output_bytes_sha256", "native_output_semantic_sha256",
    "runtime_manifest", "runtime_manifest_sha256", "aggregate_sha256",
))
_POSTPROCESS_RESPONSE_FIELDS = frozenset((
    "schema", "mode", "candidate_id", "campaign_epoch", "attempt_sha256",
    "request_sha256", "execution_context_sha256",
    "native_output_size_bytes", "native_output_bytes_sha256",
    "native_output_semantic_sha256", "projection_receipt_size_bytes",
    "projection_receipt_bytes_sha256", "projection_receipt_semantic_sha256",
    "screen_output_size_bytes", "screen_output_bytes_sha256",
    "screen_output_semantic_sha256", "executable_artifact_size_bytes",
    "executable_artifact_bytes_sha256", "candidate_config_bytes_sha256",
    "screen_result_size_bytes", "screen_result_bytes_sha256",
    "screen_result_semantic_sha256", "projection_phase_response_sha256",
    "labels_accessed", "runtime_manifest", "runtime_manifest_sha256",
    "aggregate_sha256",
))

_FAILURE_STAGES = frozenset((
    "CAMPAIGN_AUTHORITY_SEAL",
    "INPUT_BUILD",
    "BASELINE_BUILD",
    "NEUTRAL_BINDING",
    "PHASE_AUTHORITY_SEAL",
    "POSTPROCESS_AUTHORITY_SEAL",
    "PRODUCTION_ADAPTER",
    "NATIVE_OUTPUT_VALIDATE",
    "NATIVE_OUTPUT_SEAL",
    "PRE_REPLAY_INTEGRITY",
    "VERIFICATION_REPLAY",
    "REPLAY_SEAL",
    "POST_REPLAY_INTEGRITY",
    "PROJECTION",
    "PROJECTION_SEAL",
    "GENERATOR_EVIDENCE_SEAL",
    "PRE_SCREEN_INTEGRITY",
    "SCREEN",
    "SCREEN_RESULT_VALIDATE",
    "SCREEN_RESULT_SEAL",
    "FINAL_INTEGRITY",
    "CAMPAIGN_RECEIPT_SEAL",
))
_PRE_SCORE_INFRASTRUCTURE_STAGES = frozenset((
    "CAMPAIGN_AUTHORITY_SEAL",
    "INPUT_BUILD",
    "BASELINE_BUILD",
    "NEUTRAL_BINDING",
    "PHASE_AUTHORITY_SEAL",
))
_LEGACY_RG3_FAILURE_ARTIFACTS = frozenset((
    "attempt", "campaign_authority", "phase_authority",
))


class Campaign108Error(ValueError):
    """A source authority, artifact, replay, or projection invariant failed."""


class _ScreenResultValidationError(Campaign108Error):
    """The isolated screen computed a result that failed envelope validation."""


@dataclass
class _CampaignProgress:
    failure_stage: str = "CAMPAIGN_AUTHORITY_SEAL"
    attempt_sealed: bool = False
    native_output_sealed: bool = False
    screen_started: bool = False
    score_computed: bool = False
    labels_accessed: bool = False
    attempt: Optional[Mapping[str, object]] = None
    paths: Optional[Mapping[str, Path]] = None


@dataclass(frozen=True)
class NeutralAdapterView:
    """The only NEW108 projection visible to a native adapter."""

    neutral_registry: Tuple[object, ...]
    event_streams: Mapping[str, Tuple[object, ...]]
    pose_streams: Mapping[str, Tuple[object, ...]]
    provenance_seal: Mapping[str, str]


@dataclass(frozen=True)
class NeutralCycleView:
    records: Tuple[object, ...]


@dataclass(frozen=True)
class NeutralBaselineWindow:
    registry: object
    input_events: Tuple[object, ...]
    input_poses: Tuple[object, ...]
    simulation: NeutralCycleView


@dataclass(frozen=True)
class NeutralBaselineView:
    windows: Tuple[NeutralBaselineWindow, ...]
    neutral_input_sha256: str


Adapter = Callable[[NeutralAdapterView, NeutralBaselineView], Mapping[str, object]]


@dataclass(frozen=True)
class FrozenCandidate:
    authority_name: str
    artifact_stem: str
    candidate_id: str
    native_schema: str
    adapter: Adapter
    config_bytes: bytes
    executable_sha256: Callable[[], str]


@dataclass(frozen=True)
class _ProjectionArtifactView:
    screen_output: Mapping[str, object]
    projection_receipt: Mapping[str, object]
    executable_artifact_bytes: bytes
    config_bytes: bytes


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _read_bytes(path: Path, where: str) -> bytes:
    try:
        return Path(path).read_bytes()
    except OSError as exc:
        raise Campaign108Error("cannot read %s" % where) from exc


def _read_regular_bytes(path: Path, where: str) -> bytes:
    flags = (
        os.O_RDONLY
        | getattr(os, "O_CLOEXEC", 0)
        | getattr(os, "O_NOFOLLOW", 0)
    )
    try:
        descriptor = os.open(str(path), flags)
        with os.fdopen(descriptor, "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise Campaign108Error("%s is not a regular file" % where)
            return stream.read()
    except Campaign108Error:
        raise
    except OSError as exc:
        raise Campaign108Error("cannot read regular %s" % where) from exc


def _sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _sha256(value: object, where: str) -> str:
    if type(value) is not str or _SHA256.fullmatch(value) is None:
        raise Campaign108Error("%s must be lowercase SHA-256" % where)
    return value


def _read_json_bytes(payload: bytes, where: str) -> Mapping[str, object]:
    def reject_constant(value: str) -> None:
        raise Campaign108Error("%s contains a non-finite JSON value" % where)

    def reject_duplicates(pairs: Sequence[Tuple[str, object]]) -> Dict[str, object]:
        result = {}  # type: Dict[str, object]
        for key, value in pairs:
            if key in result:
                raise Campaign108Error("%s contains a duplicate JSON key" % where)
            result[key] = value
        return result

    try:
        value = json.loads(
            payload.decode("utf-8"),
            parse_constant=reject_constant,
            object_pairs_hook=reject_duplicates,
        )
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise Campaign108Error("cannot parse %s" % where) from exc
    if not isinstance(value, Mapping):
        raise Campaign108Error("%s must be a JSON object" % where)
    return value


def _json_bytes(value: Mapping[str, object]) -> bytes:
    try:
        return (
            json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n"
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise Campaign108Error("campaign artifact is not finite JSON") from exc


def _bounded_canonical_sha256(value: object) -> str:
    """Hash canonical JSON incrementally with byte identity to the contract."""

    _validate_bounded_json_domain(value)
    digest = hashlib.sha256()
    encoder = json.JSONEncoder(
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    )
    try:
        for chunk in encoder.iterencode(value):
            digest.update(chunk.encode("ascii"))
    except (TypeError, ValueError, UnicodeError) as exc:
        raise Campaign108Error("value is not canonical-JSON serializable") from exc
    digest.update(b"\n")
    return digest.hexdigest()


def _bounded_sequence_sha256(values: Iterator[object]) -> str:
    """Hash a generated canonical JSON array without retaining the array."""

    digest = hashlib.sha256()
    encoder = json.JSONEncoder(
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    )
    digest.update(b"[")
    first = True
    try:
        for value in values:
            _validate_bounded_json_domain(value)
            if not first:
                digest.update(b",")
            first = False
            for chunk in encoder.iterencode(value):
                digest.update(chunk.encode("ascii"))
    except (TypeError, ValueError, UnicodeError) as exc:
        raise Campaign108Error(
            "value is not canonical-JSON serializable"
        ) from exc
    digest.update(b"]\n")
    return digest.hexdigest()


def _validate_bounded_json_domain(value: object, where: str = "$") -> None:
    if value is None or type(value) in (bool, int, str):
        return
    if type(value) is float:
        if not math.isfinite(value):
            raise Campaign108Error("%s contains a non-finite number" % where)
        return
    if isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            _validate_bounded_json_domain(item, "%s[%d]" % (where, index))
        return
    if isinstance(value, Mapping):
        for key, item in value.items():
            if type(key) is not str:
                raise Campaign108Error("%s contains a non-string object key" % where)
            _validate_bounded_json_domain(item, "%s.%s" % (where, key))
        return
    raise Campaign108Error("%s contains a non-JSON value" % where)


def _pretty_json_chunks(value: object) -> Iterator[bytes]:
    _validate_bounded_json_domain(value)
    encoder = json.JSONEncoder(
        indent=2, sort_keys=True, ensure_ascii=True, allow_nan=False
    )
    try:
        for chunk in encoder.iterencode(value):
            yield chunk.encode("utf-8")
    except (TypeError, ValueError, UnicodeError) as exc:
        raise Campaign108Error("campaign artifact is not finite JSON") from exc
    yield b"\n"


def _stream_native_output(
    path: Path,
    output: Mapping[str, object],
    mode: str,
) -> Tuple[int, str]:
    """Append or compare exact pretty JSON without a second whole payload."""

    if mode not in ("production", "verification"):
        raise Campaign108Error("native output stream mode differs")
    chunks = _pretty_json_chunks(output)
    digest = hashlib.sha256()
    size = 0
    if mode == "production":
        flags = (
            os.O_WRONLY | os.O_CREAT | os.O_EXCL
            | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
        )
        try:
            descriptor = os.open(str(path), flags, 0o644)
            with os.fdopen(descriptor, "wb") as stream:
                for chunk in chunks:
                    stream.write(chunk)
                    digest.update(chunk)
                    size += len(chunk)
                stream.flush()
                os.fsync(stream.fileno())
        except OSError as exc:
            raise Campaign108Error("cannot append-only create rich native output") from exc
    else:
        flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
        try:
            descriptor = os.open(str(path), flags)
            with os.fdopen(descriptor, "rb") as stream:
                if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                    raise Campaign108Error("production native output is not regular")
                for chunk in chunks:
                    observed = stream.read(len(chunk))
                    if observed != chunk:
                        raise Campaign108Error(
                            "verifier replay rich output is not byte-identical"
                        )
                    digest.update(chunk)
                    size += len(chunk)
                if stream.read(1) != b"":
                    raise Campaign108Error(
                        "verifier replay rich output is not byte-identical"
                    )
        except Campaign108Error:
            raise
        except OSError as exc:
            raise Campaign108Error("cannot read production native output") from exc
    return size, digest.hexdigest()


def _pretty_json_identity(value: object) -> Tuple[int, str]:
    digest = hashlib.sha256()
    size = 0
    for chunk in _pretty_json_chunks(value):
        digest.update(chunk)
        size += len(chunk)
    return size, digest.hexdigest()


def _regular_file_identity(path: Path, where: str) -> Tuple[int, str]:
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    digest = hashlib.sha256()
    size = 0
    try:
        descriptor = os.open(str(path), flags)
        with os.fdopen(descriptor, "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise Campaign108Error("%s is not a regular file" % where)
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
                size += len(chunk)
    except Campaign108Error:
        raise
    except OSError as exc:
        raise Campaign108Error("cannot read regular %s" % where) from exc
    return size, digest.hexdigest()


def _exclusive_write(path: Path, payload: bytes, where: str) -> None:
    flags = (
        os.O_WRONLY
        | os.O_CREAT
        | os.O_EXCL
        | getattr(os, "O_CLOEXEC", 0)
        | getattr(os, "O_NOFOLLOW", 0)
    )
    try:
        descriptor = os.open(str(path), flags, 0o644)
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
    except OSError as exc:
        raise Campaign108Error("cannot append-only create %s" % where) from exc


def _neutral_view(bundle: New108AdapterBundle) -> NeutralAdapterView:
    if type(bundle) is not New108AdapterBundle:
        raise Campaign108Error("locked adapter returned the wrong bundle type")
    registries = tuple(bundle.neutral_registry)
    identifiers = tuple(row.window_id for row in registries)
    if (
        not registries
        or len(set(identifiers)) != len(identifiers)
        or set(bundle.event_streams) != set(identifiers)
        or set(bundle.pose_streams) != set(identifiers)
    ):
        raise Campaign108Error("neutral adapter projection identities differ")
    aggregate = bundle.provenance_seal.get("aggregate_sha256")
    _sha256(aggregate, "adapter aggregate digest")
    return NeutralAdapterView(
        registries,
        MappingProxyType({
            identifier: tuple(bundle.event_streams[identifier])
            for identifier in identifiers
        }),
        MappingProxyType({
            identifier: tuple(bundle.pose_streams[identifier])
            for identifier in identifiers
        }),
        MappingProxyType({"aggregate_sha256": str(aggregate)}),
    )


def _build_verified_stage3_adapter(dataset_directory: Path) -> New108AdapterBundle:
    """Build and authenticate the locked 50 ms Stage3 cohort fail-closed."""

    if not callable(build_locked_stage3_new108_adapter) or not callable(
        verify_stage3_new108_adapter
    ):
        raise Campaign108Error("locked Stage3 NEW108 adapter API is unavailable")
    root = Path(dataset_directory)
    bundle = build_locked_stage3_new108_adapter(root)
    if type(bundle) is not New108AdapterBundle:
        raise Campaign108Error("locked Stage3 NEW108 adapter returned wrong type")
    adapter_digest = verify_stage3_new108_adapter(bundle, root)
    if adapter_digest != bundle.provenance_seal.get("aggregate_sha256"):
        raise Campaign108Error("locked Stage3 NEW108 adapter authority differs")
    if any(
        row.query_start_ns_inclusive - row.warmup_start_ns_inclusive
        != screen108.PREROLL_NS
        for row in bundle.neutral_registry
    ):
        raise Campaign108Error("Stage3 NEW108 cohort does not retain 50 ms pre-roll")
    return bundle


def _neutral_projection_sha256(view: NeutralAdapterView) -> str:
    return canonical_sha256({
        "schema": "redred.mc_wtb.current_cav_neutral_inputs/v1",
        "registry": [row.to_mapping() for row in view.neutral_registry],
        "windows": [
            {
                "window_id": row.window_id,
                "events": [
                    event.to_content_mapping()
                    for event in view.event_streams[row.window_id]
                ],
                "poses": [
                    pose.to_content_mapping()
                    for pose in view.pose_streams[row.window_id]
                ],
            }
            for row in view.neutral_registry
        ],
    })


def _neutral_baseline_view(
    baseline: CAVRegistryEvaluation, neutral: NeutralAdapterView
) -> NeutralBaselineView:
    try:
        windows = tuple(baseline.windows)
        digest = baseline.neutral_input_sha256
    except AttributeError as exc:
        raise Campaign108Error("baseline neutral authority is missing") from exc
    if len(windows) != len(neutral.neutral_registry):
        raise Campaign108Error("baseline neutral window cardinality differs")
    projected = []
    for row, registry in zip(windows, neutral.neutral_registry):
        identifier = registry.window_id
        if (
            row.registry.to_mapping() != registry.to_mapping()
            or tuple(event.to_content_mapping() for event in row.input_events)
            != tuple(
                event.to_content_mapping()
                for event in neutral.event_streams[identifier]
            )
            or tuple(pose.to_content_mapping() for pose in row.input_poses)
            != tuple(
                pose.to_content_mapping()
                for pose in neutral.pose_streams[identifier]
            )
        ):
            raise Campaign108Error("baseline neutral window binding differs")
        projected.append(NeutralBaselineWindow(
            registry,
            neutral.event_streams[identifier],
            neutral.pose_streams[identifier],
            NeutralCycleView(tuple(row.simulation.records)),
        ))
    return NeutralBaselineView(tuple(projected), _sha256(digest, "neutral input digest"))


def _compact_neutral_baseline_view(
    neutral: NeutralAdapterView,
) -> NeutralBaselineView:
    """Evaluate and compact one frozen baseline window at a time."""

    compact = evaluate_current_cav_registry_bounded(
        neutral.neutral_registry,
        neutral.event_streams,
        neutral.pose_streams,
    )
    try:
        return _neutral_baseline_view(compact, neutral)
    finally:
        del compact
        gc.collect()


def _verify_execution_context(value: object) -> Mapping[str, object]:
    required = {
        "schema", "adapter_aggregate_sha256", "neutral_input_sha256",
        "ordered_window_ids", "window_count", "aggregate_sha256",
    }
    if not isinstance(value, Mapping) or set(value) != required:
        raise Campaign108Error("execution context fields are not exact")
    context = dict(value)
    unsigned = dict(context)
    supplied = unsigned.pop("aggregate_sha256", None)
    ordered = context.get("ordered_window_ids")
    if (
        context.get("schema") != EXECUTION_CONTEXT_SCHEMA
        or not isinstance(ordered, list)
        or not ordered
        or any(type(identifier) is not str or not identifier for identifier in ordered)
        or len(set(ordered)) != len(ordered)
        or context.get("window_count") != len(ordered)
        or supplied != _bounded_canonical_sha256(unsigned)
    ):
        raise Campaign108Error("execution context seal differs")
    _sha256(context.get("adapter_aggregate_sha256"), "context adapter aggregate")
    _sha256(context.get("neutral_input_sha256"), "context neutral input")
    return context


def _execution_context(
    neutral: NeutralAdapterView,
    baseline: NeutralBaselineView,
) -> Mapping[str, object]:
    neutral_digest = _neutral_projection_sha256(neutral)
    if neutral_digest != baseline.neutral_input_sha256:
        raise Campaign108Error("neutral source binding differs from baseline")
    ordered = [row.window_id for row in neutral.neutral_registry]
    body = {
        "schema": EXECUTION_CONTEXT_SCHEMA,
        "adapter_aggregate_sha256": _sha256(
            neutral.provenance_seal.get("aggregate_sha256"),
            "context adapter aggregate",
        ),
        "neutral_input_sha256": neutral_digest,
        "ordered_window_ids": ordered,
        "window_count": len(ordered),
    }
    return _verify_execution_context(dict(
        body, aggregate_sha256=canonical_sha256(body)
    ))


def _worker_runtime_manifest(worker: Path) -> Mapping[str, object]:
    executable = Path(sys.executable).resolve()
    worker = Path(worker).resolve()
    return {
        "schema": PHASE_RUNTIME_SCHEMA,
        "python_executable_path": str(executable),
        "python_executable_sha256": hashlib.sha256(
            executable.read_bytes()
        ).hexdigest(),
        "python_executable_size_bytes": executable.stat().st_size,
        "python_version": sys.version,
        "python_implementation": sys.implementation.name,
        "python_cache_tag": sys.implementation.cache_tag,
        "isolated": True,
        "no_site": True,
        "dont_write_bytecode": True,
        "repository_root": str(_repo_root()),
        "worker_path": str(worker),
        "worker_sha256": _sha256_bytes(
            _read_bytes(worker, "campaign phase worker")
        ),
    }


def _phase_runtime_manifest() -> Mapping[str, object]:
    return _worker_runtime_manifest(_PHASE_WORKER_PATH)


def _postprocess_runtime_manifest() -> Mapping[str, object]:
    return _worker_runtime_manifest(_POSTPROCESS_WORKER_PATH)


def _phase_authority(
    context: Mapping[str, object], runtime: Mapping[str, object]
) -> Mapping[str, object]:
    verified_context = _verify_execution_context(context)
    worker_bytes = _read_bytes(_PHASE_WORKER_PATH, "campaign phase worker")
    body = {
        "schema": PHASE_AUTHORITY_SCHEMA,
        "execution_context": dict(verified_context),
        "execution_context_sha256": verified_context["aggregate_sha256"],
        "worker_path": str(_PHASE_WORKER_PATH.relative_to(_repo_root())),
        "worker_size_bytes": len(worker_bytes),
        "worker_sha256": _sha256_bytes(worker_bytes),
        "runtime_manifest": dict(runtime),
        "runtime_manifest_sha256": canonical_sha256(runtime),
    }
    return dict(body, aggregate_sha256=canonical_sha256(body))


def _verify_phase_authority(value: object) -> Mapping[str, object]:
    required = {
        "schema", "execution_context", "execution_context_sha256",
        "worker_path", "worker_size_bytes", "worker_sha256",
        "runtime_manifest", "runtime_manifest_sha256", "aggregate_sha256",
    }
    if not isinstance(value, Mapping) or set(value) != required:
        raise Campaign108Error("phase authority fields are not exact")
    authority = dict(value)
    unsigned = dict(authority)
    supplied = unsigned.pop("aggregate_sha256", None)
    context = _verify_execution_context(authority.get("execution_context"))
    runtime = _phase_runtime_manifest()
    worker_bytes = _read_bytes(_PHASE_WORKER_PATH, "campaign phase worker")
    if (
        authority.get("schema") != PHASE_AUTHORITY_SCHEMA
        or authority.get("execution_context_sha256")
        != context["aggregate_sha256"]
        or authority.get("worker_path")
        != str(_PHASE_WORKER_PATH.relative_to(_repo_root()))
        or authority.get("worker_size_bytes") != len(worker_bytes)
        or authority.get("worker_sha256") != _sha256_bytes(worker_bytes)
        or authority.get("runtime_manifest") != runtime
        or authority.get("runtime_manifest_sha256") != canonical_sha256(runtime)
        or supplied != _bounded_canonical_sha256(unsigned)
    ):
        raise Campaign108Error("phase authority seal differs")
    return authority


def _native_identity(value: Mapping[str, object]) -> Mapping[str, object]:
    identity = {
        "size_bytes": value.get("native_output_size_bytes"),
        "bytes_sha256": value.get("native_output_bytes_sha256"),
        "semantic_sha256": value.get("native_output_semantic_sha256"),
    }
    if type(identity["size_bytes"]) is not int or identity["size_bytes"] <= 0:
        raise Campaign108Error("native output identity size differs")
    _sha256(identity["bytes_sha256"], "native output identity bytes")
    _sha256(identity["semantic_sha256"], "native output identity semantic")
    return identity


def _postprocess_source_identities() -> Tuple[Mapping[str, object], ...]:
    if _screen_projection is None:
        raise Campaign108Error("screen projection implementation is unavailable")
    sources = (
        ("projection", Path(_screen_projection.__file__).resolve()),
        ("screen", Path(screen108.__file__).resolve()),
    )
    identities = []
    for name, path in sources:
        payload = _read_bytes(path, "%s implementation" % name)
        identities.append({
            "name": name,
            "path": str(path.relative_to(_repo_root())),
            "size_bytes": len(payload),
            "sha256": _sha256_bytes(payload),
        })
    return tuple(identities)


def _postprocess_authority(
    context: Mapping[str, object],
    runtime: Mapping[str, object],
    native_identity: Mapping[str, object],
    campaign_epoch: int,
    attempt_sha256: str,
    dataset_directory: Path,
    config_path: Path,
    cncp_path: Path,
    paths: Mapping[str, Path],
) -> Mapping[str, object]:
    verified_context = _verify_execution_context(context)
    epoch = _campaign_epoch(campaign_epoch)
    attempt_digest = _sha256(attempt_sha256, "postprocess attempt")
    worker_bytes = _read_bytes(
        _POSTPROCESS_WORKER_PATH, "campaign postprocess worker"
    )
    body = {
        "schema": POSTPROCESS_AUTHORITY_SCHEMA,
        "execution_context": dict(verified_context),
        "execution_context_sha256": verified_context["aggregate_sha256"],
        "campaign_epoch": epoch,
        "attempt_sha256": attempt_digest,
        "native_output_identity": dict(_native_identity({
            "native_output_size_bytes": native_identity.get("size_bytes"),
            "native_output_bytes_sha256": native_identity.get("bytes_sha256"),
            "native_output_semantic_sha256": native_identity.get("semantic_sha256"),
        })),
        "worker_path": str(_POSTPROCESS_WORKER_PATH.relative_to(_repo_root())),
        "worker_size_bytes": len(worker_bytes),
        "worker_sha256": _sha256_bytes(worker_bytes),
        "runtime_manifest": dict(runtime),
        "runtime_manifest_sha256": canonical_sha256(runtime),
        "source_identities": list(_postprocess_source_identities()),
        "request_paths": {
            "dataset_directory": str(Path(dataset_directory).resolve()),
            "config_path": str(Path(config_path).resolve()),
            "cncp_path": str(Path(cncp_path).resolve()),
            "native_output_path": str(Path(paths["native_output"]).resolve()),
            "projection_receipt_path": str(
                Path(paths["projection_receipt"]).resolve()
            ),
            "screen_output_path": str(Path(paths["screen_output"]).resolve()),
            "executable_artifact_path": str(
                Path(paths["executable_artifact"]).resolve()
            ),
            "screen_result_path": str(Path(paths["screen_result"]).resolve()),
        },
    }
    return dict(body, aggregate_sha256=canonical_sha256(body))


def _verify_postprocess_authority(value: object) -> Mapping[str, object]:
    required = {
        "schema", "execution_context", "execution_context_sha256",
        "campaign_epoch", "attempt_sha256",
        "native_output_identity", "worker_path", "worker_size_bytes",
        "worker_sha256", "runtime_manifest", "runtime_manifest_sha256",
        "source_identities", "request_paths", "aggregate_sha256",
    }
    if not isinstance(value, Mapping) or set(value) != required:
        raise Campaign108Error("postprocess authority fields are not exact")
    authority = dict(value)
    unsigned = dict(authority)
    supplied = unsigned.pop("aggregate_sha256", None)
    context = _verify_execution_context(authority.get("execution_context"))
    native = authority.get("native_output_identity")
    if not isinstance(native, Mapping):
        raise Campaign108Error("postprocess native identity differs")
    verified_native = _native_identity({
        "native_output_size_bytes": native.get("size_bytes"),
        "native_output_bytes_sha256": native.get("bytes_sha256"),
        "native_output_semantic_sha256": native.get("semantic_sha256"),
    })
    runtime = _postprocess_runtime_manifest()
    worker_bytes = _read_bytes(
        _POSTPROCESS_WORKER_PATH, "campaign postprocess worker"
    )
    request_paths = authority.get("request_paths")
    path_fields = {
        "dataset_directory", "config_path", "cncp_path",
        "native_output_path", "projection_receipt_path", "screen_output_path",
        "executable_artifact_path", "screen_result_path",
    }
    if (
        not isinstance(request_paths, Mapping)
        or set(request_paths) != path_fields
        or any(type(request_paths[field]) is not str for field in path_fields)
    ):
        raise Campaign108Error("postprocess authority request paths differ")
    if (
        authority.get("schema") != POSTPROCESS_AUTHORITY_SCHEMA
        or authority.get("execution_context_sha256")
        != context["aggregate_sha256"]
        or _campaign_epoch(authority.get("campaign_epoch"))
        != authority.get("campaign_epoch")
        or _sha256(authority.get("attempt_sha256"), "postprocess attempt")
        != authority.get("attempt_sha256")
        or authority.get("native_output_identity") != verified_native
        or authority.get("worker_path")
        != str(_POSTPROCESS_WORKER_PATH.relative_to(_repo_root()))
        or authority.get("worker_size_bytes") != len(worker_bytes)
        or authority.get("worker_sha256") != _sha256_bytes(worker_bytes)
        or authority.get("runtime_manifest") != runtime
        or authority.get("runtime_manifest_sha256") != canonical_sha256(runtime)
        or authority.get("source_identities")
        != list(_postprocess_source_identities())
        or supplied != _bounded_canonical_sha256(unsigned)
    ):
        raise Campaign108Error("postprocess authority seal differs")
    return authority


def _phase_request(
    mode: str,
    candidate_id: str,
    dataset_directory: Path,
    native_output_path: Path,
    execution_context: Mapping[str, object],
    runtime: Mapping[str, object],
    expected_native_output: Optional[Mapping[str, object]] = None,
) -> Mapping[str, object]:
    if mode not in ("production", "verification"):
        raise Campaign108Error("candidate phase mode is not fixed dispatch")
    context = _verify_execution_context(execution_context)
    native_identity = None
    if mode == "verification":
        if not isinstance(expected_native_output, Mapping):
            raise Campaign108Error("verification native identity is missing")
        native_identity = {
            "size_bytes": expected_native_output.get("native_output_size_bytes"),
            "bytes_sha256": expected_native_output.get("native_output_bytes_sha256"),
            "semantic_sha256": expected_native_output.get(
                "native_output_semantic_sha256"
            ),
        }
        if type(native_identity["size_bytes"]) is not int or native_identity["size_bytes"] <= 0:
            raise Campaign108Error("verification native size differs")
        _sha256(native_identity["bytes_sha256"], "verification native bytes")
        _sha256(native_identity["semantic_sha256"], "verification native semantic")
    elif expected_native_output is not None:
        raise Campaign108Error("production cannot accept a native identity")
    body = {
        "schema": PHASE_REQUEST_SCHEMA,
        "mode": mode,
        "candidate_id": _candidate(candidate_id).candidate_id,
        "dataset_directory": str(Path(dataset_directory).resolve()),
        "native_output_path": str(Path(native_output_path).resolve()),
        "expected_execution_context": dict(context),
        "expected_execution_context_sha256": context["aggregate_sha256"],
        "expected_native_output": native_identity,
        "expected_runtime_manifest": dict(runtime),
        "expected_runtime_manifest_sha256": canonical_sha256(runtime),
    }
    return dict(body, request_sha256=canonical_sha256(body))


def _verify_phase_response(
    value: object,
    mode: str,
    candidate_id: str,
    execution_context: Mapping[str, object],
    runtime: Mapping[str, object],
) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        raise Campaign108Error("candidate phase response must be an object")
    context = _verify_execution_context(execution_context)
    response = dict(value)
    if frozenset(response) != _PHASE_RESPONSE_FIELDS:
        raise Campaign108Error("candidate phase response fields are not exact")
    unsigned = dict(response)
    supplied = unsigned.pop("aggregate_sha256", None)
    if supplied != canonical_sha256(unsigned):
        raise Campaign108Error("candidate phase response seal differs")
    if (
        response.get("schema") != PHASE_RESPONSE_SCHEMA
        or response.get("mode") != mode
        or response.get("candidate_id") != candidate_id
        or response.get("adapter_aggregate_sha256")
        != context["adapter_aggregate_sha256"]
        or response.get("neutral_input_sha256")
        != context["neutral_input_sha256"]
        or response.get("execution_context_sha256")
        != context["aggregate_sha256"]
        or response.get("runtime_manifest") != runtime
        or response.get("runtime_manifest_sha256") != canonical_sha256(runtime)
        or type(response.get("native_output_size_bytes")) is not int
        or response["native_output_size_bytes"] <= 0
    ):
        raise Campaign108Error("candidate phase response binding differs")
    for field in (
        "native_output_bytes_sha256", "native_output_semantic_sha256",
        "runtime_manifest_sha256", "execution_context_sha256",
    ):
        _sha256(response.get(field), "candidate phase %s" % field)
    return response


def _phase_response(
    mode: str,
    candidate_id: str,
    execution_context: Mapping[str, object],
    native_output_size_bytes: int,
    native_output_bytes_sha256: str,
    native_output_semantic_sha256: str,
    runtime: Mapping[str, object],
) -> Mapping[str, object]:
    context = _verify_execution_context(execution_context)
    body = {
        "schema": PHASE_RESPONSE_SCHEMA,
        "mode": mode,
        "candidate_id": candidate_id,
        "adapter_aggregate_sha256": context["adapter_aggregate_sha256"],
        "neutral_input_sha256": context["neutral_input_sha256"],
        "execution_context_sha256": context["aggregate_sha256"],
        "native_output_size_bytes": native_output_size_bytes,
        "native_output_bytes_sha256": _sha256(
            native_output_bytes_sha256, "phase native bytes"
        ),
        "native_output_semantic_sha256": _sha256(
            native_output_semantic_sha256, "phase native semantic"
        ),
        "runtime_manifest": dict(runtime),
        "runtime_manifest_sha256": canonical_sha256(runtime),
    }
    response = dict(body, aggregate_sha256=canonical_sha256(body))
    return _verify_phase_response(
        response, mode, candidate_id, context, runtime
    )


def _run_capped_subprocess(
    command: Sequence[str], request_bytes: bytes
) -> subprocess.CompletedProcess:
    """Run the isolated worker without ever buffering unbounded output."""

    if len(request_bytes) > _PHASE_REQUEST_MAX_BYTES:
        raise Campaign108Error("candidate phase request exceeds byte cap")
    request_stream = tempfile.TemporaryFile()
    request_stream.write(request_bytes)
    request_stream.seek(0)
    try:
        process = subprocess.Popen(
            tuple(command),
            stdin=request_stream,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=str(_repo_root()),
            env=dict(_PHASE_ENVIRONMENT),
            close_fds=True,
        )
    except BaseException:
        request_stream.close()
        raise
    stdout = bytearray()
    stderr = bytearray()
    selector = selectors.DefaultSelector()
    deadline = time.monotonic() + _PHASE_TIMEOUT_SECONDS
    try:
        if process.stdout is None or process.stderr is None:
            raise Campaign108Error("candidate phase pipes are unavailable")
        selector.register(process.stdout, selectors.EVENT_READ, (stdout, _PHASE_STDOUT_MAX_BYTES))
        selector.register(process.stderr, selectors.EVENT_READ, (stderr, _PHASE_STDERR_MAX_BYTES))
        while selector.get_map():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise subprocess.TimeoutExpired(tuple(command), _PHASE_TIMEOUT_SECONDS)
            for key, unused in selector.select(min(remaining, 1.0)):
                del unused
                chunk = os.read(key.fileobj.fileno(), 8192)
                if not chunk:
                    selector.unregister(key.fileobj)
                    continue
                target, limit = key.data
                target.extend(chunk)
                if len(target) > limit:
                    raise Campaign108Error("candidate phase output exceeds byte cap")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise subprocess.TimeoutExpired(tuple(command), _PHASE_TIMEOUT_SECONDS)
        returncode = process.wait(timeout=remaining)
        return subprocess.CompletedProcess(
            tuple(command), returncode, bytes(stdout), bytes(stderr)
        )
    except BaseException:
        if process.poll() is None:
            process.kill()
        process.wait()
        raise
    finally:
        selector.close()
        request_stream.close()
        for stream in (process.stdout, process.stderr):
            if stream is not None:
                stream.close()


def _invoke_candidate_phase(
    mode: str,
    candidate_id: str,
    dataset_directory: Path,
    native_output_path: Path,
    execution_context: Mapping[str, object],
    expected_runtime: Optional[Mapping[str, object]] = None,
    expected_native_output: Optional[Mapping[str, object]] = None,
) -> Mapping[str, object]:
    """Invoke one fixed candidate phase and accept only a compact response."""

    runtime = (
        _phase_runtime_manifest()
        if expected_runtime is None else dict(expected_runtime)
    )
    request = _phase_request(
        mode, candidate_id, dataset_directory, native_output_path,
        execution_context, runtime, expected_native_output,
    )
    command = (
        str(Path(sys.executable).resolve()), "-I", "-S", "-B",
        str(_PHASE_WORKER_PATH), mode,
    )
    request_bytes = canonical_json_bytes(request)
    try:
        completed = _run_capped_subprocess(command, request_bytes)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Campaign108Error("candidate phase failed or timed out") from exc
    if completed.returncode != 0:
        raise Campaign108Error("candidate phase returned nonzero")
    if completed.stderr != b"":
        raise Campaign108Error("candidate phase wrote stderr")
    if not completed.stdout:
        raise Campaign108Error("candidate phase wrote empty stdout")
    try:
        response = json.loads(completed.stdout.decode("utf-8"))
    except (UnicodeError, ValueError) as exc:
        raise Campaign108Error("candidate phase stdout is not JSON") from exc
    if canonical_json_bytes(response) != completed.stdout:
        raise Campaign108Error("candidate phase stdout is noncanonical")
    return _verify_phase_response(
        response, mode, candidate_id, execution_context, runtime,
    )


def _postprocess_request(
    mode: str,
    candidate_id: str,
    dataset_directory: Path,
    config_path: Path,
    cncp_path: Path,
    paths: Mapping[str, Path],
    execution_context: Mapping[str, object],
    native_identity: Mapping[str, object],
    runtime: Mapping[str, object],
    campaign_epoch: int,
    attempt_sha256: str,
    expected_projection_response: Optional[Mapping[str, object]] = None,
) -> Mapping[str, object]:
    if mode not in ("projection", "screen", "verification"):
        raise Campaign108Error("postprocess mode is not fixed dispatch")
    epoch = _campaign_epoch(campaign_epoch)
    attempt_digest = _sha256(attempt_sha256, "postprocess attempt")
    context = _verify_execution_context(execution_context)
    native = _native_identity({
        "native_output_size_bytes": native_identity.get("size_bytes"),
        "native_output_bytes_sha256": native_identity.get("bytes_sha256"),
        "native_output_semantic_sha256": native_identity.get("semantic_sha256"),
    })
    projection = None
    if mode in ("screen", "verification"):
        if not isinstance(expected_projection_response, Mapping):
            raise Campaign108Error("postprocess projection response is missing")
        projection = _verify_postprocess_response(
            expected_projection_response, "projection", candidate_id,
            context, runtime, native, epoch, attempt_digest,
            expected_projection_response.get("request_sha256"),
        )
    elif expected_projection_response is not None:
        raise Campaign108Error("projection phase cannot accept prior response")
    body = {
        "schema": POSTPROCESS_REQUEST_SCHEMA,
        "mode": mode,
        "candidate_id": _candidate(candidate_id).candidate_id,
        "campaign_epoch": epoch,
        "attempt_sha256": attempt_digest,
        "dataset_directory": str(Path(dataset_directory).resolve()),
        "config_path": str(Path(config_path).resolve()),
        "cncp_path": str(Path(cncp_path).resolve()),
        "native_output_path": str(Path(paths["native_output"]).resolve()),
        "projection_receipt_path": str(
            Path(paths["projection_receipt"]).resolve()
        ),
        "screen_output_path": str(Path(paths["screen_output"]).resolve()),
        "executable_artifact_path": str(
            Path(paths["executable_artifact"]).resolve()
        ),
        "screen_result_path": str(Path(paths["screen_result"]).resolve()),
        "expected_execution_context": dict(context),
        "expected_execution_context_sha256": context["aggregate_sha256"],
        "expected_native_output": dict(native),
        "expected_projection_response": (
            None if projection is None else dict(projection)
        ),
        "expected_runtime_manifest": dict(runtime),
        "expected_runtime_manifest_sha256": canonical_sha256(runtime),
    }
    return dict(body, request_sha256=canonical_sha256(body))


def _verify_postprocess_response(
    value: object,
    mode: str,
    candidate_id: str,
    execution_context: Mapping[str, object],
    runtime: Mapping[str, object],
    native_identity: Mapping[str, object],
    campaign_epoch: int,
    attempt_sha256: str,
    request_sha256: object,
) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        raise Campaign108Error("postprocess response must be an object")
    context = _verify_execution_context(execution_context)
    response = dict(value)
    if frozenset(response) != _POSTPROCESS_RESPONSE_FIELDS:
        raise Campaign108Error("postprocess response fields are not exact")
    unsigned = dict(response)
    supplied = unsigned.pop("aggregate_sha256", None)
    if supplied != canonical_sha256(unsigned):
        raise Campaign108Error("postprocess response seal differs")
    native = _native_identity({
        "native_output_size_bytes": native_identity.get("size_bytes"),
        "native_output_bytes_sha256": native_identity.get("bytes_sha256"),
        "native_output_semantic_sha256": native_identity.get("semantic_sha256"),
    })
    epoch = _campaign_epoch(campaign_epoch)
    attempt_digest = _sha256(attempt_sha256, "postprocess response attempt")
    request_digest = _sha256(request_sha256, "postprocess response request")
    if (
        mode not in ("projection", "screen", "verification")
        or response.get("schema") != POSTPROCESS_RESPONSE_SCHEMA
        or response.get("mode") != mode
        or response.get("candidate_id") != candidate_id
        or response.get("campaign_epoch") != epoch
        or response.get("attempt_sha256") != attempt_digest
        or response.get("request_sha256") != request_digest
        or response.get("execution_context_sha256")
        != context["aggregate_sha256"]
        or response.get("native_output_size_bytes") != native["size_bytes"]
        or response.get("native_output_bytes_sha256") != native["bytes_sha256"]
        or response.get("native_output_semantic_sha256")
        != native["semantic_sha256"]
        or response.get("runtime_manifest") != runtime
        or response.get("runtime_manifest_sha256") != canonical_sha256(runtime)
    ):
        raise Campaign108Error("postprocess response binding differs")
    positive_sizes = (
        "projection_receipt_size_bytes", "screen_output_size_bytes",
        "executable_artifact_size_bytes",
    )
    if any(
        type(response.get(field)) is not int or response[field] <= 0
        for field in positive_sizes
    ):
        raise Campaign108Error("postprocess artifact size differs")
    for field in (
        "native_output_bytes_sha256", "native_output_semantic_sha256",
        "projection_receipt_bytes_sha256",
        "projection_receipt_semantic_sha256", "screen_output_bytes_sha256",
        "screen_output_semantic_sha256", "executable_artifact_bytes_sha256",
        "candidate_config_bytes_sha256", "runtime_manifest_sha256",
        "execution_context_sha256", "attempt_sha256", "request_sha256",
    ):
        _sha256(response.get(field), "postprocess %s" % field)
    if mode in ("projection", "verification"):
        if (
            response.get("screen_result_size_bytes") is not None
            or response.get("screen_result_bytes_sha256") is not None
            or response.get("screen_result_semantic_sha256") is not None
            or response.get("labels_accessed") is not False
        ):
            raise Campaign108Error("projection response label boundary differs")
        if mode == "projection" and response.get(
            "projection_phase_response_sha256"
        ) is not None:
            raise Campaign108Error("projection response prior binding differs")
        if mode == "verification":
            _sha256(
                response.get("projection_phase_response_sha256"),
                "verification projection response",
            )
    else:
        if (
            type(response.get("screen_result_size_bytes")) is not int
            or response["screen_result_size_bytes"] <= 0
            or response.get("labels_accessed") is not True
        ):
            raise Campaign108Error("screen response label boundary differs")
        for field in (
            "screen_result_bytes_sha256", "screen_result_semantic_sha256",
            "projection_phase_response_sha256",
        ):
            _sha256(response.get(field), "postprocess %s" % field)
    return response


def _postprocess_response(
    mode: str,
    candidate_id: str,
    execution_context: Mapping[str, object],
    native_identity: Mapping[str, object],
    projection_receipt_identity: Mapping[str, object],
    screen_output_identity: Mapping[str, object],
    executable_identity: Mapping[str, object],
    candidate_config_sha256: str,
    runtime: Mapping[str, object],
    campaign_epoch: int,
    attempt_sha256: str,
    request_sha256: str,
    screen_result_identity: Optional[Mapping[str, object]] = None,
    projection_phase_response_sha256: Optional[str] = None,
) -> Mapping[str, object]:
    context = _verify_execution_context(execution_context)
    native = _native_identity({
        "native_output_size_bytes": native_identity.get("size_bytes"),
        "native_output_bytes_sha256": native_identity.get("bytes_sha256"),
        "native_output_semantic_sha256": native_identity.get("semantic_sha256"),
    })
    body = {
        "schema": POSTPROCESS_RESPONSE_SCHEMA,
        "mode": mode,
        "candidate_id": candidate_id,
        "campaign_epoch": _campaign_epoch(campaign_epoch),
        "attempt_sha256": _sha256(
            attempt_sha256, "postprocess response attempt"
        ),
        "request_sha256": _sha256(
            request_sha256, "postprocess response request"
        ),
        "execution_context_sha256": context["aggregate_sha256"],
        "native_output_size_bytes": native["size_bytes"],
        "native_output_bytes_sha256": native["bytes_sha256"],
        "native_output_semantic_sha256": native["semantic_sha256"],
        "projection_receipt_size_bytes": projection_receipt_identity["size_bytes"],
        "projection_receipt_bytes_sha256": projection_receipt_identity["bytes_sha256"],
        "projection_receipt_semantic_sha256": projection_receipt_identity["semantic_sha256"],
        "screen_output_size_bytes": screen_output_identity["size_bytes"],
        "screen_output_bytes_sha256": screen_output_identity["bytes_sha256"],
        "screen_output_semantic_sha256": screen_output_identity["semantic_sha256"],
        "executable_artifact_size_bytes": executable_identity["size_bytes"],
        "executable_artifact_bytes_sha256": executable_identity["bytes_sha256"],
        "candidate_config_bytes_sha256": _sha256(
            candidate_config_sha256, "postprocess config digest"
        ),
        "screen_result_size_bytes": (
            None if screen_result_identity is None
            else screen_result_identity["size_bytes"]
        ),
        "screen_result_bytes_sha256": (
            None if screen_result_identity is None
            else screen_result_identity["bytes_sha256"]
        ),
        "screen_result_semantic_sha256": (
            None if screen_result_identity is None
            else screen_result_identity["semantic_sha256"]
        ),
        "projection_phase_response_sha256": projection_phase_response_sha256,
        "labels_accessed": mode == "screen",
        "runtime_manifest": dict(runtime),
        "runtime_manifest_sha256": canonical_sha256(runtime),
    }
    response = dict(body, aggregate_sha256=canonical_sha256(body))
    return _verify_postprocess_response(
        response, mode, candidate_id, context, runtime, native,
        campaign_epoch, attempt_sha256, request_sha256,
    )


def _projection_identities(response: Mapping[str, object]) -> Tuple[Mapping[str, object], Mapping[str, object], Mapping[str, object]]:
    return (
        {
            "size_bytes": response["projection_receipt_size_bytes"],
            "bytes_sha256": response["projection_receipt_bytes_sha256"],
            "semantic_sha256": response["projection_receipt_semantic_sha256"],
        },
        {
            "size_bytes": response["screen_output_size_bytes"],
            "bytes_sha256": response["screen_output_bytes_sha256"],
            "semantic_sha256": response["screen_output_semantic_sha256"],
        },
        {
            "size_bytes": response["executable_artifact_size_bytes"],
            "bytes_sha256": response["executable_artifact_bytes_sha256"],
            "semantic_sha256": response["executable_artifact_bytes_sha256"],
        },
    )


def _execute_projection_phase(
    candidate_id: str,
    native_output_path: Path,
    projection_receipt_path: Path,
    screen_output_path: Path,
    executable_artifact_path: Path,
    config_path: Path,
    execution_context: Mapping[str, object],
    native_identity: Mapping[str, object],
    runtime: Mapping[str, object],
    campaign_epoch: int,
    attempt_sha256: str,
    request_sha256: str,
) -> Mapping[str, object]:
    spec = _candidate(candidate_id)
    expected_native = _native_identity({
        "native_output_size_bytes": native_identity.get("size_bytes"),
        "native_output_bytes_sha256": native_identity.get("bytes_sha256"),
        "native_output_semantic_sha256": native_identity.get("semantic_sha256"),
    })
    if _regular_file_identity(native_output_path, "rich native output") != (
        expected_native["size_bytes"], expected_native["bytes_sha256"]
    ):
        raise Campaign108Error("production native-output artifact bytes differ")
    native_bytes = _read_regular_bytes(native_output_path, "rich native output")
    native_value = _read_json_bytes(native_bytes, "rich native output")
    native_output = _validate_native_output_context(
        native_value, spec, execution_context
    )
    if (
        _pretty_json_identity(native_output)
        != (expected_native["size_bytes"], expected_native["bytes_sha256"])
        or native_output.get("aggregate_sha256")
        != expected_native["semantic_sha256"]
    ):
        raise Campaign108Error("rich native output identity differs")
    projected = _project_native_output(native_output)
    screen_output, projection_receipt, executable_bytes, projection_config = (
        _validate_projection(native_output, projected, spec)
    )
    if _read_regular_bytes(config_path, "candidate config") != projection_config:
        raise Campaign108Error("caller config bytes differ from screen projection")
    projection_bytes = _json_bytes(projection_receipt)
    screen_output_bytes = _json_bytes(screen_output)
    projection_identity = {
        "size_bytes": len(projection_bytes),
        "bytes_sha256": _sha256_bytes(projection_bytes),
        "semantic_sha256": _sha256(
            projection_receipt.get("projection_receipt_sha256"),
            "projection receipt digest",
        ),
    }
    screen_identity = {
        "size_bytes": len(screen_output_bytes),
        "bytes_sha256": _sha256_bytes(screen_output_bytes),
        "semantic_sha256": _sha256(
            screen_output.get("aggregate_sha256"), "screen output digest"
        ),
    }
    executable_identity = {
        "size_bytes": len(executable_bytes),
        "bytes_sha256": _sha256_bytes(executable_bytes),
        "semantic_sha256": _sha256_bytes(executable_bytes),
    }
    _exclusive_write(
        projection_receipt_path, projection_bytes, "projection receipt"
    )
    _exclusive_write(screen_output_path, screen_output_bytes, "screen output")
    _exclusive_write(
        executable_artifact_path, executable_bytes, "executable authority"
    )
    response = _postprocess_response(
        "projection", candidate_id, execution_context, expected_native,
        projection_identity, screen_identity, executable_identity,
        _sha256_bytes(projection_config), runtime, campaign_epoch,
        attempt_sha256, request_sha256,
    )
    del native_bytes, native_value, native_output, projected
    del screen_output, projection_receipt, projection_bytes, screen_output_bytes
    gc.collect()
    return response


def _execute_screen_phase(
    candidate_id: str,
    dataset_directory: Path,
    screen_output_path: Path,
    executable_artifact_path: Path,
    config_path: Path,
    cncp_path: Path,
    screen_result_path: Path,
    execution_context: Mapping[str, object],
    native_identity: Mapping[str, object],
    projection_response: Mapping[str, object],
    runtime: Mapping[str, object],
    campaign_epoch: int,
    attempt_sha256: str,
    request_sha256: str,
) -> Mapping[str, object]:
    projection = _verify_postprocess_response(
        projection_response, "projection", candidate_id,
        execution_context, runtime, native_identity, campaign_epoch,
        attempt_sha256, projection_response.get("request_sha256"),
    )
    projection_identity, screen_identity, executable_identity = (
        _projection_identities(projection)
    )
    for path, identity, where in (
        (screen_output_path, screen_identity, "screen output"),
        (executable_artifact_path, executable_identity, "executable authority"),
    ):
        if _regular_file_identity(path, where) != (
            identity["size_bytes"], identity["bytes_sha256"]
        ):
            raise Campaign108Error("%s changed before screen" % where)
    config_bytes = _read_regular_bytes(config_path, "candidate config")
    if _sha256_bytes(config_bytes) != projection["candidate_config_bytes_sha256"]:
        raise Campaign108Error("candidate config changed before screen")
    cncp_bytes = _read_regular_bytes(cncp_path, "CNCP")
    cncp = _read_json_bytes(cncp_bytes, "CNCP")
    screen108.validate_cncp(cncp)
    result = screen108.run_locked_screen108(
        dataset_directory, screen_output_path, executable_artifact_path,
        config_path, cncp,
    )
    try:
        result_digest = screen108.verify_screen108_result_envelope(result)
    except Exception as exc:
        raise _ScreenResultValidationError(
            "screen result envelope validation failed: %s" % exc
        ) from exc
    result_bytes = _json_bytes(result)
    result_identity = {
        "size_bytes": len(result_bytes),
        "bytes_sha256": _sha256_bytes(result_bytes),
        "semantic_sha256": result_digest,
    }
    _exclusive_write(screen_result_path, result_bytes, "screen108 result")
    response = _postprocess_response(
        "screen", candidate_id, execution_context, native_identity,
        projection_identity, screen_identity, executable_identity,
        str(projection["candidate_config_bytes_sha256"]), runtime,
        campaign_epoch, attempt_sha256, request_sha256,
        result_identity, str(projection["aggregate_sha256"]),
    )
    del config_bytes, cncp_bytes, cncp, result, result_bytes
    gc.collect()
    return response


def _execute_postprocess_verification_phase(
    candidate_id: str,
    native_output_path: Path,
    projection_receipt_path: Path,
    screen_output_path: Path,
    executable_artifact_path: Path,
    config_path: Path,
    execution_context: Mapping[str, object],
    native_identity: Mapping[str, object],
    projection_response: Mapping[str, object],
    runtime: Mapping[str, object],
    campaign_epoch: int,
    attempt_sha256: str,
    request_sha256: str,
) -> Mapping[str, object]:
    """Verify rich artifacts sequentially inside a fresh bounded child."""

    projection = _verify_postprocess_response(
        projection_response, "projection", candidate_id, execution_context,
        runtime, native_identity, campaign_epoch, attempt_sha256,
        projection_response.get("request_sha256"),
    )
    projection_identity, screen_identity, executable_identity = (
        _projection_identities(projection)
    )
    expected_native = _native_identity({
        "native_output_size_bytes": native_identity.get("size_bytes"),
        "native_output_bytes_sha256": native_identity.get("bytes_sha256"),
        "native_output_semantic_sha256": native_identity.get("semantic_sha256"),
    })
    for path, identity, where in (
        (native_output_path, expected_native, "rich native output"),
        (projection_receipt_path, projection_identity, "projection receipt"),
        (screen_output_path, screen_identity, "screen output"),
        (executable_artifact_path, executable_identity, "executable authority"),
    ):
        if _regular_file_identity(path, where) != (
            identity["size_bytes"], identity["bytes_sha256"]
        ):
            raise Campaign108Error("verification %s bytes differ" % where)
    if _regular_file_identity(config_path, "candidate config")[1] != projection[
        "candidate_config_bytes_sha256"
    ]:
        raise Campaign108Error("verification candidate config bytes differ")

    native = _validate_native_output_context(
        _read_json_bytes(
            _read_regular_bytes(native_output_path, "rich native output"),
            "rich native output",
        ),
        _candidate(candidate_id), execution_context,
    )
    if (
        _pretty_json_identity(native)
        != (expected_native["size_bytes"], expected_native["bytes_sha256"])
        or native.get("aggregate_sha256") != expected_native["semantic_sha256"]
    ):
        raise Campaign108Error("verification native artifact seal differs")
    replay_seal = _projection_replay_seal(native, _candidate(candidate_id))
    del native
    gc.collect()

    screen_output = _read_json_bytes(
        _read_regular_bytes(screen_output_path, "screen output"),
        "screen output",
    )
    if _pretty_json_identity(screen_output) != (
        screen_identity["size_bytes"], screen_identity["bytes_sha256"]
    ):
        raise Campaign108Error("verification screen-output bytes differ")
    projected_digest = _validate_screen_from_replay_seal(
        screen_output, replay_seal, executable_identity["bytes_sha256"],
        str(projection["candidate_config_bytes_sha256"]),
    )
    if projected_digest != screen_identity["semantic_sha256"]:
        raise Campaign108Error("verification screen-output seal differs")
    del screen_output
    gc.collect()

    projection_receipt = _read_json_bytes(
        _read_regular_bytes(projection_receipt_path, "projection receipt"),
        "projection receipt",
    )
    if _pretty_json_identity(projection_receipt) != (
        projection_identity["size_bytes"],
        projection_identity["bytes_sha256"],
    ):
        raise Campaign108Error("verification projection-receipt bytes differ")
    receipt_digest = _validate_receipt_from_replay_seal(
        projection_receipt, replay_seal, projected_digest,
        executable_identity["bytes_sha256"],
        str(projection["candidate_config_bytes_sha256"]),
    )
    if receipt_digest != projection_identity["semantic_sha256"]:
        raise Campaign108Error("verification projection-receipt seal differs")
    del projection_receipt, replay_seal
    gc.collect()

    response = _postprocess_response(
        "verification", candidate_id, execution_context, expected_native,
        projection_identity, screen_identity, executable_identity,
        str(projection["candidate_config_bytes_sha256"]), runtime,
        campaign_epoch, attempt_sha256, request_sha256, None,
        str(projection["aggregate_sha256"]),
    )
    return response


def _invoke_postprocess_phase(
    mode: str,
    candidate_id: str,
    dataset_directory: Path,
    config_path: Path,
    cncp_path: Path,
    paths: Mapping[str, Path],
    execution_context: Mapping[str, object],
    native_identity: Mapping[str, object],
    runtime: Mapping[str, object],
    campaign_epoch: int,
    attempt_sha256: str,
    expected_projection_response: Optional[Mapping[str, object]] = None,
) -> Mapping[str, object]:
    request = _postprocess_request(
        mode, candidate_id, dataset_directory, config_path, cncp_path, paths,
        execution_context, native_identity, runtime, campaign_epoch,
        attempt_sha256,
        expected_projection_response,
    )
    command = (
        str(Path(sys.executable).resolve()), "-I", "-S", "-B",
        str(_POSTPROCESS_WORKER_PATH), mode,
    )
    try:
        completed = _run_capped_subprocess(command, canonical_json_bytes(request))
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Campaign108Error("postprocess phase failed or timed out") from exc
    if mode == "screen" and completed.returncode == 72:
        raise _ScreenResultValidationError(
            "screen result envelope validation failed"
        )
    if completed.returncode != 0:
        raise Campaign108Error("postprocess phase returned nonzero")
    if completed.stderr != b"" or not completed.stdout:
        raise Campaign108Error("postprocess phase output framing differs")
    try:
        response = json.loads(completed.stdout.decode("utf-8"))
    except (UnicodeError, ValueError) as exc:
        raise Campaign108Error("postprocess phase stdout is not JSON") from exc
    if canonical_json_bytes(response) != completed.stdout:
        raise Campaign108Error("postprocess phase stdout is noncanonical")
    return _verify_postprocess_response(
        response, mode, candidate_id, execution_context, runtime,
        native_identity, campaign_epoch, attempt_sha256,
        request["request_sha256"],
    )


def _bounded_pll_output(
    bundle: NeutralAdapterView, baseline_holder: list
) -> Mapping[str, object]:
    """Run the locked PLL, releasing its baseline before envelope sealing."""

    if len(baseline_holder) != 1:
        raise Campaign108Error("PLL baseline holder differs")
    baseline = baseline_holder.pop()
    windows = pll_output._bound_windows(bundle, baseline)
    adapter_sha = bundle.provenance_seal.get("aggregate_sha256")
    neutral_sha = baseline.neutral_input_sha256
    dependencies = pll_output.executable_dependency_manifest()
    output_windows = [
        pll_output._replay_window(window, generation)
        for generation, window in enumerate(windows)
    ]
    del baseline, windows
    gc.collect()
    body = {
        "schema": pll_output.CANDIDATE_OUTPUT_SCHEMA,
        "candidate_id": pll_output.CANDIDATE_ID,
        "adapter_aggregate_sha256": pll_output._sha256(
            adapter_sha, "adapter aggregate"
        ),
        "neutral_input_sha256": pll_output._sha256(
            neutral_sha, "neutral input"
        ),
        "candidate_executable_sha256": _bounded_canonical_sha256(dependencies),
        "candidate_executable_dependencies": dependencies,
        "candidate_config_sha256": pll_output.locked_config_sha256(),
        "windows": output_windows,
    }
    return dict(body, aggregate_sha256=_bounded_canonical_sha256(body))


def _execute_candidate_phase(
    mode: str,
    candidate_id: str,
    dataset_directory: Path,
    native_output_path: Path,
    expected_execution_context: Mapping[str, object],
    expected_native_output: Optional[Mapping[str, object]] = None,
) -> Mapping[str, object]:
    """Execute one phase locally; production and verification use new processes."""

    if mode not in ("production", "verification"):
        raise Campaign108Error("candidate phase mode is not fixed dispatch")
    spec = _candidate(candidate_id)
    path = Path(native_output_path)
    expected_path = _artifact_paths(path.parent, candidate_id)["native_output"]
    if (
        path.resolve() != expected_path.resolve()
        or path.parent.is_symlink()
        or not path.parent.is_dir()
    ):
        raise Campaign108Error("candidate phase native-output path differs")

    bundle = _build_verified_stage3_adapter(Path(dataset_directory))
    neutral = _neutral_view(bundle)
    baseline = _compact_neutral_baseline_view(neutral)
    context = _execution_context(neutral, baseline)
    expected_context = _verify_execution_context(expected_execution_context)
    if context != expected_context:
        raise Campaign108Error("candidate phase execution context differs")
    del bundle
    gc.collect()

    if mode == "verification":
        if path.is_symlink() or not path.is_file():
            raise Campaign108Error("production native output is missing or aliased")
        if not isinstance(expected_native_output, Mapping):
            raise Campaign108Error("verification native identity is missing")
        expected_size = expected_native_output.get(
            "size_bytes", expected_native_output.get("native_output_size_bytes")
        )
        expected_bytes_sha = expected_native_output.get(
            "bytes_sha256",
            expected_native_output.get("native_output_bytes_sha256"),
        )
        expected_semantic_sha = expected_native_output.get(
            "semantic_sha256",
            expected_native_output.get("native_output_semantic_sha256"),
        )
        production_size, production_bytes_sha = _regular_file_identity(
            path, "production native output"
        )
        if (
            production_size != expected_size
            or production_bytes_sha != expected_bytes_sha
        ):
            raise Campaign108Error("production native output identity differs")
    elif expected_native_output is not None:
        raise Campaign108Error("production native identity differs")

    patched_module = {
        "RG3": rg3_output,
        "DSPB": dspb_output,
        "PLL": pll_output,
    }[spec.authority_name]
    original_canonical_sha256 = patched_module.canonical_sha256
    patched_module.canonical_sha256 = _bounded_canonical_sha256
    try:
        if spec.authority_name in ("RG3", "DSPB"):
            del baseline
            gc.collect()
            produced = spec.adapter(neutral, None)  # type: ignore[arg-type]
        elif spec.adapter is _dispatch_pll:
            baseline_holder = [baseline]
            del baseline
            produced = _bounded_pll_output(neutral, baseline_holder)
        else:
            produced = spec.adapter(neutral, baseline)
            del baseline
            gc.collect()
    finally:
        patched_module.canonical_sha256 = original_canonical_sha256
    output = _validate_native_output_context(produced, spec, context)
    del produced
    gc.collect()
    output_semantic = str(output["aggregate_sha256"])
    output_size, output_bytes_sha = _stream_native_output(path, output, mode)

    if mode == "verification" and (
        output_size != production_size
        or output_bytes_sha != expected_bytes_sha
        or output_semantic != expected_semantic_sha
    ):
        raise Campaign108Error("verifier replay rich output is not byte-identical")
    return {
        "adapter_aggregate_sha256": context["adapter_aggregate_sha256"],
        "neutral_input_sha256": context["neutral_input_sha256"],
        "execution_context_sha256": context["aggregate_sha256"],
        "native_output_size_bytes": output_size,
        "native_output_bytes_sha256": output_bytes_sha,
        "native_output_semantic_sha256": output_semantic,
    }


def _dispatch_rg3(
    bundle: NeutralAdapterView, baseline: NeutralBaselineView
) -> Mapping[str, object]:
    del baseline
    return rg3_output.generate_locked_rg3_output(
        bundle.neutral_registry,
        bundle.event_streams,
        bundle.pose_streams,
        str(bundle.provenance_seal["aggregate_sha256"]),
    )


def _dispatch_dspb(
    bundle: NeutralAdapterView, baseline: NeutralBaselineView
) -> Mapping[str, object]:
    del baseline
    return dspb_output.generate_dspb_candidate_output(
        bundle.neutral_registry,
        bundle.event_streams,
        bundle.pose_streams,
        str(bundle.provenance_seal["aggregate_sha256"]),
    )


def _dispatch_pll(
    bundle: NeutralAdapterView, baseline: NeutralBaselineView
) -> Mapping[str, object]:
    return pll_output.generate_locked_pll_output(bundle, baseline)


def _candidate_registry() -> Mapping[str, FrozenCandidate]:
    rows = (
        FrozenCandidate(
            "RG3", "rg3", RG3_ID, rg3_output.CANDIDATE_OUTPUT_SCHEMA,
            _dispatch_rg3, bytes(rg3_output.RG3_CONFIG_BYTES),
            lambda: rg3_output.RG3_EXECUTABLE_SHA256,
        ),
        FrozenCandidate(
            "DSPB", "dspb", DSPB_ID, dspb_output.CANDIDATE_OUTPUT_SCHEMA,
            _dispatch_dspb, bytes(dspb_output.locked_dspb_config_bytes()),
            dspb_output.locked_dspb_executable_sha256,
        ),
        FrozenCandidate(
            "PLL", "pll", SO3_PLL_ID, pll_output.CANDIDATE_OUTPUT_SCHEMA,
            _dispatch_pll, bytes(pll_output.locked_config_bytes()),
            pll_output.generator_executable_sha256,
        ),
    )
    if tuple(row.candidate_id for row in rows) != FROZEN_CANDIDATE_IDS:
        raise Campaign108Error("native candidate IDs differ from authority")
    return MappingProxyType({row.candidate_id: row for row in rows})


_CANDIDATES = _candidate_registry()


def _candidate(candidate_id: object) -> FrozenCandidate:
    if type(candidate_id) is not str or candidate_id not in _CANDIDATES:
        raise Campaign108Error("candidate ID is not in the frozen Stage3 registry")
    return _CANDIDATES[candidate_id]


def frozen_candidate_config_bytes(candidate_id: str) -> bytes:
    """Return the adapter config expected from the candidate-neutral projector."""

    return bytes(_candidate(candidate_id).config_bytes)


def frozen_candidate_config(candidate_id: str) -> Mapping[str, object]:
    return _read_json_bytes(
        frozen_candidate_config_bytes(candidate_id), "locked candidate config"
    )


def _campaign_authority(
    spec: FrozenCandidate,
) -> Tuple[Mapping[str, object], Mapping[str, object], Tuple[Tuple[Path, bytes], ...]]:
    try:
        campaign = candidate_authority.build_campaign_authority(_repo_root())
        candidate_authority.verify_campaign_authority(campaign, _repo_root())
    except candidate_authority.CandidateAuthorityError as exc:
        raise Campaign108Error("candidate source authority differs") from exc
    manifests = campaign.get("candidates")
    if not isinstance(manifests, list):
        raise Campaign108Error("campaign authority candidate schema differs")
    selected = next(
        (
            row for row in manifests
            if isinstance(row, Mapping) and row.get("candidate") == spec.authority_name
        ),
        None,
    )
    if not isinstance(selected, Mapping):
        raise Campaign108Error("candidate authority is missing")
    if selected.get("native_candidate_id") != spec.candidate_id:
        raise Campaign108Error("candidate authority native ID differs")
    try:
        candidate_authority.verify_candidate_authority(selected, _repo_root())
    except candidate_authority.CandidateAuthorityError as exc:
        raise Campaign108Error("candidate source authority differs") from exc
    snapshots = []
    dependencies = selected.get("dependencies")
    if not isinstance(dependencies, list) or not dependencies:
        raise Campaign108Error("candidate source closure is empty")
    for row in dependencies:
        if not isinstance(row, Mapping):
            raise Campaign108Error("candidate source closure schema differs")
        relative = row.get("path")
        if type(relative) is not str:
            raise Campaign108Error("candidate source path differs")
        path = _repo_root() / relative
        payload = _read_bytes(path, "candidate source")
        if _sha256_bytes(payload) != row.get("sha256"):
            raise Campaign108Error("candidate source digest differs")
        snapshots.append((path, payload))
    return campaign, selected, tuple(snapshots)


def _check_authority_unchanged(
    campaign: Mapping[str, object], snapshots: Sequence[Tuple[Path, bytes]]
) -> None:
    for path, payload in snapshots:
        if _read_bytes(path, "candidate source") != payload:
            raise Campaign108Error("candidate source changed during the single attempt")
    try:
        candidate_authority.verify_campaign_authority(campaign, _repo_root())
    except candidate_authority.CandidateAuthorityError as exc:
        raise Campaign108Error("candidate source authority changed") from exc


def _validate_native_output_context(
    value: object,
    spec: FrozenCandidate,
    execution_context: Mapping[str, object],
) -> Mapping[str, object]:
    """Validate a reopened artifact using only its compact preflight seal."""

    context = _verify_execution_context(execution_context)
    if not isinstance(value, Mapping):
        raise Campaign108Error("native adapter output must be an object")
    output = dict(value)
    required = {
        "schema", "candidate_id", "adapter_aggregate_sha256",
        "neutral_input_sha256", "candidate_executable_sha256",
        "candidate_config_sha256", "windows", "aggregate_sha256",
    }
    if not required.issubset(output):
        raise Campaign108Error("native adapter output field schema differs")
    unsigned = dict(output)
    supplied = unsigned.pop("aggregate_sha256", None)
    if (
        output.get("schema") != spec.native_schema
        or output.get("candidate_id") != spec.candidate_id
        or output.get("adapter_aggregate_sha256")
        != context["adapter_aggregate_sha256"]
        or output.get("neutral_input_sha256")
        != context["neutral_input_sha256"]
        or output.get("candidate_executable_sha256") != spec.executable_sha256()
        or output.get("candidate_config_sha256")
        != _sha256_bytes(spec.config_bytes)
        or supplied != _bounded_canonical_sha256(unsigned)
    ):
        raise Campaign108Error("native adapter seal or frozen binding differs")
    windows = output.get("windows")
    if not isinstance(windows, list) or [
        row.get("window_id") if isinstance(row, Mapping) else None
        for row in windows
    ] != context["ordered_window_ids"]:
        raise Campaign108Error("native adapter changed window IDs")
    return output


def _project_native_output(native_output: Mapping[str, object]) -> object:
    if _screen_projection is None:
        raise Campaign108Error("screen projection implementation is unavailable")
    try:
        return _screen_projection.project_native_output(native_output)
    except Exception as exc:
        raise Campaign108Error("screen projection failed") from exc


def _projection_parts(value: object) -> Tuple[Mapping[str, object], Mapping[str, object], bytes, bytes]:
    try:
        screen_output = value.screen_output  # type: ignore[attr-defined]
        receipt = value.projection_receipt  # type: ignore[attr-defined]
        executable = value.executable_artifact_bytes  # type: ignore[attr-defined]
        config = value.config_bytes  # type: ignore[attr-defined]
    except AttributeError as exc:
        raise Campaign108Error("screen projection result schema differs") from exc
    if not isinstance(screen_output, Mapping) or not isinstance(receipt, Mapping):
        raise Campaign108Error("screen projection mappings differ")
    if type(executable) is not bytes or not executable:
        raise Campaign108Error("screen executable artifact bytes differ")
    if type(config) is not bytes or not config:
        raise Campaign108Error("screen config bytes differ")
    return dict(screen_output), dict(receipt), executable, config


def _expected_screen_event(
    native_event: Mapping[str, object], candidate_id: str
) -> Mapping[str, object]:
    route_map = {
        "CANDIDATE": "candidate",
        "CURRENT_CAV": "current_cav",
        "FRESH_ZOH": "fresh_zoh",
        "SENSOR_FIXED": "sensor_fixed",
    }
    route = route_map.get(native_event.get("route"))
    if route is None:
        raise Campaign108Error("native route cannot be projected")
    used = native_event.get("candidate_used")
    if type(used) is not bool:
        raise Campaign108Error("native candidate-use evidence differs")
    fallback_reason = native_event.get("fallback_reason")
    if not used and route == "current_cav":
        fallback_reason = "candidate_failure"
    return {
        "event_id": native_event.get("event_id"),
        "event_content_sha256": native_event.get("event_content_sha256"),
        "occurrence_cycle": native_event.get("occurrence_cycle"),
        "decision_cycle": native_event.get("decision_cycle"),
        "model_id": candidate_id if used else "CURRENT_CAV",
        "predictor_state_version": native_event.get("predictor_state_version"),
        "used_pose_ids": native_event.get("used_pose_ids"),
        "route": route,
        "candidate_attempted": native_event.get("candidate_attempted"),
        "candidate_used": used,
        "fallback_reason": fallback_reason,
        "world_ray": native_event.get("world_ray") if used else None,
    }


def _projection_replay_seal(
    native_output: Mapping[str, object], spec: FrozenCandidate
) -> Mapping[str, object]:
    """Reduce one decoded native graph to window-level semantic digests."""

    native_windows = native_output.get("windows")
    if not isinstance(native_windows, list):
        raise Campaign108Error("native projection windows differ")
    rows = []
    for native_window in native_windows:
        if not isinstance(native_window, Mapping):
            raise Campaign108Error("native projection window schema differs")
        native_events = native_window.get("events")
        if not isinstance(native_events, list):
            raise Campaign108Error("native projection events differ")

        def projected_events() -> Iterator[object]:
            for native_event in native_events:
                if not isinstance(native_event, Mapping):
                    raise Campaign108Error(
                        "native projection event schema differs"
                    )
                projected = _expected_screen_event(
                    native_event, spec.candidate_id
                )
                yield dict(
                    projected,
                    decision_sha256=_bounded_canonical_sha256(projected),
                )

        def event_bindings() -> Iterator[object]:
            for native_event in native_events:
                if not isinstance(native_event, Mapping):
                    raise Campaign108Error(
                        "native projection event schema differs"
                    )
                projected = _expected_screen_event(
                    native_event, spec.candidate_id
                )
                yield {
                    "event_id": native_event.get("event_id"),
                    "source_decision_sha256": native_event.get(
                        "decision_sha256"
                    ),
                    "projected_decision_sha256": _bounded_canonical_sha256(
                        projected
                    ),
                }

        source_window_sha = native_window.get("window_sha256")
        if source_window_sha is None:
            source_window_sha = _bounded_canonical_sha256(native_window)
        rows.append({
            "window_id": native_window.get("window_id"),
            "source_window_sha256": source_window_sha,
            "source_events_sha256": native_window.get("events_sha256"),
            "projected_events_sha256": _bounded_sequence_sha256(
                projected_events()
            ),
            "event_bindings_sha256": _bounded_sequence_sha256(
                event_bindings()
            ),
        })
    return {
        "native_schema": native_output.get("schema"),
        "candidate_id": spec.candidate_id,
        "adapter_aggregate_sha256": native_output.get(
            "adapter_aggregate_sha256"
        ),
        "neutral_input_sha256": native_output.get("neutral_input_sha256"),
        "candidate_executable_sha256": native_output.get(
            "candidate_executable_sha256"
        ),
        "candidate_config_sha256": native_output.get(
            "candidate_config_sha256"
        ),
        "native_aggregate_sha256": native_output.get("aggregate_sha256"),
        "windows": rows,
    }


def _validate_screen_from_replay_seal(
    screen_output: Mapping[str, object],
    replay_seal: Mapping[str, object],
    executable_sha256: str,
    config_sha256: str,
) -> str:
    """Validate one decoded screen graph against a compact native seal."""

    required = {
        "schema", "candidate_id", "adapter_aggregate_sha256",
        "neutral_input_sha256", "candidate_executable_sha256",
        "candidate_config_sha256", "windows", "aggregate_sha256",
    }
    unsigned = dict(screen_output)
    supplied = unsigned.pop("aggregate_sha256", None)
    expected_windows = replay_seal.get("windows")
    screen_windows = screen_output.get("windows")
    if (
        set(screen_output) != required
        or screen_output.get("schema") != screen108.CANDIDATE_OUTPUT_SCHEMA
        or screen_output.get("candidate_id") != replay_seal.get("candidate_id")
        or screen_output.get("adapter_aggregate_sha256")
        != replay_seal.get("adapter_aggregate_sha256")
        or screen_output.get("neutral_input_sha256")
        != replay_seal.get("neutral_input_sha256")
        or screen_output.get("candidate_executable_sha256")
        != executable_sha256
        or screen_output.get("candidate_config_sha256") != config_sha256
        or supplied != _bounded_canonical_sha256(unsigned)
        or not isinstance(expected_windows, list)
        or not isinstance(screen_windows, list)
        or len(screen_windows) != len(expected_windows)
    ):
        raise Campaign108Error("screen projection binding differs")
    for projected_window, expected in zip(screen_windows, expected_windows):
        if (
            not isinstance(projected_window, Mapping)
            or not isinstance(expected, Mapping)
            or set(projected_window) != {
                "window_id", "events", "events_sha256"
            }
        ):
            raise Campaign108Error("screen projection window schema differs")
        projected_events = projected_window.get("events")
        if (
            not isinstance(projected_events, list)
            or projected_window.get("window_id") != expected.get("window_id")
            or projected_window.get("events_sha256")
            != _bounded_canonical_sha256(projected_events)
            or projected_window.get("events_sha256")
            != expected.get("projected_events_sha256")
        ):
            raise Campaign108Error("screen projection event population differs")
    return _sha256(supplied, "projected screen output digest")


def _validate_receipt_from_replay_seal(
    receipt: Mapping[str, object],
    replay_seal: Mapping[str, object],
    projected_aggregate_sha256: str,
    executable_sha256: str,
    config_sha256: str,
) -> str:
    """Validate one decoded projection receipt after screen graph release."""

    receipt_fields = {
        "schema", "candidate_id", "native_schema", "native_aggregate_sha256",
        "projected_aggregate_sha256", "candidate_executable_sha256",
        "candidate_config_sha256", "windows", "projection_receipt_sha256",
    }
    receipt_unsigned = dict(receipt)
    receipt_digest = receipt_unsigned.pop("projection_receipt_sha256", None)
    expected_windows = replay_seal.get("windows")
    receipt_windows = receipt.get("windows")
    if (
        set(receipt) != receipt_fields
        or type(receipt.get("schema")) is not str
        or receipt.get("candidate_id") != replay_seal.get("candidate_id")
        or receipt.get("native_schema") != replay_seal.get("native_schema")
        or receipt.get("native_aggregate_sha256")
        != replay_seal.get("native_aggregate_sha256")
        or receipt.get("projected_aggregate_sha256")
        != projected_aggregate_sha256
        or receipt.get("candidate_executable_sha256") != executable_sha256
        or receipt.get("candidate_config_sha256") != config_sha256
        or receipt_digest != _bounded_canonical_sha256(receipt_unsigned)
        or not isinstance(expected_windows, list)
        or not isinstance(receipt_windows, list)
        or len(receipt_windows) != len(expected_windows)
    ):
        raise Campaign108Error("screen projection receipt seal differs")
    window_fields = {
        "window_id", "source_window_sha256", "source_events_sha256",
        "projected_events_sha256", "event_bindings",
        "event_bindings_sha256", "window_projection_sha256",
    }
    for receipt_window, expected in zip(receipt_windows, expected_windows):
        if (
            not isinstance(receipt_window, Mapping)
            or not isinstance(expected, Mapping)
            or set(receipt_window) != window_fields
        ):
            raise Campaign108Error("screen projection receipt windows differ")
        event_bindings = receipt_window.get("event_bindings")
        window_unsigned = dict(receipt_window)
        window_digest = window_unsigned.pop("window_projection_sha256", None)
        if (
            not isinstance(event_bindings, list)
            or receipt_window.get("window_id") != expected.get("window_id")
            or receipt_window.get("source_window_sha256")
            != expected.get("source_window_sha256")
            or receipt_window.get("source_events_sha256")
            != expected.get("source_events_sha256")
            or receipt_window.get("projected_events_sha256")
            != expected.get("projected_events_sha256")
            or receipt_window.get("event_bindings_sha256")
            != _bounded_canonical_sha256(event_bindings)
            or receipt_window.get("event_bindings_sha256")
            != expected.get("event_bindings_sha256")
            or window_digest != _bounded_canonical_sha256(window_unsigned)
        ):
            raise Campaign108Error("screen projection receipt window differs")
    return _sha256(receipt_digest, "projection receipt digest")


def _validate_projection(
    native_output: Mapping[str, object],
    projection: object,
    spec: FrozenCandidate,
) -> Tuple[Mapping[str, object], Mapping[str, object], bytes, bytes]:
    screen_output, receipt, executable, config = _projection_parts(projection)
    required = {
        "schema", "candidate_id", "adapter_aggregate_sha256",
        "neutral_input_sha256", "candidate_executable_sha256",
        "candidate_config_sha256", "windows", "aggregate_sha256",
    }
    if set(screen_output) != required:
        raise Campaign108Error("projected screen output field schema differs")
    unsigned = dict(screen_output)
    supplied = unsigned.pop("aggregate_sha256", None)
    native_windows = native_output["windows"]
    native_ids = [
        row.get("window_id") if isinstance(row, Mapping) else None
        for row in native_windows  # type: ignore[union-attr]
    ]
    screen_windows = screen_output.get("windows")
    screen_ids = [
        row.get("window_id") if isinstance(row, Mapping) else None
        for row in screen_windows
    ] if isinstance(screen_windows, list) else None
    if (
        screen_output.get("schema") != screen108.CANDIDATE_OUTPUT_SCHEMA
        or screen_output.get("candidate_id") != spec.candidate_id
        or screen_output.get("adapter_aggregate_sha256")
        != native_output.get("adapter_aggregate_sha256")
        or screen_output.get("neutral_input_sha256")
        != native_output.get("neutral_input_sha256")
        or screen_output.get("candidate_executable_sha256")
        != _sha256_bytes(executable)
        or screen_output.get("candidate_config_sha256") != _sha256_bytes(config)
        or supplied != canonical_sha256(unsigned)
        or screen_ids != native_ids
    ):
        raise Campaign108Error("screen projection binding differs")

    receipt_windows = receipt.get("windows")
    if not isinstance(receipt_windows, list) or len(receipt_windows) != len(native_ids):
        raise Campaign108Error("screen projection receipt windows differ")
    for native_window, projected_window, receipt_window in zip(
        native_windows, screen_windows, receipt_windows  # type: ignore[arg-type]
    ):
        if (
            not isinstance(native_window, Mapping)
            or not isinstance(projected_window, Mapping)
            or not isinstance(receipt_window, Mapping)
            or set(projected_window) != {"window_id", "events", "events_sha256"}
        ):
            raise Campaign108Error("screen projection window schema differs")
        native_events = native_window.get("events")
        projected_events = projected_window.get("events")
        if (
            not isinstance(native_events, list)
            or not isinstance(projected_events, list)
            or len(native_events) != len(projected_events)
            or projected_window.get("events_sha256")
            != canonical_sha256(projected_events)
        ):
            raise Campaign108Error("screen projection event population differs")
        event_bindings = []
        for native_event, projected_event in zip(native_events, projected_events):
            if not isinstance(native_event, Mapping) or not isinstance(projected_event, Mapping):
                raise Campaign108Error("screen projection event schema differs")
            projected_body = dict(projected_event)
            projected_digest = projected_body.pop("decision_sha256", None)
            if (
                projected_body != _expected_screen_event(native_event, spec.candidate_id)
                or projected_digest != canonical_sha256(projected_body)
            ):
                raise Campaign108Error("screen projection decision substitution differs")
            event_bindings.append({
                "event_id": native_event.get("event_id"),
                "source_decision_sha256": native_event.get("decision_sha256"),
                "projected_decision_sha256": projected_digest,
            })
        source_window_sha = native_window.get("window_sha256")
        if source_window_sha is None:
            source_window_sha = canonical_sha256(native_window)
        receipt_window_body = {
            "window_id": native_window.get("window_id"),
            "source_window_sha256": source_window_sha,
            "source_events_sha256": native_window.get("events_sha256"),
            "projected_events_sha256": projected_window.get("events_sha256"),
            "event_bindings": event_bindings,
            "event_bindings_sha256": canonical_sha256(event_bindings),
        }
        expected_receipt_window = dict(
            receipt_window_body,
            window_projection_sha256=canonical_sha256(receipt_window_body),
        )
        if dict(receipt_window) != expected_receipt_window:
            raise Campaign108Error("screen projection receipt window differs")
    receipt_fields = {
        "schema", "candidate_id", "native_schema", "native_aggregate_sha256",
        "projected_aggregate_sha256", "candidate_executable_sha256",
        "candidate_config_sha256", "windows", "projection_receipt_sha256",
    }
    receipt_unsigned = dict(receipt)
    receipt_digest = receipt_unsigned.pop("projection_receipt_sha256", None)
    if (
        set(receipt) != receipt_fields
        or type(receipt.get("schema")) is not str
        or receipt.get("candidate_id") != spec.candidate_id
        or receipt.get("native_schema") != native_output.get("schema")
        or receipt.get("native_aggregate_sha256")
        != native_output.get("aggregate_sha256")
        or receipt.get("projected_aggregate_sha256") != supplied
        or receipt.get("candidate_executable_sha256") != _sha256_bytes(executable)
        or receipt.get("candidate_config_sha256") != _sha256_bytes(config)
        or receipt_digest != canonical_sha256(receipt_unsigned)
    ):
        raise Campaign108Error("screen projection receipt seal differs")
    return screen_output, receipt, executable, config


def _artifact(path: Path, payload: bytes, semantic_sha256: str) -> Mapping[str, object]:
    return {
        "path": path.name,
        "size_bytes": len(payload),
        "sha256": _sha256_bytes(payload),
        "semantic_sha256": _sha256(semantic_sha256, "artifact semantic digest"),
    }


def _raw_artifact(path: Path, payload: bytes) -> Mapping[str, object]:
    return {
        "path": path.name,
        "size_bytes": len(payload),
        "sha256": _sha256_bytes(payload),
    }


def _artifact_from_identity(
    path: Path, identity: Mapping[str, object], semantic_sha256: str
) -> Mapping[str, object]:
    size = identity.get("size_bytes")
    digest = identity.get("bytes_sha256")
    if type(size) is not int or size <= 0:
        raise Campaign108Error("artifact identity size differs")
    return {
        "path": path.name,
        "size_bytes": size,
        "sha256": _sha256(digest, "artifact byte digest"),
        "semantic_sha256": _sha256(
            semantic_sha256, "artifact semantic digest"
        ),
    }


def _check_unchanged(path: Path, expected: bytes, where: str) -> None:
    if _read_bytes(path, where) != expected:
        raise Campaign108Error("%s changed during the single attempt" % where)


def _check_regular_identity(
    path: Path, identity: Mapping[str, object], where: str
) -> None:
    if _regular_file_identity(path, where) != (
        identity.get("size_bytes"), identity.get("bytes_sha256")
    ):
        raise Campaign108Error("%s changed during the single attempt" % where)


class _SequentialArtifactReader:
    """Reopen one immutable artifact at a time without retaining a cache."""

    def __init__(
        self,
        paths: Mapping[str, Path],
        identities: Mapping[str, Mapping[str, object]],
    ) -> None:
        self._paths = paths
        self._identities = identities

    def payload(self, name: str) -> bytes:
        identity = self._identities[name]
        payload = _read_regular_bytes(
            self._paths[name], "%s artifact" % name
        )
        if (len(payload), _sha256_bytes(payload)) != (
            identity["size_bytes"], identity["sha256"]
        ):
            raise Campaign108Error("campaign artifact bytes differ")
        return payload

    def json(self, name: str) -> Mapping[str, object]:
        payload = self.payload(name)
        value = _read_json_bytes(payload, "%s artifact" % name)
        if _json_bytes(value) != payload:
            raise Campaign108Error("campaign artifact bytes are noncanonical")
        return value


def _artifact_paths(campaign_directory: Path, candidate_id: str) -> Mapping[str, Path]:
    stem = _candidate(candidate_id).artifact_stem
    return {
        "attempt": campaign_directory / (stem + ".attempt.json"),
        "campaign_authority": campaign_directory / (stem + ".campaign-authority.json"),
        "phase_authority": campaign_directory / (stem + ".phase-authority.json"),
        "postprocess_authority": campaign_directory
        / (stem + ".postprocess-authority.json"),
        "native_output": campaign_directory / (stem + ".native-output.json"),
        "projection_receipt": campaign_directory / (stem + ".projection-receipt.json"),
        "screen_output": campaign_directory / (stem + ".screen-output.json"),
        "executable_artifact": campaign_directory / (stem + ".executable-authority"),
        "generator_evidence": campaign_directory / (stem + ".generator-evidence.json"),
        "replay": campaign_directory / (stem + ".replay.json"),
        "screen_result": campaign_directory / (stem + ".screen108-result.json"),
        "campaign_receipt": campaign_directory / (stem + ".campaign-receipt.json"),
        "failure_receipt": campaign_directory / (stem + ".failure-receipt.json"),
    }


def _campaign_epoch(value: object) -> int:
    if type(value) is not int or value < 1:
        raise Campaign108Error("campaign epoch must be a positive integer")
    return value


def _validate_predecessor_bindings(
    value: object,
    aggregate: object,
    campaign_epoch: int,
    candidate_id: str,
) -> Tuple[Mapping[str, object], ...]:
    if not isinstance(value, list):
        raise Campaign108Error("failure predecessor bindings differ")
    _sha256(aggregate, "predecessor failure aggregate")
    if canonical_sha256(value) != aggregate:
        raise Campaign108Error("failure predecessor aggregate differs")
    rows = []
    for row in value:
        if not isinstance(row, Mapping) or set(row) != {
            "candidate_id", "campaign_epoch", "attempt_sha256",
            "failure_receipt_sha256", "artifact_sha256",
        }:
            raise Campaign108Error("failure predecessor binding schema differs")
        if (
            type(row.get("candidate_id")) is not str
            or row.get("campaign_epoch") != campaign_epoch - 1
        ):
            raise Campaign108Error("failure predecessor epoch or candidate differs")
        for field in (
            "attempt_sha256", "failure_receipt_sha256", "artifact_sha256"
        ):
            _sha256(row.get(field), "failure predecessor %s" % field)
        rows.append(dict(row))
    expected = sorted(
        rows,
        key=lambda row: (str(row["candidate_id"]), str(row["failure_receipt_sha256"])),
    )
    if rows != expected or len({row["candidate_id"] for row in rows}) != len(rows):
        raise Campaign108Error("failure predecessor order or uniqueness differs")
    if campaign_epoch == 1:
        if rows:
            raise Campaign108Error("campaign epoch 1 cannot have predecessors")
    elif not rows or candidate_id not in {row["candidate_id"] for row in rows}:
        raise Campaign108Error("candidate predecessor failure is missing")
    return tuple(rows)


def verify_campaign108_failure_receipt(
    receipt: Mapping[str, object],
    campaign_directory: Optional[Path] = None,
) -> str:
    """Verify a sealed failed attempt and, when supplied, its artifact bytes."""

    required = {
        "schema", "status", "candidate_id", "authority_name",
        "campaign_epoch", "attempt_index", "attempt_sha256",
        "predecessor_failures", "predecessor_failures_sha256",
        "failure_stage", "exception_type", "exception_message",
        "exception_message_sha256", "native_output_sealed", "screen_started",
        "score_computed", "labels_accessed", "retry_allowed",
        "tuning_allowed", "artifacts", "failure_receipt_sha256",
    }
    if not isinstance(receipt, Mapping) or set(receipt) != required:
        raise Campaign108Error("failure receipt field schema differs")
    if (
        receipt.get("schema") != FAILURE_SCHEMA
        or receipt.get("status") != "CAMPAIGN_SINGLE_ATTEMPT_FAILED"
        or type(receipt.get("candidate_id")) is not str
        or type(receipt.get("authority_name")) is not str
        or _campaign_epoch(receipt.get("campaign_epoch")) < 1
        or receipt.get("attempt_index") != 1
        or receipt.get("failure_stage") not in _FAILURE_STAGES
        or type(receipt.get("exception_type")) is not str
        or not receipt.get("exception_type")
        or type(receipt.get("exception_message")) is not str
        or _sha256_bytes(
            str(receipt.get("exception_message")).encode("utf-8")
        ) != receipt.get("exception_message_sha256")
        or any(
            type(receipt.get(field)) is not bool
            for field in (
                "native_output_sealed", "screen_started", "score_computed",
                "labels_accessed", "retry_allowed", "tuning_allowed",
            )
        )
        or receipt.get("retry_allowed") is not False
        or receipt.get("tuning_allowed") is not False
        or (receipt.get("score_computed") is True and receipt.get("screen_started") is not True)
        or (receipt.get("labels_accessed") is True and receipt.get("screen_started") is not True)
    ):
        raise Campaign108Error("failure receipt policy boundary differs")
    spec = _candidate(receipt.get("candidate_id"))
    if receipt.get("authority_name") != spec.authority_name:
        raise Campaign108Error("failure receipt candidate authority differs")
    for field in (
        "attempt_sha256", "predecessor_failures_sha256",
        "exception_message_sha256", "failure_receipt_sha256",
    ):
        _sha256(receipt.get(field), "failure receipt %s" % field)
    _validate_predecessor_bindings(
        receipt.get("predecessor_failures"),
        receipt.get("predecessor_failures_sha256"),
        int(receipt["campaign_epoch"]),
        str(receipt["candidate_id"]),
    )
    unsigned = dict(receipt)
    supplied = unsigned.pop("failure_receipt_sha256", None)
    if supplied != canonical_sha256(unsigned):
        raise Campaign108Error("failure receipt aggregate seal differs")

    artifacts = receipt.get("artifacts")
    allowed_artifacts = {
        "attempt", "campaign_authority", "phase_authority",
        "postprocess_authority", "native_output", "projection_receipt",
        "screen_output", "executable_artifact", "generator_evidence", "replay",
        "screen_result",
    }
    if (
        not isinstance(artifacts, Mapping)
        or not set(artifacts).issubset(allowed_artifacts)
    ):
        raise Campaign108Error("failure artifact index differs")
    if "attempt" not in artifacts:
        raise Campaign108Error("failure attempt artifact is missing")
    for name, identity in artifacts.items():
        if not isinstance(identity, Mapping) or set(identity) != {
            "path", "size_bytes", "sha256"
        }:
            raise Campaign108Error("failure artifact identity differs")
        if (
            type(identity.get("path")) is not str
            or Path(str(identity["path"])).name != identity["path"]
        ):
            raise Campaign108Error("failure artifact path differs")
        if type(identity.get("size_bytes")) is not int or identity["size_bytes"] < 0:
            raise Campaign108Error("failure artifact size differs")
        _sha256(identity.get("sha256"), "failure artifact digest")
        if campaign_directory is not None:
            path = Path(campaign_directory) / str(identity["path"])
            if path.is_symlink() or not path.is_file():
                raise Campaign108Error("failure artifact is missing or aliased")
            payload = _read_bytes(path, "%s failure artifact" % name)
            if (
                len(payload) != identity["size_bytes"]
                or _sha256_bytes(payload) != identity["sha256"]
            ):
                raise Campaign108Error("failure artifact bytes differ")
    if (
        receipt.get("native_output_sealed") is True
        and "native_output" not in artifacts
    ):
        raise Campaign108Error("failure native-output state differs")
    if campaign_directory is not None:
        attempt_identity = artifacts["attempt"]
        attempt_path = Path(campaign_directory) / str(attempt_identity["path"])
        attempt = _read_json_bytes(
            _read_bytes(attempt_path, "failed attempt marker"),
            "failed attempt marker",
        )
        attempt_unsigned = dict(attempt)
        attempt_digest = attempt_unsigned.pop("attempt_sha256", None)
        if (
            set(attempt) != {
                "schema", "candidate_id", "authority_name", "campaign_epoch",
                "attempt_index", "predecessor_failures",
                "predecessor_failures_sha256", "campaign_authority_sha256",
                "candidate_authority_sha256", "authority_config_sha256",
                "caller_config_sha256", "caller_config_semantic_sha256",
                "cncp_sha256", "cncp_semantic_sha256",
                "campaign_runner_sha256", "adapter_execution_count",
                "verification_replay_count", "verification_replay_is_tuning",
                "retry_allowed", "tuning_allowed", "attempt_sha256",
            }
            or attempt_digest != canonical_sha256(attempt_unsigned)
            or attempt_digest != receipt.get("attempt_sha256")
            or attempt.get("schema") != ATTEMPT_SCHEMA
            or attempt.get("candidate_id") != spec.candidate_id
            or attempt.get("authority_name") != spec.authority_name
            or attempt.get("campaign_epoch") != receipt.get("campaign_epoch")
            or attempt.get("attempt_index") != 1
            or attempt.get("predecessor_failures")
            != receipt.get("predecessor_failures")
            or attempt.get("predecessor_failures_sha256")
            != receipt.get("predecessor_failures_sha256")
            or attempt.get("adapter_execution_count") != 2
            or attempt.get("verification_replay_count") != 1
            or attempt.get("verification_replay_is_tuning") is not False
            or attempt.get("retry_allowed") is not False
            or attempt.get("tuning_allowed") is not False
        ):
            raise Campaign108Error("failed attempt marker seal differs")
        if "campaign_authority" in artifacts:
            authority_identity = artifacts["campaign_authority"]
            authority_path = Path(campaign_directory) / str(
                authority_identity["path"]
            )
            authority = _read_json_bytes(
                _read_bytes(authority_path, "failed campaign authority"),
                "failed campaign authority",
            )
            authority_unsigned = dict(authority)
            authority_digest = authority_unsigned.pop("aggregate_sha256", None)
            if (
                authority_digest != canonical_sha256(authority_unsigned)
                or authority_digest != attempt.get("campaign_authority_sha256")
            ):
                raise Campaign108Error("failed campaign authority seal differs")
    return str(supplied)


def _verify_legacy_campaign_authority(
    value: object,
) -> Tuple[str, Mapping[str, object]]:
    """Verify old authority bytes structurally without trusting current sources."""

    campaign_fields = {
        "schema", "candidate_order", "candidates", "aggregate_sha256",
    }
    manifest_fields = {
        "schema", "candidate", "native_candidate_id", "config_encoding",
        "config_bytes_hex", "config_sha256", "executable_encoding",
        "executable_bytes_hex", "executable_sha256", "dependencies",
        "dependency_aggregate_sha256", "manifest_sha256",
    }
    dependency_fields = {"role", "path", "sha256"}
    if not isinstance(value, Mapping) or set(value) != campaign_fields:
        raise Campaign108Error("legacy campaign authority fields differ")
    authority = dict(value)
    unsigned = dict(authority)
    aggregate = unsigned.pop("aggregate_sha256", None)
    candidates = authority.get("candidates")
    if (
        authority.get("schema") != candidate_authority.CAMPAIGN_SCHEMA
        or authority.get("candidate_order") != ["RG3", "DSPB", "PLL"]
        or not isinstance(candidates, list)
        or len(candidates) != 3
        or aggregate != _bounded_canonical_sha256(unsigned)
    ):
        raise Campaign108Error("legacy campaign authority seal differs")
    selected = None
    observed_names = []
    for manifest in candidates:
        if not isinstance(manifest, Mapping) or set(manifest) != manifest_fields:
            raise Campaign108Error("legacy candidate authority fields differ")
        manifest_unsigned = dict(manifest)
        manifest_digest = manifest_unsigned.pop("manifest_sha256", None)
        dependencies = manifest.get("dependencies")
        try:
            config_bytes = bytes.fromhex(str(manifest.get("config_bytes_hex")))
            executable_bytes = bytes.fromhex(
                str(manifest.get("executable_bytes_hex"))
            )
        except ValueError as exc:
            raise Campaign108Error("legacy authority bytes differ") from exc
        if (
            manifest.get("schema") != candidate_authority.AUTHORITY_SCHEMA
            or manifest.get("candidate") not in ("RG3", "DSPB", "PLL")
            or type(manifest.get("native_candidate_id")) is not str
            or not manifest.get("native_candidate_id")
            or manifest.get("config_encoding")
            != "adapter-export-bytes-hex/v1"
            or config_bytes.hex() != manifest.get("config_bytes_hex")
            or _sha256_bytes(config_bytes) != manifest.get("config_sha256")
            or manifest.get("executable_encoding")
            != "canonical-json-ascii-hex/v1"
            or executable_bytes.hex() != manifest.get("executable_bytes_hex")
            or _sha256_bytes(executable_bytes)
            != manifest.get("executable_sha256")
            or not isinstance(dependencies, list)
            or not dependencies
            or canonical_sha256(dependencies)
            != manifest.get("dependency_aggregate_sha256")
            or manifest_digest != _bounded_canonical_sha256(manifest_unsigned)
        ):
            raise Campaign108Error("legacy candidate authority seal differs")
        paths = []
        for dependency in dependencies:
            if (
                not isinstance(dependency, Mapping)
                or set(dependency) != dependency_fields
                or type(dependency.get("role")) is not str
                or not dependency.get("role")
                or type(dependency.get("path")) is not str
                or Path(str(dependency.get("path"))).is_absolute()
                or ".." in Path(str(dependency.get("path"))).parts
            ):
                raise Campaign108Error("legacy authority dependency differs")
            _sha256(dependency.get("sha256"), "legacy dependency digest")
            paths.append(str(dependency["path"]))
        if len(set(paths)) != len(paths):
            raise Campaign108Error("legacy authority dependencies duplicate")
        observed_names.append(manifest.get("candidate"))
        if manifest.get("candidate") == "RG3":
            selected = dict(manifest)
    if observed_names != ["RG3", "DSPB", "PLL"] or selected is None:
        raise Campaign108Error("legacy campaign candidate order differs")
    return _sha256(aggregate, "legacy campaign authority digest"), selected


def _verify_legacy_phase_authority(value: object) -> str:
    required = {
        "schema", "execution_context", "execution_context_sha256",
        "worker_path", "worker_size_bytes", "worker_sha256",
        "runtime_manifest", "runtime_manifest_sha256", "aggregate_sha256",
    }
    runtime_fields = {
        "schema", "python_executable_path", "python_executable_sha256",
        "python_executable_size_bytes", "python_version",
        "python_implementation", "python_cache_tag", "isolated", "no_site",
        "dont_write_bytecode", "repository_root", "worker_path",
        "worker_sha256",
    }
    if not isinstance(value, Mapping) or set(value) != required:
        raise Campaign108Error("legacy phase authority fields differ")
    authority = dict(value)
    unsigned = dict(authority)
    supplied = unsigned.pop("aggregate_sha256", None)
    context = _verify_execution_context(authority.get("execution_context"))
    runtime = authority.get("runtime_manifest")
    if (
        authority.get("schema") != PHASE_AUTHORITY_SCHEMA
        or authority.get("execution_context_sha256")
        != context["aggregate_sha256"]
        or type(authority.get("worker_path")) is not str
        or not authority.get("worker_path")
        or type(authority.get("worker_size_bytes")) is not int
        or authority.get("worker_size_bytes") <= 0
        or not isinstance(runtime, Mapping)
        or set(runtime) != runtime_fields
        or runtime.get("schema") != PHASE_RUNTIME_SCHEMA
        or runtime.get("isolated") is not True
        or runtime.get("no_site") is not True
        or runtime.get("dont_write_bytecode") is not True
        or Path(str(runtime.get("worker_path"))).name
        != Path(str(authority.get("worker_path"))).name
        or runtime.get("worker_sha256") != authority.get("worker_sha256")
        or authority.get("runtime_manifest_sha256")
        != _bounded_canonical_sha256(runtime)
        or supplied != _bounded_canonical_sha256(unsigned)
    ):
        raise Campaign108Error("legacy phase authority seal differs")
    for field in (
        "worker_sha256", "runtime_manifest_sha256",
    ):
        _sha256(authority.get(field), "legacy phase %s" % field)
    _sha256(runtime.get("python_executable_sha256"), "legacy Python digest")
    if (
        type(runtime.get("python_executable_size_bytes")) is not int
        or runtime.get("python_executable_size_bytes") <= 0
    ):
        raise Campaign108Error("legacy Python size differs")
    return _sha256(supplied, "legacy phase authority digest")


def _verify_legacy_rg3_failure_receipt(
    receipt: Mapping[str, object], campaign_directory: Path
) -> str:
    """Admit only the frozen pre-native RG3 epoch-1 MemoryError receipt."""

    required = {
        "schema", "status", "candidate_id", "authority_name",
        "campaign_epoch", "attempt_index", "attempt_sha256",
        "predecessor_failures", "predecessor_failures_sha256",
        "failure_stage", "exception_type", "exception_message",
        "exception_message_sha256", "native_output_sealed", "screen_started",
        "score_computed", "labels_accessed", "retry_allowed",
        "tuning_allowed", "artifacts", "failure_receipt_sha256",
    }
    if not isinstance(receipt, Mapping) or set(receipt) != required:
        raise Campaign108Error("legacy failure receipt fields differ")
    unsigned = dict(receipt)
    supplied = unsigned.pop("failure_receipt_sha256", None)
    artifacts = receipt.get("artifacts")
    if (
        receipt.get("schema") != _LEGACY_RG3_FAILURE_SCHEMA
        or receipt.get("status") != "CAMPAIGN_SINGLE_ATTEMPT_FAILED"
        or receipt.get("candidate_id") != RG3_ID
        or receipt.get("authority_name") != "RG3"
        or receipt.get("campaign_epoch") != 1
        or receipt.get("attempt_index") != 1
        or receipt.get("predecessor_failures") != []
        or receipt.get("predecessor_failures_sha256") != canonical_sha256([])
        or receipt.get("failure_stage") != "PRODUCTION_ADAPTER"
        or receipt.get("exception_type") != "builtins.MemoryError"
        or type(receipt.get("exception_message")) is not str
        or _sha256_bytes(str(receipt.get("exception_message")).encode("utf-8"))
        != receipt.get("exception_message_sha256")
        or any(
            receipt.get(field) is not False
            for field in (
                "native_output_sealed", "screen_started", "score_computed",
                "labels_accessed", "retry_allowed", "tuning_allowed",
            )
        )
        or not isinstance(artifacts, Mapping)
        or frozenset(artifacts) != _LEGACY_RG3_FAILURE_ARTIFACTS
        or supplied != _bounded_canonical_sha256(unsigned)
        or type(supplied) is not str
        or not supplied.startswith(_LEGACY_RG3_FAILURE_SHA256_PREFIX)
    ):
        raise Campaign108Error("legacy RG3 failure is not exactly eligible")
    for name, identity in artifacts.items():
        if not isinstance(identity, Mapping) or set(identity) != {
            "path", "size_bytes", "sha256"
        }:
            raise Campaign108Error("legacy failure artifact identity differs")
        expected_name = {
            "attempt": "rg3.attempt.json",
            "campaign_authority": "rg3.campaign-authority.json",
            "phase_authority": "rg3.phase-authority.json",
        }[name]
        path = Path(campaign_directory) / str(identity.get("path"))
        if identity.get("path") != expected_name or path.is_symlink():
            raise Campaign108Error("legacy failure artifact path differs")
        if _regular_file_identity(path, "legacy %s" % name) != (
            identity.get("size_bytes"), identity.get("sha256")
        ):
            raise Campaign108Error("legacy failure artifact bytes differ")

    attempt = _read_json_bytes(
        _read_regular_bytes(
            Path(campaign_directory) / str(artifacts["attempt"]["path"]),
            "legacy failed attempt",
        ),
        "legacy failed attempt",
    )
    attempt_fields = {
        "schema", "candidate_id", "authority_name", "campaign_epoch",
        "attempt_index", "predecessor_failures",
        "predecessor_failures_sha256", "campaign_authority_sha256",
        "candidate_authority_sha256", "authority_config_sha256",
        "caller_config_sha256", "caller_config_semantic_sha256",
        "cncp_sha256", "cncp_semantic_sha256", "campaign_runner_sha256",
        "adapter_execution_count", "verification_replay_count",
        "verification_replay_is_tuning", "retry_allowed", "tuning_allowed",
        "attempt_sha256",
    }
    attempt_unsigned = dict(attempt)
    attempt_digest = attempt_unsigned.pop("attempt_sha256", None)
    if (
        set(attempt) != attempt_fields
        or attempt.get("schema") != _LEGACY_RG3_ATTEMPT_SCHEMA
        or attempt.get("candidate_id") != RG3_ID
        or attempt.get("authority_name") != "RG3"
        or attempt.get("campaign_epoch") != 1
        or attempt.get("attempt_index") != 1
        or attempt.get("predecessor_failures") != []
        or attempt.get("predecessor_failures_sha256") != canonical_sha256([])
        or attempt.get("adapter_execution_count") != 2
        or attempt.get("verification_replay_count") != 1
        or attempt.get("verification_replay_is_tuning") is not False
        or attempt.get("retry_allowed") is not False
        or attempt.get("tuning_allowed") is not False
        or attempt_digest != _bounded_canonical_sha256(attempt_unsigned)
        or attempt_digest != receipt.get("attempt_sha256")
    ):
        raise Campaign108Error("legacy failed attempt seal differs")
    for field in (
        "campaign_authority_sha256", "candidate_authority_sha256",
        "authority_config_sha256", "caller_config_sha256",
        "caller_config_semantic_sha256", "cncp_sha256",
        "cncp_semantic_sha256", "campaign_runner_sha256",
    ):
        _sha256(attempt.get(field), "legacy attempt %s" % field)

    authority = _read_json_bytes(
        _read_regular_bytes(
            Path(campaign_directory)
            / str(artifacts["campaign_authority"]["path"]),
            "legacy campaign authority",
        ),
        "legacy campaign authority",
    )
    authority_digest, selected = _verify_legacy_campaign_authority(authority)
    try:
        selected_config = bytes.fromhex(str(selected["config_bytes_hex"]))
        selected_config_value = json.loads(selected_config.decode("ascii"))
    except (ValueError, UnicodeError, json.JSONDecodeError) as exc:
        raise Campaign108Error("legacy RG3 config bytes differ") from exc
    if (
        attempt.get("campaign_authority_sha256") != authority_digest
        or attempt.get("candidate_authority_sha256")
        != selected.get("manifest_sha256")
        or attempt.get("authority_config_sha256")
        != selected.get("config_sha256")
        or attempt.get("caller_config_sha256") != selected.get("config_sha256")
        or attempt.get("caller_config_semantic_sha256")
        != canonical_sha256(selected_config_value)
    ):
        raise Campaign108Error("legacy attempt authority binding differs")
    del authority, selected, selected_config, selected_config_value
    gc.collect()

    phase_authority = _read_json_bytes(
        _read_regular_bytes(
            Path(campaign_directory)
            / str(artifacts["phase_authority"]["path"]),
            "legacy phase authority",
        ),
        "legacy phase authority",
    )
    _verify_legacy_phase_authority(phase_authority)
    return _sha256(supplied, "legacy RG3 failure receipt")


def _predecessor_failure_bindings(
    candidate_id: str,
    campaign_epoch: int,
    receipt_paths: Sequence[Path],
) -> Tuple[Tuple[Mapping[str, object], ...], str]:
    epoch = _campaign_epoch(campaign_epoch)
    paths = tuple(Path(path) for path in receipt_paths)
    if epoch == 1:
        if paths:
            raise Campaign108Error("campaign epoch 1 cannot have predecessors")
        return (), canonical_sha256([])
    if not paths:
        raise Campaign108Error("later campaign epoch requires predecessor failures")

    resolved = []
    bindings = []
    for path in paths:
        if path.is_symlink() or not path.is_file():
            raise Campaign108Error("predecessor failure receipt is missing or aliased")
        identity = path.resolve()
        if identity in resolved:
            raise Campaign108Error("duplicate predecessor failure receipt")
        resolved.append(identity)
        payload = _read_bytes(path, "predecessor failure receipt")
        receipt = _read_json_bytes(payload, "predecessor failure receipt")
        legacy = receipt.get("schema") == _LEGACY_RG3_FAILURE_SCHEMA
        semantic = (
            _verify_legacy_rg3_failure_receipt(receipt, path.parent)
            if legacy
            else verify_campaign108_failure_receipt(receipt, path.parent)
        )
        if (
            receipt.get("campaign_epoch") != epoch - 1
            or (
                not legacy
                and receipt.get("failure_stage")
                not in _PRE_SCORE_INFRASTRUCTURE_STAGES
            )
            or receipt.get("native_output_sealed") is not False
            or receipt.get("screen_started") is not False
            or receipt.get("score_computed") is not False
            or receipt.get("labels_accessed") is not False
            or any(
                name in receipt.get("artifacts", {})
                for name in (
                    "native_output", "replay", "postprocess_authority",
                    "projection_receipt",
                    "screen_output", "executable_artifact",
                    "generator_evidence", "screen_result",
                )
            )
        ):
            raise Campaign108Error(
                "predecessor is not an eligible pre-score infrastructure failure"
            )
        bindings.append({
            "candidate_id": receipt["candidate_id"],
            "campaign_epoch": receipt["campaign_epoch"],
            "attempt_sha256": receipt["attempt_sha256"],
            "failure_receipt_sha256": semantic,
            "artifact_sha256": _sha256_bytes(payload),
        })
    if len({row["candidate_id"] for row in bindings}) != len(bindings):
        raise Campaign108Error("duplicate predecessor candidate failure")
    if candidate_id not in {row["candidate_id"] for row in bindings}:
        raise Campaign108Error("candidate predecessor failure is missing")
    ordered = tuple(sorted(
        bindings,
        key=lambda row: (str(row["candidate_id"]), str(row["failure_receipt_sha256"])),
    ))
    return ordered, canonical_sha256(list(ordered))


def _seal_failure_receipt(
    spec: FrozenCandidate,
    campaign_epoch: int,
    predecessors: Sequence[Mapping[str, object]],
    predecessor_digest: str,
    progress: _CampaignProgress,
    error: Exception,
) -> None:
    if not progress.attempt_sealed or progress.attempt is None or progress.paths is None:
        return
    paths = progress.paths
    artifacts = {}
    for name in (
        "attempt", "campaign_authority", "phase_authority",
        "postprocess_authority", "native_output", "projection_receipt",
        "screen_output", "executable_artifact", "generator_evidence", "replay",
        "screen_result",
    ):
        path = paths[name]
        if path.is_symlink():
            raise Campaign108Error("cannot seal failure with aliased artifact")
        if path.is_file():
            payload = _read_bytes(path, "%s failed-attempt artifact" % name)
            artifacts[name] = _raw_artifact(path, payload)
    message = str(error)
    body = {
        "schema": FAILURE_SCHEMA,
        "status": "CAMPAIGN_SINGLE_ATTEMPT_FAILED",
        "candidate_id": spec.candidate_id,
        "authority_name": spec.authority_name,
        "campaign_epoch": campaign_epoch,
        "attempt_index": 1,
        "attempt_sha256": progress.attempt["attempt_sha256"],
        "predecessor_failures": list(predecessors),
        "predecessor_failures_sha256": predecessor_digest,
        "failure_stage": progress.failure_stage,
        "exception_type": "%s.%s" % (
            type(error).__module__, type(error).__qualname__
        ),
        "exception_message": message,
        "exception_message_sha256": _sha256_bytes(message.encode("utf-8")),
        "native_output_sealed": progress.native_output_sealed,
        "screen_started": progress.screen_started,
        "score_computed": progress.score_computed,
        "labels_accessed": progress.labels_accessed,
        "retry_allowed": False,
        "tuning_allowed": False,
        "artifacts": artifacts,
    }
    receipt = dict(body, failure_receipt_sha256=canonical_sha256(body))
    _exclusive_write(
        paths["failure_receipt"], _json_bytes(receipt), "campaign failure receipt"
    )


def _screen_result_cncp(result: Mapping[str, object]) -> object:
    value = result.get("cncp")
    if isinstance(value, Mapping) and "declared_values" in value:
        return value["declared_values"]
    return value


def _run_campaign108_attempt(
    candidate_id: str,
    dataset_directory: Path,
    config_path: Path,
    cncp_path: Path,
    campaign_directory: Path,
    campaign_epoch: int,
    predecessor_failures: Sequence[Mapping[str, object]],
    predecessor_failures_sha256: str,
    progress: _CampaignProgress,
) -> Mapping[str, object]:
    """Execute one production attempt and one explicitly non-tuning replay."""

    spec = _candidate(candidate_id)
    config_file = Path(config_path)
    cncp_file = Path(cncp_path)
    caller_config_bytes = _read_bytes(config_file, "candidate config")
    caller_config = _read_json_bytes(caller_config_bytes, "candidate config")
    if caller_config_bytes != spec.config_bytes:
        raise Campaign108Error("caller config bytes differ from native adapter")
    cncp_bytes = _read_bytes(cncp_file, "CNCP")
    cncp = _read_json_bytes(cncp_bytes, "CNCP")
    screen108.validate_cncp(cncp)

    authority, selected_authority, source_snapshots = _campaign_authority(spec)
    authority_bytes = _json_bytes(authority)
    authority_digest = _sha256(
        authority.get("aggregate_sha256"), "campaign authority digest"
    )
    selected_manifest_digest = _sha256(
        selected_authority.get("manifest_sha256"), "candidate authority digest"
    )
    campaign_bytes = _read_bytes(Path(__file__), "campaign runner")
    campaign_digest = _sha256_bytes(campaign_bytes)

    root = Path(campaign_directory)
    if root.exists() and (not root.is_dir() or root.is_symlink()):
        raise Campaign108Error("campaign directory must be a real directory")
    try:
        root.mkdir(mode=0o755, parents=False, exist_ok=True)
    except OSError as exc:
        raise Campaign108Error("cannot create campaign directory") from exc
    paths = _artifact_paths(root, candidate_id)
    progress.paths = paths

    attempt_body = {
        "schema": ATTEMPT_SCHEMA,
        "candidate_id": candidate_id,
        "authority_name": spec.authority_name,
        "campaign_epoch": campaign_epoch,
        "attempt_index": 1,
        "predecessor_failures": list(predecessor_failures),
        "predecessor_failures_sha256": predecessor_failures_sha256,
        "campaign_authority_sha256": authority_digest,
        "candidate_authority_sha256": selected_manifest_digest,
        "authority_config_sha256": selected_authority["config_sha256"],
        "caller_config_sha256": _sha256_bytes(caller_config_bytes),
        "caller_config_semantic_sha256": canonical_sha256(caller_config),
        "cncp_sha256": _sha256_bytes(cncp_bytes),
        "cncp_semantic_sha256": canonical_sha256(cncp),
        "campaign_runner_sha256": campaign_digest,
        "adapter_execution_count": 2,
        "verification_replay_count": 1,
        "verification_replay_is_tuning": False,
        "retry_allowed": False,
        "tuning_allowed": False,
    }
    attempt = dict(attempt_body, attempt_sha256=canonical_sha256(attempt_body))
    progress.attempt = attempt
    attempt_bytes = _json_bytes(attempt)
    _exclusive_write(paths["attempt"], attempt_bytes, "campaign attempt marker")
    progress.attempt_sealed = True
    progress.failure_stage = "CAMPAIGN_AUTHORITY_SEAL"
    _exclusive_write(paths["campaign_authority"], authority_bytes, "campaign authority")

    progress.failure_stage = "INPUT_BUILD"
    bundle = _build_verified_stage3_adapter(Path(dataset_directory))
    neutral = _neutral_view(bundle)
    progress.failure_stage = "BASELINE_BUILD"
    baseline = _compact_neutral_baseline_view(neutral)
    progress.failure_stage = "NEUTRAL_BINDING"
    execution_context = _execution_context(neutral, baseline)
    neutral_digest = str(execution_context["neutral_input_sha256"])
    phase_runtime = _phase_runtime_manifest()
    phase_authority = _phase_authority(execution_context, phase_runtime)
    phase_authority_bytes = _json_bytes(phase_authority)
    progress.failure_stage = "PHASE_AUTHORITY_SEAL"
    _exclusive_write(
        paths["phase_authority"], phase_authority_bytes, "phase authority"
    )
    del baseline, neutral, bundle
    gc.collect()

    progress.failure_stage = "PRODUCTION_ADAPTER"
    production_phase = _invoke_candidate_phase(
        "production", candidate_id, Path(dataset_directory),
        paths["native_output"], execution_context,
        phase_runtime,
    )
    progress.failure_stage = "NATIVE_OUTPUT_VALIDATE"
    if (
        paths["native_output"].is_symlink()
        or not paths["native_output"].is_file()
        or paths["native_output"].stat().st_size
        != production_phase["native_output_size_bytes"]
    ):
        raise Campaign108Error("production native-output artifact differs")
    progress.failure_stage = "NATIVE_OUTPUT_SEAL"
    progress.native_output_sealed = True

    progress.failure_stage = "PRE_REPLAY_INTEGRITY"
    _check_unchanged(config_file, caller_config_bytes, "candidate config")
    _check_unchanged(cncp_file, cncp_bytes, "CNCP")
    _check_unchanged(Path(__file__), campaign_bytes, "campaign runner")
    _check_authority_unchanged(authority, source_snapshots)
    if _phase_runtime_manifest() != phase_runtime:
        raise Campaign108Error("candidate phase runtime changed after production")

    progress.failure_stage = "VERIFICATION_REPLAY"
    verification_phase = _invoke_candidate_phase(
        "verification", candidate_id, Path(dataset_directory),
        paths["native_output"], execution_context,
        phase_runtime, production_phase,
    )
    if any(
        verification_phase[field] != production_phase[field]
        for field in (
            "native_output_size_bytes", "native_output_bytes_sha256",
            "native_output_semantic_sha256",
        )
    ):
        raise Campaign108Error("verifier replay rich output is not byte-identical")

    native_identity = _native_identity(production_phase)
    _check_regular_identity(
        paths["native_output"], native_identity, "rich native output"
    )
    native_digest = str(native_identity["semantic_sha256"])
    postprocess_runtime = _postprocess_runtime_manifest()
    postprocess_authority = _postprocess_authority(
        execution_context, postprocess_runtime, native_identity,
        campaign_epoch, str(attempt["attempt_sha256"]),
        Path(dataset_directory), config_file, cncp_file, paths,
    )
    postprocess_authority_bytes = _json_bytes(postprocess_authority)
    progress.failure_stage = "POSTPROCESS_AUTHORITY_SEAL"
    _exclusive_write(
        paths["postprocess_authority"], postprocess_authority_bytes,
        "postprocess authority",
    )
    replay_body = {
        "schema": REPLAY_SCHEMA,
        "candidate_id": candidate_id,
        "campaign_epoch": campaign_epoch,
        "attempt_sha256": attempt["attempt_sha256"],
        "mode": "verifier_replay",
        "neutral_input_sha256": neutral_digest,
        "adapter_execution_count": 2,
        "production_native_bytes_sha256": production_phase[
            "native_output_bytes_sha256"
        ],
        "replay_native_bytes_sha256": verification_phase[
            "native_output_bytes_sha256"
        ],
        "native_output_byte_identical": True,
        "replay_used_for_tuning": False,
        "replay_output_used_for_screen": False,
        "phase_authority_sha256": phase_authority["aggregate_sha256"],
        "production_phase_response_sha256": production_phase["aggregate_sha256"],
        "verification_phase_response_sha256": verification_phase["aggregate_sha256"],
    }
    replay = dict(replay_body, replay_sha256=canonical_sha256(replay_body))
    replay_bytes_artifact = _json_bytes(replay)
    progress.failure_stage = "REPLAY_SEAL"
    _exclusive_write(paths["replay"], replay_bytes_artifact, "verifier replay receipt")

    progress.failure_stage = "POST_REPLAY_INTEGRITY"
    _check_unchanged(config_file, caller_config_bytes, "candidate config")
    _check_unchanged(cncp_file, cncp_bytes, "CNCP")
    _check_unchanged(Path(__file__), campaign_bytes, "campaign runner")
    _check_authority_unchanged(authority, source_snapshots)
    if _phase_runtime_manifest() != phase_runtime:
        raise Campaign108Error("candidate phase runtime changed during replay")
    if _postprocess_runtime_manifest() != postprocess_runtime:
        raise Campaign108Error("postprocess runtime changed before projection")
    _check_regular_identity(
        paths["native_output"], native_identity, "rich native output"
    )

    progress.failure_stage = "PROJECTION"
    projection_phase = _invoke_postprocess_phase(
        "projection", candidate_id, Path(dataset_directory), config_file,
        cncp_file, paths, execution_context, native_identity,
        postprocess_runtime, campaign_epoch, str(attempt["attempt_sha256"]),
    )
    projection_identity, screen_output_identity, executable_identity = (
        _projection_identities(projection_phase)
    )
    projection_digest = str(projection_identity["semantic_sha256"])
    screen_output_digest = str(screen_output_identity["semantic_sha256"])
    progress.failure_stage = "PROJECTION_SEAL"
    for path, identity, where in (
        (paths["projection_receipt"], projection_identity, "projection receipt"),
        (paths["screen_output"], screen_output_identity, "screen output"),
        (paths["executable_artifact"], executable_identity, "executable authority"),
    ):
        _check_regular_identity(path, identity, where)
    if projection_phase["candidate_config_bytes_sha256"] != _sha256_bytes(
        caller_config_bytes
    ):
        raise Campaign108Error("caller config bytes differ from screen projection")

    progress.failure_stage = "PRE_SCREEN_INTEGRITY"
    for path, payload, where in (
        (config_file, caller_config_bytes, "candidate config"),
        (cncp_file, cncp_bytes, "CNCP"),
        (Path(__file__), campaign_bytes, "campaign runner"),
        (paths["phase_authority"], phase_authority_bytes, "phase authority"),
        (paths["postprocess_authority"], postprocess_authority_bytes,
         "postprocess authority"),
    ):
        _check_unchanged(path, payload, where)
    for path, identity, where in (
        (paths["native_output"], native_identity, "rich native output"),
        (paths["projection_receipt"], projection_identity, "projection receipt"),
        (paths["screen_output"], screen_output_identity, "screen output"),
        (paths["executable_artifact"], executable_identity, "executable authority"),
    ):
        _check_regular_identity(path, identity, where)
    _check_authority_unchanged(authority, source_snapshots)
    if _postprocess_runtime_manifest() != postprocess_runtime:
        raise Campaign108Error("postprocess runtime changed before screen")
    gc.collect()

    progress.failure_stage = "SCREEN"
    progress.screen_started = True
    progress.labels_accessed = True
    try:
        screen_phase = _invoke_postprocess_phase(
            "screen", candidate_id, Path(dataset_directory), config_file,
            cncp_file, paths, execution_context, native_identity,
            postprocess_runtime, campaign_epoch,
            str(attempt["attempt_sha256"]), projection_phase,
        )
    except _ScreenResultValidationError:
        progress.score_computed = True
        progress.failure_stage = "SCREEN_RESULT_VALIDATE"
        raise
    progress.score_computed = True
    progress.failure_stage = "SCREEN_RESULT_VALIDATE"
    if (
        screen_phase["projection_phase_response_sha256"]
        != projection_phase["aggregate_sha256"]
    ):
        raise Campaign108Error("screen response projection binding differs")
    screen_result_identity = {
        "size_bytes": screen_phase["screen_result_size_bytes"],
        "bytes_sha256": screen_phase["screen_result_bytes_sha256"],
        "semantic_sha256": screen_phase["screen_result_semantic_sha256"],
    }
    _check_regular_identity(
        paths["screen_result"], screen_result_identity, "screen108 result"
    )
    screen_digest = str(screen_result_identity["semantic_sha256"])
    progress.failure_stage = "SCREEN_RESULT_SEAL"

    evidence_body = {
        "schema": GENERATOR_EVIDENCE_SCHEMA,
        "candidate_id": candidate_id,
        "authority_name": spec.authority_name,
        "campaign_epoch": campaign_epoch,
        "attempt_sha256": attempt["attempt_sha256"],
        "predecessor_failures_sha256": predecessor_failures_sha256,
        "campaign_authority_sha256": authority_digest,
        "candidate_authority_sha256": selected_manifest_digest,
        "native_output_sha256": native_digest,
        "projection_receipt_sha256": projection_digest,
        "screen_output_sha256": screen_output_digest,
        "executable_artifact_sha256": executable_identity["bytes_sha256"],
        "candidate_config_sha256": projection_phase[
            "candidate_config_bytes_sha256"
        ],
        "campaign_runner_sha256": campaign_digest,
        "ordered_window_ids": list(execution_context["ordered_window_ids"]),
        "execution_context_sha256": execution_context["aggregate_sha256"],
        "phase_authority_sha256": phase_authority["aggregate_sha256"],
        "phase_runtime_manifest_sha256": phase_authority[
            "runtime_manifest_sha256"
        ],
        "phase_worker_sha256": phase_authority["worker_sha256"],
        "production_phase_response_sha256": production_phase[
            "aggregate_sha256"
        ],
        "verification_phase_response_sha256": verification_phase[
            "aggregate_sha256"
        ],
        "postprocess_authority_sha256": postprocess_authority[
            "aggregate_sha256"
        ],
        "postprocess_runtime_manifest_sha256": postprocess_authority[
            "runtime_manifest_sha256"
        ],
        "postprocess_worker_sha256": postprocess_authority["worker_sha256"],
        "projection_phase_request_sha256": projection_phase[
            "request_sha256"
        ],
        "projection_phase_response_sha256": projection_phase[
            "aggregate_sha256"
        ],
        "screen_phase_request_sha256": screen_phase["request_sha256"],
        "screen_phase_response_sha256": screen_phase["aggregate_sha256"],
    }
    evidence = dict(
        evidence_body, aggregate_sha256=canonical_sha256(evidence_body)
    )
    evidence_bytes = _json_bytes(evidence)
    progress.failure_stage = "GENERATOR_EVIDENCE_SEAL"
    _exclusive_write(
        paths["generator_evidence"], evidence_bytes, "generator evidence"
    )

    immutable_bytes = (
        ("attempt", attempt_bytes),
        ("campaign_authority", authority_bytes),
        ("phase_authority", phase_authority_bytes),
        ("postprocess_authority", postprocess_authority_bytes),
        ("generator_evidence", evidence_bytes),
        ("replay", replay_bytes_artifact),
    )
    immutable_identities = (
        ("native_output", native_identity),
        ("projection_receipt", projection_identity),
        ("screen_output", screen_output_identity),
        ("executable_artifact", executable_identity),
        ("screen_result", screen_result_identity),
    )
    progress.failure_stage = "FINAL_INTEGRITY"
    _check_unchanged(config_file, caller_config_bytes, "candidate config")
    _check_unchanged(cncp_file, cncp_bytes, "CNCP")
    _check_unchanged(Path(__file__), campaign_bytes, "campaign runner")
    _check_authority_unchanged(authority, source_snapshots)
    if (
        _postprocess_runtime_manifest() != postprocess_runtime
        or list(_postprocess_source_identities())
        != postprocess_authority["source_identities"]
    ):
        raise Campaign108Error("postprocess authority changed during campaign")
    for name, payload in immutable_bytes:
        _check_unchanged(paths[name], payload, "%s artifact" % name)
    for name, identity in immutable_identities:
        _check_regular_identity(paths[name], identity, "%s artifact" % name)

    artifacts = {
        "attempt": _artifact(paths["attempt"], attempt_bytes, attempt["attempt_sha256"]),
        "campaign_authority": _artifact(
            paths["campaign_authority"], authority_bytes, authority_digest
        ),
        "phase_authority": _artifact(
            paths["phase_authority"], phase_authority_bytes,
            phase_authority["aggregate_sha256"],
        ),
        "postprocess_authority": _artifact(
            paths["postprocess_authority"], postprocess_authority_bytes,
            postprocess_authority["aggregate_sha256"],
        ),
        "native_output": _artifact_from_identity(
            paths["native_output"], native_identity, native_digest
        ),
        "projection_receipt": _artifact_from_identity(
            paths["projection_receipt"], projection_identity, projection_digest
        ),
        "screen_output": _artifact_from_identity(
            paths["screen_output"], screen_output_identity,
            screen_output_digest,
        ),
        "executable_artifact": _artifact_from_identity(
            paths["executable_artifact"], executable_identity,
            str(executable_identity["bytes_sha256"]),
        ),
        "generator_evidence": _artifact(
            paths["generator_evidence"], evidence_bytes, evidence["aggregate_sha256"]
        ),
        "replay": _artifact(paths["replay"], replay_bytes_artifact, replay["replay_sha256"]),
        "screen_result": _artifact_from_identity(
            paths["screen_result"], screen_result_identity, screen_digest
        ),
    }
    bindings = {
        "predecessor_failures_sha256": predecessor_failures_sha256,
        "campaign_authority_sha256": authority_digest,
        "candidate_authority_sha256": selected_manifest_digest,
        "authority_config_sha256": selected_authority["config_sha256"],
        "caller_config_sha256": _sha256_bytes(caller_config_bytes),
        "caller_config_semantic_sha256": canonical_sha256(caller_config),
        "cncp_sha256": _sha256_bytes(cncp_bytes),
        "cncp_semantic_sha256": canonical_sha256(cncp),
        "campaign_runner_sha256": campaign_digest,
        "execution_context_sha256": execution_context["aggregate_sha256"],
        "phase_authority_sha256": phase_authority["aggregate_sha256"],
        "phase_runtime_manifest_sha256": phase_authority[
            "runtime_manifest_sha256"
        ],
        "phase_worker_sha256": phase_authority["worker_sha256"],
        "production_phase_response_sha256": production_phase[
            "aggregate_sha256"
        ],
        "verification_phase_response_sha256": verification_phase[
            "aggregate_sha256"
        ],
        "postprocess_authority_sha256": postprocess_authority[
            "aggregate_sha256"
        ],
        "postprocess_runtime_manifest_sha256": postprocess_authority[
            "runtime_manifest_sha256"
        ],
        "postprocess_worker_sha256": postprocess_authority["worker_sha256"],
        "projection_phase_request_sha256": projection_phase[
            "request_sha256"
        ],
        "projection_phase_response_sha256": projection_phase[
            "aggregate_sha256"
        ],
        "screen_phase_request_sha256": screen_phase["request_sha256"],
        "screen_phase_response_sha256": screen_phase["aggregate_sha256"],
        "native_output_sha256": native_digest,
        "projection_receipt_sha256": projection_digest,
        "screen_output_sha256": screen_output_digest,
        "executable_artifact_sha256": executable_identity["bytes_sha256"],
        "candidate_config_sha256": projection_phase[
            "candidate_config_bytes_sha256"
        ],
        "generator_evidence_sha256": evidence["aggregate_sha256"],
        "replay_sha256": replay["replay_sha256"],
        "screen_result_sha256": screen_digest,
    }
    receipt_body = {
        "schema": CAMPAIGN_SCHEMA,
        "status": "SCREEN108_SINGLE_ATTEMPT_REPLAY_VERIFIED",
        "candidate_id": candidate_id,
        "authority_name": spec.authority_name,
        "campaign_epoch": campaign_epoch,
        "attempt_sha256": attempt["attempt_sha256"],
        "predecessor_failures": list(predecessor_failures),
        "bindings": bindings,
        "artifacts": artifacts,
        "policy": {
            "attempt_count": 1,
            "adapter_execution_count": 2,
            "verification_replay_count": 1,
            "verification_replay_is_tuning": False,
            "verification_replay_output_scored": False,
            "retry_performed": False,
            "tuning_performed": False,
            "labels_accessed_before_screen_output_seal": False,
            "source_selection_changed": False,
            "external_data_accessed": False,
            "rtl_or_ppa_evaluated": False,
        },
    }
    receipt = dict(receipt_body, receipt_sha256=canonical_sha256(receipt_body))
    progress.failure_stage = "CAMPAIGN_RECEIPT_SEAL"
    _exclusive_write(paths["campaign_receipt"], _json_bytes(receipt), "campaign receipt")
    return receipt


def run_campaign108(
    candidate_id: str,
    dataset_directory: Path,
    config_path: Path,
    cncp_path: Path,
    campaign_directory: Path,
    campaign_epoch: int = 1,
    predecessor_failure_receipts: Sequence[Path] = (),
) -> Mapping[str, object]:
    """Execute one attempt in one epoch and seal every post-marker failure."""

    spec = _candidate(candidate_id)
    epoch = _campaign_epoch(campaign_epoch)
    predecessors, predecessor_digest = _predecessor_failure_bindings(
        candidate_id, epoch, predecessor_failure_receipts
    )
    progress = _CampaignProgress()
    try:
        return _run_campaign108_attempt(
            candidate_id,
            dataset_directory,
            config_path,
            cncp_path,
            campaign_directory,
            epoch,
            predecessors,
            predecessor_digest,
            progress,
        )
    except Exception as error:
        try:
            _seal_failure_receipt(
                spec, epoch, predecessors, predecessor_digest, progress, error
            )
        except Exception as receipt_error:
            raise Campaign108Error(
                "campaign failed and append-only failure receipt could not be sealed"
            ) from receipt_error
        raise


def verify_campaign108_receipt(
    receipt: Mapping[str, object],
    campaign_directory: Path,
    predecessor_failure_receipts: Sequence[Path] = (),
) -> str:
    """Verify source authority and every append-only campaign cross-binding."""

    required = {
        "schema", "status", "candidate_id", "authority_name", "attempt_sha256",
        "campaign_epoch", "predecessor_failures", "bindings", "artifacts",
        "policy", "receipt_sha256",
    }
    if not isinstance(receipt, Mapping) or set(receipt) != required:
        raise Campaign108Error("campaign receipt field schema differs")
    if (
        receipt.get("schema") != CAMPAIGN_SCHEMA
        or receipt.get("status") != "SCREEN108_SINGLE_ATTEMPT_REPLAY_VERIFIED"
    ):
        raise Campaign108Error("campaign receipt schema or status differs")
    spec = _candidate(receipt.get("candidate_id"))
    epoch = _campaign_epoch(receipt.get("campaign_epoch"))
    if receipt.get("authority_name") != spec.authority_name:
        raise Campaign108Error("campaign authority name differs")
    expected_policy = {
        "attempt_count": 1,
        "adapter_execution_count": 2,
        "verification_replay_count": 1,
        "verification_replay_is_tuning": False,
        "verification_replay_output_scored": False,
        "retry_performed": False,
        "tuning_performed": False,
        "labels_accessed_before_screen_output_seal": False,
        "source_selection_changed": False,
        "external_data_accessed": False,
        "rtl_or_ppa_evaluated": False,
    }
    if receipt.get("policy") != expected_policy:
        raise Campaign108Error("campaign receipt policy boundary differs")
    predecessors = _validate_predecessor_bindings(
        receipt.get("predecessor_failures"),
        receipt.get("bindings", {}).get("predecessor_failures_sha256")
        if isinstance(receipt.get("bindings"), Mapping) else None,
        epoch,
        spec.candidate_id,
    )
    reopened_predecessors, reopened_predecessor_digest = (
        _predecessor_failure_bindings(
            spec.candidate_id,
            epoch,
            predecessor_failure_receipts,
        )
    )
    if (
        reopened_predecessors != predecessors
        or reopened_predecessor_digest
        != receipt.get("bindings", {}).get("predecessor_failures_sha256")
    ):
        raise Campaign108Error("campaign predecessor failure binding differs")
    unsigned = dict(receipt)
    receipt_digest = unsigned.pop("receipt_sha256", None)
    if receipt_digest != canonical_sha256(unsigned):
        raise Campaign108Error("campaign receipt aggregate seal differs")

    authority, selected, unused = _campaign_authority(spec)
    del unused
    bindings = receipt.get("bindings")
    expected_binding_fields = {
        "predecessor_failures_sha256",
        "campaign_authority_sha256", "candidate_authority_sha256",
        "authority_config_sha256", "caller_config_sha256",
        "caller_config_semantic_sha256", "cncp_sha256", "cncp_semantic_sha256",
        "campaign_runner_sha256", "native_output_sha256",
        "execution_context_sha256", "phase_authority_sha256",
        "phase_runtime_manifest_sha256", "phase_worker_sha256",
        "production_phase_response_sha256",
        "verification_phase_response_sha256",
        "postprocess_authority_sha256",
        "postprocess_runtime_manifest_sha256", "postprocess_worker_sha256",
        "projection_phase_request_sha256", "screen_phase_request_sha256",
        "projection_phase_response_sha256", "screen_phase_response_sha256",
        "projection_receipt_sha256", "screen_output_sha256",
        "executable_artifact_sha256", "candidate_config_sha256",
        "generator_evidence_sha256", "replay_sha256", "screen_result_sha256",
    }
    if not isinstance(bindings, Mapping) or set(bindings) != expected_binding_fields:
        raise Campaign108Error("campaign digest bindings differ")
    for field in expected_binding_fields:
        _sha256(bindings[field], "campaign %s" % field)
    if (
        bindings["predecessor_failures_sha256"] != canonical_sha256(list(predecessors))
        or
        bindings["campaign_authority_sha256"] != authority["aggregate_sha256"]
        or bindings["candidate_authority_sha256"] != selected["manifest_sha256"]
        or bindings["authority_config_sha256"] != selected["config_sha256"]
        or bindings["caller_config_sha256"] != bindings["candidate_config_sha256"]
        or bindings["campaign_runner_sha256"] != _sha256_bytes(_read_bytes(Path(__file__), "campaign runner"))
    ):
        raise Campaign108Error("campaign authority binding differs")

    artifact_names = {
        "attempt", "campaign_authority", "phase_authority",
        "postprocess_authority", "native_output", "projection_receipt",
        "screen_output", "executable_artifact", "generator_evidence", "replay",
        "screen_result",
    }
    artifacts = receipt.get("artifacts")
    if not isinstance(artifacts, Mapping) or set(artifacts) != artifact_names:
        raise Campaign108Error("campaign artifact index differs")
    paths = _artifact_paths(Path(campaign_directory), spec.candidate_id)
    artifact_identities = {}
    for name in artifact_names:
        identity = artifacts[name]
        if not isinstance(identity, Mapping) or set(identity) != {
            "path", "size_bytes", "sha256", "semantic_sha256"
        }:
            raise Campaign108Error("campaign artifact identity differs")
        if identity["path"] != paths[name].name:
            raise Campaign108Error("campaign artifact path differs")
        observed = _regular_file_identity(paths[name], "%s artifact" % name)
        if observed != (identity["size_bytes"], identity["sha256"]):
            raise Campaign108Error("campaign artifact bytes differ")
        artifact_identities[name] = dict(identity)

    reader = _SequentialArtifactReader(paths, artifact_identities)
    stored_authority = reader.json("campaign_authority")
    if stored_authority != authority:
        raise Campaign108Error("stored campaign authority differs")
    del stored_authority
    phase_authority = _verify_phase_authority(reader.json("phase_authority"))
    execution_context = _verify_execution_context(
        phase_authority["execution_context"]
    )
    if (
        phase_authority["aggregate_sha256"]
        != bindings["phase_authority_sha256"]
        or phase_authority["execution_context_sha256"]
        != bindings["execution_context_sha256"]
        or phase_authority["runtime_manifest_sha256"]
        != bindings["phase_runtime_manifest_sha256"]
        or phase_authority["worker_sha256"] != bindings["phase_worker_sha256"]
    ):
        raise Campaign108Error("campaign phase authority binding differs")
    postprocess_authority = _verify_postprocess_authority(
        reader.json("postprocess_authority")
    )
    if (
        postprocess_authority["aggregate_sha256"]
        != bindings["postprocess_authority_sha256"]
        or postprocess_authority["execution_context_sha256"]
        != bindings["execution_context_sha256"]
        or postprocess_authority["runtime_manifest_sha256"]
        != bindings["postprocess_runtime_manifest_sha256"]
        or postprocess_authority["worker_sha256"]
        != bindings["postprocess_worker_sha256"]
    ):
        raise Campaign108Error("campaign postprocess authority binding differs")
    if (
        postprocess_authority["campaign_epoch"] != epoch
        or postprocess_authority["attempt_sha256"]
        != receipt.get("attempt_sha256")
    ):
        raise Campaign108Error("campaign postprocess attempt binding differs")
    native_digest = artifacts["native_output"]["semantic_sha256"]
    native_identity = {
        "size_bytes": artifacts["native_output"]["size_bytes"],
        "bytes_sha256": artifacts["native_output"]["sha256"],
        "semantic_sha256": native_digest,
    }
    if (
        native_digest != bindings["native_output_sha256"]
        or postprocess_authority["native_output_identity"] != native_identity
    ):
        raise Campaign108Error("postprocess native identity binding differs")
    for mode, binding_field in (
        ("production", "production_phase_response_sha256"),
        ("verification", "verification_phase_response_sha256"),
    ):
        expected_phase_response = _phase_response(
            mode,
            spec.candidate_id,
            execution_context,
            native_identity["size_bytes"],
            native_identity["bytes_sha256"],
            str(native_digest),
            phase_authority["runtime_manifest"],
        )
        if expected_phase_response["aggregate_sha256"] != bindings[binding_field]:
            raise Campaign108Error("campaign phase response binding differs")
    projection_digest = artifacts["projection_receipt"]["semantic_sha256"]
    screen_digest = artifacts["screen_output"]["semantic_sha256"]
    projection_identity = {
        "size_bytes": artifacts["projection_receipt"]["size_bytes"],
        "bytes_sha256": artifacts["projection_receipt"]["sha256"],
        "semantic_sha256": projection_digest,
    }
    screen_output_identity = {
        "size_bytes": artifacts["screen_output"]["size_bytes"],
        "bytes_sha256": artifacts["screen_output"]["sha256"],
        "semantic_sha256": screen_digest,
    }
    executable_identity = {
        "size_bytes": artifacts["executable_artifact"]["size_bytes"],
        "bytes_sha256": artifacts["executable_artifact"]["sha256"],
        "semantic_sha256": artifacts["executable_artifact"]["sha256"],
    }
    request_paths = postprocess_authority["request_paths"]
    postprocess_paths = {
        name: Path(str(request_paths[field]))
        for name, field in (
            ("native_output", "native_output_path"),
            ("projection_receipt", "projection_receipt_path"),
            ("screen_output", "screen_output_path"),
            ("executable_artifact", "executable_artifact_path"),
            ("screen_result", "screen_result_path"),
        )
    }
    if any(
        postprocess_paths[name].resolve() != paths[name].resolve()
        for name in postprocess_paths
    ):
        raise Campaign108Error("postprocess authority artifact paths differ")
    config_path = Path(str(request_paths["config_path"]))
    cncp_path = Path(str(request_paths["cncp_path"]))
    dataset_path = Path(str(request_paths["dataset_directory"]))
    if (
        _regular_file_identity(config_path, "candidate config")[1]
        != bindings["caller_config_sha256"]
        or _regular_file_identity(cncp_path, "CNCP")[1]
        != bindings["cncp_sha256"]
    ):
        raise Campaign108Error("postprocess authority input paths differ")
    projection_request = _postprocess_request(
        "projection", spec.candidate_id, dataset_path, config_path, cncp_path,
        postprocess_paths, execution_context, native_identity,
        postprocess_authority["runtime_manifest"], epoch,
        str(receipt["attempt_sha256"]),
    )
    expected_projection_response = _postprocess_response(
        "projection", spec.candidate_id, execution_context, native_identity,
        projection_identity, screen_output_identity, executable_identity,
        bindings["candidate_config_sha256"],
        postprocess_authority["runtime_manifest"], epoch,
        str(receipt["attempt_sha256"]),
        str(projection_request["request_sha256"]),
    )
    if (
        projection_request["request_sha256"]
        != bindings["projection_phase_request_sha256"]
        or expected_projection_response["request_sha256"]
        != bindings["projection_phase_request_sha256"]
        or
        expected_projection_response["aggregate_sha256"]
        != bindings["projection_phase_response_sha256"]
    ):
        raise Campaign108Error("projection phase response binding differs")
    verification_response = _invoke_postprocess_phase(
        "verification", spec.candidate_id, dataset_path, config_path,
        cncp_path, postprocess_paths, execution_context, native_identity,
        postprocess_authority["runtime_manifest"], epoch,
        str(receipt["attempt_sha256"]), expected_projection_response,
    )
    if (
        verification_response["projection_phase_response_sha256"]
        != expected_projection_response["aggregate_sha256"]
        or _projection_identities(verification_response)
        != (projection_identity, screen_output_identity, executable_identity)
    ):
        raise Campaign108Error("bounded semantic verification differs")

    replay = reader.json("replay")
    replay_unsigned = dict(replay)
    replay_digest = replay_unsigned.pop("replay_sha256", None)
    if (
        set(replay) != {
            "schema", "candidate_id", "campaign_epoch", "attempt_sha256",
            "mode", "neutral_input_sha256",
            "adapter_execution_count", "production_native_bytes_sha256",
            "replay_native_bytes_sha256", "native_output_byte_identical",
            "replay_used_for_tuning", "replay_output_used_for_screen",
            "phase_authority_sha256", "production_phase_response_sha256",
            "verification_phase_response_sha256",
            "replay_sha256",
        }
        or replay.get("schema") != REPLAY_SCHEMA
        or replay.get("candidate_id") != spec.candidate_id
        or replay.get("campaign_epoch") != epoch
        or replay.get("attempt_sha256") != receipt.get("attempt_sha256")
        or replay.get("mode") != "verifier_replay"
        or replay.get("neutral_input_sha256")
        != execution_context["neutral_input_sha256"]
        or replay.get("adapter_execution_count") != 2
        or replay.get("native_output_byte_identical") is not True
        or replay.get("replay_used_for_tuning") is not False
        or replay.get("replay_output_used_for_screen") is not False
        or replay.get("phase_authority_sha256")
        != bindings["phase_authority_sha256"]
        or replay.get("production_phase_response_sha256")
        != bindings["production_phase_response_sha256"]
        or replay.get("verification_phase_response_sha256")
        != bindings["verification_phase_response_sha256"]
        or replay.get("production_native_bytes_sha256") != artifacts["native_output"]["sha256"]
        or replay.get("replay_native_bytes_sha256") != artifacts["native_output"]["sha256"]
        or replay_digest != canonical_sha256(replay_unsigned)
        or replay_digest != bindings["replay_sha256"]
    ):
        raise Campaign108Error("campaign verifier replay seal differs")
    del replay
    evidence = reader.json("generator_evidence")
    evidence_unsigned = dict(evidence)
    evidence_digest = evidence_unsigned.pop("aggregate_sha256", None)
    ordered_window_ids = list(execution_context["ordered_window_ids"])
    if (
        set(evidence) != {
            "schema", "candidate_id", "authority_name",
            "campaign_epoch", "attempt_sha256", "predecessor_failures_sha256",
            "campaign_authority_sha256", "candidate_authority_sha256",
            "native_output_sha256", "projection_receipt_sha256",
            "screen_output_sha256", "executable_artifact_sha256",
            "candidate_config_sha256", "campaign_runner_sha256",
            "ordered_window_ids", "execution_context_sha256",
            "phase_authority_sha256", "phase_runtime_manifest_sha256",
            "phase_worker_sha256", "production_phase_response_sha256",
            "verification_phase_response_sha256",
            "postprocess_authority_sha256",
            "postprocess_runtime_manifest_sha256",
            "postprocess_worker_sha256",
            "projection_phase_request_sha256",
            "projection_phase_response_sha256",
            "screen_phase_request_sha256",
            "screen_phase_response_sha256", "aggregate_sha256",
        }
        or evidence.get("schema") != GENERATOR_EVIDENCE_SCHEMA
        or evidence.get("candidate_id") != spec.candidate_id
        or evidence.get("authority_name") != spec.authority_name
        or evidence.get("campaign_epoch") != epoch
        or evidence.get("attempt_sha256") != receipt.get("attempt_sha256")
        or evidence.get("predecessor_failures_sha256")
        != bindings["predecessor_failures_sha256"]
        or evidence.get("campaign_authority_sha256") != bindings["campaign_authority_sha256"]
        or evidence.get("candidate_authority_sha256")
        != bindings["candidate_authority_sha256"]
        or evidence.get("native_output_sha256") != native_digest
        or evidence.get("projection_receipt_sha256") != bindings["projection_receipt_sha256"]
        or evidence.get("screen_output_sha256") != screen_digest
        or evidence.get("executable_artifact_sha256") != bindings["executable_artifact_sha256"]
        or evidence.get("candidate_config_sha256") != bindings["candidate_config_sha256"]
        or evidence.get("campaign_runner_sha256") != bindings["campaign_runner_sha256"]
        or evidence.get("ordered_window_ids") != ordered_window_ids
        or any(
            evidence.get(field) != bindings[field]
            for field in (
                "execution_context_sha256", "phase_authority_sha256",
                "phase_runtime_manifest_sha256", "phase_worker_sha256",
                "production_phase_response_sha256",
                "verification_phase_response_sha256",
                "postprocess_authority_sha256",
                "postprocess_runtime_manifest_sha256",
                "postprocess_worker_sha256",
                "projection_phase_request_sha256",
                "projection_phase_response_sha256",
                "screen_phase_request_sha256",
                "screen_phase_response_sha256",
            )
        )
        or evidence_digest != canonical_sha256(evidence_unsigned)
        or evidence_digest != bindings["generator_evidence_sha256"]
    ):
        raise Campaign108Error("campaign generator evidence differs")
    del evidence
    attempt = reader.json("attempt")
    attempt_unsigned = dict(attempt)
    attempt_digest = attempt_unsigned.pop("attempt_sha256", None)
    if (
        set(attempt) != {
            "schema", "candidate_id", "authority_name", "campaign_epoch",
            "attempt_index", "predecessor_failures",
            "predecessor_failures_sha256",
            "campaign_authority_sha256", "candidate_authority_sha256",
            "authority_config_sha256", "caller_config_sha256",
            "caller_config_semantic_sha256", "cncp_sha256",
            "cncp_semantic_sha256", "campaign_runner_sha256",
            "adapter_execution_count", "verification_replay_count",
            "verification_replay_is_tuning", "retry_allowed", "tuning_allowed",
            "attempt_sha256",
        }
        or attempt.get("schema") != ATTEMPT_SCHEMA
        or attempt.get("candidate_id") != spec.candidate_id
        or attempt.get("authority_name") != spec.authority_name
        or attempt.get("campaign_epoch") != epoch
        or attempt.get("attempt_index") != 1
        or attempt.get("predecessor_failures") != list(predecessors)
        or attempt.get("predecessor_failures_sha256")
        != bindings["predecessor_failures_sha256"]
        or attempt.get("adapter_execution_count") != 2
        or attempt.get("verification_replay_count") != 1
        or attempt.get("verification_replay_is_tuning") is not False
        or attempt.get("retry_allowed") is not False
        or attempt.get("tuning_allowed") is not False
        or any(
            attempt.get(field) != bindings[field]
            for field in (
                "campaign_authority_sha256", "candidate_authority_sha256",
                "authority_config_sha256", "caller_config_sha256",
                "caller_config_semantic_sha256", "cncp_sha256",
                "cncp_semantic_sha256", "campaign_runner_sha256",
            )
        )
        or attempt_digest != canonical_sha256(attempt_unsigned)
        or attempt_digest != receipt.get("attempt_sha256")
    ):
        raise Campaign108Error("campaign attempt seal differs")
    del attempt
    result = reader.json("screen_result")
    result_digest = screen108.verify_screen108_result_envelope(result)
    provenance = result.get("provenance")
    if (
        result.get("candidate_id") != spec.candidate_id
        or canonical_sha256(_screen_result_cncp(result)) != bindings["cncp_semantic_sha256"]
        or not isinstance(provenance, Mapping)
        or provenance.get("candidate_output_sha256") != screen_digest
        or provenance.get("candidate_executable_sha256") != bindings["executable_artifact_sha256"]
        or provenance.get("candidate_config_sha256") != bindings["candidate_config_sha256"]
        or result_digest != bindings["screen_result_sha256"]
    ):
        raise Campaign108Error("campaign screen result binding differs")
    screen_result_identity = {
        "size_bytes": artifacts["screen_result"]["size_bytes"],
        "bytes_sha256": artifacts["screen_result"]["sha256"],
        "semantic_sha256": result_digest,
    }
    screen_request = _postprocess_request(
        "screen", spec.candidate_id, dataset_path, config_path, cncp_path,
        postprocess_paths, execution_context, native_identity,
        postprocess_authority["runtime_manifest"], epoch,
        str(receipt["attempt_sha256"]), expected_projection_response,
    )
    expected_screen_response = _postprocess_response(
        "screen", spec.candidate_id, execution_context, native_identity,
        projection_identity, screen_output_identity, executable_identity,
        bindings["candidate_config_sha256"],
        postprocess_authority["runtime_manifest"], epoch,
        str(receipt["attempt_sha256"]),
        str(screen_request["request_sha256"]), screen_result_identity,
        str(expected_projection_response["aggregate_sha256"]),
    )
    if (
        screen_request["request_sha256"]
        != bindings["screen_phase_request_sha256"]
        or expected_screen_response["request_sha256"]
        != bindings["screen_phase_request_sha256"]
        or expected_screen_response["aggregate_sha256"]
        != bindings["screen_phase_response_sha256"]
    ):
        raise Campaign108Error("screen phase response binding differs")
    expected_semantic = {
        "attempt": attempt_digest,
        "campaign_authority": bindings["campaign_authority_sha256"],
        "phase_authority": bindings["phase_authority_sha256"],
        "postprocess_authority": bindings["postprocess_authority_sha256"],
        "native_output": native_digest,
        "projection_receipt": projection_digest,
        "screen_output": screen_digest,
        "executable_artifact": artifacts["executable_artifact"]["sha256"],
        "generator_evidence": evidence_digest,
        "replay": replay_digest,
        "screen_result": result_digest,
    }
    if any(
        artifacts[name].get("semantic_sha256") != digest
        for name, digest in expected_semantic.items()
    ):
        raise Campaign108Error("campaign artifact semantic binding differs")
    return str(receipt_digest)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Dispatch exactly one source-bound Stage3 adapter to locked NEW108"
    )
    parser.add_argument("--candidate-id", choices=FROZEN_CANDIDATE_IDS, required=True)
    parser.add_argument("--dataset-dir", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--cncp", type=Path, required=True)
    parser.add_argument("--campaign-dir", type=Path, required=True)
    parser.add_argument("--campaign-epoch", type=int, default=1)
    parser.add_argument(
        "--predecessor-failure-receipt",
        type=Path,
        action="append",
        default=[],
    )
    args = parser.parse_args(argv)
    receipt = run_campaign108(
        args.candidate_id,
        args.dataset_dir,
        args.config,
        args.cncp,
        args.campaign_dir,
        args.campaign_epoch,
        args.predecessor_failure_receipt,
    )
    verified = verify_campaign108_receipt(
        receipt, args.campaign_dir, args.predecessor_failure_receipt
    )
    if verified != receipt["receipt_sha256"]:
        raise Campaign108Error("CLI receipt verification differs")
    print("receipt_sha256=%s" % receipt["receipt_sha256"])
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Campaign108Error as exc:
        print("campaign108: %s" % exc, file=sys.stderr)
        sys.exit(2)


__all__ = (
    "ATTEMPT_SCHEMA", "CAMPAIGN_SCHEMA", "DSPB_ID", "FAILURE_SCHEMA",
    "FROZEN_CANDIDATE_IDS", "GENERATOR_EVIDENCE_SCHEMA", "NeutralAdapterView",
    "NeutralBaselineView",
    "RG3_ID", "REPLAY_SCHEMA", "SO3_PLL_ID", "Campaign108Error",
    "frozen_candidate_config", "frozen_candidate_config_bytes", "run_campaign108",
    "verify_campaign108_failure_receipt", "verify_campaign108_receipt",
)
