#!/usr/bin/env python3
"""Read-only verification of immutable owner commits and atomic contracts."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from typing import Any

from atomic_oracle import EVIDENCE_SCHEMA, EXPECTED_ADVERSARIAL_BUNDLE_SHA256


HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]


class BindingError(RuntimeError):
    pass


def git_bytes(commit: str, path: str) -> bytes:
    process = subprocess.run(
        ["git", "show", f"{commit}:{path}"], cwd=PROJECT,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
    if process.returncode:
        raise BindingError(f"missing owner artifact {commit}:{path}")
    return process.stdout


def git_regular_file_bytes(commit: str, path: str) -> bytes:
    """Read an exact pinned Git blob, rejecting trees, symlinks and submodules."""
    if not isinstance(commit, str) or len(commit) != 40 or not isinstance(path, str) or not path or \
            path.startswith("/") or "\x00" in path or any(part == ".." for part in Path(path).parts):
        raise BindingError(f"invalid pinned regular-file identity: {commit}:{path}")
    process = subprocess.run(
        ["git", "ls-tree", "-z", "--full-tree", commit, "--", path], cwd=PROJECT,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
    if process.returncode:
        raise BindingError(f"cannot inspect pinned path {commit}:{path}")
    entries = [entry for entry in process.stdout.split(b"\0") if entry]
    if len(entries) != 1 or b"\t" not in entries[0]:
        raise BindingError(f"pinned path is absent or ambiguous: {commit}:{path}")
    metadata, raw_path = entries[0].split(b"\t", 1)
    try:
        mode, object_type, _object_id = metadata.decode("ascii").split()
        observed_path = raw_path.decode("utf-8")
    except (UnicodeDecodeError, ValueError) as exc:
        raise BindingError(f"malformed Git tree entry for {commit}:{path}") from exc
    if observed_path != path or object_type != "blob" or mode not in ("100644", "100755"):
        raise BindingError(
            f"pinned path is not a regular file: {commit}:{path} mode={mode} type={object_type}")
    return git_bytes(commit, path)


def require_fragments(text: str, fragments: tuple[str, ...], label: str) -> None:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise BindingError(f"{label}: missing atomic contract fragments {missing}")


def verify(bindings: dict[str, Any]) -> dict[str, Any]:
    checked = 0
    for group in (bindings["a5_parent"], *bindings["owners"].values()):
        commit = group.get("commit")
        for path, expected in group.get("files", {}).items():
            content = git_regular_file_bytes(commit, path)
            observed = hashlib.sha256(content).hexdigest()
            if observed != expected:
                raise BindingError(f"SHA mismatch {commit}:{path}: {observed}")
            checked += 1
    a7_follow_up = bindings["owners"]["a7"].get("follow_up")
    if a7_follow_up:
        for path, expected in a7_follow_up["files"].items():
            observed = hashlib.sha256(git_regular_file_bytes(
                a7_follow_up["commit"], path)).hexdigest()
            if observed != expected:
                raise BindingError(f"SHA mismatch {a7_follow_up['commit']}:{path}: {observed}")
            checked += 1
    fovea = git_bytes(
        bindings["a5_parent"]["commit"],
        "tests/a5_fovea_a7_structural/fixtures/aer_tx16_trad_rowcol_fovea.v").decode()
    arbiter2 = git_bytes(
        bindings["a5_parent"]["commit"],
        "tests/a5_fovea_a7_structural/fixtures/arbiter2.v").decode()
    require_fragments(
        fovea, ("wire prefer_center = (round != WEIGHT[RW-1:0]);",
                "round <= {RW{1'b0}};", "round + 1'b1"), "pinned canonical Fovea RTL")
    require_fragments(
        arbiter2, ("last_gnt <= 1'b1;", "gnt[1] = req[1] & (prefer1 | ~req[0])"),
        "pinned canonical arbiter2 RTL")
    a2 = bindings["owners"]["a2"]
    a2_contract = git_bytes(a2["commit"], "candidates/a2_batched_iwrr_k2/CONTRACT.md").decode()
    a2_rtl = git_bytes(a2["commit"], "candidates/a2_batched_iwrr_k2/rtl/a2_batched_iwrr_k2.sv").decode()
    require_fragments(a2_contract, ("grant_count[1:0]", "`bundle_ready`: the only acceptance signal",
                                    "advances by exactly `grant_count`", "even if `req` changes"),
                      "A2 follow-up")
    require_fragments(a2_rtl, ("grant_count", "bundle_ready", "hold_q",
                               "hold_two_q", "token_cursor_q"), "A2 follow-up RTL")
    a3 = bindings["owners"]["a3"]
    a3_rtl = git_bytes(a3["commit"],
                       "rtl/candidates/a3_exact_scalar_prefix_k2/rtl/a3_exact_scalar_prefix_k2.sv").decode()
    require_fragments(a3_rtl, ("grant_count", "bundle_ready", "bundle_post_round",
                               "bundle_post_center", "bundle_post_column"), "A3")
    a7 = bindings["owners"]["a7"]
    a7_doc = git_bytes(a7["commit"], "docs/research/a7_p6_exact_pair_endpoint.md").decode()
    require_fragments(a7_doc, ("one handshake accepts the entire singleton or pair atomically",
                               "while valid and not ready", "independently stalled consumer"), "A7")
    if a7_follow_up:
        frontend = git_bytes(
            a7_follow_up["commit"],
            "rtl/candidates/a7_p6_exact_pair_endpoint/a7_p6_atomic_bundle_frontend.sv").decode()
        require_fragments(frontend, ("bundle_ready_o", "grant_count_i",
                                     "grant_addr0_i", "grant_addr1_i", "policy_microsteps_o"),
                          "A7 follow-up frontend")
    a4 = bindings["owners"]["a4"]
    a4_rtl = git_bytes(a4["commit"],
                       "rtl/candidates/a4_paired_cortical_column_k2/a4_paired_cortical_column_k2.sv").decode()
    a4_doc = git_bytes(a4["commit"],
                       "rtl/candidates/a4_paired_cortical_column_k2/README.md").decode()
    require_fragments(a4_rtl, ("grant_count", "bundle_ready", "hold_valid_q",
                               "source_ready = bundle_ready"), "A4 final RTL")
    require_fragments(a4_doc, ("one atomic bundle", "by exactly `grant_count` successful microsteps",
                               "separate transport", "not scalar-prefix equivalence"), "A4 final")
    receipt_fields = ("binding_path", "binding_sha256", "runner_path", "runner_sha256",
                      "native_reset_state_sha256", "receipt_commit",
                      "evidence_path", "evidence_sha256", "runner_output_path",
                      "runner_output_sha256")
    for owner in ("a2", "a3", "a4"):
        group = bindings["owners"][owner]
        receipt = group["v2_evidence"]
        source_path, source_sha = receipt.get("source_path"), receipt.get("source_sha256")
        if not isinstance(source_path, str) or not isinstance(source_sha, str) or hashlib.sha256(
                git_regular_file_bytes(group["commit"], source_path)).hexdigest() != source_sha:
            raise BindingError(f"{owner}: source SHA is not attached to its pinned regular file")
        if receipt["status"] == "NOT_SUPPLIED":
            if any(receipt[field] is not None for field in receipt_fields):
                raise BindingError(f"{owner}: partial v2 receipt must remain NOT_SUPPLIED/null")
            continue
        if receipt["status"] != "SUPPLIED":
            raise BindingError(f"{owner}: unknown v2 evidence status")
        artifact_data: dict[str, bytes] = {}
        for path_field, sha_field in (("binding_path", "binding_sha256"),
                                      ("runner_path", "runner_sha256"),
                                      ("evidence_path", "evidence_sha256"),
                                      ("runner_output_path", "runner_output_sha256")):
            path, expected = receipt[path_field], receipt[sha_field]
            if not isinstance(path, str) or not path or not isinstance(expected, str) or len(
                    expected) != 64:
                raise BindingError(f"{owner}: incomplete exact v2 receipt provenance")
            receipt_commit = receipt["receipt_commit"]
            if not isinstance(receipt_commit, str) or len(receipt_commit) != 40:
                raise BindingError(f"{owner}: invalid receipt commit")
            data = git_regular_file_bytes(receipt_commit, path)
            if hashlib.sha256(data).hexdigest() != expected:
                raise BindingError(f"{owner}: {path_field} differs from registered SHA")
            artifact_data[path_field] = data
            checked += 1
        if not artifact_data["runner_output_path"]:
            raise BindingError(f"{owner}: registered runner output is empty")
        try:
            evidence = json.loads(artifact_data["evidence_path"])
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise BindingError(f"{owner}: registered evidence is not JSON") from exc
        candidate = evidence.get("candidate", {}) if isinstance(evidence, dict) else {}
        expected_candidate = {
            "id": receipt["candidate_id"], "source_sha256": receipt["source_sha256"],
            "binding_sha256": receipt["binding_sha256"],
            "runner_sha256": receipt["runner_sha256"], "policy_class": receipt["policy_class"],
            "policy_id": receipt["policy_id"], "edge_semantics_id": receipt["edge_semantics_id"],
            "commit_semantics_id": receipt["commit_semantics_id"],
            "native_reset_state_sha256": receipt["native_reset_state_sha256"],
            "qualification": "OWNER_RTL_V2_EVIDENCE",
        }
        if evidence.get("schema") != EVIDENCE_SCHEMA or evidence.get(
                "vector_bundle_sha256") != EXPECTED_ADVERSARIAL_BUNDLE_SHA256 or any(
                candidate.get(field) != value for field, value in expected_candidate.items()):
            raise BindingError(f"{owner}: registered evidence semantics differ from registry")
        if evidence.get("provenance") != {
                "mode": "PINNED_OWNER_RUNNER", "source_commit": group["commit"],
                "runner_output_sha256": receipt["runner_output_sha256"]}:
            raise BindingError(f"{owner}: registered evidence provenance differs from registry")
    receipts = [bindings["owners"][owner]["v2_evidence"] for owner in ("a2", "a3", "a4")]
    boundaries = {(item["policy_class"], item["policy_id"], item["edge_semantics_id"],
                   item["commit_semantics_id"]) for item in receipts}
    comparison_preflight = (
        "ELIGIBLE_FOR_EVIDENCE_EVALUATION" if all(item["status"] == "SUPPLIED"
                                                  for item in receipts) and len(boundaries) == 1
        else "HOLD_INCOMPARABLE" if len(boundaries) != 1
        else "HOLD_MISSING_RECEIPTS")
    return {"artifacts_checked": checked, "a2": a2["status"], "a3": a3["status"],
            "a4": bindings["owners"]["a4"]["status"], "a7": a7["status"],
            "a2_receipt": a2["v2_evidence"]["status"],
            "a3_receipt": a3["v2_evidence"]["status"],
            "a4_receipt": a4["v2_evidence"]["status"],
            "owner_comparison_preflight": comparison_preflight}


def run_a2_replay(bindings: dict[str, Any], a1_repo: Path) -> None:
    a2 = bindings["owners"]["a2"]
    with tempfile.TemporaryDirectory(prefix="a5-a2-binding-") as temporary:
        root = Path(temporary)
        archive = root / "a2.tar"
        process = subprocess.run(
            ["git", "archive", "--format=tar", f"--output={archive}", a2["commit"],
             "candidates/a2_batched_iwrr_k2"], cwd=PROJECT, check=False)
        if process.returncode:
            raise BindingError("cannot archive exact A2 commit")
        subprocess.run(["tar", "-xf", str(archive), "-C", str(root)], check=True)
        runner = root / "candidates/a2_batched_iwrr_k2/tools/run_frozen_v4_replay.py"
        output = root / "replay.json"
        replay = subprocess.run(
            [sys.executable, str(runner), "--a1-repo", str(a1_repo.resolve()),
             "--output", str(output)], text=True, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, check=False)
        if replay.returncode:
            raise BindingError(f"A2 frozen-v4 replay failed:\n{replay.stdout}")
        expected_document = json.loads(git_bytes(
            a2["commit"], "candidates/a2_batched_iwrr_k2/results/frozen_v4_replay.json"))
        observed_document = json.loads(output.read_text(encoding="utf-8"))
        if observed_document != expected_document:
            raise BindingError("A2 replay receipt differs semantically from committed JSON")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-a2-replay", action="store_true")
    parser.add_argument("--a1-repo", type=Path, default=PROJECT.parent / "a1")
    args = parser.parse_args()
    try:
        bindings = json.loads((HERE / "owner-bindings.json").read_text(encoding="utf-8"))
        result = verify(bindings)
        if args.run_a2_replay:
            run_a2_replay(bindings, args.a1_repo)
    except (OSError, json.JSONDecodeError, subprocess.SubprocessError, BindingError) as exc:
        print(f"A5_K2_OWNER_BINDING_FAIL {exc}", file=sys.stderr)
        return 2
    print("A5_K2_OWNER_BINDING_PASS " + " ".join(
        f"{key}={value}" for key, value in result.items()))
    if args.run_a2_replay:
        print("A5_K2_A2_EXACT_REPLAY_PASS full50=50 capacity22=22")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
