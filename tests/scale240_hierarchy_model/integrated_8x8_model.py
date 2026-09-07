#!/usr/bin/env python3
"""Finite production-leaf plus merge-root cycle model for an 8x8 window.

Unlike the topology-only hierarchy model, this model accepts one-cycle
occurrences directly.  Unaccepted occurrences are counted as overrun on that
edge; there is no retry queue in front of a leaf.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Deque, Mapping, Sequence

from .hierarchy_model import (
    HierarchyModelError,
    HierarchyTopology,
    LeafRowPacket,
    MergeNode,
    PacketEnvelope,
    PHYSICAL_STATUS,
    RTL_STATUS,
)


INTEGRATED_SCHEMA = "ai-semi.scale240.integrated-8x8-cycle-model/v1"
INTEGRATED_STATUS = "PYTHON_INTEGRATED_REFERENCE_MODEL_PASS"
PRIMARY_DEPTH = 2
SOURCES_PER_LEAF = 16
ROWS_PER_LEAF = 4
COLS_PER_ROW = 4


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise HierarchyModelError(message)


@dataclass(frozen=True, slots=True)
class Occurrence:
    event_id: int
    occurrence_cycle: int
    source: int
    polarity: int
    tag: int

    def __post_init__(self) -> None:
        if isinstance(self.event_id, bool) or not isinstance(self.event_id, int):
            raise TypeError("event_id must be an integer")
        if self.event_id < 0:
            raise ValueError("event_id must be nonnegative")
        if (isinstance(self.occurrence_cycle, bool)
                or not isinstance(self.occurrence_cycle, int)):
            raise TypeError("occurrence_cycle must be an integer")
        if self.occurrence_cycle < 0:
            raise ValueError("occurrence_cycle must be nonnegative")
        if isinstance(self.source, bool) or not isinstance(self.source, int):
            raise TypeError("source must be an integer")
        if not 0 <= self.source < SOURCES_PER_LEAF:
            raise ValueError("source must be in [0,16)")
        if self.polarity not in (0, 1):
            raise ValueError("polarity must be zero or one")
        if isinstance(self.tag, bool) or not isinstance(self.tag, int):
            raise TypeError("tag must be an integer")
        if self.tag < 0:
            raise ValueError("tag must be nonnegative")


@dataclass(slots=True)
class OverflowBatch:
    common_tag: int
    events: dict[int, Occurrence]

    def __post_init__(self) -> None:
        _require(bool(self.events), "occupied overflow batch cannot be empty")
        _require(all(source == event.source for source, event in self.events.items()),
                 "overflow source key mismatch")
        _require(all(event.tag == self.common_tag for event in self.events.values()),
                 "overflow batch tags must be common")


@dataclass(frozen=True, slots=True)
class LeafStepReceipt:
    tile_id: int
    offered_mask: int
    primary_accept_mask: int
    overflow_accept_mask: int
    overrun_mask: int
    overrun_cause: str | None
    transferred_packets: tuple[PacketEnvelope, ...]
    loaded_packets: tuple[PacketEnvelope, ...]

    @property
    def accepted_mask(self) -> int:
        return self.primary_accept_mask | self.overflow_accept_mask


@dataclass(slots=True)
class ProductionLeaf:
    """Finite depth-2/source plus shared-batch-overflow leaf model."""

    tile_id: int
    ov_depth: int
    primary: list[Deque[Occurrence]] = field(
        default_factory=lambda: [deque() for _ in range(SOURCES_PER_LEAF)]
    )
    overflow: Deque[OverflowBatch] = field(default_factory=deque)
    lanes: list[PacketEnvelope | None] = field(
        default_factory=lambda: [None, None]
    )
    center_last_row: int = 1
    periph_last_row: int = 1
    lane_sequence: list[int] = field(default_factory=lambda: [0, 0])
    packet_count: int = 0
    expected_source_order: list[Deque[int]] = field(
        default_factory=lambda: [deque() for _ in range(SOURCES_PER_LEAF)]
    )
    generated_events: int = 0
    accepted_primary_events: int = 0
    accepted_overflow_events: int = 0
    overrun_events: int = 0
    egress_transfer_events: int = 0
    loaded_events: int = 0
    stall_stability_checks: int = 0
    resident_high_water: int = 0
    overflow_batch_high_water: int = 0
    overflow_source_count_oracle: list[int] = field(
        default_factory=lambda: [0] * SOURCES_PER_LEAF
    )
    overflow_source_high_water: list[int] = field(
        default_factory=lambda: [0] * SOURCES_PER_LEAF
    )

    def __post_init__(self) -> None:
        _require(0 <= self.tile_id < 2700, "leaf tile_id must be in [0,2700)")
        _require(isinstance(self.ov_depth, int) and not isinstance(self.ov_depth, bool),
                 "ov_depth must be an integer")
        _require(1 <= self.ov_depth <= 65535,
                 "ov_depth must be in the production range [1,65535]")

    @property
    def stream_ids(self) -> tuple[str, str]:
        return (
            f"leaf_t{self.tile_id:04d}_l0",
            f"leaf_t{self.tile_id:04d}_l1",
        )

    @property
    def finite_event_bound(self) -> int:
        return (
            SOURCES_PER_LEAF * PRIMARY_DEPTH
            + SOURCES_PER_LEAF * self.ov_depth
            + 2 * COLS_PER_ROW
        )

    def resident_event_ids(self) -> list[int]:
        identities = [
            event.event_id for queue in self.primary for event in queue
        ]
        identities.extend(
            event.event_id
            for batch in self.overflow
            for event in batch.events.values()
        )
        identities.extend(
            event_id
            for packet in self.lanes
            if packet is not None
            for event_id in packet.event_ids
            if event_id is not None
        )
        return identities

    def _check_overflow_source_oracle(self) -> None:
        actual = [0] * SOURCES_PER_LEAF
        for batch in self.overflow:
            for source in batch.events:
                actual[source] += 1
        _require(
            actual == self.overflow_source_count_oracle,
            "independent per-source overflow residency oracle disagrees",
        )
        _require(
            all(count <= self.ov_depth for count in actual),
            "per-source overflow residency exceeded batch depth",
        )

    def idle(self) -> bool:
        return (
            all(not queue for queue in self.primary)
            and not self.overflow
            and all(packet is None for packet in self.lanes)
        )

    def _select_rows(
        self, lane_ready: tuple[bool, bool]
    ) -> tuple[int | None, int | None]:
        row_has_data = [
            any(self.primary[row * COLS_PER_ROW + column]
                for column in range(COLS_PER_ROW))
            for row in range(ROWS_PER_LEAF)
        ]
        blocked = [False] * ROWS_PER_LEAF
        for lane, packet in enumerate(self.lanes):
            if packet is not None and not lane_ready[lane]:
                blocked[packet.payload.local_row] = True
        requested = [row_has_data[row] and not blocked[row] for row in range(4)]
        center_idle = not (requested[1] or requested[2])
        periph_idle = not (requested[0] or requested[3])
        steal_to_periph = center_idle and requested[0] and requested[3]
        steal_to_center = periph_idle and requested[1] and requested[2]

        if requested[1] and requested[2]:
            center_pick = 1 if self.center_last_row else 2
        elif requested[1]:
            center_pick = 1
        else:
            center_pick = 2
        if requested[0] and requested[3]:
            periph_pick = 0 if self.periph_last_row else 3
        elif requested[0]:
            periph_pick = 0
        else:
            periph_pick = 3

        lane0_row = None
        if steal_to_center:
            lane0_row = 1
        elif not center_idle:
            lane0_row = center_pick
        elif steal_to_periph:
            lane0_row = 0

        lane1_row = None
        if steal_to_periph:
            lane1_row = 3
        elif not periph_idle:
            lane1_row = periph_pick
        elif steal_to_center:
            lane1_row = 2
        return lane0_row, lane1_row

    def _make_packet(
        self,
        lane: int,
        row: int,
        events: Sequence[Occurrence],
        cycle: int,
    ) -> PacketEnvelope:
        event_by_column = {event.source & 3: event for event in events}
        column_mask = sum(1 << column for column in event_by_column)
        polarity_mask = sum(
            event.polarity << column for column, event in event_by_column.items()
        )
        tags = tuple(
            event_by_column[column].tag if column in event_by_column else 0
            for column in range(COLS_PER_ROW)
        )
        event_ids = tuple(
            event_by_column[column].event_id if column in event_by_column else None
            for column in range(COLS_PER_ROW)
        )
        for event in events:
            expected = self.expected_source_order[event.source]
            _require(bool(expected), "leaf loaded an event it never accepted")
            _require(expected.popleft() == event.event_id,
                     "leaf violated accepted per-source ordering")
        packet = PacketEnvelope(
            packet_id=self.tile_id * 1_000_000 + self.packet_count,
            source_sequence=self.lane_sequence[lane],
            offered_cycle=cycle,
            source_stream_id=self.stream_ids[lane],
            payload=LeafRowPacket(
                tile_id=self.tile_id,
                local_row=row,
                column_mask=column_mask,
                polarity_mask=polarity_mask,
                column_tags=tags,
            ),
            event_ids=event_ids,
        )
        self.packet_count += 1
        self.lane_sequence[lane] += 1
        self.loaded_events += len(events)
        return packet

    def transition(
        self,
        arrivals: Sequence[Occurrence],
        lane_ready: tuple[bool, bool],
        cycle: int,
    ) -> LeafStepReceipt:
        _require(len(lane_ready) == 2, "leaf requires two ready inputs")
        self._check_overflow_source_oracle()
        arrival_by_source: dict[int, Occurrence] = {}
        common_tags = set()
        for event in arrivals:
            _require(isinstance(event, Occurrence), "arrival must be Occurrence")
            _require(event.occurrence_cycle == cycle, "arrival cycle mismatch")
            _require(event.source not in arrival_by_source,
                     "one beat cannot repeat a leaf source")
            arrival_by_source[event.source] = event
            common_tags.add(event.tag)
        _require(len(common_tags) <= 1, "one leaf beat requires one common tag")
        offered_mask = sum(1 << source for source in arrival_by_source)
        self.generated_events += len(arrival_by_source)

        old_lanes = tuple(self.lanes)
        transferred = tuple(
            packet
            for lane, packet in enumerate(old_lanes)
            if packet is not None and lane_ready[lane]
        )
        self.egress_transfer_events += sum(
            packet.payload.event_count for packet in transferred
        )
        selected_rows = self._select_rows(lane_ready)
        lane_loads: list[tuple[int, list[Occurrence]] | None] = [None, None]
        primary_pop_sources: set[int] = set()
        for lane, row in enumerate(selected_rows):
            lane_open = old_lanes[lane] is None or lane_ready[lane]
            if not lane_open or row is None:
                continue
            sources = [
                row * COLS_PER_ROW + column
                for column in range(COLS_PER_ROW)
                if self.primary[row * COLS_PER_ROW + column]
            ]
            if sources:
                lane_loads[lane] = (row, [self.primary[source][0] for source in sources])
                primary_pop_sources.update(sources)
        loaded_rows = [load[0] for load in lane_loads if load is not None]
        _require(len(loaded_rows) == len(set(loaded_rows)),
                 "leaf loaded one row into two lanes")

        primary_can_push = [
            len(self.primary[source]) < PRIMARY_DEPTH
            or source in primary_pop_sources
            for source in range(SOURCES_PER_LEAF)
        ]
        overflow_sources_pre = {
            source for batch in self.overflow for source in batch.events
        }
        replay_sources: set[int] = set()
        replay_events: dict[int, Occurrence] = {}
        if self.overflow:
            head = self.overflow[0]
            replay_sources = {
                source for source in head.events if primary_can_push[source]
            }
            replay_events = {source: head.events[source] for source in replay_sources}
        head_pop = bool(self.overflow) and len(replay_sources) == len(
            self.overflow[0].events
        )

        primary_accept_sources = {
            source
            for source in arrival_by_source
            if source not in overflow_sources_pre
            and source not in replay_sources
            and primary_can_push[source]
        }
        spill_sources = set(arrival_by_source) - primary_accept_sources
        overflow_can_push = len(self.overflow) < self.ov_depth or head_pop
        overflow_accept_sources = spill_sources if spill_sources and overflow_can_push else set()
        overrun_sources = spill_sources if spill_sources and not overflow_can_push else set()
        overrun_cause = (
            "SHARED_OVERFLOW_FULL_WITHOUT_COMPLETE_HEAD_POP"
            if overrun_sources
            else None
        )

        primary_accept_mask = sum(1 << source for source in primary_accept_sources)
        overflow_accept_mask = sum(1 << source for source in overflow_accept_sources)
        overrun_mask = sum(1 << source for source in overrun_sources)
        _require(
            offered_mask
            == (primary_accept_mask | overflow_accept_mask | overrun_mask),
            "leaf occurrence outcomes do not partition the input beat",
        )
        _require(
            not (
                (primary_accept_mask & overflow_accept_mask)
                or (primary_accept_mask & overrun_mask)
                or (overflow_accept_mask & overrun_mask)
            ),
            "leaf occurrence outcome classes overlap",
        )

        new_packets: list[PacketEnvelope] = []
        for lane, load in enumerate(lane_loads):
            if load is None:
                if old_lanes[lane] is None or lane_ready[lane]:
                    self.lanes[lane] = None
            else:
                row, events = load
                packet = self._make_packet(lane, row, events, cycle)
                self.lanes[lane] = packet
                new_packets.append(packet)
        for source in primary_pop_sources:
            self.primary[source].popleft()

        for source, event in replay_events.items():
            self.primary[source].append(event)
        if self.overflow:
            for source in replay_sources:
                del self.overflow[0].events[source]
            if not self.overflow[0].events:
                self.overflow.popleft()

        for source in primary_accept_sources:
            event = arrival_by_source[source]
            self.primary[source].append(event)
            self.expected_source_order[source].append(event.event_id)
        if overflow_accept_sources:
            events = {
                source: arrival_by_source[source]
                for source in overflow_accept_sources
            }
            self.overflow.append(OverflowBatch(next(iter(common_tags)), events))
            for source, event in events.items():
                self.expected_source_order[source].append(event.event_id)

        for source in replay_sources:
            self.overflow_source_count_oracle[source] -= 1
        for source in overflow_accept_sources:
            self.overflow_source_count_oracle[source] += 1
        self._check_overflow_source_oracle()
        for source, count in enumerate(self.overflow_source_count_oracle):
            self.overflow_source_high_water[source] = max(
                self.overflow_source_high_water[source], count
            )

        self.accepted_primary_events += len(primary_accept_sources)
        self.accepted_overflow_events += len(overflow_accept_sources)
        self.overrun_events += len(overrun_sources)

        if 2 in loaded_rows:
            self.center_last_row = 1
        elif 1 in loaded_rows:
            self.center_last_row = 0
        if 3 in loaded_rows:
            self.periph_last_row = 1
        elif 0 in loaded_rows:
            self.periph_last_row = 0

        for lane, old_packet in enumerate(old_lanes):
            if old_packet is not None and not lane_ready[lane]:
                _require(self.lanes[lane] == old_packet,
                         "leaf held-lane payload changed while stalled")
                self.stall_stability_checks += 1

        for queue in self.primary:
            _require(len(queue) <= PRIMARY_DEPTH, "primary FIFO exceeded depth two")
        _require(len(self.overflow) <= self.ov_depth,
                 "shared overflow exceeded configured batch depth")
        resident = len(self.resident_event_ids())
        _require(resident <= self.finite_event_bound,
                 "leaf exceeded its finite ownership bound")
        self.resident_high_water = max(self.resident_high_water, resident)
        self.overflow_batch_high_water = max(
            self.overflow_batch_high_water, len(self.overflow)
        )
        return LeafStepReceipt(
            tile_id=self.tile_id,
            offered_mask=offered_mask,
            primary_accept_mask=primary_accept_mask,
            overflow_accept_mask=overflow_accept_mask,
            overrun_mask=overrun_mask,
            overrun_cause=overrun_cause,
            transferred_packets=transferred,
            loaded_packets=tuple(new_packets),
        )


class Integrated8x8Model:
    """Four finite leaves connected directly to one fan-in-8 merge root."""

    def __init__(self, ov_depth: int = 2) -> None:
        self.topology = HierarchyTopology.wrapper_8x8(8)
        self.leaves = {
            tile_id: ProductionLeaf(tile_id, ov_depth)
            for tile_id in (0, 1, 60, 61)
        }
        self.root = MergeNode(self.topology.stages[0][0])
        self.cycle = 0
        self.generated: dict[int, Occurrence] = {}
        self.event_tile_ids: dict[int, int] = {}
        self.accepted_ids: set[int] = set()
        self.dropped_ids: set[int] = set()
        self.delivered_event_ids: set[int] = set()
        self.created_packets: dict[int, PacketEnvelope] = {}
        self.delivered_packets: dict[int, PacketEnvelope] = {}
        self.delivery_cycle_by_event: dict[int, int] = {}
        self.root_stall_checks = 0
        self.root_stalled_lane_cycles = [0, 0]
        self.root_delivered_packets = [0, 0]
        self.resident_high_water = 0
        self.merge_event_high_water = 0
        self.conservation_checks = 0

    def _leaf_inputs(self) -> tuple[PacketEnvelope | None, ...]:
        packets: list[PacketEnvelope | None] = []
        for stream in self.topology.leaf_stream_ids:
            tile_id = self.topology.stream_tile_ids[stream]
            lane = int(stream[-1])
            packets.append(self.leaves[tile_id].lanes[lane])
        return tuple(packets)

    def _resident_event_ids(self) -> list[int]:
        resident = [
            event_id
            for leaf in self.leaves.values()
            for event_id in leaf.resident_event_ids()
        ]
        resident.extend(
            event_id
            for queue in self.root.fifos
            for packet in queue
            for event_id in packet.event_ids
            if event_id is not None
        )
        return resident

    def _check_conservation(self) -> None:
        resident = self._resident_event_ids()
        _require(len(resident) == len(set(resident)), "event has duplicate ownership")
        terms = set(resident) | self.dropped_ids | self.delivered_event_ids
        _require(len(terms) == len(resident) + len(self.dropped_ids)
                 + len(self.delivered_event_ids),
                 "resident/drop/retired event classes overlap")
        _require(terms == set(self.generated),
                 "generated != retired + drop + resident")
        _require(self.accepted_ids == set(self.generated) - self.dropped_ids,
                 "accepted set does not equal generated minus overrun")

        owned_packets = [
            packet
            for leaf in self.leaves.values()
            for packet in leaf.lanes
            if packet is not None
        ]
        owned_packets.extend(packet for queue in self.root.fifos for packet in queue)
        owned_packets.extend(self.delivered_packets.values())
        packet_ids = [packet.packet_id for packet in owned_packets]
        _require(len(packet_ids) == len(set(packet_ids)),
                 "row packet has duplicate ownership")
        _require(set(packet_ids) == set(self.created_packets),
                 "created row packet was lost or fabricated")
        for packet in self.created_packets.values():
            for column, event_id in enumerate(packet.event_ids):
                selected = bool(packet.payload.column_mask & (1 << column))
                _require(selected == (event_id is not None),
                         "packet event identity does not match column mask")
                if event_id is None:
                    continue
                _require(event_id in self.accepted_ids,
                         "packet contains an event not accepted by its leaf")
                event = self.generated[event_id]
                _require(self.event_tile_ids[event_id] == packet.payload.tile_id,
                         "packet changed event tile ownership")
                _require(event.source // COLS_PER_ROW == packet.payload.local_row,
                         "packet changed event local row")
                _require(event.source % COLS_PER_ROW == column,
                         "packet changed event local column")
                _require(
                    bool(packet.payload.polarity_mask & (1 << column))
                    == bool(event.polarity),
                    "packet changed event polarity",
                )
                _require(packet.payload.column_tags[column] == event.tag,
                         "packet changed event occurrence tag")
        self.resident_high_water = max(self.resident_high_water, len(resident))
        merge_resident_events = sum(
            packet.payload.event_count for queue in self.root.fifos for packet in queue
        )
        self.merge_event_high_water = max(
            self.merge_event_high_water, merge_resident_events
        )
        self.conservation_checks += 1

    def step(
        self,
        arrivals: Mapping[int, Sequence[Occurrence]],
        root_ready: tuple[bool, bool],
    ) -> tuple[LeafStepReceipt, ...]:
        _require(set(arrivals).issubset(self.leaves), "arrival targeted unknown leaf")
        _require(len(root_ready) == 2 and all(isinstance(value, bool) for value in root_ready),
                 "root_ready must be two booleans")
        for tile_id, events in arrivals.items():
            for event in events:
                _require(event.event_id not in self.generated,
                         "duplicate generated event identity")
                _require(event.occurrence_cycle == self.cycle,
                         "generated event cycle mismatch")
                self.generated[event.event_id] = event
                self.event_tile_ids[event.event_id] = tile_id

        leaf_inputs = self._leaf_inputs()
        decision = self.root.decide(leaf_inputs)
        root_heads = self.root.output_heads()
        for lane, packet in enumerate(root_heads):
            if packet is None:
                continue
            if root_ready[lane]:
                _require(packet.packet_id not in self.delivered_packets,
                         "root retired one row packet twice")
                self.delivered_packets[packet.packet_id] = packet
                self.root_delivered_packets[lane] += 1
                for event_id in packet.event_ids:
                    if event_id is not None:
                        _require(event_id not in self.delivered_event_ids,
                                 "root retired one event twice")
                        self.delivered_event_ids.add(event_id)
                        self.delivery_cycle_by_event[event_id] = self.cycle
            else:
                self.root_stalled_lane_cycles[lane] += 1

        ready_by_stream = {
            stream: decision.input_ready[port]
            for port, stream in enumerate(self.topology.stages[0][0].input_stream_ids)
            if stream is not None
        }
        receipts: list[LeafStepReceipt] = []
        transferred_packets: list[PacketEnvelope] = []
        for leaf in self.leaves.values():
            lane_ready = tuple(ready_by_stream[stream] for stream in leaf.stream_ids)
            receipt = leaf.transition(
                arrivals.get(leaf.tile_id, ()), lane_ready, self.cycle
            )
            receipts.append(receipt)
            transferred_packets.extend(receipt.transferred_packets)
            for packet in receipt.loaded_packets:
                _require(packet.packet_id not in self.created_packets,
                         "duplicate row-packet identity")
                self.created_packets[packet.packet_id] = packet
            accepted_mask = receipt.accepted_mask
            for event in arrivals.get(leaf.tile_id, ()):
                if accepted_mask & (1 << event.source):
                    self.accepted_ids.add(event.event_id)
                else:
                    _require(receipt.overrun_mask & (1 << event.source),
                             "unaccepted occurrence lacks overrun")
                    self.dropped_ids.add(event.event_id)

        pushed_packets = [packet for packet in decision.pushes if packet is not None]
        _require(
            sorted(packet.packet_id for packet in transferred_packets)
            == sorted(packet.packet_id for packet in pushed_packets),
            "leaf valid/ready transfers do not match root admissions",
        )
        self.root.commit(decision, root_ready)
        new_root_heads = self.root.output_heads()
        for lane, old_packet in enumerate(root_heads):
            if old_packet is not None and not root_ready[lane]:
                _require(new_root_heads[lane] == old_packet,
                         "root output payload changed while stalled")
                self.root_stall_checks += 1

        self._check_conservation()
        self.cycle += 1
        return tuple(receipts)

    def idle(self) -> bool:
        return all(leaf.idle() for leaf in self.leaves.values()) and all(
            not queue for queue in self.root.fifos
        )

    def result(self, stimulus_cycles: int, drain_bound: int) -> dict[str, object]:
        _require(self.idle(), "integrated model result requires complete drain")
        self._check_conservation()
        generated = len(self.generated)
        accepted = len(self.accepted_ids)
        dropped = len(self.dropped_ids)
        retired = len(self.delivered_event_ids)
        resident = len(self._resident_event_ids())
        _require(generated == retired + dropped + resident,
                 "final generated=retired+drop+resident failed")
        _require(accepted == retired, "accepted events did not fully drain")
        _require(
            all(not queue for leaf in self.leaves.values()
                for queue in leaf.expected_source_order),
            "accepted per-source ordering oracle did not fully drain",
        )
        primary_accepted = sum(
            leaf.accepted_primary_events for leaf in self.leaves.values()
        )
        overflow_accepted = sum(
            leaf.accepted_overflow_events for leaf in self.leaves.values()
        )
        latency = [
            self.delivery_cycle_by_event[event_id]
            - self.generated[event_id].occurrence_cycle
            for event_id in self.delivered_event_ids
        ]
        drain_cycles = self.cycle - stimulus_cycles
        _require(drain_cycles <= drain_bound, "integrated drain exceeded bound")
        return {
            "schema": INTEGRATED_SCHEMA,
            "status": INTEGRATED_STATUS,
            "claim_scope": {
                "classification": "PYTHON_INTEGRATED_REFERENCE_MODEL_ONLY",
                "rtl_status": RTL_STATUS,
                "physical_status": PHYSICAL_STATUS,
            },
            "configuration": {
                "geometry": "8x8",
                "leaf_count": 4,
                "sources_per_leaf": SOURCES_PER_LEAF,
                "primary_depth_per_source": PRIMARY_DEPTH,
                "overflow_batch_depth_per_leaf": next(iter(self.leaves.values())).ov_depth,
                "leaf_input_semantics": "ONE_CYCLE_OCCURRENCE_NO_RETRY",
                "root_merge_fan_in": 8,
                "root_lanes": 2,
            },
            "conservation": {
                "generated_events": generated,
                "accepted_events": accepted,
                "accepted_primary_events": primary_accepted,
                "accepted_overflow_events": overflow_accepted,
                "overrun_dropped_events": dropped,
                "root_retired_events": retired,
                "resident_events": resident,
                "generated_equals_retired_plus_drop_plus_resident": True,
                "accepted_equals_root_retired_after_drain": True,
                "each_occurrence_has_one_same_edge_outcome": True,
                "checks_performed": self.conservation_checks,
            },
            "leaf_admission": {
                str(tile_id): {
                    "generated_events": leaf.generated_events,
                    "accepted_primary_events": leaf.accepted_primary_events,
                    "accepted_overflow_events": leaf.accepted_overflow_events,
                    "overrun_dropped_events": leaf.overrun_events,
                    "egress_transferred_events": leaf.egress_transfer_events,
                }
                for tile_id, leaf in self.leaves.items()
            },
            "finite_ownership": {
                "per_leaf_event_bound": next(iter(self.leaves.values())).finite_event_bound,
                "per_leaf_resident_high_water": {
                    str(tile_id): leaf.resident_high_water
                    for tile_id, leaf in self.leaves.items()
                },
                "per_leaf_overflow_batch_high_water": {
                    str(tile_id): leaf.overflow_batch_high_water
                    for tile_id, leaf in self.leaves.items()
                },
                "per_leaf_max_source_overflow_high_water": {
                    str(tile_id): max(leaf.overflow_source_high_water, default=0)
                    for tile_id, leaf in self.leaves.items()
                },
                "per_source_overflow_count_projection_verified": True,
                "merge_event_high_water": self.merge_event_high_water,
                "system_resident_event_high_water": self.resident_high_water,
                "unbounded_preleaf_queue": False,
            },
            "backpressure": {
                "leaf_held_lane_stability_checks": sum(
                    leaf.stall_stability_checks for leaf in self.leaves.values()
                ),
                "root_stability_checks": self.root_stall_checks,
                "root_stalled_valid_cycles_per_lane": list(
                    self.root_stalled_lane_cycles
                ),
            },
            "ordering": {
                "accepted_per_source_leaf_packetization_order_verified": True,
                "root_cross_lane_total_order_guaranteed": False,
            },
            "root": {
                "retired_packets_per_lane": list(self.root_delivered_packets),
                "retired_packet_count": len(self.delivered_packets),
                "event_latency_cycles": {
                    "minimum": min(latency, default=0),
                    "maximum": max(latency, default=0),
                },
            },
            "cycles": {
                "stimulus_cycles": stimulus_cycles,
                "total_cycles": self.cycle,
                "drain_cycles": drain_cycles,
                "drain_bound": drain_bound,
            },
        }


def dense_occurrence_schedule(
    cycles: int,
    *,
    sources: Sequence[int] = tuple(range(SOURCES_PER_LEAF)),
) -> dict[int, dict[int, tuple[Occurrence, ...]]]:
    """Generate deterministic one-cycle beats without any retry storage."""

    _require(cycles > 0, "cycles must be positive")
    _require(len(sources) == len(set(sources)), "sources must be unique")
    _require(all(0 <= source < SOURCES_PER_LEAF for source in sources),
             "source outside leaf")
    schedule: dict[int, dict[int, tuple[Occurrence, ...]]] = {}
    event_id = 0
    for cycle in range(cycles):
        by_leaf: dict[int, tuple[Occurrence, ...]] = {}
        for leaf_index, tile_id in enumerate((0, 1, 60, 61)):
            by_leaf[tile_id] = tuple(
                Occurrence(
                    event_id=event_id + offset,
                    occurrence_cycle=cycle,
                    source=source,
                    polarity=(cycle + leaf_index + source) & 1,
                    tag=cycle & 0xFFFF,
                )
                for offset, source in enumerate(sources)
            )
            event_id += len(sources)
        schedule[cycle] = by_leaf
    return schedule


def run_integrated_schedule(
    schedule: Mapping[int, Mapping[int, Sequence[Occurrence]]],
    *,
    stimulus_cycles: int,
    ov_depth: int = 2,
    root_ready_pattern: str = "STALL_ALL",
) -> dict[str, object]:
    _require(stimulus_cycles > 0, "stimulus_cycles must be positive")
    _require(
        all(isinstance(cycle, int) and not isinstance(cycle, bool)
            and 0 <= cycle < stimulus_cycles for cycle in schedule),
        "schedule contains an occurrence outside the stimulus interval",
    )
    model = Integrated8x8Model(ov_depth)
    drain_bound = sum(
        len(events) for by_leaf in schedule.values() for events in by_leaf.values()
    ) + 256
    while model.cycle < stimulus_cycles + drain_bound:
        if model.cycle < stimulus_cycles:
            if root_ready_pattern == "STALL_ALL":
                ready = (False, False)
            elif root_ready_pattern == "INDEPENDENT":
                ready = (
                    model.cycle >= 8 and model.cycle % 4 != 0,
                    model.cycle >= 12 and model.cycle % 5 not in (0, 1),
                )
            else:
                raise ValueError("unknown root_ready_pattern")
        else:
            ready = (True, True)
        model.step(schedule.get(model.cycle, {}), ready)
        if model.cycle >= stimulus_cycles and model.idle():
            break
    _require(model.idle(), "integrated model did not drain")
    result = model.result(stimulus_cycles, drain_bound)
    result["backpressure"]["root_ready_pattern"] = root_ready_pattern
    return result


def run_sustained_overload() -> dict[str, object]:
    cycles = 64
    return run_integrated_schedule(
        dense_occurrence_schedule(cycles),
        stimulus_cycles=cycles,
        ov_depth=2,
        root_ready_pattern="STALL_ALL",
    )


def run_independent_stalls() -> dict[str, object]:
    cycles = 48
    return run_integrated_schedule(
        dense_occurrence_schedule(cycles, sources=(0, 1, 4, 5, 8, 9, 12, 13)),
        stimulus_cycles=cycles,
        ov_depth=3,
        root_ready_pattern="INDEPENDENT",
    )


__all__ = [
    "INTEGRATED_SCHEMA",
    "INTEGRATED_STATUS",
    "Integrated8x8Model",
    "LeafStepReceipt",
    "Occurrence",
    "OverflowBatch",
    "ProductionLeaf",
    "dense_occurrence_schedule",
    "run_independent_stalls",
    "run_integrated_schedule",
    "run_sustained_overload",
]
