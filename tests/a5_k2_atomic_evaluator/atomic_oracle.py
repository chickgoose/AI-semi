#!/usr/bin/env python3
"""Frozen atomic-bundle helpers and pinned actual-Fovea snapshot oracle."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import json
from pathlib import Path
from typing import Any


VECTOR_SCHEMA = "a5_k2_atomic_vector_bundle_v2"
EVIDENCE_SCHEMA = "a5_k2_atomic_candidate_evidence_v2"
RESULT_SCHEMA = "a5_k2_atomic_evaluation_v2"
SOURCE_COUNT = 16
MAX_GRANTS = 2
CENTER_MASK = 0x6
PERIPHERAL_MASK = 0x9
CANONICAL_FOVEA_SOURCE_SHA256 = "353ffa6e2530400688561e3cb54f1f40ac0aa2de423b765254fbe06f6a5f806e"
CANONICAL_ARBITER4_SOURCE_SHA256 = "108d3ddfd386c2e537ee4eb757dfcd0a6c1d3a50b22c41cbbacc34741bd86e31"
CANONICAL_ARBITER2_SOURCE_SHA256 = "25d2ffcfe9fbddda4925627e91d52249ee495a1ba91eb40c22b157993da9a684"
EXPECTED_ADVERSARIAL_BUNDLE_SHA256 = "005040bbfe34b0eff08fcbc135a0d3369c2bc92bbc454cf8dbe8be6a62ef9cb2"
EXPECTED_ADVERSARIAL_RUNS = (
    ("persistent_weight_120", 104, "3f0c54af79615bc315f39f8d20c28db66abe2264b9eeef5bfaa4d9660027f463",
     ("required", "persistent_weight", "prefix")),
    ("sparse_work_conservation", 44, "ce7ec80568468b2e95661966561594c7e20c714567bf47d1a58ab91a42e9839c",
     ("required", "sparse", "latency")),
    ("same_row_distinct_pair", 18, "19bee0160613e159fd24a6f8f4774c3ae0cbd5047a6713b472799527eb41dd6a",
     ("required", "distinct", "prefix")),
    ("stale_second_revalidation", 20, "64cef42cbb4e5c1e84eea1b699c3a13aaeb1ee11777feb28fff7bffc060e2cb6",
     ("required", "stale_second", "generation")),
    ("future_arrival_divergence_witness", 16, "0978225b6bce7ba7ef282776b023e158c84be3d14ef20ec214ca033b5d295813",
     ("required", "future_divergence", "grade_excluded")),
    ("atomic_bundle_stall", 22, "1b5dd60d3cd242eb260c9b1c18f0f01a3e43c7b7b0de04a72384afe2b2b55847",
     ("required", "atomic_stall", "state_stability")),
    ("reset_abort_no_phantom", 16, "e0b845a60fa2382ffb0b4b75db7f2df3fe9820bb284305744fa2b30740b583f1",
     ("required", "reset", "drain")),
)


class ContractError(ValueError):
    pass


def canonical_bytes(value: Any) -> bytes:
    return (json.dumps(value, sort_keys=True, separators=(",", ":"),
                       ensure_ascii=True) + "\n").encode("ascii")


def object_sha256(value: Any) -> str:
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ContractError(f"cannot read JSON {path}: {exc}") from exc


@dataclass(frozen=True)
class PolicyState:
    round: int = 0
    center: int = 7
    peripheral: int = 7
    column: int = 7

    def document(self) -> dict[str, int]:
        return asdict(self)


def arb2(request: int, last: int) -> tuple[int, int]:
    req0, req1 = request & 1, (request >> 1) & 1
    grant1 = req1 & (int(last == 0) | (1 - req0))
    grant0 = req0 & (1 - grant1)
    grant = grant0 | (grant1 << 1)
    return grant, (grant1 if request else last)


def arb4(request: int, state: int) -> tuple[int, int]:
    lo_grant, lo_next = arb2(request & 3, state & 1)
    hi_grant, hi_next = arb2((request >> 2) & 3, (state >> 1) & 1)
    group_request = int(bool(request & 3)) | (int(bool(request & 0xC)) << 1)
    group_grant, top_next = arb2(group_request, (state >> 2) & 1)
    grant = lo_grant if group_grant & 1 else ((hi_grant << 2) if group_grant & 2 else 0)
    return grant, lo_next | (hi_next << 1) | (top_next << 2)


def onehot_index(bits: int) -> int:
    for index in range(4):
        if bits & (1 << index):
            return index
    raise ContractError("empty one-hot grant")


def scalar_step(pending: int, state: PolicyState) -> tuple[int | None, PolicyState]:
    rows = sum(int(bool(pending & (0xF << (4 * row)))) << row for row in range(4))
    center_available = bool(rows & CENTER_MASK)
    peripheral_available = bool(rows & PERIPHERAL_MASK)
    prefer_center = state.round != 5
    use_center = (prefer_center and center_available) or (
        not prefer_center and not peripheral_available and center_available)
    use_peripheral = (not prefer_center and peripheral_available) or (
        prefer_center and not center_available and peripheral_available)
    center_request = rows & CENTER_MASK if use_center else 0
    peripheral_request = rows & PERIPHERAL_MASK if use_peripheral else 0
    center_grant, center_next = arb4(center_request, state.center)
    peripheral_grant, peripheral_next = arb4(peripheral_request, state.peripheral)
    row_grant = center_grant if use_center else peripheral_grant if use_peripheral else 0
    if not row_grant:
        return None, PolicyState(state.round, center_next, peripheral_next, state.column)
    row = onehot_index(row_grant)
    column_grant, column_next = arb4((pending >> (4 * row)) & 0xF, state.column)
    column = onehot_index(column_grant)
    next_round = 0 if state.round == 5 else state.round + 1
    return row * 4 + column, PolicyState(
        next_round, center_next, peripheral_next, column_next)


def scalar_prefix(pending: int, state: PolicyState,
                  width: int = MAX_GRANTS) -> tuple[list[int], PolicyState]:
    remaining = pending & 0xFFFF
    current = state
    grants: list[int] = []
    for _ in range(width):
        source, after = scalar_step(remaining, current)
        if source is None:
            break
        grants.append(source)
        remaining &= ~(1 << source)
        current = after
    return grants, current


def advance_prefix(pending: int, state: PolicyState, count: int) -> PolicyState:
    grants, after = scalar_prefix(pending, state, count)
    if len(grants) != count:
        raise ContractError("cannot advance more scalar microsteps than pending events")
    return after


def run_sha(run: dict[str, Any]) -> str:
    copy = dict(run)
    copy.pop("run_sha256", None)
    return object_sha256(copy)


def validate_bundle(bundle: Any) -> dict[str, Any]:
    if not isinstance(bundle, dict) or bundle.get("schema") != VECTOR_SCHEMA:
        raise ContractError(f"vector schema must be {VECTOR_SCHEMA}")
    if bundle.get("source_count") != 16 or bundle.get("max_grants") != 2:
        raise ContractError("atomic bundle must be N16/K2")
    policy = bundle.get("canonical_scalar_policy", {})
    if policy != {
            "name": "actual_fovea_snapshot_prefix_v1",
            "source_sha256": CANONICAL_FOVEA_SOURCE_SHA256,
            "arbiter4_sha256": CANONICAL_ARBITER4_SOURCE_SHA256,
            "arbiter2_sha256": CANONICAL_ARBITER2_SOURCE_SHA256,
            "initial_state": PolicyState().document(),
            "transition": "round0 prefer-center; literal pinned RTL arbiter-tree step per committed address",
    }:
        raise ContractError("pinned actual-Fovea snapshot policy identity mismatch")
    runs = bundle.get("runs")
    if not isinstance(runs, list) or not runs:
        raise ContractError("vector bundle requires runs")
    names: set[str] = set()
    for run in runs:
        name = run.get("name") if isinstance(run, dict) else None
        if not isinstance(name, str) or not name or name in names:
            raise ContractError(f"invalid or duplicate run {name}")
        names.add(name)
        cycles = run.get("cycles")
        if not isinstance(cycles, list) or not cycles:
            raise ContractError(f"{name}: cycles required")
        event_ids: set[str] = set()
        for index, cycle in enumerate(cycles):
            if not isinstance(cycle, dict) or cycle.get("cycle") != index:
                raise ContractError(f"{name}: cycle sequence mismatch at {index}")
            if not isinstance(cycle.get("reset_n"), bool) or not isinstance(
                    cycle.get("bundle_ready"), bool):
                raise ContractError(f"{name} cycle {index}: reset/ready must be boolean")
            occurrences = cycle.get("occurrences")
            if not isinstance(occurrences, list):
                raise ContractError(f"{name} cycle {index}: occurrences must be an array")
            if not cycle["reset_n"] and occurrences:
                raise ContractError(f"{name} cycle {index}: occurrences during reset")
            cycle_sources: set[int] = set()
            for item in occurrences:
                source, event_id = item.get("source"), item.get("event_id")
                if not isinstance(source, int) or not 0 <= source < 16:
                    raise ContractError(f"{name} cycle {index}: bad source")
                if source in cycle_sources or not isinstance(event_id, str) or not event_id or \
                        event_id in event_ids:
                    raise ContractError(f"{name} cycle {index}: duplicate source/event")
                cycle_sources.add(source)
                event_ids.add(event_id)
        if run.get("run_sha256") != run_sha(run):
            raise ContractError(f"{name}: run SHA mismatch")
    copy = dict(bundle)
    expected = copy.pop("bundle_sha256", None)
    if expected != object_sha256(copy):
        raise ContractError("bundle SHA mismatch")
    if expected != EXPECTED_ADVERSARIAL_BUNDLE_SHA256:
        raise ContractError("bundle is self-consistent but is not the evaluator-owned adversarial bundle")
    observed_lock = tuple((run["name"], len(run["cycles"]), run["run_sha256"],
                           tuple(run.get("tags", []))) for run in runs)
    if observed_lock != EXPECTED_ADVERSARIAL_RUNS:
        raise ContractError("bundle lacks the exact required semantic coverage/run identities")
    return bundle


def trusted_state_sha256(state: PolicyState, committed_microsteps: int) -> str:
    """Digest evaluator-owned oracle state; never hash an owner-supplied token."""
    return object_sha256({
        "schema": "a5_k2_trusted_policy_state_v1",
        "state": state.document(),
        "committed_microsteps": committed_microsteps,
    })
