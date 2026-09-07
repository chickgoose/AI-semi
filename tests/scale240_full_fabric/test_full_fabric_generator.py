#!/usr/bin/env python3
"""Independent structural oracle for the generated 240x180 scale240 fabric."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from typing import Dict, Iterable, List, Set, Tuple
import unittest


ROOT = Path(__file__).resolve().parents[2]
GENERATOR = ROOT / "rtl" / "scale240" / "generate_scale240_full_fabric.py"
MANIFEST = ROOT / "rtl" / "scale240" / "scale240_full_fabric_manifest.json"
LEAF_RTL = ROOT / "rtl" / "scale240" / "scale240_hybrid_overflow_leaf_4x4.sv"
MERGE_RTL = ROOT / "rtl" / "scale240" / "scale240_merge2.sv"
GENERATED_NAME = "scale240_full_fabric_240x180.sv"

SENSOR_WIDTH = 240
SENSOR_HEIGHT = 180
TILE_SIZE = 4
TILE_COLUMNS = 60
TILE_ROWS = 45
PIXEL_COUNT = 43_200
LEAF_COUNT = 2_700
FANIN = 8
LANES = 2
CHILDREN_PER_MERGE = 4
LEVEL_SOURCE_COUNTS = [2700, 675, 169, 43, 11, 3]
LEVEL_NODE_COUNTS = [675, 169, 43, 11, 3, 1]
LEVEL_ACTIVE_LANES = [5400, 1350, 338, 86, 22, 6]
LEVEL_PADDING_LANES = [0, 2, 6, 2, 2, 2]

Destination = Tuple[int, int, int]
Producer = Tuple[int, int, int]


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def file_sha256(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def oracle_pixel_records() -> Iterable[Tuple[int, int, int]]:
    for pixel in range(PIXEL_COUNT):
        x_coord = pixel % SENSOR_WIDTH
        y_coord = pixel // SENSOR_WIDTH
        tile = (y_coord // TILE_SIZE) * TILE_COLUMNS + (x_coord // TILE_SIZE)
        local = (y_coord % TILE_SIZE) * TILE_SIZE + (x_coord % TILE_SIZE)
        yield pixel, tile, local


def oracle_connections() -> Tuple[Dict[Destination, Producer], Set[Destination]]:
    active: Dict[Destination, Producer] = {}
    padding: Set[Destination] = set()
    for level, (source_count, node_count) in enumerate(
        zip(LEVEL_SOURCE_COUNTS, LEVEL_NODE_COUNTS)
    ):
        for node in range(node_count):
            for input_lane in range(FANIN):
                child = node * CHILDREN_PER_MERGE + input_lane // LANES
                destination = (level, node, input_lane)
                if child < source_count:
                    producer = (level - 1, child, input_lane % LANES)
                    if destination in active or producer in active.values():
                        raise AssertionError("oracle edge is not one-to-one")
                    active[destination] = producer
                else:
                    padding.add(destination)
    return active, padding


def canonical_pixel_digest() -> str:
    stream = "".join(
        f"P,{pixel},{tile},{local}\n"
        for pixel, tile, local in oracle_pixel_records()
    ).encode("ascii")
    return sha256_bytes(stream)


def canonical_edge_digest() -> str:
    active, padding = oracle_connections()
    records: List[str] = []
    for level, node, input_lane in sorted(set(active) | padding):
        destination = (level, node, input_lane)
        if destination in active:
            source_level, source_index, source_lane = active[destination]
            records.append(
                f"E,{level},{node},{input_lane},"
                f"{source_level},{source_index},{source_lane}\n"
            )
        else:
            records.append(f"Z,{level},{node},{input_lane}\n")
    return sha256_bytes("".join(records).encode("ascii"))


def source_level(prefix: str) -> int:
    if prefix == "leaf_lane":
        return -1
    match = re.fullmatch(r"level_(\d+)", prefix)
    if match is None:
        raise AssertionError(f"unknown producer prefix: {prefix}")
    return int(match.group(1))


def parse_forward_assignments(source: str, signal: str) -> Dict[Destination, Producer]:
    pattern = re.compile(
        rf"^  assign level_(\d+)_in_{signal}\[(\d+)\]\[(\d+)\] = "
        rf"(leaf_lane|level_\d+)_{signal}\[(\d+)\]\[(\d+)\];$",
        re.MULTILINE,
    )
    parsed: Dict[Destination, Producer] = {}
    for match in pattern.finditer(source):
        destination = tuple(int(match.group(index)) for index in (1, 2, 3))
        producer = (
            source_level(match.group(4)),
            int(match.group(5)),
            int(match.group(6)),
        )
        if destination in parsed:
            raise AssertionError(f"duplicate {signal} destination {destination}")
        parsed[destination] = producer
    return parsed


def parse_ready_assignments(source: str) -> Dict[Destination, Producer]:
    pattern = re.compile(
        r"^  assign (leaf_lane|level_\d+)_ready\[(\d+)\]\[(\d+)\] = "
        r"level_(\d+)_in_ready\[(\d+)\]\[(\d+)\];$",
        re.MULTILINE,
    )
    parsed: Dict[Destination, Producer] = {}
    for match in pattern.finditer(source):
        producer = (
            source_level(match.group(1)),
            int(match.group(2)),
            int(match.group(3)),
        )
        destination = tuple(int(match.group(index)) for index in (4, 5, 6))
        if destination in parsed:
            raise AssertionError(f"duplicate ready destination {destination}")
        parsed[destination] = producer
    return parsed


def parse_padding(source: str, signal: str) -> Set[Destination]:
    if signal == "valid":
        value = r"1'b0"
    elif signal == "payload":
        value = r"\{PACKET_WIDTH\{1'b0\}\}"
    else:
        raise ValueError(signal)
    pattern = re.compile(
        rf"^  assign level_(\d+)_in_{signal}\[(\d+)\]\[(\d+)\] = {value};$",
        re.MULTILINE,
    )
    return {
        tuple(int(match.group(index)) for index in (1, 2, 3))
        for match in pattern.finditer(source)
    }


class FullFabricGeneratorTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.manifest_bytes = MANIFEST.read_bytes()
        cls.manifest = json.loads(cls.manifest_bytes)
        outputs: List[bytes] = []
        reported_hashes: List[str] = []
        for seed in ("1", "987654321"):
            with tempfile.TemporaryDirectory(prefix="scale240-full-fabric-") as tmp:
                output = Path(tmp) / GENERATED_NAME
                environment = dict(os.environ)
                environment["PYTHONHASHSEED"] = seed
                completed = subprocess.run(
                    [
                        sys.executable,
                        "-B",
                        str(GENERATOR),
                        "--output",
                        str(output),
                        "--print-sha256",
                    ],
                    cwd=tmp,
                    env=environment,
                    check=True,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                )
                if completed.stdout != b"":
                    raise AssertionError("file-output mode wrote unexpected stdout")
                outputs.append(output.read_bytes())
                reported_hashes.append(completed.stderr.decode("ascii").strip())
        cls.generated_bytes = outputs[0]
        cls.generated_source = cls.generated_bytes.decode("utf-8")
        if outputs[0] != outputs[1]:
            raise AssertionError("generator output changed with cwd/PYTHONHASHSEED")
        if reported_hashes != [sha256_bytes(outputs[0])] * 2:
            raise AssertionError("generator-reported SHA-256 is incorrect")

    def test_independent_topology_oracle(self) -> None:
        counts = [LEAF_COUNT]
        while counts[-1] > 1:
            counts.append((counts[-1] + CHILDREN_PER_MERGE - 1) // CHILDREN_PER_MERGE)
        self.assertEqual(counts, [2700, 675, 169, 43, 11, 3, 1])
        self.assertEqual(counts[1:], LEVEL_NODE_COUNTS)
        self.assertEqual(sum(LEVEL_NODE_COUNTS), 902)

        active, padding = oracle_connections()
        active_by_level = [0] * len(LEVEL_NODE_COUNTS)
        padding_by_level = [0] * len(LEVEL_NODE_COUNTS)
        for level, _node, _lane in active:
            active_by_level[level] += 1
        for level, _node, _lane in padding:
            padding_by_level[level] += 1
        self.assertEqual(active_by_level, LEVEL_ACTIVE_LANES)
        self.assertEqual(padding_by_level, LEVEL_PADDING_LANES)
        self.assertEqual(len(active), 7202)
        self.assertEqual(len(padding), 14)
        self.assertEqual(len(active) + len(padding), 902 * FANIN)

        expected_pads = {
            (1, 168, 6), (1, 168, 7),
            *((2, 42, lane) for lane in range(2, 8)),
            (3, 10, 6), (3, 10, 7),
            (4, 2, 6), (4, 2, 7),
            (5, 0, 6), (5, 0, 7),
        }
        self.assertEqual(padding, expected_pads)

    def test_all_pixels_are_an_exact_bijection(self) -> None:
        records = list(oracle_pixel_records())
        self.assertEqual(len(records), PIXEL_COUNT)
        self.assertEqual(records[0], (0, 0, 0))
        self.assertEqual(records[-1], (43199, 2699, 15))
        pairs = {(tile, local) for _pixel, tile, local in records}
        self.assertEqual(len(pairs), PIXEL_COUNT)
        tile_locals: Dict[int, Set[int]] = {tile: set() for tile in range(LEAF_COUNT)}
        for tile, local in pairs:
            tile_locals[tile].add(local)
        for tile in range(LEAF_COUNT):
            self.assertEqual(tile_locals[tile], set(range(16)))
        for pixel, tile, local in records:
            tile_x, tile_y = tile % TILE_COLUMNS, tile // TILE_COLUMNS
            local_x, local_y = local % TILE_SIZE, local // TILE_SIZE
            inverse = (tile_y * TILE_SIZE + local_y) * SENSOR_WIDTH
            inverse += tile_x * TILE_SIZE + local_x
            self.assertEqual(inverse, pixel)

    def test_generated_pixel_scatter_and_gather(self) -> None:
        source = self.generated_source
        input_patterns = {
            "arrival": re.compile(
                r"^  assign leaf_arrival\[(\d+)\] = \{([^}]*)\};$", re.MULTILINE
            ),
            "polarity": re.compile(
                r"^  assign leaf_polarity\[(\d+)\] = \{([^}]*)\};$", re.MULTILINE
            ),
        }
        output_patterns = {
            "accepted": re.compile(
                r"^  assign \{([^}]*)\} = leaf_accepted\[(\d+)\];$", re.MULTILINE
            ),
            "overrun": re.compile(
                r"^  assign \{([^}]*)\} = leaf_overrun\[(\d+)\];$", re.MULTILINE
            ),
        }
        expected_by_tile: Dict[int, List[int]] = {tile: [] for tile in range(LEAF_COUNT)}
        for pixel, tile, local in oracle_pixel_records():
            self.assertEqual(local, len(expected_by_tile[tile]))
            expected_by_tile[tile].append(pixel)

        for signal, pattern in input_patterns.items():
            observed: Dict[int, List[int]] = {}
            for match in pattern.finditer(source):
                tile = int(match.group(1))
                pixels = [
                    int(value)
                    for value in re.findall(rf"{signal}_i\[(\d+)\]", match.group(2))
                ]
                self.assertNotIn(tile, observed)
                observed[tile] = list(reversed(pixels))
            self.assertEqual(observed, expected_by_tile)

        for signal, pattern in output_patterns.items():
            observed = {}
            for match in pattern.finditer(source):
                tile = int(match.group(2))
                pixels = [
                    int(value)
                    for value in re.findall(rf"{signal}_o\[(\d+)\]", match.group(1))
                ]
                self.assertNotIn(tile, observed)
                observed[tile] = list(reversed(pixels))
            self.assertEqual(observed, expected_by_tile)

    def test_generated_leaf_instances_and_payload_contract(self) -> None:
        source = self.generated_source
        leaf_instances = re.findall(
            r"\.TILE_ID\((\d+)\),.*?\.ENABLE_STATS\(0\)\s*"
            r"\) u_leaf_(\d{4}) \(",
            source,
            re.DOTALL,
        )
        expected = [(str(tile), f"{tile:04d}") for tile in range(LEAF_COUNT)]
        self.assertEqual(leaf_instances, expected)
        self.assertEqual(source.count("scale240_hybrid_overflow_leaf_4x4 #("), 2700)
        self.assertEqual(source.count(".ENABLE_STATS(0)"), 2700)
        self.assertEqual(source.count("assign leaf_lane_payload["), 5400)
        self.assertIn("localparam integer PACKET_WIDTH = TILE_ID_W + (4*TAG_W) + 10;", source)
        self.assertIn("logic [43199:0]", source)
        self.assertNotIn("rst_ni", source)

    def test_generated_edges_are_exact_once_and_padding_is_zero(self) -> None:
        expected_active, expected_padding = oracle_connections()
        valid = parse_forward_assignments(self.generated_source, "valid")
        payload = parse_forward_assignments(self.generated_source, "payload")
        ready = parse_ready_assignments(self.generated_source)
        valid_padding = parse_padding(self.generated_source, "valid")
        payload_padding = parse_padding(self.generated_source, "payload")

        self.assertEqual(valid, expected_active)
        self.assertEqual(payload, expected_active)
        self.assertEqual(ready, expected_active)
        self.assertEqual(valid_padding, expected_padding)
        self.assertEqual(payload_padding, expected_padding)
        self.assertEqual(set(valid).isdisjoint(valid_padding), True)

        producers = list(valid.values())
        self.assertEqual(len(producers), len(set(producers)))
        expected_producers: Set[Producer] = {
            (-1, leaf, lane) for leaf in range(LEAF_COUNT) for lane in range(LANES)
        }
        for level, node_count in enumerate(LEVEL_NODE_COUNTS[:-1]):
            expected_producers.update(
                (level, node, lane) for node in range(node_count) for lane in range(LANES)
            )
        self.assertEqual(set(producers), expected_producers)

        all_inputs = set(valid) | valid_padding
        expected_inputs = {
            (level, node, lane)
            for level, node_count in enumerate(LEVEL_NODE_COUNTS)
            for node in range(node_count)
            for lane in range(FANIN)
        }
        self.assertEqual(all_inputs, expected_inputs)

        for leaf in range(LEAF_COUNT):
            for lane in range(LANES):
                source_index = leaf
                for level in range(len(LEVEL_NODE_COUNTS)):
                    parent = source_index // CHILDREN_PER_MERGE
                    destination_lane = 2 * (source_index % CHILDREN_PER_MERGE) + lane
                    self.assertEqual(
                        expected_active[(level, parent, destination_lane)],
                        (level - 1, source_index, lane),
                    )
                    source_index = parent
                self.assertEqual(source_index, 0)

    def test_generated_merge_inventory_and_root(self) -> None:
        source = self.generated_source
        instances = {
            (int(level), int(node))
            for level, node in re.findall(r"u_merge_l(\d+)_n(\d{4}) \(", source)
        }
        expected = {
            (level, node)
            for level, node_count in enumerate(LEVEL_NODE_COUNTS)
            for node in range(node_count)
        }
        self.assertEqual(instances, expected)
        self.assertEqual(source.count("scale240_merge2 #("), 902)
        self.assertEqual(source.count(".INPUT_COUNT(MERGE_FANIN)"), 902)
        self.assertIn("localparam integer MERGE_FANIN = 8;", source)
        self.assertEqual(source.count("assign out_valid_o = level_5_valid[0];"), 1)
        self.assertEqual(source.count("assign level_5_ready[0] = out_ready_i;"), 1)
        self.assertEqual(source.count("assign out_payload_o = level_5_payload[0];"), 1)
        self.assertEqual(
            re.findall(r"assign level_(\d+)_ready\[(\d+)\] = out_ready_i;", source),
            [("5", "0")],
        )

    def test_no_combinational_ready_chain_contract(self) -> None:
        merge_source = MERGE_RTL.read_text(encoding="utf-8")
        arbitration = merge_source.split("// Deterministic admission order:", 1)[1]
        arbitration = arbitration.split("  always_ff @(posedge clk_i)", 1)[0]
        self.assertIn("in_ready_o = '0;", arbitration)
        self.assertIn("if (fifo_count_q[lane_i] < 2)", arbitration)
        self.assertNotIn("out_ready_i", arbitration)
        self.assertNotIn("pop_c", arbitration)
        self.assertIn("assign pop_c = out_valid_o & out_ready_i;", merge_source)
        self.assertIn("if (rst_i)", merge_source)
        self.assertNotIn("rst_ni", merge_source)

    def test_manifest_is_canonical_and_recomputes(self) -> None:
        manifest = self.manifest
        canonical = (json.dumps(manifest, sort_keys=True, indent=2) + "\n").encode("utf-8")
        self.assertEqual(self.manifest_bytes, canonical)
        self.assertEqual(manifest["schema"], "scale240.full_fabric_manifest.v1")
        self.assertEqual(manifest["base_commit"], "e40b21d886a25151101f9e9e02b07cb0b4194ebb")
        self.assertEqual(manifest["geometry"]["pixel_count"], PIXEL_COUNT)
        self.assertEqual(manifest["geometry"]["leaf_count"], LEAF_COUNT)
        self.assertEqual(manifest["topology"]["source_counts"], LEVEL_SOURCE_COUNTS)
        self.assertEqual(manifest["topology"]["merge_node_counts"], LEVEL_NODE_COUNTS)
        self.assertEqual(manifest["topology"]["active_lane_counts"], LEVEL_ACTIVE_LANES)
        self.assertEqual(manifest["topology"]["padding_lane_counts"], LEVEL_PADDING_LANES)
        self.assertEqual(manifest["topology"]["merge_node_total"], 902)
        self.assertEqual(manifest["topology"]["active_lane_total"], 7202)
        self.assertEqual(manifest["topology"]["padding_lane_total"], 14)
        self.assertEqual(manifest["topology"]["root_output_lanes"], 2)
        self.assertEqual(manifest["topology"]["edge_map_sha256"], canonical_edge_digest())
        self.assertEqual(manifest["mapping"]["pixel_map_sha256"], canonical_pixel_digest())

        artifact = manifest["generated_artifact"]
        self.assertFalse(artifact["committed"])
        self.assertEqual(artifact["name"], GENERATED_NAME)
        self.assertEqual(artifact["sha256"], sha256_bytes(self.generated_bytes))
        self.assertEqual(artifact["bytes"], len(self.generated_bytes))
        self.assertEqual(artifact["lines"], len(self.generated_bytes.splitlines()))
        self.assertTrue(self.generated_bytes.endswith(b"\n"))
        self.assertFalse((ROOT / "rtl" / "scale240" / GENERATED_NAME).exists())

        for dependency in manifest["sources"]:
            relative = Path(dependency["path"])
            self.assertFalse(relative.is_absolute())
            self.assertEqual(dependency["sha256"], file_sha256(ROOT / relative))
        self.assertEqual(manifest["verification"]["pass"], [
            "deterministic_generation",
            "exact_structural_mapping",
            "manifest_hashes",
        ])
        self.assertIn("full_scale_hdl_elaboration", manifest["verification"]["hold"])
        self.assertIn("synthesis_and_pnr", manifest["verification"]["hold"])
        self.assertIn("full_240x180_go", manifest["verification"]["hold"])

        def all_strings(value: object) -> Iterable[str]:
            if isinstance(value, str):
                yield value
            elif isinstance(value, dict):
                for key, nested in value.items():
                    yield str(key)
                    yield from all_strings(nested)
            elif isinstance(value, list):
                for nested in value:
                    yield from all_strings(nested)

        self.assertFalse(any(text.startswith("/") for text in all_strings(manifest)))


if __name__ == "__main__":
    unittest.main(verbosity=2)
