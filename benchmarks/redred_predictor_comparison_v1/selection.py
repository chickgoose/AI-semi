"""Pre-score development gates; never a hardware or generalization winner."""

import math
from .engine import METHODS, ReplayError

TIE_TOLERANCE = 1e-12
CONFIGURATION = {
    "version": "development_selection_v1",
    "low_floor": -0.0025,
    "ranking": ["min_mid_high", "pooled_mid_high", "lower_sensor_tie_waste"],
    "ranking_absolute_tie_tolerance": TIE_TOLERANCE,
    "max_finalists": 2,
    "continuous_required": True,
    "hardware_winner_authorized": False,
    "full_stream": {
        "initial_and_relock_valid_pose_commits_max": 10,
        "operational_fallback_after_lock_max": 0.10,
        "consecutive_clean_pose_intervals_without_candidate_max": 10,
        "pooled_improvement_vs_CAV_exclusive_min": 0.0,
        "one_second_block_improvement_vs_CAV_min": -0.01,
        "correctness_failures_max": 0,
    },
}


def finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def _improvement(sums, name):
    denominator = sums["CAV"]
    return None if denominator <= 0 else 1 - sums[name] / denominator


def _pool(rows):
    count = sum(row["query_count"] for row in rows)
    if count <= 0:
        raise ReplayError("empty selection stratum")
    sums = {name: math.fsum(row["sum_angular_error_rad"][name] for row in rows)
            for name in METHODS}
    if any(not finite(value) or value < 0 for value in sums.values()):
        raise ReplayError("invalid angular error in selection")
    return {"query_count": count, "sum_angular_error_rad": sums,
            "predictor_vs_CAV": {name: _improvement(sums, name) for name in METHODS[2:]}}


def _better(left, right):
    for a, b in zip(left, right):
        if abs(a - b) > TIE_TOLERANCE:
            return a > b
    return False


def select_screen(scores, *, source_coverage_verified, correctness_verified):
    """Root attestations are explicit, not inferred from a digest's presence.

    Strata labels must be axis|sign|motion_bin, created offline after sealing.
    Ranking tolerances are not applied to the pass/fail gates. Near-equal
    finalists stay tied; candidate names never resolve scientific ties.
    """
    if scores.get("metric") != "independent_truth_world_ray_angle_rad":
        raise ReplayError("selection requires the declared independent metric")
    if scores.get("truth_kind") != "independent_gt":
        raise ReplayError("real screen requires GT-bracket truth")
    by_bin = {name: [] for name in ("LOW", "MID", "HIGH")}
    for label, row in scores["strata_offline_only"].items():
        parts = label.split("|")
        if len(parts) != 3 or parts[2] not in by_bin:
            raise ReplayError("unrecognized frozen motion stratum")
        by_bin[parts[2]].append(row)
    groups = {name: _pool(rows) for name, rows in by_bin.items()}
    groups["MID_HIGH"] = _pool(by_bin["MID"] + by_bin["HIGH"])
    groups["OVERALL"] = _pool([scores["aggregate"]])
    if sum(groups[name]["query_count"] for name in by_bin) != groups["OVERALL"]["query_count"]:
        raise ReplayError("stratum query cardinality differs")
    for name in METHODS:
        combined = math.fsum(groups[b]["sum_angular_error_rad"][name] for b in by_bin)
        if not math.isclose(combined, groups["OVERALL"]["sum_angular_error_rad"][name],
                            rel_tol=1e-12, abs_tol=1e-15):
            raise ReplayError("stratum loss sums differ from overall")
    waste = scores["aggregate"]["tie_counting_waste_fraction"]["sensor_fixed"]
    rows = {}
    eligible = []
    for name in METHODS[2:]:
        values = {g: row["predictor_vs_CAV"][name] for g, row in groups.items()}
        checks = {
            "source_coverage_verified": source_coverage_verified is True,
            "correctness_verified": correctness_verified is True,
            "root_binding_present": scores.get("binding_status") == "ROOT_SUPPLIED",
            "no_candidate_errors": scores["candidate_failed_window_counts"][name] == 0,
            "defined_denominators": all(finite(v) for v in values.values()),
            "overall_positive": finite(values["OVERALL"]) and values["OVERALL"] > 0,
            "mid_positive": finite(values["MID"]) and values["MID"] > 0,
            "high_positive": finite(values["HIGH"]) and values["HIGH"] > 0,
            "low_floor": finite(values["LOW"]) and values["LOW"] >= CONFIGURATION["low_floor"],
            "sensor_tie_waste_not_worse": finite(waste[name]) and finite(waste["CAV"])
                                         and waste[name] <= waste["CAV"],
        }
        passing = all(checks.values())
        ranking = ([min(values["MID"], values["HIGH"]), values["MID_HIGH"], -waste[name]]
                   if checks["defined_denominators"] and finite(waste[name]) else None)
        rows[name] = {"checks": checks, "failed_checks": [k for k, v in checks.items() if not v],
                      "screen_pass": passing, "improvement_vs_CAV": values,
                      "sensor_tie_waste": waste[name], "ranking_key": ranking}
        if passing:
            eligible.append(name)
    # With three candidates, explicit nondominated tie tiers avoid nontransitive
    # approximate comparator sorting. An ambiguous tier never silently picks one.
    tiers = []
    pending = list(eligible)
    while pending:
        tier = [name for name in pending if not any(
            _better(rows[other]["ranking_key"], rows[name]["ranking_key"])
            for other in pending if other != name)]
        if not tier:
            tiers.append(sorted(pending))
            break
        tiers.append(sorted(tier))
        pending = [name for name in pending if name not in tier]
    ordered = [name for tier in tiers for name in tier]
    # Any tied tier crossing the two-finalist boundary is unresolved.
    finalists = []
    for tier in tiers:
        if len(finalists) + len(tier) > CONFIGURATION["max_finalists"]:
            break
        finalists.extend(tier)
    return {"configuration": CONFIGURATION, "groups": groups, "candidates": rows,
            "ranking_tiers": tiers, "continuous_finalists": finalists,
            "screen_leader": tiers[0][0] if tiers and len(tiers[0]) == 1 else None,
            "screen_status": "PASS_WITH_FINALISTS" if finalists else
                             "HOLD_RANKING_TIE" if ordered else "NO_CANDIDATE_PASSED",
            "baseline_disposition": "RETAIN_CAV_PENDING_FULL_STREAM" if eligible else
                                    "RETAIN_CAV_NO_PREDICTOR_PROMOTION",
            "final_winner": None, "hardware_winner": None,
            "limit": "Consumed shapes development only; independent GT metric, not legacy SCREEN108."}
