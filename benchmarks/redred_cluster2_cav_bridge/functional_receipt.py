"""Fail-closed seal for the scoped Cluster2/CAV functional assay.

This module binds authorities and already-computed functional artifacts.  It
does not execute CAV, an evaluator, RTL, or any quality computation.  The
three software views intentionally share one occurrence-time CAV geometry;
native retirement latency remains an observational sidecar only.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import math
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

from .contract import (
    canonical_json_bytes,
    validate_source_event,
    validate_transport_outcome,
)
from .world_grid import COORDINATE_CONVENTION


RECEIPT_SCHEMA = "redred.cluster2_cav_bridge.functional_assay_receipt/v1"
POPULATION_COUNT = 8503
PATH_ORDER = ("RAW-CAV", "AER_OCC-CAV", "AER_RET-CAV")
PATH_TO_VIEW = {
    "RAW-CAV": "RAW4X4_MATCHED",
    "AER_OCC-CAV": "AER_OCC",
    "AER_RET-CAV": "AER_RET",
}
GRID_WIDTH = 512
GRID_HEIGHT = 256
GRID_CELL_COUNT = GRID_WIDTH * GRID_HEIGHT
SIDECAR_SCHEMA = "redred.cluster2_cav_bridge.native_latency_sidecar/v1"
SIDECAR_ORDER = "retire_cycle,retire_native_lane,retire_col,event_id"
SIDECAR_SEMANTICS = "TRANSPORT_LATENCY_INJECTION_NOT_PHYSICAL_REPLAY"
NATIVE_CLOCK_PERIOD_PS = 2000
PATH_RESULT_SCHEMA = "redred.cluster2_cav_bridge.functional_path_result/v1"
GRID_ROW_SCHEMA = "redred.cluster2_cav_bridge.world_grid_row/v1"
SIDECAR_ROW_SCHEMA = "redred.cluster2_cav_bridge.native_latency_row/v1"
MAX_CAPTURE_BYTES = 128 * 1024 * 1024
MAX_NATIVE_CYCLE = (1 << 63) - 1
MAX_SERIALIZED_NS = (1 << 64) - 1
PINNED_NATIVE_RECEIPT_PATH = (
    "benchmarks/redred_cluster2_cav_bridge/server_native_observation_receipt.json"
)
PINNED_NATIVE_RECEIPT_SHA256 = (
    "b619b50713a56f68043ad661e4a97a00d5f380b4aca40c37cb530216e3b36776"
)

OFFICIAL_UZH_AUTHORITIES = {
    "events": (
        "events.txt",
        "d0b66503613354d1d274c56c979dfd89ba80b256c31eaba459a52adb7d03ffda",
        509_907_771,
    ),
    "groundtruth": (
        "groundtruth.txt",
        "bb62c320a51c1be412e17065eb86cfffa9041841290d439c23e447f1991aabdb",
        1_379_205,
    ),
    "calibration": (
        "calib.txt",
        "ab797c55a990c03656fbddac2473d3eace2a22f87fea4ca3b0497862b50545cd",
        128,
    ),
}
CYCLEMASK_PATH = "common_traces_uzh/uzh_shapes_rotation_patch.cyclemask.txt"
CYCLEMASK_RAW_AUTHORITIES = {
    "LF": "850049ea794fa80295ca9c0023d5549f2b7a8557776f37355b277aaccfde25ea",
    "CRLF": "a50866f95430e3fe8d8af775c2e9692353e1e6bc9a1ecfedfed620143be48313",
}
CYCLEMASK_SEMANTIC_LF_SHA256 = (
    "850049ea794fa80295ca9c0023d5549f2b7a8557776f37355b277aaccfde25ea"
)

ARTIFACT_ROLES = (
    "bridge_manifest",
    "source_events",
    "transport_outcomes",
    "source_registry",
    "pose_stream",
    "source_crosswalk",
    "native_observation_receipt",
    "ganghee_native_authority",
    "cav_adapter",
    "transport_time",
    "world_grid",
    "functional_evaluator",
    "axis_audit",
    "functional_receipt",
    "functional_receipt_schema",
)

_SHA256 = re.compile(r"[0-9a-f]{64}\Z")
_GIT_SHA = re.compile(r"[0-9a-f]{40}\Z")
_TOP_FIELDS = frozenset((
    "schema", "status", "input_authority", "common_population",
    "path_order", "paths", "cross_path_invariants",
    "native_latency_sidecar", "artifact_verification", "claim_scope",
    "result_seal",
))
_BODY_FIELDS = _TOP_FIELDS - {"result_seal"}
_INPUT_FIELDS = frozenset((
    "official_uzh", "cyclemask", "artifacts", "bridge_commit", "runtime",
))
_SOURCE_FILE_FIELDS = frozenset(("path", "sha256", "size_bytes"))
_CYCLEMASK_FIELDS = frozenset((
    "path", "raw_sha256", "canonical_semantic_lf_sha256", "line_endings",
))
_ARTIFACT_FIELDS = frozenset(("path", "sha256"))
_RUNTIME_FIELDS = frozenset((
    "python_implementation", "python_version", "executable",
))
_COMMON_FIELDS = frozenset((
    "source_events", "delivered_events", "overrun_events",
    "canonical_order", "ordered_event_ids_sha256", "sorted_event_ids_sha256",
    "projected_neutral_population_sha256", "exact_once",
))
_PATH_FIELDS = frozenset((
    "bridge_view", "population_count", "ordered_event_ids_sha256",
    "projected_neutral_population_sha256", "matched_evaluation", "cav",
    "world_grid",
))
_MATCHED_FIELDS = frozenset((
    "matched_event_count", "ordered_matched_event_ids_sha256",
    "functional_projection_sha256", "metrics_sha256", "axis_groups_sha256",
    "result_artifact",
))
_CAV_FIELDS = frozenset((
    "ray_rows_sha256", "decision_rows_sha256", "mode_counts",
    "coordinate_frame_counts",
))
_MODE_FIELDS = frozenset((
    "causal_cav", "zoh_fallback", "sensor_fixed_bypass",
))
_FRAME_FIELDS = frozenset(("WORLD", "SENSOR_FIXED"))
_GRID_FIELDS = frozenset((
    "artifact", "width", "height", "cell_count", "coordinate_convention",
    "input_coordinate_frame", "excluded_coordinate_frame",
    "excluded_sensor_fixed_count", "row_order", "row_count",
    "ordered_event_ids_sha256", "coordinate_rows_sha256", "unique_cell_count",
    "collision_excess_events", "x_range_inclusive", "y_range_inclusive",
    "index_range_inclusive",
))
_CROSS_FIELDS = frozenset((
    "population_count_equal", "ordered_event_ids_equal",
    "projected_neutral_population_digest_equal", "matched_population_equal",
    "cav_ray_digest_equal", "cav_mode_counts_equal",
    "coordinate_frame_counts_equal", "functional_projection_digest_equal",
    "functional_metrics_digest_equal", "axis_groups_digest_equal",
    "world_grid_digest_equal", "retirement_latency_enters_cav_geometry",
))
_SIDECAR_FIELDS = frozenset((
    "schema", "artifact", "format", "row_count", "rows_sha256", "order",
    "retire_order_event_ids_sha256", "sorted_event_ids_sha256",
    "clock_period_ps", "semantics", "latency_cycles", "latency_ns",
))
_DISTRIBUTION_FIELDS = frozenset((
    "count", "mean", "p50", "p95", "p99", "max",
))
_CLAIM_FIELDS = frozenset((
    "actual_rtl_transport", "observational_latency_sidecar",
    "software_cav_functional", "three_view_geometry",
    "latency_affected_cav_quality", "rtl_cav_functional", "rtl_ppa",
    "wire_complete_aer_payload", "world_grid",
))
_SEAL_FIELDS = frozenset(("algorithm", "sha256"))
_ARTIFACT_VERIFICATION_FIELDS = frozenset((
    "status", "artifact_root_mode", "verified_file_count",
    "bridge_commit_source", "source_population_recomputed",
    "transport_population_recomputed", "path_results_recomputed",
    "native_latency_recomputed", "world_grid_recomputed",
))
_PATH_RESULT_ARTIFACT_FIELDS = frozenset((
    "schema", "path_id", "population_count", "ordered_event_ids_sha256",
    "projected_neutral_population_sha256", "matched_evaluation", "cav",
    "world_grid_coordinate_rows_sha256",
))
_PATH_RESULT_MATCHED_FIELDS = _MATCHED_FIELDS - {"result_artifact"}
_GRID_ROW_FIELDS = frozenset(("schema", "event_id", "x", "y", "index"))
_SIDECAR_ROW_FIELDS = frozenset((
    "schema", "event_id", "source_ordinal", "retire_ordinal",
    "occurrence_cycle", "retire_cycle", "latency_cycles",
    "event_timestamp_ns", "latency_ns", "latency_injected_timestamp_ns",
    "semantics_label", "retire_native_lane", "retire_row", "retire_col",
))


class FunctionalReceiptError(ValueError):
    """A functional receipt is ambiguous, inconsistent, or unsealed."""


def _fail(message: str) -> None:
    raise FunctionalReceiptError(message)


def _mapping(value: object, fields: frozenset, where: str) -> Mapping[str, object]:
    if (
        type(value) is not dict
        or any(type(key) is not str for key in value)
        or frozenset(value) != fields
    ):
        _fail("%s field schema differs" % where)
    return value  # type: ignore[return-value]


def _nonnegative_int(value: object, where: str) -> int:
    if type(value) is not int or value < 0:
        _fail("%s must be a non-negative integer" % where)
    return value  # type: ignore[return-value]


def _sha256(value: object, where: str) -> str:
    if type(value) is not str or _SHA256.fullmatch(value) is None:
        _fail("%s must be a full lowercase SHA-256" % where)
    return value  # type: ignore[return-value]


def _relative_path(value: object, where: str) -> str:
    if type(value) is not str or not value or "\\" in value or "\x00" in value:
        _fail("%s must be a normalized relative POSIX path" % where)
    path = PurePosixPath(value)
    if path.is_absolute() or value != path.as_posix() or any(
        part in ("", ".", "..") for part in path.parts
    ):
        _fail("%s must be a normalized relative POSIX path" % where)
    return value  # type: ignore[return-value]


def _artifact(value: object, where: str) -> Mapping[str, object]:
    row = _mapping(value, _ARTIFACT_FIELDS, where)
    _relative_path(row["path"], "%s path" % where)
    _sha256(row["sha256"], "%s SHA-256" % where)
    return row


def _canonical_sha256(value: object) -> str:
    try:
        return hashlib.sha256(canonical_json_bytes(value)).hexdigest()
    except (TypeError, ValueError, OverflowError) as error:
        raise FunctionalReceiptError("value cannot be canonically hashed") from error


def _constant(value: object, expected: object, where: str) -> None:
    if type(value) is not type(expected) or value != expected:
        _fail("%s differs" % where)


def _range(
    value: object, maximum: int, where: str
) -> Tuple[int, int]:
    if type(value) is not list or len(value) != 2:
        _fail("%s must be a two-integer array" % where)
    lower = _nonnegative_int(value[0], "%s lower" % where)
    upper = _nonnegative_int(value[1], "%s upper" % where)
    if lower > upper or upper > maximum:
        _fail("%s lies outside its grid domain" % where)
    return lower, upper


def _validate_input_authority(value: object) -> Mapping[str, object]:
    authority = _mapping(value, _INPUT_FIELDS, "input authority")
    official = _mapping(
        authority["official_uzh"], frozenset(OFFICIAL_UZH_AUTHORITIES),
        "official UZH authority",
    )
    for role, expected in OFFICIAL_UZH_AUTHORITIES.items():
        row = _mapping(official[role], _SOURCE_FILE_FIELDS, "%s authority" % role)
        _relative_path(row["path"], "%s path" % role)
        _sha256(row["sha256"], "%s SHA-256" % role)
        _nonnegative_int(row["size_bytes"], "%s size" % role)
        if (row["path"], row["sha256"], row["size_bytes"]) != expected:
            _fail("official UZH %s authority differs" % role)

    cyclemask = _mapping(authority["cyclemask"], _CYCLEMASK_FIELDS, "cyclemask")
    _relative_path(cyclemask["path"], "cyclemask path")
    _constant(cyclemask["path"], CYCLEMASK_PATH, "cyclemask path")
    encoding = cyclemask["line_endings"]
    if type(encoding) is not str or encoding not in CYCLEMASK_RAW_AUTHORITIES:
        _fail("cyclemask line endings differ")
    _sha256(cyclemask["raw_sha256"], "cyclemask raw SHA-256")
    _constant(
        cyclemask["raw_sha256"], CYCLEMASK_RAW_AUTHORITIES[encoding],
        "cyclemask raw authority for its encoding",
    )
    _sha256(
        cyclemask["canonical_semantic_lf_sha256"],
        "cyclemask semantic SHA-256",
    )
    _constant(
        cyclemask["canonical_semantic_lf_sha256"],
        CYCLEMASK_SEMANTIC_LF_SHA256,
        "cyclemask semantic authority",
    )

    artifacts = _mapping(
        authority["artifacts"], frozenset(ARTIFACT_ROLES), "artifact authorities"
    )
    paths = []
    for role in ARTIFACT_ROLES:
        row = _artifact(artifacts[role], "%s artifact" % role)
        paths.append(row["path"])
    if len(set(paths)) != len(paths):
        _fail("artifact authority paths must be unique")
    native_receipt = artifacts["native_observation_receipt"]
    if (
        native_receipt["path"] != PINNED_NATIVE_RECEIPT_PATH
        or native_receipt["sha256"] != PINNED_NATIVE_RECEIPT_SHA256
    ):
        _fail("native observation receipt is not the pinned actual-RTL authority")

    commit = authority["bridge_commit"]
    if type(commit) is not str or _GIT_SHA.fullmatch(commit) is None:
        _fail("bridge_commit must be a full lowercase Git SHA-1")
    runtime = _mapping(authority["runtime"], _RUNTIME_FIELDS, "runtime authority")
    _constant(runtime["python_implementation"], "CPython", "runtime implementation")
    if type(runtime["python_version"]) is not str or not re.fullmatch(
        r"3\.(8|9|1[0-9])\.[0-9]+", runtime["python_version"]
    ):
        _fail("runtime version must identify supported Python 3")
    _artifact(runtime["executable"], "runtime executable")
    return authority


def _validate_common_population(value: object) -> Mapping[str, object]:
    common = _mapping(value, _COMMON_FIELDS, "common population")
    for field in ("source_events", "delivered_events"):
        if _nonnegative_int(common[field], "common %s" % field) != POPULATION_COUNT:
            _fail("common %s must equal %d" % (field, POPULATION_COUNT))
    if _nonnegative_int(common["overrun_events"], "common overrun_events") != 0:
        _fail("functional population requires zero overrun events")
    _constant(common["canonical_order"], "source_ordinal", "common population order")
    for field in (
        "ordered_event_ids_sha256", "sorted_event_ids_sha256",
        "projected_neutral_population_sha256",
    ):
        _sha256(common[field], "common %s" % field)
    if common["exact_once"] is not True:
        _fail("common population must be exact-once")
    return common


def _validate_distribution(value: object, where: str) -> Mapping[str, object]:
    row = _mapping(value, _DISTRIBUTION_FIELDS, where)
    if _nonnegative_int(row["count"], "%s count" % where) != POPULATION_COUNT:
        _fail("%s count must equal the common population" % where)
    ranks = tuple(
        _nonnegative_int(row[field], "%s %s" % (where, field))
        for field in ("p50", "p95", "p99", "max")
    )
    if ranks != tuple(sorted(ranks)):
        _fail("%s percentiles must be monotonic" % where)
    mean = row["mean"]
    if type(mean) not in (int, float):
        _fail("%s mean must be a finite number" % where)
    try:
        converted = float(mean)
    except (OverflowError, ValueError) as error:
        raise FunctionalReceiptError("%s mean must be finite" % where) from error
    if not math.isfinite(converted) or converted < 0.0 or converted > ranks[-1]:
        _fail("%s mean lies outside its distribution" % where)
    return row


def _validate_grid(
    value: object, where: str, world_count: int, sensor_fixed_count: int
) -> Mapping[str, object]:
    grid = _mapping(value, _GRID_FIELDS, where)
    _artifact(grid["artifact"], "%s artifact" % where)
    expected_scalars = {
        "width": GRID_WIDTH,
        "height": GRID_HEIGHT,
        "cell_count": GRID_CELL_COUNT,
        "coordinate_convention": COORDINATE_CONVENTION,
        "input_coordinate_frame": "WORLD",
        "excluded_coordinate_frame": "SENSOR_FIXED",
        "excluded_sensor_fixed_count": sensor_fixed_count,
        "row_order": "source_ordinal",
        "row_count": world_count,
    }
    for field, expected in expected_scalars.items():
        if grid[field] != expected or type(grid[field]) is not type(expected):
            _fail("%s %s differs" % (where, field))
    _sha256(grid["ordered_event_ids_sha256"], "%s ordered event IDs" % where)
    coordinate_digest = _sha256(
        grid["coordinate_rows_sha256"], "%s coordinate digest" % where
    )
    if coordinate_digest != grid["artifact"]["sha256"]:  # type: ignore[index]
        _fail("%s coordinate digest differs from artifact bytes" % where)
    unique = _nonnegative_int(grid["unique_cell_count"], "%s unique cells" % where)
    if not 1 <= unique <= world_count:
        _fail("%s unique cells lie outside the population" % where)
    collisions = _nonnegative_int(
        grid["collision_excess_events"], "%s collision excess" % where
    )
    if collisions != world_count - unique:
        _fail("%s collision accounting differs" % where)
    _range(grid["x_range_inclusive"], GRID_WIDTH - 1, "%s x range" % where)
    _range(grid["y_range_inclusive"], GRID_HEIGHT - 1, "%s y range" % where)
    _range(
        grid["index_range_inclusive"], GRID_CELL_COUNT - 1,
        "%s index range" % where,
    )
    return grid


def _validate_path(
    path_id: str, value: object, common: Mapping[str, object]
) -> Mapping[str, object]:
    row = _mapping(value, _PATH_FIELDS, "%s path" % path_id)
    _constant(row["bridge_view"], PATH_TO_VIEW[path_id], "%s bridge view" % path_id)
    if _nonnegative_int(row["population_count"], "%s population" % path_id) != POPULATION_COUNT:
        _fail("%s population must equal %d" % (path_id, POPULATION_COUNT))
    _sha256(row["ordered_event_ids_sha256"], "%s ordered population" % path_id)
    if row["ordered_event_ids_sha256"] != common["ordered_event_ids_sha256"]:
        _fail("%s ordered population digest differs from common" % path_id)
    _sha256(
        row["projected_neutral_population_sha256"],
        "%s neutral population" % path_id,
    )
    if (
        row["projected_neutral_population_sha256"]
        != common["projected_neutral_population_sha256"]
    ):
        _fail("%s neutral population digest differs from common" % path_id)

    matched = _mapping(row["matched_evaluation"], _MATCHED_FIELDS, "%s matched" % path_id)
    matched_count = _nonnegative_int(
        matched["matched_event_count"], "%s matched event count" % path_id
    )
    if not 1 <= matched_count <= POPULATION_COUNT:
        _fail("%s matched event count lies outside the population" % path_id)
    for field in (
        "ordered_matched_event_ids_sha256", "functional_projection_sha256",
        "metrics_sha256", "axis_groups_sha256",
    ):
        _sha256(matched[field], "%s %s" % (path_id, field))
    _artifact(matched["result_artifact"], "%s result" % path_id)

    cav = _mapping(row["cav"], _CAV_FIELDS, "%s CAV" % path_id)
    _sha256(cav["ray_rows_sha256"], "%s ray rows" % path_id)
    _sha256(cav["decision_rows_sha256"], "%s decisions" % path_id)
    modes = _mapping(cav["mode_counts"], _MODE_FIELDS, "%s CAV modes" % path_id)
    mode_values = {
        field: _nonnegative_int(modes[field], "%s %s" % (path_id, field))
        for field in _MODE_FIELDS
    }
    if sum(mode_values.values()) != POPULATION_COUNT:
        _fail("%s CAV mode counts do not conserve the population" % path_id)
    frames = _mapping(
        cav["coordinate_frame_counts"], _FRAME_FIELDS, "%s frames" % path_id
    )
    world = _nonnegative_int(frames["WORLD"], "%s WORLD count" % path_id)
    fixed = _nonnegative_int(
        frames["SENSOR_FIXED"], "%s SENSOR_FIXED count" % path_id
    )
    if world + fixed != POPULATION_COUNT:
        _fail("%s frame counts do not conserve the population" % path_id)
    if world != mode_values["causal_cav"] + mode_values["zoh_fallback"]:
        _fail("%s WORLD count differs from corrected CAV modes" % path_id)
    if fixed != mode_values["sensor_fixed_bypass"]:
        _fail("%s bypass count differs from SENSOR_FIXED" % path_id)
    _validate_grid(
        row["world_grid"], "%s world grid" % path_id, world, fixed
    )
    return row


def _validate_cross_path(
    value: object, paths: Mapping[str, Mapping[str, object]]
) -> None:
    flags = _mapping(value, _CROSS_FIELDS, "cross-path invariants")
    for field in _CROSS_FIELDS - {"retirement_latency_enters_cav_geometry"}:
        if flags[field] is not True:
            _fail("cross-path invariant %s must be true" % field)
    if flags["retirement_latency_enters_cav_geometry"] is not False:
        _fail("retirement latency must remain outside CAV geometry")

    rows = tuple(paths[path_id] for path_id in PATH_ORDER)
    equal_fields = (
        "population_count", "ordered_event_ids_sha256",
        "projected_neutral_population_sha256",
    )
    for field in equal_fields:
        if len({row[field] for row in rows}) != 1:
            _fail("cross-path %s differs" % field)
    matched_fields = (
        "matched_event_count", "ordered_matched_event_ids_sha256",
        "functional_projection_sha256", "metrics_sha256", "axis_groups_sha256",
    )
    for field in matched_fields:
        if len({row["matched_evaluation"][field] for row in rows}) != 1:  # type: ignore[index]
            _fail("cross-path matched %s differs" % field)
    cav_fields = ("ray_rows_sha256", "decision_rows_sha256")
    for field in cav_fields:
        if len({row["cav"][field] for row in rows}) != 1:  # type: ignore[index]
            _fail("cross-path CAV %s differs" % field)
    for field in ("mode_counts", "coordinate_frame_counts"):
        canonical = {_canonical_sha256(row["cav"][field]) for row in rows}  # type: ignore[index]
        if len(canonical) != 1:
            _fail("cross-path CAV %s differs" % field)
    grid_fields = _GRID_FIELDS - {"artifact"}
    for field in grid_fields:
        values = {
            _canonical_sha256(row["world_grid"][field])  # type: ignore[index]
            for row in rows
        }
        if len(values) != 1:
            _fail("cross-path world-grid %s differs" % field)


def _validate_sidecar(
    value: object, common: Mapping[str, object]
) -> Mapping[str, object]:
    sidecar = _mapping(value, _SIDECAR_FIELDS, "native latency sidecar")
    _constant(sidecar["schema"], SIDECAR_SCHEMA, "native latency sidecar schema")
    _artifact(sidecar["artifact"], "native latency sidecar artifact")
    _constant(sidecar["format"], "canonical-jsonl/v1", "native latency sidecar format")
    if _nonnegative_int(sidecar["row_count"], "sidecar row count") != POPULATION_COUNT:
        _fail("native latency sidecar population differs")
    _sha256(sidecar["rows_sha256"], "native latency sidecar rows")
    _constant(sidecar["order"], SIDECAR_ORDER, "native latency sidecar order")
    _sha256(sidecar["retire_order_event_ids_sha256"], "retire-order event IDs")
    _sha256(sidecar["sorted_event_ids_sha256"], "native latency sorted event IDs")
    if sidecar["sorted_event_ids_sha256"] != common["sorted_event_ids_sha256"]:
        _fail("native latency event set differs from the common population")
    if type(sidecar["clock_period_ps"]) is not int or sidecar["clock_period_ps"] != NATIVE_CLOCK_PERIOD_PS:
        _fail("native latency clock period differs")
    _constant(sidecar["semantics"], SIDECAR_SEMANTICS, "native latency semantics")
    cycles = _validate_distribution(sidecar["latency_cycles"], "latency cycles")
    nanoseconds = _validate_distribution(sidecar["latency_ns"], "latency ns")
    clock_ns = NATIVE_CLOCK_PERIOD_PS // 1000
    for field in ("p50", "p95", "p99", "max"):
        if nanoseconds[field] != cycles[field] * clock_ns:
            _fail("native latency %s conversion differs" % field)
    if float(nanoseconds["mean"]) != float(cycles["mean"]) * clock_ns:
        _fail("native latency mean conversion differs")
    return sidecar


def _validate_claims(value: object, status: str) -> Mapping[str, object]:
    claims = _mapping(value, _CLAIM_FIELDS, "claim scope")
    fixed = {
        "three_view_geometry": "IDENTICAL_OCCURRENCE_TIME_SOFTWARE_GEOMETRY",
        "latency_affected_cav_quality": "HOLD_NOT_EVALUATED",
        "rtl_cav_functional": "HOLD_NOT_EVALUATED",
        "rtl_ppa": "HOLD_NOT_EVALUATED",
        "wire_complete_aer_payload": "HOLD_NOT_EVALUATED",
        "world_grid": "VISUALIZATION_ONLY_NO_SCORE_EFFECT",
    }
    for field, expected in fixed.items():
        _constant(claims[field], expected, "claim %s" % field)
    expected_software = (
        "PASS_BOUND_SOFTWARE_ASSAY" if status == "COMPLETE" else "HOLD_NOT_EXECUTED"
    )
    _constant(
        claims["software_cav_functional"], expected_software,
        "software functional claim for receipt status",
    )
    expected_actual = (
        "PASS_BOUND_NATIVE_OBSERVATION"
        if status == "COMPLETE"
        else "HOLD_ARTIFACT_VERIFICATION_NOT_RUN"
    )
    expected_sidecar = (
        "PASS_OBSERVATIONAL_ONLY"
        if status == "COMPLETE"
        else "HOLD_ARTIFACT_VERIFICATION_NOT_RUN"
    )
    _constant(claims["actual_rtl_transport"], expected_actual, "actual RTL claim")
    _constant(
        claims["observational_latency_sidecar"], expected_sidecar,
        "observational sidecar claim",
    )
    return claims


def _verification_mapping(status: str, bridge_source: str, count: int) -> Dict[str, object]:
    verified = status == "VERIFIED"
    return {
        "status": status,
        "artifact_root_mode": (
            "CALLER_SUPPLIED_DIRECTORY" if verified else "NOT_RUN"
        ),
        "verified_file_count": count if verified else 0,
        "bridge_commit_source": bridge_source if verified else "NOT_RUN",
        "source_population_recomputed": verified,
        "transport_population_recomputed": verified,
        "path_results_recomputed": verified,
        "native_latency_recomputed": verified,
        "world_grid_recomputed": verified,
    }


def _validate_verification_declaration(value: object, status: str) -> Mapping[str, object]:
    row = _mapping(value, _ARTIFACT_VERIFICATION_FIELDS, "artifact verification")
    expected_status = "VERIFIED" if status == "COMPLETE" else "NOT_RUN"
    _constant(row["status"], expected_status, "artifact verification status")
    expected_mode = "CALLER_SUPPLIED_DIRECTORY" if status == "COMPLETE" else "NOT_RUN"
    _constant(row["artifact_root_mode"], expected_mode, "artifact root mode")
    count = _nonnegative_int(row["verified_file_count"], "verified file count")
    if status == "COMPLETE" and count == 0:
        _fail("COMPLETE requires verified artifact files")
    if status == "HOLD" and count != 0:
        _fail("HOLD cannot claim verified artifact files")
    source = row["bridge_commit_source"]
    allowed_sources = (
        ("CURRENT_REPOSITORY_HEAD", "CALLER_SUPPLIED_AUTHORITY")
        if status == "COMPLETE" else ("NOT_RUN",)
    )
    if type(source) is not str or source not in allowed_sources:
        _fail("bridge commit verification source differs")
    for field in (
        "source_population_recomputed", "transport_population_recomputed",
        "path_results_recomputed", "native_latency_recomputed",
        "world_grid_recomputed",
    ):
        expected = status == "COMPLETE"
        if row[field] is not expected:
            _fail("artifact verification %s differs" % field)
    return row


def _unique_object(pairs: Sequence[Tuple[str, object]]) -> Dict[str, object]:
    result = {}  # type: Dict[str, object]
    for key, value in pairs:
        if key in result:
            _fail("artifact JSON contains duplicate key %s" % key)
        result[key] = value
    return result


def _decode_json(payload: bytes, where: str, canonical: bool) -> Mapping[str, object]:
    try:
        value = json.loads(
            payload.decode("ascii"), object_pairs_hook=_unique_object,
            parse_constant=lambda token: (_ for _ in ()).throw(
                FunctionalReceiptError("%s contains %s" % (where, token))
            ),
        )
    except FunctionalReceiptError:
        raise
    except (UnicodeError, ValueError, TypeError) as error:
        raise FunctionalReceiptError("%s is not strict ASCII JSON" % where) from error
    if type(value) is not dict:
        _fail("%s must be a JSON object" % where)
    if canonical:
        try:
            encoded = canonical_json_bytes(value)
        except (TypeError, ValueError, OverflowError) as error:
            raise FunctionalReceiptError(
                "%s is outside canonical JSON bounds" % where
            ) from error
        if encoded != payload:
            _fail("%s is not canonical JSON" % where)
    return value


def _decode_jsonl(payload: bytes, where: str) -> Tuple[Mapping[str, object], ...]:
    if not payload or not payload.endswith(b"\n") or b"\r" in payload:
        _fail("%s must be non-empty canonical LF JSONL" % where)
    rows = []  # type: List[Mapping[str, object]]
    for index, line in enumerate(payload.splitlines(keepends=True)):
        if line == b"\n":
            _fail("%s contains a blank row" % where)
        rows.append(_decode_json(line, "%s row %d" % (where, index), True))
    return tuple(rows)


def _stable_authority_bytes(
    root: Path, relative: str, expected_sha256: str, capture: bool
) -> Optional[bytes]:
    _relative_path(relative, "artifact path")
    _sha256(expected_sha256, "artifact SHA-256")
    current = root
    for part in PurePosixPath(relative).parts:
        current = current / part
        try:
            info = current.lstat()
        except OSError as error:
            raise FunctionalReceiptError("artifact is unavailable: %s" % relative) from error
        if stat.S_ISLNK(info.st_mode):
            _fail("artifact path contains a symlink: %s" % relative)
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(str(current), flags)
    except OSError as error:
        raise FunctionalReceiptError("cannot open artifact: %s" % relative) from error
    chunks = []  # type: List[bytes]
    digest = hashlib.sha256()
    total = 0
    try:
        before = os.fstat(descriptor)
        if not stat.S_ISREG(before.st_mode):
            _fail("artifact must be a regular file: %s" % relative)
        while True:
            chunk = os.read(descriptor, 1024 * 1024)
            if not chunk:
                break
            total += len(chunk)
            digest.update(chunk)
            if capture:
                if total > MAX_CAPTURE_BYTES:
                    _fail("captured artifact exceeds byte limit: %s" % relative)
                chunks.append(chunk)
        after = os.fstat(descriptor)
    finally:
        os.close(descriptor)
    identity_before = (
        before.st_dev, before.st_ino, before.st_mode, before.st_size,
        before.st_mtime_ns, before.st_ctime_ns,
    )
    identity_after = (
        after.st_dev, after.st_ino, after.st_mode, after.st_size,
        after.st_mtime_ns, after.st_ctime_ns,
    )
    if identity_before != identity_after or total != before.st_size:
        _fail("artifact changed while being verified: %s" % relative)
    if not hmac.compare_digest(digest.hexdigest(), expected_sha256):
        _fail("artifact SHA-256 differs: %s" % relative)
    return b"".join(chunks) if capture else None


def _add_binding(
    bindings: Dict[str, str], artifact: Mapping[str, object], where: str
) -> None:
    row = _artifact(artifact, where)
    path = row["path"]  # type: ignore[assignment]
    digest = row["sha256"]  # type: ignore[assignment]
    prior = bindings.get(path)
    if prior is not None and prior != digest:
        _fail("one artifact path has conflicting authorities: %s" % path)
    bindings[path] = digest


def _source_population(
    payload: bytes, common: Mapping[str, object]
) -> Tuple[Tuple[int, ...], Mapping[int, int]]:
    rows = _decode_jsonl(payload, "source events")
    if len(rows) != POPULATION_COUNT:
        _fail("source event artifact does not contain 8503 rows")
    identifiers = []
    ordinals = {}  # type: Dict[int, int]
    projected = []
    for expected_ordinal, raw in enumerate(rows):
        try:
            row = validate_source_event(raw)
        except Exception as error:
            raise FunctionalReceiptError("source event validation failed") from error
        if row["ordinal"] != expected_ordinal:
            _fail("source event ordinals are not contiguous")
        event_id = row["event_id"]
        if type(event_id) is not int or event_id in ordinals:
            _fail("source event IDs are invalid or duplicated")
        identifiers.append(event_id)
        ordinals[event_id] = expected_ordinal
        projected.append({
            "source_ordinal": row["ordinal"],
            "source_index": row["source_index"],
            "window_id": row["window_id"],
            "neutral_input": {
                "event_id": row["event_id"],
                "timestamp_ns": row["timestamp_ns"],
                "polarity": row["polarity"],
                "is_query": row["is_query"],
                "sensor_ray": row["sensor_ray"],
                "causal_pose_source_index": row["causal_pose_source_index"],
                "event_content_sha256": row["event_content_sha256"],
                "transform_guard_valid": row["transform_guard_valid"],
            },
        })
    ordered = tuple(identifiers)
    if _canonical_sha256(list(ordered)) != common["ordered_event_ids_sha256"]:
        _fail("source event ordered-ID digest differs")
    if _canonical_sha256(sorted(ordered)) != common["sorted_event_ids_sha256"]:
        _fail("source event sorted-ID digest differs")
    if _canonical_sha256(projected) != common["projected_neutral_population_sha256"]:
        _fail("source event projected-neutral digest differs")
    return ordered, ordinals


def _transport_population(payload: bytes, source_ids: Tuple[int, ...]) -> None:
    rows = _decode_jsonl(payload, "transport outcomes")
    identifiers = []
    for raw in rows:
        try:
            row = validate_transport_outcome(raw)
        except Exception as error:
            raise FunctionalReceiptError("transport outcome validation failed") from error
        if row["outcome"] != "DELIVERED":
            _fail("functional transport population contains an overrun")
        identifiers.append(row["event_id"])
    if len(identifiers) != POPULATION_COUNT or set(identifiers) != set(source_ids):
        _fail("transport outcome population differs from source events")
    if len(set(identifiers)) != POPULATION_COUNT:
        _fail("transport outcome event IDs are duplicated")


def _nearest_rank(values: Sequence[int], fraction: float) -> int:
    ordered = sorted(values)
    return ordered[int(math.ceil(fraction * len(ordered))) - 1]


def _distribution(values: Sequence[int]) -> Dict[str, object]:
    if len(values) != POPULATION_COUNT:
        _fail("latency distribution population differs")
    return {
        "count": len(values),
        "mean": math.fsum(float(value) for value in values) / len(values),
        "p50": _nearest_rank(values, 0.50),
        "p95": _nearest_rank(values, 0.95),
        "p99": _nearest_rank(values, 0.99),
        "max": max(values),
    }


def _verify_latency_rows(
    payload: bytes, sidecar: Mapping[str, object],
    source_ordinals_by_id: Mapping[int, int],
) -> None:
    if hashlib.sha256(payload).hexdigest() != sidecar["rows_sha256"]:
        _fail("latency rows digest differs from artifact bytes")
    rows = _decode_jsonl(payload, "native latency sidecar")
    if len(rows) != POPULATION_COUNT:
        _fail("native latency sidecar does not contain 8503 rows")
    ids = []
    source_ordinals = []
    cycles = []
    nanoseconds = []
    prior_order = None
    native_slots = set()
    for index, raw in enumerate(rows):
        row = _mapping(raw, _SIDECAR_ROW_FIELDS, "native latency row")
        _constant(row["schema"], SIDECAR_ROW_SCHEMA, "native latency row schema")
        integers = {}
        for field in _SIDECAR_ROW_FIELDS - {"schema", "semantics_label"}:
            integers[field] = _nonnegative_int(row[field], "latency row %s" % field)
        for field in ("occurrence_cycle", "retire_cycle", "latency_cycles"):
            if integers[field] > MAX_NATIVE_CYCLE:
                _fail("native latency %s exceeds native range" % field)
        for field in (
            "event_timestamp_ns", "latency_ns", "latency_injected_timestamp_ns",
        ):
            if integers[field] > MAX_SERIALIZED_NS:
                _fail("native latency %s exceeds serialized range" % field)
        if integers["retire_ordinal"] != index:
            _fail("native latency retire ordinals are not contiguous")
        if integers["retire_cycle"] < integers["occurrence_cycle"]:
            _fail("native latency retirement precedes occurrence")
        expected_cycles = integers["retire_cycle"] - integers["occurrence_cycle"]
        if integers["latency_cycles"] != expected_cycles:
            _fail("native latency cycle derivation differs")
        if integers["latency_ns"] != expected_cycles * 2:
            _fail("native latency nanosecond derivation differs")
        if (
            integers["latency_injected_timestamp_ns"]
            != integers["event_timestamp_ns"] + integers["latency_ns"]
        ):
            _fail("native latency injected timestamp differs")
        _constant(row["semantics_label"], SIDECAR_SEMANTICS, "latency row semantics")
        if integers["retire_native_lane"] > 1:
            _fail("native latency lane lies outside [0,1]")
        if integers["retire_row"] > 3 or integers["retire_col"] > 3:
            _fail("native latency coordinate lies outside [0,3]")
        if (
            integers["event_id"] not in source_ordinals_by_id
            or source_ordinals_by_id[integers["event_id"]]
            != integers["source_ordinal"]
        ):
            _fail("native latency event/source ordinal binding differs")
        native_slot = (
            integers["retire_cycle"], integers["retire_native_lane"],
            integers["retire_col"],
        )
        if native_slot in native_slots:
            _fail("native latency rows duplicate a native retirement slot")
        native_slots.add(native_slot)
        current_order = (
            integers["retire_cycle"], integers["retire_native_lane"],
            integers["retire_col"], integers["event_id"],
        )
        if prior_order is not None and current_order <= prior_order:
            _fail("native latency rows are not in canonical retirement order")
        prior_order = current_order
        ids.append(integers["event_id"])
        source_ordinals.append(integers["source_ordinal"])
        cycles.append(integers["latency_cycles"])
        nanoseconds.append(integers["latency_ns"])
    if (
        len(set(ids)) != POPULATION_COUNT
        or set(ids) != set(source_ordinals_by_id)
    ):
        _fail("native latency event population differs")
    if set(source_ordinals) != set(range(POPULATION_COUNT)):
        _fail("native latency source ordinals differ")
    if _canonical_sha256(ids) != sidecar["retire_order_event_ids_sha256"]:
        _fail("native latency retire-order ID digest differs")
    if _canonical_sha256(sorted(ids)) != sidecar["sorted_event_ids_sha256"]:
        _fail("native latency sorted-ID digest differs")
    if _distribution(cycles) != sidecar["latency_cycles"]:
        _fail("native latency cycle distribution differs")
    if _distribution(nanoseconds) != sidecar["latency_ns"]:
        _fail("native latency ns distribution differs")


def _verify_grid_rows(
    payload: bytes, grid: Mapping[str, object], source_ordinals: Mapping[int, int],
    expected_world_count: int,
) -> None:
    digest = hashlib.sha256(payload).hexdigest()
    if digest != grid["coordinate_rows_sha256"]:
        _fail("world-grid rows digest differs from artifact bytes")
    rows = _decode_jsonl(payload, "world-grid rows")
    if len(rows) != expected_world_count:
        _fail("world-grid row count differs from WORLD count")
    ids = []
    indices = []
    xs = []
    ys = []
    prior_ordinal = -1
    for raw in rows:
        row = _mapping(raw, _GRID_ROW_FIELDS, "world-grid row")
        _constant(row["schema"], GRID_ROW_SCHEMA, "world-grid row schema")
        event_id = _nonnegative_int(row["event_id"], "world-grid event ID")
        if event_id not in source_ordinals:
            _fail("world-grid event is outside the common population")
        ordinal = source_ordinals[event_id]
        if ordinal <= prior_ordinal:
            _fail("world-grid rows are not in source-ordinal order")
        prior_ordinal = ordinal
        x = _nonnegative_int(row["x"], "world-grid x")
        y = _nonnegative_int(row["y"], "world-grid y")
        index = _nonnegative_int(row["index"], "world-grid index")
        if x >= GRID_WIDTH or y >= GRID_HEIGHT or index != y * GRID_WIDTH + x:
            _fail("world-grid coordinate/index differs")
        ids.append(event_id)
        xs.append(x)
        ys.append(y)
        indices.append(index)
    if len(set(ids)) != len(ids):
        _fail("world-grid event IDs are duplicated")
    expected = {
        "row_count": len(rows),
        "ordered_event_ids_sha256": _canonical_sha256(ids),
        "unique_cell_count": len(set(indices)),
        "collision_excess_events": len(rows) - len(set(indices)),
        "x_range_inclusive": [min(xs), max(xs)],
        "y_range_inclusive": [min(ys), max(ys)],
        "index_range_inclusive": [min(indices), max(indices)],
    }
    for field, value in expected.items():
        if grid[field] != value:
            _fail("world-grid recomputed %s differs" % field)


def _verify_path_result(
    payload: bytes, path_id: str, path: Mapping[str, object]
) -> None:
    result = _decode_json(payload, "%s functional result" % path_id, True)
    row = _mapping(result, _PATH_RESULT_ARTIFACT_FIELDS, "%s functional result" % path_id)
    expected = {
        "schema": PATH_RESULT_SCHEMA,
        "path_id": path_id,
        "population_count": path["population_count"],
        "ordered_event_ids_sha256": path["ordered_event_ids_sha256"],
        "projected_neutral_population_sha256": path[
            "projected_neutral_population_sha256"
        ],
        "matched_evaluation": {
            key: path["matched_evaluation"][key]  # type: ignore[index]
            for key in _PATH_RESULT_MATCHED_FIELDS
        },
        "cav": path["cav"],
        "world_grid_coordinate_rows_sha256": path["world_grid"][  # type: ignore[index]
            "coordinate_rows_sha256"
        ],
    }
    if row != expected:
        _fail("%s functional result binding differs" % path_id)


def _bridge_commit_source(
    root: Path, expected: str, supplied: Optional[str]
) -> str:
    if supplied is not None:
        if type(supplied) is not str or _GIT_SHA.fullmatch(supplied) is None:
            _fail("caller bridge commit authority must be a full Git SHA-1")
        if supplied != expected:
            _fail("caller bridge commit authority differs from receipt")
        return "CALLER_SUPPLIED_AUTHORITY"
    try:
        completed = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "HEAD"],
            check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            encoding="ascii",
        )
    except (OSError, subprocess.SubprocessError, UnicodeError) as error:
        raise FunctionalReceiptError(
            "artifact root is not a Git repository; bridge authority required"
        ) from error
    observed = completed.stdout.strip()
    if observed != expected:
        _fail("receipt bridge_commit differs from artifact-root HEAD")
    return "CURRENT_REPOSITORY_HEAD"


def _verify_artifacts(
    body: Mapping[str, object], artifact_root: Path,
    bridge_commit_authority: Optional[str],
) -> Mapping[str, object]:
    supplied_root = Path(artifact_root)
    if supplied_root.is_symlink():
        _fail("artifact root must not be a symlink")
    try:
        root = supplied_root.resolve(strict=True)
    except OSError as error:
        raise FunctionalReceiptError("artifact root is unavailable") from error
    if not root.is_dir():
        _fail("artifact root must be a directory")
    authority = body["input_authority"]  # type: ignore[assignment]
    common = body["common_population"]  # type: ignore[assignment]
    paths = body["paths"]  # type: ignore[assignment]
    sidecar = body["native_latency_sidecar"]  # type: ignore[assignment]
    bindings = {}  # type: Dict[str, str]
    for role in OFFICIAL_UZH_AUTHORITIES:
        row = authority["official_uzh"][role]  # type: ignore[index]
        _add_binding(bindings, {
            "path": row["path"], "sha256": row["sha256"]
        }, "official %s" % role)
    cyclemask = authority["cyclemask"]  # type: ignore[index]
    _add_binding(bindings, {
        "path": cyclemask["path"], "sha256": cyclemask["raw_sha256"]
    }, "cyclemask")
    for role in ARTIFACT_ROLES:
        _add_binding(
            bindings, authority["artifacts"][role],  # type: ignore[index]
            "%s authority" % role,
        )
    _add_binding(bindings, authority["runtime"]["executable"], "runtime executable")  # type: ignore[index]
    for path_id in PATH_ORDER:
        path = paths[path_id]
        _add_binding(bindings, path["matched_evaluation"]["result_artifact"], "%s result" % path_id)
        _add_binding(bindings, path["world_grid"]["artifact"], "%s grid" % path_id)
    _add_binding(bindings, sidecar["artifact"], "native latency sidecar")

    capture_paths = {
        authority["artifacts"]["source_events"]["path"],  # type: ignore[index]
        authority["artifacts"]["transport_outcomes"]["path"],  # type: ignore[index]
        authority["artifacts"]["native_observation_receipt"]["path"],  # type: ignore[index]
        sidecar["artifact"]["path"],  # type: ignore[index]
    }
    for path_id in PATH_ORDER:
        capture_paths.add(paths[path_id]["matched_evaluation"]["result_artifact"]["path"])
        capture_paths.add(paths[path_id]["world_grid"]["artifact"]["path"])
    captured = {}  # type: Dict[str, bytes]
    for relative, digest in bindings.items():
        payload = _stable_authority_bytes(
            root, relative, digest, relative in capture_paths
        )
        if payload is not None:
            captured[relative] = payload

    source_path = authority["artifacts"]["source_events"]["path"]  # type: ignore[index]
    source_ids, source_ordinals = _source_population(captured[source_path], common)
    transport_path = authority["artifacts"]["transport_outcomes"]["path"]  # type: ignore[index]
    _transport_population(captured[transport_path], source_ids)
    native_path = authority["artifacts"]["native_observation_receipt"]["path"]  # type: ignore[index]
    native = _decode_json(captured[native_path], "pinned native receipt", False)
    try:
        native_transport_digest = native["artifact_digests"][  # type: ignore[index]
            "transport_outcomes_jsonl_sha256"
        ]
    except (KeyError, TypeError) as error:
        raise FunctionalReceiptError("pinned native receipt lacks transport digest") from error
    if native_transport_digest != authority["artifacts"]["transport_outcomes"]["sha256"]:  # type: ignore[index]
        _fail("transport outcomes authority differs from pinned native receipt")

    for path_id in PATH_ORDER:
        path = paths[path_id]
        result_path = path["matched_evaluation"]["result_artifact"]["path"]
        _verify_path_result(captured[result_path], path_id, path)
        grid_path = path["world_grid"]["artifact"]["path"]
        _verify_grid_rows(
            captured[grid_path], path["world_grid"], source_ordinals,
            path["cav"]["coordinate_frame_counts"]["WORLD"],
        )
    latency_path = sidecar["artifact"]["path"]
    _verify_latency_rows(captured[latency_path], sidecar, source_ordinals)
    bridge_source = _bridge_commit_source(
        root, authority["bridge_commit"], bridge_commit_authority
    )
    return _verification_mapping("VERIFIED", bridge_source, len(bindings))


def _validate_body(value: object) -> Mapping[str, object]:
    body = _mapping(value, _BODY_FIELDS, "functional receipt body")
    _constant(body["schema"], RECEIPT_SCHEMA, "functional receipt schema")
    status = body["status"]
    if type(status) is not str or status not in ("COMPLETE", "HOLD"):
        _fail("functional receipt status differs")
    _validate_input_authority(body["input_authority"])
    common = _validate_common_population(body["common_population"])
    if (
        type(body["path_order"]) is not list
        or any(type(item) is not str for item in body["path_order"])
        or body["path_order"] != list(PATH_ORDER)
    ):
        _fail("functional path order differs")
    raw_paths = _mapping(body["paths"], frozenset(PATH_ORDER), "functional paths")
    paths = {}  # type: Dict[str, Mapping[str, object]]
    for path_id in PATH_ORDER:
        paths[path_id] = _validate_path(path_id, raw_paths[path_id], common)
    _validate_cross_path(body["cross_path_invariants"], paths)
    _validate_sidecar(body["native_latency_sidecar"], common)
    _validate_verification_declaration(body["artifact_verification"], status)
    _validate_claims(body["claim_scope"], status)
    return body


def _sealed_snapshot(checked: Mapping[str, object]) -> Mapping[str, object]:
    if checked["status"] == "COMPLETE":
        _validate_verification_declaration(
            checked["artifact_verification"], "COMPLETE"
        )
    snapshot = json.loads(canonical_json_bytes(checked).decode("ascii"))
    digest = _canonical_sha256(snapshot)
    result = dict(snapshot)
    result["result_seal"] = {
        "algorithm": "SHA256_CANONICAL_JSON_EXCLUDING_RESULT_SEAL",
        "sha256": digest,
    }
    return result


def seal_functional_receipt(
    body: Mapping[str, object], *, artifact_root: Optional[Path] = None,
    bridge_commit_authority: Optional[str] = None,
) -> Mapping[str, object]:
    """Validate an unsealed body and return a canonical self-hash-bound receipt."""

    checked = _validate_body(body)
    if checked["status"] == "COMPLETE":
        if artifact_root is None:
            _fail("COMPLETE sealing requires artifact_root")
        observed = _verify_artifacts(
            checked, Path(artifact_root), bridge_commit_authority
        )
        if observed != checked["artifact_verification"]:
            _fail("declared artifact verification differs from executed verification")
    elif artifact_root is not None or bridge_commit_authority is not None:
        _fail("HOLD sealing cannot accept artifact verification authority")
    return _sealed_snapshot(checked)


def build_functional_receipt(
    *,
    status: str,
    input_authority: Mapping[str, object],
    common_population: Mapping[str, object],
    paths: Mapping[str, object],
    native_latency_sidecar: Mapping[str, object],
    claim_scope: Mapping[str, object],
    artifact_root: Optional[Path] = None,
    bridge_commit_authority: Optional[str] = None,
) -> Mapping[str, object]:
    """Build and seal one runner-supplied assay result without computing it."""

    if status == "COMPLETE":
        if artifact_root is None:
            _fail("COMPLETE builder requires artifact_root")
        # Construct the body first with a syntactically valid declaration;
        # executed evidence replaces it before sealing.
        verification = _verification_mapping(
            "VERIFIED",
            "CALLER_SUPPLIED_AUTHORITY"
            if bridge_commit_authority is not None else "CURRENT_REPOSITORY_HEAD",
            1,
        )
    elif status == "HOLD":
        if artifact_root is not None or bridge_commit_authority is not None:
            _fail("HOLD builder cannot accept artifact verification authority")
        verification = _verification_mapping("NOT_RUN", "NOT_RUN", 0)
    else:
        _fail("functional receipt status differs")
    body = {
        "schema": RECEIPT_SCHEMA,
        "status": status,
        "input_authority": input_authority,
        "common_population": common_population,
        "path_order": list(PATH_ORDER),
        "paths": paths,
        "cross_path_invariants": {
            "population_count_equal": True,
            "ordered_event_ids_equal": True,
            "projected_neutral_population_digest_equal": True,
            "matched_population_equal": True,
            "cav_ray_digest_equal": True,
            "cav_mode_counts_equal": True,
            "coordinate_frame_counts_equal": True,
            "functional_projection_digest_equal": True,
            "functional_metrics_digest_equal": True,
            "axis_groups_digest_equal": True,
            "world_grid_digest_equal": True,
            "retirement_latency_enters_cav_geometry": False,
        },
        "native_latency_sidecar": native_latency_sidecar,
        "artifact_verification": verification,
        "claim_scope": claim_scope,
    }
    _validate_body(body)
    if status == "COMPLETE":
        body["artifact_verification"] = _verify_artifacts(
            body, Path(artifact_root), bridge_commit_authority  # type: ignore[arg-type]
        )
    _validate_body(body)
    return _sealed_snapshot(body)


def validate_functional_receipt(
    value: object, *, artifact_root: Optional[Path] = None,
    bridge_commit_authority: Optional[str] = None,
) -> Mapping[str, object]:
    """Validate exact fields, semantic closure, and the canonical result seal."""

    receipt = _mapping(value, _TOP_FIELDS, "functional receipt")
    body = dict(receipt)
    seal = _mapping(body.pop("result_seal"), _SEAL_FIELDS, "result seal")
    _validate_body(body)
    if body["status"] == "COMPLETE":
        if artifact_root is None:
            _fail("COMPLETE validation requires artifact_root")
        observed = _verify_artifacts(
            body, Path(artifact_root), bridge_commit_authority
        )
        if observed != body["artifact_verification"]:
            _fail("sealed artifact verification differs from executed verification")
    elif artifact_root is not None or bridge_commit_authority is not None:
        _fail("HOLD validation cannot accept artifact verification authority")
    _constant(
        seal["algorithm"], "SHA256_CANONICAL_JSON_EXCLUDING_RESULT_SEAL",
        "result seal algorithm",
    )
    supplied = _sha256(seal["sha256"], "result seal SHA-256")
    expected = _canonical_sha256(body)
    if not hmac.compare_digest(supplied, expected):
        _fail("functional receipt result seal differs")
    return receipt


def canonical_functional_receipt_bytes(
    value: object, *, artifact_root: Optional[Path] = None,
    bridge_commit_authority: Optional[str] = None,
) -> bytes:
    """Return canonical ASCII JSON after complete semantic validation."""

    return canonical_json_bytes(validate_functional_receipt(
        value, artifact_root=artifact_root,
        bridge_commit_authority=bridge_commit_authority,
    ))


__all__ = (
    "ARTIFACT_ROLES",
    "CYCLEMASK_RAW_AUTHORITIES",
    "CYCLEMASK_SEMANTIC_LF_SHA256",
    "CYCLEMASK_PATH",
    "FunctionalReceiptError",
    "GRID_CELL_COUNT",
    "GRID_HEIGHT",
    "GRID_ROW_SCHEMA",
    "GRID_WIDTH",
    "NATIVE_CLOCK_PERIOD_PS",
    "OFFICIAL_UZH_AUTHORITIES",
    "PATH_ORDER",
    "PATH_RESULT_SCHEMA",
    "PATH_TO_VIEW",
    "PINNED_NATIVE_RECEIPT_PATH",
    "PINNED_NATIVE_RECEIPT_SHA256",
    "POPULATION_COUNT",
    "RECEIPT_SCHEMA",
    "SIDECAR_ORDER",
    "SIDECAR_ROW_SCHEMA",
    "SIDECAR_SCHEMA",
    "SIDECAR_SEMANTICS",
    "build_functional_receipt",
    "canonical_functional_receipt_bytes",
    "seal_functional_receipt",
    "validate_functional_receipt",
)
