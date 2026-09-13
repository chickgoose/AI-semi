"""Offline independent-truth ray error; never imported by production engine.

These scores are not the legacy causal reference-ray loss. Every truth record
must match a serialized query; missing or extra truth invalidates scoring.
"""

import hashlib
import json
import math
from pathlib import Path

from benchmarks.redred_mc_wtb_pose_recovery import rotate_sensor_ray_to_world
from . import ASSAY
from .engine import METHODS, ReplayError, canonical_bytes, frozen_configuration, unit_ray

MAX_STRATA = 64


def file_sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as source:
        for chunk in iter(lambda: source.read(1_048_576), b""):
            digest.update(chunk)
    return digest.hexdigest()


def angle_rad(left, right):
    left, right = unit_ray(left), unit_ray(right)
    cross = (left[1]*right[2] - left[2]*right[1],
             left[2]*right[0] - left[0]*right[2],
             left[0]*right[1] - left[1]*right[0])
    return math.atan2(math.hypot(*cross), math.fsum(a*b for a, b in zip(left, right)))


class Accumulator:
    def __init__(self):
        self.count = 0
        self.sums = dict.fromkeys(METHODS, 0.0)
        self.compensation = dict.fromkeys(METHODS, 0.0)
        self.used = dict.fromkeys(METHODS, 0)
        self.strict_worse = {baseline: dict.fromkeys(METHODS, 0) for baseline in ("CAV", "sensor_fixed")}
        self.tie_waste = {baseline: dict.fromkeys(METHODS, 0) for baseline in ("CAV", "sensor_fixed")}

    def add(self, errors, methods):
        self.count += 1
        for name in METHODS:
            # Compensated sums need constant space and preserve tiny ray errors.
            adjusted = errors[name] - self.compensation[name]
            total = self.sums[name] + adjusted
            self.compensation[name] = (total - self.sums[name]) - adjusted
            self.sums[name] = total
            self.used[name] += bool(methods[name]["candidate_used"])
            for baseline in self.strict_worse:
                self.strict_worse[baseline][name] += errors[name] > errors[baseline]
                self.tie_waste[baseline][name] += errors[name] >= errors[baseline]

    def result(self):
        def improvement(candidate, baseline):
            denominator = self.sums[baseline]
            return None if denominator == 0 else 1 - self.sums[candidate] / denominator
        return {"query_count": self.count, "sum_angular_error_rad": dict(self.sums),
                "mean_angular_error_rad": {k: v / self.count for k, v in self.sums.items()},
                "candidate_used_counts": dict(self.used),
                "strict_worse_fraction": {b: {n: v / self.count for n, v in counts.items()}
                                          for b, counts in self.strict_worse.items()},
                "tie_counting_waste_fraction": {b: {n: v / self.count for n, v in counts.items()}
                                                for b, counts in self.tie_waste.items()},
                "CAV_vs_sensor_fixed": improvement("CAV", "sensor_fixed"),
                "effect_vs_sensor_fixed": {name: improvement(name, "sensor_fixed") for name in METHODS[1:]},
                "predictor_vs_CAV": {name: improvement(name, "CAV") for name in METHODS[2:]}}


class EqualWindow:
    """Equal-weight window statistics, distinct from pooled event sums."""

    def __init__(self):
        self.count = 0
        self.means = dict.fromkeys(METHODS, 0.0)
        self.improvements = dict.fromkeys(METHODS[2:], 0.0)
        self.undefined = dict.fromkeys(METHODS[2:], 0)

    def add(self, window):
        result = window.result()
        self.count += 1
        for name, value in result["mean_angular_error_rad"].items():
            self.means[name] += value
        for name, value in result["predictor_vs_CAV"].items():
            if value is None:
                self.undefined[name] += 1
            else:
                self.improvements[name] += value

    def result(self):
        return {"window_count": self.count,
                "mean_of_window_mean_angular_error_rad": {n: v / self.count for n, v in self.means.items()},
                "mean_of_window_predictor_vs_CAV": {
                    n: None if self.undefined[n] else v / self.count for n, v in self.improvements.items()},
                "undefined_window_improvement_counts": dict(self.undefined)}


def score(output_dir, truth_records):
    """Verify prediction seal before touching the independent truth iterable."""
    from .runner import _bindings, jsonl
    output = Path(output_dir)
    seal = json.loads((output / "predictions.seal.json").read_text())
    if seal.get("assay") != ASSAY or seal.get("status") != "PREDICTIONS_SEALED":
        raise ReplayError("not a NEW DEVELOPMENT prediction seal")
    bindings = _bindings(seal.get("bindings"))
    expected_binding_status = "UNBOUND" if bindings is None else "ROOT_SUPPLIED"
    if "bindings" not in seal or seal.get("binding_status") != expected_binding_status:
        raise ReplayError("sealed binding status differs from supplied binding metadata")
    config = seal["configuration"]
    if hashlib.sha256(canonical_bytes(config)).hexdigest() != seal.get("configuration_sha256"):
        raise ReplayError("sealed configuration digest mismatch")
    # A self-consistent hash does not authorize another profile. Canonical
    # byte equality also rejects type substitutions (e.g. 5000000.0 for the
    # frozen integer 5000000) that ordinary Python mapping equality accepts.
    if canonical_bytes(config) != canonical_bytes(frozen_configuration()):
        raise ReplayError("sealed configuration differs from exact frozen defaults")
    if config.get("waste_comparison") != ">= (ties count)" or config.get("strict_worse_comparison") != ">":
        raise ReplayError("sealed tie/waste convention differs")
    for filename, key in (("predictions.jsonl", "predictions_sha256"), ("windows.jsonl", "windows_sha256")):
        if file_sha256(output / filename) != seal.get(key):
            raise ReplayError(f"sealed artifact digest mismatch: {filename}")
    # Derived seal fields are checked against the authenticated artifact bytes,
    # not merely copied from mutable seal JSON (including the exact ordered Q).
    query_digest = hashlib.sha256()
    prediction_count = 0
    for row in jsonl(output / "predictions.jsonl"):
        query_digest.update(canonical_bytes({key: row[key] for key in
            ("window_id", "event_id", "timestamp_ns", "decision_cycle", "ray_xyz")}))
        prediction_count += 1
    if query_digest.hexdigest() != seal.get("query_sha256"):
        raise ReplayError("sealed ordered query digest mismatch")
    if prediction_count != seal.get("prediction_count"):
        raise ReplayError("sealed prediction count differs")
    failures = dict.fromkeys(METHODS[2:], 0)
    window_count = 0
    for row in jsonl(output / "windows.jsonl"):
        window_count += 1
        for name in row["candidate_errors"]:
            failures[name] += 1
    if window_count != seal.get("window_count") or failures != seal.get("candidate_failed_window_counts"):
        raise ReplayError("sealed window count/candidate failures differ")
    if any(failures.values()) and (seal.get("selection_status") != "HOLD_CANDIDATE_ERRORS"
                                  or seal.get("technical_comparison_status") != "HOLD_CANDIDATE_ERRORS"):
        raise ReplayError("candidate errors require explicit comparison/selection HOLD")
    truth = iter(truth_records)  # deliberately after the hash checks
    aggregate = Accumulator()
    strata = {}
    kinds = set()
    truth_hash = hashlib.sha256()
    window_id = None
    window_stats = Accumulator()
    equal_window = EqualWindow()
    for prediction in jsonl(output / "predictions.jsonl"):
        row = next(truth, None)
        if row is None:
            raise ReplayError("truth missing for serialized query")
        if set(row) - {"window_id", "event_id", "q_xyzw", "stratum", "truth_kind"} or not {
            "window_id", "event_id", "q_xyzw", "truth_kind"
        } <= set(row):
            raise ReplayError("truth fields differ; explicit truth_kind is required")
        if (row["window_id"], row["event_id"]) != (prediction["window_id"], prediction["event_id"]):
            raise ReplayError("truth/query identity or order mismatch")
        kind = row["truth_kind"]
        if kind not in ("synthetic_analytic", "independent_gt"):
            raise ReplayError("unknown independent truth provenance")
        kinds.add(kind)
        if len(kinds) != 1:
            raise ReplayError("synthetic and independent GT must be scored as separate assays")
        stratum = row.get("stratum", "unlabelled")
        if type(stratum) is not str or not stratum or len(stratum) > 256:
            raise ReplayError("stratum must be nonempty bounded text")
        if stratum not in strata:
            if len(strata) == MAX_STRATA:
                raise ReplayError("offline stratum resource limit exceeded")
            strata[stratum] = Accumulator()
        truth_ray = rotate_sensor_ray_to_world(row["q_xyzw"], prediction["ray_xyz"])
        if set(prediction["methods"]) != set(METHODS):
            raise ReplayError("candidate query membership differs")
        errors = {name: angle_rad(prediction["methods"][name]["world_ray"], truth_ray) for name in METHODS}
        if window_id is not None and prediction["window_id"] != window_id:
            equal_window.add(window_stats)
            window_stats = Accumulator()
        window_id = prediction["window_id"]
        window_stats.add(errors, prediction["methods"])
        aggregate.add(errors, prediction["methods"])
        strata[stratum].add(errors, prediction["methods"])
        truth_hash.update(canonical_bytes(row))
    if next(truth, None) is not None:
        raise ReplayError("extra truth outside serialized query set")
    if aggregate.count != seal["prediction_count"] or aggregate.count == 0:
        raise ReplayError("sealed prediction count differs")
    equal_window.add(window_stats)
    if equal_window.count != seal["window_count"]:
        raise ReplayError("sealed window count differs")
    # A concurrent artifact edit cannot produce an accepted score receipt.
    if file_sha256(output / "predictions.jsonl") != seal["predictions_sha256"]:
        raise ReplayError("predictions changed during scoring")
    return {"assay": ASSAY, "metric": "independent_truth_world_ray_angle_rad",
            "legacy_metric_equivalence": False, "winner_selected": False,
            "selection_status": seal["selection_status"],
            "technical_comparison_status": seal["technical_comparison_status"],
            "candidate_failed_window_counts": seal["candidate_failed_window_counts"],
            "binding_status": seal["binding_status"], "bindings": seal["bindings"],
            "configuration_sha256": seal["configuration_sha256"],
            "truth_kind": next(iter(kinds)), "truth_sha256": truth_hash.hexdigest(),
            "predictions_sha256": seal["predictions_sha256"],
            "query_sha256": seal["query_sha256"], "aggregate": aggregate.result(),
            "equal_window": equal_window.result(),
            "waste_convention": "loss_method >= loss_baseline (ties count); strict worse uses >",
            "strata_offline_only": {name: value.result() for name, value in strata.items()}}
