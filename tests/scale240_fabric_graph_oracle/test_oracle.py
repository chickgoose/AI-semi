from __future__ import annotations

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from benchmarks.redred_cluster2_scale240.topology import (
    TopologyParameters,
    build_manifest,
)
from tests.scale240_fabric_graph_oracle.graph_fixture import graph_from_manifest
from tests.scale240_fabric_graph_oracle.oracle import (
    canonical_report_json,
    validate_fabric_graph,
)


ROOT = Path(__file__).resolve().parents[2]
EXPECTED = {
    8: {
        "nodes": [675, 169, 43, 11, 3, 1],
        "active": [5_400, 1_350, 338, 86, 22, 6],
        "inactive": [0, 2, 6, 2, 2, 2],
        "merge_count": 902,
        "active_with_root": 7_204,
        "inactive_total": 14,
    },
    12: {
        "nodes": [450, 75, 13, 3, 1],
        "active": [5_400, 900, 150, 26, 6],
        "inactive": [0, 0, 6, 10, 6],
        "merge_count": 542,
        "active_with_root": 6_484,
        "inactive_total": 22,
    },
}


def _plan(fanin: int, payload_width: int = 22) -> dict[str, object]:
    return build_manifest(
        TopologyParameters(merge_input_count=fanin, payload_width=payload_width)
    )


def _validate_rejects(
    test: unittest.TestCase,
    graph: dict[str, object],
    plan: dict[str, object],
) -> None:
    with test.assertRaises((TypeError, ValueError)):
        validate_fabric_graph(graph, plan)


def _copy_stream_signals(destination: dict[str, object], source: dict[str, object]) -> None:
    for signal in ("valid", "payload", "ready"):
        destination[signal] = copy.deepcopy(source[signal])


def _fresh_net_token(graph: dict[str, object]) -> int:
    largest = 0
    endpoints: list[dict[str, object]] = []
    for leaf in graph["leaves"]:
        endpoints.extend(leaf["output_lanes"])
    for merge in graph["merges"]:
        endpoints.extend(merge["input_ports"])
        endpoints.extend(merge["output_lanes"])
    for boundary in graph["root_boundaries"]:
        endpoints.extend(boundary["input_lanes"])
    for endpoint in endpoints:
        for signal in ("valid", "payload", "ready"):
            for bit in endpoint[signal]["bits"]:
                if isinstance(bit, int):
                    largest = max(largest, bit)
    return largest + 1


class PositiveGraphTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.plans = {fanin: _plan(fanin) for fanin in (8, 12)}
        cls.graphs = {
            fanin: graph_from_manifest(cls.plans[fanin]) for fanin in (8, 12)
        }

    def test_fanin8_and_fanin12_exact_elaboration_reports(self) -> None:
        for fanin in (8, 12):
            with self.subTest(fanin=fanin):
                report = validate_fabric_graph(self.graphs[fanin], self.plans[fanin])
                expected = EXPECTED[fanin]
                self.assertEqual(
                    report["status"],
                    "STATIC_ELABORATION_GRAPH_INVARIANTS_VERIFIED",
                )
                self.assertEqual(report["claim_scope"], "CONNECTIVITY_ONLY_NOT_SIMULATION_SYNTHESIS_OR_PPA")
                self.assertEqual(report["fanin"], fanin)
                self.assertEqual(report["payload_width"], 22)
                self.assertEqual(report["leaf_count"], 2_700)
                self.assertEqual(report["pixel_count"], 43_200)
                self.assertEqual(report["leaf_lane_count"], 5_400)
                self.assertEqual(report["verified_leaf_lane_path_count"], 5_400)
                self.assertEqual(report["merge_stage_count"], len(expected["nodes"]))
                self.assertEqual(report["stage_node_counts"], expected["nodes"])
                self.assertEqual(report["stage_active_channel_counts"], expected["active"])
                self.assertEqual(report["stage_inactive_port_counts"], expected["inactive"])
                self.assertEqual(report["merge_node_count"], expected["merge_count"])
                self.assertEqual(
                    report["node_input_channel_count"],
                    sum(expected["active"]),
                )
                self.assertEqual(report["active_channel_count"], expected["active_with_root"])
                self.assertEqual(report["inactive_port_count"], expected["inactive_total"])
                self.assertEqual(
                    report["same_parent_pair_count"],
                    2_700 + expected["merge_count"] - 1,
                )
                self.assertEqual(report["root_merge_count"], 1)
                self.assertEqual(report["root_export_count"], 2)
                self.assertFalse(report["actual_sv_elaboration"])
                self.assertEqual(
                    report["input_provenance_kind"],
                    "PLAN_DERIVED_TEST_FIXTURE",
                )

    def test_ready_direction_report_is_reverse_at_every_stage_and_root(self) -> None:
        for fanin in (8, 12):
            report = validate_fabric_graph(self.graphs[fanin], self.plans[fanin])
            rows = report["stage_ready_directions"]
            self.assertEqual(len(rows), len(EXPECTED[fanin]["nodes"]) + 1)
            for stage, count in enumerate(EXPECTED[fanin]["active"]):
                upstream = "leaf" if stage == 0 else f"merge_stage_{stage - 1}"
                downstream = f"merge_stage_{stage}"
                with self.subTest(fanin=fanin, stage=stage):
                    self.assertEqual(
                        rows[stage],
                        {
                            "forward": f"{upstream}->{downstream}",
                            "ready": f"{downstream}->{upstream}",
                            "channel_count": count,
                        },
                    )
            final_stage = len(EXPECTED[fanin]["nodes"]) - 1
            self.assertEqual(
                rows[-1],
                {
                    "forward": f"merge_stage_{final_stage}->root_boundary",
                    "ready": f"root_boundary->merge_stage_{final_stage}",
                    "channel_count": 2,
                },
            )

    def test_instance_ids_are_opaque(self) -> None:
        graph = copy.deepcopy(self.graphs[12])
        for ordinal, leaf in enumerate(reversed(graph["leaves"])):
            leaf["instance_id"] = f"opaque-leaf::{ordinal * 17 + 3}"
        for ordinal, merge in enumerate(reversed(graph["merges"])):
            merge["instance_id"] = f"not-a-stage-name::{ordinal * 19 + 5}"
        graph["root_boundaries"][0]["instance_id"] = "opaque-external-consumer"
        graph["leaves"].reverse()
        graph["merges"].reverse()
        report = validate_fabric_graph(graph, self.plans[12])
        self.assertEqual(report["stage_node_counts"], EXPECTED[12]["nodes"])
        self.assertEqual(report["verified_leaf_lane_path_count"], 5_400)

    def test_tagged_payload_width_is_not_assumed_to_be_22(self) -> None:
        plan = _plan(8, payload_width=54)
        graph = graph_from_manifest(plan)
        report = validate_fabric_graph(graph, plan)
        self.assertEqual(report["payload_width"], 54)
        self.assertEqual(report["stage_node_counts"], EXPECTED[8]["nodes"])


class MutationRejectionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.plan = _plan(8)
        cls.base = graph_from_manifest(cls.plan)

    def test_rejects_duplicate_producer_and_dropped_producer(self) -> None:
        duplicate = copy.deepcopy(self.base)
        ports = duplicate["merges"][0]["input_ports"]
        _copy_stream_signals(ports[1], ports[0])
        _validate_rejects(self, duplicate, self.plan)

        dropped = copy.deepcopy(self.base)
        port = dropped["merges"][0]["input_ports"][0]
        port["valid"]["bits"] = ["0"]
        port["payload"]["bits"] = ["0"] * 22
        port["ready"]["bits"] = [_fresh_net_token(dropped)]
        _validate_rejects(self, dropped, self.plan)

    def test_rejects_active_inactive_overlap_and_bad_padding(self) -> None:
        overlap = copy.deepcopy(self.base)
        inactive = next(
            port
            for merge in overlap["merges"]
            for port in merge["input_ports"]
            if port["valid"]["bits"] == ["0"]
        )
        _copy_stream_signals(inactive, overlap["merges"][0]["input_ports"][0])
        _validate_rejects(self, overlap, self.plan)

        bad_payload = copy.deepcopy(self.base)
        inactive = next(
            port
            for merge in bad_payload["merges"]
            for port in merge["input_ports"]
            if port["valid"]["bits"] == ["0"]
        )
        inactive["payload"]["bits"][7] = "1"
        _validate_rejects(self, bad_payload, self.plan)

        nonzero_valid = copy.deepcopy(self.base)
        inactive = next(
            port
            for merge in nonzero_valid["merges"]
            for port in merge["input_ports"]
            if port["valid"]["bits"] == ["0"]
        )
        inactive["valid"]["bits"] = ["1"]
        _validate_rejects(self, nonzero_valid, self.plan)

        loaded_ready = copy.deepcopy(self.base)
        inactive = next(
            port
            for merge in loaded_ready["merges"]
            for port in merge["input_ports"]
            if port["valid"]["bits"] == ["0"]
        )
        inactive["ready"]["bits"] = loaded_ready["leaves"][0]["output_lanes"][0]["ready"]["bits"]
        _validate_rejects(self, loaded_ready, self.plan)

    def test_rejects_forward_and_ready_direction_or_signature_errors(self) -> None:
        bad_forward_direction = copy.deepcopy(self.base)
        bad_forward_direction["merges"][0]["input_ports"][0]["valid"]["direction"] = "output"
        _validate_rejects(self, bad_forward_direction, self.plan)

        bad_ready_direction = copy.deepcopy(self.base)
        bad_ready_direction["merges"][0]["input_ports"][0]["ready"]["direction"] = "input"
        _validate_rejects(self, bad_ready_direction, self.plan)

        crossed_ready = copy.deepcopy(self.base)
        first, second = crossed_ready["merges"][0]["input_ports"][:2]
        first["ready"]["bits"], second["ready"]["bits"] = (
            second["ready"]["bits"],
            first["ready"]["bits"],
        )
        _validate_rejects(self, crossed_ready, self.plan)

    def test_rejects_child_lane_split_even_when_all_endpoints_are_exact_once(self) -> None:
        graph = copy.deepcopy(self.base)
        # Stage zero is the first 675 merge instances.  Swapping complete
        # lane-one bindings between two parents preserves every producer and
        # consumer endpoint exactly once, isolating the pair-cohesion rule.
        left = graph["merges"][0]["input_ports"][1]
        right = graph["merges"][1]["input_ports"][1]
        for signal in ("valid", "payload", "ready"):
            left[signal], right[signal] = right[signal], left[signal]
        _validate_rejects(self, graph, self.plan)

    def test_rejects_stage_skip_and_nonunique_root(self) -> None:
        stage_skip = copy.deepcopy(self.base)
        # Exchange one stage-zero input with one stage-one input.  Net usage
        # remains bijective, but both hierarchy direction and plan ancestry
        # are invalid.
        stage_one_first = EXPECTED[8]["nodes"][0]
        lower = stage_skip["merges"][0]["input_ports"][0]
        upper = stage_skip["merges"][stage_one_first]["input_ports"][0]
        for signal in ("valid", "payload", "ready"):
            lower[signal], upper[signal] = upper[signal], lower[signal]
        _validate_rejects(self, stage_skip, self.plan)

        duplicate_root_lane = copy.deepcopy(self.base)
        root_lanes = duplicate_root_lane["root_boundaries"][0]["input_lanes"]
        _copy_stream_signals(root_lanes[1], root_lanes[0])
        _validate_rejects(self, duplicate_root_lane, self.plan)

        two_root_boundaries = copy.deepcopy(self.base)
        extra = copy.deepcopy(two_root_boundaries["root_boundaries"][0])
        extra["instance_id"] = "a-second-root-boundary"
        two_root_boundaries["root_boundaries"].append(extra)
        _validate_rejects(self, two_root_boundaries, self.plan)

    def test_rejects_module_parameter_width_and_geometry_drift(self) -> None:
        mutations: list[dict[str, object]] = []
        bad_module = copy.deepcopy(self.base)
        bad_module["merges"][0]["module"] = "unbounded_merge"
        mutations.append(bad_module)

        bad_fanin = copy.deepcopy(self.base)
        bad_fanin["merges"][0]["parameters"]["INPUT_COUNT"] = 12
        mutations.append(bad_fanin)

        short_payload = copy.deepcopy(self.base)
        short_payload["merges"][0]["input_ports"][0]["payload"]["bits"].pop()
        mutations.append(short_payload)

        duplicate_pixel = copy.deepcopy(self.base)
        duplicate_pixel["leaves"][0]["pixel_ids"][0] = duplicate_pixel["leaves"][0]["pixel_ids"][1]
        mutations.append(duplicate_pixel)

        for index, mutation in enumerate(mutations):
            with self.subTest(mutation=index):
                _validate_rejects(self, mutation, self.plan)


class DeterminismAndCliTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.plan = _plan(12)
        cls.graph = graph_from_manifest(cls.plan)

    def test_report_is_byte_deterministic(self) -> None:
        first = canonical_report_json(validate_fabric_graph(self.graph, self.plan))
        second = canonical_report_json(validate_fabric_graph(self.graph, self.plan))
        self.assertEqual(first, second)
        self.assertTrue(first.endswith("\n"))
        self.assertEqual(json.loads(first)["stage_node_counts"], EXPECTED[12]["nodes"])

    def test_cli_stdout_and_output_file_match_api(self) -> None:
        expected = canonical_report_json(validate_fabric_graph(self.graph, self.plan))
        with tempfile.TemporaryDirectory() as directory:
            graph_path = Path(directory) / "opaque-graph.json"
            plan_path = Path(directory) / "topology-plan.json"
            output_path = Path(directory) / "oracle-report.json"
            graph_path.write_text(json.dumps(self.graph), encoding="utf-8")
            plan_path.write_text(json.dumps(self.plan), encoding="utf-8")
            command = [
                sys.executable,
                "-m",
                "tests.scale240_fabric_graph_oracle.oracle",
                "--graph",
                str(graph_path),
                "--plan",
                str(plan_path),
            ]
            stdout = subprocess.run(
                command,
                cwd=ROOT,
                check=True,
                capture_output=True,
                text=True,
            ).stdout
            self.assertEqual(stdout, expected)
            completed = subprocess.run(
                command + ["--output", str(output_path)],
                cwd=ROOT,
                check=True,
                capture_output=True,
                text=True,
            )
            self.assertEqual(completed.stdout, "")
            self.assertEqual(output_path.read_text(encoding="utf-8"), expected)


if __name__ == "__main__":
    unittest.main(verbosity=2)
