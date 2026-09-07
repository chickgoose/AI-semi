#!/usr/bin/env python3
"""Cycle-accurate Python model of the bounded scale240 merge hierarchy.

This model consumes only the public leaf row-packet contract and the public
topology manifest.  It does not call either leaf buffer model's transition
functions and is not an RTL simulation or equivalence result.
"""

from __future__ import annotations

from collections import Counter, defaultdict, deque
from dataclasses import dataclass, field
from typing import Callable, Deque, Iterable, Mapping, Sequence

from benchmarks.redred_cluster2_scale240.reference import (
    RowBitmapRecord,
    expand_row_bitmap,
)
from benchmarks.redred_cluster2_scale240.topology import (
    TopologyParameters,
    build_manifest,
)


RESULT_SCHEMA = "ai-semi.scale240.hierarchy-cycle-model/v1"
RESULT_STATUS = "PYTHON_REFERENCE_MODEL_PASS"
RTL_STATUS = "NOT_EVALUATED"
PHYSICAL_STATUS = "NOT_EVALUATED"
SUPPORTED_FAN_INS = (8, 12)
DEFAULT_FAN_IN = 8
OUTPUT_LANES = 2
FIFO_DEPTH = 2


class HierarchyModelError(ValueError):
    """Raised when a topology, packet, or cycle invariant is violated."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise HierarchyModelError(message)


def _strict_int(value: int, name: str, minimum: int, maximum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an integer")
    if not minimum <= value <= maximum:
        raise ValueError(f"{name} must be in [{minimum}, {maximum}]")
    return value


def _percentile(values: Sequence[int], numerator: int, denominator: int) -> int:
    if not values:
        return 0
    ordered = sorted(values)
    index = ((len(ordered) * numerator + denominator - 1) // denominator) - 1
    return ordered[max(0, index)]


@dataclass(frozen=True, slots=True)
class LeafRowPacket:
    """Public leaf egress payload, including four independent column tags."""

    tile_id: int
    local_row: int
    column_mask: int
    polarity_mask: int
    column_tags: tuple[int, int, int, int]

    def __post_init__(self) -> None:
        _strict_int(self.tile_id, "tile_id", 0, 2699)
        _strict_int(self.local_row, "local_row", 0, 3)
        _strict_int(self.column_mask, "column_mask", 1, 15)
        _strict_int(self.polarity_mask, "polarity_mask", 0, 15)
        if self.polarity_mask & ~self.column_mask:
            raise ValueError("polarity_mask must be zero outside column_mask")
        if not isinstance(self.column_tags, tuple) or len(self.column_tags) != 4:
            raise TypeError("column_tags must be a four-element tuple")
        for column, tag in enumerate(self.column_tags):
            _strict_int(tag, f"column_tags[{column}]", 0, (1 << 32) - 1)
            if not (self.column_mask & (1 << column)) and tag != 0:
                raise ValueError("unselected column tags must be zero")

        # Reuse only the public bitmap/event contract for coordinate and mask
        # validation.  The hierarchy itself keeps the payload opaque.
        record = RowBitmapRecord(
            tile_x=self.tile_id % 60,
            tile_y=self.tile_id // 60,
            local_row=self.local_row,
            column_mask=self.column_mask,
            polarity_mask=self.polarity_mask,
        )
        if len(expand_row_bitmap(record)) != self.event_count:
            raise ValueError("row packet does not expand to its selected events")

    @property
    def event_count(self) -> int:
        return self.column_mask.bit_count()


@dataclass(frozen=True, slots=True)
class PacketEnvelope:
    """Verification identity around one opaque public row packet.

    packet_id, source_sequence, offered_cycle, source_stream_id, and event_ids
    are reference-model metadata and are not additions to the wire payload.
    """

    packet_id: int
    source_sequence: int
    offered_cycle: int
    source_stream_id: str
    payload: LeafRowPacket
    event_ids: tuple[int | None, int | None, int | None, int | None]

    def __post_init__(self) -> None:
        _strict_int(self.packet_id, "packet_id", 0, (1 << 63) - 1)
        _strict_int(self.source_sequence, "source_sequence", 0, (1 << 31) - 1)
        _strict_int(self.offered_cycle, "offered_cycle", 0, (1 << 31) - 1)
        if not isinstance(self.source_stream_id, str) or not self.source_stream_id:
            raise TypeError("source_stream_id must be a nonempty string")
        if not isinstance(self.payload, LeafRowPacket):
            raise TypeError("payload must be LeafRowPacket")
        if not isinstance(self.event_ids, tuple) or len(self.event_ids) != 4:
            raise TypeError("event_ids must be a four-element tuple")
        for column, event_id in enumerate(self.event_ids):
            selected = bool(self.payload.column_mask & (1 << column))
            if selected:
                _strict_int(event_id, f"event_ids[{column}]", 0, (1 << 63) - 1)
            elif event_id is not None:
                raise ValueError("unselected columns cannot carry event identity")


@dataclass(frozen=True, slots=True)
class NodeSpec:
    node_id: str
    stage_index: int
    input_stream_ids: tuple[str | None, ...]
    output_stream_ids: tuple[str, str]

    def __post_init__(self) -> None:
        _require(bool(self.input_stream_ids), "node needs at least one input port")
        _require(len(set(self.output_stream_ids)) == 2, "node outputs must be unique")


@dataclass(frozen=True, slots=True)
class HierarchyTopology:
    name: str
    fan_in: int
    stages: tuple[tuple[NodeSpec, ...], ...]
    leaf_stream_ids: tuple[str, ...]
    stream_tile_ids: Mapping[str, int]
    root_stream_ids: tuple[str, str]

    def __post_init__(self) -> None:
        _require(self.fan_in in SUPPORTED_FAN_INS, "fan-in must be 8 or 12")
        _require(bool(self.stages), "topology needs at least one stage")
        _require(len(self.leaf_stream_ids) == len(set(self.leaf_stream_ids)),
                 "leaf streams must be unique")
        _require(set(self.stream_tile_ids) == set(self.leaf_stream_ids),
                 "every leaf stream needs one tile ID")

        expected_inputs = set(self.leaf_stream_ids)
        all_nodes: set[str] = set()
        for stage_index, stage in enumerate(self.stages):
            consumed: list[str] = []
            produced: list[str] = []
            for node in stage:
                _require(node.stage_index == stage_index, "node stage mismatch")
                _require(len(node.input_stream_ids) == self.fan_in,
                         "node port count does not match topology fan-in")
                _require(node.node_id not in all_nodes, "duplicate node ID")
                all_nodes.add(node.node_id)
                live = [stream for stream in node.input_stream_ids if stream is not None]
                consumed.extend(live)
                produced.extend(node.output_stream_ids)
            _require(len(consumed) == len(set(consumed)),
                     "stage consumes a stream more than once")
            _require(set(consumed) == expected_inputs,
                     "stage inputs do not match preceding streams")
            _require(len(produced) == len(set(produced)),
                     "stage produces duplicate stream IDs")
            expected_inputs = set(produced)
        _require(expected_inputs == set(self.root_stream_ids),
                 "final stage must produce exactly two root streams")

    @property
    def node_count(self) -> int:
        return sum(len(stage) for stage in self.stages)

    @property
    def stage_count(self) -> int:
        return len(self.stages)

    @classmethod
    def wrapper_8x8(cls, fan_in: int = DEFAULT_FAN_IN) -> "HierarchyTopology":
        _require(fan_in in SUPPORTED_FAN_INS, "fan-in must be 8 or 12")
        # A spatial 8x8 window is leaves (0,0), (1,0), (0,1), and (1,1)
        # in the public 60-column tile numbering.
        tile_ids = (0, 1, 60, 61)
        streams = tuple(
            f"leaf_t{tile_id:04d}_l{lane}"
            for tile_id in tile_ids
            for lane in range(2)
        )
        outputs = ("m_s00_n0000_o0", "m_s00_n0000_o1")
        ports = streams + (None,) * (fan_in - len(streams))
        node = NodeSpec("m_s00_n0000", 0, ports, outputs)
        mapping = {
            f"leaf_t{tile_id:04d}_l{lane}": tile_id
            for tile_id in tile_ids
            for lane in range(2)
        }
        return cls("8x8", fan_in, ((node,),), streams, mapping, outputs)

    @classmethod
    def scale240(cls, fan_in: int = DEFAULT_FAN_IN) -> "HierarchyTopology":
        _require(fan_in in SUPPORTED_FAN_INS, "fan-in must be 8 or 12")
        manifest = build_manifest(
            TopologyParameters(merge_input_count=fan_in, payload_width=22)
        )
        stages: list[tuple[NodeSpec, ...]] = []
        for stage in manifest["stages"]:
            nodes = []
            for node in stage["nodes"]:
                nodes.append(
                    NodeSpec(
                        node_id=node["node_id"],
                        stage_index=node["stage_index"],
                        input_stream_ids=tuple(
                            port["stream_id"] for port in node["input_ports"]
                        ),
                        output_stream_ids=tuple(node["output_stream_ids"]),
                    )
                )
            stages.append(tuple(nodes))
        leaf_stream_ids = tuple(
            stream_id
            for leaf in manifest["leaves"]
            for stream_id in leaf["lane_stream_ids"]
        )
        stream_tile_ids = {
            stream_id: leaf["tile_id"]
            for leaf in manifest["leaves"]
            for stream_id in leaf["lane_stream_ids"]
        }
        return cls(
            "240x180",
            fan_in,
            tuple(stages),
            leaf_stream_ids,
            stream_tile_ids,
            tuple(manifest["roots"]["stream_ids"]),
        )


@dataclass(frozen=True, slots=True)
class NodeDecision:
    input_ready: tuple[bool, ...]
    pushes: tuple[PacketEnvelope | None, PacketEnvelope | None]
    next_rr: int
    selected_ports: tuple[int, ...]


@dataclass(slots=True)
class MergeNode:
    spec: NodeSpec
    rr_pointer: int = 0
    fifos: tuple[Deque[PacketEnvelope], Deque[PacketEnvelope]] = field(
        default_factory=lambda: (deque(), deque())
    )
    accepted_packets: int = 0
    retired_packets: int = 0
    occupancy_high_water: int = 0

    def output_heads(self) -> tuple[PacketEnvelope | None, PacketEnvelope | None]:
        return tuple(queue[0] if queue else None for queue in self.fifos)

    def decide(self, inputs: Sequence[PacketEnvelope | None]) -> NodeDecision:
        input_count = len(self.spec.input_stream_ids)
        _require(len(inputs) == input_count, "node decision input width mismatch")
        selected: set[int] = set()
        selected_order: list[int] = []
        ready = [False] * input_count
        pushes: list[PacketEnvelope | None] = [None, None]
        scan_start = self.rr_pointer
        next_rr = self.rr_pointer

        for lane in range(OUTPUT_LANES):
            # Deliberately ignore same-cycle output pop credit.  This is the
            # registered-occupancy boundary in scale240_merge2.
            if len(self.fifos[lane]) >= FIFO_DEPTH:
                continue
            for offset in range(input_count):
                candidate = (scan_start + offset) % input_count
                if inputs[candidate] is not None and candidate not in selected:
                    selected.add(candidate)
                    selected_order.append(candidate)
                    ready[candidate] = True
                    pushes[lane] = inputs[candidate]
                    scan_start = (candidate + 1) % input_count
                    next_rr = scan_start
                    break
        return NodeDecision(
            tuple(ready), tuple(pushes), next_rr, tuple(selected_order)
        )

    def commit(
        self,
        decision: NodeDecision,
        output_ready: tuple[bool, bool],
    ) -> tuple[PacketEnvelope | None, PacketEnvelope | None]:
        old_heads = self.output_heads()
        for lane in range(OUTPUT_LANES):
            if old_heads[lane] is not None and output_ready[lane]:
                popped = self.fifos[lane].popleft()
                _require(popped == old_heads[lane], "output FIFO head changed on pop")
                self.retired_packets += 1
            pushed = decision.pushes[lane]
            if pushed is not None:
                _require(len(self.fifos[lane]) < FIFO_DEPTH,
                         "registered-credit decision overflowed output FIFO")
                self.fifos[lane].append(pushed)
                self.accepted_packets += 1
        self.rr_pointer = decision.next_rr
        occupancy = sum(len(queue) for queue in self.fifos)
        self.occupancy_high_water = max(self.occupancy_high_water, occupancy)
        return tuple(
            old_heads[lane]
            if old_heads[lane] is not None and output_ready[lane]
            else None
            for lane in range(OUTPUT_LANES)
        )


@dataclass(frozen=True, slots=True)
class CycleTrace:
    cycle: int
    root_ready: tuple[bool, bool]
    root_outputs: tuple[PacketEnvelope | None, PacketEnvelope | None]
    root_deliveries: tuple[PacketEnvelope, ...]
    leaf_ready_streams: tuple[str, ...]
    leaf_blocked_streams: tuple[str, ...]
    node_selected_ports: Mapping[str, tuple[int, ...]]


class HierarchyCycleModel:
    """Atomic-edge model of every node in one bounded merge topology."""

    def __init__(self, topology: HierarchyTopology) -> None:
        if not isinstance(topology, HierarchyTopology):
            raise TypeError("topology must be HierarchyTopology")
        self.topology = topology
        self.nodes = {
            spec.node_id: MergeNode(spec)
            for stage in topology.stages
            for spec in stage
        }
        self.leaf_pending: dict[str, Deque[PacketEnvelope]] = {
            stream: deque() for stream in topology.leaf_stream_ids
        }
        self.cycle = 0
        self.generated: dict[int, PacketEnvelope] = {}
        self.generated_event_ids: set[int] = set()
        self.leaf_admit_cycle: dict[int, int] = {}
        self.root_delivery_cycle: dict[int, int] = {}
        self.delivered: dict[int, PacketEnvelope] = {}
        self._stalled_heads: dict[str, PacketEnvelope] = {}
        self._source_next_offer_sequence: dict[str, int] = defaultdict(int)
        self._stream_expected: dict[str, Deque[PacketEnvelope]] = {
            stream: deque() for stream in topology.leaf_stream_ids
        }
        for stage in topology.stages:
            for spec in stage:
                for stream in spec.output_stream_ids:
                    self._stream_expected[stream] = deque()
        self.stream_order_checks = 0
        self.inactive_padding_checks = 0
        self.stall_stability_checks = 0
        self.leaf_valid_cycles = 0
        self.leaf_blocked_cycles = 0
        self.leaf_stalled_streams: set[str] = set()
        self.max_leaf_pending = 0
        self.root_lane_deliveries = [0, 0]
        self.root_stalled_lane_cycles = [0, 0]
        self.stage_occupancy_high_water = [0] * topology.stage_count
        self.stage_node_occupancy_high_water = [0] * topology.stage_count

    def offer(self, packet: PacketEnvelope) -> None:
        if not isinstance(packet, PacketEnvelope):
            raise TypeError("packet must be PacketEnvelope")
        _require(packet.offered_cycle == self.cycle,
                 "packet must be offered in its declared cycle")
        _require(packet.source_stream_id in self.leaf_pending,
                 "packet source is not a topology leaf stream")
        _require(packet.payload.tile_id ==
                 self.topology.stream_tile_ids[packet.source_stream_id],
                 "packet tile does not match its leaf stream")
        _require(packet.packet_id not in self.generated, "duplicate packet identity")
        _require(
            packet.source_sequence
            == self._source_next_offer_sequence[packet.source_stream_id],
            "source_sequence must follow leaf offer order",
        )
        self._source_next_offer_sequence[packet.source_stream_id] += 1
        for event_id in packet.event_ids:
            if event_id is not None:
                _require(event_id not in self.generated_event_ids,
                         "duplicate event identity")
                self.generated_event_ids.add(event_id)
        self.generated[packet.packet_id] = packet
        self.leaf_pending[packet.source_stream_id].append(packet)
        self._stream_expected[packet.source_stream_id].append(packet)

    def _record_stream_transfer(
        self, stream: str, packet: PacketEnvelope
    ) -> None:
        expected = self._stream_expected[stream]
        _require(bool(expected), f"stream transferred without an enqueue: {stream}")
        _require(expected.popleft() == packet,
                 f"per-stream FIFO order changed: {stream}")
        self.stream_order_checks += 1

    def _all_stream_heads(self) -> dict[str, PacketEnvelope | None]:
        heads: dict[str, PacketEnvelope | None] = {
            stream: queue[0] if queue else None
            for stream, queue in self.leaf_pending.items()
        }
        for stage in self.topology.stages:
            for spec in stage:
                node_heads = self.nodes[spec.node_id].output_heads()
                for lane, stream in enumerate(spec.output_stream_ids):
                    heads[stream] = node_heads[lane]
        return heads

    def _check_ownership(self) -> None:
        owned: list[PacketEnvelope] = []
        for queue in self.leaf_pending.values():
            owned.extend(queue)
        for node in self.nodes.values():
            for queue in node.fifos:
                owned.extend(queue)
        owned.extend(self.delivered.values())
        identities = [packet.packet_id for packet in owned]
        _require(len(identities) == len(set(identities)),
                 "packet has duplicated ownership")
        _require(set(identities) == set(self.generated),
                 "generated packet was dropped or fabricated")
        resident_events = sum(packet.payload.event_count for packet in owned)
        _require(resident_events == len(self.generated_event_ids),
                 "event conservation mismatch")
        for stream, queue in self.leaf_pending.items():
            _require(
                tuple(queue) == tuple(self._stream_expected[stream]),
                f"leaf stream order oracle mismatch: {stream}",
            )
        for stage in self.topology.stages:
            for spec in stage:
                node = self.nodes[spec.node_id]
                for lane, stream in enumerate(spec.output_stream_ids):
                    _require(
                        tuple(node.fifos[lane])
                        == tuple(self._stream_expected[stream]),
                        f"merge output stream order oracle mismatch: {stream}",
                    )

    def step(self, root_ready: tuple[bool, bool]) -> CycleTrace:
        if (not isinstance(root_ready, tuple) or len(root_ready) != 2 or
                any(not isinstance(value, bool) for value in root_ready)):
            raise TypeError("root_ready must be a pair of booleans")

        heads = self._all_stream_heads()
        for stream, expected in self._stalled_heads.items():
            _require(heads.get(stream) == expected,
                     f"stalled stream payload changed: {stream}")
            self.stall_stability_checks += 1

        decisions: dict[str, NodeDecision] = {}
        ready_by_stream: dict[str, bool] = {}
        selected_by_node: dict[str, tuple[int, ...]] = {}
        for stage in self.topology.stages:
            for spec in stage:
                inputs = tuple(
                    heads[stream] if stream is not None else None
                    for stream in spec.input_stream_ids
                )
                decision = self.nodes[spec.node_id].decide(inputs)
                decisions[spec.node_id] = decision
                selected_by_node[spec.node_id] = decision.selected_ports
                for port, stream in enumerate(spec.input_stream_ids):
                    if stream is not None:
                        ready_by_stream[stream] = decision.input_ready[port]
                    else:
                        _require(not decision.input_ready[port],
                                 "inactive padding port asserted ready")
                        self.inactive_padding_checks += 1
        for lane, stream in enumerate(self.topology.root_stream_ids):
            ready_by_stream[stream] = root_ready[lane]

        root_outputs = tuple(heads[stream] for stream in self.topology.root_stream_ids)
        deliveries: list[PacketEnvelope] = []
        for lane, packet in enumerate(root_outputs):
            if packet is not None and root_ready[lane]:
                _require(packet.packet_id in self.leaf_admit_cycle,
                         "root delivered a packet never admitted from a leaf")
                _require(packet.packet_id not in self.delivered,
                         "root delivered a packet twice")
                deliveries.append(packet)
                self.delivered[packet.packet_id] = packet
                self.root_delivery_cycle[packet.packet_id] = self.cycle
                self.root_lane_deliveries[lane] += 1
            elif packet is not None:
                self.root_stalled_lane_cycles[lane] += 1

        new_stalled: dict[str, PacketEnvelope] = {}
        for stream, packet in heads.items():
            if packet is not None and not ready_by_stream[stream]:
                new_stalled[stream] = packet

        leaf_ready: list[str] = []
        leaf_blocked: list[str] = []
        for stream, queue in self.leaf_pending.items():
            if not queue:
                continue
            self.leaf_valid_cycles += 1
            if ready_by_stream[stream]:
                packet = queue.popleft()
                self._record_stream_transfer(stream, packet)
                _require(packet.packet_id not in self.leaf_admit_cycle,
                         "leaf packet admitted twice")
                self.leaf_admit_cycle[packet.packet_id] = self.cycle
                leaf_ready.append(stream)
            else:
                self.leaf_blocked_cycles += 1
                self.leaf_stalled_streams.add(stream)
                leaf_blocked.append(stream)

        for stage in self.topology.stages:
            for spec in stage:
                output_ready = tuple(
                    ready_by_stream[stream] for stream in spec.output_stream_ids
                )
                node = self.nodes[spec.node_id]
                old_heads = node.output_heads()
                for lane, stream in enumerate(spec.output_stream_ids):
                    if old_heads[lane] is not None and output_ready[lane]:
                        self._record_stream_transfer(stream, old_heads[lane])
                node.commit(
                    decisions[spec.node_id], output_ready
                )
                for lane, stream in enumerate(spec.output_stream_ids):
                    pushed = decisions[spec.node_id].pushes[lane]
                    if pushed is not None:
                        self._stream_expected[stream].append(pushed)

        for stage_index, stage in enumerate(self.topology.stages):
            occupancies = [
                sum(len(queue) for queue in self.nodes[spec.node_id].fifos)
                for spec in stage
            ]
            self.stage_occupancy_high_water[stage_index] = max(
                self.stage_occupancy_high_water[stage_index], sum(occupancies)
            )
            self.stage_node_occupancy_high_water[stage_index] = max(
                self.stage_node_occupancy_high_water[stage_index],
                max(occupancies, default=0),
            )

        self._stalled_heads = new_stalled
        self.max_leaf_pending = max(
            self.max_leaf_pending,
            sum(len(queue) for queue in self.leaf_pending.values()),
        )
        trace = CycleTrace(
            cycle=self.cycle,
            root_ready=root_ready,
            root_outputs=root_outputs,
            root_deliveries=tuple(deliveries),
            leaf_ready_streams=tuple(leaf_ready),
            leaf_blocked_streams=tuple(leaf_blocked),
            node_selected_ports=selected_by_node,
        )
        self._check_ownership()
        self.cycle += 1
        return trace

    def idle(self) -> bool:
        return (
            all(not queue for queue in self.leaf_pending.values())
            and all(not queue for node in self.nodes.values() for queue in node.fifos)
        )

    def result(self, stimulus_cycles: int, drain_bound: int) -> dict[str, object]:
        _require(self.idle(), "result requested before complete drain")
        _require(set(self.generated) == set(self.leaf_admit_cycle),
                 "not every offered packet entered the hierarchy")
        _require(set(self.generated) == set(self.delivered),
                 "not every admitted packet reached the root")
        _require(self.generated == self.delivered,
                 "root payload differs from the offered packet")
        delivered_events = {
            event_id
            for packet in self.delivered.values()
            for event_id in packet.event_ids
            if event_id is not None
        }
        _require(delivered_events == self.generated_event_ids,
                 "root event set differs from generated event set")
        _require(all(not queue for queue in self._stream_expected.values()),
                 "stream ordering oracle did not drain")

        leaf_wait = [
            self.leaf_admit_cycle[packet_id] - packet.offered_cycle
            for packet_id, packet in self.generated.items()
        ]
        end_to_end = [
            self.root_delivery_cycle[packet_id] - packet.offered_cycle
            for packet_id, packet in self.generated.items()
        ]
        hierarchy_latency = [
            self.root_delivery_cycle[packet_id] - self.leaf_admit_cycle[packet_id]
            for packet_id in self.generated
        ]
        delivery_by_source: dict[str, list[PacketEnvelope]] = defaultdict(list)
        for packet in self.generated.values():
            delivery_by_source[packet.source_stream_id].append(packet)
        cross_lane_reorders = 0
        for packets in delivery_by_source.values():
            packets.sort(key=lambda packet: packet.source_sequence)
            delivery_cycles = [
                self.root_delivery_cycle[packet.packet_id] for packet in packets
            ]
            cross_lane_reorders += sum(
                later < earlier
                for earlier, later in zip(delivery_cycles, delivery_cycles[1:])
            )
        drain_cycles = max(0, self.cycle - stimulus_cycles)
        _require(drain_cycles <= drain_bound, "drain exceeded declared bound")
        packet_count = len(self.generated)
        event_count = len(self.generated_event_ids)
        per_level_occupancy = [
            {
                "stage_index": stage_index,
                "node_count": len(stage),
                "capacity_packets": len(stage) * OUTPUT_LANES * FIFO_DEPTH,
                "maximum_resident_packets": (
                    self.stage_occupancy_high_water[stage_index]
                ),
                "maximum_single_node_packets": (
                    self.stage_node_occupancy_high_water[stage_index]
                ),
            }
            for stage_index, stage in enumerate(self.topology.stages)
        ]
        inactive_padding = [
            sum(
                stream is None
                for spec in stage
                for stream in spec.input_stream_ids
            )
            for stage in self.topology.stages
        ]
        return {
            "schema": RESULT_SCHEMA,
            "status": RESULT_STATUS,
            "claim_scope": {
                "classification": "INDEPENDENT_PYTHON_CYCLE_REFERENCE_MODEL",
                "rtl_status": RTL_STATUS,
                "physical_status": PHYSICAL_STATUS,
                "not_claimed": [
                    "rtl_compile_or_simulation",
                    "rtl_equivalence",
                    "synthesis",
                    "timing",
                    "power",
                    "ppa",
                ],
            },
            "topology": {
                "name": self.topology.name,
                "fan_in": self.topology.fan_in,
                "output_lanes_per_node": OUTPUT_LANES,
                "fifo_depth_per_output_lane": FIFO_DEPTH,
                "leaf_stream_count": len(self.topology.leaf_stream_ids),
                "stage_count": self.topology.stage_count,
                "node_count": self.topology.node_count,
                "root_stream_count": 2,
                "inactive_padding_per_stage": inactive_padding,
                "credit_policy": "REGISTERED_OCCUPANCY_NO_SAME_EDGE_POP_CREDIT",
                "arbitration": "DETERMINISTIC_CYCLIC_RR_TWO_ADMISSIONS_MAX",
            },
            "conservation": {
                "offered_packets": packet_count,
                "leaf_admitted_packets": len(self.leaf_admit_cycle),
                "root_delivered_packets": len(self.delivered),
                "offered_events": event_count,
                "root_delivered_events": len(delivered_events),
                "unique_packet_identity": True,
                "unique_event_identity": True,
                "opaque_payload_integrity": True,
            },
            "cycles": {
                "stimulus_cycles": stimulus_cycles,
                "total_cycles": self.cycle,
                "drain_cycles": drain_cycles,
                "drain_bound": drain_bound,
                "bounded_drain_verified": True,
            },
            "root": {
                "delivered_per_lane": list(self.root_lane_deliveries),
                "stalled_valid_cycles_per_lane": list(
                    self.root_stalled_lane_cycles
                ),
                "throughput_packets_per_cycle": (
                    packet_count / self.cycle if self.cycle else 0.0
                ),
                "end_to_end_latency_cycles": {
                    "minimum": min(end_to_end, default=0),
                    "p50": _percentile(end_to_end, 50, 100),
                    "p95": _percentile(end_to_end, 95, 100),
                    "maximum": max(end_to_end, default=0),
                },
                "post_leaf_admission_latency_cycles": {
                    "minimum": min(hierarchy_latency, default=0),
                    "p50": _percentile(hierarchy_latency, 50, 100),
                    "p95": _percentile(hierarchy_latency, 95, 100),
                    "maximum": max(hierarchy_latency, default=0),
                },
            },
            "ordering": {
                "per_physical_stream_fifo_order_verified": True,
                "physical_stream_transfer_checks": self.stream_order_checks,
                "origin_stream_order_preserved_across_root_lanes": (
                    cross_lane_reorders == 0
                ),
                "cross_lane_source_sequence_inversions": cross_lane_reorders,
                "root_total_order_guaranteed": False,
                "root_total_order_contract": (
                    "NOT_GUARANTEED_INDEPENDENT_DUAL_ROOT_LANES"
                ),
            },
            "per_level_occupancy": per_level_occupancy,
            "leaf_backpressure": {
                "offered_leaf_stream_count": len(self._source_next_offer_sequence),
                "offered_stream_fraction": (
                    len(self._source_next_offer_sequence)
                    / len(self.topology.leaf_stream_ids)
                ),
                "valid_stream_cycles": self.leaf_valid_cycles,
                "blocked_stream_cycles": self.leaf_blocked_cycles,
                "stalled_leaf_stream_count": len(self.leaf_stalled_streams),
                "peak_pending_packets": self.max_leaf_pending,
                "offer_to_admission_latency_cycles": {
                    "minimum": min(leaf_wait, default=0),
                    "p50": _percentile(leaf_wait, 50, 100),
                    "p95": _percentile(leaf_wait, 95, 100),
                    "maximum": max(leaf_wait, default=0),
                },
            },
            "checks": {
                "stall_stability_comparisons": self.stall_stability_checks,
                "ownership_checked_each_cycle": True,
                "registered_credit_checked_each_cycle": True,
                "inactive_padding_never_valid": True,
                "inactive_padding_port_cycle_checks": (
                    self.inactive_padding_checks
                ),
            },
        }


def make_sparse_schedule(
    topology: HierarchyTopology,
    *,
    active_streams: int,
    stimulus_cycles: int,
) -> dict[int, tuple[PacketEnvelope, ...]]:
    """Create deterministic traffic on a sparse, spatially spread stream set."""

    _strict_int(active_streams, "active_streams", 1, len(topology.leaf_stream_ids))
    _strict_int(stimulus_cycles, "stimulus_cycles", 1, 100_000)
    stream_count = len(topology.leaf_stream_ids)
    indices = [
        (index * (stream_count - 1)) // max(1, active_streams - 1)
        for index in range(active_streams)
    ]
    streams = [topology.leaf_stream_ids[index] for index in indices]
    _require(len(streams) == len(set(streams)), "active stream selection collided")
    schedule: dict[int, tuple[PacketEnvelope, ...]] = {}
    sequence_by_stream: Counter[str] = Counter()
    packet_id = 0
    event_id = 0
    masks = (0b0001, 0b0011, 0b0101, 0b1111)

    for cycle in range(stimulus_cycles):
        packets = []
        for stream_index, stream in enumerate(streams):
            tile_id = topology.stream_tile_ids[stream]
            sequence = sequence_by_stream[stream]
            sequence_by_stream[stream] += 1
            mask = masks[(cycle + stream_index) % len(masks)]
            polarity = ((cycle * 5) ^ (stream_index * 3)) & mask
            tags = tuple(
                ((cycle * 17 + stream_index * 11 + column) & 0xFFFF)
                if mask & (1 << column)
                else 0
                for column in range(4)
            )
            event_ids: list[int | None] = []
            for column in range(4):
                if mask & (1 << column):
                    event_ids.append(event_id)
                    event_id += 1
                else:
                    event_ids.append(None)
            packets.append(
                PacketEnvelope(
                    packet_id=packet_id,
                    source_sequence=sequence,
                    offered_cycle=cycle,
                    source_stream_id=stream,
                    payload=LeafRowPacket(
                        tile_id=tile_id,
                        local_row=(cycle + stream_index) & 3,
                        column_mask=mask,
                        polarity_mask=polarity,
                        column_tags=tags,
                    ),
                    event_ids=tuple(event_ids),
                )
            )
            packet_id += 1
        schedule[cycle] = tuple(packets)
    return schedule


def bursty_root_ready(cycle: int) -> tuple[bool, bool]:
    """Deterministic independent root stalls used by the public CLI/tests."""

    if cycle < 20:
        return False, False
    return (cycle % 5 != 0), (cycle % 7 not in (0, 1))


def run_schedule(
    topology: HierarchyTopology,
    schedule: Mapping[int, Iterable[PacketEnvelope]],
    *,
    stimulus_cycles: int,
    root_ready: Callable[[int], tuple[bool, bool]] = bursty_root_ready,
    root_ready_name: str = "INDEPENDENT_DUAL_LANE_BURSTY",
) -> dict[str, object]:
    """Run finite stimulus, force an always-ready drain, and return metrics."""

    _strict_int(stimulus_cycles, "stimulus_cycles", 1, 100_000)
    normalized_schedule: dict[int, tuple[PacketEnvelope, ...]] = {}
    for cycle, packets in schedule.items():
        _strict_int(cycle, "schedule cycle", 0, stimulus_cycles - 1)
        batch = tuple(packets)
        _require(
            all(packet.offered_cycle == cycle for packet in batch),
            "scheduled packet cycle does not match offered_cycle",
        )
        normalized_schedule[cycle] = batch

    model = HierarchyCycleModel(topology)
    packet_count = sum(len(packets) for packets in normalized_schedule.values())
    drain_bound = (
        packet_count * (topology.stage_count + 2)
        + topology.node_count * OUTPUT_LANES * FIFO_DEPTH
        + topology.stage_count
        + 8
    )
    cycle_limit = stimulus_cycles + drain_bound
    while model.cycle < cycle_limit:
        for packet in normalized_schedule.get(model.cycle, ()):
            model.offer(packet)
        ready = root_ready(model.cycle) if model.cycle < stimulus_cycles else (True, True)
        model.step(ready)
        if model.cycle >= stimulus_cycles and model.idle():
            break
    _require(model.idle(), "hierarchy failed to drain within its declared bound")
    result = model.result(stimulus_cycles, drain_bound)
    result["root"]["ready_pattern"] = root_ready_name
    return result


def run_named_scenario(
    name: str, fan_in: int = DEFAULT_FAN_IN
) -> dict[str, object]:
    _require(fan_in in SUPPORTED_FAN_INS, "fan-in must be 8 or 12")
    if name == "8x8":
        topology = HierarchyTopology.wrapper_8x8(fan_in)
        stimulus_cycles = 16
        active_streams = 8
    elif name == "240x180":
        topology = HierarchyTopology.scale240(fan_in)
        stimulus_cycles = 32
        active_streams = 32
    else:
        raise ValueError("scenario must be 8x8 or 240x180")
    schedule = make_sparse_schedule(
        topology,
        active_streams=active_streams,
        stimulus_cycles=stimulus_cycles,
    )
    return run_schedule(
        topology,
        schedule,
        stimulus_cycles=stimulus_cycles,
    )


__all__ = [
    "CycleTrace",
    "DEFAULT_FAN_IN",
    "FIFO_DEPTH",
    "HierarchyCycleModel",
    "HierarchyModelError",
    "HierarchyTopology",
    "LeafRowPacket",
    "MergeNode",
    "NodeDecision",
    "NodeSpec",
    "OUTPUT_LANES",
    "PHYSICAL_STATUS",
    "PacketEnvelope",
    "RESULT_SCHEMA",
    "RESULT_STATUS",
    "RTL_STATUS",
    "SUPPORTED_FAN_INS",
    "bursty_root_ready",
    "make_sparse_schedule",
    "run_named_scenario",
    "run_schedule",
]
