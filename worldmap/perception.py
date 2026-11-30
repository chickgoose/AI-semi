"""Causal spherical contrast-link perception estimators.

The estimators consume measured contrast links between two occurrence-time world
rays.  They never consume scene truth, change labels, or future observations.
Every prediction used in a metric is made before that observation updates state.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
import hashlib
import json
import math
from typing import Any, Dict, Iterable, List, Mapping, MutableMapping, Tuple


SCHEMA_VERSION = "worldmap.perception.result/v1"
_MODES = {"fixed", "adaptive", "dual"}
_OBS_KEYS = {
    "observation_id",
    "sequence_id",
    "step",
    "time_s",
    "ray_prev",
    "ray_curr",
    "contrast_delta",
    "noise_variance",
    "pose_angular_sigma_rad",
    "link_valid",
    "visit_id",
}

_DEFAULTS: Dict[str, Any] = {
    "coarse_width": 64,
    "coarse_height": 32,
    "fine_factor": 2,
    "ridge": 0.05,
    "huber_delta": 4.0,
    "pose_noise_gain": 1.0,
    "max_link_angle_rad": 0.25,
    "adaptive_min_updates": 24,
    "adaptive_min_child_updates": 5,
    "adaptive_min_validation": 10,
    "adaptive_rank_min": 1.5,
    "adaptive_improvement": 0.05,
    "adaptive_pose_sigma_max": 0.02,
    "dual_warmup": 24,
    "dual_cusum_drift": 1.5,
    "dual_change_threshold": 24.0,
    "dual_transient_readout_min": 4,
    "dual_confirm_window": 12,
    "dual_min_confirm_visits": 2,
    "dual_confirm_margin": 0.10,
    "dual_rank_min": 1.5,
    "dual_max_active": 96,
}


def _finite_number(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a number")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{name} must be finite")
    return result


def _unit_ray(value: Any, name: str) -> Tuple[float, float, float]:
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise ValueError(f"{name} must contain three numbers")
    x, y, z = (_finite_number(v, name) for v in value)
    norm = math.sqrt(x * x + y * y + z * z)
    if norm <= 1e-15:
        raise ValueError(f"{name} must be nonzero")
    return (x / norm, y / norm, z / norm)


def _cross(a: Tuple[float, float, float], b: Tuple[float, float, float]) -> Tuple[float, float, float]:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _dot3(a: Tuple[float, float, float], b: Tuple[float, float, float]) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _normalize3(v: Tuple[float, float, float]) -> Tuple[float, float, float]:
    norm = math.sqrt(_dot3(v, v))
    if norm <= 1e-15:
        raise ValueError("contrast-link midpoint is undefined")
    return (v[0] / norm, v[1] / norm, v[2] / norm)


def _link_geometry(
    ray_prev: Tuple[float, float, float],
    ray_curr: Tuple[float, float, float],
) -> Tuple[Tuple[float, float, float], Tuple[float, float], float]:
    cosine = max(-1.0, min(1.0, _dot3(ray_prev, ray_curr)))
    angle = math.acos(cosine)
    midpoint = _normalize3(
        (ray_prev[0] + ray_curr[0], ray_prev[1] + ray_curr[1], ray_prev[2] + ray_curr[2])
    )
    # Common Y-up world convention: lon=atan2(X,Z), lat=asin(Y).
    east_norm = math.hypot(midpoint[0], midpoint[2])
    if east_norm > 1e-12:
        east = (midpoint[2] / east_norm, 0.0, -midpoint[0] / east_norm)
    else:
        east = (1.0, 0.0, 0.0)
    north = _normalize3(_cross(midpoint, east))
    chord = (
        ray_curr[0] - ray_prev[0],
        ray_curr[1] - ray_prev[1],
        ray_curr[2] - ray_prev[2],
    )
    chord_norm = math.sqrt(_dot3(chord, chord))
    if chord_norm <= 1e-15:
        tangent = (0.0, 0.0, 0.0)
    else:
        scale = angle / chord_norm
        tangent = (chord[0] * scale, chord[1] * scale, chord[2] * scale)
    displacement = (_dot3(tangent, east), _dot3(tangent, north))
    return midpoint, displacement, angle


def _erp_cell(ray: Tuple[float, float, float], width: int, height: int) -> Tuple[int, int]:
    u = (math.atan2(ray[0], ray[2]) / (2.0 * math.pi) + 0.5) % 1.0
    v = math.asin(max(-1.0, min(1.0, ray[1]))) / math.pi + 0.5
    return (min(width - 1, int(u * width)), min(height - 1, int(v * height)))


@dataclass
class _RLS2:
    ridge: float
    a00: float = 0.0
    a01: float = 0.0
    a11: float = 0.0
    b0: float = 0.0
    b1: float = 0.0
    count: int = 0

    def __post_init__(self) -> None:
        if self.a00 == self.a11 == 0.0:
            self.a00 = self.ridge
            self.a11 = self.ridge

    def gradient(self) -> Tuple[float, float]:
        determinant = self.a00 * self.a11 - self.a01 * self.a01
        if determinant <= 1e-18:
            return (0.0, 0.0)
        return (
            (self.a11 * self.b0 - self.a01 * self.b1) / determinant,
            (self.a00 * self.b1 - self.a01 * self.b0) / determinant,
        )

    def predict(self, displacement: Tuple[float, float]) -> float:
        gradient = self.gradient()
        return gradient[0] * displacement[0] + gradient[1] * displacement[1]

    def update(
        self,
        displacement: Tuple[float, float],
        value: float,
        variance: float,
        huber_delta: float,
    ) -> None:
        residual = value - self.predict(displacement)
        standardized = abs(residual) / math.sqrt(variance)
        robust_weight = 1.0 if standardized <= huber_delta else huber_delta / standardized
        weight = robust_weight / variance
        x0, x1 = displacement
        self.a00 += weight * x0 * x0
        self.a01 += weight * x0 * x1
        self.a11 += weight * x1 * x1
        self.b0 += weight * x0 * value
        self.b1 += weight * x1 * value
        self.count += 1

    def copy(self) -> "_RLS2":
        return _RLS2(self.ridge, self.a00, self.a01, self.a11, self.b0, self.b1, self.count)


@dataclass
class _AdaptiveTile:
    coarse: _RLS2
    d00: float = 0.0
    d01: float = 0.0
    d11: float = 0.0
    observations: int = 0
    validation_count: int = 0
    validation_coarse_sse: float = 0.0
    validation_fine_sse: float = 0.0
    max_pose_sigma: float = 0.0
    refined: bool = False
    refinement_step: int | None = None

    def rank_min(self) -> float:
        trace = self.d00 + self.d11
        disc = math.sqrt(max(0.0, (self.d00 - self.d11) ** 2 + 4.0 * self.d01 * self.d01))
        return 0.5 * (trace - disc)


@dataclass
class _AdaptiveSequence:
    coarse: MutableMapping[Tuple[int, int], _AdaptiveTile] = field(default_factory=dict)
    fine: MutableMapping[Tuple[int, int], _RLS2] = field(default_factory=dict)
    fine_information: MutableMapping[Tuple[int, int], List[float]] = field(default_factory=dict)
    current_visit: Any = None
    snapshot_coarse: MutableMapping[Tuple[int, int], _RLS2] = field(default_factory=dict)
    snapshot_fine: MutableMapping[Tuple[int, int], _RLS2] = field(default_factory=dict)
    snapshot_available: bool = False
    has_visit_ids: bool = True

    def begin_visit(self, visit: Any) -> None:
        if self.current_visit is None:
            self.current_visit = visit
            return
        if visit == self.current_visit:
            return
        self.snapshot_coarse = {key: tile.coarse.copy() for key, tile in self.coarse.items()}
        self.snapshot_fine = {key: model.copy() for key, model in self.fine.items()}
        self.snapshot_available = True
        self.current_visit = visit


@dataclass
class _DualCell:
    stable: _RLS2
    transient: _RLS2
    active: bool = False
    score: float = 0.0
    active_updates: int = 0
    start_step: int | None = None
    d00: float = 0.0
    d01: float = 0.0
    d11: float = 0.0
    stable_errors: deque = field(default_factory=deque)
    transient_errors: deque = field(default_factory=deque)
    active_visits: set = field(default_factory=set)

    def rank_min(self) -> float:
        trace = self.d00 + self.d11
        disc = math.sqrt(max(0.0, (self.d00 - self.d11) ** 2 + 4.0 * self.d01 * self.d01))
        return 0.5 * (trace - disc)


def _config(config: Mapping[str, Any] | None) -> Dict[str, Any]:
    result = dict(_DEFAULTS)
    if config is not None:
        if not isinstance(config, Mapping):
            raise ValueError("config must be a mapping")
        unknown = set(config) - set(_DEFAULTS)
        if unknown:
            raise ValueError(f"unknown config keys: {sorted(unknown)}")
        result.update(config)
    for key in ("coarse_width", "coarse_height", "fine_factor"):
        if isinstance(result[key], bool) or int(result[key]) != result[key] or int(result[key]) <= 0:
            raise ValueError(f"{key} must be a positive integer")
        result[key] = int(result[key])
    for key in (
        "adaptive_min_updates",
        "adaptive_min_child_updates",
        "adaptive_min_validation",
        "dual_warmup",
        "dual_transient_readout_min",
        "dual_confirm_window",
        "dual_min_confirm_visits",
        "dual_max_active",
    ):
        if isinstance(result[key], bool) or int(result[key]) != result[key] or int(result[key]) <= 0:
            raise ValueError(f"{key} must be a positive integer")
        result[key] = int(result[key])
    for key, value in result.items():
        if isinstance(value, float) and (not math.isfinite(value) or value < 0.0):
            raise ValueError(f"{key} must be finite and nonnegative")
    if result["ridge"] <= 0 or result["huber_delta"] <= 0 or result["max_link_angle_rad"] <= 0:
        raise ValueError("ridge, huber_delta, and max_link_angle_rad must be positive")
    return result


def _validated_observations(observations: Iterable[Mapping[str, Any]]) -> Iterable[Dict[str, Any]]:
    if isinstance(observations, Mapping) or isinstance(observations, (str, bytes)):
        raise ValueError("observations must be an iterable of observation mappings")
    last: Dict[str, Tuple[int, float]] = {}
    required = {
        "observation_id",
        "sequence_id",
        "step",
        "time_s",
        "ray_prev",
        "ray_curr",
        "contrast_delta",
        "noise_variance",
    }
    for raw in observations:
        if not isinstance(raw, Mapping):
            raise ValueError("each observation must be a mapping")
        unknown = set(raw) - _OBS_KEYS
        missing = required - set(raw)
        if unknown:
            raise ValueError(f"candidate observation contains forbidden/unknown keys: {sorted(unknown)}")
        if missing:
            raise ValueError(f"candidate observation missing keys: {sorted(missing)}")
        sequence = raw["sequence_id"]
        if not isinstance(sequence, str) or not sequence:
            raise ValueError("sequence_id must be a nonempty string")
        step = raw["step"]
        if isinstance(step, bool) or not isinstance(step, int) or step < 0:
            raise ValueError("step must be a nonnegative integer")
        time_s = _finite_number(raw["time_s"], "time_s")
        if sequence in last and (step <= last[sequence][0] or time_s < last[sequence][1]):
            raise ValueError("step must increase and time_s must not decrease within a sequence")
        last[sequence] = (step, time_s)
        variance = _finite_number(raw["noise_variance"], "noise_variance")
        if variance <= 0:
            raise ValueError("noise_variance must be positive")
        pose_sigma = _finite_number(raw.get("pose_angular_sigma_rad", 0.0), "pose_angular_sigma_rad")
        if pose_sigma < 0:
            raise ValueError("pose_angular_sigma_rad must be nonnegative")
        link_valid = raw.get("link_valid", True)
        if not isinstance(link_valid, bool):
            raise ValueError("link_valid must be boolean")
        observation_id = raw["observation_id"]
        if isinstance(observation_id, bool) or not isinstance(observation_id, (str, int)):
            raise ValueError("observation_id must be a string or integer")
        yield {
            "observation_id": observation_id,
            "sequence_id": sequence,
            "step": step,
            "time_s": time_s,
            "ray_prev": _unit_ray(raw["ray_prev"], "ray_prev"),
            "ray_curr": _unit_ray(raw["ray_curr"], "ray_curr"),
            "contrast_delta": _finite_number(raw["contrast_delta"], "contrast_delta"),
            "noise_variance": variance,
            "pose_angular_sigma_rad": pose_sigma,
            "link_valid": link_valid,
            "visit_id": raw.get("visit_id"),
        }


def _metric_add(bucket: MutableMapping[str, float], error: float) -> None:
    bucket["count"] += 1
    bucket["sse"] += error * error
    bucket["sae"] += abs(error)


def _metric_finish(bucket: Mapping[str, float]) -> Dict[str, Any]:
    count = int(bucket["count"])
    return {
        "count": count,
        "sse": bucket["sse"],
        "mse": bucket["sse"] / count if count else None,
        "mae": bucket["sae"] / count if count else None,
    }


def evaluate_stream(
    observations: Iterable[Mapping[str, Any]],
    mode: str,
    config: Mapping[str, Any] | None = None,
) -> Dict[str, Any]:
    """Evaluate a causal fixed, adaptive, or dual spherical gradient stream.

    The observed contrast delta is first used as the prequential target, then as
    an estimator update.  Unknown keys—including truth fields—are rejected.
    """
    if mode not in _MODES:
        raise ValueError(f"mode must be one of {sorted(_MODES)}")
    cfg = _config(config)
    fine_width = cfg["coarse_width"] * cfg["fine_factor"]
    fine_height = cfg["coarse_height"] * cfg["fine_factor"]
    fixed: Dict[Tuple[str, int, int], _RLS2] = {}
    adaptive: Dict[str, _AdaptiveSequence] = {}
    dual: Dict[Tuple[str, int, int], _DualCell] = {}
    metrics: Dict[str, float] = {"count": 0.0, "sse": 0.0, "sae": 0.0}
    by_sequence: Dict[str, Dict[str, float]] = {}
    by_visit: Dict[Tuple[str, str], Dict[str, float]] = {}
    skipped = {"link_invalid": 0, "link_too_long": 0, "zero_displacement": 0}
    update_counts = {
        "observations_received": 0,
        "scored_observations": 0,
        "informative_updates": 0,
        "zero_displacement_scored_no_update": 0,
        "fixed_updates": 0,
        "coarse_updates": 0,
        "fine_shadow_updates": 0,
        "stable_updates": 0,
        "transient_updates": 0,
        "transient_readout_predictions": 0,
        "promotions": 0,
        "transient_timeouts": 0,
    }
    validation = {"count": 0, "coarse_sse": 0.0, "fine_sse": 0.0}
    detections: List[Dict[str, Any]] = []
    refinements: List[Dict[str, Any]] = []
    prediction_records: List[Dict[str, Any]] = []
    trace_hasher = hashlib.sha256()

    for observation in _validated_observations(observations):
        update_counts["observations_received"] += 1
        hash_record = {
            key: (list(value) if isinstance(value, tuple) else value)
            for key, value in observation.items()
        }
        trace_hasher.update(json.dumps(hash_record, sort_keys=True, separators=(",", ":")).encode("utf-8"))
        if not observation["link_valid"]:
            skipped["link_invalid"] += 1
            continue
        midpoint, displacement, angle = _link_geometry(observation["ray_prev"], observation["ray_curr"])
        if angle > cfg["max_link_angle_rad"]:
            skipped["link_too_long"] += 1
            continue
        sequence = observation["sequence_id"]
        step = observation["step"]
        value = observation["contrast_delta"]
        variance = observation["noise_variance"] + cfg["pose_noise_gain"] * observation["pose_angular_sigma_rad"] ** 2
        coarse_cell = _erp_cell(midpoint, cfg["coarse_width"], cfg["coarse_height"])
        fine_cell = _erp_cell(midpoint, fine_width, fine_height)
        prediction = 0.0
        selected_gradient = (0.0, 0.0)
        selected_model = "uninitialized"

        if displacement[0] * displacement[0] + displacement[1] * displacement[1] <= 1e-20:
            prediction_records.append(
                {
                    "observation_id": observation["observation_id"],
                    "sequence_id": sequence,
                    "step": step,
                    "visit_id": observation["visit_id"],
                    "coarse_cell": list(coarse_cell),
                    "fine_cell": list(fine_cell),
                    "selected_model": "zero_displacement_no_update",
                    "gradient_estimate": [0.0, 0.0],
                    "tangent_displacement": [0.0, 0.0],
                    "predicted_contrast": 0.0,
                    "observed_contrast": value,
                    "pre_update": True,
                }
            )
            error = value
            _metric_add(metrics, error)
            sequence_metric = by_sequence.setdefault(
                sequence, {"count": 0.0, "sse": 0.0, "sae": 0.0}
            )
            _metric_add(sequence_metric, error)
            visit_label = "<missing>" if observation["visit_id"] is None else str(observation["visit_id"])
            visit_metric = by_visit.setdefault(
                (sequence, visit_label), {"count": 0.0, "sse": 0.0, "sae": 0.0}
            )
            _metric_add(visit_metric, error)
            update_counts["scored_observations"] += 1
            update_counts["zero_displacement_scored_no_update"] += 1
            continue

        if mode == "fixed":
            key = (sequence, fine_cell[0], fine_cell[1])
            model = fixed.setdefault(key, _RLS2(cfg["ridge"]))
            selected_gradient = model.gradient()
            selected_model = "fixed_fine"
            prediction = model.predict(displacement)
            model.update(displacement, value, variance, cfg["huber_delta"])
            update_counts["fixed_updates"] += 1

        elif mode == "adaptive":
            sequence_state = adaptive.setdefault(sequence, _AdaptiveSequence())
            visit = observation["visit_id"]
            if visit is None:
                sequence_state.has_visit_ids = False
            else:
                sequence_state.begin_visit(visit)
            tile = sequence_state.coarse.setdefault(coarse_cell, _AdaptiveTile(_RLS2(cfg["ridge"])))
            child = sequence_state.fine.setdefault(fine_cell, _RLS2(cfg["ridge"]))
            child_information = sequence_state.fine_information.setdefault(fine_cell, [0.0, 0.0, 0.0])
            selected_gradient = child.gradient() if tile.refined else tile.coarse.gradient()
            selected_model = "adaptive_fine" if tile.refined else "adaptive_coarse"
            prediction = child.predict(displacement) if tile.refined else tile.coarse.predict(displacement)

            if visit is not None and sequence_state.snapshot_available:
                snap_coarse = sequence_state.snapshot_coarse.get(coarse_cell)
                snap_fine = sequence_state.snapshot_fine.get(fine_cell)
                if (
                    snap_coarse is not None
                    and snap_fine is not None
                    and snap_fine.count >= cfg["adaptive_min_child_updates"]
                ):
                    coarse_error = value - snap_coarse.predict(displacement)
                    fine_error = value - snap_fine.predict(displacement)
                    tile.validation_count += 1
                    tile.validation_coarse_sse += coarse_error * coarse_error
                    tile.validation_fine_sse += fine_error * fine_error
                    validation["count"] += 1
                    validation["coarse_sse"] += coarse_error * coarse_error
                    validation["fine_sse"] += fine_error * fine_error

            weight = 1.0 / variance
            x0, x1 = displacement
            tile.d00 += weight * x0 * x0
            tile.d01 += weight * x0 * x1
            tile.d11 += weight * x1 * x1
            child_information[0] += weight * x0 * x0
            child_information[1] += weight * x0 * x1
            child_information[2] += weight * x1 * x1
            tile.observations += 1
            tile.max_pose_sigma = max(tile.max_pose_sigma, observation["pose_angular_sigma_rad"])
            child_rank_minima = []
            for child_y in range(
                coarse_cell[1] * cfg["fine_factor"],
                (coarse_cell[1] + 1) * cfg["fine_factor"],
            ):
                for child_x in range(
                    coarse_cell[0] * cfg["fine_factor"],
                    (coarse_cell[0] + 1) * cfg["fine_factor"],
                ):
                    child_key = (child_x, child_y)
                    info = sequence_state.fine_information.get(child_key)
                    child_model = sequence_state.fine.get(child_key)
                    if info is None or child_model is None or child_model.count < cfg["adaptive_min_child_updates"]:
                        child_rank_minima = []
                        break
                    trace = info[0] + info[2]
                    disc = math.sqrt(max(0.0, (info[0] - info[2]) ** 2 + 4.0 * info[1] * info[1]))
                    child_rank_minima.append(0.5 * (trace - disc))
                if not child_rank_minima:
                    break
            fine_children_observable = (
                len(child_rank_minima) == cfg["fine_factor"] ** 2
                and min(child_rank_minima) >= cfg["adaptive_rank_min"]
            )
            if (
                not tile.refined
                and sequence_state.has_visit_ids
                and tile.observations >= cfg["adaptive_min_updates"]
                and tile.validation_count >= cfg["adaptive_min_validation"]
                and tile.rank_min() >= cfg["adaptive_rank_min"]
                and fine_children_observable
                and tile.max_pose_sigma <= cfg["adaptive_pose_sigma_max"]
                and tile.validation_fine_sse
                <= tile.validation_coarse_sse * (1.0 - cfg["adaptive_improvement"])
            ):
                tile.refined = True
                tile.refinement_step = step
                refinements.append(
                    {
                        "sequence_id": sequence,
                        "coarse_cell": list(coarse_cell),
                        "step": step,
                        "validation_count": tile.validation_count,
                        "rank_min": tile.rank_min(),
                        "fine_child_rank_min": min(child_rank_minima),
                        "coarse_sse": tile.validation_coarse_sse,
                        "fine_sse": tile.validation_fine_sse,
                    }
                )
            tile.coarse.update(displacement, value, variance, cfg["huber_delta"])
            child.update(displacement, value, variance, cfg["huber_delta"])
            update_counts["coarse_updates"] += 1
            update_counts["fine_shadow_updates"] += 1

        else:
            key = (sequence, fine_cell[0], fine_cell[1])
            cell = dual.setdefault(key, _DualCell(_RLS2(cfg["ridge"]), _RLS2(cfg["ridge"])))
            stable_prediction = cell.stable.predict(displacement)
            transient_prediction = cell.transient.predict(displacement)
            if cell.active and cell.transient.count >= cfg["dual_transient_readout_min"]:
                selected_gradient = cell.transient.gradient()
                selected_model = "dual_transient"
                prediction = transient_prediction
                update_counts["transient_readout_predictions"] += 1
            else:
                selected_gradient = cell.stable.gradient()
                selected_model = "dual_stable"
                prediction = stable_prediction
            stable_error = value - stable_prediction

            if not cell.active:
                if cell.stable.count >= cfg["dual_warmup"]:
                    normalized_error = stable_error * stable_error / variance
                    cell.score = max(0.0, cell.score + normalized_error - cfg["dual_cusum_drift"])
                if cell.score >= cfg["dual_change_threshold"]:
                    cell.active = True
                    cell.active_updates = 0
                    cell.start_step = step
                    cell.transient = _RLS2(cfg["ridge"])
                    cell.d00 = cell.d01 = cell.d11 = 0.0
                    cell.stable_errors.clear()
                    cell.transient_errors.clear()
                    cell.active_visits.clear()
                    detections.append(
                        {
                            "sequence_id": sequence,
                            "observation_id": observation["observation_id"],
                            "step": step,
                            "fine_cell": list(fine_cell),
                            "kind": "enter_transient",
                        }
                    )
                else:
                    cell.stable.update(displacement, value, variance, cfg["huber_delta"])
                    update_counts["stable_updates"] += 1

            if cell.active:
                if observation["visit_id"] is not None:
                    cell.active_visits.add(str(observation["visit_id"]))
                transient_prediction = cell.transient.predict(displacement)
                transient_error = value - transient_prediction
                cell.stable_errors.append(stable_error * stable_error)
                cell.transient_errors.append(transient_error * transient_error)
                while len(cell.stable_errors) > cfg["dual_confirm_window"]:
                    cell.stable_errors.popleft()
                    cell.transient_errors.popleft()
                weight = 1.0 / variance
                x0, x1 = displacement
                cell.d00 += weight * x0 * x0
                cell.d01 += weight * x0 * x1
                cell.d11 += weight * x1 * x1
                cell.transient.update(displacement, value, variance, cfg["huber_delta"])
                cell.active_updates += 1
                update_counts["transient_updates"] += 1
                if (
                    len(cell.stable_errors) >= cfg["dual_confirm_window"]
                    and len(cell.active_visits) >= cfg["dual_min_confirm_visits"]
                    and cell.rank_min() >= cfg["dual_rank_min"]
                    and sum(cell.transient_errors)
                    <= sum(cell.stable_errors) * (1.0 - cfg["dual_confirm_margin"])
                ):
                    cell.stable = cell.transient.copy()
                    cell.transient = _RLS2(cfg["ridge"])
                    cell.active = False
                    cell.score = 0.0
                    update_counts["promotions"] += 1
                    detections.append(
                        {
                            "sequence_id": sequence,
                            "observation_id": observation["observation_id"],
                            "step": step,
                            "fine_cell": list(fine_cell),
                            "kind": "promote_transient",
                            "detection_step": cell.start_step,
                        }
                    )
                elif cell.active_updates >= cfg["dual_max_active"]:
                    cell.active = False
                    cell.score = 0.0
                    cell.transient = _RLS2(cfg["ridge"])
                    update_counts["transient_timeouts"] += 1

        error = value - prediction
        prediction_records.append(
            {
                "observation_id": observation["observation_id"],
                "sequence_id": sequence,
                "step": step,
                "visit_id": observation["visit_id"],
                "coarse_cell": list(coarse_cell),
                "fine_cell": list(fine_cell),
                "selected_model": selected_model,
                "gradient_estimate": [selected_gradient[0], selected_gradient[1]],
                "tangent_displacement": [displacement[0], displacement[1]],
                "predicted_contrast": prediction,
                "observed_contrast": value,
                "pre_update": True,
            }
        )
        _metric_add(metrics, error)
        sequence_metric = by_sequence.setdefault(sequence, {"count": 0.0, "sse": 0.0, "sae": 0.0})
        _metric_add(sequence_metric, error)
        visit_label = "<missing>" if observation["visit_id"] is None else str(observation["visit_id"])
        visit_metric = by_visit.setdefault((sequence, visit_label), {"count": 0.0, "sse": 0.0, "sae": 0.0})
        _metric_add(visit_metric, error)
        update_counts["scored_observations"] += 1
        update_counts["informative_updates"] += 1

    if mode == "fixed":
        scalar_count = len(fixed) * 6
        metadata_count = len(fixed) * 2
        snapshot_scalars = 0
        window_scalars = 0
    elif mode == "adaptive":
        coarse_models = sum(len(state.coarse) for state in adaptive.values())
        fine_models = sum(len(state.fine) for state in adaptive.values())
        snapshots = sum(len(state.snapshot_coarse) + len(state.snapshot_fine) for state in adaptive.values())
        scalar_count = coarse_models * 15 + fine_models * 9
        metadata_count = coarse_models * 5 + fine_models * 2
        snapshot_scalars = snapshots * 6
        window_scalars = 0
    else:
        scalar_count = len(dual) * 20
        metadata_count = len(dual) * 8
        snapshot_scalars = 0
        window_scalars = len(dual) * 2 * cfg["dual_confirm_window"]

    dense_fine_cells = fine_width * fine_height
    dense_coarse_cells = cfg["coarse_width"] * cfg["coarse_height"]
    if mode == "fixed":
        dense_scalars = dense_fine_cells * 6
        dense_metadata = dense_fine_cells * 2
    elif mode == "adaptive":
        dense_scalars = dense_coarse_cells * 21 + dense_fine_cells * 15
        dense_metadata = dense_coarse_cells * 5 + dense_fine_cells * 2
    else:
        dense_scalars = dense_fine_cells * (20 + 2 * cfg["dual_confirm_window"])
        dense_metadata = dense_fine_cells * 8

    validation_result = {
        "count": validation["count"],
        "coarse_sse": validation["coarse_sse"],
        "fine_sse": validation["fine_sse"],
        "fine_improvement_fraction": (
            (validation["coarse_sse"] - validation["fine_sse"]) / validation["coarse_sse"]
            if validation["coarse_sse"] > 0
            else None
        ),
        "contract": "snapshot-before-later-visit; scored before current observation update",
    }
    return {
        "schema_version": SCHEMA_VERSION,
        "mode": mode,
        "config": cfg,
        "metrics": _metric_finish(metrics),
        "prequential_by_sequence": {
            key: _metric_finish(value) for key, value in sorted(by_sequence.items())
        },
        "prequential_by_visit": [
            {"sequence_id": key[0], "visit_id": key[1], **_metric_finish(value)}
            for key, value in sorted(by_visit.items())
        ],
        "adaptive_validation": validation_result,
        "refinement": {
            "count": len(refinements),
            "events": refinements,
            "requires_explicit_visit_id": True,
        },
        "detections": detections,
        "prediction_records": prediction_records,
        "skipped": skipped,
        "update_counts": update_counts,
        "state_cost": {
            "persistent_scalar_count": scalar_count,
            "persistent_metadata_count": metadata_count,
            "validation_snapshot_scalar_count": snapshot_scalars,
            "dual_error_window_scalar_count": window_scalars,
            "estimated_bytes_assuming_8byte_scalars_and_metadata": 8
            * (scalar_count + metadata_count + snapshot_scalars + window_scalars),
            "configured_dense_capacity": {
                "fine_cells": dense_fine_cells,
                "coarse_cells": dense_coarse_cells if mode == "adaptive" else 0,
                "scalars_including_inactive_fine_shadow_and_windows": dense_scalars,
                "metadata_fields": dense_metadata,
                "estimated_bytes_assuming_8byte_scalars_and_metadata": 8
                * (dense_scalars + dense_metadata),
            },
            "note": "software structural estimate; dense capacity charges inactive fine/shadow state; not RTL/PPA",
        },
        "trace_hash": trace_hasher.hexdigest(),
        "truth_fields_consumed": False,
        "claim_scope": "CAUSAL_PYTHON_CONTRAST_LINK_REFERENCE_ONLY",
    }


__all__ = ["evaluate_stream", "SCHEMA_VERSION"]
