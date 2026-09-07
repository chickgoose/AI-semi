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
    canonical_json,
    validate_manifest,
)


ROOT = Path(__file__).resolve().parents[2]
EXPECTED_STAGE_ROWS = {
    8: (
        (5_400, 675, 0, 1_350),
        (1_350, 169, 2, 338),
        (338, 43, 6, 86),
        (86, 11, 2, 22),
        (22, 3, 2, 6),
        (6, 1, 2, 2),
    ),
    12: (
        (5_400, 450, 0, 900),
        (900, 75, 0, 150),
        (150, 13, 6, 26),
        (26, 3, 10, 6),
        (6, 1, 6, 2),
    ),
}


def _manifest(input_count: int = 8, payload_width: int = 22) -> dict[str, object]:
    manifest = build_manifest(
        TopologyParameters(
            merge_input_count=input_count,
            payload_width=payload_width,
        )
    )
    validate_manifest(manifest)
    return manifest


class ExactGeometryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.manifest = _manifest()

    def test_exact_geometry_leaf_lane_and_pixel_counts(self) -> None:
        geometry = self.manifest["geometry"]
        self.assertEqual(geometry["sensor_width"], 240)
        self.assertEqual(geometry["sensor_height"], 180)
        self.assertEqual(geometry["leaf_width"], 4)
        self.assertEqual(geometry["leaf_height"], 4)
        self.assertEqual(geometry["leaf_columns"], 60)
        self.assertEqual(geometry["leaf_rows"], 45)
        self.assertEqual(geometry["pixels"], 43_200)
        self.assertEqual(geometry["leaves"], 2_700)
        self.assertEqual(geometry["leaf_lane_streams"], 5_400)
        self.assertEqual(len(self.manifest["leaves"]), 2_700)

    def test_every_pixel_and_tile_local_coordinate_is_bijective(self) -> None:
        leaf_ids: set[object] = set()
        tile_ids: set[object] = set()
        tiles: set[tuple[int, int]] = set()
        lane_streams: set[object] = set()
        pixels: set[int] = set()

        for leaf in self.manifest["leaves"]:
            leaf_id = leaf["leaf_id"]
            tile_id = leaf["tile_id"]
            tile_x = leaf["tile_x"]
            tile_y = leaf["tile_y"]
            self.assertNotIn(leaf_id, leaf_ids)
            self.assertNotIn(tile_id, tile_ids)
            self.assertNotIn((tile_x, tile_y), tiles)
            leaf_ids.add(leaf_id)
            tile_ids.add(tile_id)
            tiles.add((tile_x, tile_y))

            expected_pixels = {
                (tile_y * 4 + local_y) * 240 + tile_x * 4 + local_x
                for local_y in range(4)
                for local_x in range(4)
            }
            self.assertEqual(set(leaf["pixel_ids"]), expected_pixels)
            self.assertEqual(len(leaf["pixel_ids"]), 16)
            for pixel_id in leaf["pixel_ids"]:
                self.assertNotIn(pixel_id, pixels)
                pixels.add(pixel_id)

            self.assertEqual(len(leaf["lane_stream_ids"]), 2)
            for stream_id in leaf["lane_stream_ids"]:
                self.assertNotIn(stream_id, lane_streams)
                lane_streams.add(stream_id)

        self.assertEqual(tiles, {(x, y) for y in range(45) for x in range(60)})
        self.assertEqual(pixels, set(range(43_200)))
        self.assertEqual(len(lane_streams), 5_400)

    def test_row_major_leaf_order_and_ids_are_stable(self) -> None:
        leaves = self.manifest["leaves"]
        self.assertEqual(
            [(leaf["tile_x"], leaf["tile_y"]) for leaf in leaves],
            [(x, y) for y in range(45) for x in range(60)],
        )
        self.assertEqual(
            [leaf["leaf_id"] for leaf in leaves],
            sorted(leaf["leaf_id"] for leaf in leaves),
        )
        self.assertEqual(
            [leaf["tile_id"] for leaf in leaves],
            list(range(2_700)),
        )


class StageStructureTest(unittest.TestCase):
    def test_default_fanin8_exact_stage_arithmetic(self) -> None:
        self._check_stage_arithmetic(_manifest(8), 8)

    def test_explicit_fanin12_exact_stage_arithmetic(self) -> None:
        self._check_stage_arithmetic(_manifest(12), 12)

    def _check_stage_arithmetic(
        self, manifest: dict[str, object], input_count: int
    ) -> None:
        stages = manifest["stages"]
        self.assertEqual(len(stages), len(EXPECTED_STAGE_ROWS[input_count]))
        all_node_ids: set[object] = set()
        all_output_ids: set[object] = set()

        for stage, expected in zip(stages, EXPECTED_STAGE_ROWS[input_count]):
            live_inputs, nodes, inactive, outputs = expected
            with self.subTest(input_count=input_count, stage=stage["stage_index"]):
                self.assertEqual(
                    (
                        stage["input_stream_count"],
                        stage["node_count"],
                        stage["inactive_input_count"],
                        stage["output_stream_count"],
                    ),
                    expected,
                )
                self.assertEqual(nodes, (live_inputs + input_count - 1) // input_count)
                self.assertEqual(outputs, nodes * 2)
                self.assertEqual(live_inputs + inactive, nodes * input_count)
                self.assertEqual(len(stage["nodes"]), nodes)

                active_streams: list[object] = []
                inactive_seen = 0
                for node_index, node in enumerate(stage["nodes"]):
                    self.assertEqual(node["stage_index"], stage["stage_index"])
                    self.assertEqual(node["node_index"], node_index)
                    self.assertEqual(node["configured_input_count"], input_count)
                    self.assertLessEqual(node["live_input_count"], input_count)
                    self.assertGreater(node["live_input_count"], 0)
                    self.assertEqual(len(node["input_ports"]), input_count)
                    self.assertEqual(
                        [port["port"] for port in node["input_ports"]],
                        list(range(input_count)),
                    )
                    live_ports = [port for port in node["input_ports"] if port["active"]]
                    dead_ports = [port for port in node["input_ports"] if not port["active"]]
                    self.assertEqual(len(live_ports), node["live_input_count"])
                    self.assertTrue(all(port["stream_id"] is not None for port in live_ports))
                    self.assertTrue(all(port["stream_id"] is None for port in dead_ports))
                    # Canonical padding is suffix-only, preventing an inactive
                    # slot from perturbing deterministic live-stream ordering.
                    self.assertEqual(
                        [port["active"] for port in node["input_ports"]],
                        [True] * len(live_ports) + [False] * len(dead_ports),
                    )
                    active_streams.extend(port["stream_id"] for port in live_ports)
                    inactive_seen += len(dead_ports)

                    self.assertNotIn(node["node_id"], all_node_ids)
                    all_node_ids.add(node["node_id"])
                    self.assertEqual(len(node["output_stream_ids"]), 2)
                    self.assertEqual(len(set(node["output_stream_ids"])), 2)
                    for output_id in node["output_stream_ids"]:
                        self.assertNotIn(output_id, all_output_ids)
                        all_output_ids.add(output_id)

                self.assertEqual(len(active_streams), live_inputs)
                self.assertEqual(len(set(active_streams)), live_inputs)
                self.assertEqual(inactive_seen, inactive)

        self.assertEqual(
            sum(stage["node_count"] for stage in stages),
            902 if input_count == 8 else 542,
        )
        self.assertEqual(
            sum(stage["inactive_input_count"] for stage in stages),
            14 if input_count == 8 else 22,
        )

    def test_stage_stream_sets_connect_without_drop_or_duplicate(self) -> None:
        for input_count in (8, 12):
            manifest = _manifest(input_count)
            previous = {
                stream_id
                for leaf in manifest["leaves"]
                for stream_id in leaf["lane_stream_ids"]
            }
            for stage in manifest["stages"]:
                consumed = [
                    port["stream_id"]
                    for node in stage["nodes"]
                    for port in node["input_ports"]
                    if port["active"]
                ]
                with self.subTest(input_count=input_count, stage=stage["stage_index"]):
                    self.assertEqual(len(consumed), len(set(consumed)))
                    self.assertEqual(set(consumed), previous)
                previous = {
                    stream_id
                    for node in stage["nodes"]
                    for stream_id in node["output_stream_ids"]
                }
            self.assertEqual(previous, set(manifest["roots"]["stream_ids"]))
            self.assertEqual(len(previous), 2)


class PathAndValidationTest(unittest.TestCase):
    def test_all_leaf_lanes_have_one_node_ancestry_and_two_possible_roots(self) -> None:
        for input_count in (8, 12):
            manifest = _manifest(input_count)
            stages = manifest["stages"]
            node_by_id = {
                node["node_id"]: node
                for stage in stages
                for node in stage["nodes"]
            }
            consumer_by_stream: list[dict[object, object]] = []
            for stage in stages:
                consumers: dict[object, object] = {}
                for node in stage["nodes"]:
                    for port in node["input_ports"]:
                        if port["active"]:
                            self.assertNotIn(port["stream_id"], consumers)
                            consumers[port["stream_id"]] = node["node_id"]
                consumer_by_stream.append(consumers)

            expected_sources = {
                (leaf["leaf_id"], lane, stream_id)
                for leaf in manifest["leaves"]
                for lane, stream_id in enumerate(leaf["lane_stream_ids"])
            }
            paths = manifest["leaf_lane_paths"]
            self.assertEqual(len(paths), 5_400)
            self.assertEqual(
                {
                    (path["leaf_id"], path["lane"], path["source_stream_id"])
                    for path in paths
                },
                expected_sources,
            )

            roots = set(manifest["roots"]["stream_ids"])
            for path in paths:
                stream_id = path["source_stream_id"]
                ancestry: list[object] = []
                for stage_index in range(len(stages)):
                    self.assertIn(stream_id, consumer_by_stream[stage_index])
                    node_id = consumer_by_stream[stage_index][stream_id]
                    ancestry.append(node_id)
                    outputs = node_by_id[node_id]["output_stream_ids"]
                    if stage_index + 1 < len(stages):
                        # Either output lane may carry the packet. Both must
                        # therefore enter the same next merge node for unique
                        # static node ancestry.
                        next_parents = {
                            consumer_by_stream[stage_index + 1][output]
                            for output in outputs
                        }
                        self.assertEqual(len(next_parents), 1)
                        stream_id = outputs[0]
                    else:
                        self.assertEqual(set(outputs), roots)

                self.assertEqual(path["merge_node_ids"], ancestry)
                self.assertEqual(path["root_node_id"], ancestry[-1])
                self.assertEqual(set(path["possible_root_stream_ids"]), roots)

    def test_validator_rejects_drop_duplicate_and_active_padding_mutations(self) -> None:
        base = _manifest()
        mutations = []

        duplicate = copy.deepcopy(base)
        first_ports = duplicate["stages"][0]["nodes"][0]["input_ports"]
        first_ports[1]["stream_id"] = first_ports[0]["stream_id"]
        mutations.append(duplicate)

        dropped = copy.deepcopy(base)
        dropped_port = dropped["stages"][0]["nodes"][0]["input_ports"][0]
        dropped_port["active"] = False
        dropped_port["stream_id"] = None
        mutations.append(dropped)

        fake_padding = copy.deepcopy(base)
        padded_stage = next(
            stage for stage in fake_padding["stages"] if stage["inactive_input_count"]
        )
        padded_port = next(
            port
            for node in padded_stage["nodes"]
            for port in node["input_ports"]
            if not port["active"]
        )
        padded_port["active"] = True
        padded_port["stream_id"] = "fake_live_stream"
        mutations.append(fake_padding)

        bad_path = copy.deepcopy(base)
        bad_path["leaf_lane_paths"][0]["merge_node_ids"] = list(
            reversed(bad_path["leaf_lane_paths"][0]["merge_node_ids"])
        )
        mutations.append(bad_path)

        for index, mutation in enumerate(mutations):
            with self.subTest(mutation=index), self.assertRaises((TypeError, ValueError)):
                validate_manifest(mutation)


class AccountingAndReproducibilityTest(unittest.TestCase):
    def test_raw_queue_state_is_exact_and_explicitly_not_ppa(self) -> None:
        expected = {
            8: (902, 79_376, 7_216, 2_706, 89_298),
            12: (542, 47_696, 4_336, 2_168, 54_200),
        }
        for input_count, (
            node_count,
            payload_bits,
            fifo_control_bits,
            scheduler_bits,
            total_bits,
        ) in expected.items():
            manifest = _manifest(input_count, 22)
            raw = manifest["raw_state_bits"]
            per_node = raw["per_node"]
            totals = raw["totals"]
            with self.subTest(input_count=input_count):
                self.assertEqual(totals["node_count"], node_count)
                self.assertEqual(totals["fifo_payload_bits"], payload_bits)
                self.assertEqual(totals["fifo_control_bits"], fifo_control_bits)
                self.assertEqual(
                    totals["round_robin_scheduler_bits"], scheduler_bits
                )
                self.assertEqual(
                    totals["raw_queue_storage_bits"],
                    payload_bits + fifo_control_bits,
                )
                self.assertEqual(
                    totals["total_declared_synthesizable_state_bits"], total_bits
                )
                self.assertEqual(
                    per_node["total_declared_synthesizable_state_bits"],
                    4 * 22 + 8 + (input_count - 1).bit_length(),
                )

            serialized = canonical_json(manifest).lower()
            self.assertIn("raw", serialized)
            self.assertIn("not", serialized)
            self.assertNotIn("mm2", serialized)
            self.assertNotIn("um2", serialized)
            self.assertNotIn("mhz", serialized)
            not_claimed = manifest["claim_scope"]["not_claimed"]
            for excluded in ("mapped_area", "placed_or_routed_area", "timing", "power"):
                self.assertIn(excluded, not_claimed)

    def test_payload_width_changes_only_four_payload_words_per_node(self) -> None:
        for input_count in (8, 12):
            narrow = _manifest(input_count, 22)
            wide = _manifest(input_count, 38)
            narrow_totals = narrow["raw_state_bits"]["totals"]
            wide_totals = wide["raw_state_bits"]["totals"]
            node_count = narrow_totals["node_count"]
            self.assertEqual(
                wide_totals["total_declared_synthesizable_state_bits"]
                - narrow_totals["total_declared_synthesizable_state_bits"],
                node_count * 4 * (38 - 22),
            )
            self.assertEqual(
                wide_totals["fifo_control_bits"],
                narrow_totals["fifo_control_bits"],
            )
            self.assertEqual(
                wide_totals["round_robin_scheduler_bits"],
                narrow_totals["round_robin_scheduler_bits"],
            )

    def test_api_and_cli_are_byte_deterministic(self) -> None:
        parameters = TopologyParameters(merge_input_count=12, payload_width=30)
        first = canonical_json(build_manifest(parameters))
        second = canonical_json(build_manifest(parameters))
        self.assertEqual(first, second)
        self.assertTrue(first.endswith("\n"))
        self.assertEqual(json.loads(first)["parameters"]["merge_input_count"], 12)

        command = [
            sys.executable,
            "-m",
            "benchmarks.redred_cluster2_scale240.topology",
            "--input-count",
            "12",
            "--payload-width",
            "30",
        ]
        cli_first = subprocess.run(
            command, cwd=ROOT, check=True, capture_output=True, text=True
        ).stdout
        cli_second = subprocess.run(
            command, cwd=ROOT, check=True, capture_output=True, text=True
        ).stdout
        self.assertEqual(cli_first, cli_second)
        self.assertEqual(cli_first, first)

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "topology.json"
            completed = subprocess.run(
                command + ["--output", str(output)],
                cwd=ROOT,
                check=True,
                capture_output=True,
                text=True,
            )
            self.assertEqual(completed.stdout, "")
            self.assertEqual(output.read_text(encoding="utf-8"), first)

    def test_invalid_parameters_and_cli_fanin_fail_closed(self) -> None:
        for kwargs in (
            {"merge_input_count": 0},
            {"merge_input_count": 7},
            {"merge_input_count": 9},
            {"merge_input_count": 13},
            {"merge_input_count": True},
            {"payload_width": 0},
            {"payload_width": True},
        ):
            values = {"merge_input_count": 8, "payload_width": 22}
            values.update(kwargs)
            with self.subTest(kwargs=kwargs), self.assertRaises((TypeError, ValueError)):
                TopologyParameters(**values)

        completed = subprocess.run(
            [
                sys.executable,
                "-m",
                "benchmarks.redred_cluster2_scale240.topology",
                "--input-count",
                "9",
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(completed.returncode, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
