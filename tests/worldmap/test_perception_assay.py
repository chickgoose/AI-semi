#!/usr/bin/env python3
"""Self-checks for the independent worldmap perception assay."""

from __future__ import annotations

import copy
import json
import math
import unittest

from worldmap import perception_assay as assay


class CausalStub:
    """Tiny protocol stub: online scalar means, not a perception candidate."""

    def __call__(self, observations, mode, config):
        means = {}
        counts = {}
        predictions = []
        adaptive_step = next(
            (item["step"] for item in observations if item["sequence_id"] == "q04" and item["visit_id"] == 2),
            math.inf,
        )
        permanent_step = next(
            (item["step"] for item in observations if item["sequence_id"] == "q08" and item["visit_id"] == 4),
            math.inf,
        )
        for observation in observations:
            sequence = observation["sequence_id"]
            predicted = means.get(sequence, 0.0)
            gradient = [0.0, 0.0]
            selected_model = f"{mode}_control"
            if mode == "adaptive" and sequence == "q04" and observation["step"] > adaptive_step:
                selected_model = "adaptive_fine"
            if mode == "dual" and sequence == "q08" and observation["step"] >= permanent_step + 5:
                lon0, lat0 = assay._lon_lat(observation["ray_prev"])
                lon1, lat1 = assay._lon_lat(observation["ray_curr"])
                gradient = assay._gradient(0.5 * (lon0 + lon1), 0.5 * (lat0 + lat1), True, False)
                selected_model = "dual_transient" if observation["step"] < permanent_step + 38 else "dual_stable"
            predictions.append({
                "observation_id": observation["observation_id"],
                "sequence_id": sequence,
                "step": observation["step"],
                "predicted_contrast": predicted,
                "gradient_estimate": gradient,
                "coarse_cell": [0, 0],
                "fine_cell": [0, 0],
                "selected_model": selected_model,
            })
            count = counts.get(sequence, 0) + 1
            means[sequence] = predicted + (observation["contrast_delta"] - predicted) / count
            counts[sequence] = count
        result = {"prediction_records": predictions, "state_cost": {"scalars": 2 * len(means)},
                  "update_counts": {"links": len(observations)}}
        if mode == "adaptive":
            multi = next(item for item in observations if item["sequence_id"] == "q04" and item["visit_id"] == 2)
            result["refinement"] = [{"sequence_id": "q04", "step": multi["step"],
                                     "parent_scale_rad": 0.2, "child_scale_rad": 0.1,
                                     "parameters_before": 8, "parameters_after": 16}]
        if mode == "dual":
            permanent = [item for item in observations if item["sequence_id"] == "q08" and item["visit_id"] == 4][0]
            changed_observation = next(
                item for item in observations
                if item["sequence_id"] == "q08" and item["visit_id"] == 4
                and -0.20 <= 0.5 * (assay._lon_lat(item["ray_prev"])[0] + assay._lon_lat(item["ray_curr"])[0]) <= 0.36
                and -0.34 <= 0.5 * (assay._lon_lat(item["ray_prev"])[1] + assay._lon_lat(item["ray_curr"])[1]) <= 0.34
            )
            result["detections"] = [
                {"sequence_id": "q08", "observation_id": changed_observation["observation_id"],
                 "step": changed_observation["step"], "kind": "change_detected", "fine_cell": [0, 0]},
                {"sequence_id": "q08", "step": permanent["step"] + 38,
                 "kind": "stable_exposed", "fine_cell": [0, 0]},
            ]
        return result


class LeakyStub(CausalStub):
    def __call__(self, observations, mode, config):
        result = super().__call__(observations, mode, config)
        for prediction, observation in zip(result["prediction_records"], observations):
            prediction["predicted_contrast"] = observation["contrast_delta"]
        return result


class PerceptionAssayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.suite = assay.generate_suite(assay.DEV_SEED)

    def test_schema_truth_isolation_and_opaque_sequences(self):
        observations = assay.candidate_observations(self.suite)
        self.assertEqual(len(observations), 10 * 8 * 36)
        self.assertTrue(all(set(item) == assay.OBSERVATION_KEYS for item in observations))
        forbidden = {"truth", "gradient", "scene", "family", "change", "distractor"}
        self.assertTrue(all(not forbidden.intersection(item) for item in observations))
        self.assertEqual(sorted({item["sequence_id"] for item in observations}), [f"q{i:02d}" for i in range(10)])
        self.assertIn("assay_truth", self.suite["exchange"])

    def test_deterministic_withheld_inputs(self):
        again = assay.generate_suite(assay.DEV_SEED)
        held = assay.generate_suite(assay.HELD_OUT_SEED)
        self.assertEqual(self.suite["input_hash"], again["input_hash"])
        self.assertNotEqual(self.suite["input_hash"], held["input_hash"])
        json.dumps(held, allow_nan=False)

    def test_actual_ray_displacements_expose_rank(self):
        observations = assay.candidate_observations(self.suite)
        rank_one = assay.displacement_rank(observations, "q03")
        multi = assay.displacement_rank(observations, "q04")
        self.assertLess(rank_one["ratio"], 1e-10)
        self.assertGreater(multi["ratio"], assay.FROZEN["refinement_rank_ratio_min"])

    def test_prediction_scoring_is_later_visit_preupdate(self):
        result = CausalStub()(assay.candidate_observations(self.suite), "fixed", {})
        score = assay.score_result(result, self.suite, "fixed")
        expected = len(assay.FROZEN["families"]) * (8 - assay.FROZEN["score_from_visit"]) * 36
        self.assertEqual(score["scored_count"], expected)
        self.assertEqual(score["primary_metric"], "equal_family_pre_update_contrast_prediction_mse")
        self.assertEqual(len(score["family_mse"]), 10)

    def test_counterfactual_detects_current_measurement_leak(self):
        self.assertEqual(assay.causality_probe(CausalStub(), "fixed", self.suite)["status"], "PASS")
        self.assertEqual(
            assay.causality_probe(LeakyStub(), "fixed", self.suite)["status"],
            "FAIL_CURRENT_OBSERVATION_LEAK",
        )

    def test_adaptive_requires_real_support_change_and_measured_rank(self):
        observations = assay.candidate_observations(self.suite)
        good = CausalStub()(observations, "adaptive", {})
        self.assertEqual(assay.audit_refinement(good, self.suite)["status"], "PASS")
        smoothing = copy.deepcopy(good)
        smoothing["refinement"][0]["child_scale_rad"] = smoothing["refinement"][0]["parent_scale_rad"]
        self.assertEqual(assay.audit_refinement(smoothing, self.suite)["status"], "FAIL")
        rank_one = copy.deepcopy(good)
        rank_one["refinement"][0]["sequence_id"] = "q03"
        self.assertEqual(assay.audit_refinement(rank_one, self.suite)["status"], "FAIL")

    def test_dual_latency_uses_external_truth_and_rejects_freeze(self):
        observations = assay.candidate_observations(self.suite)
        dual = CausalStub()(observations, "dual", {})
        latency = assay.audit_change_latency(dual, self.suite)
        self.assertEqual(latency["status"], "PASS")
        self.assertEqual(latency["detection_delay_steps"], 8)
        self.assertEqual(latency["transient_readout_delay_steps"], 8)
        self.assertEqual(latency["stable_readout_delay_steps"], 44)
        frozen = copy.deepcopy(dual)
        frozen["detections"] = []
        self.assertEqual(
            assay.audit_change_latency(frozen, self.suite)["status"], "FAIL_FROZEN_OR_UNDETECTED"
        )

    def test_promotion_requires_mean_and_every_family(self):
        baseline_families = {family: 1.0 for family in assay.FROZEN["families"]}
        baseline = {"status": "PASS", "equal_family_mean_mse": 1.0,
                    "family_mse": baseline_families, "diagnostics": {}}
        adaptive = {"status": "PASS", "equal_family_mean_mse": 0.90,
                    "family_mse": {family: 0.90 for family in assay.FROZEN["families"]},
                    "diagnostics": {"refinement": {"status": "PASS"}}}
        dual = {"status": "PASS", "equal_family_mean_mse": 0.89,
                "family_mse": {family: 0.89 for family in assay.FROZEN["families"]},
                "diagnostics": {"change_latency": {"status": "PASS"}}}
        decision = assay.select_winner({"fixed": baseline, "adaptive": adaptive, "dual": dual})
        self.assertEqual(decision["winner"], "dual")
        dual["family_mse"]["stationary"] = 1.021
        decision = assay.select_winner({"fixed": baseline, "adaptive": adaptive, "dual": dual})
        self.assertEqual(decision["winner"], "adaptive")

    def test_receipt_is_machine_serializable(self):
        receipt = assay.run_assay(CausalStub(), "unit-test-stub")
        json.dumps(receipt, allow_nan=False)
        self.assertEqual(receipt["config_hash"], assay._sha(assay.FROZEN))
        self.assertEqual(receipt["causality"]["fixed"]["status"], "PASS")
        self.assertIn(receipt["selection"]["status"], {"RETAIN_FIXED", "PROMOTE_CANDIDATE"})


if __name__ == "__main__":
    unittest.main()
