import json
import math
import unittest

from worldmap.perception import evaluate_stream


def _normalize(vector):
    length = math.sqrt(sum(value * value for value in vector))
    return tuple(value / length for value in vector)


def _center(lon, lat):
    return (math.cos(lat) * math.sin(lon), math.sin(lat), math.cos(lat) * math.cos(lon))


def _link(center, east_step, north_step):
    horizontal = math.hypot(center[0], center[2])
    east = (center[2] / horizontal, 0.0, -center[0] / horizontal)
    north = _normalize(
        (
            center[1] * east[2] - center[2] * east[1],
            center[2] * east[0] - center[0] * east[2],
            center[0] * east[1] - center[1] * east[0],
        )
    )
    angle = math.hypot(east_step, north_step)
    direction = tuple(
        (east_step * east[index] + north_step * north[index]) / angle for index in range(3)
    )
    previous = tuple(
        math.cos(angle / 2.0) * center[index] - math.sin(angle / 2.0) * direction[index]
        for index in range(3)
    )
    current = tuple(
        math.cos(angle / 2.0) * center[index] + math.sin(angle / 2.0) * direction[index]
        for index in range(3)
    )
    return previous, current


def _observation(index, center, displacement, gradient, visit=0, sequence="sequence"):
    previous, current = _link(center, *displacement)
    return {
        "observation_id": index,
        "sequence_id": sequence,
        "step": index,
        "time_s": index * 0.001,
        "ray_prev": list(previous),
        "ray_curr": list(current),
        "contrast_delta": gradient[0] * displacement[0] + gradient[1] * displacement[1],
        "noise_variance": 1e-5,
        "pose_angular_sigma_rad": 0.0001,
        "visit_id": visit,
    }


class PerceptionTests(unittest.TestCase):
    def test_fixed_is_causal_and_learns_two_dimensional_gradient(self):
        center = _center(-2.0, 0.25)
        gradient = (1.2, -0.7)
        displacements = ((0.03, 0.0), (0.0, 0.025), (-0.025, 0.015), (0.02, 0.02))
        observations = [
            _observation(index, center, displacements[index % 4], gradient, visit=index // 16)
            for index in range(80)
        ]
        result = evaluate_stream(observations, "fixed", {"coarse_width": 4, "coarse_height": 2})
        records = result["prediction_records"]
        late_mse = sum(
            (record["observed_contrast"] - record["predicted_contrast"]) ** 2
            for record in records[-20:]
        ) / 20
        self.assertLess(late_mse, 1e-7)
        self.assertEqual(records[0]["gradient_estimate"], [0.0, 0.0])
        self.assertTrue(all(record["pre_update"] for record in records))

    def test_adaptive_refines_from_later_visit_prequential_evidence(self):
        centers = (
            _center(-2.7, 0.20),
            _center(-0.8, 0.20),
            _center(-2.7, 1.00),
            _center(-0.8, 1.00),
        )
        gradients = ((1.4, 0.2), (-1.3, 0.3), (1.2, -0.5), (-1.1, -0.4))
        directions = ((0.025, 0.0), (0.0, 0.025), (-0.02, 0.015), (0.015, -0.02))
        observations = []
        index = 0
        for visit in range(3):
            for repeat in range(8):
                for child in range(4):
                    observations.append(
                        _observation(
                            index,
                            centers[child],
                            directions[(repeat + child) % len(directions)],
                            gradients[child],
                            visit=visit,
                        )
                    )
                    index += 1
        config = {
            "coarse_width": 2,
            "coarse_height": 2,
            "adaptive_min_updates": 24,
            "adaptive_min_child_updates": 4,
            "adaptive_min_validation": 8,
            "adaptive_rank_min": 0.5,
            "adaptive_improvement": 0.02,
        }
        result = evaluate_stream(observations, "adaptive", config)
        self.assertGreaterEqual(result["refinement"]["count"], 1)
        self.assertGreater(result["adaptive_validation"]["count"], 0)
        self.assertGreater(result["adaptive_validation"]["fine_improvement_fraction"], 0.02)
        first_refinement = result["refinement"]["events"][0]
        self.assertGreaterEqual(first_refinement["step"], 32)
        self.assertGreater(result["state_cost"]["validation_snapshot_scalar_count"], 0)

    def test_rank_one_displacement_cannot_refine(self):
        center = _center(-2.5, 0.4)
        observations = [
            _observation(index, center, (0.025 if index % 2 == 0 else -0.025, 0.0), (1.0, 0.5), visit=index // 20)
            for index in range(80)
        ]
        result = evaluate_stream(
            observations,
            "adaptive",
            {
                "coarse_width": 2,
                "coarse_height": 2,
                "adaptive_min_updates": 10,
                "adaptive_min_child_updates": 2,
                "adaptive_min_validation": 2,
                "adaptive_rank_min": 0.01,
                "adaptive_improvement": 0.0,
            },
        )
        self.assertEqual(result["refinement"]["count"], 0)

    def test_dual_detects_and_replaces_public_readout_before_promotion(self):
        center = _center(-1.7, 0.3)
        directions = ((0.04, 0.0), (0.0, 0.04), (-0.03, 0.025), (0.025, -0.03))
        observations = []
        truth_change_step = 48
        for index in range(110):
            gradient = (0.4, -0.2) if index < truth_change_step else (2.0, 1.1)
            observations.append(
                _observation(index, center, directions[index % 4], gradient, visit=index // 16)
            )
        result = evaluate_stream(
            observations,
            "dual",
            {
                "coarse_width": 4,
                "coarse_height": 2,
                "dual_warmup": 20,
                "dual_change_threshold": 12.0,
                "dual_transient_readout_min": 3,
                "dual_confirm_window": 8,
                "dual_min_confirm_visits": 2,
                "dual_rank_min": 0.5,
                "dual_confirm_margin": 0.05,
            },
        )
        enters = [event for event in result["detections"] if event["kind"] == "enter_transient"]
        promotions = [event for event in result["detections"] if event["kind"] == "promote_transient"]
        self.assertTrue(enters)
        self.assertGreaterEqual(enters[0]["step"], truth_change_step)
        self.assertLessEqual(enters[0]["step"] - truth_change_step, 2)
        self.assertTrue(promotions)
        self.assertGreater(result["update_counts"]["transient_readout_predictions"], 0)
        self.assertTrue(any(
            record["selected_model"] == "dual_transient"
            for record in result["prediction_records"]
        ))
        self.assertGreater(result["state_cost"]["dual_error_window_scalar_count"], 0)

    def test_truth_unknown_and_bad_order_are_rejected(self):
        center = _center(-2.0, 0.2)
        observation = _observation(0, center, (0.02, 0.0), (1.0, 0.0))
        with self.assertRaisesRegex(ValueError, "forbidden/unknown"):
            evaluate_stream([{**observation, "true_gradient": [1.0, 0.0]}], "fixed")
        later = _observation(1, center, (0.02, 0.0), (1.0, 0.0))
        later["step"] = 0
        with self.assertRaisesRegex(ValueError, "step must increase"):
            evaluate_stream([observation, later], "fixed")
        bad_time = _observation(1, center, (0.02, 0.0), (1.0, 0.0))
        bad_time["time_s"] = -1.0
        with self.assertRaisesRegex(ValueError, "time_s must not decrease"):
            evaluate_stream([observation, bad_time], "fixed")

    def test_output_is_json_serializable_and_deterministic(self):
        center = _center(-2.0, 0.2)
        observations = [
            _observation(index, center, (0.02, 0.01), (1.0, -0.2), visit=index // 4)
            for index in range(12)
        ]
        first = evaluate_stream(observations, "fixed")
        second = evaluate_stream(observations, "fixed")
        self.assertEqual(json.dumps(first, sort_keys=True), json.dumps(second, sort_keys=True))
        self.assertFalse(first["truth_fields_consumed"])

    def test_stationary_zero_link_is_scored_without_information_update(self):
        center = list(_center(-1.2, 0.3))
        observation = {
            "observation_id": "zero",
            "sequence_id": "stationary",
            "step": 0,
            "time_s": 0.0,
            "ray_prev": center,
            "ray_curr": center,
            "contrast_delta": 0.0,
            "noise_variance": 1e-5,
            "visit_id": 0,
        }
        result = evaluate_stream([observation], "adaptive", {"coarse_width": 2, "coarse_height": 2})
        self.assertEqual(result["metrics"]["count"], 1)
        self.assertEqual(result["metrics"]["mse"], 0.0)
        self.assertEqual(result["update_counts"]["informative_updates"], 0)
        self.assertEqual(result["update_counts"]["zero_displacement_scored_no_update"], 1)
        self.assertEqual(result["state_cost"]["persistent_scalar_count"], 0)

    def test_y_up_tangent_high_displacement_and_fine_information_cost(self):
        center = _center(0.4, 0.25)
        observation = _observation(0, center, (0.160, 0.0), (0.8, -0.3), visit=0)
        result = evaluate_stream(
            [observation],
            "adaptive",
            {"coarse_width": 2, "coarse_height": 2, "max_link_angle_rad": 0.25},
        )
        record = result["prediction_records"][0]
        self.assertAlmostEqual(record["tangent_displacement"][0], 0.160, places=12)
        self.assertAlmostEqual(record["tangent_displacement"][1], 0.0, places=12)
        self.assertEqual(result["skipped"]["link_too_long"], 0)
        # One coarse model: 15 scalars. One fine model plus local rank: 6+3.
        self.assertEqual(result["state_cost"]["persistent_scalar_count"], 24)
        dense = result["state_cost"]["configured_dense_capacity"]
        # Dense adaptive cost includes inactive coarse/fine models, fine rank, and validation snapshots.
        self.assertEqual(dense["scalars_including_inactive_fine_shadow_and_windows"], 324)


if __name__ == "__main__":
    unittest.main()
