#!/usr/bin/env python3
"""Fail-closed A9 owner check for the final A2/A3/P6 digital K2 seam."""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import subprocess
import sys
from typing import Any, Callable


SCHEMA = "a9.k2-final-candidate-capability-manifest.v1"
CANDIDATE_IDS = (
    "a2_batched_iwrr_k2",
    "a3_exact_scalar_prefix_k2",
    "a7_p6_exact_pair_endpoint",
)
# SHA256 of the canonical JSON encoding of {integration,candidates}.  This is
# deliberately compiled into the executable: changing both a claim and its
# manifest cannot silently redefine A9's accepted contract.
EXPECTED_CAPABILITY_SHA256 = "TO_BE_FILLED"


class ContractError(RuntimeError):
    """A manifest, integration relation, revision, or file failed closed."""


def _need(actual: Any, expected: Any, label: str) -> None:
    if actual != expected:
        raise ContractError(f"{label}: expected {expected!r}, got {actual!r}")


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def capability_digest(document: dict[str, Any]) -> str:
    locked = {
        "integration": document.get("integration"),
        "candidates": document.get("candidates"),
    }
    payload = json.dumps(
        locked, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ).encode("ascii")
    return _sha256_bytes(payload)


def _mapping(value: Any, label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ContractError(f"{label}: expected object")
    return value


def _validate_relations(document: dict[str, Any]) -> None:
    candidates = _mapping(document.get("candidates"), "candidates")
    _need(tuple(candidates), CANDIDATE_IDS, "candidate order/set")
    integration = _mapping(document.get("integration"), "integration")
    _need(integration["RETIRE_LANES"], 2, "integration RETIRE_LANES")
    _need(integration["partial_scheduler_commit"], False,
          "integration partial scheduler commit")

    a2, a3, p6 = (candidates[name] for name in CANDIDATE_IDS)
    for name, candidate in zip(CANDIDATE_IDS, (a2, a3, p6), strict=True):
        _need(candidate["RETIRE_LANES"], 2, f"{name} RETIRE_LANES")
        ready = _mapping(candidate["ready_capability"], f"{name} ready")
        _need(ready["atomic_bundle_backpressure"], True,
              f"{name} atomic ready")
        _need(ready["independent_lane_ready"], False,
              f"{name} independent lane ready")

    _need(a2["policy"]["semantic_grade"],
          "DISTINCT_WEIGHTED_POLICY_NOT_EXACT_SCALAR_PREFIX",
          "A2 policy grade")
    _need(a3["policy"]["semantic_grade"],
          "EXACT_CANONICAL_FOVEA_SCALAR_PREFIX", "A3 policy grade")
    _need(p6["policy"]["owns_or_ranks_policy"], False,
          "P6 policy neutrality")
    _need(a2["atomic_offer"]["timing"],
          "combinational_fresh_offer_registered_only_when_stalled",
          "A2 offer latency class")
    _need(a3["atomic_offer"]["timing"], "registered_offer",
          "A3 offer latency class")
    _need(p6["atomic_offer"]["count_zero_commit"], True,
          "P6 explicit count-zero no-op")
    _need(a2["storage"]["registered_state_bits"], 22, "A2 storage")
    _need(a3["storage"]["registered_state_bits"], 34, "A3 storage")
    _need(p6["storage"]["queue_bits"], 0, "P6 queue storage")
    _need(p6["latency"]["accepted_nonempty_bundle_to_retire_cycles"], 1,
          "P6 latency")
    _need(p6["ready_capability"]["downstream_retire_backpressure"], False,
          "P6 downstream ready capability")
    _need(p6["link_width"]["physical_link_signals"], 6,
          "P6 link width")
    _need(p6["link_width"]["ddr_data_signals"] +
          p6["link_width"]["forwarded_clock_signals"],
          p6["link_width"]["physical_link_signals"],
          "P6 data plus clock width")
    _need(integration["always_ready_request_to_retire_latency_cycles"], {
        "a2_batched_iwrr_k2_plus_p6":
            a2["latency"]["request_level_to_p6_retire_cycles_always_ready"],
        "a3_exact_scalar_prefix_k2_plus_p6":
            a3["latency"]["request_level_to_p6_retire_cycles_always_ready"],
    }, "composed scheduler/P6 latency")


def validate_manifest(document: dict[str, Any]) -> None:
    """Validate the exact sealed claims without touching external repos."""
    _need(document.get("schema"), SCHEMA, "schema")
    _need(document.get("owner"), "A9", "owner")
    _need(document.get("scope"),
          "FINAL_A2_A3_P6_DIGITAL_COMPONENT_CONTRACT", "scope")
    _need(document.get("source_count"), 16, "source count")
    _need(document.get("address_width_bits"), 4, "address width")
    _validate_relations(document)
    _need(capability_digest(document), EXPECTED_CAPABILITY_SHA256,
          "sealed capability digest")


def _safe_component_file(repo_root: Path, component_root: str,
                         relative_file: str) -> Path:
    for text, label in ((component_root, "component root"),
                        (relative_file, "source file")):
        pure = PurePosixPath(text)
        if pure.is_absolute() or ".." in pure.parts or not pure.parts:
            raise ContractError(f"unsafe {label}: {text!r}")
    root = repo_root.resolve()
    path = (root / component_root / relative_file).resolve()
    try:
        path.relative_to(root)
    except ValueError as exc:
        raise ContractError(f"source escapes repository: {path}") from exc
    return path


def _git_head(repo_root: Path) -> str:
    try:
        result = subprocess.run(
            ["git", "-C", os.fspath(repo_root), "rev-parse", "HEAD"],
            check=True, capture_output=True, text=True,
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        raise ContractError(f"cannot read git HEAD at {repo_root}: {exc}") from exc
    return result.stdout.strip()


def verify_sources(document: dict[str, Any],
                   roots: dict[str, Path]) -> int:
    """Verify pinned revisions and every declared SHA256 against disk."""
    checked = 0
    for candidate_name, candidate in document["candidates"].items():
        repository = candidate["repository"]
        root_key = repository["root_key"]
        if root_key not in roots:
            raise ContractError(f"{candidate_name}: no root for {root_key!r}")
        repo_root = roots[root_key]
        if not repo_root.is_dir():
            raise ContractError(f"{candidate_name}: repository missing: {repo_root}")
        _need(_git_head(repo_root), repository["git_commit"],
              f"{candidate_name} git HEAD")

        groups = [(repository["component_root"], candidate["source_files"])]
        if "contract_files" in candidate:
            groups.append(("", candidate["contract_files"]))
        for component_root, files in groups:
            if not isinstance(files, dict) or not files:
                raise ContractError(f"{candidate_name}: empty file hash set")
            for relative_file, expected_hash in files.items():
                if (not isinstance(expected_hash, str) or len(expected_hash) != 64 or
                        any(char not in "0123456789abcdef" for char in expected_hash)):
                    raise ContractError(
                        f"{candidate_name}:{relative_file}: invalid SHA256")
                path = _safe_component_file(
                    repo_root, component_root, relative_file)
                if not path.is_file():
                    raise ContractError(f"pinned file missing: {path}")
                _need(_sha256_file(path), expected_hash,
                      f"SHA256 {candidate_name}:{relative_file}")
                checked += 1
    return checked


def _set_path(document: dict[str, Any], path: tuple[str, ...], value: Any) -> None:
    cursor: dict[str, Any] = document
    for key in path[:-1]:
        cursor = cursor[key]
    cursor[path[-1]] = value


Mutation = tuple[str, tuple[str, ...], Any]
NEGATIVE_MUTATIONS: tuple[Mutation, ...] = (
    ("a2_policy", ("candidates", "a2_batched_iwrr_k2", "policy",
                   "calendar_rows"), [2, 1, 0, 1, 2, 3, 1, 2, 1, 2, 1, 2]),
    ("a3_policy", ("candidates", "a3_exact_scalar_prefix_k2", "policy",
                   "semantic_grade"), "AGGREGATE_ONLY"),
    ("p6_policy", ("candidates", "a7_p6_exact_pair_endpoint", "policy",
                   "owns_or_ranks_policy"), True),
    ("atomic_offer", ("candidates", "a2_batched_iwrr_k2", "atomic_offer",
                      "commit_scope"), "lane0_only"),
    ("offer_latency", ("candidates", "a3_exact_scalar_prefix_k2",
                       "atomic_offer", "timing"), "combinational"),
    ("zero_offer", ("candidates", "a7_p6_exact_pair_endpoint", "atomic_offer",
                    "count_zero_commit"), False),
    ("a2_ready", ("candidates", "a2_batched_iwrr_k2", "ready_capability",
                  "independent_lane_ready"), True),
    ("a3_ready", ("candidates", "a3_exact_scalar_prefix_k2", "ready_capability",
                  "atomic_bundle_backpressure"), False),
    ("p6_ready", ("candidates", "a7_p6_exact_pair_endpoint", "ready_capability",
                  "downstream_retire_backpressure"), True),
    ("retire_lanes", ("candidates", "a3_exact_scalar_prefix_k2",
                      "RETIRE_LANES"), 1),
    ("storage", ("candidates", "a2_batched_iwrr_k2", "storage",
                 "registered_state_bits"), 21),
    ("latency", ("candidates", "a3_exact_scalar_prefix_k2", "latency",
                 "request_level_to_p6_retire_cycles_always_ready"), 1),
    ("reset", ("candidates", "a7_p6_exact_pair_endpoint", "reset",
               "polarity"), "active_high"),
    ("drain", ("candidates", "a2_batched_iwrr_k2", "drain", "condition"),
              "req == 0"),
    ("drain_export", ("candidates", "a3_exact_scalar_prefix_k2", "drain",
                      "exported"), True),
    ("link_width", ("candidates", "a7_p6_exact_pair_endpoint", "link_width",
                    "physical_link_signals"), 7),
    ("file_hash", ("candidates", "a2_batched_iwrr_k2", "source_files",
                   "rtl/a2_batched_iwrr_k2.sv"), "0" * 64),
    ("revision", ("candidates", "a7_p6_exact_pair_endpoint", "repository",
                  "git_commit"), "0" * 40),
)


def run_negative_mutations(document: dict[str, Any],
                           validator: Callable[[dict[str, Any]], None] =
                           validate_manifest) -> list[str]:
    """Return mutation names killed by the exact in-memory contract check."""
    killed: list[str] = []
    for name, path, value in NEGATIVE_MUTATIONS:
        mutant = copy.deepcopy(document)
        _set_path(mutant, path, value)
        try:
            validator(mutant)
        except (ContractError, KeyError, TypeError):
            killed.append(name)
        else:
            raise ContractError(f"negative mutation escaped: {name}")
    return killed


def load_manifest(path: Path) -> dict[str, Any]:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ContractError(f"cannot load manifest {path}: {exc}") from exc
    if not isinstance(document, dict):
        raise ContractError("manifest root must be an object")
    return document


def _parse_args() -> argparse.Namespace:
    script_root = Path(__file__).resolve().parents[1]
    workspace = script_root.parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--manifest", type=Path,
        default=script_root / "contracts/k2_final_candidates/capability_manifest.json",
    )
    parser.add_argument("--a2-root", type=Path,
                        default=Path(os.environ.get("A9_K2_A2_ROOT", workspace / "a2")))
    parser.add_argument("--a3-root", type=Path,
                        default=Path(os.environ.get("A9_K2_A3_ROOT", workspace / "a3")))
    parser.add_argument("--a7-root", type=Path,
                        default=Path(os.environ.get("A9_K2_A7_ROOT", workspace / "a7")))
    parser.add_argument(
        "--contract-only", action="store_true",
        help="validate the sealed manifest without reading candidate repositories",
    )
    parser.add_argument(
        "--negative-mutations", action="store_true",
        help="also prove that every declared false contract is rejected",
    )
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    try:
        document = load_manifest(args.manifest)
        validate_manifest(document)
        checked = 0 if args.contract_only else verify_sources(document, {
            "a2": args.a2_root,
            "a3": args.a3_root,
            "a7": args.a7_root,
        })
        killed = run_negative_mutations(document) if args.negative_mutations else []
    except ContractError as exc:
        print(f"A9_K2_CAPABILITY_CHECK_FAIL {exc}", file=sys.stderr)
        return 1
    print(
        "A9_K2_CAPABILITY_CHECK_PASS "
        f"candidates={len(CANDIDATE_IDS)} files={checked} "
        f"mutations_killed={len(killed)} digest={capability_digest(document)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
