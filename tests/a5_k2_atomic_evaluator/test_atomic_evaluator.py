#!/usr/bin/env python3

from __future__ import annotations

from copy import deepcopy
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

from atomic_oracle import (PolicyState, object_sha256, run_sha, scalar_prefix,
                           scalar_step, validate_bundle)
from evaluate_atomic_k2 import (ContractError, aggregate, compare,
                                evaluate_documents, evaluate_run,
                                validate_evidence, validate_thresholds)
from generate_atomic_vectors import build_bundle
from synthetic_atomic_reference import build_reference
from verify_owner_bindings import BindingError, git_regular_file_bytes, verify


HERE = Path(__file__).resolve().parent


class AtomicEvaluatorTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.bundle = validate_bundle(build_bundle())
        cls.thresholds = json.loads((HERE / "thresholds.json").read_text())
        cls.reference = build_reference(cls.bundle)
        cls.native_reset = cls.reference["candidate"]["native_reset_state_sha256"]

    def test_scalar_prefix_is_literal_two_microstep_fold(self) -> None:
        pair, after = scalar_prefix(0xFFFF, PolicyState())
        first, state1 = scalar_step(0xFFFF, PolicyState())
        second, state2 = scalar_step(0xFFFF & ~(1 << first), state1)
        self.assertEqual(pair, [first, second])
        self.assertEqual(after, state2)
        self.assertEqual([1, 2], [source >> 2 for source in pair])

    def test_reference_passes_atomic_boundary(self) -> None:
        for vector, observed in zip(self.bundle["runs"], self.reference["runs"]):
            result = evaluate_run(vector, observed, self.thresholds, self.native_reset)
            self.assertEqual([], result["hard_failures"])
            self.assertEqual("FULL", result["prefix_grade"])

    def test_adversarial_bundle_is_sha_locked(self) -> None:
        lock = json.loads((HERE / "adversarial-lock.json").read_text())
        self.assertEqual(self.bundle["bundle_sha256"], lock["bundle_sha256"])
        self.assertEqual(lock["runs"], [{
            "name": run["name"], "cycles": len(run["cycles"]),
            "run_sha256": run["run_sha256"]} for run in self.bundle["runs"]])

    def test_top3_self_test_pass_requires_compatible_full_policy(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            evidence = []
            for index in range(3):
                document = build_reference(self.bundle, f"candidate-{index}")
                path = Path(temporary) / f"candidate-{index}.json"
                path.write_text(json.dumps(document), encoding="utf-8")
                evidence.append((path, document))
            result = evaluate_documents(
                self.bundle, evidence, self.thresholds, allow_synthetic=True)
            self.assertEqual("SELF_TEST_PASS", result["status"])
            self.assertEqual("SELF_TEST_ONLY", result["qualification_scope"])
            self.assertTrue(all(pair["verdict"] == "ELIGIBLE_COMPATIBLE_FULL_BOUNDARY"
                                for pair in result["comparison"]["pairwise"]))
            mutated = deepcopy(evidence[2][1])
            row = next(row for row in named(mutated, "persistent_weight_120")["cycles"]
                       if row["offer"]["grant_count"] == 2)
            row["offer"]["addresses"].reverse()
            changed = evaluate_run(self.bundle["runs"][0],
                                   named(mutated, "persistent_weight_120"), self.thresholds,
                                   self.native_reset)
            self.assertNotEqual("FULL", changed["prefix_grade"])

    def test_attack_self_hashed_two_cycle_reset_bundle_is_rejected(self) -> None:
        tiny = deepcopy(self.bundle)
        run = deepcopy(tiny["runs"][0])
        run.update({
            "name": "self_hashed_reset_only", "tags": ["required"],
            "measurement_window": [0, 2], "cycles": run["cycles"][:2],
        })
        run["run_sha256"] = run_sha(run)
        tiny["runs"] = [run]
        tiny.pop("bundle_sha256")
        tiny["bundle_sha256"] = object_sha256(tiny)
        synthetic = [build_reference(tiny, f"synthetic-{index}") for index in range(3)]
        with tempfile.TemporaryDirectory() as temporary:
            evidence = []
            for index, document in enumerate(synthetic):
                path = Path(temporary) / f"synthetic-{index}.json"
                path.write_text(json.dumps(document), encoding="utf-8")
                evidence.append((path, document))
            with self.assertRaisesRegex(ContractError, "evaluator-owned adversarial bundle"):
                evaluate_documents(tiny, evidence, self.thresholds, allow_synthetic=True)

    def test_attack_zero_accepted_intersection_forces_hold(self) -> None:
        results = []
        for index in range(3):
            document = build_reference(self.bundle, f"candidate-{index}")
            runs = [evaluate_run(vector, named(document, vector["name"]), self.thresholds,
                                 document["candidate"]["native_reset_state_sha256"])
                    for vector in self.bundle["runs"]]
            result = aggregate(document["candidate"], runs)
            for run in result["runs"]:
                event = f"candidate-{index}:{run['name']}"
                run["_accepted_ids"] = [event]
                run["_latency_by_id"] = {event: 0}
            results.append(result)
        comparison = compare(results, self.thresholds)
        self.assertEqual("HOLD", comparison["cohort_gate"]["status"])
        self.assertEqual(0, comparison["cohort_gate"]["all_three_matched_total"])
        self.assertTrue(all(pair["verdict"] == "HOLD_INSUFFICIENT_MATCHED_COHORT"
                            for pair in comparison["pairwise"]))

    def test_attack_seven_of_hundred_churn_fails_coverage_and_jaccard(self) -> None:
        results = []
        common = {f"common-{index}" for index in range(7)}
        for candidate_index in range(3):
            document = build_reference(self.bundle, f"candidate-{candidate_index}")
            runs = [evaluate_run(vector, named(document, vector["name"]), self.thresholds,
                                 document["candidate"]["native_reset_state_sha256"])
                    for vector in self.bundle["runs"]]
            result = aggregate(document["candidate"], runs)
            for run in result["runs"]:
                accepted = common | {
                    f"candidate-{candidate_index}-only-{index}" for index in range(93)}
                run["_accepted_ids"] = sorted(accepted)
                run["_latency_by_id"] = {event: 1 for event in accepted}
            results.append(result)
        gate = compare(results, self.thresholds)["cohort_gate"]
        self.assertEqual("HOLD", gate["status"])
        self.assertEqual(0.07, gate["minimum_candidate_coverage_total"])
        self.assertLess(gate["jaccard_total"], 0.03)
        self.assertTrue(any("coverage" in failure for failure in gate["failures"]))
        self.assertTrue(any("Jaccard" in failure for failure in gate["failures"]))

    def test_attack_self_reported_counter_digest_fails_all_runs(self) -> None:
        attacked = deepcopy(self.reference)
        for vector in self.bundle["runs"]:
            observed = named(attacked, vector["name"])
            for stimulus, row in zip(vector["cycles"], observed["cycles"]):
                if stimulus["reset_n"]:
                    row["trusted_oracle_state_sha256"] = object_sha256({
                        "owner_counter": row["committed_microsteps"]})
            result = evaluate_run(vector, observed, self.thresholds, self.native_reset)
            self.assertIn("trusted_oracle_state_digest",
                          {item["code"] for item in result["hard_failures"]},
                          vector["name"])

    def test_attack_reset_digest_ff_is_hard_failure(self) -> None:
        attacked = deepcopy(self.reference)
        vector = named(self.bundle, "reset_abort_no_phantom")
        observed = named(attacked, "reset_abort_no_phantom")
        reset_cycle = next(index for index, cycle in enumerate(vector["cycles"])
                           if not cycle["reset_n"])
        observed["cycles"][reset_cycle]["trusted_oracle_state_sha256"] = "f" * 64
        result = evaluate_run(vector, observed, self.thresholds, self.native_reset)
        self.assertIn("reset_oracle_state_digest",
                      {item["code"] for item in result["hard_failures"]})

    def test_attack_native_reset_and_stall_witness_corruption_fail(self) -> None:
        reset_attacked = deepcopy(self.reference)
        reset_vector = named(self.bundle, "reset_abort_no_phantom")
        reset_observed = named(reset_attacked, "reset_abort_no_phantom")
        reset_cycle = next(index for index, cycle in enumerate(reset_vector["cycles"])
                           if not cycle["reset_n"])
        reset_observed["cycles"][reset_cycle]["native_policy_state_sha256"] = "f" * 64
        reset_result = evaluate_run(
            reset_vector, reset_observed, self.thresholds, self.native_reset)
        self.assertIn("native_reset_state_digest",
                      {item["code"] for item in reset_result["hard_failures"]})

        stall_attacked = deepcopy(self.reference)
        stall_vector = named(self.bundle, "atomic_bundle_stall")
        stall_observed = named(stall_attacked, "atomic_bundle_stall")
        for previous, current in zip(stall_observed["cycles"],
                                     stall_observed["cycles"][1:]):
            if previous["offer"]["grant_count"] and current["offer"]["grant_count"]:
                current["native_policy_state_sha256"] = "e" * 64
                break
        stall_result = evaluate_run(
            stall_vector, stall_observed, self.thresholds, self.native_reset)
        self.assertIn("native_state_changed_without_commit",
                      {item["code"] for item in stall_result["hard_failures"]})

    def test_attack_same_fail_grade_is_never_comparison_eligible(self) -> None:
        results = []
        for index in range(3):
            document = build_reference(self.bundle, f"candidate-{index}")
            runs = [evaluate_run(vector, named(document, vector["name"]), self.thresholds,
                                 document["candidate"]["native_reset_state_sha256"])
                    for vector in self.bundle["runs"]]
            result = aggregate(document["candidate"], runs)
            result["semantic_grade"] = "FAIL"
            results.append(result)
        comparison = compare(results, self.thresholds)
        self.assertEqual("INCOMPARABLE", comparison["status"])
        self.assertTrue(all(pair["verdict"] == "INCOMPARABLE_POLICY_FAILURE"
                            for pair in comparison["pairwise"]))

    def test_attack_edge_or_commit_mismatch_is_incomparable_and_not_ranked(self) -> None:
        results = []
        for index in range(3):
            document = build_reference(self.bundle, f"candidate-{index}")
            if index == 1:
                document["candidate"]["edge_semantics_id"] = "different_edge"
            if index == 2:
                document["candidate"]["commit_semantics_id"] = "different_commit"
            runs = [evaluate_run(vector, named(document, vector["name"]), self.thresholds,
                                 document["candidate"]["native_reset_state_sha256"])
                    for vector in self.bundle["runs"]]
            results.append(aggregate(document["candidate"], runs))
        comparison = compare(results, self.thresholds)
        self.assertEqual("INCOMPARABLE", comparison["status"])
        verdicts = {pair["verdict"] for pair in comparison["pairwise"]}
        self.assertIn("INCOMPARABLE_EDGE_SEMANTICS", verdicts)
        self.assertIn("INCOMPARABLE_COMMIT_SEMANTICS", verdicts)
        self.assertTrue(all(
            dimension["ranking_status"] == "NOT_RANKED_INCOMPARABLE_OR_HOLD"
            for pair in comparison["pairwise"] for dimension in pair["per_run"]))

    def test_attack_copied_owner_tuple_without_exact_receipt_is_rejected(self) -> None:
        pinned_evidence = b"registered owner evidence bytes\n"
        pinned_runner = b"registered runner raw output\n"
        document = deepcopy(self.reference)
        document["candidate"].update({
            "id": "registered-owner", "source_sha256": "1" * 64,
            "binding_sha256": "2" * 64, "runner_sha256": "3" * 64,
            "qualification": "OWNER_RTL_V2_EVIDENCE",
        })
        document["provenance"] = {
            "mode": "PINNED_OWNER_RUNNER", "source_commit": "4" * 40,
            "runner_output_sha256": hashlib.sha256(pinned_runner).hexdigest(),
        }
        approved = {
            "registered-owner": {
                "status": "SUPPLIED", "source_commit": "4" * 40,
                "receipt_commit": "6" * 40,
                "source_sha256": "1" * 64, "binding_sha256": "2" * 64,
                "runner_sha256": "3" * 64,
                "policy_class": "actual_fovea_snapshot_prefix",
                "policy_id": "actual_fovea_snapshot_prefix_v1",
                "edge_semantics_id": "occurrence_latch_before_offer_same_index_edge_v1",
                "commit_semantics_id": "atomic_bundle_ready_count_microsteps_v1",
                "native_reset_state_sha256": self.native_reset,
                "source_path": "source.sv", "binding_path": "binding.sv",
                "runner_path": "runner.py",
                "evidence_path": "evidence.json",
                "runner_output_path": "runner.out",
                "runner_output_sha256": hashlib.sha256(pinned_runner).hexdigest(),
                "evidence_sha256": hashlib.sha256(pinned_evidence).hexdigest(),
            }
        }
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "fabricated.json"
            path.write_text(json.dumps(document), encoding="utf-8")
            with patch("evaluate_atomic_k2.approved_owner_evidence", return_value=approved):
                with patch("evaluate_atomic_k2.git_regular_file_bytes",
                           side_effect=lambda _commit, item: {
                               "source.sv": b"source", "binding.sv": b"binding",
                               "runner.py": b"runner", "evidence.json": pinned_evidence,
                               "runner.out": pinned_runner,
                           }[item]):
                    with self.assertRaisesRegex(
                            ContractError, "exact approved owner evidence receipt"):
                        validate_evidence(document, self.bundle, path)

    def test_attack_unattached_binding_hash_is_rejected_by_registry(self) -> None:
        bindings = json.loads((HERE / "owner-bindings.json").read_text())
        receipt = bindings["owners"]["a2"]["v2_evidence"]
        attached_path = "tests/a5_k2_common_evaluator/evaluate_k2.py"
        attached_sha = "512129fcd302e511a88c896ac7824f903a359a612915922c13ff6738354ce444"
        receipt.update({
            "status": "SUPPLIED", "binding_path": attached_path,
            "binding_sha256": "f" * 64, "runner_path": attached_path,
            "runner_sha256": attached_sha, "native_reset_state_sha256": "0" * 64,
            "receipt_commit": bindings["a5_parent"]["commit"],
            "evidence_path": attached_path, "evidence_sha256": attached_sha,
            "runner_output_path": attached_path, "runner_output_sha256": attached_sha,
        })
        with self.assertRaisesRegex(BindingError, "binding_path differs"):
            verify(bindings)

    def test_attack_unattached_runner_hash_is_rejected_by_registry(self) -> None:
        bindings = json.loads((HERE / "owner-bindings.json").read_text())
        receipt = bindings["owners"]["a2"]["v2_evidence"]
        attached_path = "tests/a5_k2_common_evaluator/evaluate_k2.py"
        attached_sha = "512129fcd302e511a88c896ac7824f903a359a612915922c13ff6738354ce444"
        receipt.update({
            "status": "SUPPLIED", "binding_path": attached_path,
            "binding_sha256": attached_sha, "runner_path": attached_path,
            "runner_sha256": "e" * 64, "native_reset_state_sha256": "0" * 64,
            "receipt_commit": bindings["a5_parent"]["commit"],
            "evidence_path": attached_path, "evidence_sha256": attached_sha,
            "runner_output_path": attached_path, "runner_output_sha256": attached_sha,
        })
        with self.assertRaisesRegex(BindingError, "runner_path differs"):
            verify(bindings)

    def test_attack_nonregular_git_binding_path_is_rejected(self) -> None:
        tree = SimpleNamespace(
            returncode=0, stderr=b"",
            stdout=b"120000 blob deadbeef\tbinding.sv\x00")
        with patch("verify_owner_bindings.subprocess.run", return_value=tree):
            with self.assertRaisesRegex(BindingError, "not a regular file"):
                git_regular_file_bytes("1" * 40, "binding.sv")

    def test_attack_fabricated_runner_output_bytes_are_rejected(self) -> None:
        source, binding, runner = b"source RTL\n", b"binding RTL\n", b"runner code\n"
        registered_output = b"registered runner output\n"
        fabricated_output = b"fabricated runner output\n"
        document = deepcopy(self.reference)
        document["candidate"].update({
            "id": "registered-owner",
            "source_sha256": hashlib.sha256(source).hexdigest(),
            "binding_sha256": hashlib.sha256(binding).hexdigest(),
            "runner_sha256": hashlib.sha256(runner).hexdigest(),
            "qualification": "OWNER_RTL_V2_EVIDENCE",
        })
        document["provenance"] = {
            "mode": "PINNED_OWNER_RUNNER", "source_commit": "4" * 40,
            "runner_output_sha256": hashlib.sha256(registered_output).hexdigest(),
        }
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "registered.json"
            path.write_text(json.dumps(document), encoding="utf-8")
            evidence = path.read_bytes()
            approved = {"registered-owner": {
                "status": "SUPPLIED", "source_commit": "4" * 40,
                "receipt_commit": "6" * 40,
                "source_path": "source.sv", "source_sha256": hashlib.sha256(source).hexdigest(),
                "binding_path": "binding.sv",
                "binding_sha256": hashlib.sha256(binding).hexdigest(),
                "runner_path": "runner.py", "runner_sha256": hashlib.sha256(runner).hexdigest(),
                "policy_class": "actual_fovea_snapshot_prefix",
                "policy_id": "actual_fovea_snapshot_prefix_v1",
                "edge_semantics_id": "occurrence_latch_before_offer_same_index_edge_v1",
                "commit_semantics_id": "atomic_bundle_ready_count_microsteps_v1",
                "native_reset_state_sha256": self.native_reset,
                "evidence_path": "evidence.json",
                "evidence_sha256": hashlib.sha256(evidence).hexdigest(),
                "runner_output_path": "runner.out",
                "runner_output_sha256": hashlib.sha256(registered_output).hexdigest(),
            }}
            blobs = {
                "source.sv": source, "binding.sv": binding, "runner.py": runner,
                "evidence.json": evidence, "runner.out": fabricated_output,
            }
            with patch("evaluate_atomic_k2.approved_owner_evidence", return_value=approved):
                with patch("evaluate_atomic_k2.git_regular_file_bytes",
                           side_effect=lambda _commit, item: blobs[item]):
                    with self.assertRaisesRegex(ContractError, "runner output differs"):
                        validate_evidence(document, self.bundle, path)

    def test_synthetic_evidence_never_enters_owner_comparison(self) -> None:
        with self.assertRaisesRegex(ContractError, "synthetic/non-owner evidence"):
            validate_evidence(self.reference, self.bundle, Path("synthetic.json"))

    def test_threshold_rehash_cannot_relax_frozen_policy(self) -> None:
        attacked = deepcopy(self.thresholds)
        attacked["comparison"]["minimum_all_three_matched_events_total"] = 0
        with self.assertRaisesRegex(ContractError, "frozen identity"):
            validate_thresholds(attacked)

    def test_owner_bindings_are_exact(self) -> None:
        bindings = json.loads((HERE / "owner-bindings.json").read_text())
        result = verify(bindings)
        self.assertEqual(35, result["artifacts_checked"])
        self.assertIn("COMPATIBLE", result["a2"])
        self.assertIn("COMPATIBLE", result["a4"])
        self.assertEqual(["NOT_SUPPLIED"] * 3,
                         [result["a2_receipt"], result["a3_receipt"],
                          result["a4_receipt"]])
        self.assertEqual("HOLD_INCOMPARABLE", result["owner_comparison_preflight"])

    def test_v1_per_lane_evidence_is_rejected(self) -> None:
        old = deepcopy(self.reference)
        old["schema"] = "a5_k2_candidate_evidence_v1"
        with self.assertRaisesRegex(ContractError, "schema must be"):
            validate_evidence(old, self.bundle, Path("old-v1.json"))


def named(document: dict, name: str) -> dict:
    return next(run for run in document["runs"] if run["name"] == name)


if __name__ == "__main__":
    unittest.main()
