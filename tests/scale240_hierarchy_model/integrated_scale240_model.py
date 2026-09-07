#!/usr/bin/env python3
"""Sparse-state finite-leaf model of the exact 240x180 fan-in-8 hierarchy."""

from __future__ import annotations

from collections import Counter, defaultdict, deque
from dataclasses import dataclass
from typing import Callable, Deque, Mapping, Sequence

from .hierarchy_model import (
    FIFO_DEPTH,
    OUTPUT_LANES,
    HierarchyModelError,
    HierarchyTopology,
    MergeNode,
    NodeDecision,
    NodeSpec,
    PHYSICAL_STATUS,
    PacketEnvelope,
    RTL_STATUS,
)
from .integrated_8x8_model import (
    COLS_PER_ROW,
    INTEGRATED_STATUS,
    Occurrence,
    ProductionLeaf,
    SOURCES_PER_LEAF,
)


SCALE240_INTEGRATED_SCHEMA = "ai-semi.scale240.integrated-full-cycle-model/v1"
SCALE240_INTEGRATED_STATUS = INTEGRATED_STATUS
DROP_CAUSE = "SHARED_OVERFLOW_FULL_WITHOUT_COMPLETE_HEAD_POP"
TILE_COUNT = 2700
TILE_COLUMNS = 60
TILE_ROWS = 45


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise HierarchyModelError(message)


@dataclass(slots=True)
class StreamingRange:
    count: int = 0
    total: int = 0
    minimum: int | None = None
    maximum: int | None = None

    def add(self, value: int) -> None:
        self.count += 1
        self.total += value
        self.minimum = value if self.minimum is None else min(self.minimum, value)
        self.maximum = value if self.maximum is None else max(self.maximum, value)

    def result(self) -> dict[str, int | float]:
        return {
            "count": self.count,
            "minimum": self.minimum if self.minimum is not None else 0,
            "maximum": self.maximum if self.maximum is not None else 0,
            "mean": self.total / self.count if self.count else 0.0,
        }


class SparseScale240IntegratedModel:
    """Exact logical topology with only touched finite state materialized."""

    def __init__(self, ov_depth: int = 2) -> None:
        self.topology = HierarchyTopology.scale240(8)
        self.ov_depth = ov_depth
        # Validate production range before the first lazy leaf is constructed.
        _require(isinstance(ov_depth, int) and not isinstance(ov_depth, bool),
                 "ov_depth must be an integer")
        _require(1 <= ov_depth <= 65535, "ov_depth must be in [1,65535]")

        self.spec_by_id: dict[str, NodeSpec] = {
            spec.node_id: spec
            for stage in self.topology.stages
            for spec in stage
        }
        self.consumer_by_stream: dict[str, str] = {}
        self.stage_by_node: dict[str, int] = {}
        for stage_index, stage in enumerate(self.topology.stages):
            for spec in stage:
                self.stage_by_node[spec.node_id] = stage_index
                for stream in spec.input_stream_ids:
                    if stream is not None:
                        self.consumer_by_stream[stream] = spec.node_id

        self.leaves: dict[int, ProductionLeaf] = {}
        self.nodes: dict[str, MergeNode] = {}
        self.expected_by_stream: dict[str, Deque[PacketEnvelope]] = defaultdict(deque)
        self.stalled_heads: dict[str, PacketEnvelope] = {}

        # Verification identities are retained only while resident. Generated,
        # dropped, and retired history is represented by scalar counters.
        self.active_events: dict[int, tuple[int, Occurrence]] = {}
        self.active_packet_ids: set[int] = set()
        self.next_event_id = 0
        self.generated_events = 0
        self.accepted_events = 0
        self.accepted_primary_events = 0
        self.accepted_overflow_events = 0
        self.dropped_events = 0
        self.drop_causes: Counter[str] = Counter()
        self.created_packets = 0
        self.retired_packets = 0
        self.retired_events = 0

        self.cycle = 0
        self.root_retired_packets = [0, 0]
        self.root_retired_events = [0, 0]
        self.root_stalled_valid_cycles = [0, 0]
        self.root_packet_latency = StreamingRange()
        self.root_event_latency = StreamingRange()
        self.stream_order_checks = 0
        self.stall_stability_checks = 0
        self.conservation_checks = 0
        self.padding_cycle_checks = 0
        self.exercised_padding_ports: set[tuple[str, int]] = set()
        self.leaf_held_stall_checks = 0
        self.leaf_blocked_lane_cycles = 0

        stages = self.topology.stage_count
        self.stage_occupancy_high_water = [0] * stages
        self.stage_node_occupancy_high_water = [0] * stages
        self.materialized_leaf_high_water = 0
        self.active_event_high_water = 0
        self.active_packet_high_water = 0

    def _leaf(self, tile_id: int) -> ProductionLeaf:
        _require(0 <= tile_id < TILE_COUNT, "tile_id outside exact 60x45 grid")
        leaf = self.leaves.get(tile_id)
        if leaf is None:
            leaf = ProductionLeaf(tile_id, self.ov_depth)
            self.leaves[tile_id] = leaf
            self.materialized_leaf_high_water = max(
                self.materialized_leaf_high_water, len(self.leaves)
            )
        return leaf

    def _node(self, node_id: str) -> MergeNode:
        node = self.nodes.get(node_id)
        if node is None:
            node = MergeNode(self.spec_by_id[node_id])
            self.nodes[node_id] = node
        return node

    def _heads(self) -> dict[str, PacketEnvelope]:
        heads: dict[str, PacketEnvelope] = {}
        for leaf in self.leaves.values():
            for lane, packet in enumerate(leaf.lanes):
                if packet is not None:
                    heads[leaf.stream_ids[lane]] = packet
        for node in self.nodes.values():
            for lane, packet in enumerate(node.output_heads()):
                if packet is not None:
                    heads[node.spec.output_stream_ids[lane]] = packet
        return heads

    def _record_transfer(self, stream: str, packet: PacketEnvelope) -> None:
        expected = self.expected_by_stream[stream]
        _require(bool(expected), f"stream transferred without enqueue: {stream}")
        _require(expected.popleft() == packet,
                 f"per-stream FIFO order changed: {stream}")
        self.stream_order_checks += 1

    def _validate_packet_events(self, packet: PacketEnvelope) -> None:
        for column, event_id in enumerate(packet.event_ids):
            selected = bool(packet.payload.column_mask & (1 << column))
            _require(selected == (event_id is not None),
                     "packet event identity disagrees with column mask")
            if event_id is None:
                continue
            _require(event_id in self.active_events,
                     "packet contains nonresident or retired event")
            tile_id, event = self.active_events[event_id]
            _require(packet.payload.tile_id == tile_id,
                     "packet changed event tile")
            _require(packet.payload.local_row == event.source // COLS_PER_ROW,
                     "packet changed event row")
            _require(column == event.source % COLS_PER_ROW,
                     "packet changed event column")
            _require(packet.payload.column_tags[column] == event.tag,
                     "packet changed per-column occurrence tag")
            _require(
                ((packet.payload.polarity_mask >> column) & 1) == event.polarity,
                "packet changed event polarity",
            )

    def _resident_packets(self) -> list[PacketEnvelope]:
        packets = [
            packet
            for leaf in self.leaves.values()
            for packet in leaf.lanes
            if packet is not None
        ]
        packets.extend(
            packet for node in self.nodes.values() for queue in node.fifos
            for packet in queue
        )
        return packets

    def _resident_event_ids(self) -> list[int]:
        identities = [
            event_id
            for leaf in self.leaves.values()
            for event_id in leaf.resident_event_ids()
        ]
        identities.extend(
            event_id
            for node in self.nodes.values()
            for queue in node.fifos
            for packet in queue
            for event_id in packet.event_ids
            if event_id is not None
        )
        return identities

    def _check_stream_oracles(self) -> None:
        actual: dict[str, tuple[PacketEnvelope, ...]] = {}
        for leaf in self.leaves.values():
            for lane, packet in enumerate(leaf.lanes):
                if packet is not None:
                    actual[leaf.stream_ids[lane]] = (packet,)
        for node in self.nodes.values():
            for lane, queue in enumerate(node.fifos):
                if queue:
                    actual[node.spec.output_stream_ids[lane]] = tuple(queue)
        for stream in set(actual) | set(self.expected_by_stream):
            _require(tuple(self.expected_by_stream[stream]) == actual.get(stream, ()),
                     f"stream residency oracle mismatch: {stream}")

    def _check_conservation(self) -> None:
        resident_events = self._resident_event_ids()
        _require(len(resident_events) == len(set(resident_events)),
                 "event has duplicate resident ownership")
        _require(set(resident_events) == set(self.active_events),
                 "active event index disagrees with physical ownership")
        _require(
            self.generated_events
            == self.retired_events + self.dropped_events + len(resident_events),
            "generated != retired + drop + resident",
        )
        _require(
            self.accepted_events == self.retired_events + len(resident_events),
            "accepted != retired + resident",
        )

        resident_packets = self._resident_packets()
        packet_ids = [packet.packet_id for packet in resident_packets]
        _require(len(packet_ids) == len(set(packet_ids)),
                 "packet has duplicate resident ownership")
        _require(set(packet_ids) == self.active_packet_ids,
                 "active packet index disagrees with physical ownership")
        _require(
            self.created_packets == self.retired_packets + len(resident_packets),
            "created packet != retired + resident",
        )
        self._check_stream_oracles()
        self.active_event_high_water = max(
            self.active_event_high_water, len(resident_events)
        )
        self.active_packet_high_water = max(
            self.active_packet_high_water, len(resident_packets)
        )
        self.conservation_checks += 1

    def _register_arrivals(
        self, arrivals: Mapping[int, Sequence[Occurrence]]
    ) -> None:
        for tile_id in sorted(arrivals):
            _require(0 <= tile_id < TILE_COUNT, "arrival tile outside grid")
            for event in arrivals[tile_id]:
                _require(event.occurrence_cycle == self.cycle,
                         "arrival cycle mismatch")
                _require(event.event_id == self.next_event_id,
                         "event IDs must be globally contiguous in occurrence order")
                self.next_event_id += 1
                self.generated_events += 1

    def step(
        self,
        arrivals: Mapping[int, Sequence[Occurrence]],
        root_ready: tuple[bool, bool],
    ) -> None:
        _require(
            isinstance(root_ready, tuple) and len(root_ready) == 2
            and all(isinstance(value, bool) for value in root_ready),
            "root_ready must be two booleans",
        )
        self._register_arrivals(arrivals)
        for tile_id in arrivals:
            self._leaf(tile_id)

        heads = self._heads()
        for stream, packet in self.stalled_heads.items():
            _require(heads.get(stream) == packet,
                     f"stalled payload changed: {stream}")
            self.stall_stability_checks += 1

        candidate_node_ids = set(self.nodes)
        candidate_node_ids.update(
            self.consumer_by_stream[stream]
            for stream in heads
            if stream in self.consumer_by_stream
        )
        decisions: dict[str, NodeDecision] = {}
        ready_by_stream: dict[str, bool] = {}
        for stage in self.topology.stages:
            for spec in stage:
                if spec.node_id not in candidate_node_ids:
                    continue
                node = self._node(spec.node_id)
                inputs = tuple(
                    heads.get(stream) if stream is not None else None
                    for stream in spec.input_stream_ids
                )
                decision = node.decide(inputs)
                decisions[spec.node_id] = decision
                for port, stream in enumerate(spec.input_stream_ids):
                    if stream is None:
                        _require(not decision.input_ready[port],
                                 "inactive padding port asserted ready")
                        self.padding_cycle_checks += 1
                        self.exercised_padding_ports.add((spec.node_id, port))
                    else:
                        ready_by_stream[stream] = decision.input_ready[port]
        for lane, stream in enumerate(self.topology.root_stream_ids):
            ready_by_stream[stream] = root_ready[lane]

        root_packets = tuple(heads.get(stream) for stream in self.topology.root_stream_ids)
        for lane, packet in enumerate(root_packets):
            if packet is not None and not root_ready[lane]:
                self.root_stalled_valid_cycles[lane] += 1

        new_stalled = {
            stream: packet
            for stream, packet in heads.items()
            if not ready_by_stream.get(stream, False)
        }

        leaf_transfers: list[PacketEnvelope] = []
        for tile_id in sorted(self.leaves):
            leaf = self.leaves[tile_id]
            lane_ready = tuple(
                ready_by_stream.get(stream, False) for stream in leaf.stream_ids
            )
            self.leaf_blocked_lane_cycles += sum(
                packet is not None and not lane_ready[lane]
                for lane, packet in enumerate(leaf.lanes)
            )
            old_stall_checks = leaf.stall_stability_checks
            receipt = leaf.transition(
                arrivals.get(tile_id, ()), lane_ready, self.cycle
            )
            self.leaf_held_stall_checks += (
                leaf.stall_stability_checks - old_stall_checks
            )

            for packet in receipt.transferred_packets:
                self._record_transfer(packet.source_stream_id, packet)
                leaf_transfers.append(packet)

            accepted_mask = receipt.accepted_mask
            for event in arrivals.get(tile_id, ()):
                if accepted_mask & (1 << event.source):
                    _require(event.event_id not in self.active_events,
                             "accepted duplicate event identity")
                    self.active_events[event.event_id] = (tile_id, event)
                    self.accepted_events += 1
                else:
                    _require(receipt.overrun_mask & (1 << event.source),
                             "unaccepted occurrence lacks exact overrun outcome")
                    _require(receipt.overrun_cause == DROP_CAUSE,
                             "overrun lacks full-overflow loss cause")
                    self.dropped_events += 1
                    self.drop_causes[receipt.overrun_cause] += 1
            self.accepted_primary_events += receipt.primary_accept_mask.bit_count()
            self.accepted_overflow_events += receipt.overflow_accept_mask.bit_count()

            for packet in receipt.loaded_packets:
                _require(packet.packet_id not in self.active_packet_ids,
                         "leaf created duplicate resident packet identity")
                self._validate_packet_events(packet)
                self.active_packet_ids.add(packet.packet_id)
                self.created_packets += 1
                self.expected_by_stream[packet.source_stream_id].append(packet)

        stage0_pushes = [
            packet
            for spec in self.topology.stages[0]
            if spec.node_id in decisions
            for packet in decisions[spec.node_id].pushes
            if packet is not None
        ]
        _require(
            sorted(packet.packet_id for packet in leaf_transfers)
            == sorted(packet.packet_id for packet in stage0_pushes),
            "leaf transfers disagree with first-stage merge admissions",
        )

        for stage in self.topology.stages:
            for spec in stage:
                decision = decisions.get(spec.node_id)
                if decision is None:
                    continue
                node = self.nodes[spec.node_id]
                output_ready = tuple(
                    ready_by_stream.get(stream, False)
                    for stream in spec.output_stream_ids
                )
                old_heads = node.output_heads()
                for lane, packet in enumerate(old_heads):
                    if packet is not None and output_ready[lane]:
                        self._record_transfer(spec.output_stream_ids[lane], packet)
                node.commit(decision, output_ready)
                for lane, packet in enumerate(decision.pushes):
                    if packet is not None:
                        self.expected_by_stream[spec.output_stream_ids[lane]].append(packet)

        for lane, packet in enumerate(root_packets):
            if packet is None or not root_ready[lane]:
                continue
            _require(packet.packet_id in self.active_packet_ids,
                     "root retired nonresident packet")
            self._validate_packet_events(packet)
            self.active_packet_ids.remove(packet.packet_id)
            self.retired_packets += 1
            self.root_retired_packets[lane] += 1
            self.root_packet_latency.add(self.cycle - packet.offered_cycle)
            for event_id in packet.event_ids:
                if event_id is None:
                    continue
                _require(event_id in self.active_events,
                         "root retired nonresident event")
                _, event = self.active_events.pop(event_id)
                self.retired_events += 1
                self.root_retired_events[lane] += 1
                self.root_event_latency.add(self.cycle - event.occurrence_cycle)

        for stage_index, stage in enumerate(self.topology.stages):
            active_nodes = [
                self.nodes[spec.node_id]
                for spec in stage
                if spec.node_id in self.nodes
            ]
            occupancies = [
                sum(len(queue) for queue in node.fifos) for node in active_nodes
            ]
            self.stage_occupancy_high_water[stage_index] = max(
                self.stage_occupancy_high_water[stage_index], sum(occupancies)
            )
            self.stage_node_occupancy_high_water[stage_index] = max(
                self.stage_node_occupancy_high_water[stage_index],
                max(occupancies, default=0),
            )
        self.stalled_heads = new_stalled
        self._check_conservation()
        self.cycle += 1

    def idle(self) -> bool:
        return all(leaf.idle() for leaf in self.leaves.values()) and all(
            not queue for node in self.nodes.values() for queue in node.fifos
        )

    def result(
        self, workload: str, stimulus_cycles: int, drain_bound: int
    ) -> dict[str, object]:
        _require(self.idle(), "full integrated result requires complete drain")
        self._check_conservation()
        _require(not self.active_events and not self.active_packet_ids,
                 "final resident identities are nonempty")
        _require(self.accepted_events == self.retired_events,
                 "accepted events did not fully retire")
        _require(all(not queue for queue in self.expected_by_stream.values()),
                 "physical stream order oracle did not drain")
        drain_cycles = self.cycle - stimulus_cycles
        _require(drain_cycles <= drain_bound, "full hierarchy drain exceeded bound")

        logical_padding = [
            sum(stream is None for spec in stage for stream in spec.input_stream_ids)
            for stage in self.topology.stages
        ]
        materialized_by_level = [
            sum(spec.node_id in self.nodes for spec in stage)
            for stage in self.topology.stages
        ]
        return {
            "schema": SCALE240_INTEGRATED_SCHEMA,
            "status": SCALE240_INTEGRATED_STATUS,
            "workload": workload,
            "claim_scope": {
                "classification": "PYTHON_INTEGRATED_REFERENCE_MODEL_ONLY",
                "rtl_status": RTL_STATUS,
                "physical_status": PHYSICAL_STATUS,
            },
            "topology": {
                "geometry": "240x180",
                "tile_geometry": "60x45",
                "logical_finite_leaf_count": TILE_COUNT,
                "logical_leaf_stream_count": len(self.topology.leaf_stream_ids),
                "fan_in": self.topology.fan_in,
                "logical_merge_node_count": self.topology.node_count,
                "merge_nodes_per_level": [
                    len(stage) for stage in self.topology.stages
                ],
                "inactive_padding_ports_per_level": logical_padding,
                "root_lanes": 2,
            },
            "loss": {
                "generated_events": self.generated_events,
                "accepted_primary_events": self.accepted_primary_events,
                "accepted_overflow_events": self.accepted_overflow_events,
                "accepted_events": self.accepted_events,
                "overrun_dropped_events": self.dropped_events,
                "cause_counts": {
                    DROP_CAUSE: self.drop_causes[DROP_CAUSE],
                },
                "unaccounted_loss_events": 0,
            },
            "conservation": {
                "generated_events": self.generated_events,
                "root_retired_events": self.retired_events,
                "overrun_dropped_events": self.dropped_events,
                "resident_events": len(self.active_events),
                "generated_equals_retired_plus_drop_plus_resident": True,
                "created_packets": self.created_packets,
                "root_retired_packets": self.retired_packets,
                "resident_packets": len(self.active_packet_ids),
                "packet_and_event_identity_unique": True,
                "payload_integrity_verified": True,
                "checks_performed": self.conservation_checks,
            },
            "per_level_occupancy": [
                {
                    "stage_index": stage_index,
                    "logical_node_count": len(stage),
                    "materialized_node_count": materialized_by_level[stage_index],
                    "capacity_packets": len(stage) * OUTPUT_LANES * FIFO_DEPTH,
                    "maximum_resident_packets": self.stage_occupancy_high_water[stage_index],
                    "maximum_single_node_packets": self.stage_node_occupancy_high_water[stage_index],
                }
                for stage_index, stage in enumerate(self.topology.stages)
            ],
            "root_retirement": {
                "packets_per_lane": list(self.root_retired_packets),
                "events_per_lane": list(self.root_retired_events),
                "stalled_valid_cycles_per_lane": list(self.root_stalled_valid_cycles),
                "packet_latency_from_leaf_load_cycles": self.root_packet_latency.result(),
                "event_latency_from_occurrence_cycles": self.root_event_latency.result(),
            },
            "padding": {
                "logical_inactive_ports": sum(logical_padding),
                "unique_inactive_ports_exercised": len(self.exercised_padding_ports),
                "inactive_port_cycle_checks": self.padding_cycle_checks,
                "inactive_padding_never_admitted": True,
            },
            "backpressure": {
                "leaf_blocked_valid_lane_cycles": self.leaf_blocked_lane_cycles,
                "leaf_held_payload_stability_checks": self.leaf_held_stall_checks,
                "hierarchy_stalled_payload_stability_checks": self.stall_stability_checks,
                "registered_occupancy_credit": True,
            },
            "sparse_memory": {
                "unbounded_preleaf_queue": False,
                "generated_or_retired_event_history_retained": False,
                "logical_leaf_count": TILE_COUNT,
                "materialized_leaf_count": len(self.leaves),
                "materialized_leaf_high_water": self.materialized_leaf_high_water,
                "logical_merge_node_count": self.topology.node_count,
                "materialized_merge_node_count": len(self.nodes),
                "materialized_nodes_per_level": materialized_by_level,
                "resident_event_high_water": self.active_event_high_water,
                "resident_packet_high_water": self.active_packet_high_water,
                "state_is_bounded_by_finite_leaf_and_merge_capacity": True,
            },
            "ordering": {
                "accepted_per_source_leaf_packetization_order_verified": True,
                "physical_stream_fifo_order_verified": True,
                "physical_stream_transfer_checks": self.stream_order_checks,
                "root_cross_lane_total_order_guaranteed": False,
            },
            "cycles": {
                "stimulus_cycles": stimulus_cycles,
                "total_cycles": self.cycle,
                "drain_cycles": drain_cycles,
                "drain_bound": drain_bound,
            },
        }


def _spaced_tiles(count: int) -> tuple[int, ...]:
    return tuple(
        (index * (TILE_COUNT - 1)) // (count - 1) for index in range(count)
    )


def _workload_configuration(
    name: str,
) -> tuple[
    int,
    int,
    tuple[int, ...],
    Callable[[int], tuple[int, ...]],
    Callable[[int], tuple[bool, bool]],
]:
    all_sources = tuple(range(SOURCES_PER_LEAF))
    if name == "boundary":
        return (
            24,
            2,
            (0, 59, 60, 119, 2640, 2699),
            lambda cycle: (0, 3, 12, 15) if cycle & 1 else (0, 1, 14, 15),
            lambda cycle: (cycle >= 4 and cycle % 5 != 0,
                           cycle >= 7 and cycle % 7 not in (0, 1)),
        )
    if name == "padding":
        return (
            24,
            2,
            (2699,),
            lambda _cycle: all_sources,
            lambda cycle: (cycle >= 5, cycle >= 9 and cycle % 4 != 0),
        )
    if name == "hotspot":
        hotspot = tuple(
            tile_y * TILE_COLUMNS + tile_x
            for tile_y in range(21, 25)
            for tile_x in range(26, 34)
        )
        return (
            40,
            3,
            hotspot,
            lambda cycle: all_sources if cycle % 3 else tuple(range(0, 16, 2)),
            lambda cycle: (cycle >= 12 and cycle % 4 != 0,
                           cycle >= 16 and cycle % 5 not in (0, 1)),
        )
    if name == "sustained_overload":
        return (
            64,
            2,
            _spaced_tiles(64),
            lambda _cycle: all_sources,
            lambda _cycle: (False, False),
        )
    raise ValueError("workload must be boundary, padding, hotspot, or sustained_overload")


def run_scale240_workload(name: str) -> dict[str, object]:
    stimulus_cycles, ov_depth, tiles, sources_for_cycle, ready_for_cycle = (
        _workload_configuration(name)
    )
    model = SparseScale240IntegratedModel(ov_depth)
    next_event_id = 0
    for cycle in range(stimulus_cycles):
        sources = sources_for_cycle(cycle)
        arrivals: dict[int, tuple[Occurrence, ...]] = {}
        for leaf_index, tile_id in enumerate(tiles):
            events = tuple(
                Occurrence(
                    event_id=next_event_id + offset,
                    occurrence_cycle=cycle,
                    source=source,
                    polarity=(cycle + leaf_index + source) & 1,
                    tag=((cycle << 12) ^ tile_id) & 0xFFFFFFFF,
                )
                for offset, source in enumerate(sources)
            )
            next_event_id += len(events)
            arrivals[tile_id] = events
        model.step(arrivals, ready_for_cycle(cycle))

    drain_bound = (
        model.accepted_events * (model.topology.stage_count + 2)
        + len(model.nodes) * OUTPUT_LANES * FIFO_DEPTH
        + len(model.leaves) * 16
        + 256
    )
    limit = stimulus_cycles + drain_bound
    while not model.idle() and model.cycle < limit:
        model.step({}, (True, True))
    _require(model.idle(), "sparse full hierarchy failed to drain")
    return model.result(name, stimulus_cycles, drain_bound)


def run_all_scale240_workloads() -> tuple[dict[str, object], ...]:
    return tuple(
        run_scale240_workload(name)
        for name in ("boundary", "padding", "hotspot", "sustained_overload")
    )


__all__ = [
    "DROP_CAUSE",
    "SCALE240_INTEGRATED_SCHEMA",
    "SCALE240_INTEGRATED_STATUS",
    "SparseScale240IntegratedModel",
    "run_all_scale240_workloads",
    "run_scale240_workload",
]
