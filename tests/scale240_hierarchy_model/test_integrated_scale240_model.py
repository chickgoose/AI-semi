from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.scale240_hierarchy_model.integrated_scale240_model import (
    DROP_CAUSE,
    SCALE240_INTEGRATED_STATUS,
    run_all_scale240_workloads,
    run_scale240_workload,
)


ROOT = Path(__file__).resolve().parents[2]


class ExactScale240IntegratedTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.results = {
            result["workload"]: result for result in run_all_scale240_workloads()
        }

    def test_exact_topology_conservation_and_loss_cause(self) -> None:
        for name, result in self.results.items():
            with self.subTest(workload=name):
                self.assertEqual(result["status"], SCALE240_INTEGRATED_STATUS)
                self.assertEqual(result["claim_scope"]["rtl_status"], "NOT_EVALUATED")
                topology = result["topology"]
                self.assertEqual(topology["logical_finite_leaf_count"], 2700)
                self.assertEqual(topology["logical_leaf_stream_count"], 5400)
                self.assertEqual(topology["fan_in"], 8)
                self.assertEqual(topology["logical_merge_node_count"], 902)
                self.assertEqual(
                    topology["merge_nodes_per_level"], [675, 169, 43, 11, 3, 1]
                )
                self.assertEqual(
                    topology["inactive_padding_ports_per_level"], [0, 2, 6, 2, 2, 2]
                )

                loss = result["loss"]
                conservation = result["conservation"]
                self.assertEqual(
                    loss["generated_events"],
                    loss["accepted_events"] + loss["overrun_dropped_events"],
                )
                self.assertEqual(
                    loss["overrun_dropped_events"], loss["cause_counts"][DROP_CAUSE]
                )
                self.assertEqual(loss["unaccounted_loss_events"], 0)
                self.assertEqual(
                    conservation["generated_events"],
                    conservation["root_retired_events"]
                    + conservation["overrun_dropped_events"]
                    + conservation["resident_events"],
                )
                self.assertEqual(conservation["resident_events"], 0)
                self.assertEqual(conservation["resident_packets"], 0)
                self.assertTrue(conservation["payload_integrity_verified"])
                self.assertTrue(conservation["packet_and_event_identity_unique"])

    def test_sparse_state_and_per_level_occupancy_are_bounded(self) -> None:
        for name, result in self.results.items():
            with self.subTest(workload=name):
                sparse = result["sparse_memory"]
                self.assertFalse(sparse["unbounded_preleaf_queue"])
                self.assertFalse(sparse["generated_or_retired_event_history_retained"])
                self.assertLess(sparse["materialized_leaf_count"], 2700)
                self.assertLess(sparse["materialized_merge_node_count"], 902)
                self.assertTrue(
                    sparse["state_is_bounded_by_finite_leaf_and_merge_capacity"]
                )
                for level in result["per_level_occupancy"]:
                    self.assertLessEqual(
                        level["maximum_resident_packets"], level["capacity_packets"]
                    )
                    self.assertLessEqual(level["maximum_single_node_packets"], 4)
                    self.assertLessEqual(
                        level["materialized_node_count"], level["logical_node_count"]
                    )

    def test_boundary_padding_hotspot_and_overload_exact_receipts(self) -> None:
        expected = {
            "boundary": {
                "generated": 576,
                "retired": 342,
                "drop": 234,
                "leaves": 6,
                "nodes": 20,
                "occupancy": [24, 20, 16, 8, 8, 4],
                "root_packets": [78, 76],
            },
            "padding": {
                "generated": 384,
                "retired": 224,
                "drop": 160,
                "leaves": 1,
                "nodes": 6,
                "occupancy": [3, 3, 3, 3, 3, 3],
                "root_packets": [30, 26],
            },
            "hotspot": {
                "generated": 16896,
                "retired": 2680,
                "drop": 14216,
                "leaves": 32,
                "nodes": 25,
                "occupancy": [48, 24, 16, 4, 4, 4],
                "root_packets": [407, 401],
            },
            "sustained_overload": {
                "generated": 65536,
                "retired": 7344,
                "drop": 58192,
                "leaves": 64,
                "nodes": 186,
                "occupancy": [256, 256, 172, 44, 12, 4],
                "root_packets": [918, 918],
            },
        }
        for name, values in expected.items():
            result = self.results[name]
            with self.subTest(workload=name):
                self.assertEqual(result["loss"]["generated_events"], values["generated"])
                self.assertEqual(
                    result["conservation"]["root_retired_events"], values["retired"]
                )
                self.assertEqual(
                    result["loss"]["overrun_dropped_events"], values["drop"]
                )
                self.assertEqual(
                    result["sparse_memory"]["materialized_leaf_count"], values["leaves"]
                )
                self.assertEqual(
                    result["sparse_memory"]["materialized_merge_node_count"],
                    values["nodes"],
                )
                self.assertEqual(
                    [
                        level["maximum_resident_packets"]
                        for level in result["per_level_occupancy"]
                    ],
                    values["occupancy"],
                )
                self.assertEqual(
                    result["root_retirement"]["packets_per_lane"],
                    values["root_packets"],
                )
                self.assertEqual(
                    sum(result["root_retirement"]["events_per_lane"]),
                    values["retired"],
                )

        padding = self.results["padding"]["padding"]
        self.assertEqual(padding["logical_inactive_ports"], 14)
        self.assertEqual(padding["unique_inactive_ports_exercised"], 14)
        self.assertGreater(padding["inactive_port_cycle_checks"], 0)
        overload = self.results["sustained_overload"]
        self.assertGreater(overload["backpressure"]["leaf_blocked_valid_lane_cycles"], 0)
        self.assertGreater(
            overload["backpressure"]["leaf_held_payload_stability_checks"], 0
        )
        self.assertTrue(
            all(count > 0 for count in overload["root_retirement"]["packets_per_lane"])
        )

    def test_repeat_workload_is_deterministic(self) -> None:
        self.assertEqual(
            self.results["boundary"], run_scale240_workload("boundary")
        )


class ExactScale240IntegratedCliTest(unittest.TestCase):
    def test_cli_emits_all_four_python_only_receipts(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "full-integrated.json"
            completed = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    "-m",
                    "tests.scale240_hierarchy_model.run_integrated_scale240",
                    "--output",
                    str(output),
                ],
                cwd=ROOT,
                check=False,
                capture_output=True,
                text=True,
            )
            self.assertEqual(completed.returncode, 0, completed.stderr)
            report = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(report["status"], SCALE240_INTEGRATED_STATUS)
        self.assertEqual(report["classification"], "PYTHON_INTEGRATED_REFERENCE_MODEL_ONLY")
        self.assertEqual(report["rtl_status"], "NOT_EVALUATED")
        self.assertEqual(report["physical_status"], "NOT_EVALUATED")
        self.assertEqual(report["workload_count"], 4)
        self.assertEqual(
            [workload["workload"] for workload in report["workloads"]],
            ["boundary", "padding", "hotspot", "sustained_overload"],
        )


if __name__ == "__main__":
    unittest.main()
