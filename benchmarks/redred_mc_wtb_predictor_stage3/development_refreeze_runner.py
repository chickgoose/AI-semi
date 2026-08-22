"""Single-attempt orchestration for consumed-NEW108 development measurement.

This runner is deliberately independent of :mod:`campaign108`.  Callers
inject the query-only input builder, candidate, label loader, and evaluator.
The candidate is invoked with only a verified Stage3ExecutionInput.  Its
output must be an exact, bounded, flat query-only envelope: full warmup event,
pose, and window rows are structurally unrepresentable.  Labels and the
evaluator are not invoked until the compact output bytes have been created
exclusively and re-read unchanged.  Numeric measurements remain evaluator-
owned; runner artifacts retain only a metric-free measurement commitment.
An authority/candidate consumption marker is created with ``O_EXCL`` before
candidate execution, so crashes, retries, and alternate output directories
fail closed.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import inspect
import json
import math
import os
from pathlib import Path, PurePosixPath
import re
import stat
from typing import Callable, Dict, Mapping, Optional, Sequence, Tuple

from benchmarks.redred_mc_wtb_stage4_contract import (
    canonical_json_bytes,
    canonical_sha256,
)

from . import development_refreeze as _refreeze
from . import execution_authority as _execution


ATTEMPT_SCHEMA = (
    "redred.mc_wtb_predictor_stage3.development_refreeze_attempt/v1"
)
RESULT_SCHEMA = (
    "redred.mc_wtb_predictor_stage3.development_refreeze_result/v1"
)
EXECUTION_AUTHORITY_SCHEMA = (
    "redred.mc_wtb_predictor_stage3.development_refreeze_execution_authority/v1"
)
OUTPUT_VERIFICATION_SCHEMA = (
    "redred.mc_wtb_predictor_stage3.compact_query_output_verification/v1"
)
COMPACT_OUTPUT_SCHEMA = (
    "redred.mc_wtb_predictor_stage3.compact_query_output/v1"
)
MEASUREMENT_COMMITMENT_SCHEMA = (
    "redred.mc_wtb_predictor_stage3.development_measurement_commitment/v1"
)
CONSUMPTION_SCHEMA = (
    "redred.mc_wtb_predictor_stage3.development_authority_consumption/v1"
)
ATTEMPT_STATUS = "DEVELOPMENT_REFREEZE_SINGLE_ATTEMPT_SEALED"
RESULT_STATUS = "DEVELOPMENT_MEASUREMENT_RECORDED"

_SHA256 = re.compile(r"[0-9a-f]{64}\Z")
_REFREEZE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,126}[A-Za-z0-9]\Z")
_ARTIFACT_STEM = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,126}\Z")
_FORBIDDEN_ARGUMENTS = frozenset((
    "campaign_epoch", "epoch", "predecessor_failure_receipts",
    "predecessor_failures", "predecessor_receipts",
))

_ATTEMPT_FIELDS = frozenset((
    "schema", "status", "authority_domain", "refreeze_id", "candidate_id",
    "artifact_stem", "attempt_index", "development_refreeze_authority_sha256",
    "development_execution_authority_sha256", "output_verifier_sha256",
    "consumption_marker_name", "consumption_marker_sha256",
    "artifact_anchor_sha256",
    "legacy_migration_receipt_sha256", "proposal_sha256", "direction_sha256",
    "execution_input_schema", "execution_input_aggregate_sha256",
    "neutral_input_sha256", "ordered_window_ids_sha256",
    "ordered_query_event_ids_sha256", "measurement_policy_sha256",
    "ordered_query_paths_sha256",
    "warmup_transcript_sha256", "warmup_snapshot_sha256",
    "campaign_epoch_accepted", "predecessor_lineage_accepted",
    "retry_allowed", "tuning_allowed", "attempt_sha256",
))
_ARTIFACT_FIELDS = frozenset((
    "path", "size_bytes", "sha256", "semantic_sha256",
))
_BINDING_FIELDS = frozenset((
    "development_refreeze_authority_sha256",
    "development_execution_authority_sha256", "output_verifier_sha256",
    "legacy_migration_receipt_sha256", "proposal_sha256", "direction_sha256",
    "execution_input_aggregate_sha256", "neutral_input_sha256",
    "ordered_window_ids_sha256", "ordered_query_event_ids_sha256",
    "ordered_query_paths_sha256",
    "candidate_output_schema", "candidate_output_aggregate_sha256",
    "candidate_output_raw_sha256", "label_authority_aggregate_sha256",
    "output_verification_sha256", "warmup_transcript_sha256",
    "warmup_snapshot_sha256", "measurement_commitment_sha256",
    "consumption_marker_sha256", "artifact_anchor_sha256",
))
_POLICY_FIELDS = frozenset((
    "cohort_role", "legacy_outcomes_unseen", "descriptive_only",
    "development_model_measurement_allowed", "development_comparison_allowed",
    "unbiased_claim_allowed", "generalization_claim_allowed",
    "promotion_allowed", "rtl_ppa_allowed", "epoch2_authorized",
    "holdout_reconstituted", "single_attempt_per_candidate_config",
    "retry_performed", "tuning_performed",
    "labels_accessed_before_candidate_output_seal",
    "evaluator_started_before_candidate_output_seal",
))
_RESULT_FIELDS = frozenset((
    "schema", "status", "authority_domain", "refreeze_id", "candidate_id",
    "attempt_sha256", "bindings", "artifacts", "consumption", "policy",
    "receipt_sha256",
))
_EXECUTION_AUTHORITY_FIELDS = frozenset((
    "schema", "status", "authority_domain", "refreeze_id", "candidate_id",
    "development_refreeze_authority_sha256",
    "execution_input_aggregate_sha256", "ordered_query_ids_sha256",
    "ordered_query_paths_sha256", "artifact_anchor_sha256",
    "warmup_transcript_sha256", "warmup_snapshot_sha256",
    "output_verifier_sha256", "labels_visible_to_candidate",
    "evaluator_visible_to_candidate", "compact_query_output_required",
    "full_warmup_event_rows_allowed", "authority_sha256",
))
_OUTPUT_VERIFICATION_FIELDS = frozenset((
    "schema", "status", "candidate_id", "compact_output_schema",
    "compact_output_aggregate_sha256", "execution_input_aggregate_sha256",
    "ordered_query_ids", "ordered_query_ids_sha256", "query_output_count",
    "ordered_query_paths", "ordered_query_paths_sha256",
    "warmup_transcript_sha256", "warmup_snapshot_sha256",
    "output_verifier_sha256", "labels_absent",
    "evaluator_dependencies_absent", "full_warmup_event_rows_absent",
    "proof_sha256",
))
_COMPACT_OUTPUT_FIELDS = frozenset((
    "schema", "candidate_id", "candidate_output_schema",
    "execution_input_aggregate_sha256", "ordered_query_ids_sha256",
    "ordered_query_paths_sha256",
    "warmup_transcript_sha256", "warmup_snapshot_sha256", "query_outputs",
    "aggregate_sha256",
))
_QUERY_OUTPUT_FIELDS = frozenset((
    "window_id", "event_id", "query_result", "query_result_sha256",
))
_MEASUREMENT_COMMITMENT_FIELDS = frozenset((
    "schema", "status", "candidate_id", "candidate_output_aggregate_sha256",
    "label_authority_aggregate_sha256", "output_verification_sha256",
    "measurement_artifact_sha256", "measurement_artifact_size_bytes",
    "metrics_embedded", "scores_embedded", "commitment_sha256",
))
_CONSUMPTION_FIELDS = frozenset((
    "schema", "status", "authority_domain", "refreeze_id", "candidate_id",
    "development_refreeze_authority_sha256",
    "development_execution_authority_sha256", "artifact_anchor_sha256",
    "output_directory_sha256",
    "single_consumption", "retry_allowed", "replay_allowed",
    "consumption_sha256",
))
_FORBIDDEN_QUERY_RESULT_KEYS = frozenset((
    "events", "poses", "windows", "warmup_events", "warmup_poses",
    "input_events", "input_poses", "event_streams", "pose_streams",
    "neutral_registry", "registry", "records", "simulation",
    "score_free_current_cav_trace", "source_events", "source_event_rows",
    "event_id", "pose_id", "window_id",
    "timestamp_ns", "polarity", "is_query", "sensor_ray",
    "causal_pose_source_index", "transform_guard_valid", "quaternion_xyzw",
    "commit_cycle", "source_event_count", "warmup_event_count",
    "pose_input_count",
))


class DevelopmentRefreezeRunnerError(ValueError):
    """A runtime boundary, seal, path, or single-attempt rule failed."""


@dataclass(frozen=True)
class DevelopmentRefreezeCallbacks:
    """Injected stages; invocation order is owned solely by this runner."""

    neutral_input_builder_sha256: str
    stage3_adapter_sha256: str
    output_verifier_sha256: str
    output_verifier_source_path: Path
    evaluator_sha256: str
    build_execution_input: Callable[[], Mapping[str, object]]
    execute_candidate: Callable[[Mapping[str, object]], Mapping[str, object]]
    verify_label_free_output: Callable[
        [Mapping[str, object], Mapping[str, object]], Mapping[str, object]
    ]
    load_label_authority: Callable[[], Mapping[str, object]]
    evaluate: Callable[
        [Mapping[str, object], Mapping[str, object], Mapping[str, object],
         Mapping[str, object]],
        Mapping[str, object],
    ]


def _mapping(value: object, where: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        raise DevelopmentRefreezeRunnerError("%s must be an object" % where)
    return value


def _exact(value: object, fields: frozenset, where: str) -> Mapping[str, object]:
    row = _mapping(value, where)
    if frozenset(row) != fields:
        raise DevelopmentRefreezeRunnerError("%s field schema differs" % where)
    return row


def _sha(value: object, where: str) -> str:
    if type(value) is not str or _SHA256.fullmatch(value) is None:
        raise DevelopmentRefreezeRunnerError("%s must be lowercase SHA-256" % where)
    return value


def _canonical_copy(value: object, where: str) -> object:
    try:
        payload = canonical_json_bytes(value)
        return json.loads(payload.decode("ascii"))
    except (TypeError, ValueError, UnicodeError, json.JSONDecodeError) as exc:
        raise DevelopmentRefreezeRunnerError(
            "%s is not finite canonical JSON" % where
        ) from exc


def _direct_seal(value: Mapping[str, object], field: str, where: str) -> str:
    supplied = _sha(value.get(field), "%s seal" % where)
    unsigned = dict(value)
    unsigned.pop(field, None)
    if canonical_sha256(unsigned) != supplied:
        raise DevelopmentRefreezeRunnerError("%s seal differs" % where)
    return supplied


def _same_or_inside(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def _canonical_output_path(output_directory: Path) -> Path:
    output = Path(output_directory)
    if not output.is_absolute() or output.name in ("", ".", ".."):
        raise DevelopmentRefreezeRunnerError(
            "output directory must be an absolute new child path"
        )
    parent = output.parent
    if parent.is_symlink() or not parent.is_dir():
        raise DevelopmentRefreezeRunnerError("output parent is not a real directory")
    try:
        resolved_parent = parent.resolve(strict=True)
    except OSError as exc:
        raise DevelopmentRefreezeRunnerError("output parent cannot be resolved") from exc
    if parent != resolved_parent or output != parent / output.name:
        raise DevelopmentRefreezeRunnerError("output path is not canonical")
    if output.exists() or output.is_symlink():
        raise DevelopmentRefreezeRunnerError("output directory already exists")
    return output


def _preserved_roots(
    artifact_anchor: Path, legacy_hold_receipt: Mapping[str, object]
) -> Tuple[Path, ...]:
    anchor = Path(artifact_anchor).resolve(strict=True)
    roots = legacy_hold_receipt.get("preserved_roots")
    if type(roots) is not list:
        raise DevelopmentRefreezeRunnerError("preserved root inventory differs")
    result = []
    for row in roots:
        value = _mapping(row, "preserved root")
        relative = value.get("path")
        if type(relative) is not str:
            raise DevelopmentRefreezeRunnerError("preserved root path differs")
        parsed = PurePosixPath(relative)
        if parsed.is_absolute() or str(parsed) != relative or any(
            part in ("", ".", "..") for part in parsed.parts
        ):
            raise DevelopmentRefreezeRunnerError("preserved root path is unsafe")
        result.append((anchor / relative).resolve(strict=True))
    return tuple(result)


def _reject_output_overlap(output: Path, preserved: Sequence[Path]) -> None:
    for root in preserved:
        if _same_or_inside(output, root) or _same_or_inside(root, output):
            raise DevelopmentRefreezeRunnerError(
                "output directory overlaps a preserved v4 root"
            )


def _create_output_directory(path: Path) -> None:
    try:
        path.mkdir(mode=0o700, parents=False, exist_ok=False)
    except OSError as exc:
        raise DevelopmentRefreezeRunnerError(
            "cannot exclusively create output directory"
        ) from exc
    try:
        mode = path.lstat().st_mode
    except OSError as exc:
        raise DevelopmentRefreezeRunnerError("cannot inspect output directory") from exc
    if not stat.S_ISDIR(mode) or path.is_symlink():
        raise DevelopmentRefreezeRunnerError("output directory identity differs")


def _exclusive_write(path: Path, payload: bytes, where: str) -> None:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    flags |= getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
    try:
        descriptor = os.open(str(path), flags, 0o600)
    except OSError as exc:
        raise DevelopmentRefreezeRunnerError("cannot exclusively create %s" % where) from exc
    try:
        opened = os.fstat(descriptor)
        if not stat.S_ISREG(opened.st_mode) or opened.st_nlink != 1:
            raise DevelopmentRefreezeRunnerError("%s identity differs" % where)
        offset = 0
        while offset < len(payload):
            written = os.write(descriptor, payload[offset:])
            if written <= 0:
                raise DevelopmentRefreezeRunnerError("cannot write %s" % where)
            offset += written
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    directory_fd = os.open(str(path.parent), os.O_RDONLY)
    try:
        os.fsync(directory_fd)
    finally:
        os.close(directory_fd)


def _check_bytes(path: Path, payload: bytes, where: str) -> None:
    try:
        before = path.lstat()
        actual = path.read_bytes()
        after = path.lstat()
    except OSError as exc:
        raise DevelopmentRefreezeRunnerError("cannot re-read %s" % where) from exc
    if (
        not stat.S_ISREG(before.st_mode)
        or path.is_symlink()
        or (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns)
        != (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns)
        or actual != payload
    ):
        raise DevelopmentRefreezeRunnerError("%s changed after exclusive seal" % where)


def _bound_callback_source(
    callback: Callable[..., object], source_path: Path
) -> Tuple[Path, bytes, str]:
    path = Path(source_path)
    if not path.is_absolute() or path.is_symlink() or not path.is_file():
        raise DevelopmentRefreezeRunnerError(
            "output verifier source is not a real absolute file"
        )
    try:
        resolved = path.resolve(strict=True)
    except OSError as exc:
        raise DevelopmentRefreezeRunnerError(
            "output verifier source cannot be resolved"
        ) from exc
    if path != resolved:
        raise DevelopmentRefreezeRunnerError(
            "output verifier source path is not canonical"
        )
    implementation = inspect.getsourcefile(callback)
    if implementation is None and hasattr(callback, "__call__"):
        implementation = inspect.getsourcefile(callback.__call__)
    if implementation is None or Path(implementation).resolve() != path:
        raise DevelopmentRefreezeRunnerError(
            "output verifier callable is not defined by its bound source"
        )
    try:
        before = path.lstat()
        payload = path.read_bytes()
        after = path.lstat()
    except OSError as exc:
        raise DevelopmentRefreezeRunnerError(
            "output verifier source cannot be read"
        ) from exc
    if (
        not stat.S_ISREG(before.st_mode)
        or (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns)
        != (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns)
    ):
        raise DevelopmentRefreezeRunnerError(
            "output verifier source changed while binding"
        )
    return path, payload, hashlib.sha256(payload).hexdigest()


def _artifact(path: Path, payload: bytes, semantic: str) -> Mapping[str, object]:
    return {
        "path": path.name,
        "size_bytes": len(payload),
        "sha256": hashlib.sha256(payload).hexdigest(),
        "semantic_sha256": _sha(semantic, "artifact semantic digest"),
    }


def _reject_rich_query_result(value: object, where: str) -> None:
    """Require a bounded flat payload in which rich rows cannot be encoded."""

    result = _mapping(value, where)
    if not result or len(result) > 64:
        raise DevelopmentRefreezeRunnerError(
            "%s is not a bounded flat query result" % where
        )
    for key, child in result.items():
        if type(key) is not str or not key or len(key) > 128:
            raise DevelopmentRefreezeRunnerError(
                "%s contains a non-canonical key" % where
            )
        normalized = key.lower().replace("-", "_")
        if (
            normalized in _FORBIDDEN_QUERY_RESULT_KEYS
            or "warmup" in normalized
            or normalized.endswith("_event_rows")
            or normalized.endswith("_pose_rows")
        ):
            raise DevelopmentRefreezeRunnerError(
                "%s contains full warmup/rich row structure" % where
            )
        values = child if isinstance(child, list) else [child]
        if isinstance(child, list) and (not child or len(child) > 64):
            raise DevelopmentRefreezeRunnerError(
                "%s contains an unbounded query-result array" % where
            )
        for item in values:
            if isinstance(item, (Mapping, list, tuple)):
                raise DevelopmentRefreezeRunnerError(
                    "%s contains nested rich-row-capable structure" % where
                )
            if isinstance(item, float) and not math.isfinite(item):
                raise DevelopmentRefreezeRunnerError(
                    "%s contains a non-finite result" % where
                )
            if isinstance(item, str) and len(item) > 4096:
                raise DevelopmentRefreezeRunnerError(
                    "%s contains an oversized result string" % where
                )


def _compact_output(
    value: object, candidate_id: str
) -> Tuple[Mapping[str, object], str, Sequence[Mapping[str, object]]]:
    """Verify the exact compact envelope without materializing warmup rows."""

    output = _exact(
        _canonical_copy(value, "compact candidate output"),
        _COMPACT_OUTPUT_FIELDS,
        "compact candidate output",
    )
    if (
        output["schema"] != COMPACT_OUTPUT_SCHEMA
        or output["candidate_id"] != candidate_id
        or type(output["candidate_output_schema"]) is not str
        or not output["candidate_output_schema"]
    ):
        raise DevelopmentRefreezeRunnerError("compact output envelope differs")
    for field in (
        "execution_input_aggregate_sha256", "ordered_query_ids_sha256",
        "ordered_query_paths_sha256",
        "warmup_transcript_sha256", "warmup_snapshot_sha256",
    ):
        _sha(output[field], "compact output %s" % field)
    rows = output["query_outputs"]
    if type(rows) is not list or not rows:
        raise DevelopmentRefreezeRunnerError("compact query outputs differ")
    query_paths = []
    for index, value_row in enumerate(rows):
        row = _exact(value_row, _QUERY_OUTPUT_FIELDS, "compact query output")
        window_id = row["window_id"]
        event_id = row["event_id"]
        if (
            type(window_id) is not str
            or not window_id
            or len(window_id) > 256
            or isinstance(event_id, bool)
            or not isinstance(event_id, int)
            or event_id < 0
        ):
            raise DevelopmentRefreezeRunnerError("compact query ID differs")
        result = _mapping(row["query_result"], "compact query result")
        _reject_rich_query_result(result, "query_outputs[%d].query_result" % index)
        if row["query_result_sha256"] != canonical_sha256(result):
            raise DevelopmentRefreezeRunnerError("compact query result seal differs")
        query_paths.append({"window_id": window_id, "event_id": event_id})
    query_ids = [row["event_id"] for row in query_paths]
    if (
        len(query_ids) != len(set(query_ids))
        or output["ordered_query_ids_sha256"] != canonical_sha256(query_ids)
        or output["ordered_query_paths_sha256"]
        != canonical_sha256(query_paths)
    ):
        raise DevelopmentRefreezeRunnerError("compact query order differs")
    return (
        output,
        _direct_seal(output, "aggregate_sha256", "compact candidate output"),
        tuple(query_paths),
    )


def verify_development_refreeze_execution_authority(
    value: object,
    *,
    development_refreeze_authority_sha256: str,
    candidate_id: str,
    execution_input_aggregate_sha256: str,
    ordered_query_ids_sha256: str,
    artifact_anchor_sha256: str,
) -> str:
    """Verify the candidate-specific compact-output authority before execution."""

    authority = _exact(
        value, _EXECUTION_AUTHORITY_FIELDS, "development execution authority"
    )
    if (
        authority["schema"] != EXECUTION_AUTHORITY_SCHEMA
        or authority["status"] != "DEVELOPMENT_REFREEZE_EXECUTION_AUTHORIZED"
        or authority["authority_domain"] != "CONSUMED_NEW108_DEVELOPMENT"
        or authority["candidate_id"] != candidate_id
        or authority["development_refreeze_authority_sha256"]
        != _sha(
            development_refreeze_authority_sha256,
            "development refreeze authority pin",
        )
        or authority["execution_input_aggregate_sha256"]
        != _sha(execution_input_aggregate_sha256, "execution input pin")
        or authority["ordered_query_ids_sha256"]
        != _sha(ordered_query_ids_sha256, "ordered query ID pin")
        or authority["artifact_anchor_sha256"]
        != _sha(artifact_anchor_sha256, "artifact anchor pin")
        or authority["labels_visible_to_candidate"] is not False
        or authority["evaluator_visible_to_candidate"] is not False
        or authority["compact_query_output_required"] is not True
        or authority["full_warmup_event_rows_allowed"] is not False
    ):
        raise DevelopmentRefreezeRunnerError(
            "development execution authority boundary differs"
        )
    for field in (
        "ordered_query_paths_sha256", "warmup_transcript_sha256",
        "warmup_snapshot_sha256",
        "output_verifier_sha256",
    ):
        _sha(authority[field], "development execution authority %s" % field)
    return _direct_seal(
        authority, "authority_sha256", "development execution authority"
    )


def _output_verification(
    value: object,
    *,
    candidate_id: str,
    compact_output: Mapping[str, object],
    compact_output_sha256: str,
    compact_query_paths: Sequence[Mapping[str, object]],
    execution_authority: Mapping[str, object],
) -> Tuple[Mapping[str, object], str]:
    proof = _exact(
        _canonical_copy(value, "compact output verification"),
        _OUTPUT_VERIFICATION_FIELDS,
        "compact output verification",
    )
    query_ids = proof["ordered_query_ids"]
    if type(query_ids) is not list or not query_ids or any(
        isinstance(item, bool) or not isinstance(item, int) or item < 0
        for item in query_ids
    ):
        raise DevelopmentRefreezeRunnerError("verified query IDs differ")
    raw_paths = proof["ordered_query_paths"]
    if type(raw_paths) is not list or not raw_paths:
        raise DevelopmentRefreezeRunnerError("verified query paths differ")
    query_paths = []
    for raw_path in raw_paths:
        path = _exact(
            raw_path, frozenset(("window_id", "event_id")),
            "verified query path",
        )
        if (
            type(path["window_id"]) is not str
            or not path["window_id"]
            or isinstance(path["event_id"], bool)
            or not isinstance(path["event_id"], int)
            or path["event_id"] < 0
        ):
            raise DevelopmentRefreezeRunnerError("verified query path differs")
        query_paths.append(dict(path))
    query_digest = canonical_sha256(query_ids)
    query_paths_digest = canonical_sha256(query_paths)
    if (
        proof["schema"] != OUTPUT_VERIFICATION_SCHEMA
        or proof["status"] != "LABEL_FREE_COMPACT_QUERY_OUTPUT_VERIFIED"
        or proof["candidate_id"] != candidate_id
        or proof["compact_output_schema"] != compact_output["schema"]
        or proof["compact_output_aggregate_sha256"] != compact_output_sha256
        or compact_output["execution_input_aggregate_sha256"]
        != execution_authority["execution_input_aggregate_sha256"]
        or compact_output["ordered_query_ids_sha256"] != query_digest
        or compact_output["ordered_query_paths_sha256"] != query_paths_digest
        or tuple(query_paths) != tuple(compact_query_paths)
        or query_ids != [row["event_id"] for row in query_paths]
        or compact_output["warmup_transcript_sha256"]
        != execution_authority["warmup_transcript_sha256"]
        or compact_output["warmup_snapshot_sha256"]
        != execution_authority["warmup_snapshot_sha256"]
        or proof["execution_input_aggregate_sha256"]
        != execution_authority["execution_input_aggregate_sha256"]
        or proof["ordered_query_ids_sha256"] != query_digest
        or query_digest != execution_authority["ordered_query_ids_sha256"]
        or proof["ordered_query_paths_sha256"] != query_paths_digest
        or query_paths_digest
        != execution_authority["ordered_query_paths_sha256"]
        or type(proof["query_output_count"]) is not int
        or proof["query_output_count"] != len(query_ids)
        or proof["warmup_transcript_sha256"]
        != execution_authority["warmup_transcript_sha256"]
        or proof["warmup_snapshot_sha256"]
        != execution_authority["warmup_snapshot_sha256"]
        or proof["output_verifier_sha256"]
        != execution_authority["output_verifier_sha256"]
        or proof["labels_absent"] is not True
        or proof["evaluator_dependencies_absent"] is not True
        or proof["full_warmup_event_rows_absent"] is not True
    ):
        raise DevelopmentRefreezeRunnerError(
            "compact output verification binding differs"
        )
    return proof, _direct_seal(
        proof, "proof_sha256", "compact output verification"
    )


def _measurement_commitment(
    value: object,
    *,
    candidate_id: str,
    candidate_output_sha256: str,
    label_authority_sha256: str,
    output_verification_sha256: str,
) -> Tuple[Mapping[str, object], str]:
    commitment = _exact(
        _canonical_copy(value, "development measurement commitment"),
        _MEASUREMENT_COMMITMENT_FIELDS,
        "development measurement commitment",
    )
    if (
        commitment["schema"] != MEASUREMENT_COMMITMENT_SCHEMA
        or commitment["status"] != "DEVELOPMENT_MEASUREMENT_COMMITTED"
        or commitment["candidate_id"] != candidate_id
        or commitment["candidate_output_aggregate_sha256"]
        != candidate_output_sha256
        or commitment["label_authority_aggregate_sha256"]
        != label_authority_sha256
        or commitment["output_verification_sha256"]
        != output_verification_sha256
        or commitment["metrics_embedded"] is not False
        or commitment["scores_embedded"] is not False
        or isinstance(commitment["measurement_artifact_size_bytes"], bool)
        or not isinstance(commitment["measurement_artifact_size_bytes"], int)
        or commitment["measurement_artifact_size_bytes"] < 1
    ):
        raise DevelopmentRefreezeRunnerError(
            "development measurement commitment boundary differs"
        )
    _sha(
        commitment["measurement_artifact_sha256"],
        "development measurement artifact digest",
    )
    return commitment, _direct_seal(
        commitment, "commitment_sha256", "development measurement commitment"
    )


def _consumption_marker_name(
    development_refreeze_authority_sha256: str, candidate_id: str
) -> str:
    candidate_digest = hashlib.sha256(candidate_id.encode("utf-8")).hexdigest()
    return "development-refreeze-consumed.%s.%s.json" % (
        development_refreeze_authority_sha256,
        candidate_digest,
    )


def _consumption_marker(
    *,
    refreeze_id: str,
    candidate_id: str,
    development_refreeze_authority_sha256: str,
    development_execution_authority_sha256: str,
    artifact_anchor_sha256: str,
    output_directory: Path,
) -> Tuple[Mapping[str, object], str]:
    body = {
        "schema": CONSUMPTION_SCHEMA,
        "status": "DEVELOPMENT_AUTHORITY_CONSUMED",
        "authority_domain": "CONSUMED_NEW108_DEVELOPMENT",
        "refreeze_id": refreeze_id,
        "candidate_id": candidate_id,
        "development_refreeze_authority_sha256": (
            development_refreeze_authority_sha256
        ),
        "development_execution_authority_sha256": (
            development_execution_authority_sha256
        ),
        "artifact_anchor_sha256": artifact_anchor_sha256,
        "output_directory_sha256": canonical_sha256(str(output_directory)),
        "single_consumption": True,
        "retry_allowed": False,
        "replay_allowed": False,
    }
    marker = dict(body, consumption_sha256=canonical_sha256(body))
    return marker, marker["consumption_sha256"]


def _verify_consumption_marker(
    value: object,
    *,
    expected_refreeze_authority_sha256: str,
    expected_execution_authority_sha256: str,
    expected_artifact_anchor_sha256: str,
    expected_refreeze_id: str,
    expected_candidate_id: str,
    expected_output_directory: Path,
) -> str:
    marker = _exact(value, _CONSUMPTION_FIELDS, "authority consumption marker")
    if (
        marker["schema"] != CONSUMPTION_SCHEMA
        or marker["status"] != "DEVELOPMENT_AUTHORITY_CONSUMED"
        or marker["authority_domain"] != "CONSUMED_NEW108_DEVELOPMENT"
        or marker["refreeze_id"] != expected_refreeze_id
        or marker["candidate_id"] != expected_candidate_id
        or marker["development_refreeze_authority_sha256"]
        != expected_refreeze_authority_sha256
        or marker["development_execution_authority_sha256"]
        != expected_execution_authority_sha256
        or marker["artifact_anchor_sha256"] != expected_artifact_anchor_sha256
        or marker["output_directory_sha256"]
        != canonical_sha256(str(expected_output_directory))
        or marker["single_consumption"] is not True
        or marker["retry_allowed"] is not False
        or marker["replay_allowed"] is not False
    ):
        raise DevelopmentRefreezeRunnerError("authority consumption boundary differs")
    return _direct_seal(marker, "consumption_sha256", "authority consumption marker")


def _policy() -> Mapping[str, object]:
    return {
        "cohort_role": "DEVELOPMENT_CONSUMED",
        "legacy_outcomes_unseen": "UNKNOWN",
        "descriptive_only": True,
        "development_model_measurement_allowed": True,
        "development_comparison_allowed": False,
        "unbiased_claim_allowed": False,
        "generalization_claim_allowed": False,
        "promotion_allowed": False,
        "rtl_ppa_allowed": False,
        "epoch2_authorized": False,
        "holdout_reconstituted": False,
        "single_attempt_per_candidate_config": True,
        "retry_performed": False,
        "tuning_performed": False,
        "labels_accessed_before_candidate_output_seal": False,
        "evaluator_started_before_candidate_output_seal": False,
    }


def _verify_attempt(value: object) -> str:
    attempt = _exact(value, _ATTEMPT_FIELDS, "development refreeze attempt")
    if (
        attempt["schema"] != ATTEMPT_SCHEMA
        or attempt["status"] != ATTEMPT_STATUS
        or attempt["authority_domain"] != "CONSUMED_NEW108_DEVELOPMENT"
        or type(attempt["attempt_index"]) is not int
        or attempt["attempt_index"] != 1
        or attempt["campaign_epoch_accepted"] is not False
        or attempt["predecessor_lineage_accepted"] is not False
        or attempt["retry_allowed"] is not False
        or attempt["tuning_allowed"] is not False
        or attempt["candidate_id"] not in _refreeze.CANDIDATE_IDS
        or type(attempt["refreeze_id"]) is not str
        or _REFREEZE_ID.fullmatch(attempt["refreeze_id"]) is None
        or type(attempt["artifact_stem"]) is not str
        or _ARTIFACT_STEM.fullmatch(attempt["artifact_stem"]) is None
        or type(attempt["consumption_marker_name"]) is not str
        or PurePosixPath(attempt["consumption_marker_name"]).name
        != attempt["consumption_marker_name"]
        or attempt["execution_input_schema"] != _execution.EXECUTION_INPUT_SCHEMA
    ):
        raise DevelopmentRefreezeRunnerError("development attempt boundary differs")
    for field in (
        "development_refreeze_authority_sha256",
        "development_execution_authority_sha256", "output_verifier_sha256",
        "consumption_marker_sha256", "artifact_anchor_sha256",
        "legacy_migration_receipt_sha256", "proposal_sha256", "direction_sha256",
        "execution_input_aggregate_sha256", "neutral_input_sha256",
        "ordered_window_ids_sha256", "ordered_query_event_ids_sha256",
        "ordered_query_paths_sha256",
        "measurement_policy_sha256", "warmup_transcript_sha256",
        "warmup_snapshot_sha256",
    ):
        _sha(attempt[field], "attempt %s" % field)
    return _direct_seal(attempt, "attempt_sha256", "development refreeze attempt")


def _verify_result_structure(value: object) -> str:
    result = _exact(value, _RESULT_FIELDS, "development measurement result")
    if (
        result["schema"] != RESULT_SCHEMA
        or result["status"] != RESULT_STATUS
        or result["authority_domain"] != "CONSUMED_NEW108_DEVELOPMENT"
    ):
        raise DevelopmentRefreezeRunnerError("development result identity differs")
    bindings = _exact(result["bindings"], _BINDING_FIELDS, "result bindings")
    for field, digest in bindings.items():
        if field != "candidate_output_schema":
            _sha(digest, "result binding %s" % field)
    if type(bindings["candidate_output_schema"]) is not str or not bindings[
        "candidate_output_schema"
    ]:
        raise DevelopmentRefreezeRunnerError("candidate output schema differs")
    artifacts = _mapping(result["artifacts"], "result artifacts")
    if frozenset(artifacts) != frozenset((
        "attempt", "execution_authority", "candidate_output",
        "output_verification", "measurement_commitment",
    )):
        raise DevelopmentRefreezeRunnerError("result artifact set differs")
    for name, artifact in artifacts.items():
        row = _exact(artifact, _ARTIFACT_FIELDS, "%s artifact" % name)
        if (
            type(row["path"]) is not str
            or PurePosixPath(row["path"]).name != row["path"]
            or isinstance(row["size_bytes"], bool)
            or not isinstance(row["size_bytes"], int)
            or row["size_bytes"] < 1
        ):
            raise DevelopmentRefreezeRunnerError("%s artifact metadata differs" % name)
        _sha(row["sha256"], "%s raw digest" % name)
        _sha(row["semantic_sha256"], "%s semantic digest" % name)
    consumption = _exact(
        result["consumption"], _ARTIFACT_FIELDS, "consumption artifact"
    )
    if (
        type(consumption["path"]) is not str
        or PurePosixPath(consumption["path"]).name != consumption["path"]
        or isinstance(consumption["size_bytes"], bool)
        or not isinstance(consumption["size_bytes"], int)
        or consumption["size_bytes"] < 1
    ):
        raise DevelopmentRefreezeRunnerError("consumption artifact differs")
    _sha(consumption["sha256"], "consumption raw digest")
    _sha(consumption["semantic_sha256"], "consumption semantic digest")
    policy = _exact(result["policy"], _POLICY_FIELDS, "result policy")
    if policy != _policy():
        raise DevelopmentRefreezeRunnerError("development claim boundary differs")
    _sha(result["attempt_sha256"], "result attempt digest")
    return _direct_seal(result, "receipt_sha256", "development measurement result")


def verify_development_refreeze_result(
    value: object,
    output_directory: Path,
    artifact_anchor: Path,
    *,
    expected_authority_sha256: Optional[str] = None,
) -> str:
    """Verify the final receipt and exact immutable artifact inventory."""

    digest = _verify_result_structure(value)
    result = _mapping(value, "development measurement result")
    if expected_authority_sha256 is not None and result["bindings"][
        "development_refreeze_authority_sha256"
    ] != _sha(expected_authority_sha256, "expected refreeze authority"):
        raise DevelopmentRefreezeRunnerError("refreeze authority pin differs")
    root = Path(output_directory)
    if not root.is_absolute() or root.is_symlink() or not root.is_dir():
        raise DevelopmentRefreezeRunnerError("result directory differs")
    anchor = Path(artifact_anchor)
    if not anchor.is_absolute() or anchor.is_symlink() or not anchor.is_dir():
        raise DevelopmentRefreezeRunnerError("artifact anchor differs")
    try:
        resolved_anchor = anchor.resolve(strict=True)
    except OSError as exc:
        raise DevelopmentRefreezeRunnerError("artifact anchor cannot resolve") from exc
    if resolved_anchor != anchor:
        raise DevelopmentRefreezeRunnerError("artifact anchor is not canonical")
    artifact_anchor_sha256 = canonical_sha256(str(anchor))
    expected_names = {
        artifact["path"] for artifact in result["artifacts"].values()
    }
    expected_names.add("development-measurement.json")
    actual_names = {child.name for child in root.iterdir()}
    if actual_names != expected_names:
        raise DevelopmentRefreezeRunnerError("result directory inventory differs")
    parsed = {}  # type: Dict[str, Mapping[str, object]]
    raw_payloads = {}  # type: Dict[str, bytes]
    for name, artifact in result["artifacts"].items():
        path = root / artifact["path"]
        if path.is_symlink() or not path.is_file():
            raise DevelopmentRefreezeRunnerError("result artifact identity differs")
        payload = path.read_bytes()
        if (
            len(payload) != artifact["size_bytes"]
            or hashlib.sha256(payload).hexdigest() != artifact["sha256"]
        ):
            raise DevelopmentRefreezeRunnerError("result artifact bytes differ")
        try:
            value = json.loads(
                payload.decode("ascii"),
                object_pairs_hook=lambda pairs: _json_pairs(pairs, name),
                parse_constant=lambda token: (_ for _ in ()).throw(
                    ValueError("non-finite %s" % token)
                ),
            )
        except (UnicodeError, ValueError, json.JSONDecodeError) as exc:
            raise DevelopmentRefreezeRunnerError(
                "result artifact is not strict JSON"
            ) from exc
        row = _mapping(value, "%s artifact content" % name)
        if canonical_json_bytes(row) != payload:
            raise DevelopmentRefreezeRunnerError(
                "result artifact is not canonical JSON"
            )
        parsed[name] = row
        raw_payloads[name] = payload

    attempt = parsed["attempt"]
    attempt_digest = _verify_attempt(attempt)
    execution_authority = parsed["execution_authority"]
    execution_authority_digest = verify_development_refreeze_execution_authority(
        execution_authority,
        development_refreeze_authority_sha256=attempt[
            "development_refreeze_authority_sha256"
        ],
        candidate_id=attempt["candidate_id"],
        execution_input_aggregate_sha256=attempt[
            "execution_input_aggregate_sha256"
        ],
        ordered_query_ids_sha256=attempt["ordered_query_event_ids_sha256"],
        artifact_anchor_sha256=artifact_anchor_sha256,
    )
    candidate = parsed["candidate_output"]
    candidate, candidate_digest, compact_query_paths = _compact_output(
        candidate, attempt["candidate_id"]
    )
    proof, proof_digest = _output_verification(
        parsed["output_verification"],
        candidate_id=attempt["candidate_id"],
        compact_output=candidate,
        compact_output_sha256=candidate_digest,
        compact_query_paths=compact_query_paths,
        execution_authority=execution_authority,
    )
    commitment, commitment_digest = _measurement_commitment(
        parsed["measurement_commitment"],
        candidate_id=attempt["candidate_id"],
        candidate_output_sha256=candidate_digest,
        label_authority_sha256=result["bindings"][
            "label_authority_aggregate_sha256"
        ],
        output_verification_sha256=proof_digest,
    )
    expected_paths = {
        "attempt": attempt["artifact_stem"] + ".attempt.json",
        "execution_authority": (
            attempt["artifact_stem"] + ".execution-authority.json"
        ),
        "candidate_output": attempt["artifact_stem"] + ".candidate-output.json",
        "output_verification": (
            attempt["artifact_stem"] + ".output-verification.json"
        ),
        "measurement_commitment": (
            attempt["artifact_stem"] + ".measurement-commitment.json"
        ),
    }
    for name, semantic in (
        ("attempt", attempt_digest),
        ("execution_authority", execution_authority_digest),
        ("candidate_output", candidate_digest),
        ("output_verification", proof_digest),
        ("measurement_commitment", commitment_digest),
    ):
        artifact = result["artifacts"][name]
        if (
            artifact["path"] != expected_paths[name]
            or artifact["semantic_sha256"] != semantic
        ):
            raise DevelopmentRefreezeRunnerError(
                "result artifact semantic binding differs"
            )
    bindings = result["bindings"]
    if (
        result["attempt_sha256"] != attempt_digest
        or result["candidate_id"] != attempt["candidate_id"]
        or result["refreeze_id"] != attempt["refreeze_id"]
        or bindings["development_refreeze_authority_sha256"]
        != attempt["development_refreeze_authority_sha256"]
        or bindings["development_execution_authority_sha256"]
        != attempt["development_execution_authority_sha256"]
        or bindings["development_execution_authority_sha256"]
        != execution_authority_digest
        or bindings["output_verifier_sha256"]
        != attempt["output_verifier_sha256"]
        or bindings["legacy_migration_receipt_sha256"]
        != attempt["legacy_migration_receipt_sha256"]
        or bindings["proposal_sha256"] != attempt["proposal_sha256"]
        or bindings["direction_sha256"] != attempt["direction_sha256"]
        or bindings["execution_input_aggregate_sha256"]
        != attempt["execution_input_aggregate_sha256"]
        or bindings["neutral_input_sha256"] != attempt["neutral_input_sha256"]
        or bindings["ordered_window_ids_sha256"]
        != attempt["ordered_window_ids_sha256"]
        or bindings["ordered_query_event_ids_sha256"]
        != attempt["ordered_query_event_ids_sha256"]
        or bindings["ordered_query_paths_sha256"]
        != attempt["ordered_query_paths_sha256"]
        or bindings["candidate_output_schema"] != candidate.get("schema")
        or candidate.get("candidate_id") != result["candidate_id"]
        or bindings["candidate_output_aggregate_sha256"] != candidate_digest
        or bindings["candidate_output_raw_sha256"]
        != hashlib.sha256(raw_payloads["candidate_output"]).hexdigest()
        or bindings["output_verification_sha256"] != proof_digest
        or bindings["measurement_commitment_sha256"] != commitment_digest
        or bindings["consumption_marker_sha256"]
        != attempt["consumption_marker_sha256"]
        or bindings["artifact_anchor_sha256"]
        != attempt["artifact_anchor_sha256"]
        or proof.get("candidate_id") != result["candidate_id"]
        or proof.get("compact_output_aggregate_sha256") != candidate_digest
        or proof.get("execution_input_aggregate_sha256")
        != bindings["execution_input_aggregate_sha256"]
        or proof.get("ordered_query_ids_sha256")
        != bindings["ordered_query_event_ids_sha256"]
        or proof.get("ordered_query_paths_sha256")
        != bindings["ordered_query_paths_sha256"]
        or proof.get("warmup_transcript_sha256")
        != bindings["warmup_transcript_sha256"]
        or proof.get("warmup_snapshot_sha256")
        != bindings["warmup_snapshot_sha256"]
        or proof.get("output_verifier_sha256")
        != bindings["output_verifier_sha256"]
        or execution_authority.get("development_refreeze_authority_sha256")
        != bindings["development_refreeze_authority_sha256"]
        or execution_authority.get("candidate_id") != result["candidate_id"]
        or execution_authority.get("refreeze_id") != result["refreeze_id"]
        or execution_authority.get("execution_input_aggregate_sha256")
        != bindings["execution_input_aggregate_sha256"]
        or execution_authority.get("ordered_query_ids_sha256")
        != bindings["ordered_query_event_ids_sha256"]
        or execution_authority.get("ordered_query_paths_sha256")
        != bindings["ordered_query_paths_sha256"]
        or execution_authority.get("warmup_transcript_sha256")
        != bindings["warmup_transcript_sha256"]
        or execution_authority.get("warmup_snapshot_sha256")
        != bindings["warmup_snapshot_sha256"]
        or execution_authority.get("output_verifier_sha256")
        != bindings["output_verifier_sha256"]
        or execution_authority.get("artifact_anchor_sha256")
        != bindings["artifact_anchor_sha256"]
        or bindings["artifact_anchor_sha256"] != artifact_anchor_sha256
    ):
        raise DevelopmentRefreezeRunnerError("result cross-binding differs")
    marker_name = _consumption_marker_name(
        bindings["development_refreeze_authority_sha256"],
        result["candidate_id"],
    )
    if (
        attempt["consumption_marker_name"] != marker_name
        or result["consumption"]["path"] != marker_name
    ):
        raise DevelopmentRefreezeRunnerError("consumption marker path differs")
    marker_path = anchor / marker_name
    if marker_path.is_symlink() or not marker_path.is_file():
        raise DevelopmentRefreezeRunnerError("consumption marker identity differs")
    marker_bytes = marker_path.read_bytes()
    consumption = result["consumption"]
    if (
        len(marker_bytes) != consumption["size_bytes"]
        or hashlib.sha256(marker_bytes).hexdigest() != consumption["sha256"]
    ):
        raise DevelopmentRefreezeRunnerError("consumption marker bytes differ")
    try:
        marker = json.loads(
            marker_bytes.decode("ascii"),
            object_pairs_hook=lambda pairs: _json_pairs(pairs, "consumption"),
            parse_constant=lambda token: (_ for _ in ()).throw(
                ValueError("non-finite %s" % token)
            ),
        )
    except (UnicodeError, ValueError, json.JSONDecodeError) as exc:
        raise DevelopmentRefreezeRunnerError(
            "consumption marker is not strict JSON"
        ) from exc
    if canonical_json_bytes(marker) != marker_bytes:
        raise DevelopmentRefreezeRunnerError("consumption marker is not canonical")
    consumption_digest = _verify_consumption_marker(
        marker,
        expected_refreeze_authority_sha256=bindings[
            "development_refreeze_authority_sha256"
        ],
        expected_execution_authority_sha256=bindings[
            "development_execution_authority_sha256"
        ],
        expected_artifact_anchor_sha256=artifact_anchor_sha256,
        expected_refreeze_id=result["refreeze_id"],
        expected_candidate_id=result["candidate_id"],
        expected_output_directory=root,
    )
    if (
        consumption_digest != consumption["semantic_sha256"]
        or consumption_digest != bindings["consumption_marker_sha256"]
    ):
        raise DevelopmentRefreezeRunnerError("consumption marker seal differs")
    result_path = root / "development-measurement.json"
    result_bytes = canonical_json_bytes(result)
    _check_bytes(result_path, result_bytes, "development measurement result")
    return digest


def _json_pairs(
    pairs: Sequence[Tuple[str, object]], where: str
) -> Dict[str, object]:
    result = {}  # type: Dict[str, object]
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key in %s" % where)
        result[key] = value
    return result


def run_development_refreeze(
    *,
    candidate_id: str,
    artifact_stem: str,
    artifact_anchor: Path,
    output_directory: Path,
    legacy_hold_receipt: Mapping[str, object],
    proposal: Mapping[str, object],
    direction: Mapping[str, object],
    authority: Mapping[str, object],
    execution_authority: Mapping[str, object],
    callbacks: DevelopmentRefreezeCallbacks,
    repo_root: Optional[Path] = None,
    **forbidden_arguments: object
) -> Mapping[str, object]:
    """Run one descriptive measurement; campaign epoch/retry lineage is invalid."""

    if forbidden_arguments:
        names = frozenset(forbidden_arguments)
        if names & _FORBIDDEN_ARGUMENTS:
            raise DevelopmentRefreezeRunnerError(
                "campaign epoch and predecessor arguments are forbidden"
            )
        raise DevelopmentRefreezeRunnerError("unknown runner argument")
    if type(candidate_id) is not str or candidate_id not in _refreeze.CANDIDATE_IDS:
        raise DevelopmentRefreezeRunnerError("candidate is not refreeze-authorized")
    if type(artifact_stem) is not str or _ARTIFACT_STEM.fullmatch(artifact_stem) is None:
        raise DevelopmentRefreezeRunnerError("artifact stem is not canonical")
    if not isinstance(callbacks, DevelopmentRefreezeCallbacks):
        raise DevelopmentRefreezeRunnerError("callback bundle differs")

    legacy_hold_receipt = _mapping(
        _canonical_copy(legacy_hold_receipt, "legacy HOLD receipt"),
        "legacy HOLD receipt",
    )
    proposal = _mapping(
        _canonical_copy(proposal, "development refreeze proposal"),
        "development refreeze proposal",
    )
    direction = _mapping(
        _canonical_copy(direction, "development refreeze direction"),
        "development refreeze direction",
    )
    authority = _mapping(
        _canonical_copy(authority, "development refreeze authority"),
        "development refreeze authority",
    )
    execution_authority = _mapping(
        _canonical_copy(
            execution_authority, "development execution authority"
        ),
        "development execution authority",
    )

    try:
        authority_digest = _refreeze.verify_development_refreeze_authority(
            authority, proposal, direction, legacy_hold_receipt, artifact_anchor
        )
    except _refreeze.DevelopmentRefreezeError as exc:
        raise DevelopmentRefreezeRunnerError("refreeze authority is invalid") from exc
    callback_bindings = {
        "neutral_input_builder_sha256": callbacks.neutral_input_builder_sha256,
        "stage3_adapter_sha256": callbacks.stage3_adapter_sha256,
        "evaluator_sha256": callbacks.evaluator_sha256,
    }
    for field, supplied in callback_bindings.items():
        if _sha(supplied, "callback %s" % field) != authority["bindings"][field]:
            raise DevelopmentRefreezeRunnerError(
                "callback implementation differs from refreeze authority"
            )
    verifier_source_path, verifier_source_bytes, verifier_source_sha256 = (
        _bound_callback_source(
            callbacks.verify_label_free_output,
            callbacks.output_verifier_source_path,
        )
    )
    if (
        _sha(callbacks.output_verifier_sha256, "output verifier callback digest")
        != verifier_source_sha256
    ):
        raise DevelopmentRefreezeRunnerError(
            "output verifier source digest differs from callback binding"
        )

    output = _canonical_output_path(Path(output_directory))
    preserved = _preserved_roots(Path(artifact_anchor), legacy_hold_receipt)
    _reject_output_overlap(output, preserved)
    anchor = Path(artifact_anchor).resolve(strict=True)
    artifact_anchor_sha256 = canonical_sha256(str(anchor))
    consumption_name = _consumption_marker_name(authority_digest, candidate_id)
    consumption_path = anchor / consumption_name
    if consumption_path.exists() or consumption_path.is_symlink():
        raise DevelopmentRefreezeRunnerError(
            "development authority was already consumed"
        )

    built = callbacks.build_execution_input()
    execution_input = _mapping(
        _canonical_copy(built, "execution input"), "execution input"
    )
    try:
        execution_digest = _execution.verify_stage3_execution_input(
            execution_input, repo_root=repo_root
        )
    except _execution.Stage3ExecutionAuthorityError as exc:
        raise DevelopmentRefreezeRunnerError("execution authority is invalid") from exc
    if authority["bindings"]["ordered_query_ids_sha256"] != execution_input[
        "ordered_query_event_ids_sha256"
    ]:
        raise DevelopmentRefreezeRunnerError(
            "execution query order differs from refreeze authority"
        )
    execution_authority_digest = verify_development_refreeze_execution_authority(
        execution_authority,
        development_refreeze_authority_sha256=authority_digest,
        candidate_id=candidate_id,
        execution_input_aggregate_sha256=execution_digest,
        ordered_query_ids_sha256=execution_input["ordered_query_event_ids_sha256"],
        artifact_anchor_sha256=artifact_anchor_sha256,
    )
    if (
        execution_authority["refreeze_id"] != authority["refreeze_id"]
        or verifier_source_sha256 != execution_authority["output_verifier_sha256"]
    ):
        raise DevelopmentRefreezeRunnerError(
            "output verifier differs from execution authority"
        )
    consumption, consumption_digest = _consumption_marker(
        refreeze_id=authority["refreeze_id"],
        candidate_id=candidate_id,
        development_refreeze_authority_sha256=authority_digest,
        development_execution_authority_sha256=execution_authority_digest,
        artifact_anchor_sha256=artifact_anchor_sha256,
        output_directory=output,
    )
    _verify_consumption_marker(
        consumption,
        expected_refreeze_authority_sha256=authority_digest,
        expected_execution_authority_sha256=execution_authority_digest,
        expected_artifact_anchor_sha256=artifact_anchor_sha256,
        expected_refreeze_id=authority["refreeze_id"],
        expected_candidate_id=candidate_id,
        expected_output_directory=output,
    )
    consumption_bytes = canonical_json_bytes(consumption)
    _exclusive_write(
        consumption_path, consumption_bytes, "authority consumption marker"
    )
    execution_bytes = canonical_json_bytes(execution_input)
    execution_authority_bytes = canonical_json_bytes(execution_authority)

    attempt_body = {
        "schema": ATTEMPT_SCHEMA,
        "status": ATTEMPT_STATUS,
        "authority_domain": "CONSUMED_NEW108_DEVELOPMENT",
        "refreeze_id": authority["refreeze_id"],
        "candidate_id": candidate_id,
        "artifact_stem": artifact_stem,
        "attempt_index": 1,
        "development_refreeze_authority_sha256": authority_digest,
        "development_execution_authority_sha256": execution_authority_digest,
        "output_verifier_sha256": execution_authority["output_verifier_sha256"],
        "consumption_marker_name": consumption_name,
        "consumption_marker_sha256": consumption_digest,
        "artifact_anchor_sha256": artifact_anchor_sha256,
        "legacy_migration_receipt_sha256": authority[
            "legacy_migration_receipt_sha256"
        ],
        "proposal_sha256": authority["proposal_sha256"],
        "direction_sha256": authority["direction_sha256"],
        "execution_input_schema": execution_input["schema"],
        "execution_input_aggregate_sha256": execution_digest,
        "neutral_input_sha256": execution_input["neutral_input_sha256"],
        "ordered_window_ids_sha256": execution_input["ordered_window_ids_sha256"],
        "ordered_query_event_ids_sha256": execution_input[
            "ordered_query_event_ids_sha256"
        ],
        "ordered_query_paths_sha256": execution_authority[
            "ordered_query_paths_sha256"
        ],
        "measurement_policy_sha256": canonical_sha256(
            authority["measurement_policy"]
        ),
        "warmup_transcript_sha256": execution_authority[
            "warmup_transcript_sha256"
        ],
        "warmup_snapshot_sha256": execution_authority[
            "warmup_snapshot_sha256"
        ],
        "campaign_epoch_accepted": False,
        "predecessor_lineage_accepted": False,
        "retry_allowed": False,
        "tuning_allowed": False,
    }
    attempt = dict(attempt_body, attempt_sha256=canonical_sha256(attempt_body))
    _verify_attempt(attempt)
    attempt_bytes = canonical_json_bytes(attempt)

    _create_output_directory(output)
    attempt_path = output / (artifact_stem + ".attempt.json")
    execution_authority_path = output / (
        artifact_stem + ".execution-authority.json"
    )
    candidate_path = output / (artifact_stem + ".candidate-output.json")
    verification_path = output / (
        artifact_stem + ".output-verification.json"
    )
    commitment_path = output / (
        artifact_stem + ".measurement-commitment.json"
    )
    result_path = output / "development-measurement.json"
    _exclusive_write(attempt_path, attempt_bytes, "development attempt")
    _exclusive_write(
        execution_authority_path,
        execution_authority_bytes,
        "development execution authority",
    )

    produced = callbacks.execute_candidate(
        _mapping(_canonical_copy(execution_input, "candidate execution input"),
                 "candidate execution input")
    )
    candidate_output, candidate_digest, compact_query_paths = _compact_output(
        produced, candidate_id
    )
    verified_output = callbacks.verify_label_free_output(
        _mapping(_canonical_copy(execution_input, "output verifier execution input"),
                 "output verifier execution input"),
        _mapping(_canonical_copy(candidate_output, "output verifier candidate output"),
                 "output verifier candidate output"),
    )
    output_verification, output_verification_digest = _output_verification(
        verified_output,
        candidate_id=candidate_id,
        compact_output=candidate_output,
        compact_output_sha256=candidate_digest,
        compact_query_paths=compact_query_paths,
        execution_authority=execution_authority,
    )
    candidate_bytes = canonical_json_bytes(candidate_output)
    verification_bytes = canonical_json_bytes(output_verification)
    _exclusive_write(candidate_path, candidate_bytes, "candidate output")
    _exclusive_write(
        verification_path, verification_bytes, "compact output verification"
    )
    _check_bytes(candidate_path, candidate_bytes, "candidate output")
    _check_bytes(
        verification_path, verification_bytes, "compact output verification"
    )
    _check_bytes(
        verifier_source_path, verifier_source_bytes, "output verifier source"
    )
    _check_bytes(
        consumption_path, consumption_bytes, "authority consumption marker"
    )
    if canonical_json_bytes(execution_input) != execution_bytes:
        raise DevelopmentRefreezeRunnerError("execution authority changed")
    try:
        _refreeze.verify_legacy_migration_hold_receipt(
            legacy_hold_receipt, artifact_anchor
        )
    except _refreeze.DevelopmentRefreezeError as exc:
        raise DevelopmentRefreezeRunnerError("preserved v4 artifacts changed") from exc

    # This is the first point at which a label callback may be invoked.
    loaded_labels = callbacks.load_label_authority()
    label_authority = _mapping(
        _canonical_copy(loaded_labels, "label authority"), "label authority"
    )
    try:
        label_digest = _execution.verify_stage3_label_authority(
            label_authority, execution_input, repo_root=repo_root
        )
        if (
            label_authority["selector_authority"][
                "stage12_source_split_plan_sha256"
            ] != authority["bindings"]["source_split_plan_sha256"]
            or label_authority["selector_labels_sidecar_sha256"]
            != authority["bindings"]["selector_labels_sidecar_sha256"]
        ):
            raise DevelopmentRefreezeRunnerError(
                "label authority differs from refreeze bindings"
            )
    except _execution.Stage3ExecutionAuthorityError as exc:
        raise DevelopmentRefreezeRunnerError("post-output label authority is invalid") from exc
    _check_bytes(candidate_path, candidate_bytes, "candidate output")

    # This is the first point at which an evaluator callback may be invoked.
    measured = callbacks.evaluate(
        _mapping(_canonical_copy(execution_input, "evaluator execution input"),
                 "evaluator execution input"),
        _mapping(_canonical_copy(candidate_output, "evaluator candidate output"),
                 "evaluator candidate output"),
        _mapping(_canonical_copy(label_authority, "evaluator label authority"),
                 "evaluator label authority"),
        _mapping(_canonical_copy(output_verification, "evaluator output proof"),
                 "evaluator output proof"),
    )
    measurement_commitment, commitment_digest = _measurement_commitment(
        measured,
        candidate_id=candidate_id,
        candidate_output_sha256=candidate_digest,
        label_authority_sha256=label_digest,
        output_verification_sha256=output_verification_digest,
    )
    commitment_bytes = canonical_json_bytes(measurement_commitment)
    _exclusive_write(
        commitment_path, commitment_bytes, "development measurement commitment"
    )

    label_bytes = canonical_json_bytes(label_authority)
    try:
        _execution.verify_stage3_label_authority(
            label_authority, execution_input, repo_root=repo_root
        )
        _refreeze.verify_development_refreeze_authority(
            authority, proposal, direction, legacy_hold_receipt, artifact_anchor
        )
    except (_execution.Stage3ExecutionAuthorityError,
            _refreeze.DevelopmentRefreezeError) as exc:
        raise DevelopmentRefreezeRunnerError(
            "authority changed during measurement"
        ) from exc
    if canonical_json_bytes(label_authority) != label_bytes:
        raise DevelopmentRefreezeRunnerError("label authority changed")
    for path, payload, where in (
        (attempt_path, attempt_bytes, "development attempt"),
        (execution_authority_path, execution_authority_bytes,
         "development execution authority"),
        (candidate_path, candidate_bytes, "candidate output"),
        (verification_path, verification_bytes, "compact output verification"),
        (commitment_path, commitment_bytes, "development measurement commitment"),
        (verifier_source_path, verifier_source_bytes, "output verifier source"),
        (consumption_path, consumption_bytes, "authority consumption marker"),
    ):
        _check_bytes(path, payload, where)

    artifacts = {
        "attempt": _artifact(attempt_path, attempt_bytes, attempt["attempt_sha256"]),
        "execution_authority": _artifact(
            execution_authority_path,
            execution_authority_bytes,
            execution_authority_digest,
        ),
        "candidate_output": _artifact(candidate_path, candidate_bytes, candidate_digest),
        "output_verification": _artifact(
            verification_path, verification_bytes, output_verification_digest
        ),
        "measurement_commitment": _artifact(
            commitment_path, commitment_bytes, commitment_digest
        ),
    }
    bindings = {
        "development_refreeze_authority_sha256": authority_digest,
        "development_execution_authority_sha256": execution_authority_digest,
        "output_verifier_sha256": execution_authority["output_verifier_sha256"],
        "legacy_migration_receipt_sha256": authority[
            "legacy_migration_receipt_sha256"
        ],
        "proposal_sha256": authority["proposal_sha256"],
        "direction_sha256": authority["direction_sha256"],
        "execution_input_aggregate_sha256": execution_digest,
        "neutral_input_sha256": execution_input["neutral_input_sha256"],
        "ordered_window_ids_sha256": execution_input["ordered_window_ids_sha256"],
        "ordered_query_event_ids_sha256": execution_input[
            "ordered_query_event_ids_sha256"
        ],
        "ordered_query_paths_sha256": execution_authority[
            "ordered_query_paths_sha256"
        ],
        "candidate_output_schema": candidate_output["schema"],
        "candidate_output_aggregate_sha256": candidate_digest,
        "candidate_output_raw_sha256": hashlib.sha256(candidate_bytes).hexdigest(),
        "label_authority_aggregate_sha256": label_digest,
        "output_verification_sha256": output_verification_digest,
        "warmup_transcript_sha256": execution_authority[
            "warmup_transcript_sha256"
        ],
        "warmup_snapshot_sha256": execution_authority[
            "warmup_snapshot_sha256"
        ],
        "measurement_commitment_sha256": commitment_digest,
        "consumption_marker_sha256": consumption_digest,
        "artifact_anchor_sha256": artifact_anchor_sha256,
    }
    result_body = {
        "schema": RESULT_SCHEMA,
        "status": RESULT_STATUS,
        "authority_domain": "CONSUMED_NEW108_DEVELOPMENT",
        "refreeze_id": authority["refreeze_id"],
        "candidate_id": candidate_id,
        "attempt_sha256": attempt["attempt_sha256"],
        "bindings": bindings,
        "artifacts": artifacts,
        "consumption": _artifact(
            consumption_path, consumption_bytes, consumption_digest
        ),
        "policy": _policy(),
    }
    result = dict(result_body, receipt_sha256=canonical_sha256(result_body))
    _verify_result_structure(result)
    result_bytes = canonical_json_bytes(result)
    _exclusive_write(result_path, result_bytes, "development measurement result")
    try:
        _refreeze.verify_legacy_migration_hold_receipt(
            legacy_hold_receipt, artifact_anchor
        )
    except _refreeze.DevelopmentRefreezeError as exc:
        raise DevelopmentRefreezeRunnerError(
            "preserved v4 artifacts changed before completion"
        ) from exc
    verify_development_refreeze_result(
        result,
        output,
        anchor,
        expected_authority_sha256=authority_digest,
    )
    return result


__all__ = (
    "ATTEMPT_SCHEMA", "ATTEMPT_STATUS", "COMPACT_OUTPUT_SCHEMA",
    "CONSUMPTION_SCHEMA", "EXECUTION_AUTHORITY_SCHEMA",
    "MEASUREMENT_COMMITMENT_SCHEMA", "OUTPUT_VERIFICATION_SCHEMA",
    "RESULT_SCHEMA", "RESULT_STATUS",
    "DevelopmentRefreezeCallbacks", "DevelopmentRefreezeRunnerError",
    "run_development_refreeze",
    "verify_development_refreeze_execution_authority",
    "verify_development_refreeze_result",
)
