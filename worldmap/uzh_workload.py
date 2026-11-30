"""Strict bounded-window adapter for the real UZH DAVIS240C rotation data.

This module converts a chronological event window to occurrence-time world
direction rays.  It is a supporting real-data workload, not fixed-optical-
center ground truth: the recorded translation columns are deliberately ignored
by the rotation-only campaign and residual translation may remain in the data.

The official dataset convention used by the project's previously validated
source path is frozen here: ``groundtruth.txt`` contains
``timestamp tx ty tz qx qy qz qw`` and the normalized xyzw quaternion is active
camera-to-world ``R_WC``.  Events are undistorted with the supplied pinhole+
radtan calibration and the ground-truth orientation is shortest-arc SLERP'd at
the event occurrence timestamp.  This is an offline oracle alignment, not a
causal runtime pose predictor.
"""

from __future__ import annotations

import argparse
import bisect
from dataclasses import dataclass
import hashlib
import json
import math
import os
from pathlib import Path
import re
from typing import Iterable, Sequence


UZH_WORKLOAD_SCHEMA = "worldmap.uzh_rotation_geometry_window/v1"
METADATA_SCHEMA = "worldmap.uzh_rotation_geometry_metadata/v1"
SENSOR_WIDTH = 240
SENSOR_HEIGHT = 180
DEFAULT_MAX_EVENTS = 30_000
_MAX_LINE_BYTES = 160
_INVERSE_MAX_ITERATIONS = 50
_INVERSE_TOLERANCE = 2.0e-15
_MIN_DETERMINANT = 1.0e-18
_SLERP_LINEAR_THRESHOLD = 0.9995

_EVENT_RE = re.compile(
    rb"(0|[1-9][0-9]*)\.([0-9]{9}) "
    rb"(0|[1-9][0-9]*) (0|[1-9][0-9]*) ([01])\n\Z"
)
_TIME_RE = re.compile(r"(0|[1-9][0-9]*)\.([0-9]{9})\Z")
_SHA_RE = re.compile(r"[0-9a-f]{64}\Z")


class UZHWorkloadError(ValueError):
    """A source identity, syntax, convention, or bounded-window rule failed."""


@dataclass(frozen=True, slots=True)
class UZHDatasetPins:
    dataset_id: str
    events_sha256: str
    events_size_bytes: int
    groundtruth_sha256: str
    groundtruth_size_bytes: int
    calibration_sha256: str
    calibration_size_bytes: int

    def __post_init__(self) -> None:
        if not self.dataset_id or not re.fullmatch(r"[a-z0-9_]+", self.dataset_id):
            raise UZHWorkloadError("dataset_id must be a nonempty lowercase token")
        for name in ("events_sha256", "groundtruth_sha256", "calibration_sha256"):
            if _SHA_RE.fullmatch(getattr(self, name)) is None:
                raise UZHWorkloadError("%s must be a lowercase SHA-256" % name)
        for name in (
            "events_size_bytes", "groundtruth_size_bytes", "calibration_size_bytes"
        ):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise UZHWorkloadError("%s must be a positive integer" % name)


OFFICIAL_UZH_ROTATION_PINS = {
    "shapes_rotation": UZHDatasetPins(
        "shapes_rotation",
        "d0b66503613354d1d274c56c979dfd89ba80b256c31eaba459a52adb7d03ffda",
        509_907_771,
        "bb62c320a51c1be412e17065eb86cfffa9041841290d439c23e447f1991aabdb",
        1_379_205,
        "ab797c55a990c03656fbddac2473d3eace2a22f87fea4ca3b0497862b50545cd",
        128,
    ),
    "boxes_rotation": UZHDatasetPins(
        "boxes_rotation",
        "808d8a3bbb02d9b1945bf1283e400b91b1ab0919c97fbfc32e742e9de2a160dd",
        4_080_743_004,
        "36384245fc8ad68f3b8dc34b3b3cf2856d7b204278a61d1e76112787e8e53eef",
        1_417_246,
        "ab797c55a990c03656fbddac2473d3eace2a22f87fea4ca3b0497862b50545cd",
        128,
    ),
}


@dataclass(frozen=True, slots=True)
class _Calibration:
    fx: float
    fy: float
    cx: float
    cy: float
    k1: float
    k2: float
    p1: float
    p2: float
    k3: float


@dataclass(frozen=True, slots=True)
class _Pose:
    pose_id: int
    timestamp_ns: int
    translation: tuple[float, float, float]
    quaternion_xyzw: tuple[float, float, float, float]


def _canonical_json_bytes(value: object) -> bytes:
    try:
        return (json.dumps(
            value,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
            allow_nan=False,
        ) + "\n").encode("ascii")
    except (TypeError, ValueError) as error:
        raise UZHWorkloadError("value is not canonical JSON: %s" % error) from error


def _timestamp_ns(value: str | bytes, where: str) -> int:
    try:
        text = value.decode("ascii") if isinstance(value, bytes) else value
    except UnicodeDecodeError as error:
        raise UZHWorkloadError("%s is not ASCII" % where) from error
    match = _TIME_RE.fullmatch(text)
    if match is None:
        raise UZHWorkloadError(
            "%s must be canonical seconds with nine fractional digits" % where
        )
    return int(match.group(1)) * 1_000_000_000 + int(match.group(2))


def _hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    try:
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
    except OSError as error:
        raise UZHWorkloadError("cannot hash %s" % path) from error
    return digest.hexdigest()


def _stat_identity(value: os.stat_result) -> tuple[int, int, int, int, int, int]:
    return (
        value.st_dev, value.st_ino, value.st_mode, value.st_size,
        value.st_mtime_ns, value.st_ctime_ns,
    )


def _read_pinned_small_file(path: Path, expected_size: int, expected_sha: str) -> bytes:
    try:
        before = path.stat()
        payload = path.read_bytes()
        after = path.stat()
    except OSError as error:
        raise UZHWorkloadError("cannot read %s" % path) from error
    if _stat_identity(before) != _stat_identity(after):
        raise UZHWorkloadError("%s changed while being read" % path.name)
    if len(payload) != expected_size:
        raise UZHWorkloadError("%s size differs from its pin" % path.name)
    actual = hashlib.sha256(payload).hexdigest()
    if actual != expected_sha:
        raise UZHWorkloadError("%s SHA-256 differs from its pin" % path.name)
    return payload


def _parse_calibration(payload: bytes) -> _Calibration:
    try:
        text = payload.decode("ascii")
        if not text.endswith("\n") or "\r" in text:
            raise UZHWorkloadError("calib.txt must be LF-terminated ASCII")
        fields = text[:-1].split(" ")
        if len(fields) != 9 or any(not field for field in fields):
            raise UZHWorkloadError("calib.txt must contain exactly nine fields")
        values = tuple(float(field) for field in fields)
    except (UnicodeError, ValueError) as error:
        raise UZHWorkloadError("cannot parse calib.txt") from error
    if not all(math.isfinite(value) for value in values):
        raise UZHWorkloadError("calibration contains non-finite data")
    calibration = _Calibration(*values)
    if calibration.fx <= 0.0 or calibration.fy <= 0.0:
        raise UZHWorkloadError("calibration focal lengths must be positive")
    return calibration


def _normalize_quaternion(
    value: Sequence[float],
) -> tuple[float, float, float, float]:
    if len(value) != 4 or not all(math.isfinite(float(item)) for item in value):
        raise UZHWorkloadError("quaternion must contain four finite values")
    norm = math.sqrt(math.fsum(float(item) ** 2 for item in value))
    if not math.isfinite(norm) or norm <= 0.0:
        raise UZHWorkloadError("quaternion norm is invalid")
    normalized = tuple(float(item) / norm for item in value)
    largest = max(range(4), key=lambda index: (abs(normalized[index]), -index))
    if normalized[largest] < 0.0:
        normalized = tuple(-item for item in normalized)
    return normalized  # type: ignore[return-value]


def _parse_poses(payload: bytes) -> list[_Pose]:
    poses: list[_Pose] = []
    previous = -1
    try:
        lines = payload.decode("ascii").splitlines(keepends=True)
    except UnicodeDecodeError as error:
        raise UZHWorkloadError("groundtruth.txt is not ASCII") from error
    for line_number, line in enumerate(lines, 1):
        if not line.endswith("\n") or line.endswith("\r\n"):
            raise UZHWorkloadError("groundtruth line %d is not LF terminated" % line_number)
        fields = line[:-1].split(" ")
        if len(fields) != 8 or any(not field for field in fields):
            raise UZHWorkloadError("groundtruth line %d is not canonical" % line_number)
        timestamp = _timestamp_ns(fields[0], "groundtruth line %d" % line_number)
        try:
            numeric = tuple(float(field) for field in fields[1:])
        except ValueError as error:
            raise UZHWorkloadError(
                "groundtruth line %d has invalid numeric data" % line_number
            ) from error
        if not all(math.isfinite(value) for value in numeric):
            raise UZHWorkloadError("groundtruth line %d is non-finite" % line_number)
        if timestamp <= previous:
            raise UZHWorkloadError("pose timestamps must be strictly increasing")
        poses.append(_Pose(
            line_number - 1,
            timestamp,
            (numeric[0], numeric[1], numeric[2]),
            _normalize_quaternion((numeric[3], numeric[4], numeric[5], numeric[6])),
        ))
        previous = timestamp
    if not poses:
        raise UZHWorkloadError("groundtruth.txt is empty")
    return poses


def _slerp(
    before: Sequence[float], after: Sequence[float], numerator: int, denominator: int
) -> tuple[float, float, float, float]:
    if denominator <= 0 or numerator < 0 or numerator > denominator:
        raise UZHWorkloadError("invalid pose interpolation fraction")
    left = _normalize_quaternion(before)
    right = _normalize_quaternion(after)
    dot = math.fsum(a * b for a, b in zip(left, right))
    if dot < 0.0:
        right = tuple(-value for value in right)
        dot = -dot
    dot = min(1.0, max(-1.0, dot))
    alpha = numerator / denominator
    if dot > _SLERP_LINEAR_THRESHOLD:
        return _normalize_quaternion(tuple(
            (1.0 - alpha) * left[index] + alpha * right[index]
            for index in range(4)
        ))
    theta = math.acos(dot)
    sine = math.sin(theta)
    if not math.isfinite(sine) or sine <= 0.0:
        raise UZHWorkloadError("pose interpolation arc is degenerate")
    return _normalize_quaternion(tuple(
        math.sin((1.0 - alpha) * theta) / sine * left[index]
        + math.sin(alpha * theta) / sine * right[index]
        for index in range(4)
    ))


def _distort(x: float, y: float, calibration: _Calibration) -> tuple[float, float]:
    radius2 = x * x + y * y
    radial = (
        1.0 + calibration.k1 * radius2 + calibration.k2 * radius2 * radius2
        + calibration.k3 * radius2 * radius2 * radius2
    )
    dx = (
        2.0 * calibration.p1 * x * y
        + calibration.p2 * (radius2 + 2.0 * x * x)
    )
    dy = (
        calibration.p1 * (radius2 + 2.0 * y * y)
        + 2.0 * calibration.p2 * x * y
    )
    return x * radial + dx, y * radial + dy


def _undistort(xd: float, yd: float, calibration: _Calibration) -> tuple[float, float]:
    x, y = xd, yd
    for _ in range(_INVERSE_MAX_ITERATIONS):
        px, py = _distort(x, y, calibration)
        residual_x, residual_y = px - xd, py - yd
        radius2 = x * x + y * y
        radial = (
            1.0 + calibration.k1 * radius2 + calibration.k2 * radius2 * radius2
            + calibration.k3 * radius2 * radius2 * radius2
        )
        gradient = (
            calibration.k1 + 2.0 * calibration.k2 * radius2
            + 3.0 * calibration.k3 * radius2 * radius2
        )
        dr_dx, dr_dy = 2.0 * x * gradient, 2.0 * y * gradient
        j00 = radial + x * dr_dx + 2.0 * calibration.p1 * y + 6.0 * calibration.p2 * x
        j01 = x * dr_dy + 2.0 * calibration.p1 * x + 2.0 * calibration.p2 * y
        j10 = y * dr_dx + 2.0 * calibration.p1 * x + 2.0 * calibration.p2 * y
        j11 = radial + y * dr_dy + 6.0 * calibration.p1 * y + 2.0 * calibration.p2 * x
        determinant = j00 * j11 - j01 * j10
        if not math.isfinite(determinant) or abs(determinant) < _MIN_DETERMINANT:
            raise UZHWorkloadError("radtan inverse Jacobian is singular")
        step_x = (j11 * residual_x - j01 * residual_y) / determinant
        step_y = (-j10 * residual_x + j00 * residual_y) / determinant
        x, y = x - step_x, y - step_y
        if not math.isfinite(x) or not math.isfinite(y):
            raise UZHWorkloadError("radtan inverse produced non-finite data")
        if max(abs(step_x), abs(step_y), abs(residual_x), abs(residual_y)) <= _INVERSE_TOLERANCE:
            return x, y
    raise UZHWorkloadError("radtan inverse did not converge")


def _sensor_ray(x: int, y: int, calibration: _Calibration) -> tuple[float, float, float]:
    xu, yu = _undistort(
        (x - calibration.cx) / calibration.fx,
        (y - calibration.cy) / calibration.fy,
        calibration,
    )
    norm = math.sqrt(xu * xu + yu * yu + 1.0)
    if not math.isfinite(norm) or norm <= 0.0:
        raise UZHWorkloadError("sensor ray norm is invalid")
    return xu / norm, yu / norm, 1.0 / norm


def _rotate(
    quaternion_xyzw: Sequence[float], ray: Sequence[float]
) -> tuple[float, float, float]:
    x, y, z, w = _normalize_quaternion(quaternion_xyzw)
    sx, sy, sz = ray
    result = (
        (1.0 - 2.0 * (y * y + z * z)) * sx
        + 2.0 * (x * y - z * w) * sy + 2.0 * (x * z + y * w) * sz,
        2.0 * (x * y + z * w) * sx
        + (1.0 - 2.0 * (x * x + z * z)) * sy
        + 2.0 * (y * z - x * w) * sz,
        2.0 * (x * z - y * w) * sx + 2.0 * (y * z + x * w) * sy
        + (1.0 - 2.0 * (x * x + y * y)) * sz,
    )
    norm = math.sqrt(math.fsum(value * value for value in result))
    if not math.isfinite(norm) or norm <= 0.0:
        raise UZHWorkloadError("world ray norm is invalid")
    return tuple(value / norm for value in result)  # type: ignore[return-value]


def _pose_at(
    timestamp_ns: int, poses: Sequence[_Pose], pose_times: Sequence[int]
) -> tuple[tuple[float, float, float, float], int, int, int, int]:
    right = bisect.bisect_left(pose_times, timestamp_ns)
    if right < len(poses) and poses[right].timestamp_ns == timestamp_ns:
        pose = poses[right]
        return pose.quaternion_xyzw, pose.pose_id, pose.pose_id, 0, 1
    if right == 0 or right == len(poses):
        raise UZHWorkloadError("event timestamp lies outside pose bracketing coverage")
    left = right - 1
    numerator = timestamp_ns - poses[left].timestamp_ns
    denominator = poses[right].timestamp_ns - poses[left].timestamp_ns
    return (
        _slerp(poses[left].quaternion_xyzw, poses[right].quaternion_xyzw,
               numerator, denominator),
        poses[left].pose_id,
        poses[right].pose_id,
        numerator,
        denominator,
    )


def _select_events(
    path: Path, start_ns: int, end_ns: int, max_events: int
) -> tuple[list[tuple[int, int, int, int, int]], str, tuple[int, int, int, int, int, int]]:
    selected: list[tuple[int, int, int, int, int]] = []
    selected_digest = hashlib.sha256()
    previous = -1
    try:
        before = path.stat()
        with path.open("rb") as stream:
            opened = os.fstat(stream.fileno())
            if _stat_identity(before) != _stat_identity(opened):
                raise UZHWorkloadError("events.txt changed before parsing")
            for source_event_id, raw in enumerate(stream):
                if len(raw) > _MAX_LINE_BYTES:
                    raise UZHWorkloadError("event line %d is too long" % (source_event_id + 1))
                match = _EVENT_RE.fullmatch(raw)
                if match is None:
                    raise UZHWorkloadError("event line %d is not canonical" % (source_event_id + 1))
                timestamp = int(match.group(1)) * 1_000_000_000 + int(match.group(2))
                if timestamp < previous:
                    raise UZHWorkloadError("event timestamps are not nondecreasing")
                previous = timestamp
                if timestamp >= end_ns:
                    break
                if timestamp < start_ns:
                    continue
                x, y, polarity = int(match.group(3)), int(match.group(4)), int(match.group(5))
                if x >= SENSOR_WIDTH or y >= SENSOR_HEIGHT:
                    raise UZHWorkloadError("event coordinate is outside 240x180")
                if len(selected) >= max_events:
                    raise UZHWorkloadError(
                        "selected window exceeds max_events; window is not truncated"
                    )
                selected.append((source_event_id, timestamp, x, y, polarity))
                selected_digest.update(raw)
            after_open = os.fstat(stream.fileno())
        after = path.stat()
    except UZHWorkloadError:
        raise
    except OSError as error:
        raise UZHWorkloadError("cannot parse events.txt") from error
    if _stat_identity(before) != _stat_identity(after_open) or _stat_identity(before) != _stat_identity(after):
        raise UZHWorkloadError("events.txt changed while parsing")
    if not selected:
        raise UZHWorkloadError("selected event window is empty")
    return selected, selected_digest.hexdigest(), _stat_identity(before)


def load_uzh_geometry_window(
    dataset_directory: str | os.PathLike[str],
    dataset_id: str,
    window_start: str,
    window_end: str,
    *,
    max_events: int = DEFAULT_MAX_EVENTS,
    verify_event_file_sha256: bool = False,
    pins: UZHDatasetPins | None = None,
) -> dict[str, object]:
    """Return one bounded chronological real-UZH case compatible with geometry cases.

    Unless ``verify_event_file_sha256`` is explicitly true, the large event
    file is size-pinned but not rehashed in full.  The exact selected raw lines
    and all derived rays/provenance are always freshly hashed.
    """

    if not isinstance(dataset_id, str):
        raise UZHWorkloadError("dataset_id must be a string")
    selected_pins = pins or OFFICIAL_UZH_ROTATION_PINS.get(dataset_id)
    if selected_pins is None or selected_pins.dataset_id != dataset_id:
        raise UZHWorkloadError("dataset_id has no matching source pins")
    if isinstance(max_events, bool) or not isinstance(max_events, int) or max_events <= 0:
        raise UZHWorkloadError("max_events must be a positive integer")
    if not isinstance(verify_event_file_sha256, bool):
        raise UZHWorkloadError("verify_event_file_sha256 must be bool")
    start_ns = _timestamp_ns(window_start, "window_start")
    end_ns = _timestamp_ns(window_end, "window_end")
    if start_ns >= end_ns:
        raise UZHWorkloadError("window must be nonempty and half-open [start,end)")

    root = Path(dataset_directory)
    events_path = root / "events.txt"
    groundtruth_path = root / "groundtruth.txt"
    calibration_path = root / "calib.txt"
    for path in (events_path, groundtruth_path, calibration_path):
        if not path.is_file():
            raise UZHWorkloadError("missing source: %s" % path.name)
    if events_path.stat().st_size != selected_pins.events_size_bytes:
        raise UZHWorkloadError("events.txt size differs from its pin")
    event_full_actual = None
    if verify_event_file_sha256:
        event_full_actual = _hash_file(events_path)
        if event_full_actual != selected_pins.events_sha256:
            raise UZHWorkloadError("events.txt SHA-256 differs from its pin")

    calibration_payload = _read_pinned_small_file(
        calibration_path,
        selected_pins.calibration_size_bytes,
        selected_pins.calibration_sha256,
    )
    groundtruth_payload = _read_pinned_small_file(
        groundtruth_path,
        selected_pins.groundtruth_size_bytes,
        selected_pins.groundtruth_sha256,
    )
    calibration = _parse_calibration(calibration_payload)
    poses = _parse_poses(groundtruth_payload)
    pose_times = [pose.timestamp_ns for pose in poses]
    events, selected_raw_sha, event_identity = _select_events(
        events_path, start_ns, end_ns, max_events
    )

    rays: list[tuple[float, float, float]] = []
    provenance: list[list[int]] = []
    ray_digest = hashlib.sha256()
    for source_event_id, timestamp, x, y, polarity in events:
        quaternion, left, right, numerator, denominator = _pose_at(
            timestamp, poses, pose_times
        )
        sensor = _sensor_ray(x, y, calibration)
        world = _rotate(quaternion, sensor)
        rays.append(world)
        provenance.append([
            source_event_id, timestamp, x, y, polarity,
            left, right, numerator, denominator,
        ])
        ray_digest.update((
            "%d|%d|%d|%d|%d|%d|%d|%d|%d|%s|%s|%s\n" % (
                source_event_id, timestamp, x, y, polarity,
                left, right, numerator, denominator,
                world[0].hex(), world[1].hex(), world[2].hex(),
            )
        ).encode("ascii"))

    metadata: dict[str, object] = {
        "schema": METADATA_SCHEMA,
        "candidate_outcome_blind": True,
        "source_kind": "real_uzh_davis240c_rotation_supporting_workload",
        "dataset_id": dataset_id,
        "dataset_directory_locator": os.fspath(dataset_directory),
        "sensor_width": SENSOR_WIDTH,
        "sensor_height": SENSOR_HEIGHT,
        "window_semantics": "half_open_event_occurrence_time_[start,end)",
        "window_start": window_start,
        "window_end": window_end,
        "window_start_ns": start_ns,
        "window_end_ns": end_ns,
        "event_count": len(events),
        "first_source_event_id": events[0][0],
        "last_source_event_id": events[-1][0],
        "first_event_timestamp_ns": events[0][1],
        "last_event_timestamp_ns": events[-1][1],
        "sample_provenance_fields": [
            "source_event_id", "timestamp_ns", "x", "y", "polarity",
            "pose_left_id", "pose_right_id", "slerp_numerator_ns",
            "slerp_denominator_ns",
        ],
        "sample_provenance": provenance,
        "events_source_expected_sha256": selected_pins.events_sha256,
        "events_source_expected_size_bytes": selected_pins.events_size_bytes,
        "events_source_identity_stat": list(event_identity),
        "events_source_verification": (
            "full_sha256_verified_this_run" if verify_event_file_sha256
            else "size_verified_expected_sha_from_tracked_evidence_not_rehashed_this_run"
        ),
        "events_source_actual_sha256": event_full_actual,
        "selected_raw_event_lines_sha256": selected_raw_sha,
        "world_rays_binary64_sha256": ray_digest.hexdigest(),
        "groundtruth_sha256_verified_this_run": selected_pins.groundtruth_sha256,
        "calibration_sha256_verified_this_run": selected_pins.calibration_sha256,
        "calibration_model": "pinhole_plus_radtan_inverse_newton",
        "calibration_values": {
            name: getattr(calibration, name)
            for name in ("fx", "fy", "cx", "cy", "k1", "k2", "p1", "p2", "k3")
        },
        "groundtruth_columns": "timestamp tx ty tz qx qy qz qw",
        "pose_convention": "normalized_xyzw_active_camera_to_world_R_WC",
        "pose_alignment": "offline_occurrence_time_shortest_arc_bracket_slerp",
        "causal_runtime_pose_claim": False,
        "translation_handling": "tx_ty_tz_parsed_but_ignored_for_rotation_only_workload",
        "fixed_center_truth_claim": False,
        "caveat": (
            "Real UZH rotation data can contain residual translation and is a supporting "
            "stress workload, not exact fixed-optical-center scene truth."
        ),
    }
    metadata["metadata_sha256"] = hashlib.sha256(_canonical_json_bytes(metadata)).hexdigest()
    return {
        "name": "uzh_%s_%s_%s" % (
            dataset_id, window_start.replace(".", "_"), window_end.replace(".", "_")
        ),
        "family": "real_uzh_rotation_supporting",
        "rays": rays,
        "metadata": metadata,
    }


def write_case_json(case: dict[str, object], output_path: str | os.PathLike[str]) -> str:
    """Create one canonical JSON artifact exclusively and return its SHA-256."""

    payload = _canonical_json_bytes({"schema": UZH_WORKLOAD_SCHEMA, "case": case})
    path = Path(output_path)
    try:
        with path.open("xb") as stream:
            stream.write(payload)
    except FileExistsError as error:
        raise UZHWorkloadError("output already exists") from error
    except OSError as error:
        raise UZHWorkloadError("cannot create output") from error
    return hashlib.sha256(payload).hexdigest()


def _build_argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset-directory", required=True)
    parser.add_argument("--dataset-id", choices=sorted(OFFICIAL_UZH_ROTATION_PINS), required=True)
    parser.add_argument("--window-start", required=True)
    parser.add_argument("--window-end", required=True)
    parser.add_argument("--max-events", type=int, default=DEFAULT_MAX_EVENTS)
    parser.add_argument("--verify-event-file-sha256", action="store_true")
    parser.add_argument("--output", required=True)
    return parser


def main(argv: Iterable[str] | None = None) -> int:
    arguments = _build_argument_parser().parse_args(argv)
    case = load_uzh_geometry_window(
        arguments.dataset_directory,
        arguments.dataset_id,
        arguments.window_start,
        arguments.window_end,
        max_events=arguments.max_events,
        verify_event_file_sha256=arguments.verify_event_file_sha256,
    )
    output_sha = write_case_json(case, arguments.output)
    print(json.dumps({
        "event_count": case["metadata"]["event_count"],  # type: ignore[index]
        "metadata_sha256": case["metadata"]["metadata_sha256"],  # type: ignore[index]
        "output": arguments.output,
        "output_sha256": output_sha,
        "status": "PASS_BOUNDED_REAL_UZH_GEOMETRY_WINDOW",
    }, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = (
    "DEFAULT_MAX_EVENTS", "METADATA_SCHEMA", "OFFICIAL_UZH_ROTATION_PINS",
    "SENSOR_HEIGHT", "SENSOR_WIDTH", "UZHDatasetPins", "UZHWorkloadError",
    "UZH_WORKLOAD_SCHEMA", "load_uzh_geometry_window", "write_case_json",
)
