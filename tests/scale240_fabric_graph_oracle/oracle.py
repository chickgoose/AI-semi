#!/usr/bin/env python3
"""Validate a generator-neutral scale240 elaboration connectivity graph.

The graph describes primitive instance endpoints using elaborated net bit
tokens.  The oracle matches channels by exact ``(valid, payload, ready)`` bit
signatures and never infers structure from instance or generate-block names.
It proves static connectivity only; it is not simulation, synthesis, or PPA.
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Sequence


SCHEMA = "redred.cluster2_scale240.fabric_elaboration_graph/v1"
REPORT_SCHEMA = "redred.cluster2_scale240.fabric_graph_oracle_report/v1"
ALLOWED_FANINS = (8, 12)
LEAF_COUNT = 2_700
PIXEL_COUNT = 43_200
LANES = 2
_CONSTANT_BITS = frozenset(("0", "1", "x", "z"))


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _mapping(value: object, name: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        raise TypeError(f"{name} must be a mapping")
    return value


def _list(value: object, name: str) -> list[object]:
    if not isinstance(value, list):
        raise TypeError(f"{name} must be a list")
    return value


def _integer(value: object, name: str, *, minimum: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an integer")
    if value < minimum:
        raise ValueError(f"{name} must be >= {minimum}")
    return value


def _bit(value: object, name: str) -> int | str:
    if isinstance(value, bool):
        raise TypeError(f"{name} must be an integer net token or bit constant")
    if isinstance(value, int):
        if value < 0:
            raise ValueError(f"{name} net token must be nonnegative")
        return value
    if isinstance(value, str) and value in _CONSTANT_BITS:
        return value
    raise ValueError(f"{name} has invalid bit token {value!r}")


@dataclass(frozen=True, slots=True)
class Endpoint:
    instance_id: str
    endpoint_kind: str
    index: int


@dataclass(frozen=True, slots=True)
class Signature:
    valid: int | str
    payload: tuple[int | str, ...]
    ready: int | str


class _NetUsage:
    def __init__(self) -> None:
        self.drivers: dict[int, list[str]] = {}
        self.loads: dict[int, list[str]] = {}

    def add(self, bits: tuple[int | str, ...], role: str, description: str) -> None:
        table = self.drivers if role == "driver" else self.loads
        for token in bits:
            if isinstance(token, int):
                table.setdefault(token, []).append(description)


def _signal(
    value: object,
    *,
    direction: str,
    width: int,
    name: str,
    usage: _NetUsage,
    electrical_role: str,
) -> tuple[int | str, ...]:
    signal = _mapping(value, name)
    _require(signal.get("direction") == direction, f"{name} direction must be {direction}")
    raw_bits = _list(signal.get("bits"), f"{name}.bits")
    _require(len(raw_bits) == width, f"{name} width must be {width}")
    bits = tuple(_bit(token, f"{name}.bits[{index}]") for index, token in enumerate(raw_bits))
    usage.add(bits, electrical_role, name)
    return bits


def _stream_endpoint(
    value: object,
    *,
    endpoint: Endpoint,
    producer: bool,
    payload_width: int,
    usage: _NetUsage,
) -> Signature:
    row = _mapping(value, f"{endpoint.instance_id}.{endpoint.endpoint_kind}[{endpoint.index}]")
    index_name = "lane" if endpoint.endpoint_kind != "merge_input" else "port"
    _require(row.get(index_name) == endpoint.index, f"{endpoint} index mismatch")
    if producer:
        forward_direction = "output"
        ready_direction = "input"
        forward_role = "driver"
        ready_role = "load"
    else:
        forward_direction = "input"
        ready_direction = "output"
        forward_role = "load"
        ready_role = "driver"
    valid = _signal(
        row.get("valid"),
        direction=forward_direction,
        width=1,
        name=f"{endpoint}.valid",
        usage=usage,
        electrical_role=forward_role,
    )
    payload = _signal(
        row.get("payload"),
        direction=forward_direction,
        width=payload_width,
        name=f"{endpoint}.payload",
        usage=usage,
        electrical_role=forward_role,
    )
    ready = _signal(
        row.get("ready"),
        direction=ready_direction,
        width=1,
        name=f"{endpoint}.ready",
        usage=usage,
        electrical_role=ready_role,
    )
    return Signature(valid[0], payload, ready[0])


def _active_signature(signature: Signature, name: str) -> None:
    _require(isinstance(signature.valid, int), f"{name} active valid must be a net")
    _require(isinstance(signature.ready, int), f"{name} active ready must be a net")
    _require(
        all(bit not in ("x", "z") for bit in signature.payload),
        f"{name} active payload contains x/z",
    )


def _expected_plan_shape(plan: Mapping[str, object]) -> tuple[int, int, list[object]]:
    parameters = _mapping(plan.get("parameters"), "plan.parameters")
    fanin = _integer(parameters.get("merge_input_count"), "plan merge_input_count", minimum=1)
    payload_width = _integer(parameters.get("payload_width"), "plan payload_width", minimum=1)
    _require(fanin in ALLOWED_FANINS, "plan fan-in must be 8 or explicitly 12")
    geometry = _mapping(plan.get("geometry"), "plan.geometry")
    _require(geometry.get("pixels") == PIXEL_COUNT, "plan pixel count must be 43,200")
    _require(geometry.get("leaves") == LEAF_COUNT, "plan leaf count must be 2,700")
    _require(geometry.get("leaf_lane_streams") == LEAF_COUNT * LANES, "plan lane count must be 5,400")
    stages = _list(plan.get("stages"), "plan.stages")
    _require(stages, "plan must contain merge stages")
    return fanin, payload_width, stages


def validate_fabric_graph(
    graph: Mapping[str, object], expected_manifest: Mapping[str, object]
) -> dict[str, object]:
    """Validate an elaboration graph against a topology manifest.

    Instance IDs are opaque.  Logical merge identity is reconstructed by
    following exact bit signatures from the manifest's leaf stream ordering.
    """

    graph = _mapping(graph, "graph")
    plan = _mapping(expected_manifest, "expected_manifest")
    _require(graph.get("schema") == SCHEMA, "unexpected fabric graph schema")
    fanin, payload_width, plan_stages = _expected_plan_shape(plan)

    graph_parameters = _mapping(graph.get("parameters"), "graph.parameters")
    _require(graph_parameters.get("selected_input_bound") == fanin, "graph fan-in differs from plan")
    _require(graph_parameters.get("payload_width") == payload_width, "graph payload width differs from plan")
    _require(graph_parameters.get("lanes_per_producer") == LANES, "graph must use two producer lanes")
    _require(graph.get("geometry") == plan.get("geometry"), "graph geometry differs from plan")
    provenance = _mapping(graph.get("provenance"), "graph.provenance")
    provenance_kind = provenance.get("kind")
    actual_sv_elaboration = provenance.get("actual_sv_elaboration")
    _require(
        isinstance(provenance_kind, str) and provenance_kind,
        "graph provenance kind must be a nonempty string",
    )
    _require(
        isinstance(actual_sv_elaboration, bool),
        "graph provenance actual_sv_elaboration must be boolean",
    )

    usage = _NetUsage()
    instance_ids: set[str] = set()
    producers: dict[Signature, Endpoint] = {}
    producer_by_endpoint: dict[Endpoint, Signature] = {}
    leaf_endpoint_by_logical: dict[tuple[int, int], Endpoint] = {}
    leaf_by_id: dict[int, Mapping[str, object]] = {}
    merge_by_id: dict[str, Mapping[str, object]] = {}
    merge_inputs: dict[tuple[str, int], Signature | None] = {}
    inactive_ready_tokens: set[int] = set()

    def register_instance(raw_id: object, kind: str) -> str:
        _require(isinstance(raw_id, str) and raw_id, f"{kind} instance_id must be a string")
        instance_id = raw_id
        _require(instance_id not in instance_ids, f"duplicate instance_id {instance_id}")
        instance_ids.add(instance_id)
        return instance_id

    def register_producer(endpoint: Endpoint, signature: Signature) -> None:
        _active_signature(signature, str(endpoint))
        _require(signature not in producers, f"duplicate producer signature at {endpoint}")
        producers[signature] = endpoint
        producer_by_endpoint[endpoint] = signature

    leaves = _list(graph.get("leaves"), "graph.leaves")
    _require(len(leaves) == LEAF_COUNT, "graph must contain 2,700 leaves")
    plan_leaves = _list(plan.get("leaves"), "plan.leaves")
    _require(len(plan_leaves) == LEAF_COUNT, "plan leaf table length mismatch")
    plan_leaf_by_id = {
        _integer(_mapping(leaf, "plan leaf").get("leaf_id"), "plan leaf_id"): _mapping(leaf, "plan leaf")
        for leaf in plan_leaves
    }

    for leaf_object in leaves:
        leaf = _mapping(leaf_object, "leaf")
        instance_id = register_instance(leaf.get("instance_id"), "leaf")
        _require(leaf.get("kind") == "leaf", f"{instance_id} kind must be leaf")
        _require(
            leaf.get("module") == "scale240_hybrid_overflow_leaf_4x4",
            f"{instance_id} has unexpected leaf module",
        )
        leaf_id = _integer(leaf.get("leaf_id"), f"{instance_id}.leaf_id")
        _require(leaf_id not in leaf_by_id, f"duplicate leaf_id {leaf_id}")
        _require(leaf_id in plan_leaf_by_id, f"unknown leaf_id {leaf_id}")
        expected_leaf = plan_leaf_by_id[leaf_id]
        for field in ("tile_id", "tile_x", "tile_y", "pixel_ids"):
            _require(leaf.get(field) == expected_leaf.get(field), f"leaf {leaf_id} {field} mismatch")
        leaf_by_id[leaf_id] = leaf
        outputs = _list(leaf.get("output_lanes"), f"{instance_id}.output_lanes")
        _require(len(outputs) == LANES, f"{instance_id} must have two output lanes")
        for lane in range(LANES):
            endpoint = Endpoint(instance_id, "leaf_output", lane)
            signature = _stream_endpoint(
                outputs[lane], endpoint=endpoint, producer=True,
                payload_width=payload_width, usage=usage
            )
            register_producer(endpoint, signature)
            leaf_endpoint_by_logical[(leaf_id, lane)] = endpoint
    _require(set(leaf_by_id) == set(range(LEAF_COUNT)), "leaf IDs are not a complete 0..2699 set")

    merges = _list(graph.get("merges"), "graph.merges")
    expected_merge_count = sum(
        _integer(_mapping(stage, "plan stage").get("node_count"), "plan node_count")
        for stage in plan_stages
    )
    _require(len(merges) == expected_merge_count, "merge instance count differs from plan")
    for merge_object in merges:
        merge = _mapping(merge_object, "merge")
        instance_id = register_instance(merge.get("instance_id"), "merge")
        _require(merge.get("kind") == "merge", f"{instance_id} kind must be merge")
        _require(merge.get("module") == "scale240_merge2", f"{instance_id} module must be scale240_merge2")
        parameters = _mapping(merge.get("parameters"), f"{instance_id}.parameters")
        _require(parameters.get("INPUT_COUNT") == fanin, f"{instance_id} INPUT_COUNT mismatch")
        _require(parameters.get("PAYLOAD_WIDTH") == payload_width, f"{instance_id} PAYLOAD_WIDTH mismatch")
        merge_by_id[instance_id] = merge
        inputs = _list(merge.get("input_ports"), f"{instance_id}.input_ports")
        outputs = _list(merge.get("output_lanes"), f"{instance_id}.output_lanes")
        _require(len(inputs) == fanin, f"{instance_id} input port count mismatch")
        _require(len(outputs) == LANES, f"{instance_id} output lane count mismatch")
        for port in range(fanin):
            endpoint = Endpoint(instance_id, "merge_input", port)
            signature = _stream_endpoint(
                inputs[port], endpoint=endpoint, producer=False,
                payload_width=payload_width, usage=usage
            )
            if signature.valid == "0":
                _require(all(bit == "0" for bit in signature.payload), f"{endpoint} inactive payload must be zero")
                _require(isinstance(signature.ready, int), f"{endpoint} inactive ready must be an open net token")
                inactive_ready_tokens.add(signature.ready)
                merge_inputs[(instance_id, port)] = None
            else:
                _active_signature(signature, str(endpoint))
                merge_inputs[(instance_id, port)] = signature
        for lane in range(LANES):
            endpoint = Endpoint(instance_id, "merge_output", lane)
            signature = _stream_endpoint(
                outputs[lane], endpoint=endpoint, producer=True,
                payload_width=payload_width, usage=usage
            )
            register_producer(endpoint, signature)

    root_boundaries = _list(graph.get("root_boundaries"), "graph.root_boundaries")
    _require(len(root_boundaries) == 1, "graph must contain exactly one root boundary")
    root = _mapping(root_boundaries[0], "graph root boundary")
    root_id = register_instance(root.get("instance_id"), "root boundary")
    _require(root.get("kind") == "root_boundary", "root boundary kind mismatch")
    root_inputs = _list(root.get("input_lanes"), "root_boundary.input_lanes")
    _require(len(root_inputs) == LANES, "root boundary must have two lanes")

    consumer_by_producer: dict[Endpoint, Endpoint] = {}
    consumer_signature_count = 0

    def connect_consumer(endpoint: Endpoint, signature: Signature) -> None:
        nonlocal consumer_signature_count
        _active_signature(signature, str(endpoint))
        _require(signature in producers, f"{endpoint} has no matching producer signature")
        producer = producers[signature]
        _require(producer not in consumer_by_producer, f"{producer} is consumed more than once")
        consumer_by_producer[producer] = endpoint
        consumer_signature_count += 1

    for (instance_id, port), signature in merge_inputs.items():
        if signature is not None:
            connect_consumer(Endpoint(instance_id, "merge_input", port), signature)

    for lane in range(LANES):
        endpoint = Endpoint(root_id, "root_input", lane)
        signature = _stream_endpoint(
            root_inputs[lane], endpoint=endpoint, producer=False,
            payload_width=payload_width, usage=usage
        )
        connect_consumer(endpoint, signature)

    _require(
        len(consumer_by_producer) == len(producer_by_endpoint),
        "one or more producer lanes are unconsumed",
    )
    for token in sorted(set(usage.drivers) | set(usage.loads)):
        drivers = usage.drivers.get(token, [])
        loads = usage.loads.get(token, [])
        if token in inactive_ready_tokens:
            _require(len(drivers) == 1 and not loads, f"inactive ready net {token} is not open")
        else:
            _require(len(drivers) == 1, f"net {token} must have exactly one driver")
            _require(len(loads) == 1, f"net {token} must have exactly one load")

    expected_source: dict[str, Endpoint] = {}
    for plan_leaf_object in plan_leaves:
        plan_leaf = _mapping(plan_leaf_object, "plan leaf")
        leaf_id = _integer(plan_leaf.get("leaf_id"), "plan leaf_id")
        lane_stream_ids = _list(plan_leaf.get("lane_stream_ids"), "plan leaf lane_stream_ids")
        _require(len(lane_stream_ids) == LANES, "plan leaf must have two lane streams")
        for lane, stream_id in enumerate(lane_stream_ids):
            _require(isinstance(stream_id, str), "plan stream ID must be a string")
            expected_source[stream_id] = leaf_endpoint_by_logical[(leaf_id, lane)]

    plan_node_to_actual: dict[str, str] = {}
    actual_stage: dict[str, int] = {}
    stage_node_counts: list[int] = []
    stage_inactive_counts: list[int] = []
    stage_active_counts: list[int] = []
    used_actual_merges: set[str] = set()
    for stage_index, stage_object in enumerate(plan_stages):
        stage = _mapping(stage_object, f"plan stage {stage_index}")
        plan_nodes = _list(stage.get("nodes"), f"plan stage {stage_index}.nodes")
        stage_node_counts.append(len(plan_nodes))
        stage_inactive = 0
        stage_active = 0
        for plan_node_object in plan_nodes:
            plan_node = _mapping(plan_node_object, "plan node")
            plan_node_id = plan_node.get("node_id")
            _require(isinstance(plan_node_id, str), "plan node_id must be a string")
            plan_ports = _list(plan_node.get("input_ports"), f"{plan_node_id}.input_ports")
            _require(len(plan_ports) == fanin, f"{plan_node_id} plan fan-in mismatch")
            actual_id: str | None = None
            for port, plan_port_object in enumerate(plan_ports):
                plan_port = _mapping(plan_port_object, "plan input port")
                stream_id = plan_port.get("stream_id")
                if stream_id is None:
                    stage_inactive += 1
                    continue
                _require(isinstance(stream_id, str) and stream_id in expected_source, "unknown plan input stream")
                producer = expected_source[stream_id]
                consumer = consumer_by_producer[producer]
                _require(consumer.endpoint_kind == "merge_input", "plan stream terminates before root stage")
                if actual_id is None:
                    actual_id = consumer.instance_id
                _require(consumer.instance_id == actual_id, f"{plan_node_id} inputs split across actual merges")
                _require(consumer.index == port, f"{plan_node_id} port {port} wiring mismatch")
                stage_active += 1
            _require(actual_id is not None, f"{plan_node_id} has no active input")
            _require(actual_id not in used_actual_merges, f"actual merge {actual_id} maps to multiple plan nodes")
            used_actual_merges.add(actual_id)
            plan_node_to_actual[plan_node_id] = actual_id
            actual_stage[actual_id] = stage_index
            for port, plan_port_object in enumerate(plan_ports):
                plan_port = _mapping(plan_port_object, "plan input port")
                expected_inactive = plan_port.get("stream_id") is None
                _require(
                    (merge_inputs[(actual_id, port)] is None) == expected_inactive,
                    f"{plan_node_id} padding mismatch at port {port}",
                )
            outputs = _list(plan_node.get("output_stream_ids"), f"{plan_node_id}.outputs")
            _require(len(outputs) == LANES, "plan merge must have two outputs")
            for lane, stream_id in enumerate(outputs):
                _require(isinstance(stream_id, str), "plan output stream ID must be a string")
                expected_source[stream_id] = Endpoint(actual_id, "merge_output", lane)
        stage_inactive_counts.append(stage_inactive)
        stage_active_counts.append(stage_active)
        _require(stage.get("node_count") == len(plan_nodes), f"plan stage {stage_index} node count mismatch")
        _require(stage.get("inactive_input_count") == stage_inactive, f"plan stage {stage_index} padding mismatch")
        _require(stage.get("input_stream_count") == stage_active, f"plan stage {stage_index} active count mismatch")
    _require(used_actual_merges == set(merge_by_id), "unmapped actual merge instance")

    plan_roots = _mapping(plan.get("roots"), "plan.roots")
    root_streams = _list(plan_roots.get("stream_ids"), "plan root streams")
    _require(len(root_streams) == LANES, "plan must expose two root streams")
    for lane, stream_id in enumerate(root_streams):
        _require(isinstance(stream_id, str) and stream_id in expected_source, "unknown plan root stream")
        producer = expected_source[stream_id]
        consumer = consumer_by_producer[producer]
        _require(
            consumer == Endpoint(root_id, "root_input", lane),
            f"root lane {lane} does not match the plan",
        )
    plan_root_node = plan_roots.get("root_node_id")
    _require(isinstance(plan_root_node, str), "plan root node ID must be a string")
    actual_root_merge = plan_node_to_actual[plan_root_node]

    parent_by_instance: dict[str, str] = {}
    for leaf in leaf_by_id.values():
        producer_id = leaf["instance_id"]
        lane_consumers = [
            consumer_by_producer[Endpoint(producer_id, "leaf_output", lane)]
            for lane in range(LANES)
        ]
        _require(
            all(item.endpoint_kind == "merge_input" for item in lane_consumers),
            f"leaf {producer_id} does not feed a merge",
        )
        _require(lane_consumers[0].instance_id == lane_consumers[1].instance_id, f"leaf {producer_id} lanes split across parents")
        _require(lane_consumers[0].index != lane_consumers[1].index, f"leaf {producer_id} lanes share one parent port")
        parent_by_instance[producer_id] = lane_consumers[0].instance_id

    for merge_id in merge_by_id:
        lane_consumers = [
            consumer_by_producer[Endpoint(merge_id, "merge_output", lane)]
            for lane in range(LANES)
        ]
        if merge_id == actual_root_merge:
            _require(
                lane_consumers == [
                    Endpoint(root_id, "root_input", 0),
                    Endpoint(root_id, "root_input", 1),
                ],
                "root merge is not the unique two-lane root source",
            )
        else:
            _require(
                all(item.endpoint_kind == "merge_input" for item in lane_consumers),
                f"non-root merge {merge_id} escapes internally",
            )
            _require(lane_consumers[0].instance_id == lane_consumers[1].instance_id, f"merge {merge_id} lanes split across parents")
            _require(lane_consumers[0].index != lane_consumers[1].index, f"merge {merge_id} lanes share one parent port")
            parent_by_instance[merge_id] = lane_consumers[0].instance_id

    for merge_id, stage_index in actual_stage.items():
        for port in range(fanin):
            signature = merge_inputs[(merge_id, port)]
            if signature is None:
                continue
            producer = producers[signature]
            if producer.endpoint_kind == "leaf_output":
                _require(stage_index == 0, f"leaf channel skips to merge stage {stage_index}")
            else:
                source_stage = actual_stage[producer.instance_id]
                _require(stage_index == source_stage + 1, "merge channel skips or reverses a stage")

    path_length = len(plan_stages)
    for leaf_id in range(LEAF_COUNT):
        leaf_instance = leaf_by_id[leaf_id]["instance_id"]
        visited: set[str] = set()
        current = leaf_instance
        hops = 0
        while current != actual_root_merge:
            _require(current not in visited, f"cycle in ancestry from leaf {leaf_id}")
            visited.add(current)
            _require(current in parent_by_instance, f"broken ancestry from leaf {leaf_id}")
            current = parent_by_instance[current]
            hops += 1
        _require(hops == path_length, f"leaf {leaf_id} ancestry length mismatch")

    stage_ready_directions: list[dict[str, object]] = []
    for stage_index, channel_count in enumerate(stage_active_counts):
        upstream = "leaf" if stage_index == 0 else f"merge_stage_{stage_index - 1}"
        downstream = f"merge_stage_{stage_index}"
        stage_ready_directions.append(
            {
                "forward": f"{upstream}->{downstream}",
                "ready": f"{downstream}->{upstream}",
                "channel_count": channel_count,
            }
        )
    stage_ready_directions.append(
        {
            "forward": f"merge_stage_{len(plan_stages) - 1}->root_boundary",
            "ready": f"root_boundary->merge_stage_{len(plan_stages) - 1}",
            "channel_count": LANES,
        }
    )

    return {
        "schema": REPORT_SCHEMA,
        "status": "STATIC_ELABORATION_GRAPH_INVARIANTS_VERIFIED",
        "claim_scope": "CONNECTIVITY_ONLY_NOT_SIMULATION_SYNTHESIS_OR_PPA",
        "input_provenance_kind": provenance_kind,
        "actual_sv_elaboration": actual_sv_elaboration,
        "fanin": fanin,
        "payload_width": payload_width,
        "leaf_count": len(leaves),
        "pixel_count": PIXEL_COUNT,
        "leaf_lane_count": LEAF_COUNT * LANES,
        "merge_stage_count": len(plan_stages),
        "stage_node_counts": stage_node_counts,
        "stage_active_channel_counts": stage_active_counts,
        "stage_inactive_port_counts": stage_inactive_counts,
        "merge_node_count": len(merges),
        "node_input_channel_count": sum(stage_active_counts),
        "active_channel_count": consumer_signature_count,
        "inactive_port_count": len(inactive_ready_tokens),
        "same_parent_pair_count": len(leaves) + len(merges) - 1,
        "root_merge_count": 1,
        "root_export_count": LANES,
        "verified_leaf_lane_path_count": LEAF_COUNT * LANES,
        "stage_ready_directions": stage_ready_directions,
    }


def canonical_report_json(report: Mapping[str, object]) -> str:
    return json.dumps(report, indent=2, sort_keys=True, separators=(",", ": ")) + "\n"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--graph", type=Path, required=True)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    graph = json.loads(args.graph.read_text(encoding="utf-8"))
    plan = json.loads(args.plan.read_text(encoding="utf-8"))
    encoded = canonical_report_json(validate_fabric_graph(graph, plan))
    if args.output is None:
        print(encoded, end="")
    else:
        args.output.write_text(encoded, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
