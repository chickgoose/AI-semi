#!/usr/bin/env python3
"""Frozen synthetic assay for causal contrast-link estimators.

The generator creates candidate observations and truth in separate structures.
Only observations are passed to evaluate_stream.  Truth is joined afterward for
spatial-gradient and change-delay diagnostics.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import platform
import random
import sys

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from worldmap.perception import evaluate_stream


ASSAY_SCHEMA = "worldmap.perception.assay/v1.1"
PRIMARY_FAMILIES = (
    "smooth",
    "multiscale",
    "rank_one",
    "reversal",
    "pose_bias",
    "genuine_change",
    "temporary_distractor",
    "high_displacement",
    "stationary",
)
COMMON_CONFIG = {
    "coarse_width": 4,
    "coarse_height": 2,
    "fine_factor": 2,
    "ridge": 0.05,
    "huber_delta": 4.0,
    "pose_noise_gain": 1.0,
    "max_link_angle_rad": 0.25,
}
ADAPTIVE_CONFIG = {
    **COMMON_CONFIG,
    "adaptive_min_updates": 24,
    "adaptive_min_child_updates": 5,
    "adaptive_min_validation": 12,
    "adaptive_rank_min": 1.5,
    "adaptive_improvement": 0.05,
    "adaptive_pose_sigma_max": 0.02,
}
DUAL_CONFIG = {
    **COMMON_CONFIG,
    "dual_warmup": 20,
    "dual_cusum_drift": 1.5,
    "dual_change_threshold": 24.0,
    "dual_transient_readout_min": 4,
    "dual_confirm_window": 12,
    "dual_min_confirm_visits": 2,
    "dual_confirm_margin": 0.10,
    "dual_rank_min": 1.5,
    "dual_max_active": 96,
}
FROZEN_CONFIG_SHA256 = hashlib.sha256(
    json.dumps(
        {"common": COMMON_CONFIG, "adaptive": ADAPTIVE_CONFIG, "dual": DUAL_CONFIG},
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
).hexdigest()


def _normalize(vector):
    length = math.sqrt(sum(value * value for value in vector))
    return tuple(value / length for value in vector)


def _center_from_uv(u, v):
    longitude = (u - 0.5) * 2.0 * math.pi
    latitude = (v - 0.5) * math.pi
    return (
        math.cos(latitude) * math.sin(longitude),
        math.sin(latitude),
        math.cos(latitude) * math.cos(longitude),
    )


def _link(center, east_step, north_step):
    horizontal = math.hypot(center[0], center[2])
    east = (center[2] / horizontal, 0.0, -center[0] / horizontal)
    north = _normalize(
        (
            center[1] * east[2] - center[2] * east[1],
            center[2] * east[0] - center[0] * east[2],
            center[0] * east[1] - center[1] * east[0],
        )
    )
    angle = math.hypot(east_step, north_step)
    direction = tuple(
        (east_step * east[index] + north_step * north[index]) / angle for index in range(3)
    )
    previous = tuple(
        math.cos(angle / 2.0) * center[index] - math.sin(angle / 2.0) * direction[index]
        for index in range(3)
    )
    current = tuple(
        math.cos(angle / 2.0) * center[index] + math.sin(angle / 2.0) * direction[index]
        for index in range(3)
    )
    return previous, current


def _make_family(name, seed):
    rng = random.Random((seed << 8) ^ sum((index + 1) * ord(char) for index, char in enumerate(name)))
    if name == "stationary":
        ray = list(_center_from_uv(0.3, 0.7))
        observations = [
            {
                "observation_id": f"stationary:{index}",
                "sequence_id": "stationary",
                "step": index,
                "time_s": index * 0.001,
                "ray_prev": ray,
                "ray_curr": ray,
                "contrast_delta": 0.0,
                "noise_variance": 1e-5,
                "visit_id": index // 4,
            }
            for index in range(32)
        ]
        return observations, {"true_gradients": {}, "true_changes": []}
    centers = (
        _center_from_uv(0.285, 0.62),
        _center_from_uv(0.445, 0.62),
        _center_from_uv(0.285, 0.87),
        _center_from_uv(0.445, 0.87),
    )
    directions = ((0.028, 0.0), (0.0, 0.026), (-0.022, 0.018), (0.019, -0.024))
    if name == "high_displacement":
        directions = ((0.160, 0.0), (0.0, 0.160), (-0.120, 0.105), (0.100, -0.125))
    smooth_gradient = (0.8 + rng.uniform(-0.08, 0.08), -0.45 + rng.uniform(-0.05, 0.05))
    detail_gradients = (
        (1.35, 0.25),
        (-1.15, 0.35),
        (0.95, -0.75),
        (-0.85, -0.55),
    )
    observations = []
    gradients = {}
    true_changes = []
    index = 0
    noise_sigma = 0.0025
    visits = 7
    repeats = 7
    for visit in range(visits):
        child_order = list(range(4))
        if name in ("genuine_change", "temporary_distractor"):
            child_order = [0]
        rng.shuffle(child_order)
        for repeat in range(repeats):
            for child in child_order:
                center = centers[child]
                direction = directions[(repeat + child + visit) % len(directions)]
                gradient = smooth_gradient
                if name == "multiscale":
                    gradient = detail_gradients[child]
                elif name == "rank_one":
                    direction = ((-1.0 if (repeat + visit) % 2 else 1.0) * 0.027, 0.0)
                elif name == "reversal" and visit % 2:
                    direction = (-direction[0], -direction[1])
                elif name == "pose_bias":
                    biased_u = (0.285, 0.445, 0.285, 0.445)[child] + (0.035 if visit >= 3 else 0.0)
                    center = _center_from_uv(biased_u, (0.62, 0.62, 0.87, 0.87)[child])
                    gradient = detail_gradients[child]
                elif name == "genuine_change":
                    gradient = smooth_gradient if visit < 3 else (1.9, 0.95)
                elif name == "temporary_distractor":
                    gradient = (2.1, -1.2) if visit == 3 else smooth_gradient
                previous, current = _link(center, *direction)
                contrast = gradient[0] * direction[0] + gradient[1] * direction[1]
                contrast += rng.gauss(0.0, noise_sigma)
                observation_id = f"{name}:{index}"
                observations.append(
                    {
                        "observation_id": observation_id,
                        "sequence_id": name,
                        "step": index,
                        "time_s": index * 0.001,
                        "ray_prev": list(previous),
                        "ray_curr": list(current),
                        "contrast_delta": contrast,
                        "noise_variance": noise_sigma * noise_sigma,
                        "pose_angular_sigma_rad": 0.0005 if name != "pose_bias" else 0.004,
                        "visit_id": visit,
                    }
                )
                gradients[observation_id] = list(gradient)
                index += 1
        if name == "genuine_change" and visit == 2:
            true_changes.append(
                {"step": index, "old_gradient": list(smooth_gradient), "new_gradient": [1.9, 0.95]}
            )
        if name == "temporary_distractor" and visit in (2, 3):
            if visit == 2:
                old_gradient, new_gradient = smooth_gradient, (2.1, -1.2)
            else:
                old_gradient, new_gradient = (2.1, -1.2), smooth_gradient
            true_changes.append(
                {"step": index, "old_gradient": list(old_gradient), "new_gradient": list(new_gradient)}
            )
    return observations, {"true_gradients": gradients, "true_changes": true_changes}


def _gradient_error(result, truth):
    squared = 0.0
    count = 0
    for record in result["prediction_records"]:
        expected = truth["true_gradients"].get(str(record["observation_id"]))
        if expected is None:
            continue
        estimated = record["gradient_estimate"]
        squared += (estimated[0] - expected[0]) ** 2 + (estimated[1] - expected[1]) ** 2
        count += 1
    return {"count": count, "mse_2d": squared / count if count else None}


def _change_delay(result, truth):
    records = result["prediction_records"]
    delays = []
    missed = 0
    changes = truth["true_changes"]
    for change_index, change in enumerate(changes):
        truth_step = change["step"]
        end_step = changes[change_index + 1]["step"] if change_index + 1 < len(changes) else math.inf
        old_gradient = change["old_gradient"]
        new_gradient = change["new_gradient"]
        jump_squared = sum((new_gradient[index] - old_gradient[index]) ** 2 for index in range(2))
        qualifying = []
        first_of_streak = None
        for record in records:
            if record["step"] < truth_step or record["step"] >= end_step:
                continue
            estimate = record["gradient_estimate"]
            error_squared = sum((estimate[index] - new_gradient[index]) ** 2 for index in range(2))
            if error_squared <= 0.25 * jump_squared + 1e-12:
                if not qualifying:
                    first_of_streak = record["step"]
                qualifying.append(record["step"])
                if len(qualifying) >= 3:
                    break
            else:
                qualifying = []
                first_of_streak = None
        if len(qualifying) >= 3:
            delays.append(first_of_streak - truth_step)
        else:
            missed += 1
    return {
        "truth_changes": len(changes),
        "delays": delays,
        "missed": missed,
        "criterion": "first of 3 consecutive local pre-update gradients within 0.25*jump_squared of changed-region truth",
        "uses_detection_or_promotion_marker": False,
    }


def _sha(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def run(seed):
    family_results = {}
    source_hashes = {}
    for family in PRIMARY_FAMILIES:
        observations, truth = _make_family(family, seed)
        source_hashes[family] = {"observations_sha256": _sha(observations), "truth_sha256": _sha(truth)}
        mode_results = {
            "fixed": evaluate_stream(observations, "fixed", COMMON_CONFIG),
            "adaptive": evaluate_stream(observations, "adaptive", ADAPTIVE_CONFIG),
            "dual": evaluate_stream(observations, "dual", DUAL_CONFIG),
        }
        expected_count = len(observations)
        if any(result["metrics"]["count"] != expected_count for result in mode_results.values()):
            raise RuntimeError(f"unequal or incomplete scoring mask in {family}")
        family_results[family] = {
            mode: {
                "contrast_preupdate": result["metrics"],
                "spatial_gradient_truth": _gradient_error(result, truth),
                "state_cost": result["state_cost"],
                "update_counts": result["update_counts"],
                "refinement": result["refinement"],
                "change_delay_truth_side": _change_delay(result, truth) if mode == "dual" else None,
                "detections": result["detections"] if mode == "dual" else [],
                "trace_hash": result["trace_hash"],
                "truth_fields_consumed": result["truth_fields_consumed"],
            }
            for mode, result in mode_results.items()
        }

    means = {
        mode: sum(family_results[family][mode]["contrast_preupdate"]["mse"] for family in PRIMARY_FAMILIES)
        / len(PRIMARY_FAMILIES)
        for mode in ("fixed", "adaptive", "dual")
    }
    promotions = {}
    for mode in ("adaptive", "dual"):
        improvement = (means["fixed"] - means[mode]) / means["fixed"] if means["fixed"] > 1e-12 else 0.0
        regressions = {
            family: family_results[family][mode]["contrast_preupdate"]["mse"]
            <= 1.02 * family_results[family]["fixed"]["contrast_preupdate"]["mse"] + 1e-12
            for family in PRIMARY_FAMILIES
        }
        promotions[mode] = {
            "mean_improvement_fraction": improvement,
            "mean_gate_ge_0_05": improvement >= 0.05,
            "per_family_nonregression": regressions,
            "per_family_gate_all": all(regressions.values()),
            "promotion_pass": improvement >= 0.05 and all(regressions.values()),
        }
    qualified = [mode for mode in ("adaptive", "dual") if promotions[mode]["promotion_pass"]]
    winner = min(qualified, key=lambda mode: means[mode]) if qualified else "fixed"
    result = {
        "schema_version": ASSAY_SCHEMA,
        "seed": seed,
        "seed_role": "development" if seed == 20260909 else "held_out" if seed == 20260910 else "other",
        "primary_definition": "equal-family mean causal PRE-UPDATE contrast prediction MSE",
        "primary_families": list(PRIMARY_FAMILIES),
        "config_frozen_sha256": FROZEN_CONFIG_SHA256,
        "config_frozen_before_heldout": True,
        "candidate_inputs_exclude_truth": True,
        "family_results": family_results,
        "equal_family_mean_mse": means,
        "promotion_gates": promotions,
        "selected_winner": winner,
        "stationary_accounting": {
            "included_in_primary": True,
            "meaning": "zero displacement predicts zero contrast and creates no spatial information update"
        },
        "source_hashes": source_hashes,
        "environment": {"python": sys.version, "platform": platform.platform()},
        "claims": {
            "ideal_contrast_link_reference": "EVALUATED",
            "synthetic_fixed_center_only": True,
            "uzh_raw_sensor_pipeline": "NOT_EVALUATED",
            "full_panorama_reconstruction": "HOLD",
            "rtl": "NOT_IMPLEMENTED",
            "ppa": "NOT_EVALUATED",
        },
    }
    result["result_payload_sha256"] = _sha(result)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = run(args.seed)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({
        "output": str(args.output),
        "seed": args.seed,
        "winner": result["selected_winner"],
        "means": result["equal_family_mean_mse"],
        "promotions": result["promotion_gates"],
        "sha256": hashlib.sha256(args.output.read_bytes()).hexdigest(),
    }, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
