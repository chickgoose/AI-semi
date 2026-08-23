"""Fail-closed seal for the scoped Cluster2/CAV functional assay.

This module binds authorities and already-computed functional artifacts.  It
does not execute CAV, an evaluator, RTL, or any quality computation.  The
three software views intentionally share one occurrence-time CAV geometry;
native retirement latency remains an observational sidecar only.
"""

from __future__ import annotations

import hashlib
import hmac
import math
from pathlib import PurePosixPath
import re
from typing import Dict, Mapping, Tuple

from .contract import canonical_json_bytes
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
    "native_latency_sidecar", "claim_scope", "result_seal",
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
    "python_implementation", "python_version", "executable_sha256",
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
    "width", "height", "cell_count", "coordinate_convention", "row_order",
    "row_count", "coordinate_rows_sha256", "unique_cell_count",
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
    if type(value) is not str or not value or "\\" in value:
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
    _sha256(runtime["executable_sha256"], "runtime executable SHA-256")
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


def _validate_grid(value: object, where: str) -> Mapping[str, object]:
    grid = _mapping(value, _GRID_FIELDS, where)
    expected_scalars = {
        "width": GRID_WIDTH,
        "height": GRID_HEIGHT,
        "cell_count": GRID_CELL_COUNT,
        "coordinate_convention": COORDINATE_CONVENTION,
        "row_order": "source_ordinal",
        "row_count": POPULATION_COUNT,
    }
    for field, expected in expected_scalars.items():
        if grid[field] != expected or type(grid[field]) is not type(expected):
            _fail("%s %s differs" % (where, field))
    _sha256(grid["coordinate_rows_sha256"], "%s coordinate digest" % where)
    unique = _nonnegative_int(grid["unique_cell_count"], "%s unique cells" % where)
    if not 1 <= unique <= POPULATION_COUNT:
        _fail("%s unique cells lie outside the population" % where)
    collisions = _nonnegative_int(
        grid["collision_excess_events"], "%s collision excess" % where
    )
    if collisions != POPULATION_COUNT - unique:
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
    _validate_grid(row["world_grid"], "%s world grid" % path_id)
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
    canonical_grids = {_canonical_sha256(row["world_grid"]) for row in rows}
    if len(canonical_grids) != 1:
        _fail("cross-path world-grid result differs")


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
        "actual_rtl_transport": "PASS_BOUND_NATIVE_OBSERVATION",
        "observational_latency_sidecar": "PASS_OBSERVATIONAL_ONLY",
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
    return claims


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
    _validate_claims(body["claim_scope"], status)
    return body


def seal_functional_receipt(body: Mapping[str, object]) -> Mapping[str, object]:
    """Validate an unsealed body and return a canonical self-hash-bound receipt."""

    checked = _validate_body(body)
    # A canonical JSON round trip prevents later caller mutation from changing
    # the returned seal's object graph.
    import json
    snapshot = json.loads(canonical_json_bytes(checked).decode("ascii"))
    digest = _canonical_sha256(snapshot)
    result = dict(snapshot)
    result["result_seal"] = {
        "algorithm": "SHA256_CANONICAL_JSON_EXCLUDING_RESULT_SEAL",
        "sha256": digest,
    }
    return validate_functional_receipt(result)


def build_functional_receipt(
    *,
    status: str,
    input_authority: Mapping[str, object],
    common_population: Mapping[str, object],
    paths: Mapping[str, object],
    native_latency_sidecar: Mapping[str, object],
    claim_scope: Mapping[str, object],
) -> Mapping[str, object]:
    """Build and seal one runner-supplied assay result without computing it."""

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
        "claim_scope": claim_scope,
    }
    return seal_functional_receipt(body)


def validate_functional_receipt(value: object) -> Mapping[str, object]:
    """Validate exact fields, semantic closure, and the canonical result seal."""

    receipt = _mapping(value, _TOP_FIELDS, "functional receipt")
    body = dict(receipt)
    seal = _mapping(body.pop("result_seal"), _SEAL_FIELDS, "result seal")
    _validate_body(body)
    _constant(
        seal["algorithm"], "SHA256_CANONICAL_JSON_EXCLUDING_RESULT_SEAL",
        "result seal algorithm",
    )
    supplied = _sha256(seal["sha256"], "result seal SHA-256")
    expected = _canonical_sha256(body)
    if not hmac.compare_digest(supplied, expected):
        _fail("functional receipt result seal differs")
    return receipt


def canonical_functional_receipt_bytes(value: object) -> bytes:
    """Return canonical ASCII JSON after complete semantic validation."""

    return canonical_json_bytes(validate_functional_receipt(value))


__all__ = (
    "ARTIFACT_ROLES",
    "CYCLEMASK_RAW_AUTHORITIES",
    "CYCLEMASK_SEMANTIC_LF_SHA256",
    "CYCLEMASK_PATH",
    "FunctionalReceiptError",
    "GRID_CELL_COUNT",
    "GRID_HEIGHT",
    "GRID_WIDTH",
    "NATIVE_CLOCK_PERIOD_PS",
    "OFFICIAL_UZH_AUTHORITIES",
    "PATH_ORDER",
    "PATH_TO_VIEW",
    "PINNED_NATIVE_RECEIPT_PATH",
    "PINNED_NATIVE_RECEIPT_SHA256",
    "POPULATION_COUNT",
    "RECEIPT_SCHEMA",
    "SIDECAR_ORDER",
    "SIDECAR_SCHEMA",
    "SIDECAR_SEMANTICS",
    "build_functional_receipt",
    "canonical_functional_receipt_bytes",
    "seal_functional_receipt",
    "validate_functional_receipt",
)
