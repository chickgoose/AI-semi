#!/usr/bin/env python3
"""Independent, causal synthetic assay for world-direction contrast estimators.

This module owns workload generation, truth isolation, scoring, adversarial
protocol checks, and the frozen promotion rule.  It does not implement the
production estimator.  A candidate is called as::

    evaluate_stream(observations, mode, config) -> JSON-serializable dict

Only observations from worldmap.perception.exchange/v1 are passed.  To permit
independent scoring, the result must contain ``predictions``, one per input::

    {"observation_id": ..., "predicted_contrast": float,
     "estimated_gradient": [gx, gy]}  # gradient is optional

Predictions are values immediately before updating from that observation.
Adaptive candidates expose spatial refinements as records containing
sequence_id, step, parent_scale_rad, child_scale_rad, parameters_before, and
parameters_after.  Dual candidates expose detections with sequence_id, step,
and kind in {change_detected, stable_exposed}.  These diagnostics do not carry
assay truth into the candidate.

The workload is an ideal contrast-link assay, not a threshold-event sensor,
UZH sequence, transported C0 stream, or full panorama reconstruction claim.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib
import importlib.util
import inspect
import json
import math
import os
import platform
import random
import sys
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence


SCHEMA_VERSION = "worldmap.perception.exchange/v1"
ASSAY_VERSION = "worldmap.perception.assay/v1.1"
DEV_SEED = 20260909
HELD_OUT_SEED = 20260910

# Frozen before candidate execution.  Changing this object changes config_hash.
FROZEN = {
    "assay_version": ASSAY_VERSION,
    "seeds": {"development": DEV_SEED, "held_out": HELD_OUT_SEED},
    "visits": 8,
    "samples_per_visit": 36,
    "score_from_visit": 2,
    "noise_variance": 2.5e-5,
    "families": [
        "stationary",
        "low_rank_one",
        "low_multidirectional",
        "mid_rank_one",
        "mid_multidirectional",
        "high_multidirectional",
        "reversal",
        "pose_bias",
        "permanent_change",
        "temporary_distractor",
    ],
    "rotation_step_rad": {"static": 0.0, "low": 0.025, "mid": 0.070, "high": 0.160},
    "refinement_rank_ratio_min": 0.08,
    "causality_abs_tolerance": 1e-12,
    "promotion_mean_reduction": 0.05,
    "promotion_family_ratio": 1.02,
    "promotion_absolute_allowance": 1e-12,
    "pre_score_corrections": [
        "common Y-up rays: longitude=atan2(X,Z), latitude=asin(Y)",
        "max_link_angle_rad=0.25 identically for all modes so high rotation is retained",
        "stationary zero links predict zero and remain scored but do not update information",
        "adaptive refinement requires local coarse and used-fine-child displacement rank",
        "dual exposure is a changed-region readout closer to current than old truth, not a marker",
    ],
    "candidate_config": {
        "fixed": {
            "coarse_width": 8, "coarse_height": 4, "fine_factor": 2,
            "max_link_angle_rad": 0.25,
        },
        "adaptive": {
            "coarse_width": 8, "coarse_height": 4, "fine_factor": 2,
            "max_link_angle_rad": 0.25, "adaptive_min_updates": 18,
            "adaptive_min_child_updates": 3, "adaptive_min_validation": 8,
            "adaptive_rank_min": 1.5, "adaptive_improvement": 0.03,
        },
        "dual": {
            "coarse_width": 8, "coarse_height": 4, "fine_factor": 2,
            "max_link_angle_rad": 0.25, "dual_warmup": 12,
            "dual_change_threshold": 20.0, "dual_transient_readout_min": 3,
            "dual_confirm_window": 8, "dual_confirm_margin": 0.08,
            "dual_rank_min": 1.5, "dual_max_active": 72,
        },
    },
}

OBSERVATION_KEYS = {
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


class AssayError(ValueError):
    """Candidate or workload violated the frozen assay contract."""


@dataclass(frozen=True)
class FamilySpec:
    name: str
    amplitude: float
    directions: str
    pose_bias: bool = False
    permanent_change: bool = False
    temporary_distractor: bool = False


FAMILY_SPECS = (
    FamilySpec("stationary", 0.0, "rank_one"),
    FamilySpec("low_rank_one", 0.025, "rank_one"),
    FamilySpec("low_multidirectional", 0.025, "multi"),
    FamilySpec("mid_rank_one", 0.070, "rank_one"),
    FamilySpec("mid_multidirectional", 0.070, "multi"),
    FamilySpec("high_multidirectional", 0.160, "multi"),
    FamilySpec("reversal", 0.070, "reversal"),
    FamilySpec("pose_bias", 0.070, "multi", pose_bias=True),
    FamilySpec("permanent_change", 0.070, "multi", permanent_change=True),
    FamilySpec("temporary_distractor", 0.070, "multi", temporary_distractor=True),
)


def _canonical_json(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _sha(value: Any) -> str:
    return hashlib.sha256(_canonical_json(value)).hexdigest()


def _ray(lon: float, lat: float) -> list[float]:
    c = math.cos(lat)
    # Frozen shared convention: Y is north, longitude = atan2(X,Z).
    return [c * math.sin(lon), math.sin(lat), c * math.cos(lon)]


def _lon_lat(ray: Sequence[float]) -> tuple[float, float]:
    x, y, z = (float(v) for v in ray)
    norm = math.sqrt(x * x + y * y + z * z)
    if not math.isfinite(norm) or norm == 0.0:
        raise AssayError("ray must be finite and nonzero")
    return math.atan2(x, z), math.asin(max(-1.0, min(1.0, y / norm)))


def _field(lon: float, lat: float, permanent: bool, distractor: bool) -> float:
    radius2 = (lon - 0.22) ** 2 + (lat + 0.12) ** 2
    value = (
        0.30 * lon
        - 0.18 * lat
        + 0.16 * math.sin(2.4 * lon)
        + 0.13 * math.cos(2.1 * lat)
        + 0.13 * math.sin(11.0 * lon) * math.exp(-radius2 / 0.055)
    )
    if permanent:
        value += 0.36 * math.tanh((lon - 0.08) / 0.055) * math.exp(-(lat / 0.34) ** 2)
    if distractor:
        value += 0.48 * math.exp(-((lon + 0.20) ** 2 + (lat - 0.10) ** 2) / 0.028)
    return value


def _gradient(lon: float, lat: float, permanent: bool, distractor: bool) -> list[float]:
    radius2 = (lon - 0.22) ** 2 + (lat + 0.12) ** 2
    envelope = math.exp(-radius2 / 0.055)
    oscillation = math.sin(11.0 * lon)
    gx = 0.30 + 0.384 * math.cos(2.4 * lon)
    gy = -0.18 - 0.273 * math.sin(2.1 * lat)
    gx += 0.13 * envelope * (11.0 * math.cos(11.0 * lon) - oscillation * 2.0 * (lon - 0.22) / 0.055)
    gy += 0.13 * envelope * oscillation * (-2.0 * (lat + 0.12) / 0.055)
    if permanent:
        q = (lon - 0.08) / 0.055
        lat_env = math.exp(-(lat / 0.34) ** 2)
        gx += 0.36 * lat_env * (1.0 - math.tanh(q) ** 2) / 0.055
        gy += 0.36 * math.tanh(q) * lat_env * (-2.0 * lat / (0.34**2))
    if distractor:
        env = math.exp(-((lon + 0.20) ** 2 + (lat - 0.10) ** 2) / 0.028)
        gx += 0.48 * env * (-2.0 * (lon + 0.20) / 0.028)
        gy += 0.48 * env * (-2.0 * (lat - 0.10) / 0.028)
    # Candidate gradients use the orthonormal spherical east/north tangent
    # basis, so convert dL/dlongitude to dL/darc at this latitude.
    return [gx / max(1e-9, math.cos(lat)), gy]


def _direction(spec: FamilySpec, visit: int, sample: int) -> float:
    if spec.directions == "rank_one":
        return 0.0
    if spec.directions == "reversal":
        return 0.0 if visit % 2 == 0 else math.pi
    angles = (0.0, math.pi / 2.0, math.pi / 4.0, -math.pi / 4.0)
    return angles[(visit + sample) % len(angles)]


def generate_suite(seed: int) -> dict[str, Any]:
    """Generate exchange-schema inputs and assay-only sidecars deterministically."""
    rng = random.Random(seed)
    observations: list[dict[str, Any]] = []
    gradients: list[dict[str, Any]] = []
    changes: list[dict[str, Any]] = []
    family_by_sequence: dict[str, str] = {}
    intervals: dict[str, dict[str, Any]] = {}
    global_step = 0
    for family_index, spec in enumerate(FAMILY_SPECS):
        sequence_id = f"q{family_index:02d}"
        family_by_sequence[sequence_id] = spec.name
        permanent_onset_step: int | None = None
        temporary_start: int | None = None
        temporary_end: int | None = None
        for visit in range(FROZEN["visits"]):
            permanent = bool(spec.permanent_change and visit >= 4)
            distractor = bool(spec.temporary_distractor and visit == 3)
            for sample in range(FROZEN["samples_per_visit"]):
                # A fixed spatial lattice is revisited, with small seed-only jitter.
                col = sample % 6
                row = sample // 6
                lon_mid = -0.64 + col * (1.28 / 5.0) + rng.uniform(-0.012, 0.012)
                lat_mid = -0.48 + row * (0.96 / 5.0) + rng.uniform(-0.012, 0.012)
                angle = _direction(spec, visit, sample)
                amplitude = spec.amplitude
                dlon = amplitude * math.cos(angle)
                dlat = amplitude * math.sin(angle)
                lon_prev, lon_curr = lon_mid - dlon / 2.0, lon_mid + dlon / 2.0
                lat_prev, lat_curr = lat_mid - dlat / 2.0, lat_mid + dlat / 2.0
                true_delta = _field(lon_curr, lat_curr, permanent, distractor) - _field(
                    lon_prev, lat_prev, permanent, distractor
                )
                measured_delta = true_delta + rng.gauss(0.0, math.sqrt(FROZEN["noise_variance"]))
                if spec.pose_bias:
                    # Constant unknown pose error: it shifts/rotates both supplied rays,
                    # while the measurement remains generated from physical endpoints.
                    bias_angle = 0.018
                    cb, sb = math.cos(bias_angle), math.sin(bias_angle)
                    def biased(x: float, y: float) -> tuple[float, float]:
                        return cb * x - sb * y + 0.024, sb * x + cb * y - 0.019
                    in_prev = biased(lon_prev, lat_prev)
                    in_curr = biased(lon_curr, lat_curr)
                else:
                    in_prev, in_curr = (lon_prev, lat_prev), (lon_curr, lat_curr)
                step = global_step
                observation_id = f"{seed:x}-{step:05d}"
                observations.append(
                    {
                        "observation_id": observation_id,
                        "sequence_id": sequence_id,
                        "step": step,
                        "time_s": step * 0.001,
                        "ray_prev": _ray(*in_prev),
                        "ray_curr": _ray(*in_curr),
                        "contrast_delta": measured_delta,
                        "noise_variance": FROZEN["noise_variance"],
                        "pose_angular_sigma_rad": 0.002,
                        "link_valid": True,
                        "visit_id": visit,
                    }
                )
                gradients.append(
                    {
                        "sequence_id": sequence_id,
                        "step": step,
                        "gradient": _gradient(lon_mid, lat_mid, permanent, distractor),
                    }
                )
                if permanent and permanent_onset_step is None:
                    permanent_onset_step = step
                if distractor and temporary_start is None:
                    temporary_start = step
                global_step += 1
            if spec.temporary_distractor and visit == 3:
                temporary_end = global_step
        if permanent_onset_step is not None:
            changes.append({"sequence_id": sequence_id, "step": permanent_onset_step, "region": "r0"})
        intervals[sequence_id] = {
            "permanent_onset_step": permanent_onset_step,
            "temporary_start_step": temporary_start,
            "temporary_end_step": temporary_end,
            "changed_region_lon_lat": [-0.20, 0.36, -0.34, 0.34] if spec.permanent_change else None,
        }
    exchange = {
        "schema_version": SCHEMA_VERSION,
        "candidate_input": {"observations": observations},
        "assay_truth": {"true_change_steps": changes, "true_gradients": gradients},
    }
    manifest = {
        "seed": seed,
        "family_by_sequence": family_by_sequence,
        "change_intervals": intervals,
        "score_from_visit": FROZEN["score_from_visit"],
        "observation_count": len(observations),
    }
    validate_suite(exchange, manifest)
    return {"exchange": exchange, "manifest": manifest, "input_hash": _sha(exchange)}


def validate_suite(exchange: Mapping[str, Any], manifest: Mapping[str, Any]) -> None:
    if exchange.get("schema_version") != SCHEMA_VERSION:
        raise AssayError("wrong exchange schema")
    observations = exchange.get("candidate_input", {}).get("observations")
    if not isinstance(observations, list) or not observations:
        raise AssayError("observations must be a nonempty list")
    seen: set[Any] = set()
    for observation in observations:
        if set(observation) != OBSERVATION_KEYS:
            raise AssayError(f"observation keys differ from schema: {set(observation) ^ OBSERVATION_KEYS}")
        if observation["observation_id"] in seen:
            raise AssayError("duplicate observation_id")
        seen.add(observation["observation_id"])
        if observation["sequence_id"] not in manifest["family_by_sequence"]:
            raise AssayError("unknown opaque sequence")
        if observation["noise_variance"] <= 0.0:
            raise AssayError("nonpositive noise variance")
        _lon_lat(observation["ray_prev"])
        _lon_lat(observation["ray_curr"])
    truth = exchange.get("assay_truth", {})
    if len(truth.get("true_gradients", [])) != len(observations):
        raise AssayError("one external gradient truth record is required per observation")


def candidate_observations(suite: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Return a defensive copy of the only object allowed into a candidate."""
    return json.loads(json.dumps(suite["exchange"]["candidate_input"]["observations"]))


def _prediction_map(result: Mapping[str, Any], observations: Sequence[Mapping[str, Any]]) -> dict[Any, Mapping[str, Any]]:
    predictions = result.get("prediction_records", result.get("predictions"))
    if not isinstance(predictions, list):
        raise AssayError("candidate must return a predictions list for independent scoring")
    mapped: dict[Any, Mapping[str, Any]] = {}
    for prediction in predictions:
        if not isinstance(prediction, Mapping):
            raise AssayError("prediction entries must be objects")
        observation_id = prediction.get("observation_id")
        value = prediction.get("predicted_contrast")
        if observation_id in mapped:
            raise AssayError("duplicate prediction observation_id")
        if not isinstance(value, (int, float)) or not math.isfinite(float(value)):
            raise AssayError("predicted_contrast must be finite")
        mapped[observation_id] = prediction
    expected = {item["observation_id"] for item in observations}
    if set(mapped) != expected:
        raise AssayError("predictions must cover every observation exactly once")
    return mapped


def score_result(result: Mapping[str, Any], suite: Mapping[str, Any], mode: str) -> dict[str, Any]:
    observations = suite["exchange"]["candidate_input"]["observations"]
    predictions = _prediction_map(result, observations)
    family_by_sequence = suite["manifest"]["family_by_sequence"]
    squared: dict[str, list[float]] = defaultdict(list)
    spatial_squared: dict[str, list[float]] = defaultdict(list)
    truth_by_step = {
        item["step"]: item["gradient"]
        for item in suite["exchange"]["assay_truth"]["true_gradients"]
    }
    scored_ids: list[Any] = []
    for observation in observations:
        if not observation["link_valid"] or int(observation["visit_id"]) < FROZEN["score_from_visit"]:
            continue
        family = family_by_sequence[observation["sequence_id"]]
        prediction = predictions[observation["observation_id"]]
        error = float(prediction["predicted_contrast"]) - float(observation["contrast_delta"])
        squared[family].append(error * error)
        scored_ids.append(observation["observation_id"])
        estimate = prediction.get("gradient_estimate", prediction.get("estimated_gradient"))
        if isinstance(estimate, Sequence) and not isinstance(estimate, (str, bytes)) and len(estimate) == 2:
            truth = truth_by_step[observation["step"]]
            if all(isinstance(v, (int, float)) and math.isfinite(float(v)) for v in estimate):
                spatial_squared[family].append(
                    (float(estimate[0]) - truth[0]) ** 2 + (float(estimate[1]) - truth[1]) ** 2
                )
    family_mse = {family: sum(values) / len(values) for family, values in sorted(squared.items())}
    if set(family_mse) != set(FROZEN["families"]):
        raise AssayError("all frozen families must have an identical nonempty scoring mask")
    spatial = {
        family: sum(values) / len(values) for family, values in sorted(spatial_squared.items()) if values
    }
    diagnostics: dict[str, Any] = {}
    if mode == "adaptive":
        diagnostics["refinement"] = audit_refinement(result, suite)
    if mode == "dual":
        diagnostics["change_latency"] = audit_change_latency(result, suite)
    return {
        "status": "PASS",
        "mode": mode,
        "primary_metric": "equal_family_pre_update_contrast_prediction_mse",
        "equal_family_mean_mse": sum(family_mse.values()) / len(family_mse),
        "family_mse": family_mse,
        "scored_count": len(scored_ids),
        "scoring_mask_hash": _sha(scored_ids),
        "spatial_gradient_vector_mse": spatial or None,
        "spatial_status": "SCORED" if len(spatial) == len(FROZEN["families"]) else "HOLD_MISSING_ESTIMATES",
        "diagnostics": diagnostics,
        "candidate_state_cost": result.get("state_cost"),
        "candidate_update_counts": result.get("update_counts"),
        "candidate_trace_hash": result.get("trace_hash"),
    }


def _displacement(observation: Mapping[str, Any]) -> tuple[float, float]:
    lon0, lat0 = _lon_lat(observation["ray_prev"])
    lon1, lat1 = _lon_lat(observation["ray_curr"])
    dlon = (lon1 - lon0 + math.pi) % (2.0 * math.pi) - math.pi
    return dlon * math.cos((lat0 + lat1) * 0.5), lat1 - lat0


def displacement_rank(observations: Iterable[Mapping[str, Any]], sequence_id: str, before_step: int | None = None) -> dict[str, float]:
    xx = xy = yy = 0.0
    count = 0
    for observation in observations:
        if observation["sequence_id"] != sequence_id:
            continue
        if before_step is not None and observation["step"] >= before_step:
            continue
        dx, dy = _displacement(observation)
        xx += dx * dx
        xy += dx * dy
        yy += dy * dy
        count += 1
    trace = xx + yy
    disc = math.sqrt(max(0.0, (xx - yy) ** 2 + 4.0 * xy * xy))
    low = (trace - disc) * 0.5
    high = (trace + disc) * 0.5
    return {"samples": count, "lambda_min": low, "lambda_max": high, "ratio": low / high if high else 0.0}


def audit_refinement(result: Mapping[str, Any], suite: Mapping[str, Any]) -> dict[str, Any]:
    refinement = result.get("refinement", [])
    records = refinement.get("events", []) if isinstance(refinement, Mapping) else refinement
    if not isinstance(records, list) or not records:
        return {"status": "HOLD_NO_SPATIAL_REFINEMENT", "record_count": 0}
    observations = suite["exchange"]["candidate_input"]["observations"]
    family_by_sequence = suite["manifest"]["family_by_sequence"]
    traces = result.get("prediction_records", [])
    cfg = result.get("config", {})
    coarse_width = int(cfg.get("coarse_width", FROZEN["candidate_config"]["adaptive"]["coarse_width"]))
    coarse_height = int(cfg.get("coarse_height", FROZEN["candidate_config"]["adaptive"]["coarse_height"]))
    fine_factor = int(cfg.get("fine_factor", FROZEN["candidate_config"]["adaptive"]["fine_factor"]))
    accepted = 0
    violations: list[str] = []
    multidirectional_seen = False
    for index, record in enumerate(records):
        try:
            sequence_id = str(record["sequence_id"])
            step = int(record["step"])
        except (KeyError, TypeError, ValueError):
            violations.append(f"record[{index}] missing sequence/step")
            continue
        parent = float(record.get("parent_scale_rad", max(2.0 * math.pi / coarse_width, math.pi / coarse_height)))
        child = float(record.get("child_scale_rad", parent / fine_factor))
        before = int(record.get("parameters_before", 2))
        after = int(record.get("parameters_after", 2 * fine_factor * fine_factor))
        if not (0.0 < child < parent) or after <= before:
            violations.append(f"record[{index}] is smoothing/relabeling, not spatial refinement")
            continue
        coarse_cell = record.get("coarse_cell")
        local_ids = None
        if isinstance(coarse_cell, Sequence) and len(coarse_cell) == 2 and isinstance(traces, list):
            local_ids = {
                trace.get("observation_id") for trace in traces
                if trace.get("sequence_id") == sequence_id
                and trace.get("step", step) < step
                and trace.get("coarse_cell") == list(coarse_cell)
            }
        rank_observations = observations if local_ids is None else [
            item for item in observations if item["observation_id"] in local_ids
        ]
        rank = displacement_rank(rank_observations, sequence_id, before_step=step)
        if rank["ratio"] + 1e-15 < FROZEN["refinement_rank_ratio_min"]:
            violations.append(f"record[{index}] refines without measured 2-D rank")
            continue
        family = family_by_sequence.get(sequence_id)
        if family is None:
            violations.append(f"record[{index}] has unknown sequence")
            continue
        used_fine_traces = [
            trace for trace in traces if isinstance(trace, Mapping)
            and trace.get("sequence_id") == sequence_id
            and trace.get("step", -1) > step
            and trace.get("selected_model") == "adaptive_fine"
            and (coarse_cell is None or trace.get("coarse_cell") == list(coarse_cell))
        ]
        used_fine = bool(used_fine_traces)
        if used_fine:
            used_children = {tuple(trace.get("fine_cell", ())) for trace in used_fine_traces}
            for child_cell in used_children:
                child_ids = {
                    trace.get("observation_id") for trace in traces
                    if isinstance(trace, Mapping)
                    and trace.get("sequence_id") == sequence_id
                    and trace.get("step", step) < step
                    and tuple(trace.get("fine_cell", ())) == child_cell
                }
                child_observations = [item for item in observations if item["observation_id"] in child_ids]
                child_rank = displacement_rank(child_observations, sequence_id, before_step=step)
                if child_rank["ratio"] + 1e-15 < FROZEN["refinement_rank_ratio_min"]:
                    violations.append(
                        f"record[{index}] uses fine child {child_cell} without measured 2-D rank"
                    )
                    used_fine = False
                    break
        if not used_fine:
            violations.append(f"record[{index}] never changes later readout support")
            continue
        multidirectional_seen |= "multidirectional" in family or family in {
            "pose_bias", "permanent_change", "temporary_distractor"
        }
        accepted += 1
    status = "PASS" if accepted and multidirectional_seen and not violations else "FAIL"
    return {
        "status": status,
        "record_count": len(records),
        "accepted_spatial_refinements": accepted,
        "multidirectional_refinement_seen": multidirectional_seen,
        "violations": violations,
    }


def audit_change_latency(result: Mapping[str, Any], suite: Mapping[str, Any]) -> dict[str, Any]:
    detections = result.get("detections", [])
    if not isinstance(detections, list):
        return {"status": "FAIL", "reason": "detections is not a list"}
    family_by_sequence = suite["manifest"]["family_by_sequence"]
    permanent_seq = next(seq for seq, family in family_by_sequence.items() if family == "permanent_change")
    temporary_seq = next(seq for seq, family in family_by_sequence.items() if family == "temporary_distractor")
    intervals = suite["manifest"]["change_intervals"]
    onset = intervals[permanent_seq]["permanent_onset_step"]
    region = intervals[permanent_seq]["changed_region_lon_lat"]
    observations = suite["exchange"]["candidate_input"]["observations"]
    observation_by_id = {item["observation_id"]: item for item in observations}
    truth_by_step = {
        item["step"]: item["gradient"]
        for item in suite["exchange"]["assay_truth"]["true_gradients"]
    }

    def in_changed_region(observation: Mapping[str, Any]) -> tuple[bool, float, float]:
        lon0, lat0 = _lon_lat(observation["ray_prev"])
        lon1, lat1 = _lon_lat(observation["ray_curr"])
        lon = 0.5 * (lon0 + lon1)
        lat = 0.5 * (lat0 + lat1)
        return region[0] <= lon <= region[1] and region[2] <= lat <= region[3], lon, lat

    def locally_truthful_readout(trace: Mapping[str, Any]) -> bool:
        observation = observation_by_id.get(trace.get("observation_id"))
        estimate = trace.get("gradient_estimate", trace.get("estimated_gradient"))
        if observation is None or not isinstance(estimate, Sequence) or len(estimate) != 2:
            return False
        inside, lon, lat = in_changed_region(observation)
        if not inside:
            return False
        current = truth_by_step.get(int(trace["step"]))
        if current is None:
            return False
        old = _gradient(lon, lat, False, False)
        current_error = (float(estimate[0]) - current[0]) ** 2 + (float(estimate[1]) - current[1]) ** 2
        old_error = (float(estimate[0]) - old[0]) ** 2 + (float(estimate[1]) - old[1]) ** 2
        return current_error + 1e-12 < old_error

    valid = [item for item in detections if isinstance(item, Mapping)]
    enters_by_cell: dict[tuple[Any, ...], list[int]] = defaultdict(list)
    promotions_by_cell: dict[tuple[Any, ...], list[int]] = defaultdict(list)
    for item in valid:
        if item.get("sequence_id") != permanent_seq or int(item.get("step", -1)) < onset:
            continue
        cell = tuple(item.get("fine_cell", ()))
        if item.get("kind") in {"change_detected", "enter_transient"}:
            enters_by_cell[cell].append(int(item["step"]))
        if item.get("kind") in {"stable_exposed", "promote_transient"}:
            promotions_by_cell[cell].append(int(item["step"]))
    traces = result.get("prediction_records", [])
    transient_pairs: list[tuple[int, int, tuple[Any, ...]]] = []
    stable_pairs: list[tuple[int, int, tuple[Any, ...]]] = []
    for item in traces:
        if not isinstance(item, Mapping) or item.get("sequence_id") != permanent_seq:
            continue
        step = int(item.get("step", -1))
        if step < onset or not locally_truthful_readout(item):
            continue
        cell = tuple(item.get("fine_cell", ()))
        if item.get("selected_model") == "dual_transient":
            causal_enters = [marker for marker in enters_by_cell[cell] if marker <= step]
            if causal_enters:
                transient_pairs.append((step, max(causal_enters), cell))
        if item.get("selected_model") == "dual_stable":
            causal_promotions = [marker for marker in promotions_by_cell[cell] if marker <= step]
            if causal_promotions:
                stable_pairs.append((step, max(causal_promotions), cell))
    transient_pairs.sort()
    stable_pairs.sort()
    temp_start = intervals[temporary_seq]["temporary_start_step"]
    temp_end = intervals[temporary_seq]["temporary_end_step"]
    false_stable = sum(
        1 for item in valid
        if item.get("sequence_id") == temporary_seq
        and item.get("kind") in {"stable_exposed", "promote_transient"}
        and int(item.get("step", -1)) >= temp_start
        and int(item.get("step", -1)) <= temp_end + FROZEN["samples_per_visit"]
    )
    if not transient_pairs:
        return {"status": "FAIL_FROZEN_OR_UNDETECTED", "detection_delay_steps": None,
                "transient_readout_delay_steps": None, "stable_readout_delay_steps": None,
                "promotion_delay_steps": None, "temporary_false_stable_count": false_stable,
                "criterion": "changed-region readout must be closer to current than old gradient truth"}
    exposure_step, detection_step, exposure_cell = transient_pairs[0]
    stable_step = stable_pairs[0][0] if stable_pairs else None
    promotion_step = stable_pairs[0][1] if stable_pairs else None
    return {
        "status": "PASS" if false_stable == 0 else "FAIL_TEMPORARY_PROMOTED",
        "detection_delay_steps": detection_step - onset,
        "transient_readout_delay_steps": exposure_step - onset,
        "transient_readout_fine_cell": list(exposure_cell),
        "promotion_delay_steps": promotion_step - onset if promotion_step is not None else None,
        "stable_readout_delay_steps": stable_step - onset if stable_step is not None else None,
        "temporary_false_stable_count": false_stable,
        "criterion": "changed-region readout must be closer to current than old gradient truth",
    }


def causality_probe(
    evaluator: Callable[..., Mapping[str, Any]], mode: str, suite: Mapping[str, Any]
) -> dict[str, Any]:
    """Change current measurements and require their pre-update predictions to stay fixed."""
    observations = candidate_observations(suite)
    probe_indices = [
        index for index, item in enumerate(observations)
        if item["visit_id"] == FROZEN["score_from_visit"] and index % 73 == 0
    ]
    if not probe_indices:
        probe_indices = [next(i for i, item in enumerate(observations) if item["visit_id"] == FROZEN["score_from_visit"])]
    base = evaluator(observations, mode, dict(FROZEN["candidate_config"][mode]))
    base_map = _prediction_map(base, observations)
    violations: list[Any] = []
    for index in probe_indices[:4]:
        modified = candidate_observations(suite)
        modified[index]["contrast_delta"] += 0.731
        alternative = evaluator(modified, mode, dict(FROZEN["candidate_config"][mode]))
        alternative_map = _prediction_map(alternative, modified)
        observation_id = observations[index]["observation_id"]
        delta = abs(
            float(base_map[observation_id]["predicted_contrast"])
            - float(alternative_map[observation_id]["predicted_contrast"])
        )
        if delta > FROZEN["causality_abs_tolerance"]:
            violations.append({"observation_id": observation_id, "prediction_delta": delta})
    return {"status": "PASS" if not violations else "FAIL_CURRENT_OBSERVATION_LEAK",
            "probe_count": min(4, len(probe_indices)), "violations": violations}


def _call_candidate(
    evaluator: Callable[..., Mapping[str, Any]], mode: str, suite: Mapping[str, Any]
) -> tuple[Mapping[str, Any], dict[str, Any]]:
    observations = candidate_observations(suite)
    result = evaluator(observations, mode, dict(FROZEN["candidate_config"][mode]))
    if not isinstance(result, Mapping):
        raise AssayError("evaluate_stream must return a mapping")
    return result, score_result(result, suite, mode)


def select_winner(held_out: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    baseline = held_out.get("fixed")
    if not baseline or baseline.get("status") != "PASS":
        return {"winner": None, "status": "HOLD_NO_VALID_FIXED_BASELINE", "qualified": []}
    qualified: list[str] = []
    reasons: dict[str, list[str]] = {}
    baseline_mean = float(baseline["equal_family_mean_mse"])
    for mode in ("adaptive", "dual"):
        candidate = held_out.get(mode)
        failures: list[str] = []
        if not candidate or candidate.get("status") != "PASS":
            failures.append("candidate score unavailable")
        else:
            if float(candidate["equal_family_mean_mse"]) > (1.0 - FROZEN["promotion_mean_reduction"]) * baseline_mean:
                failures.append("mean improvement is below frozen 5% gate")
            for family in FROZEN["families"]:
                limit = FROZEN["promotion_family_ratio"] * float(baseline["family_mse"][family]) + FROZEN["promotion_absolute_allowance"]
                if float(candidate["family_mse"][family]) > limit:
                    failures.append(f"family regression: {family}")
            if mode == "adaptive" and candidate["diagnostics"]["refinement"]["status"] != "PASS":
                failures.append("genuine spatial refinement gate failed")
            if mode == "dual" and candidate["diagnostics"]["change_latency"]["status"] != "PASS":
                failures.append("dual change latency/exposure gate failed")
        reasons[mode] = failures
        if not failures:
            qualified.append(mode)
    if not qualified:
        return {"winner": "fixed", "status": "RETAIN_FIXED", "qualified": [], "reasons": reasons}
    winner = min(qualified, key=lambda item: (held_out[item]["equal_family_mean_mse"], item))
    return {"winner": winner, "status": "PROMOTE_CANDIDATE", "qualified": qualified, "reasons": reasons}


def load_evaluator(module_name: str | None, file_path: str | None) -> tuple[Callable[..., Mapping[str, Any]], str]:
    if file_path:
        path = Path(file_path).resolve()
        spec = importlib.util.spec_from_file_location("worldmap_perception_candidate", path)
        if spec is None or spec.loader is None:
            raise ImportError(f"cannot load candidate file {path}")
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        origin = str(path)
    else:
        module = importlib.import_module(module_name or "worldmap.perception")
        origin = str(Path(inspect.getsourcefile(module) or "unknown").resolve())
    evaluator = getattr(module, "evaluate_stream", None)
    if not callable(evaluator):
        raise ImportError("candidate has no callable evaluate_stream")
    return evaluator, origin


def run_assay(evaluator: Callable[..., Mapping[str, Any]], candidate_origin: str) -> dict[str, Any]:
    suites = {"development": generate_suite(DEV_SEED), "held_out": generate_suite(HELD_OUT_SEED)}
    scores: dict[str, dict[str, Any]] = {"development": {}, "held_out": {}}
    errors: list[dict[str, str]] = []
    causality: dict[str, Any] = {}
    for split, suite in suites.items():
        for mode in ("fixed", "adaptive", "dual"):
            try:
                _, score = _call_candidate(evaluator, mode, suite)
                scores[split][mode] = score
            except Exception as exc:  # keep all modes visible in the machine receipt
                scores[split][mode] = {"status": "HOLD_CANDIDATE_OUTPUT", "error": f"{type(exc).__name__}: {exc}"}
                errors.append({"split": split, "mode": mode, "error": f"{type(exc).__name__}: {exc}"})
    for mode in ("fixed", "adaptive", "dual"):
        try:
            causality[mode] = causality_probe(evaluator, mode, suites["development"])
        except Exception as exc:
            causality[mode] = {"status": "HOLD_PROBE_ERROR", "error": f"{type(exc).__name__}: {exc}"}
    winner = select_winner(scores["held_out"])
    if any(item.get("status") != "PASS" for item in causality.values()):
        winner = {"winner": None, "status": "HOLD_CAUSALITY", "qualified": [], "underlying": winner}
    source_path = Path(__file__).resolve()
    return {
        "schema_version": ASSAY_VERSION,
        "status": "PASS" if not errors and winner["status"] not in {"HOLD_CAUSALITY", "HOLD_NO_VALID_FIXED_BASELINE"} else "HOLD",
        "candidate_origin": candidate_origin,
        "candidate_source_sha256": (hashlib.sha256(Path(candidate_origin).read_bytes()).hexdigest()
                                    if Path(candidate_origin).is_file() else None),
        "frozen_config": FROZEN,
        "config_hash": _sha(FROZEN),
        "source_hash": hashlib.sha256(source_path.read_bytes()).hexdigest(),
        "inputs": {name: {"seed": suite["manifest"]["seed"], "input_hash": suite["input_hash"],
                          "observation_count": suite["manifest"]["observation_count"]}
                   for name, suite in suites.items()},
        "scores": scores,
        "causality": causality,
        "selection": winner,
        "errors": errors,
        "claim_boundary": {
            "synthetic_ideal_contrast_links": True,
            "full_threshold_event_sensor": False,
            "uzh_raw_pipeline": False,
            "c0_rtl_transport": False,
            "panorama_fidelity_from_primary_metric": False,
        },
        "environment": {"python": sys.version.split()[0], "platform": platform.platform()},
        "command": " ".join(sys.argv),
    }


def _unavailable_receipt(error: Exception, candidate_origin: str) -> dict[str, Any]:
    suites = {"development": generate_suite(DEV_SEED), "held_out": generate_suite(HELD_OUT_SEED)}
    return {
        "schema_version": ASSAY_VERSION,
        "status": "HOLD_CANDIDATE_UNAVAILABLE",
        "candidate_origin": candidate_origin,
        "error": f"{type(error).__name__}: {error}",
        "frozen_config": FROZEN,
        "config_hash": _sha(FROZEN),
        "source_hash": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "inputs": {name: {"seed": suite["manifest"]["seed"], "input_hash": suite["input_hash"],
                          "observation_count": suite["manifest"]["observation_count"]}
                   for name, suite in suites.items()},
        "selection": {"winner": None, "status": "HOLD_NO_CANDIDATE_RESULTS"},
        "command": " ".join(sys.argv),
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate-module", default="worldmap.perception")
    parser.add_argument("--candidate-file")
    parser.add_argument("--output", help="write the JSON receipt atomically enough for a local assay")
    parser.add_argument("--pretty", action="store_true")
    args = parser.parse_args(argv)
    requested = args.candidate_file or args.candidate_module
    try:
        evaluator, origin = load_evaluator(args.candidate_module, args.candidate_file)
        receipt = run_assay(evaluator, origin)
    except (ImportError, FileNotFoundError) as exc:
        receipt = _unavailable_receipt(exc, requested)
    encoded = json.dumps(receipt, sort_keys=True, indent=2 if args.pretty else None, allow_nan=False) + "\n"
    if args.output:
        with Path(args.output).open('x', encoding='utf-8') as stream:
            stream.write(encoded)
    else:
        sys.stdout.write(encoded)
    return 0 if receipt["status"] == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
