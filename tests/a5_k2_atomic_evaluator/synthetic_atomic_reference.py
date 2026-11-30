#!/usr/bin/env python3
"""Test-only atomic producer; never owner RTL evidence."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from atomic_oracle import (EVIDENCE_SCHEMA, PolicyState, scalar_prefix,
                           trusted_state_sha256)


TEST_SHA = "0" * 64
TEST_COMMIT = "0" * 40


def synthetic_artifact(path: str) -> dict[str, str]:
    return {"commit": TEST_COMMIT, "path": path, "sha256": TEST_SHA}


def build_reference(bundle: dict[str, Any], candidate_id: str = "synthetic-atomic") -> dict[str, Any]:
    evidence_runs = []
    for vector in bundle["runs"]:
        pending: dict[int, dict[str, Any]] = {}
        state = PolicyState()
        held: tuple[list[int], PolicyState] | None = None
        microsteps = 0
        cycles = []
        for stimulus in vector["cycles"]:
            cycle = stimulus["cycle"]
            if not stimulus["reset_n"]:
                pending.clear()
                state = PolicyState()
                held = None
                microsteps = 0
                cycles.append({
                    "cycle": cycle,
                    "offer": {"grant_count": 0, "addresses": []},
                    "committed_microsteps": 0,
                    "trusted_oracle_state_sha256": trusted_state_sha256(state, microsteps),
                    "native_policy_state_sha256": trusted_state_sha256(state, microsteps),
                    "drain_idle": True,
                })
                continue
            for item in stimulus["occurrences"]:
                if item["source"] not in pending:
                    pending[item["source"]] = item
            if held is None:
                addresses, after = scalar_prefix(
                    sum(1 << source for source in pending), state)
            else:
                addresses, after = held
            cycles.append({
                "cycle": cycle,
                "offer": {"grant_count": len(addresses), "addresses": addresses},
                "committed_microsteps": microsteps,
                "trusted_oracle_state_sha256": trusted_state_sha256(state, microsteps),
                "native_policy_state_sha256": trusted_state_sha256(state, microsteps),
                "drain_idle": not pending and not addresses,
            })
            if addresses and stimulus["bundle_ready"]:
                for source in addresses:
                    pending.pop(source)
                state = after
                microsteps += len(addresses)
                held = None
            elif addresses:
                held = (list(addresses), after)
        evidence_runs.append({
            "name": vector["name"], "run_sha256": vector["run_sha256"],
            "cycles": cycles,
        })
    return {
        "schema": EVIDENCE_SCHEMA,
        "candidate": {
            "id": candidate_id, "source_sha256": TEST_SHA,
            "binding_sha256": TEST_SHA, "runner_sha256": TEST_SHA,
            "policy_class": "actual_fovea_snapshot_prefix",
            "policy_id": "actual_fovea_snapshot_prefix_v1",
            "edge_semantics_id": "occurrence_latch_before_offer_same_index_edge_v1",
            "commit_semantics_id": "atomic_bundle_ready_count_microsteps_v1",
            "latency_semantics_id": "occurrence_to_atomic_accept_same_index_cycle_v1",
            "native_reset_state_sha256": trusted_state_sha256(PolicyState(), 0),
            "qualification": "TEST_ONLY_NOT_RTL_EVIDENCE",
            "claims": {"full_future_trace_equivalence": False},
        },
        "provenance": {
            "mode": "SYNTHETIC_SELF_TEST",
            "artifacts": {
                "source": synthetic_artifact("synthetic/source"),
                "binding": synthetic_artifact("synthetic/binding"),
                "runner": synthetic_artifact("synthetic/runner"),
                "runner_output": synthetic_artifact("synthetic/runner-output"),
            },
        },
        "vector_bundle_sha256": bundle["bundle_sha256"], "runs": evidence_runs,
    }


def clone(value: dict[str, Any]) -> dict[str, Any]:
    return deepcopy(value)
