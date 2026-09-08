"""Frozen candidate-neutral direction workloads for world-map geometry.

The suite contains only rays and source metadata.  It does not invoke a
projection candidate and none of its parameters depend on candidate results.
The default suite is intentionally small; :func:`geometry_cases_expanded` is
the separately named standard-size cohort.  Both use Python's local
``random.Random`` instance, never process-global random state.
"""

from __future__ import annotations

import hashlib
import json
import math
import random
from typing import Iterable, Sequence


WORKLOAD_SCHEMA = "worldmap.candidate_neutral_geometry_cases/v1"
FREEZE_DATE = "2026-09-09"
DEFAULT_SEED = 20260909
HELD_OUT_SEED = 20260910
DEFAULT_RAY_LIMIT = 30_000
EXPANDED_RAY_LIMIT = 200_000
SENSOR_WIDTH = 240
SENSOR_HEIGHT = 180

_SYNTHETIC_CALIBRATION = {
    "model": "ideal_pinhole_no_distortion",
    "width": SENSOR_WIDTH,
    "height": SENSOR_HEIGHT,
    "fx": 200.0,
    "fy": 198.0,
    "cx": 119.5,
    "cy": 89.5,
}


class WorkloadError(ValueError):
    """A frozen workload parameter or generated ray is invalid."""


def _normalize(ray: Sequence[float]) -> tuple[float, float, float]:
    if len(ray) != 3 or not all(math.isfinite(float(value)) for value in ray):
        raise WorkloadError("ray must contain three finite components")
    norm = math.sqrt(math.fsum(float(value) ** 2 for value in ray))
    if not math.isfinite(norm) or norm <= 0.0:
        raise WorkloadError("ray must be nonzero")
    return tuple(float(value) / norm for value in ray)  # type: ignore[return-value]


def _ray_binary64_hex(ray: object) -> list[str]:
    if not isinstance(ray, (tuple, list)) or len(ray) != 3:
        raise WorkloadError("ray must contain three components")
    try:
        values = tuple(float(component) for component in ray)
    except (TypeError, ValueError) as error:
        raise WorkloadError("ray components must be numeric") from error
    if not all(math.isfinite(component) for component in values):
        raise WorkloadError("ray components must be finite")
    if math.fsum(component * component for component in values) <= 0.0:
        raise WorkloadError("ray must be nonzero")
    return [component.hex() for component in values]


def _matrix_multiply(
    left: Sequence[Sequence[float]], right: Sequence[Sequence[float]]
) -> tuple[tuple[float, float, float], ...]:
    return tuple(
        tuple(math.fsum(left[row][k] * right[k][column] for k in range(3))
              for column in range(3))
        for row in range(3)
    )


def _euler_matrix(
    yaw_degrees: float, pitch_degrees: float, roll_degrees: float
) -> tuple[tuple[float, float, float], ...]:
    """Return active ``Rz(yaw) * Ry(pitch) * Rx(roll)``."""

    yaw, pitch, roll = map(math.radians, (yaw_degrees, pitch_degrees, roll_degrees))
    cy, sy = math.cos(yaw), math.sin(yaw)
    cp, sp = math.cos(pitch), math.sin(pitch)
    cr, sr = math.cos(roll), math.sin(roll)
    rz = ((cy, -sy, 0.0), (sy, cy, 0.0), (0.0, 0.0, 1.0))
    ry = ((cp, 0.0, sp), (0.0, 1.0, 0.0), (-sp, 0.0, cp))
    rx = ((1.0, 0.0, 0.0), (0.0, cr, -sr), (0.0, sr, cr))
    return _matrix_multiply(_matrix_multiply(rz, ry), rx)


def _rotate(
    matrix: Sequence[Sequence[float]], ray: Sequence[float]
) -> tuple[float, float, float]:
    return _normalize(tuple(
        math.fsum(matrix[row][column] * ray[column] for column in range(3))
        for row in range(3)
    ))


def _camera_ray(x: int, y: int) -> tuple[float, float, float]:
    calibration = _SYNTHETIC_CALIBRATION
    return _normalize((
        (x + 0.5 - calibration["cx"]) / calibration["fx"],
        (y + 0.5 - calibration["cy"]) / calibration["fy"],
        1.0,
    ))


def _pixel_sample(rng: random.Random, count: int) -> list[tuple[int, int]]:
    if count < 9 or count > SENSOR_WIDTH * SENSOR_HEIGHT:
        raise WorkloadError("pixel sample count is out of range")
    anchors = {
        (0, 0), (SENSOR_WIDTH - 1, 0), (0, SENSOR_HEIGHT - 1),
        (SENSOR_WIDTH - 1, SENSOR_HEIGHT - 1),
        (SENSOR_WIDTH // 2, SENSOR_HEIGHT // 2),
        (SENSOR_WIDTH // 2, 0), (SENSOR_WIDTH // 2, SENSOR_HEIGHT - 1),
        (0, SENSOR_HEIGHT // 2), (SENSOR_WIDTH - 1, SENSOR_HEIGHT // 2),
    }
    population = range(SENSOR_WIDTH * SENSOR_HEIGHT)
    chosen = set(rng.sample(population, count - len(anchors)))
    chosen.update(y * SENSOR_WIDTH + x for x, y in anchors)
    while len(chosen) < count:
        chosen.add(rng.randrange(SENSOR_WIDTH * SENSOR_HEIGHT))
    return [(value % SENSOR_WIDTH, value // SENSOR_WIDTH) for value in sorted(chosen)]


def _uniform_sphere(rng: random.Random, count: int) -> list[tuple[float, float, float]]:
    rays = []
    for _ in range(count):
        z = 2.0 * rng.random() - 1.0
        azimuth = 2.0 * math.pi * rng.random()
        radius = math.sqrt(max(0.0, 1.0 - z * z))
        rays.append((radius * math.cos(azimuth), radius * math.sin(azimuth), z))
    return rays


def _boundary_rays() -> list[tuple[float, float, float]]:
    """Candidate-neutral axis, fold, dominant-axis, and lon/lat boundary probes."""

    epsilon = 2.0 ** -30
    rays: list[tuple[float, float, float]] = []

    # Octahedral folds and sign boundaries around z=0 and x/y=0.
    for step in range(32):
        angle = 2.0 * math.pi * step / 32.0
        for delta in (-epsilon, 0.0, epsilon):
            rays.append(_normalize((math.cos(angle), math.sin(angle), delta)))

    # Cubemap dominant-axis ties, including both sides of every ownership plane.
    for first in range(3):
        for second in range(first + 1, 3):
            third = 3 - first - second
            for sign_first in (-1.0, 1.0):
                for sign_second in (-1.0, 1.0):
                    for delta in (-epsilon, 0.0, epsilon):
                        value = [0.0, 0.0, 0.0]
                        value[first] = sign_first * (1.0 + delta)
                        value[second] = sign_second
                        value[third] = delta
                        rays.append(_normalize(value))

    # Representative exact and adjacent ERP longitude/latitude boundaries for
    # every pre-frozen sizing sweep.  These do not assume a candidate's address.
    for width, height in ((512, 256), (1024, 512), (2048, 1024)):
        for index in (0, 1, width // 8, width // 4, width // 2, width - 1):
            azimuth = -math.pi + 2.0 * math.pi * index / width
            for delta in (-epsilon, 0.0, epsilon):
                value = azimuth + delta
                rays.append((math.sin(value), 0.0, math.cos(value)))
        for index in (0, 1, height // 8, height // 4, height // 2, height - 1, height):
            elevation = -math.pi / 2.0 + math.pi * index / height
            for delta in (-epsilon, 0.0, epsilon):
                value = max(-math.pi / 2.0, min(math.pi / 2.0, elevation + delta))
                rays.append(_normalize((
                    math.cos(value) * math.sin(0.731),
                    math.sin(value),
                    math.cos(value) * math.cos(0.731),
                )))
    return rays


def _camera_case(
    name: str,
    family: str,
    pixels: Sequence[tuple[int, int]],
    schedule: Sequence[tuple[float, float, float]],
    seed: int,
    profile: str,
) -> dict[str, object]:
    rays = []
    matrices = [_euler_matrix(*angles) for angles in schedule]
    camera_rays = [_camera_ray(x, y) for x, y in pixels]
    for matrix in matrices:
        rays.extend(_rotate(matrix, ray) for ray in camera_rays)
    return {
        "name": name,
        "family": family,
        "rays": rays,
        "metadata": {
            "schema": WORKLOAD_SCHEMA,
            "freeze_date": FREEZE_DATE,
            "source_kind": "synthetic_calibrated_camera",
            "candidate_outcome_blind": True,
            "seed": seed,
            "profile": profile,
            "sensor": dict(_SYNTHETIC_CALIBRATION),
            "rotation_convention": "active_Rz_yaw_Ry_pitch_Rx_roll_degrees",
            "pose_schedule_yaw_pitch_roll_degrees": [list(item) for item in schedule],
            "pixel_count_per_pose": len(pixels),
            "ray_order": "pose_major_then_sorted_sensor_linear_address",
        },
    }


def _build_cases(seed: int, profile: str) -> list[dict[str, object]]:
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise WorkloadError("seed must be an integer")
    if profile == "tiny":
        uniform_count, pixel_count, limit = 4096, 512, DEFAULT_RAY_LIMIT
    elif profile == "expanded":
        uniform_count, pixel_count, limit = 32_768, 4096, EXPANDED_RAY_LIMIT
    else:
        raise WorkloadError("profile must be tiny or expanded")

    rng = random.Random(seed)
    pixels = _pixel_sample(rng, pixel_count)
    common = {
        "schema": WORKLOAD_SCHEMA,
        "freeze_date": FREEZE_DATE,
        "candidate_outcome_blind": True,
        "seed": seed,
        "profile": profile,
    }
    cases: list[dict[str, object]] = [
        {
            "name": "signed_axes",
            "family": "axes_poles",
            "rays": [
                (1.0, 0.0, 0.0), (-1.0, 0.0, 0.0),
                (0.0, 1.0, 0.0), (0.0, -1.0, 0.0),
                (0.0, 0.0, 1.0), (0.0, 0.0, -1.0),
            ],
            "metadata": {**common, "source_kind": "synthetic_exact_axes"},
        },
        {
            "name": "uniform_sphere",
            "family": "dense_sphere",
            "rays": _uniform_sphere(rng, uniform_count),
            "metadata": {
                **common,
                "source_kind": "synthetic_uniform_area_random_sphere",
                "distribution": "z_uniform_minus1_plus1_azimuth_uniform_0_2pi",
            },
        },
        {
            "name": "seams_folds_poles_near_boundaries",
            "family": "adversarial_boundaries",
            "rays": _boundary_rays(),
            "metadata": {
                **common,
                "source_kind": "synthetic_analytic_boundaries",
                "epsilon": 2.0 ** -30,
                "coverage": [
                    "signed_coordinate_planes", "octahedral_fold",
                    "cubemap_dominant_axis_ties", "erp_sweep_bin_boundaries",
                ],
            },
        },
    ]

    schedules = (
        (
            "calibrated_camera_all_axis",
            "calibrated_camera",
            ((0.0, 0.0, 0.0), (37.0, 0.0, 0.0), (-37.0, 0.0, 0.0),
             (0.0, 29.0, 0.0), (0.0, -29.0, 0.0),
             (0.0, 0.0, 41.0), (0.0, 0.0, -41.0),
             (23.0, -17.0, 31.0), (-19.0, 27.0, -33.0)),
        ),
        (
            "calibrated_camera_low_motion",
            "angular_motion_low",
            ((0.0, 0.0, 0.0), (0.25, -0.15, 0.10),
             (0.50, -0.30, 0.20), (0.75, -0.45, 0.30)),
        ),
        (
            "calibrated_camera_mid_motion",
            "angular_motion_mid",
            ((0.0, 0.0, 0.0), (3.0, -2.0, 1.0),
             (6.0, -4.0, 2.0), (9.0, -6.0, 3.0)),
        ),
        (
            "calibrated_camera_high_motion",
            "angular_motion_high",
            ((0.0, 0.0, 0.0), (20.0, -12.0, 8.0),
             (45.0, -25.0, 18.0), (80.0, -40.0, 35.0)),
        ),
        (
            "calibrated_camera_reversal",
            "angular_motion_reversal",
            ((0.0, 0.0, 0.0), (12.0, -7.0, 4.0),
             (24.0, -14.0, 8.0), (12.0, -7.0, 4.0),
             (0.0, 0.0, 0.0), (-12.0, 7.0, -4.0)),
        ),
    )
    cases.extend(
        _camera_case(name, family, pixels, schedule, seed, profile)
        for name, family, schedule in schedules
    )

    total = sum(len(case["rays"]) for case in cases)  # type: ignore[arg-type]
    if total > limit:
        raise WorkloadError("frozen %s workload exceeds its ray limit" % profile)
    return cases


def geometry_cases(seed: int = DEFAULT_SEED) -> list[dict[str, object]]:
    """Return the frozen tiny cohort (at most 30,000 rays)."""

    return _build_cases(seed, "tiny")


def geometry_cases_expanded(seed: int = DEFAULT_SEED) -> list[dict[str, object]]:
    """Return the frozen expanded cohort (at most 200,000 rays)."""

    return _build_cases(seed, "expanded")


def geometry_suite_sha256(cases: Iterable[dict[str, object]]) -> str:
    """Hash exact binary64 rays and canonical candidate-neutral metadata."""

    canonical_cases = []
    for case in cases:
        if set(case) != {"name", "rays", "family", "metadata"}:
            raise WorkloadError("case field set differs from the frozen schema")
        rays = case["rays"]
        if not isinstance(rays, list):
            raise WorkloadError("case rays must be a list")
        canonical_cases.append({
            "name": case["name"],
            "family": case["family"],
            "metadata": case["metadata"],
            "rays_binary64_hex": [
                _ray_binary64_hex(ray) for ray in rays
            ],
        })
    payload = json.dumps(
        {"schema": WORKLOAD_SCHEMA, "cases": canonical_cases},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("ascii")
    return hashlib.sha256(payload).hexdigest()


__all__ = (
    "DEFAULT_RAY_LIMIT", "DEFAULT_SEED", "EXPANDED_RAY_LIMIT",
    "FREEZE_DATE", "HELD_OUT_SEED", "SENSOR_HEIGHT", "SENSOR_WIDTH",
    "WORKLOAD_SCHEMA", "WorkloadError", "geometry_cases",
    "geometry_cases_expanded", "geometry_suite_sha256",
)
