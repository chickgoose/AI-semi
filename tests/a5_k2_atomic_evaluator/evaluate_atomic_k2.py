#!/usr/bin/env python3
"""Evaluate exactly three candidates at the atomic K2 scheduler boundary."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys
from typing import Any

from atomic_oracle import (ContractError, EVIDENCE_SCHEMA, PolicyState,
                           RESULT_SCHEMA, file_sha256, load_json, object_sha256,
                           scalar_prefix, trusted_state_sha256, validate_bundle)
from verify_owner_bindings import (BindingError, git_regular_file_bytes,
                                   verify as verify_owner_registry)


HERE = Path(__file__).resolve().parent
IDENTITY_FIELDS = ("id", "source_sha256", "binding_sha256", "runner_sha256")
GRADES = {"FAIL": 0, "PRIMARY_ONLY": 1, "FULL": 2}
EXPECTED_THRESHOLDS_SHA256 = "9fa0bc6666ec59bf255316dc9cc4633b0f72668abd896920bf9308f8c2d6ed58"
TEST_QUALIFICATION = "TEST_ONLY_NOT_RTL_EVIDENCE"
OWNER_QUALIFICATION = "OWNER_RTL_V2_EVIDENCE"
ARTIFACT_ROLES = ("source", "binding", "runner", "runner_output")
RUNNER_OUTPUT_SCHEMA = "a5_k2_atomic_runner_output_v1"


def valid_sha(value: Any) -> bool:
    return isinstance(value, str) and len(value) == 64 and all(
        character in "0123456789abcdef" for character in value)


def valid_commit(value: Any) -> bool:
    return isinstance(value, str) and len(value) == 40 and all(
        character in "0123456789abcdef" for character in value)


def artifact_identity(commit: str, path: str, sha256: str) -> dict[str, str]:
    return {"commit": commit, "path": path, "sha256": sha256}


def validate_artifact_identity(value: Any, label: str) -> dict[str, str]:
    if not isinstance(value, dict) or set(value) != {"commit", "path", "sha256"}:
        raise ContractError(f"{label}: artifact identity must contain commit/path/sha256")
    if not valid_commit(value.get("commit")) or not isinstance(
            value.get("path"), str) or not value["path"] or value["path"].startswith(
            "/") or ".." in Path(value["path"]).parts or not valid_sha(value.get("sha256")):
        raise ContractError(f"{label}: malformed immutable artifact identity")
    return value


def approved_owner_evidence() -> dict[str, dict[str, Any]]:
    bindings = load_json(HERE / "owner-bindings.json")
    return {item["v2_evidence"]["candidate_id"]: {
                **item["v2_evidence"], "source_commit": item["commit"]}
            for owner, item in bindings["owners"].items()
            if owner in ("a2", "a3", "a4")}


def approved_artifacts(approved: dict[str, Any]) -> dict[str, dict[str, str]]:
    commits = {
        "source": approved.get("source_commit"),
        "binding": approved.get("binding_commit"),
        "runner": approved.get("runner_commit"),
        "runner_output": approved.get("runner_output_commit"),
    }
    return {role: artifact_identity(
        commits[role], approved.get(f"{role}_path"), approved.get(f"{role}_sha256"))
        for role in ARTIFACT_ROLES}


def validate_bound_runner_output(payload: bytes, document: dict[str, Any],
                                 artifacts: dict[str, dict[str, str]], path: Path) -> None:
    try:
        output = json.loads(payload)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ContractError(f"{path}: pinned runner output is not JSON") from exc
    expected_fields = {"schema", "status", "candidate_id", "vector_bundle_sha256",
                       "runs_sha256", "artifacts", "contracts"}
    if not isinstance(output, dict) or set(output) != expected_fields or output.get(
            "schema") != RUNNER_OUTPUT_SCHEMA or output.get("status") != "PASS":
        raise ContractError(f"{path}: pinned runner output schema/status mismatch")
    candidate = document["candidate"]
    contracts = {field: candidate[field] for field in (
        "policy_class", "policy_id", "edge_semantics_id", "commit_semantics_id",
        "latency_semantics_id")}
    if output.get("candidate_id") != candidate["id"] or output.get(
            "vector_bundle_sha256") != document["vector_bundle_sha256"] or output.get(
            "runs_sha256") != object_sha256(document["runs"]) or output.get(
            "artifacts") != {role: artifacts[role] for role in ("source", "binding", "runner")} or \
            output.get("contracts") != contracts:
        raise ContractError(f"{path}: pinned runner output is rebound or fabricates evidence")


def validate_thresholds(thresholds: Any) -> dict[str, Any]:
    if not isinstance(thresholds, dict) or thresholds.get("schema") != \
            "a5_k2_atomic_thresholds_v2" or object_sha256(thresholds) != \
            EXPECTED_THRESHOLDS_SHA256:
        raise ContractError("thresholds differ from the evaluator-owned frozen identity")
    return thresholds


def validate_evidence(document: Any, bundle: dict[str, Any], path: Path,
                      *, allow_synthetic: bool = False) -> dict[str, Any]:
    if not isinstance(document, dict) or document.get("schema") != EVIDENCE_SCHEMA:
        raise ContractError(f"{path}: schema must be {EVIDENCE_SCHEMA}")
    if set(document) != {"schema", "candidate", "provenance",
                         "vector_bundle_sha256", "runs"}:
        raise ContractError(f"{path}: evidence envelope has unknown/missing fields")
    candidate = document.get("candidate")
    candidate_fields = {*IDENTITY_FIELDS, "policy_class", "policy_id",
                        "edge_semantics_id", "commit_semantics_id",
                        "latency_semantics_id",
                        "native_reset_state_sha256", "qualification", "claims"}
    if not isinstance(candidate, dict) or set(candidate) != candidate_fields:
        raise ContractError(f"{path}: incomplete candidate identity")
    if not isinstance(candidate["id"], str) or not candidate["id"]:
        raise ContractError(f"{path}: bad candidate id")
    for field in IDENTITY_FIELDS[1:]:
        if not valid_sha(candidate[field]):
            raise ContractError(f"{path}: candidate.{field} must be lowercase SHA-256")
    if candidate.get("policy_class") not in (
            "actual_fovea_snapshot_prefix", "alternative_weighted"):
        raise ContractError(f"{path}: explicit policy_class required")
    if not isinstance(candidate.get("policy_id"), str) or not candidate["policy_id"] or not valid_sha(
            candidate.get("native_reset_state_sha256")):
        raise ContractError(f"{path}: policy id/native reset witness required")
    for field in ("edge_semantics_id", "commit_semantics_id", "latency_semantics_id"):
        if not isinstance(candidate.get(field), str) or not candidate[field]:
            raise ContractError(f"{path}: explicit {field} required")
    provenance = document.get("provenance")
    if not isinstance(provenance, dict) or set(provenance) != {"mode", "artifacts"}:
        raise ContractError(f"{path}: exact runner provenance required")
    if provenance["mode"] not in ("PINNED_OWNER_RUNNER", "SYNTHETIC_SELF_TEST") or not isinstance(
            provenance.get("artifacts"), dict) or set(provenance["artifacts"]) != set(ARTIFACT_ROLES):
        raise ContractError(f"{path}: malformed runner provenance")
    artifacts = {role: validate_artifact_identity(
        provenance["artifacts"][role], f"{path}: provenance.{role}") for role in ARTIFACT_ROLES}
    qualification = candidate.get("qualification")
    if allow_synthetic:
        if qualification != TEST_QUALIFICATION or any(
                candidate[field] != "0" * 64 for field in IDENTITY_FIELDS[1:]) or provenance["mode"] != \
                "SYNTHETIC_SELF_TEST" or any(identity["commit"] != "0" * 40 or
                identity["sha256"] != "0" * 64 for identity in artifacts.values()):
            raise ContractError(f"{path}: self-test mode accepts only zero-SHA synthetic fixtures")
    else:
        if qualification != OWNER_QUALIFICATION:
            raise ContractError(f"{path}: synthetic/non-owner evidence is not comparison eligible")
        approved = approved_owner_evidence().get(candidate["id"])
        if not approved or approved["status"] != "SUPPLIED":
            raise ContractError(f"{path}: no exact approved v2 owner binding/runner is registered")
        for field in ("source_sha256", "binding_sha256", "runner_sha256", "policy_class",
                      "policy_id", "edge_semantics_id", "commit_semantics_id",
                      "latency_semantics_id", "native_reset_state_sha256"):
            if candidate[field] != approved[field]:
                raise ContractError(f"{path}: candidate.{field} differs from approved owner binding")
        expected_artifacts = approved_artifacts(approved)
        expected_provenance = {"mode": "PINNED_OWNER_RUNNER",
                               "artifacts": expected_artifacts}
        if provenance != expected_provenance:
            raise ContractError(f"{path}: runner-output provenance differs from approved receipt")
        required_paths = ("source_path", "binding_path", "runner_path",
                          "evidence_path", "runner_output_path")
        if not all(isinstance(approved.get(field), str) and approved[field]
                   for field in required_paths) or not valid_sha(
                approved.get("evidence_sha256")) or not isinstance(
                approved.get("evidence_commit"), str) or not valid_commit(
                approved["evidence_commit"]) or any(not valid_commit(
                approved.get(f"{role}_commit")) for role in ARTIFACT_ROLES):
            raise ContractError(f"{path}: approved receipt registry is incomplete")
        try:
            pinned_source = git_regular_file_bytes(
                approved["source_commit"], approved["source_path"])
            pinned_binding = git_regular_file_bytes(
                approved["binding_commit"], approved["binding_path"])
            pinned_runner = git_regular_file_bytes(
                approved["runner_commit"], approved["runner_path"])
            pinned_evidence = git_regular_file_bytes(
                approved["evidence_commit"], approved["evidence_path"])
            pinned_runner_output = git_regular_file_bytes(
                approved["runner_output_commit"], approved["runner_output_path"])
        except BindingError as exc:
            raise ContractError(f"{path}: pinned owner receipt is unavailable: {exc}") from exc
        if object_sha256(load_json(path)) != object_sha256(document) or path.read_bytes() != \
                pinned_evidence or file_sha256(path) != approved["evidence_sha256"]:
            raise ContractError(f"{path}: bytes are not the exact approved owner evidence receipt")
        for label, data, expected in (
                ("source", pinned_source, candidate["source_sha256"]),
                ("binding", pinned_binding, candidate["binding_sha256"]),
                ("runner", pinned_runner, candidate["runner_sha256"])):
            if hashlib.sha256(data).hexdigest() != expected:
                raise ContractError(
                    f"{path}: {label}_sha256 is not attached to the registered regular file")
        if hashlib.sha256(pinned_runner_output).hexdigest() != approved["runner_output_sha256"]:
            raise ContractError(f"{path}: pinned runner output differs from approved SHA")
        validate_bound_runner_output(pinned_runner_output, document, expected_artifacts, path)
    claims = candidate.get("claims")
    if not isinstance(claims, dict) or set(claims) != {"full_future_trace_equivalence"} or not isinstance(
            claims.get("full_future_trace_equivalence"), bool):
        raise ContractError(f"{path}: explicit future-equivalence claim required")
    if document.get("vector_bundle_sha256") != bundle["bundle_sha256"]:
        raise ContractError(f"{path}: vector bundle SHA mismatch")
    runs = document.get("runs")
    if not isinstance(runs, list):
        raise ContractError(f"{path}: runs must be an array")
    by_name: dict[str, dict[str, Any]] = {}
    for run in runs:
        if not isinstance(run, dict) or set(run) != {"name", "run_sha256", "cycles"} or not isinstance(
                run.get("name"), str):
            raise ContractError(f"{path}: malformed run")
        if run["name"] in by_name:
            raise ContractError(f"{path}: duplicate run {run['name']}")
        by_name[run["name"]] = run
    known = {run["name"] for run in bundle["runs"]}
    unknown = set(by_name) - known
    missing = {run["name"] for run in bundle["runs"] if "required" in run["tags"]} - set(by_name)
    if unknown or missing:
        raise ContractError(f"{path}: unknown={sorted(unknown)} missing={sorted(missing)}")
    return {"candidate": candidate, "runs": by_name}


def check_offer(value: Any, name: str, cycle: int) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != {"grant_count", "addresses"}:
        raise ContractError(f"{name} cycle {cycle}: offer must contain grant_count/addresses")
    count, addresses = value["grant_count"], value["addresses"]
    if not isinstance(count, int) or count not in (0, 1, 2):
        raise ContractError(f"{name} cycle {cycle}: grant_count must be 0/1/2")
    if not isinstance(addresses, list) or len(addresses) != count or not all(
            isinstance(source, int) and 0 <= source < 16 for source in addresses):
        raise ContractError(f"{name} cycle {cycle}: addresses must have exactly grant_count entries")
    return {"grant_count": count, "addresses": addresses}


def percentile(values: list[int], percent: int) -> int | None:
    if not values:
        return None
    ordered = sorted(values)
    index = ((len(ordered) * percent) + 99) // 100 - 1
    return ordered[max(0, min(index, len(ordered) - 1))]


def latency(values: list[int]) -> dict[str, Any]:
    return {
        "count": len(values), "mean": sum(values) / len(values) if values else None,
        "p50": percentile(values, 50), "p95": percentile(values, 95),
        "p99": percentile(values, 99), "max": max(values) if values else None,
    }


def fail(items: list[dict[str, Any]], code: str, cycle: int | None, detail: str) -> None:
    items.append({"code": code, "cycle": cycle, "detail": detail})


def evaluate_run(vector: dict[str, Any], observed: dict[str, Any],
                 thresholds: dict[str, Any], native_reset_state_sha256: str) -> dict[str, Any]:
    name = vector["name"]
    if observed.get("run_sha256") != vector["run_sha256"]:
        raise ContractError(f"{name}: run SHA mismatch")
    rows = observed.get("cycles")
    if not isinstance(rows, list) or len(rows) != len(vector["cycles"]):
        raise ContractError(f"{name}: cycle count mismatch")
    hard: list[dict[str, Any]] = []
    semantic: list[dict[str, Any]] = []
    pending: dict[int, dict[str, Any]] = {}
    generated: dict[str, int] = {}
    overrun: set[str] = set()
    reset_aborted: set[str] = set()
    accepted: dict[str, int] = {}
    accepted_ids: list[str] = []
    accepted_rows: list[int] = []
    state = PolicyState()
    expected_microsteps = 0
    held_offer: dict[str, Any] | None = None
    prior_native_state_sha: str | None = None
    prior_committed = False
    prefix_opportunities = prefix_matches = primary_matches = second_matches = 0
    second_offers = 0

    for index, (stimulus, row) in enumerate(zip(vector["cycles"], rows)):
        row_fields = {"cycle", "offer", "committed_microsteps",
                      "trusted_oracle_state_sha256", "native_policy_state_sha256",
                      "drain_idle"}
        if not isinstance(row, dict) or set(row) != row_fields or row.get("cycle") != index:
            raise ContractError(f"{name}: observation sequence mismatch at {index}")
        offer = check_offer(row.get("offer"), name, index)
        microsteps = row.get("committed_microsteps")
        state_sha = row.get("trusted_oracle_state_sha256")
        native_state_sha = row.get("native_policy_state_sha256")
        drain_idle = row.get("drain_idle")
        if not isinstance(microsteps, int) or microsteps < 0 or not valid_sha(state_sha) or not valid_sha(
                native_state_sha) or \
                not isinstance(drain_idle, bool):
            raise ContractError(f"{name} cycle {index}: malformed state/drain evidence")
        if not stimulus["reset_n"]:
            state = PolicyState()
            expected_microsteps = 0
            expected_state_sha = trusted_state_sha256(state, expected_microsteps)
            if state_sha != expected_state_sha:
                fail(hard, "reset_oracle_state_digest", index,
                     f"expected {expected_state_sha}, observed {state_sha}")
            if native_state_sha != native_reset_state_sha256:
                fail(hard, "native_reset_state_digest", index,
                     f"expected {native_reset_state_sha256}, observed {native_state_sha}")
            if offer["grant_count"]:
                fail(hard, "reset_offer", index, str(offer))
            if microsteps != 0:
                fail(hard, "reset_microsteps", index, str(microsteps))
            if not drain_idle:
                fail(hard, "reset_not_idle", index, "reset must expose no internal work")
            reset_aborted.update(item["event_id"] for item in pending.values())
            pending.clear()
            held_offer = None
            prior_native_state_sha = native_state_sha
            prior_committed = False
            continue
        expected_state_sha = trusted_state_sha256(state, expected_microsteps)
        if state_sha != expected_state_sha:
            fail(hard, "trusted_oracle_state_digest", index,
                 f"expected {expected_state_sha}, observed {state_sha}")
        if microsteps != expected_microsteps:
            fail(hard, "microstep_delta", index,
                 f"expected cumulative {expected_microsteps}, observed {microsteps}")
        if prior_native_state_sha is not None and not prior_committed and native_state_sha != \
                prior_native_state_sha:
            fail(hard, "native_state_changed_without_commit", index,
                 f"previous {prior_native_state_sha}, observed {native_state_sha}")
        for item in stimulus["occurrences"]:
            identifier, source = item["event_id"], item["source"]
            generated[identifier] = index
            if source in pending:
                overrun.add(identifier)
            else:
                pending[source] = item

        addresses = offer["addresses"]
        if len(set(addresses)) != len(addresses):
            fail(hard, "same_source_duplicate", index, str(addresses))
        if held_offer is not None:
            if offer != held_offer:
                fail(hard, "partial_or_changed_bundle", index,
                     f"held {held_offer}, observed {offer}")
        elif "grade_excluded" not in vector["tags"]:
            expected, _ = scalar_prefix(sum(1 << source for source in pending), state)
            if expected:
                prefix_opportunities += 1
            if addresses == expected[:len(addresses)]:
                prefix_matches += 1
                if addresses:
                    primary_matches += 1
                if len(addresses) == 2:
                    second_matches += 1
            else:
                code = "primary_mismatch" if addresses and addresses[:1] != expected[:1] \
                    else "prefix_mismatch"
                fail(semantic, code, index, f"expected prefix {expected}, observed {addresses}")
            if len(addresses) == 2:
                second_offers += 1

        expected_drain = not pending and not addresses
        if drain_idle != expected_drain:
            fail(hard, "false_drain_idle", index,
                 f"expected {expected_drain}, observed {drain_idle}")
        pending_before = sum(1 << source for source in pending)
        did_commit = bool(addresses and stimulus["bundle_ready"])
        if did_commit:
            # One handshake commits exactly the complete offered list.
            for source in addresses:
                if source not in pending:
                    fail(hard, "commit_nonpending", index, f"source {source}")
                    continue
                identifier = pending.pop(source)["event_id"]
                if identifier in accepted:
                    fail(hard, "duplicate_commit", index, identifier)
                    continue
                accepted[identifier] = index
                accepted_ids.append(identifier)
                accepted_rows.append(source >> 2)
            expected_addresses, after = scalar_prefix(pending_before, state, len(addresses))
            if len(expected_addresses) == len(addresses):
                state = after
            expected_microsteps += len(addresses)
            held_offer = None
        elif addresses:
            held_offer = {"grant_count": offer["grant_count"],
                          "addresses": list(addresses)}
        else:
            held_offer = None
        prior_native_state_sha = native_state_sha
        prior_committed = did_commit

    if pending:
        fail(hard, "pending_after_drain", None, str(sorted(pending)))
    if held_offer is not None:
        fail(hard, "held_bundle_after_drain", None, str(held_offer))
    unresolved = set(generated) - overrun - reset_aborted - set(accepted)
    if unresolved:
        fail(hard, "occurrence_conservation", None, str(sorted(unresolved)[:4]))
    if not rows[-1].get("drain_idle"):
        fail(hard, "final_drain_missing", len(rows) - 1, "final cycle must be idle")
    if "persistent_weight" in vector["tags"]:
        window = thresholds["hard_gates"]["persistent_commit_window_events"]
        if len(accepted_rows) < window:
            fail(hard, "weight_window_short", None, str(len(accepted_rows)))
        else:
            counts = [accepted_rows[:window].count(row) for row in range(4)]
            if counts != thresholds["hard_gates"]["persistent_row_counts"]:
                fail(hard, "false_1_5_5_1", None, str(counts))
    occurrence_latency = [accepted[event] - generated[event] for event in accepted]
    if "sparse" in vector["tags"] and max(occurrence_latency, default=0) > \
            thresholds["hard_gates"]["sparse_max_occurrence_to_accept_cycles"]:
        fail(hard, "sparse_not_work_conserving", None, str(max(occurrence_latency)))
    if any(item["code"] == "primary_mismatch" for item in semantic):
        grade = "FAIL"
    elif semantic:
        grade = "PRIMARY_ONLY"
    else:
        grade = "FULL"
    start, end = vector["measurement_window"]
    accepted_window = sum(start <= cycle < end for cycle in accepted.values())
    return {
        "name": name, "tags": vector["tags"],
        "boundary_status": "PASS" if not hard else "HOLD",
        "hard_failures": hard, "semantic_failures": semantic,
        "prefix_grade": grade,
        "prefix_counts": {"opportunities": prefix_opportunities, "matches": prefix_matches,
                          "primary_matches": primary_matches, "second_offers": second_offers,
                          "second_matches": second_matches},
        "accounting": {
            "generated": len(generated), "source_overrun": len(overrun),
            "source_overrun_ratio": len(overrun) / len(generated) if generated else 0.0,
            "reset_aborted": len(reset_aborted), "accepted": len(accepted),
            "pending_at_end": len(pending),
        },
        "persistent_first_120_row_counts": (
            [accepted_rows[:120].count(row) for row in range(4)]
            if "persistent_weight" in vector["tags"] else None),
        "occurrence_to_accept_cycles": latency(occurrence_latency),
        "fixed_window": {"cycles": end - start, "accepted": accepted_window,
                         "event_per_cycle": accepted_window / (end - start)},
        "_accepted_ids": sorted(accepted),
        "_latency_by_id": {event: accepted[event] - generated[event] for event in accepted},
    }


def worst_grade(runs: list[dict[str, Any]]) -> str:
    return min((run["prefix_grade"] for run in runs
                if "grade_excluded" not in run["tags"]), key=GRADES.get, default="FULL")


def aggregate(candidate: dict[str, Any], runs: list[dict[str, Any]]) -> dict[str, Any]:
    hard = [item for run in runs for item in run["hard_failures"]]
    semantic = [item for run in runs for item in run["semantic_failures"]]
    claim_failures = []
    if candidate["claims"]["full_future_trace_equivalence"]:
        claim_failures.append({
            "code": "future_trace_overclaim", "cycle": None,
            "detail": "online K2 precommit is future-arrival-sensitive; snapshot prefix is not K1 future-trace equivalence"})
    grade = worst_grade(runs)
    boundary = "PASS" if not hard else "HOLD"
    return {
        "candidate": candidate, "boundary_status": boundary,
        "semantic_grade": grade,
        "claim_status": "PASS" if not claim_failures else "HOLD",
        "status": "BOUNDARY_PASS" if boundary == "PASS" else "HOLD",
        "hard_failures": hard, "semantic_failures": semantic,
        "claim_failures": claim_failures, "runs": runs,
    }


def band(left: float | int | None, right: float | int | None,
         absolute: float, relative: float = 0.0, *, lower: bool = False) -> str:
    if left is None or right is None:
        return "UNAVAILABLE"
    tolerance = max(absolute, relative * max(abs(float(left)), abs(float(right))))
    delta = float(left) - float(right)
    if abs(delta) <= tolerance:
        return "TIE"
    better_left = delta < 0 if lower else delta > 0
    return "LEFT_BETTER" if better_left else "RIGHT_BETTER"


def compare(results: list[dict[str, Any]], thresholds: dict[str, Any]) -> dict[str, Any]:
    common_ids: dict[str, set[str]] = {}
    run_maps = [{run["name"]: run for run in result["runs"]} for result in results]
    accepted_sets: dict[str, list[set[str]]] = {}
    for name in set.intersection(*(set(mapping) for mapping in run_maps)):
        accepted_sets[name] = [set(mapping[name]["_accepted_ids"]) for mapping in run_maps]
        common_ids[name] = set.intersection(*accepted_sets[name])
    pairs = []
    cfg = thresholds["comparison"]
    total_cohort = sum(len(cohort) for cohort in common_ids.values())
    total_union = sum(len(set.union(*accepted_sets[name])) for name in common_ids)
    total_by_candidate = [sum(len(accepted_sets[name][index]) for name in common_ids)
                          for index in range(3)]
    total_coverage = min((total_cohort / count if count else 0.0)
                         for count in total_by_candidate)
    total_jaccard = total_cohort / total_union if total_union else 0.0
    latency_runs = sorted(name for name in common_ids
                          if "latency" in run_maps[0][name]["tags"])
    cohort_failures = []
    if total_cohort < cfg["minimum_all_three_matched_events_total"]:
        cohort_failures.append(
            f"total {total_cohort} < {cfg['minimum_all_three_matched_events_total']}")
    if total_coverage < cfg["minimum_all_three_coverage_ratio_total"]:
        cohort_failures.append(
            f"total coverage {total_coverage:.6f} < "
            f"{cfg['minimum_all_three_coverage_ratio_total']}")
    if total_jaccard < cfg["minimum_all_three_jaccard_total"]:
        cohort_failures.append(
            f"total Jaccard {total_jaccard:.6f} < {cfg['minimum_all_three_jaccard_total']}")
    latency_quality = {}
    for name in latency_runs:
        minimum = cfg["minimum_all_three_matched_events_per_latency_run"]
        union = set.union(*accepted_sets[name])
        coverage = min((len(common_ids[name]) / len(items) if items else 0.0)
                        for items in accepted_sets[name])
        jaccard = len(common_ids[name]) / len(union) if union else 0.0
        latency_quality[name] = {"matched": len(common_ids[name]), "union": len(union),
                                 "minimum_candidate_coverage": coverage,
                                 "jaccard": jaccard}
        if len(common_ids[name]) < minimum:
            cohort_failures.append(f"{name} {len(common_ids[name])} < {minimum}")
        if coverage < cfg["minimum_all_three_coverage_ratio_per_latency_run"]:
            cohort_failures.append(
                f"{name} coverage {coverage:.6f} < "
                f"{cfg['minimum_all_three_coverage_ratio_per_latency_run']}")
        if jaccard < cfg["minimum_all_three_jaccard_per_latency_run"]:
            cohort_failures.append(
                f"{name} Jaccard {jaccard:.6f} < "
                f"{cfg['minimum_all_three_jaccard_per_latency_run']}")
    cohort_status = "HOLD" if cohort_failures else "PASS"
    eligible_verdict = "ELIGIBLE_COMPATIBLE_FULL_BOUNDARY"
    for left_index in range(3):
        for right_index in range(left_index + 1, 3):
            left, right = results[left_index], results[right_index]
            if cohort_status != "PASS":
                verdict = "HOLD_INSUFFICIENT_MATCHED_COHORT"
            elif left["boundary_status"] != "PASS" or right["boundary_status"] != "PASS":
                verdict = "HARD_GATE_HOLD"
            elif left["claim_status"] != "PASS" or right["claim_status"] != "PASS":
                verdict = "CLAIM_HOLD"
            elif left["semantic_grade"] != "FULL" or right["semantic_grade"] != "FULL":
                verdict = "INCOMPARABLE_POLICY_FAILURE"
            elif left["candidate"]["policy_class"] != right["candidate"]["policy_class"]:
                verdict = "INCOMPARABLE_POLICY_CLASS"
            elif left["candidate"]["policy_id"] != right["candidate"]["policy_id"]:
                verdict = "INCOMPARABLE_POLICY_ID"
            elif left["candidate"]["edge_semantics_id"] != right["candidate"]["edge_semantics_id"]:
                verdict = "INCOMPARABLE_EDGE_SEMANTICS"
            elif left["candidate"]["commit_semantics_id"] != right["candidate"]["commit_semantics_id"]:
                verdict = "INCOMPARABLE_COMMIT_SEMANTICS"
            elif left["candidate"]["latency_semantics_id"] != right["candidate"]["latency_semantics_id"]:
                verdict = "INCOMPARABLE_LATENCY_SEMANTICS"
            else:
                verdict = eligible_verdict
            dimensions = []
            for name in sorted(common_ids):
                cohort = common_ids[name]
                if verdict != eligible_verdict:
                    dimensions.append({
                        "name": name, "all_three_accepted_cohort": len(cohort),
                        "ranking_status": "NOT_RANKED_INCOMPARABLE_OR_HOLD",
                    })
                    continue
                lrun, rrun = run_maps[left_index][name], run_maps[right_index][name]
                llat = latency([lrun["_latency_by_id"][event] for event in cohort])
                rlat = latency([rrun["_latency_by_id"][event] for event in cohort])
                epc = cfg["fixed_window_event_per_cycle_equivalence_band"]
                over = cfg["source_overrun_ratio_equivalence_band"]
                lat = cfg["p99_occurrence_to_accept_equivalence_band"]
                dimensions.append({
                    "name": name, "all_three_accepted_cohort": len(cohort),
                    "ranking_status": "ELIGIBLE",
                    "event_per_cycle": band(lrun["fixed_window"]["event_per_cycle"],
                                            rrun["fixed_window"]["event_per_cycle"],
                                            epc["absolute"], epc["relative"]),
                    "source_overrun_ratio": band(
                        lrun["accounting"]["source_overrun_ratio"],
                        rrun["accounting"]["source_overrun_ratio"], over["absolute"], lower=True),
                    "p99_occurrence_to_accept": band(llat["p99"], rlat["p99"],
                                                     lat["absolute_cycles"], lat["relative"],
                                                     lower=True),
                })
            pairs.append({"left": left["candidate"]["id"],
                          "right": right["candidate"]["id"],
                          "verdict": verdict, "per_run": dimensions})
    eligible_pairs = sum(pair["verdict"] == eligible_verdict for pair in pairs)
    if cohort_status != "PASS" or any(pair["verdict"].endswith("HOLD") or
                                      pair["verdict"].startswith("HOLD_") for pair in pairs):
        comparison_status = "HOLD"
    elif eligible_pairs == len(pairs):
        comparison_status = "COMPARABLE"
    else:
        comparison_status = "INCOMPARABLE"
    return {"status": comparison_status, "rule": cfg["ranking"], "aggregate_score": None,
            "cohort_gate": {"status": cohort_status, "all_three_matched_total": total_cohort,
                            "all_three_union_total": total_union,
                            "minimum_candidate_coverage_total": total_coverage,
                            "jaccard_total": total_jaccard,
                            "latency_runs": latency_quality,
                            "failures": cohort_failures},
            "accept_to_retire": cfg["accept_to_retire"], "pairwise": pairs}


def evaluate_documents(bundle: dict[str, Any], evidences: list[tuple[Path, dict[str, Any]]],
                       thresholds: dict[str, Any], *, allow_synthetic: bool = False) -> dict[str, Any]:
    bundle = validate_bundle(bundle)
    thresholds = validate_thresholds(thresholds)
    if not allow_synthetic:
        try:
            verify_owner_registry(load_json(HERE / "owner-bindings.json"))
        except BindingError as exc:
            raise ContractError(f"owner registry/source/receipt verification failed: {exc}") from exc
    if len(evidences) != 3:
        raise ContractError("atomic top-3 comparison requires exactly three evidence files")
    vectors = {run["name"]: run for run in bundle["runs"]}
    results = []
    ids: set[str] = set()
    for path, document in evidences:
        checked = validate_evidence(document, bundle, path, allow_synthetic=allow_synthetic)
        if checked["candidate"]["id"] in ids:
            raise ContractError("candidate ids must be distinct")
        ids.add(checked["candidate"]["id"])
        runs = [evaluate_run(vector, checked["runs"][name], thresholds,
                             checked["candidate"]["native_reset_state_sha256"])
                for name, vector in vectors.items()]
        result = aggregate(checked["candidate"], runs)
        result["evidence_sha256"] = file_sha256(path)
        results.append(result)
    comparison = compare(results, thresholds)
    for result in results:
        for run in result["runs"]:
            for key in [key for key in run if key.startswith("_")]:
                del run[key]
    comparable = comparison["status"] == "COMPARABLE"
    claim_clean = all(result["claim_status"] == "PASS" for result in results)
    hard_clean = all(result["boundary_status"] == "PASS" for result in results)
    cohort_clean = comparison["cohort_gate"]["status"] == "PASS"
    status = ("PASS" if hard_clean and comparable and claim_clean and cohort_clean else
              "HOLD_INCOMPARABLE" if hard_clean and comparison["status"] == "INCOMPARABLE"
              else "HOLD")
    if allow_synthetic:
        status = "SELF_TEST_PASS" if status == "PASS" else "SELF_TEST_HOLD"
    return {
        "schema": RESULT_SCHEMA, "vector_bundle_sha256": bundle["bundle_sha256"],
        "thresholds_sha256": object_sha256(thresholds),
        "scheduler_boundary": "atomic bundle_ready only",
        "qualification_scope": "SELF_TEST_ONLY" if allow_synthetic else "OWNER_RTL_V2_ONLY",
        "lane_stalls": "excluded; separately buffered link-adapter concern",
        "candidates": results, "comparison": comparison,
        "status": status,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--vectors", required=True, type=Path)
    parser.add_argument("--candidate", action="append", required=True, type=Path)
    parser.add_argument("--thresholds", type=Path, default=HERE / "thresholds.json")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if args.output.exists():
        print(f"error: refusing to overwrite {args.output}", file=sys.stderr)
        return 2
    try:
        bundle = validate_bundle(load_json(args.vectors))
        result = evaluate_documents(
            bundle, [(path, load_json(path)) for path in args.candidate],
            load_json(args.thresholds))
    except ContractError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"A5_K2_ATOMIC_EVALUATION_{result['status']} candidates=3")
    return 0 if result["status"] == "PASS" else 3


if __name__ == "__main__":
    raise SystemExit(main())
