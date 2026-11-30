#!/usr/bin/env python3
"""Kill atomic-boundary false passes and semantic overclaims."""

from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
from typing import Any, Callable

from evaluate_atomic_k2 import aggregate, evaluate_run
from generate_atomic_vectors import build_bundle
from synthetic_atomic_reference import build_reference


HERE = Path(__file__).resolve().parent


def named(document: dict[str, Any], name: str) -> dict[str, Any]:
    return next(run for run in document["runs"] if run["name"] == name)


def codes(bundle: dict[str, Any], document: dict[str, Any], name: str,
          thresholds: dict[str, Any], semantic: bool = False) -> set[str]:
    vector = next(run for run in bundle["runs"] if run["name"] == name)
    result = evaluate_run(vector, named(document, name), thresholds,
                          document["candidate"]["native_reset_state_sha256"])
    key = "semantic_failures" if semantic else "hard_failures"
    return {item["code"] for item in result[key]}


def main() -> int:
    bundle = build_bundle()
    thresholds = json.loads((HERE / "thresholds.json").read_text(encoding="utf-8"))
    good = build_reference(bundle)
    mutations: list[tuple[str, str, str, Callable[[dict[str, Any]], None]]] = []

    def partial_commit(doc: dict[str, Any]) -> None:
        run = named(doc, "atomic_bundle_stall")
        held = next(row for row in run["cycles"] if row["offer"]["grant_count"] == 2)
        later = run["cycles"][held["cycle"] + 1]
        later["offer"] = {"grant_count": 1, "addresses": held["offer"]["addresses"][:1]}
    mutations.append(("partial_bundle_commit", "atomic_bundle_stall",
                      "partial_or_changed_bundle", partial_commit))

    def stalled_payload(doc: dict[str, Any]) -> None:
        run = named(doc, "atomic_bundle_stall")
        for prior, row in zip(run["cycles"], run["cycles"][1:]):
            if prior["offer"]["grant_count"] == 2 and row["offer"]["grant_count"] == 2:
                row["offer"]["addresses"].reverse()
                return
        raise AssertionError("stall site missing")
    mutations.append(("stalled_offer_change", "atomic_bundle_stall",
                      "partial_or_changed_bundle", stalled_payload))

    def stalled_state(doc: dict[str, Any]) -> None:
        run = named(doc, "atomic_bundle_stall")
        for prior, row in zip(run["cycles"], run["cycles"][1:]):
            if prior["offer"]["grant_count"] and row["offer"]["grant_count"]:
                row["native_policy_state_sha256"] = "f" * 64
                return
        raise AssertionError("stall site missing")
    mutations.append(("stalled_native_policy_change", "atomic_bundle_stall",
                      "native_state_changed_without_commit", stalled_state))

    def wrong_microsteps(doc: dict[str, Any]) -> None:
        run = named(doc, "same_row_distinct_pair")
        commit = next(row for row in run["cycles"] if row["offer"]["grant_count"] == 2)
        run["cycles"][commit["cycle"] + 1]["committed_microsteps"] -= 1
    mutations.append(("wrong_microstep_delta", "same_row_distinct_pair",
                      "microstep_delta", wrong_microsteps))

    def duplicate(doc: dict[str, Any]) -> None:
        row = next(row for row in named(doc, "same_row_distinct_pair")["cycles"]
                   if row["offer"]["grant_count"] == 2)
        row["offer"]["addresses"][1] = row["offer"]["addresses"][0]
    mutations.append(("same_source_duplicate", "same_row_distinct_pair",
                      "same_source_duplicate", duplicate))

    def stale(doc: dict[str, Any]) -> None:
        run = named(doc, "stale_second_revalidation")
        pair_rows = [row for row in run["cycles"] if row["offer"]["grant_count"] == 2]
        pair_rows[-1]["offer"]["addresses"][1] = pair_rows[1]["offer"]["addresses"][1]
    mutations.append(("stale_second", "stale_second_revalidation",
                      "commit_nonpending", stale))

    killed = 0
    for mutation_name, run_name, expected, mutate in mutations:
        candidate = deepcopy(good)
        mutate(candidate)
        found = codes(bundle, candidate, run_name, thresholds)
        if expected not in found:
            raise AssertionError(f"{mutation_name} survived: {sorted(found)}")
        killed += 1

    overclaim = deepcopy(good["candidate"])
    overclaim["claims"]["full_future_trace_equivalence"] = True
    results = [evaluate_run(vector, named(good, vector["name"]), thresholds,
                            good["candidate"]["native_reset_state_sha256"])
               for vector in bundle["runs"]]
    if "future_trace_overclaim" not in {
            item["code"] for item in aggregate(overclaim, results)["claim_failures"]}:
        raise AssertionError("future-trace overclaim survived")
    killed += 1
    print(f"A5_K2_ATOMIC_MUTATION_PASS killed={killed} synthetic_only=1")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
