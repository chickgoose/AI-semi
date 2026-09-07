"""Plan-derived elaboration-graph fixture used to test the independent oracle.

This adapter is explicitly not evidence of SV elaboration.  It creates the
same normalized bit-token shape that a Yosys or simulator elaboration adapter
must emit, allowing exhaustive positive and mutation tests before the
independent full-fabric generator is available.
"""

from __future__ import annotations

from typing import Mapping

from .oracle import SCHEMA


def graph_from_manifest(manifest: Mapping[str, object]) -> dict[str, object]:
    parameters = manifest["parameters"]
    payload_width = parameters["payload_width"]
    fanin = parameters["merge_input_count"]
    next_bit = 100
    signatures: dict[str, tuple[int, list[int], int]] = {}

    def allocate(stream_id: str) -> None:
        nonlocal next_bit
        valid = next_bit
        next_bit += 1
        payload = list(range(next_bit, next_bit + payload_width))
        next_bit += payload_width
        ready = next_bit
        next_bit += 1
        signatures[stream_id] = (valid, payload, ready)

    for leaf in manifest["leaves"]:
        for stream_id in leaf["lane_stream_ids"]:
            allocate(stream_id)
    for stage in manifest["stages"]:
        for node in stage["nodes"]:
            for stream_id in node["output_stream_ids"]:
                allocate(stream_id)

    def endpoint(index_name: str, index: int, stream_id: str, producer: bool) -> dict[str, object]:
        valid, payload, ready = signatures[stream_id]
        return {
            index_name: index,
            "valid": {"direction": "output" if producer else "input", "bits": [valid]},
            "payload": {"direction": "output" if producer else "input", "bits": payload},
            "ready": {"direction": "input" if producer else "output", "bits": [ready]},
        }

    leaves: list[dict[str, object]] = []
    for leaf in manifest["leaves"]:
        leaves.append(
            {
                "instance_id": f"elab/leaf_cell/{leaf['leaf_id']:04d}",
                "kind": "leaf",
                "module": "scale240_hybrid_overflow_leaf_4x4",
                "leaf_id": leaf["leaf_id"],
                "tile_id": leaf["tile_id"],
                "tile_x": leaf["tile_x"],
                "tile_y": leaf["tile_y"],
                "pixel_ids": list(leaf["pixel_ids"]),
                "output_lanes": [
                    endpoint("lane", lane, stream_id, True)
                    for lane, stream_id in enumerate(leaf["lane_stream_ids"])
                ],
            }
        )

    node_instance: dict[str, str] = {}
    ordinal = 0
    for stage in manifest["stages"]:
        for node in stage["nodes"]:
            node_instance[node["node_id"]] = f"elab/opaque_cell/{ordinal:04d}"
            ordinal += 1

    merges: list[dict[str, object]] = []
    for stage in manifest["stages"]:
        for node in stage["nodes"]:
            inputs: list[dict[str, object]] = []
            for port in node["input_ports"]:
                if port["active"]:
                    inputs.append(endpoint("port", port["port"], port["stream_id"], False))
                else:
                    inactive_ready = next_bit
                    next_bit += 1
                    inputs.append(
                        {
                            "port": port["port"],
                            "valid": {"direction": "input", "bits": ["0"]},
                            "payload": {"direction": "input", "bits": ["0"] * payload_width},
                            "ready": {"direction": "output", "bits": [inactive_ready]},
                        }
                    )
            merges.append(
                {
                    "instance_id": node_instance[node["node_id"]],
                    "kind": "merge",
                    "module": "scale240_merge2",
                    "parameters": {
                        "INPUT_COUNT": fanin,
                        "PAYLOAD_WIDTH": payload_width,
                    },
                    "input_ports": inputs,
                    "output_lanes": [
                        endpoint("lane", lane, stream_id, True)
                        for lane, stream_id in enumerate(node["output_stream_ids"])
                    ],
                }
            )

    root_streams = manifest["roots"]["stream_ids"]
    return {
        "schema": SCHEMA,
        "provenance": {
            "kind": "PLAN_DERIVED_TEST_FIXTURE",
            "actual_sv_elaboration": False,
            "normalization_contract": "ELABORATED_NET_BIT_TOKENS",
        },
        "parameters": {
            "selected_input_bound": fanin,
            "payload_width": payload_width,
            "lanes_per_producer": 2,
        },
        "geometry": dict(manifest["geometry"]),
        "leaves": leaves,
        "merges": merges,
        "root_boundaries": [
            {
                "instance_id": "elab/top/root_boundary",
                "kind": "root_boundary",
                "input_lanes": [
                    endpoint("lane", lane, stream_id, False)
                    for lane, stream_id in enumerate(root_streams)
                ],
            }
        ],
    }
