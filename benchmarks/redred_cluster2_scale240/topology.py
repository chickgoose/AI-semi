#!/usr/bin/env python3
"""Generate and verify a deterministic scale240 merge topology manifest.

This is connectivity planning and raw RTL-state arithmetic, not a complete RTL
fabric or a physical implementation estimate.  Payloads remain opaque and no
candidate, priority, or event-selection policy is introduced here.
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Sequence


SCHEMA = "redred.cluster2_scale240.merge_topology/v1"
STATUS = "TOPOLOGY_PLAN_ONLY"
SENSOR_WIDTH = 240
SENSOR_HEIGHT = 180
LEAF_WIDTH = 4
LEAF_HEIGHT = 4
LEAF_COLUMNS = SENSOR_WIDTH // LEAF_WIDTH
LEAF_ROWS = SENSOR_HEIGHT // LEAF_HEIGHT
LEAF_COUNT = LEAF_COLUMNS * LEAF_ROWS
LEAF_LANES = 2
PIXEL_COUNT = SENSOR_WIDTH * SENSOR_HEIGHT
_SELECTABLE_INPUT_COUNTS = (8, 12)
INTEGRATED_BASE_COMMIT = "95672584b4f8b5ae7e4132224ec000b5e2cee38f"
MERGE2_RTL_BLOB = "fc0d2179395d0169a1c775f505a233b55b5f2190"


def _integer(value: int, name: str, *, minimum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an integer")
    if value < minimum:
        raise ValueError(f"{name} must be >= {minimum}")
    return value


def _ceil_div(numerator: int, denominator: int) -> int:
    return (numerator + denominator - 1) // denominator


def _ceil_log2(value: int) -> int:
    _integer(value, "log2 value", minimum=1)
    return (value - 1).bit_length()


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


@dataclass(frozen=True, slots=True)
class TopologyParameters:
    """Inputs that affect hierarchy shape and raw merge storage."""

    merge_input_count: int = 8
    payload_width: int = 22

    def __post_init__(self) -> None:
        _integer(self.merge_input_count, "merge_input_count", minimum=1)
        _integer(self.payload_width, "payload_width", minimum=1)
        if self.merge_input_count not in _SELECTABLE_INPUT_COUNTS:
            raise ValueError(
                "merge_input_count must be 8, or explicitly selected as 12"
            )


def _leaf_stream_id(leaf_id: int, lane: int) -> str:
    return f"leaf_t{leaf_id:04d}_l{lane}"


def _node_id(stage_index: int, node_index: int) -> str:
    return f"m_s{stage_index:02d}_n{node_index:04d}"


def _node_output_id(node_id: str, lane: int) -> str:
    return f"{node_id}_o{lane}"


def _build_leaves() -> tuple[list[dict[str, object]], list[str]]:
    leaves: list[dict[str, object]] = []
    streams: list[str] = []
    for tile_y in range(LEAF_ROWS):
        for tile_x in range(LEAF_COLUMNS):
            leaf_id = tile_y * LEAF_COLUMNS + tile_x
            pixel_ids = [
                (tile_y * LEAF_HEIGHT + local_y) * SENSOR_WIDTH
                + tile_x * LEAF_WIDTH
                + local_x
                for local_y in range(LEAF_HEIGHT)
                for local_x in range(LEAF_WIDTH)
            ]
            lane_stream_ids = [
                _leaf_stream_id(leaf_id, lane) for lane in range(LEAF_LANES)
            ]
            streams.extend(lane_stream_ids)
            leaves.append(
                {
                    "leaf_id": leaf_id,
                    "tile_id": leaf_id,
                    "tile_x": tile_x,
                    "tile_y": tile_y,
                    "pixel_ids": pixel_ids,
                    "lane_stream_ids": lane_stream_ids,
                }
            )
    return leaves, streams


def _build_stages(
    initial_streams: Sequence[str], input_count: int
) -> tuple[list[dict[str, object]], list[str]]:
    stages: list[dict[str, object]] = []
    current_streams = list(initial_streams)
    stage_index = 0

    while True:
        node_count = _ceil_div(len(current_streams), input_count)
        nodes: list[dict[str, object]] = []
        output_streams: list[str] = []
        for node_index in range(node_count):
            node_id = _node_id(stage_index, node_index)
            start = node_index * input_count
            live = current_streams[start : start + input_count]
            padded: list[str | None] = list(live)
            padded.extend([None] * (input_count - len(live)))
            outputs = [_node_output_id(node_id, lane) for lane in range(LEAF_LANES)]
            output_streams.extend(outputs)
            nodes.append(
                {
                    "node_id": node_id,
                    "stage_index": stage_index,
                    "node_index": node_index,
                    "configured_input_count": input_count,
                    "live_input_count": len(live),
                    "input_ports": [
                        {
                            "port": port,
                            "active": stream_id is not None,
                            "stream_id": stream_id,
                        }
                        for port, stream_id in enumerate(padded)
                    ],
                    "output_stream_ids": outputs,
                }
            )

        inactive_count = node_count * input_count - len(current_streams)
        stages.append(
            {
                "stage_id": f"stage_{stage_index:02d}",
                "stage_index": stage_index,
                "input_stream_count": len(current_streams),
                "node_count": node_count,
                "output_stream_count": len(output_streams),
                "inactive_input_count": inactive_count,
                "nodes": nodes,
            }
        )
        if len(output_streams) == LEAF_LANES:
            return stages, output_streams
        current_streams = output_streams
        stage_index += 1


def _index_nodes(
    stages: Sequence[Mapping[str, object]],
) -> tuple[dict[str, Mapping[str, object]], dict[str, str]]:
    nodes: dict[str, Mapping[str, object]] = {}
    consumer: dict[str, str] = {}
    for stage in stages:
        for node_object in stage["nodes"]:  # type: ignore[index]
            node = node_object  # type: ignore[assignment]
            node_id = node["node_id"]  # type: ignore[index]
            _require(isinstance(node_id, str), "node_id must be a string")
            _require(node_id not in nodes, f"duplicate node ID {node_id}")
            nodes[node_id] = node
            for port_object in node["input_ports"]:  # type: ignore[index]
                port = port_object  # type: ignore[assignment]
                if port["active"]:  # type: ignore[index]
                    stream_id = port["stream_id"]  # type: ignore[index]
                    _require(isinstance(stream_id, str), "active port needs stream_id")
                    _require(
                        stream_id not in consumer,
                        f"stream {stream_id} has multiple consumers",
                    )
                    consumer[stream_id] = node_id
    return nodes, consumer


def _leaf_lane_paths(
    leaves: Sequence[Mapping[str, object]],
    stages: Sequence[Mapping[str, object]],
    root_stream_ids: Sequence[str],
) -> list[dict[str, object]]:
    nodes, consumer = _index_nodes(stages)
    paths: list[dict[str, object]] = []
    final_node_id = stages[-1]["nodes"][0]["node_id"]  # type: ignore[index]

    for leaf in leaves:
        for lane, source_stream_id in enumerate(leaf["lane_stream_ids"]):  # type: ignore[index]
            node_id = consumer[source_stream_id]
            node_path: list[str] = []
            while True:
                _require(node_id not in node_path, "cycle in merge-node ancestry")
                node_path.append(node_id)
                outputs = nodes[node_id]["output_stream_ids"]  # type: ignore[index]
                next_consumers = {consumer.get(stream_id) for stream_id in outputs}
                if next_consumers == {None}:
                    break
                _require(
                    None not in next_consumers and len(next_consumers) == 1,
                    f"outputs of {node_id} do not share one parent node",
                )
                node_id = next_consumers.pop()  # type: ignore[assignment]
            _require(node_id == final_node_id, "leaf path did not reach root node")
            paths.append(
                {
                    "leaf_id": leaf["leaf_id"],
                    "lane": lane,
                    "source_stream_id": source_stream_id,
                    "merge_node_ids": node_path,
                    "root_node_id": final_node_id,
                    "possible_root_stream_ids": list(root_stream_ids),
                }
            )
    return paths


def _raw_state_bits(
    parameters: TopologyParameters, node_count: int
) -> dict[str, object]:
    input_count = parameters.merge_input_count
    payload_width = parameters.payload_width
    rr_pointer_width = max(1, _ceil_log2(input_count))
    fifo_payload_per_node = 4 * payload_width
    fifo_read_pointers_per_node = 2
    fifo_write_pointers_per_node = 2
    fifo_occupancy_per_node = 4
    fifo_control_per_node = (
        fifo_read_pointers_per_node
        + fifo_write_pointers_per_node
        + fifo_occupancy_per_node
    )
    queue_per_node = fifo_payload_per_node + fifo_control_per_node
    total_per_node = queue_per_node + rr_pointer_width
    return {
        "classification": "RAW_RTL_DECLARATION_BITS",
        "boundary": "SCALE240_MERGE2_NODES_ONLY",
        "rtl_source": "rtl/scale240/scale240_merge2.sv",
        "assumptions": {
            "payload_width": payload_width,
            "configured_input_count_every_node": input_count,
            "output_lanes": 2,
            "fifo_depth_per_output_lane": 2,
            "payload_words_per_node": 4,
        },
        "per_node": {
            "fifo_payload_bits": fifo_payload_per_node,
            "fifo_read_pointer_bits": fifo_read_pointers_per_node,
            "fifo_write_pointer_bits": fifo_write_pointers_per_node,
            "fifo_occupancy_count_bits": fifo_occupancy_per_node,
            "fifo_control_bits": fifo_control_per_node,
            "raw_queue_storage_bits": queue_per_node,
            "round_robin_scheduler_bits": rr_pointer_width,
            "total_declared_synthesizable_state_bits": total_per_node,
        },
        "totals": {
            "node_count": node_count,
            "fifo_payload_bits": node_count * fifo_payload_per_node,
            "fifo_control_bits": node_count * fifo_control_per_node,
            "raw_queue_storage_bits": node_count * queue_per_node,
            "round_robin_scheduler_bits": node_count * rr_pointer_width,
            "total_declared_synthesizable_state_bits": node_count * total_per_node,
        },
        "excluded": [
            "combinational_arbitration_and_ready_logic",
            "ifndef_SYNTHESIS_assertion_history",
            "leaf_storage",
            "wiring_and_routing",
            "clock_reset_and_scan",
            "physical_overhead",
        ],
        "note": (
            "Raw source-declaration arithmetic only; not synthesis, mapped area, "
            "placed-and-routed area, timing, frequency, power, or PPA evidence."
        ),
    }


def build_manifest(parameters: TopologyParameters = TopologyParameters()) -> dict[str, object]:
    """Build and internally verify the canonical topology manifest."""

    if not isinstance(parameters, TopologyParameters):
        raise TypeError("parameters must be TopologyParameters")
    leaves, leaf_streams = _build_leaves()
    stages, root_stream_ids = _build_stages(
        leaf_streams, parameters.merge_input_count
    )
    node_count = sum(stage["node_count"] for stage in stages)  # type: ignore[arg-type]
    merge_output_count = 2 * node_count
    configured_ports = node_count * parameters.merge_input_count
    live_connections = sum(
        stage["input_stream_count"] for stage in stages  # type: ignore[misc]
    )
    inactive_ports = configured_ports - live_connections
    root_node_id = stages[-1]["nodes"][0]["node_id"]  # type: ignore[index]

    manifest: dict[str, object] = {
        "schema": SCHEMA,
        "status": STATUS,
        "claim_scope": {
            "classification": "DETERMINISTIC_CONNECTIVITY_PLAN",
            "candidate_policy": "NONE_PAYLOADS_ARE_OPAQUE",
            "artifact_boundary": "MANIFEST_NOT_A_COMPLETE_RTL_FABRIC",
            "path_semantics": (
                "Unique merge-node ancestry to one root node; scale240_merge2 "
                "dynamically chooses either root output lane."
            ),
            "not_claimed": [
                "full_rtl_pass",
                "end_to_end_packet_ordering",
                "losslessness_across_reset",
                "synthesis_result",
                "mapped_area",
                "placed_or_routed_area",
                "timing",
                "frequency",
                "power",
                "ppa",
            ],
        },
        "source_evidence": {
            "integrated_base_commit": INTEGRATED_BASE_COMMIT,
            "merge2_rtl_path": "rtl/scale240/scale240_merge2.sv",
            "merge2_rtl_git_blob": MERGE2_RTL_BLOB,
        },
        "parameters": {
            "merge_input_count": parameters.merge_input_count,
            "input_count_policy": (
                "DEFAULT_MAX_8"
                if parameters.merge_input_count == 8
                else "EXPLICIT_MAX_12"
            ),
            "payload_width": parameters.payload_width,
            "ordering_policy": "ROW_MAJOR_LEAF_THEN_LANE_CONSECUTIVE_STREAM_CHUNKS",
            "inactive_input_contract": "valid=0_payload=0",
        },
        "geometry": {
            "sensor_width": SENSOR_WIDTH,
            "sensor_height": SENSOR_HEIGHT,
            "pixels": PIXEL_COUNT,
            "leaf_width": LEAF_WIDTH,
            "leaf_height": LEAF_HEIGHT,
            "leaf_columns": LEAF_COLUMNS,
            "leaf_rows": LEAF_ROWS,
            "leaves": LEAF_COUNT,
            "pixels_per_leaf": LEAF_WIDTH * LEAF_HEIGHT,
            "lanes_per_leaf": LEAF_LANES,
            "leaf_lane_streams": LEAF_COUNT * LEAF_LANES,
        },
        "leaves": leaves,
        "stages": stages,
        "roots": {
            "root_node_id": root_node_id,
            "stream_ids": root_stream_ids,
            "lane_selection": "DYNAMIC_INSIDE_ROOT_MERGE",
        },
        "leaf_lane_paths": _leaf_lane_paths(leaves, stages, root_stream_ids),
        "structure": {
            "merge_stage_count": len(stages),
            "merge_node_count": node_count,
            "leaf_lane_stream_count": len(leaf_streams),
            "merge_output_stream_count": merge_output_count,
            "internal_merge_output_stream_count": merge_output_count - LEAF_LANES,
            "root_output_stream_count": LEAF_LANES,
            "live_node_input_connections": live_connections,
            "configured_node_input_ports": configured_ports,
            "inactive_padded_input_ports": inactive_ports,
            "total_declared_stream_ids": len(leaf_streams) + merge_output_count,
        },
        "raw_state_bits": _raw_state_bits(parameters, node_count),
    }
    manifest["verification"] = validate_manifest(manifest)
    return manifest


def validate_manifest(manifest: Mapping[str, object]) -> dict[str, object]:
    """Exhaustively validate topology, IDs, geometry, and raw-bit arithmetic."""

    if not isinstance(manifest, Mapping):
        raise TypeError("manifest must be a mapping")
    _require(manifest.get("schema") == SCHEMA, "unexpected topology schema")
    _require(manifest.get("status") == STATUS, "unexpected topology status")
    _require(
        manifest.get("source_evidence")
        == {
            "integrated_base_commit": INTEGRATED_BASE_COMMIT,
            "merge2_rtl_path": "rtl/scale240/scale240_merge2.sv",
            "merge2_rtl_git_blob": MERGE2_RTL_BLOB,
        },
        "source evidence mismatch",
    )
    parameters = manifest["parameters"]  # type: ignore[index]
    input_count = parameters["merge_input_count"]  # type: ignore[index]
    payload_width = parameters["payload_width"]  # type: ignore[index]
    checked = TopologyParameters(input_count, payload_width)
    expected_policy = "DEFAULT_MAX_8" if input_count == 8 else "EXPLICIT_MAX_12"
    _require(parameters["input_count_policy"] == expected_policy, "bad input-count policy")  # type: ignore[index]
    _require(
        parameters["ordering_policy"]
        == "ROW_MAJOR_LEAF_THEN_LANE_CONSECUTIVE_STREAM_CHUNKS",
        "bad stream ordering policy",
    )  # type: ignore[index]
    _require(parameters["inactive_input_contract"] == "valid=0_payload=0", "bad padding contract")  # type: ignore[index]

    geometry = manifest["geometry"]  # type: ignore[index]
    expected_geometry = {
        "sensor_width": SENSOR_WIDTH,
        "sensor_height": SENSOR_HEIGHT,
        "pixels": PIXEL_COUNT,
        "leaf_width": LEAF_WIDTH,
        "leaf_height": LEAF_HEIGHT,
        "leaf_columns": LEAF_COLUMNS,
        "leaf_rows": LEAF_ROWS,
        "leaves": LEAF_COUNT,
        "pixels_per_leaf": LEAF_WIDTH * LEAF_HEIGHT,
        "lanes_per_leaf": LEAF_LANES,
        "leaf_lane_streams": LEAF_COUNT * LEAF_LANES,
    }
    _require(geometry == expected_geometry, "geometry is not exact 240x180/4x4")

    leaves = manifest["leaves"]  # type: ignore[index]
    _require(len(leaves) == LEAF_COUNT, "wrong leaf count")  # type: ignore[arg-type]
    all_pixels: list[int] = []
    leaf_streams: list[str] = []
    for expected_leaf_id, leaf in enumerate(leaves):  # type: ignore[arg-type]
        tile_x = expected_leaf_id % LEAF_COLUMNS
        tile_y = expected_leaf_id // LEAF_COLUMNS
        _require(leaf["leaf_id"] == expected_leaf_id, "non-deterministic leaf ID")
        _require(leaf["tile_id"] == expected_leaf_id, "tile ID mismatch")
        _require(leaf["tile_x"] == tile_x and leaf["tile_y"] == tile_y, "tile coordinate mismatch")
        expected_pixels = [
            (tile_y * LEAF_HEIGHT + local_y) * SENSOR_WIDTH
            + tile_x * LEAF_WIDTH
            + local_x
            for local_y in range(LEAF_HEIGHT)
            for local_x in range(LEAF_WIDTH)
        ]
        _require(leaf["pixel_ids"] == expected_pixels, "leaf pixel map mismatch")
        all_pixels.extend(leaf["pixel_ids"])
        expected_streams = [
            _leaf_stream_id(expected_leaf_id, lane) for lane in range(LEAF_LANES)
        ]
        _require(leaf["lane_stream_ids"] == expected_streams, "leaf lane ID mismatch")
        leaf_streams.extend(expected_streams)
    _require(
        len(all_pixels) == PIXEL_COUNT
        and len(set(all_pixels)) == PIXEL_COUNT
        and set(all_pixels) == set(range(PIXEL_COUNT)),
        "pixel/tile map is not a 43,200-pixel bijection",
    )

    stages = manifest["stages"]  # type: ignore[index]
    _require(len(stages) >= 1, "topology needs at least one merge stage")  # type: ignore[arg-type]
    expected_inputs = leaf_streams
    all_output_ids: list[str] = []
    total_inactive = 0
    total_live_connections = 0
    for stage_index, stage in enumerate(stages):  # type: ignore[arg-type]
        expected_node_count = _ceil_div(len(expected_inputs), input_count)
        _require(stage["stage_id"] == f"stage_{stage_index:02d}", "bad stage ID")
        _require(stage["stage_index"] == stage_index, "bad stage index")
        _require(stage["input_stream_count"] == len(expected_inputs), "bad stage input count")
        _require(stage["node_count"] == expected_node_count, "bad stage node count")
        _require(stage["output_stream_count"] == 2 * expected_node_count, "bad stage output count")
        expected_inactive = expected_node_count * input_count - len(expected_inputs)
        _require(stage["inactive_input_count"] == expected_inactive, "bad stage padding count")
        _require(len(stage["nodes"]) == expected_node_count, "node list length mismatch")
        stage_outputs: list[str] = []
        flattened_live: list[str] = []
        for node_index, node in enumerate(stage["nodes"]):
            node_id = _node_id(stage_index, node_index)
            _require(node["node_id"] == node_id, "non-deterministic node ID")
            _require(node["stage_index"] == stage_index, "node stage mismatch")
            _require(node["node_index"] == node_index, "node index mismatch")
            _require(node["configured_input_count"] == input_count, "node fan-in mismatch")
            ports = node["input_ports"]
            _require(len(ports) == input_count, "node does not expose every input port")
            expected_live = expected_inputs[
                node_index * input_count : (node_index + 1) * input_count
            ]
            _require(node["live_input_count"] == len(expected_live), "bad live input count")
            for port_index, port in enumerate(ports):
                expected_stream = (
                    expected_live[port_index] if port_index < len(expected_live) else None
                )
                _require(port["port"] == port_index, "non-deterministic port index")
                _require(port["active"] == (expected_stream is not None), "bad port active flag")
                _require(port["stream_id"] == expected_stream, "bad port stream or padding")
                if expected_stream is not None:
                    flattened_live.append(expected_stream)
            expected_outputs = [_node_output_id(node_id, lane) for lane in range(2)]
            _require(node["output_stream_ids"] == expected_outputs, "bad output stream IDs")
            stage_outputs.extend(expected_outputs)
        _require(flattened_live == expected_inputs, "stage drops, duplicates, or reorders live streams")
        all_output_ids.extend(stage_outputs)
        total_inactive += expected_inactive
        total_live_connections += len(expected_inputs)
        expected_inputs = stage_outputs
    _require(len(expected_inputs) == LEAF_LANES, "final stage must expose two root streams")
    _require(len(all_output_ids) == len(set(all_output_ids)), "duplicate merge output ID")

    nodes, consumer = _index_nodes(stages)
    nonroot_outputs = set(all_output_ids) - set(expected_inputs)
    _require(set(leaf_streams).issubset(consumer), "a leaf lane has no consumer")
    _require(nonroot_outputs.issubset(consumer), "an internal stream has no consumer")
    _require(set(expected_inputs).isdisjoint(consumer), "a root stream has an internal consumer")
    _require(len(consumer) == len(leaf_streams) + len(nonroot_outputs), "unexpected consumed stream")

    final_node = stages[-1]["nodes"][0]
    roots = manifest["roots"]  # type: ignore[index]
    _require(roots["root_node_id"] == final_node["node_id"], "bad root node")
    _require(roots["stream_ids"] == expected_inputs, "bad root stream list")
    _require(roots["lane_selection"] == "DYNAMIC_INSIDE_ROOT_MERGE", "bad root semantics")

    expected_paths = _leaf_lane_paths(leaves, stages, expected_inputs)
    _require(manifest["leaf_lane_paths"] == expected_paths, "leaf lane path table mismatch")
    _require(len(expected_paths) == LEAF_COUNT * LEAF_LANES, "wrong leaf path count")
    _require(
        all(path["root_node_id"] == final_node["node_id"] for path in expected_paths),
        "leaf path misses root node",
    )

    node_count = len(nodes)
    expected_structure = {
        "merge_stage_count": len(stages),
        "merge_node_count": node_count,
        "leaf_lane_stream_count": len(leaf_streams),
        "merge_output_stream_count": len(all_output_ids),
        "internal_merge_output_stream_count": len(all_output_ids) - LEAF_LANES,
        "root_output_stream_count": LEAF_LANES,
        "live_node_input_connections": total_live_connections,
        "configured_node_input_ports": node_count * input_count,
        "inactive_padded_input_ports": total_inactive,
        "total_declared_stream_ids": len(leaf_streams) + len(all_output_ids),
    }
    _require(manifest["structure"] == expected_structure, "structural totals mismatch")
    expected_raw = _raw_state_bits(checked, node_count)
    _require(manifest["raw_state_bits"] == expected_raw, "raw state-bit totals mismatch")

    report: dict[str, object] = {
        "status": "STATIC_TOPOLOGY_INVARIANTS_VERIFIED",
        "pixel_tile_bijection_count": PIXEL_COUNT,
        "leaf_count": LEAF_COUNT,
        "leaf_lane_path_count": len(expected_paths),
        "unique_leaf_lane_consumer_count": len(leaf_streams),
        "root_node_count": 1,
        "root_stream_count": LEAF_LANES,
        "fan_in_bound": input_count,
        "merge_node_count": node_count,
        "inactive_padding_count": total_inactive,
    }
    if "verification" in manifest:
        _require(manifest["verification"] == report, "stale verification summary")
    return report


def canonical_json(manifest: Mapping[str, object]) -> str:
    """Serialize a manifest in deterministic, human-readable JSON form."""

    return json.dumps(manifest, indent=2, sort_keys=True, separators=(",", ": ")) + "\n"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input-count",
        type=int,
        choices=_SELECTABLE_INPUT_COUNTS,
        default=8,
        help="fixed INPUT_COUNT for every merge node; 12 must be selected explicitly",
    )
    parser.add_argument(
        "--payload-width",
        type=int,
        default=22,
        help="opaque scale240_merge2 PAYLOAD_WIDTH used for raw state accounting",
    )
    parser.add_argument("--output", type=Path, help="write canonical JSON to this path")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    manifest = build_manifest(TopologyParameters(args.input_count, args.payload_width))
    encoded = canonical_json(manifest)
    if args.output is None:
        print(encoded, end="")
    else:
        args.output.write_text(encoded, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
