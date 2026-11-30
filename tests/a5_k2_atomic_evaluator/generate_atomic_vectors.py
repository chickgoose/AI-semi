#!/usr/bin/env python3
"""Generate the SHA-locked adversarial vectors for the atomic K2 boundary."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from atomic_oracle import (CANONICAL_ARBITER2_SOURCE_SHA256,
                           CANONICAL_ARBITER4_SOURCE_SHA256,
                           CANONICAL_FOVEA_SOURCE_SHA256, PolicyState,
                           VECTOR_SCHEMA, object_sha256, run_sha)


def occurrence(run: str, cycle: int, source: int) -> dict[str, Any]:
    return {
        "event_id": f"{run}:c{cycle}:s{source}", "source": source,
        "payload": {"address": source, "x": source & 3, "y": source >> 2},
    }


def make_run(name: str, purpose: str, length: int,
             offers: dict[int, list[int]], ready_low: set[int] = frozenset(),
             reset_low: set[int] = frozenset(), *, tags: list[str],
             measurement: tuple[int, int]) -> dict[str, Any]:
    cycles = []
    for cycle in range(length):
        reset_n = cycle not in reset_low
        cycles.append({
            "cycle": cycle, "reset_n": reset_n,
            "bundle_ready": bool(reset_n and cycle not in ready_low),
            "occurrences": ([occurrence(name, cycle, source)
                             for source in offers.get(cycle, [])] if reset_n else []),
        })
    run = {
        "name": name, "origin": "a5_k2_atomic_adversarial_v2",
        "purpose": purpose, "tags": tags,
        "measurement_window": list(measurement), "cycles": cycles,
    }
    run["run_sha256"] = run_sha(run)
    return run


def build_bundle() -> dict[str, Any]:
    runs = []
    runs.append(make_run(
        "persistent_weight_120",
        "First 120 atomically committed events test aggregate weight and ordered scalar grade.",
        104, {cycle: list(range(16)) for cycle in range(2, 88)},
        {12, 13, 37, 61}, {0, 1},
        tags=["required", "persistent_weight", "prefix"], measurement=(2, 90)))
    runs.append(make_run(
        "sparse_work_conservation", "Spaced singleton arrivals expose idle bubbles.",
        44, {cycle: [source] for cycle, source in
             zip((3, 8, 13, 18, 23, 28, 33), (0, 5, 10, 15, 3, 6, 9))},
        reset_low={0, 1}, tags=["required", "sparse", "latency"],
        measurement=(2, 38)))
    runs.append(make_run(
        "same_row_distinct_pair", "A count-two offer must contain distinct ordered addresses.",
        18, {2: [0, 1], 7: [4, 5], 12: [8, 9]}, reset_low={0, 1},
        tags=["required", "distinct", "prefix"], measurement=(2, 15)))
    runs.append(make_run(
        "stale_second_revalidation", "A later same-source generation cannot reuse a stale event identity.",
        20, {2: [4, 11], 8: [4, 7], 12: [8, 11]}, reset_low={0, 1},
        tags=["required", "stale_second", "generation"], measurement=(2, 16)))
    runs.append(make_run(
        "future_arrival_divergence_witness",
        "Frozen-cohort prefix does not imply scalar K1 future-trace equivalence.",
        16, {2: [4, 11], 4: [0, 8]}, reset_low={0, 1},
        tags=["required", "future_divergence", "grade_excluded"], measurement=(2, 12)))
    runs.append(make_run(
        "atomic_bundle_stall",
        "A held count-two offer survives new arrivals and commits all-or-nothing.",
        22, {2: [4, 11], 5: [0, 8], 11: [5, 10]},
        {2, 3, 4, 5, 12, 13}, {0, 1},
        tags=["required", "atomic_stall", "state_stability"], measurement=(2, 18)))
    runs.append(make_run(
        "reset_abort_no_phantom", "Reset discards held and pending pre-reset work.",
        16, {2: [4, 11, 0], 10: [15]}, {2, 3}, {0, 1, 5, 6},
        tags=["required", "reset", "drain"], measurement=(7, 16)))
    bundle: dict[str, Any] = {
        "schema": VECTOR_SCHEMA, "schema_version": 2,
        "source_count": 16, "max_grants": 2,
        "handshake": "one atomic bundle_ready; no lane-ready signals",
        "cycle_semantics": (
            "reset first, then occurrences enter one-entry source latches; offer and "
            "bundle_ready are sampled at the indexed edge; all grant_count addresses commit together"),
        "canonical_scalar_policy": {
            "name": "actual_fovea_snapshot_prefix_v1",
            "source_sha256": CANONICAL_FOVEA_SOURCE_SHA256,
            "arbiter4_sha256": CANONICAL_ARBITER4_SOURCE_SHA256,
            "arbiter2_sha256": CANONICAL_ARBITER2_SOURCE_SHA256,
            "initial_state": PolicyState().document(),
            "transition": "round0 prefer-center; literal pinned RTL arbiter-tree step per committed address",
        },
        "runs": runs,
    }
    bundle["bundle_sha256"] = object_sha256(bundle)
    return bundle


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if args.output.exists():
        raise SystemExit(f"refusing to overwrite {args.output}")
    bundle = build_bundle()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(bundle, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"A5_K2_ATOMIC_VECTORS_CREATED runs={len(bundle['runs'])} sha256={bundle['bundle_sha256']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
