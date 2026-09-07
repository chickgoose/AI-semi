"""Event-driven integrated leaf/hierarchy loss assay for UZH events.

This standard-library reference does not modify or invoke production RTL. It
models the integrated 4x4 depth-two leaf, arrival-cycle batch overflow, and the
fixed fan-in-eight merge hierarchy. Empty hardware cycles are skipped only
when the integrated path and direct-sink counterfactual are both empty.
"""

from __future__ import annotations

import hashlib
import re
from collections import deque
from dataclasses import dataclass, field
from typing import Deque

from benchmarks.redred_cluster2_scale240.uzh_adapter import (
    AdaptedEvent,
    AdapterConfig,
    build_manifest as build_adapter_manifest,
    canonical_json_bytes,
    scan_events,
)


RESULT_SCHEMA = "redred.cluster2_scale240.uzh_loss_assay_result/v1"
ABLATION_RESULT_SCHEMA = (
    "redred.cluster2_scale240.uzh_loss_assay_ablation_comparison/v1"
)
MANIFEST_SCHEMA = "redred.cluster2_scale240.uzh_loss_assay_manifest/v1"
STATUS = "PASS_FIXTURE_ASSAY_REFERENCE_ONLY"
ABLATION_STATUS = "PASS_PAIRED_ABLATION_REFERENCE_ONLY"
SUPPORTED_CLOCK_PERIODS_PS = (10_000, 20_000, 100_000, 1_000_000)
SUPPORTED_OV_DEPTHS = (2, 4, 8)
PRIMARY_DEPTH = 2
TAG_WIDTH = 16
SOURCES_PER_LEAF = 16
LEAF_COUNT = 2700
LEAF_LANES = 2
LEAF_STREAM_COUNT = LEAF_COUNT * LEAF_LANES
MERGE_INPUT_COUNT = 8
MERGE_FIFO_DEPTH = 2
MAX_DRAIN_CYCLES = 1_000_000
FIXED_TEST_SEED = 0x240180A5
NO_SHARED_FULL_POP_SEMANTICS = (
    "ONLY_SAME_EDGE_PRIMARY_TO_HOLDING_LANE_LOAD_GIVES_CREDIT;"
    "OLD_BACK_IS_PRESERVED_BEFORE_NEW_TAIL"
)
_SHA256_RE = re.compile(r"[0-9a-f]{64}\Z")
_DISPOSITION_HASH_PARTS = {
    (True, True): (
        "ACCEPTED_BOTH",
        b'{"actual_accepted":true,"disposition":"ACCEPTED_BOTH",'
        b'"model_event_id":',
        b',"shadow_accepted":true,"source_event_id":',
    ),
    (False, False): (
        "LEAF_BATCH_FULL",
        b'{"actual_accepted":false,"disposition":"LEAF_BATCH_FULL",'
        b'"model_event_id":',
        b',"shadow_accepted":false,"source_event_id":',
    ),
    (False, True): (
        "HIERARCHY_BACKPRESSURE_LOSS",
        b'{"actual_accepted":false,"disposition":"HIERARCHY_BACKPRESSURE_LOSS",'
        b'"model_event_id":',
        b',"shadow_accepted":true,"source_event_id":',
    ),
    (True, False): (
        "ACTUAL_ACCEPT_SHADOW_DROP_DIAGNOSTIC",
        b'{"actual_accepted":true,"disposition":"ACTUAL_ACCEPT_SHADOW_DROP_DIAGNOSTIC",'
        b'"model_event_id":',
        b',"shadow_accepted":false,"source_event_id":',
    ),
}


class AssayError(ValueError):
    """Raised when configuration, source, or a model invariant fails."""


@dataclass(frozen=True, slots=True)
class AssayConfig:
    clock_period_ps: int
    ov_depth_batches: int
    tag_width: int = TAG_WIDTH
    max_drain_cycles: int = MAX_DRAIN_CYCLES

    def __post_init__(self) -> None:
        if (
            isinstance(self.clock_period_ps, bool)
            or self.clock_period_ps not in SUPPORTED_CLOCK_PERIODS_PS
        ):
            raise AssayError(
                f"clock_period_ps must be one of {SUPPORTED_CLOCK_PERIODS_PS}"
            )
        if (
            isinstance(self.ov_depth_batches, bool)
            or self.ov_depth_batches not in SUPPORTED_OV_DEPTHS
        ):
            raise AssayError(
                f"ov_depth_batches must be one of {SUPPORTED_OV_DEPTHS}"
            )
        if (
            isinstance(self.tag_width, bool)
            or not isinstance(self.tag_width, int)
            or not 1 <= self.tag_width <= 64
        ):
            raise AssayError("tag_width must be an integer in 1..64")
        if (
            isinstance(self.max_drain_cycles, bool)
            or not isinstance(self.max_drain_cycles, int)
            or self.max_drain_cycles <= 0
        ):
            raise AssayError("max_drain_cycles must be a positive integer")


@dataclass(frozen=True, slots=True)
class LeafArchitecture:
    variant_id: str
    shared_batch_overflow: bool
    overflow_depth_batches: int
    relationship: str

    def __post_init__(self) -> None:
        if self.shared_batch_overflow:
            if self.overflow_depth_batches not in SUPPORTED_OV_DEPTHS:
                raise AssayError("shared-batch architecture depth is not supported")
        elif self.overflow_depth_batches != 0:
            raise AssayError("no-shared architecture must have overflow depth zero")


def _batch_architecture(depth: int) -> LeafArchitecture:
    return LeafArchitecture(
        variant_id=f"D2_BATCH_OV{depth}",
        shared_batch_overflow=True,
        overflow_depth_batches=depth,
        relationship="PRODUCTION_LEAF_REFERENCE_MODEL",
    )


D2_NO_SHARED_ABLATION = LeafArchitecture(
    variant_id="D2_NO_SHARED_ABLATION",
    shared_batch_overflow=False,
    overflow_depth_batches=0,
    relationship=(
        "ARCHITECTURAL_ABLATION_WITH_REQUIRED_READY_VALID_HOLDING_AND_TILE_ID_"
        "NOT_BYTE_IDENTICAL_ORIGINAL_RTL"
    ),
)
D2_BATCH_OV4 = _batch_architecture(4)


@dataclass(frozen=True, slots=True)
class Packet:
    packet_id: int
    tile_id: int
    row: int
    events: tuple[AdaptedEvent, ...]

    @property
    def event_count(self) -> int:
        return len(self.events)


@dataclass(slots=True)
class Batch:
    arrival_cycle: int
    tag: int
    events: dict[int, AdaptedEvent]


@dataclass(slots=True)
class LeafState:
    primary: list[Deque[AdaptedEvent]] = field(
        default_factory=lambda: [deque() for _ in range(SOURCES_PER_LEAF)]
    )
    overflow: Deque[Batch] = field(default_factory=deque)
    lanes: list[Packet | None] = field(default_factory=lambda: [None, None])
    center_last_row: int = 1
    periph_last_row: int = 1
    accounted_resident_events: int = 0
    accounting_initialized: bool = False

    def empty(self) -> bool:
        return (
            not any(self.primary)
            and not self.overflow
            and all(lane is None for lane in self.lanes)
        )

    def resident_events(self) -> int:
        return (
            sum(len(queue) for queue in self.primary)
            + sum(len(batch.events) for batch in self.overflow)
            + sum(packet.event_count for packet in self.lanes if packet is not None)
        )


class LeafArray:
    """Sparse active data with persistent per-leaf scheduler history."""

    def __init__(
        self,
        config: AssayConfig,
        *,
        direct_sink: bool,
        architecture: LeafArchitecture | None = None,
        reference_hot_path: bool = False,
    ) -> None:
        self.config = config
        self.architecture = architecture or _batch_architecture(
            config.ov_depth_batches
        )
        if (
            self.architecture.shared_batch_overflow
            and self.architecture.overflow_depth_batches
            != config.ov_depth_batches
        ):
            raise AssayError(
                "shared-batch architecture depth and assay config differ"
            )
        self.direct_sink = direct_sink
        self.reference_hot_path = reference_hot_path
        self.states: dict[int, LeafState] = {}
        self.nonempty: set[int] = set()
        self.resident_event_count = 0
        self.packet_sequence = 0
        self.accepted = self.dropped = 0
        self.primary_accepted = self.overflow_accepted = 0
        self.direct_retired = 0
        self.spill_candidate_events = 0
        self.batches_created = self.batches_rejected = 0
        self.batches_completed = self.promoted_events = 0
        self.capacity_rejected_groups = 0
        self.blocked_valid_lane_cycles = self.blocked_packet_event_cycles = 0
        self.max_nonempty_leaves = self.max_primary_per_source = 0
        self.max_primary_per_leaf = self.max_overflow_batches_per_leaf = 0
        self.max_overflow_events_per_leaf = self.max_held_events_per_leaf = 0
        self.max_total_events_per_leaf = 0
        self.batch_population_histogram = [0] * SOURCES_PER_LEAF
        self.rejected_batch_population_histogram = [0] * SOURCES_PER_LEAF
        self.last_accepted_source_event_id: dict[tuple[int, int], int] = {}
        self.accepted_order_checks = 0
        self.last_loaded_source_event_id: dict[tuple[int, int], int] = {}
        self.lane_load_order_checks = 0

    def empty(self) -> bool:
        return not self.nonempty

    def resident_events(self) -> int:
        if self.reference_hot_path:
            return self.scanned_resident_events()
        return self.resident_event_count

    def scanned_resident_events(self) -> int:
        return sum(
            self.states[tile].resident_events() for tile in self.nonempty
        )

    def audit_resident_accounting(self) -> None:
        scanned = self.scanned_resident_events()
        if scanned != self.resident_event_count:
            raise AssayError("leaf resident-event accounting diverged")

    def _update_high_water(self, state: LeafState) -> None:
        primary_lengths = [len(queue) for queue in state.primary]
        primary_total = sum(primary_lengths)
        overflow_events = sum(len(batch.events) for batch in state.overflow)
        held = sum(
            packet.event_count for packet in state.lanes if packet is not None
        )
        state_resident = primary_total + overflow_events + held
        if state_resident != state.accounted_resident_events:
            raise AssayError("leaf-state resident-event accounting diverged")
        self.max_primary_per_source = max(
            self.max_primary_per_source, max(primary_lengths)
        )
        self.max_primary_per_leaf = max(self.max_primary_per_leaf, primary_total)
        self.max_overflow_batches_per_leaf = max(
            self.max_overflow_batches_per_leaf, len(state.overflow)
        )
        self.max_overflow_events_per_leaf = max(
            self.max_overflow_events_per_leaf, overflow_events
        )
        self.max_held_events_per_leaf = max(
            self.max_held_events_per_leaf, held
        )
        self.max_total_events_per_leaf = max(
            self.max_total_events_per_leaf, state_resident
        )

    @staticmethod
    def _rows(
        state: LeafState, ready: tuple[bool, bool]
    ) -> tuple[int | None, int | None]:
        lane0 = state.lanes[0]
        lane1 = state.lanes[1]
        blocked0 = lane0.row if lane0 is not None and not ready[0] else -1
        blocked1 = lane1.row if lane1 is not None and not ready[1] else -1
        primary = state.primary
        requested = (
            bool(primary[0] or primary[1] or primary[2] or primary[3])
            and blocked0 != 0 and blocked1 != 0,
            bool(primary[4] or primary[5] or primary[6] or primary[7])
            and blocked0 != 1 and blocked1 != 1,
            bool(primary[8] or primary[9] or primary[10] or primary[11])
            and blocked0 != 2 and blocked1 != 2,
            bool(primary[12] or primary[13] or primary[14] or primary[15])
            and blocked0 != 3 and blocked1 != 3,
        )
        center_idle = not (requested[1] or requested[2])
        periph_idle = not (requested[0] or requested[3])
        steal_to_periph = center_idle and requested[0] and requested[3]
        steal_to_center = periph_idle and requested[1] and requested[2]
        center_pick = (
            (1 if state.center_last_row else 2)
            if requested[1] and requested[2]
            else 1 if requested[1] else 2
        )
        periph_pick = (
            (0 if state.periph_last_row else 3)
            if requested[0] and requested[3]
            else 0 if requested[0] else 3
        )
        lane0 = (
            1 if steal_to_center
            else center_pick if not center_idle
            else 0 if steal_to_periph
            else None
        )
        lane1 = (
            3 if steal_to_periph
            else periph_pick if not periph_idle
            else 2 if steal_to_center
            else None
        )
        return lane0, lane1

    def _step_leaf(
        self,
        cycle: int,
        tile_id: int,
        state: LeafState,
        ready: tuple[bool, bool],
        arrivals: list[AdaptedEvent],
    ) -> dict[int, bool]:
        if not state.accounting_initialized:
            initial_resident = state.resident_events()
            state.accounted_resident_events = initial_resident
            state.accounting_initialized = True
            self.resident_event_count += initial_resident
        if not self.architecture.shared_batch_overflow and state.overflow:
            raise AssayError("no-shared ablation contains overflow state")
        if arrivals and len({event.tag for event in arrivals}) != 1:
            raise AssayError("one leaf arrival cycle contains mixed tags")
        for event in arrivals:
            if (
                event.absolute_cycle != cycle
                or event.tile_id != tile_id
                or not 0 <= event.source < SOURCES_PER_LEAF
            ):
                raise AssayError("arrival does not match its leaf/cycle key")
        for lane, packet in enumerate(state.lanes):
            if packet is not None and not ready[lane]:
                self.blocked_valid_lane_cycles += 1
                self.blocked_packet_event_cycles += packet.event_count

        candidate_rows = self._rows(state, ready)
        loads: list[tuple[int, tuple[int, ...], Packet]] = []
        popped_sources_mask = 0
        for lane, row in enumerate(candidate_rows):
            if not (state.lanes[lane] is None or ready[lane]) or row is None:
                continue
            sources = tuple(
                row * 4 + column
                for column in range(4)
                if state.primary[row * 4 + column]
            )
            if not sources:
                continue
            packet = Packet(
                self.packet_sequence,
                tile_id,
                row,
                tuple(state.primary[source][0] for source in sources),
            )
            self.packet_sequence += 1
            loads.append((lane, sources, packet))
            for source in sources:
                popped_sources_mask |= 1 << source

        batched_before_mask = 0
        for batch in state.overflow:
            for source in batch.events:
                batched_before_mask |= 1 << source
        can_push_mask = 0
        for source, queue in enumerate(state.primary):
            if len(queue) < PRIMARY_DEPTH or popped_sources_mask & (1 << source):
                can_push_mask |= 1 << source
        replay: dict[int, AdaptedEvent] = {}
        if state.overflow:
            head = state.overflow[0]
            for source in sorted(tuple(head.events)):
                if can_push_mask & (1 << source):
                    replay[source] = head.events.pop(source)
            self.promoted_events += len(replay)
            if not head.events:
                state.overflow.popleft()
                self.batches_completed += 1

        direct: dict[int, AdaptedEvent] = {}
        spill: dict[int, AdaptedEvent] = {}
        for event in arrivals:
            if event.source in direct or event.source in spill:
                raise AssayError(
                    "adapter emitted more than one representable source per leaf cycle"
                )
            if (
                not batched_before_mask & (1 << event.source)
                and event.source not in replay
                and can_push_mask & (1 << event.source)
            ):
                direct[event.source] = event
            else:
                spill[event.source] = event

        accepted_spill = (
            self.architecture.shared_batch_overflow
            and bool(spill)
            and len(state.overflow)
            < self.architecture.overflow_depth_batches
        )
        admissions = {
            event.model_event_id: True for event in direct.values()
        }
        admissions.update({
            event.model_event_id: accepted_spill for event in spill.values()
        })
        if None in admissions:
            raise AssayError("representable arrival lacks model event ID")

        retired_from_leaf = 0
        for lane, old in enumerate(state.lanes):
            if old is not None and ready[lane]:
                retired_from_leaf += old.event_count
                if self.direct_sink:
                    self.direct_retired += old.event_count
        for _, sources, _ in loads:
            for source in sources:
                state.primary[source].popleft()
        for _, _, packet in loads:
            for event in packet.events:
                key = (event.tile_id, event.source)
                previous = self.last_loaded_source_event_id.get(key)
                if previous is not None and event.source_event_id <= previous:
                    raise AssayError("leaf physical-source order regressed")
                self.last_loaded_source_event_id[key] = event.source_event_id
                self.lane_load_order_checks += 1
        for source, event in replay.items():
            state.primary[source].append(event)
        for source, event in direct.items():
            state.primary[source].append(event)
        replacements = {lane: packet for lane, _, packet in loads}
        for lane in range(2):
            if state.lanes[lane] is None or ready[lane]:
                state.lanes[lane] = replacements.get(lane)

        loaded_rows = {packet.row for _, _, packet in loads}
        if 2 in loaded_rows:
            state.center_last_row = 1
        elif 1 in loaded_rows:
            state.center_last_row = 0
        if 3 in loaded_rows:
            state.periph_last_row = 1
        elif 0 in loaded_rows:
            state.periph_last_row = 0

        if accepted_spill:
            tags = {event.tag for event in spill.values()}
            if len(tags) != 1:
                raise AssayError("one leaf arrival cycle contains mixed tags")
            state.overflow.append(
                Batch(cycle, tags.pop(), dict(spill))
            )
            self.batches_created += 1
            self.batch_population_histogram[len(spill) - 1] += 1
        elif spill:
            self.capacity_rejected_groups += 1
            if self.architecture.shared_batch_overflow:
                self.batches_rejected += 1
            self.rejected_batch_population_histogram[len(spill) - 1] += 1

        accepted_count = len(direct) + (
            len(spill) if accepted_spill else 0
        )
        dropped_count = (
            len(spill) if spill and not accepted_spill else 0
        )
        self.accepted += accepted_count
        self.dropped += dropped_count
        self.primary_accepted += len(direct)
        self.overflow_accepted += (
            len(spill) if accepted_spill else 0
        )
        resident_delta = accepted_count - retired_from_leaf
        state.accounted_resident_events += resident_delta
        self.resident_event_count += resident_delta
        if (
            state.accounted_resident_events < 0
            or self.resident_event_count < 0
        ):
            raise AssayError("negative leaf resident-event accounting")
        self.spill_candidate_events += len(spill)
        for event in (*direct.values(), *(spill.values() if accepted_spill else ())):
            key = (event.tile_id, event.source)
            previous = self.last_accepted_source_event_id.get(key)
            if previous is not None and event.source_event_id <= previous:
                raise AssayError("accepted physical-source order regressed")
            self.last_accepted_source_event_id[key] = event.source_event_id
            self.accepted_order_checks += 1
        self._update_high_water(state)
        if any(len(queue) > PRIMARY_DEPTH for queue in state.primary):
            raise AssayError("primary depth exceeded")
        if (
            len(state.overflow)
            > self.architecture.overflow_depth_batches
        ):
            raise AssayError("overflow batch depth exceeded")
        if not self.architecture.shared_batch_overflow and state.overflow:
            raise AssayError("no-shared ablation retained overflow state")
        if any(not batch.events for batch in state.overflow):
            raise AssayError("empty overflow batch remained resident")
        return {int(key): value for key, value in admissions.items()}

    def step(
        self,
        cycle: int,
        ready_by_tile: dict[int, tuple[bool, bool]],
        arrivals_by_tile: dict[int, list[AdaptedEvent]],
    ) -> dict[int, bool]:
        admissions: dict[int, bool] = {}
        for tile_id in sorted(self.nonempty | set(arrivals_by_tile)):
            state = self.states.setdefault(tile_id, LeafState())
            ready = (
                (True, True)
                if self.direct_sink
                else ready_by_tile.get(tile_id, (False, False))
            )
            result = self._step_leaf(
                cycle,
                tile_id,
                state,
                ready,
                arrivals_by_tile.get(tile_id, []),
            )
            if admissions.keys() & result.keys():
                raise AssayError("duplicate admission identity")
            admissions.update(result)
            if state.empty():
                self.nonempty.discard(tile_id)
            else:
                self.nonempty.add(tile_id)
        self.max_nonempty_leaves = max(
            self.max_nonempty_leaves, len(self.nonempty)
        )
        return admissions

    def metrics(self) -> dict[str, object]:
        return {
            "architecture_relationship": self.architecture.relationship,
            "accepted_events": self.accepted,
            "batch_population_histogram_1_to_16":
                self.batch_population_histogram,
            "batches_completed": self.batches_completed,
            "batches_created": self.batches_created,
            "batches_rejected": self.batches_rejected,
            "blocked_packet_event_cycles":
                self.blocked_packet_event_cycles,
            "blocked_valid_lane_cycles":
                self.blocked_valid_lane_cycles,
            "capacity_rejected_groups": self.capacity_rejected_groups,
            "direct_sink": self.direct_sink,
            "dropped_events": self.dropped,
            "full_primary_pop_semantics": NO_SHARED_FULL_POP_SEMANTICS,
            "max_held_events_per_leaf": self.max_held_events_per_leaf,
            "max_nonempty_leaves": self.max_nonempty_leaves,
            "max_overflow_batches_per_leaf":
                self.max_overflow_batches_per_leaf,
            "max_overflow_events_per_leaf":
                self.max_overflow_events_per_leaf,
            "max_primary_events_per_leaf": self.max_primary_per_leaf,
            "max_primary_events_per_source": self.max_primary_per_source,
            "max_total_events_per_leaf": self.max_total_events_per_leaf,
            "overflow_accepted_events": self.overflow_accepted,
            "overflow_depth_batches":
                self.architecture.overflow_depth_batches,
            "primary_accepted_events": self.primary_accepted,
            "promoted_events": self.promoted_events,
            "rejected_batch_population_histogram_1_to_16":
                self.rejected_batch_population_histogram,
            "resident_events": self.resident_events(),
            "source_order_admission_checks": self.accepted_order_checks,
            "source_order_lane_load_checks": self.lane_load_order_checks,
            "spill_candidate_events": self.spill_candidate_events,
            "shared_batch_overflow":
                self.architecture.shared_batch_overflow,
            "variant_id": self.architecture.variant_id,
        }


@dataclass(slots=True)
class NodeState:
    fifos: tuple[Deque[Packet], Deque[Packet]] = field(
        default_factory=lambda: (deque(), deque())
    )
    rr: int = 0


@dataclass(frozen=True, slots=True)
class Node:
    node_id: int
    stage: int
    inputs: tuple[int | None, ...]
    outputs: tuple[int, int]


class MergeHierarchy:
    def __init__(self) -> None:
        self.nodes: list[Node] = []
        self.consumer: dict[int, tuple[int, int]] = {}
        self.stream_owner: dict[int, tuple[int, int]] = {}
        current = list(range(LEAF_STREAM_COUNT))
        next_stream = LEAF_STREAM_COUNT
        stage = 0
        self.stage_node_counts: list[int] = []
        while len(current) > LEAF_LANES:
            stage_outputs: list[int] = []
            count = 0
            for offset in range(0, len(current), MERGE_INPUT_COUNT):
                live = current[offset:offset + MERGE_INPUT_COUNT]
                inputs = tuple(
                    live + [None] * (MERGE_INPUT_COUNT - len(live))
                )
                node_id = len(self.nodes)
                outputs = (next_stream, next_stream + 1)
                next_stream += 2
                node = Node(node_id, stage, inputs, outputs)
                self.nodes.append(node)
                for port, stream in enumerate(inputs):
                    if stream is not None:
                        self.consumer[stream] = (node_id, port)
                for lane, stream in enumerate(outputs):
                    self.stream_owner[stream] = (node_id, lane)
                stage_outputs.extend(outputs)
                count += 1
            self.stage_node_counts.append(count)
            current = stage_outputs
            stage += 1
        self.root_streams = tuple(current)
        self.states: dict[int, NodeState] = {}
        self.nonempty_nodes: set[int] = set()
        self.resident_event_count = self.resident_packet_count = 0
        self.root_retired_events = self.root_retired_packets = 0
        self.input_blocked_valid_cycles = 0
        self.max_resident_events = self.max_resident_packets = 0
        self.max_active_nodes = self.max_lane_occupancy = 0
        self.stage_max_packets = [0] * len(self.stage_node_counts)
        self.retirement_hasher = hashlib.sha256()
        self.stalled_payloads: dict[int, Packet] = {}
        self.stall_payload_stability_checks = 0
        self.fifo_head_identity_checks = 0

    def empty(self) -> bool:
        return self.resident_packet_count == 0

    def _valid_payloads(self, leaves: LeafArray) -> dict[int, Packet]:
        result: dict[int, Packet] = {}
        for tile_id in leaves.nonempty:
            for lane, packet in enumerate(leaves.states[tile_id].lanes):
                if packet is not None:
                    result[tile_id * 2 + lane] = packet
        for node_id in self.nonempty_nodes:
            state = self.states[node_id]
            node = self.nodes[node_id]
            for lane in range(2):
                if state.fifos[lane]:
                    result[node.outputs[lane]] = state.fifos[lane][0]
        return result

    def step(
        self, cycle: int, leaves: LeafArray
    ) -> dict[int, tuple[bool, bool]]:
        valid = self._valid_payloads(leaves)
        for stream, prior_packet in tuple(self.stalled_payloads.items()):
            if valid.get(stream) is not prior_packet:
                raise AssayError("valid payload changed while stalled")
            self.stall_payload_stability_checks += 1
        valid_ports: dict[int, set[int]] = {}
        for stream in valid:
            destination = self.consumer.get(stream)
            if destination is not None:
                node_id, port = destination
                valid_ports.setdefault(node_id, set()).add(port)

        pushes: dict[int, list[tuple[int, int, Packet]]] = {}
        selected_streams: set[int] = set()
        for node_id in sorted(valid_ports):
            node = self.nodes[node_id]
            state = self.states.setdefault(node_id, NodeState())
            scan_start = state.rr
            for lane in range(2):
                if len(state.fifos[lane]) >= MERGE_FIFO_DEPTH:
                    continue
                chosen = None
                for offset in range(MERGE_INPUT_COUNT):
                    port = (scan_start + offset) % MERGE_INPUT_COUNT
                    stream = node.inputs[port]
                    if (
                        port in valid_ports[node_id]
                        and stream is not None
                        and stream not in selected_streams
                    ):
                        chosen = port
                        break
                if chosen is not None:
                    stream = node.inputs[chosen]
                    if stream is None:
                        raise AssertionError("selected inactive merge port")
                    selected_streams.add(stream)
                    pushes.setdefault(node_id, []).append(
                        (lane, stream, valid[stream])
                    )
                    scan_start = (chosen + 1) % MERGE_INPUT_COUNT
                    state.rr = scan_start

        ready_by_tile: dict[int, list[bool]] = {}
        for stream in selected_streams:
            if stream < LEAF_STREAM_COUNT:
                tile, lane = divmod(stream, 2)
                ready_by_tile.setdefault(tile, [False, False])[lane] = True

        pop_streams = {
            stream
            for stream in selected_streams
            if stream >= LEAF_STREAM_COUNT
        }
        root_retire: list[tuple[int, Packet]] = []
        for lane, stream in enumerate(self.root_streams):
            packet = valid.get(stream)
            if packet is not None:
                pop_streams.add(stream)
                root_retire.append((lane, packet))

        for stream in valid:
            if (
                stream not in selected_streams
                and stream not in self.root_streams
            ):
                self.input_blocked_valid_cycles += 1

        blocked_streams = {
            stream
            for stream in valid
            if stream not in selected_streams
            and stream not in self.root_streams
        }
        self.stalled_payloads = {
            stream: valid[stream] for stream in blocked_streams
        }

        for stream in sorted(pop_streams):
            node_id, lane = self.stream_owner[stream]
            popped = self.states[node_id].fifos[lane].popleft()
            if popped is not valid[stream]:
                raise AssayError(
                    "hierarchy FIFO head changed while stalled"
                )
            self.fifo_head_identity_checks += 1
            self.resident_packet_count -= 1
            self.resident_event_count -= popped.event_count

        for node_id in sorted(pushes):
            state = self.states[node_id]
            for lane, stream, packet in pushes[node_id]:
                state.fifos[lane].append(packet)
                self.resident_packet_count += 1
                self.resident_event_count += packet.event_count
            self.max_lane_occupancy = max(
                self.max_lane_occupancy,
                len(state.fifos[0]),
                len(state.fifos[1]),
            )

        for lane, packet in root_retire:
            self.root_retired_packets += 1
            self.root_retired_events += packet.event_count
            self.retirement_hasher.update(canonical_json_bytes({
                "cycle": cycle,
                "event_ids": [
                    event.model_event_id for event in packet.events
                ],
                "lane": lane,
                "packet_id": packet.packet_id,
                "row": packet.row,
                "tile_id": packet.tile_id,
            }))

        touched = self.nonempty_nodes | set(pushes)
        self.nonempty_nodes = {
            node_id
            for node_id in touched
            if self.states[node_id].fifos[0]
            or self.states[node_id].fifos[1]
        }
        stage_packets = [0] * len(self.stage_node_counts)
        for node_id in self.nonempty_nodes:
            state = self.states[node_id]
            stage_packets[self.nodes[node_id].stage] += (
                len(state.fifos[0]) + len(state.fifos[1])
            )
        self.stage_max_packets = [
            max(old, new)
            for old, new in zip(
                self.stage_max_packets, stage_packets
            )
        ]
        self.max_resident_packets = max(
            self.max_resident_packets, self.resident_packet_count
        )
        self.max_resident_events = max(
            self.max_resident_events, self.resident_event_count
        )
        self.max_active_nodes = max(
            self.max_active_nodes, len(self.nonempty_nodes)
        )
        if (
            self.resident_packet_count < 0
            or self.resident_event_count < 0
        ):
            raise AssayError("negative hierarchy occupancy")
        return {
            tile: (ready[0], ready[1])
            for tile, ready in ready_by_tile.items()
        }

    def metrics(self) -> dict[str, object]:
        return {
            "fanin": MERGE_INPUT_COUNT,
            "fifo_depth_per_lane": MERGE_FIFO_DEPTH,
            "hierarchy_transport_loss_events": 0,
            "input_blocked_valid_cycles":
                self.input_blocked_valid_cycles,
            "max_active_nodes": self.max_active_nodes,
            "max_fifo_lane_occupancy": self.max_lane_occupancy,
            "max_resident_events": self.max_resident_events,
            "max_resident_packets": self.max_resident_packets,
            "merge_node_count": len(self.nodes),
            "resident_events": self.resident_event_count,
            "resident_packets": self.resident_packet_count,
            "root_ready_policy": "BOTH_LANES_ALWAYS_READY",
            "root_retired_events": self.root_retired_events,
            "root_retired_packets": self.root_retired_packets,
            "fifo_head_identity_checks": self.fifo_head_identity_checks,
            "stall_payload_stability_checks":
                self.stall_payload_stability_checks,
            "stage_max_resident_packets": self.stage_max_packets,
            "stage_node_counts": self.stage_node_counts,
        }


class EventDrivenAssay:
    def __init__(
        self,
        config: AssayConfig,
        architecture: LeafArchitecture | None = None,
        *,
        _reference_hot_path: bool = False,
    ) -> None:
        self.config = config
        self.architecture = architecture or _batch_architecture(
            config.ov_depth_batches
        )
        self._reference_hot_path = _reference_hot_path
        self.actual = LeafArray(
            config,
            direct_sink=False,
            architecture=self.architecture,
            reference_hot_path=_reference_hot_path,
        )
        self.shadow = LeafArray(
            config,
            direct_sink=True,
            architecture=self.architecture,
            reference_hot_path=_reference_hot_path,
        )
        self.hierarchy = MergeHierarchy()
        self.pending_cycle: int | None = None
        self.pending_arrivals: list[AdaptedEvent] = []
        self.next_cycle: int | None = None
        self.cycles_stepped = self.arrival_cycles = 0
        self.empty_cycles_skipped = self.cycle_jump_count = 0
        self.max_cycle_jump = self.jump_precondition_checks = 0
        self.drain_cycles = 0
        self.leaf_batch_full = self.hierarchy_backpressure_loss = 0
        self.actual_accept_shadow_drop = self.both_accept = 0
        self.disposition_hasher = hashlib.sha256()
        self.max_current_cycle_arrivals = 0
        self.last_model_event_id: int | None = None
        self.last_representable_source_event_id: int | None = None

    def _globally_empty(self) -> bool:
        return (
            self.actual.empty()
            and self.shadow.empty()
            and self.hierarchy.empty()
        )

    @staticmethod
    def _arrivals_by_tile(
        arrivals: list[AdaptedEvent],
    ) -> dict[int, list[AdaptedEvent]]:
        result: dict[int, list[AdaptedEvent]] = {}
        for event in arrivals:
            if not event.representable or event.model_event_id is None:
                raise AssayError(
                    "only adapter-representable events may enter the assay"
                )
            result.setdefault(event.tile_id, []).append(event)
        return result

    def _step(self, cycle: int, arrivals: list[AdaptedEvent]) -> None:
        ready = self.hierarchy.step(cycle, self.actual)
        arrivals_by_tile = self._arrivals_by_tile(arrivals)
        actual = self.actual.step(cycle, ready, arrivals_by_tile)
        shadow = self.shadow.step(cycle, {}, arrivals_by_tile)
        if actual.keys() != shadow.keys():
            raise AssayError("actual/shadow admission identity mismatch")

        for event in arrivals:
            event_id = event.model_event_id
            if event_id is None:
                raise AssertionError("representable event lacks model ID")
            actual_ok, shadow_ok = actual[event_id], shadow[event_id]
            disposition, hash_prefix, hash_middle = _DISPOSITION_HASH_PARTS[
                (actual_ok, shadow_ok)
            ]
            if actual_ok and shadow_ok:
                self.both_accept += 1
            elif not actual_ok and not shadow_ok:
                self.leaf_batch_full += 1
            elif not actual_ok and shadow_ok:
                self.hierarchy_backpressure_loss += 1
            else:
                self.actual_accept_shadow_drop += 1
            if self._reference_hot_path:
                disposition_payload = canonical_json_bytes({
                    "actual_accepted": actual_ok,
                    "disposition": disposition,
                    "model_event_id": event_id,
                    "shadow_accepted": shadow_ok,
                    "source_event_id": event.source_event_id,
                })
            else:
                disposition_payload = b"".join((
                    hash_prefix,
                    str(event_id).encode("ascii"),
                    hash_middle,
                    str(event.source_event_id).encode("ascii"),
                    b"}\n",
                ))
            self.disposition_hasher.update(disposition_payload)

        self.cycles_stepped += 1
        if self.actual.accepted != (
            self.actual.resident_events()
            + self.hierarchy.resident_event_count
            + self.hierarchy.root_retired_events
        ):
            raise AssayError(
                "integrated accepted-event ownership conservation failed"
            )
        if self.shadow.accepted != (
            self.shadow.direct_retired
            + self.shadow.resident_events()
        ):
            raise AssayError(
                "direct-sink shadow ownership conservation failed"
            )

    def _advance_to(self, target_cycle: int) -> None:
        if self.next_cycle is None:
            self.next_cycle = target_cycle
            return
        if target_cycle < self.next_cycle:
            raise AssayError("arrival cycle moved backwards")
        while self.next_cycle < target_cycle:
            self.jump_precondition_checks += 1
            if self._globally_empty():
                skipped = target_cycle - self.next_cycle
                self.empty_cycles_skipped += skipped
                self.cycle_jump_count += 1
                self.max_cycle_jump = max(
                    self.max_cycle_jump, skipped
                )
                self.next_cycle = target_cycle
                break
            self._step(self.next_cycle, [])
            self.next_cycle += 1

    def _flush_pending(self) -> None:
        if self.pending_cycle is None:
            return
        self._advance_to(self.pending_cycle)
        self.max_current_cycle_arrivals = max(
            self.max_current_cycle_arrivals, len(self.pending_arrivals)
        )
        self._step(self.pending_cycle, self.pending_arrivals)
        self.arrival_cycles += 1
        self.next_cycle = self.pending_cycle + 1
        self.pending_cycle = None
        self.pending_arrivals = []

    def feed(self, event: AdaptedEvent) -> None:
        if not isinstance(event, AdaptedEvent):
            raise TypeError("event must be AdaptedEvent")
        if not event.representable:
            return
        if event.model_event_id is None:
            raise AssertionError("representable event lacks model ID")
        expected_model_id = (
            0 if self.last_model_event_id is None else self.last_model_event_id + 1
        )
        if event.model_event_id != expected_model_id:
            raise AssayError("representable model event IDs are not dense and ordered")
        if (
            self.last_representable_source_event_id is not None
            and event.source_event_id <= self.last_representable_source_event_id
        ):
            raise AssayError("representable source event IDs are not ordered")
        self.last_model_event_id = event.model_event_id
        self.last_representable_source_event_id = event.source_event_id
        if self.pending_cycle is None:
            self.pending_cycle = event.absolute_cycle
        elif event.absolute_cycle != self.pending_cycle:
            if event.absolute_cycle < self.pending_cycle:
                raise AssayError("adapter events moved backwards")
            self._flush_pending()
            self.pending_cycle = event.absolute_cycle
        self.pending_arrivals.append(event)

    def finish(self) -> None:
        self._flush_pending()
        if self.next_cycle is None:
            self.next_cycle = 0
        while not self._globally_empty():
            if self.drain_cycles >= self.config.max_drain_cycles:
                raise AssayError(
                    "finite queues did not drain within max_drain_cycles"
                )
            self._step(self.next_cycle, [])
            self.next_cycle += 1
            self.drain_cycles += 1
        self.actual.audit_resident_accounting()
        self.shadow.audit_resident_accounting()

    def event_driven_metrics(self) -> dict[str, object]:
        return {
            "arrival_cycles": self.arrival_cycles,
            "cycle_jump_count": self.cycle_jump_count,
            "cycles_stepped": self.cycles_stepped,
            "dense_cycle_history_allocated": False,
            "drain_cycles": self.drain_cycles,
            "empty_cycles_skipped": self.empty_cycles_skipped,
            "jump_allowed_only_when_all_finite_queues_empty": True,
            "jump_precondition_checks": self.jump_precondition_checks,
            "max_cycle_jump": self.max_cycle_jump,
            "max_current_cycle_arrivals": self.max_current_cycle_arrivals,
            "theoretical_max_current_cycle_arrivals": 43_200,
        }


def _rate(numerator: int, denominator: int) -> dict[str, int]:
    return {"denominator": denominator, "numerator": numerator}


def build_matrix_manifest(
    caller_locator: str, required_sha256: str
) -> dict[str, object]:
    if (
        not isinstance(caller_locator, str)
        or not caller_locator
        or "\x00" in caller_locator
    ):
        raise AssayError("caller_locator must be a nonempty caller-supplied path")
    if (
        not isinstance(required_sha256, str)
        or _SHA256_RE.fullmatch(required_sha256) is None
    ):
        raise AssayError("required_sha256 must be a lowercase SHA-256")
    cases = [
        {
            "case_id": f"CLK_{clock}PS_OV{depth}",
            "clock_period_ps": clock,
            "ov_depth_batches": depth,
        }
        for clock in SUPPORTED_CLOCK_PERIODS_PS
        for depth in SUPPORTED_OV_DEPTHS
    ]
    manifest: dict[str, object] = {
        "authorization": {
            "full_59_8s_trace": "HOLD_SUPERVISOR_DECISION_NOT_RUN"
        },
        "cases": cases,
        "case_count": len(cases),
        "case_order":
            "clock_period_ps ascending, then ov_depth_batches ascending",
        "claim_scope":
            "MEMORY_BOUNDED_PYTHON_REFERENCE_ASSAY_ONLY",
        "collision_policy": {
            "key": ["absolute_cycle", "x", "y"],
            "later_occurrence":
                "INPUT_REPRESENTATION_COLLISION",
            "winner": "first occurrence in source order",
        },
        "event_driven": {
            "cycle_jump_allowed_only_when":
                "integrated leaf, hierarchy, and direct-sink shadow all empty",
            "dense_cycle_history": False,
        },
        "hierarchy": {
            "fanin": 8,
            "fifo_depth_per_output_lane": 2,
            "root_ready_policy": "BOTH_LANES_ALWAYS_READY",
            "stage_node_counts": [675, 169, 43, 11, 3, 1],
        },
        "leaf": {
            "overflow_capacity_unit": "arrival-cycle batches",
            "primary_depth_per_source": 2,
            "sources": 16,
        },
        "loss_attribution": {
            "HIERARCHY_BACKPRESSURE_LOSS":
                "actual hierarchy-connected leaf rejects while direct-sink shadow accepts",
            "INPUT_REPRESENTATION_COLLISION":
                "later occurrence of one physical pixel in one hardware cycle",
            "LEAF_BATCH_FULL":
                "actual and direct-sink shadow both reject",
            "hierarchy_transport_loss":
                "forbidden; ready/valid-owned packet disappearance is a model failure",
            "shadow_divergence_diagnostic":
                "actual accepts while direct-sink shadow rejects is reported but is not actual loss",
        },
        "manifest_sha256_scope":
            "canonical JSON without manifest_sha256 field",
        "paired_ablation": {
            "case_count": len(SUPPORTED_CLOCK_PERIODS_PS),
            "case_order": "clock_period_ps ascending",
            "controlled_difference": "SHARED_BATCH_OVERFLOW_ONLY",
            "full_primary_pop_semantics": NO_SHARED_FULL_POP_SEMANTICS,
            "scale_adapter_disclosure": (
                "BOTH_VARIANTS_REQUIRE_READY_VALID_HOLDING_AND_TILE_ID;_"
                "NO_SHARED_IS_NOT_BYTE_IDENTICAL_ORIGINAL_RTL"
            ),
            "variants": [
                D2_NO_SHARED_ABLATION.variant_id,
                D2_BATCH_OV4.variant_id,
            ],
        },
        "schema": MANIFEST_SCHEMA,
        "source": {
            "caller_locator": caller_locator,
            "required_sha256": required_sha256,
        },
        "test_seed": FIXED_TEST_SEED,
    }
    manifest["manifest_sha256"] = hashlib.sha256(
        canonical_json_bytes(manifest)
    ).hexdigest()
    return manifest


def run_assay(
    adapter_config: AdapterConfig,
    assay_config: AssayConfig,
    *,
    _reference_hot_path: bool = False,
) -> dict[str, object]:
    if adapter_config.clock_period_ps != assay_config.clock_period_ps:
        raise AssayError("adapter and assay clock_period_ps differ")
    if adapter_config.tag_width != assay_config.tag_width:
        raise AssayError("adapter and assay tag_width differ")

    engine = EventDrivenAssay(
        assay_config, _reference_hot_path=_reference_hot_path
    )
    adapter_receipt = scan_events(
        adapter_config, event_sink=engine.feed
    )
    engine.finish()
    adapter_manifest = build_adapter_manifest(adapter_config)
    adapter_counts = adapter_receipt["metrics"]
    source = int(adapter_counts["source_count"])
    collision = int(
        adapter_counts["same_pixel_same_cycle_collision_count"]
    )
    representable = int(adapter_counts["representable_count"])
    actual_accepted = engine.actual.accepted
    actual_dropped = engine.actual.dropped
    leaf_full = engine.leaf_batch_full
    hierarchy_loss = engine.hierarchy_backpressure_loss
    end_leaf = engine.actual.resident_events()
    end_hierarchy = engine.hierarchy.resident_event_count
    retired = engine.hierarchy.root_retired_events

    if source != collision + representable:
        raise AssayError("source partition failed")
    if representable != actual_accepted + actual_dropped:
        raise AssayError("leaf admission partition failed")
    if actual_dropped != leaf_full + hierarchy_loss:
        raise AssayError("loss attribution partition failed")
    if actual_accepted != retired + end_leaf + end_hierarchy:
        raise AssayError("accepted ownership partition failed")
    if end_leaf or end_hierarchy:
        raise AssayError("finite drain ended with resident events")
    for label, leaves in (("actual", engine.actual), ("shadow", engine.shadow)):
        if leaves.batches_created != leaves.batches_completed:
            raise AssayError(f"{label} overflow batch completion failed")
        if leaves.overflow_accepted != leaves.promoted_events:
            raise AssayError(f"{label} overflow promotion conservation failed")
        if leaves.accepted != leaves.accepted_order_checks:
            raise AssayError(f"{label} accepted order coverage failed")
        if leaves.accepted != leaves.lane_load_order_checks:
            raise AssayError(f"{label} leaf source-order coverage failed")
    if engine.hierarchy.stalled_payloads:
        raise AssayError("stalled payload tracker remained live after drain")

    total_loss = collision + leaf_full + hierarchy_loss
    result: dict[str, object] = {
        "claims": {
            "fixture_assay": "PASS_REFERENCE_ONLY",
            "full_59_8s_trace":
                "HOLD_SUPERVISOR_DECISION_NOT_RUN",
            "physical": "NOT_EVALUATED",
            "production_loss_rate": "NOT_CLAIMED",
            "rtl": "NOT_EVALUATED",
        },
        "conservation": {
            "accepted_ownership":
                "actual_accepted=root_retired+end_leaf_resident+end_hierarchy_resident+hierarchy_transport_loss",
            "all_verified": True,
            "representable_partition":
                "representable=actual_accepted+leaf_batch_full+hierarchy_backpressure_loss",
            "source_partition": "source=collision+representable",
        },
        "counts": {
            "actual_leaf_accepted_events": actual_accepted,
            "actual_leaf_dropped_events": actual_dropped,
            "end_hierarchy_resident_events": end_hierarchy,
            "end_leaf_resident_events": end_leaf,
            "hierarchy_transport_loss_events": 0,
            "input_representation_collisions": collision,
            "representable_events": representable,
            "root_retired_events": retired,
            "source_occurrences": source,
        },
        "event_driven": engine.event_driven_metrics(),
        "hashes": {
            "adapter_classification_sha256":
                adapter_receipt["trace"]["classification_trace_sha256"],
            "representable_trace_sha256":
                adapter_receipt["trace"]["trace_sha256"],
            "root_retirement_sha256":
                engine.hierarchy.retirement_hasher.hexdigest(),
            "terminal_disposition_sha256":
                engine.disposition_hasher.hexdigest(),
        },
        "hierarchy": engine.hierarchy.metrics(),
        "leaf": {
            "actual": engine.actual.metrics(),
            "counterfactual": {
                "actual_accept_shadow_drop_events":
                    engine.actual_accept_shadow_drop,
                "both_accept_events": engine.both_accept,
                "direct_sink_shadow": engine.shadow.metrics(),
                "method":
                    "PER_EVENT_ALWAYS_READY_DIRECT_SINK_SHADOW",
            },
        },
        "loss": {
            "HIERARCHY_BACKPRESSURE_LOSS": {
                "definition":
                    "actual hierarchy-connected leaf rejected and direct-sink shadow accepted",
                "events": hierarchy_loss,
            },
            "INPUT_REPRESENTATION_COLLISION": {
                "definition":
                    "later occurrence of the same physical pixel in one hardware cycle",
                "events": collision,
            },
            "LEAF_BATCH_FULL": {
                "definition":
                    "actual hierarchy-connected leaf and direct-sink shadow both rejected",
                "events": leaf_full,
            },
        },
        "parameters": {
            "clock_period_ps": assay_config.clock_period_ps,
            "ov_depth_batches": assay_config.ov_depth_batches,
            "primary_depth": PRIMARY_DEPTH,
            "root_ready_policy": "BOTH_LANES_ALWAYS_READY",
            "tag_width": assay_config.tag_width,
        },
        "rates": {
            "hierarchy_backpressure_loss_per_representable":
                _rate(hierarchy_loss, representable),
            "input_collision_per_source": _rate(collision, source),
            "leaf_batch_full_per_representable":
                _rate(leaf_full, representable),
            "total_loss_per_source": _rate(total_loss, source),
        },
        "result_sha256_scope":
            "canonical JSON without result_sha256 field",
        "schema": RESULT_SCHEMA,
        "source": {
            "adapter_manifest_sha256":
                adapter_manifest["manifest_sha256"],
            "adapter_receipt_sha256":
                adapter_receipt["receipt_sha256"],
            "caller_locator": adapter_config.caller_locator,
            "required_sha256": adapter_config.required_sha256,
            "selection_mode":
                "BOUNDED_TIME_WINDOW"
                if adapter_config.bounded
                else "STREAMING_FULL_FILE",
            "window_end_exclusive": adapter_config.window_end,
            "window_start_inclusive": adapter_config.window_start,
        },
        "status": STATUS,
    }
    validate_result(result, require_hash=False)
    result["result_sha256"] = hashlib.sha256(
        canonical_json_bytes(result)
    ).hexdigest()
    validate_result(result)
    return result


def _verify_finished_engine(
    engine: EventDrivenAssay, representable: int
) -> None:
    actual_accepted = engine.actual.accepted
    actual_dropped = engine.actual.dropped
    if representable != actual_accepted + actual_dropped:
        raise AssayError("variant leaf admission partition failed")
    if actual_dropped != (
        engine.leaf_batch_full + engine.hierarchy_backpressure_loss
    ):
        raise AssayError("variant loss attribution partition failed")
    if actual_accepted != (
        engine.hierarchy.root_retired_events
        + engine.actual.resident_events()
        + engine.hierarchy.resident_event_count
    ):
        raise AssayError("variant accepted ownership partition failed")
    if engine.actual.resident_events() or engine.hierarchy.resident_event_count:
        raise AssayError("variant finite drain ended with resident events")
    for label, leaves in (("actual", engine.actual), ("shadow", engine.shadow)):
        if leaves.batches_created != leaves.batches_completed:
            raise AssayError(f"{label} variant overflow completion failed")
        if leaves.overflow_accepted != leaves.promoted_events:
            raise AssayError(f"{label} variant overflow promotion failed")
        if leaves.accepted != leaves.accepted_order_checks:
            raise AssayError(f"{label} variant accepted order coverage failed")
        if leaves.accepted != leaves.lane_load_order_checks:
            raise AssayError(f"{label} variant lane-load order coverage failed")
    if engine.hierarchy.stalled_payloads:
        raise AssayError("variant stalled payload tracker remained after drain")


def _ablation_variant_result(
    engine: EventDrivenAssay,
    *,
    source_occurrences: int,
    collision_events: int,
    representable_events: int,
) -> dict[str, object]:
    _verify_finished_engine(engine, representable_events)
    accepted = engine.actual.accepted
    capacity_full = engine.leaf_batch_full
    hierarchy_loss = engine.hierarchy_backpressure_loss
    root_retired = engine.hierarchy.root_retired_events
    total_loss = collision_events + capacity_full + hierarchy_loss
    architecture = engine.architecture
    return {
        "architecture": {
            "relationship": architecture.relationship,
            "shared_batch_overflow": architecture.shared_batch_overflow,
            "shared_batch_overflow_depth":
                architecture.overflow_depth_batches,
            "variant_id": architecture.variant_id,
        },
        "conservation": {
            "accepted_ownership":
                "accepted=root_retired+end_leaf_resident+end_hierarchy_resident+hierarchy_transport_loss",
            "all_verified": True,
            "representable_partition":
                "representable=accepted+leaf_capacity_full+hierarchy_backpressure_loss",
            "source_partition": "source=collision+representable",
        },
        "counts": {
            "actual_leaf_accepted_events": accepted,
            "actual_leaf_dropped_events": engine.actual.dropped,
            "end_hierarchy_resident_events":
                engine.hierarchy.resident_event_count,
            "end_leaf_resident_events": engine.actual.resident_events(),
            "hierarchy_transport_loss_events": 0,
            "input_representation_collisions": collision_events,
            "representable_events": representable_events,
            "root_retired_events": root_retired,
            "source_occurrences": source_occurrences,
        },
        "event_driven": engine.event_driven_metrics(),
        "hashes": {
            "root_retirement_sha256":
                engine.hierarchy.retirement_hasher.hexdigest(),
            "terminal_disposition_sha256":
                engine.disposition_hasher.hexdigest(),
        },
        "hierarchy": engine.hierarchy.metrics(),
        "leaf": {
            "actual": engine.actual.metrics(),
            "counterfactual": {
                "actual_accept_shadow_drop_events":
                    engine.actual_accept_shadow_drop,
                "both_accept_events": engine.both_accept,
                "direct_sink_shadow": engine.shadow.metrics(),
                "method": "SAME_VARIANT_ALWAYS_READY_DIRECT_SINK_SHADOW",
            },
        },
        "loss": {
            "HIERARCHY_BACKPRESSURE_LOSS": {
                "definition": (
                    "hierarchy-connected leaf rejected and its same-variant "
                    "always-ready shadow accepted"
                ),
                "events": hierarchy_loss,
            },
            "INPUT_REPRESENTATION_COLLISION": {
                "definition": (
                    "later occurrence of the same physical pixel in one "
                    "hardware cycle"
                ),
                "events": collision_events,
            },
            "LEAF_CAPACITY_FULL": {
                "definition": (
                    "hierarchy-connected leaf and its same-variant "
                    "always-ready shadow both rejected"
                ),
                "events": capacity_full,
            },
        },
        "rates": {
            "hierarchy_backpressure_loss_per_representable":
                _rate(hierarchy_loss, representable_events),
            "input_collision_per_source":
                _rate(collision_events, source_occurrences),
            "leaf_capacity_full_per_representable":
                _rate(capacity_full, representable_events),
            "total_loss_per_source":
                _rate(total_loss, source_occurrences),
        },
    }


def run_ablation_comparison(
    adapter_config: AdapterConfig,
    assay_config: AssayConfig,
    *,
    _reference_hot_path: bool = False,
) -> dict[str, object]:
    """Run the frozen D2 no-shared versus batch-OV4 paired assay.

    One authenticated adapter scan fans every representable occurrence into
    both finite engines.  The compared leaves differ only in shared-batch
    overflow; both retain the scale-required holding lanes and tile ID.
    """

    if assay_config.ov_depth_batches != 4:
        raise AssayError("paired ablation requires ov_depth_batches=4")
    if adapter_config.clock_period_ps != assay_config.clock_period_ps:
        raise AssayError("adapter and ablation clock_period_ps differ")
    if adapter_config.tag_width != assay_config.tag_width:
        raise AssayError("adapter and ablation tag_width differ")

    engines = {
        D2_NO_SHARED_ABLATION.variant_id:
            EventDrivenAssay(
                assay_config,
                D2_NO_SHARED_ABLATION,
                _reference_hot_path=_reference_hot_path,
            ),
        D2_BATCH_OV4.variant_id:
            EventDrivenAssay(
                assay_config,
                D2_BATCH_OV4,
                _reference_hot_path=_reference_hot_path,
            ),
    }

    def feed_both(event: AdaptedEvent) -> None:
        for engine in engines.values():
            engine.feed(event)

    adapter_receipt = scan_events(adapter_config, event_sink=feed_both)
    for engine in engines.values():
        engine.finish()
    adapter_manifest = build_adapter_manifest(adapter_config)
    adapter_counts = adapter_receipt["metrics"]
    source_occurrences = int(adapter_counts["source_count"])
    collision_events = int(
        adapter_counts["same_pixel_same_cycle_collision_count"]
    )
    representable_events = int(adapter_counts["representable_count"])
    if source_occurrences != collision_events + representable_events:
        raise AssayError("paired ablation source partition failed")

    variants = {
        variant_id: _ablation_variant_result(
            engine,
            source_occurrences=source_occurrences,
            collision_events=collision_events,
            representable_events=representable_events,
        )
        for variant_id, engine in engines.items()
    }
    no_shared = variants[D2_NO_SHARED_ABLATION.variant_id]
    batch = variants[D2_BATCH_OV4.variant_id]
    no_shared_loss = (
        no_shared["loss"]["LEAF_CAPACITY_FULL"]["events"]
        + no_shared["loss"]["HIERARCHY_BACKPRESSURE_LOSS"]["events"]
    )
    batch_loss = (
        batch["loss"]["LEAF_CAPACITY_FULL"]["events"]
        + batch["loss"]["HIERARCHY_BACKPRESSURE_LOSS"]["events"]
    )

    result: dict[str, object] = {
        "claims": {
            "comparison": "PASS_REFERENCE_ONLY",
            "full_59_8s_trace": "HOLD_SUPERVISOR_DECISION_NOT_RUN",
            "physical": "NOT_EVALUATED",
            "production_loss_rate": "NOT_CLAIMED",
            "rtl": "NOT_EVALUATED",
        },
        "common": {
            "clock_period_ps": assay_config.clock_period_ps,
            "hierarchy": {
                "fanin": MERGE_INPUT_COUNT,
                "fifo_depth_per_output_lane": MERGE_FIFO_DEPTH,
                "merge_node_count": 902,
                "root_output_lanes": 2,
                "root_ready_policy": "BOTH_LANES_ALWAYS_READY",
                "stage_node_counts": [675, 169, 43, 11, 3, 1],
            },
            "input_domain": {
                "derived_spatial_view": "NONE",
                "sensor_height": 180,
                "sensor_width": 240,
                "spatial_selection":
                    "FULL_SENSOR_COORDINATES_WITH_TIME_ONLY_SELECTION",
            },
            "leaf_shell": {
                "center_periphery_row_scheduler": "IDENTICAL",
                "leaf_count": LEAF_COUNT,
                "logical_leaf_shape": [4, 4],
                "primary_depth_per_source": PRIMARY_DEPTH,
                "ready_valid_output_holding_lanes": 2,
                "sources_per_leaf": SOURCES_PER_LEAF,
                "tile_id_width": 12,
            },
            "loss_equations": {
                "accepted_ownership":
                    "accepted=root_retired+end_leaf_resident+end_hierarchy_resident+hierarchy_transport_loss",
                "representable_partition":
                    "representable=accepted+leaf_capacity_full+hierarchy_backpressure_loss",
                "source_partition": "source=collision+representable",
            },
            "tag_width": assay_config.tag_width,
            "trace": {
                "adapter_classification_sha256":
                    adapter_receipt["trace"]["classification_trace_sha256"],
                "adapter_manifest_sha256":
                    adapter_manifest["manifest_sha256"],
                "adapter_receipt_sha256": adapter_receipt["receipt_sha256"],
                "representable_trace_sha256":
                    adapter_receipt["trace"]["trace_sha256"],
            },
        },
        "comparison": {
            "controlled_difference": "SHARED_BATCH_OVERFLOW_ONLY",
            "label": "SAME_HIERARCHY_ARCHITECTURAL_ABLATION",
            "no_shared_full_primary_pop_semantics":
                NO_SHARED_FULL_POP_SEMANTICS,
            "scale_adapter_disclosure": (
                "READY_VALID_HOLDING_AND_TILE_ID_ARE_REQUIRED_IN_BOTH_VARIANTS;_"
                "D2_NO_SHARED_ABLATION_IS_NOT_BYTE_IDENTICAL_ORIGINAL_RTL"
            ),
        },
        "delta": {
            "accepted_events_batch_minus_no_shared":
                batch["counts"]["actual_leaf_accepted_events"]
                - no_shared["counts"]["actual_leaf_accepted_events"],
            "modeled_loss_events_no_shared_minus_batch":
                no_shared_loss - batch_loss,
        },
        "result_sha256_scope":
            "canonical JSON without result_sha256 field",
        "schema": ABLATION_RESULT_SCHEMA,
        "source": {
            "caller_locator": adapter_config.caller_locator,
            "required_sha256": adapter_config.required_sha256,
            "selection_mode":
                "BOUNDED_TIME_WINDOW"
                if adapter_config.bounded
                else "STREAMING_FULL_FILE",
            "window_end_exclusive": adapter_config.window_end,
            "window_start_inclusive": adapter_config.window_start,
        },
        "status": ABLATION_STATUS,
        "variants": variants,
    }
    validate_ablation_result(result, require_hash=False)
    result["result_sha256"] = hashlib.sha256(
        canonical_json_bytes(result)
    ).hexdigest()
    validate_ablation_result(result)
    return result


def validate_ablation_result(
    result: object, *, require_hash: bool = True
) -> None:
    if not isinstance(result, dict):
        raise AssayError("ablation result must be an object")
    required = {
        "claims",
        "common",
        "comparison",
        "delta",
        "result_sha256_scope",
        "schema",
        "source",
        "status",
        "variants",
    }
    if require_hash:
        required.add("result_sha256")
    if set(result) != required:
        raise AssayError("ablation result keys differ")
    if (
        result["schema"] != ABLATION_RESULT_SCHEMA
        or result["status"] != ABLATION_STATUS
    ):
        raise AssayError("ablation schema/status mismatch")
    if result["claims"] != {
        "comparison": "PASS_REFERENCE_ONLY",
        "full_59_8s_trace": "HOLD_SUPERVISOR_DECISION_NOT_RUN",
        "physical": "NOT_EVALUATED",
        "production_loss_rate": "NOT_CLAIMED",
        "rtl": "NOT_EVALUATED",
    }:
        raise AssayError("ablation claim boundary changed")
    if result["comparison"] != {
        "controlled_difference": "SHARED_BATCH_OVERFLOW_ONLY",
        "label": "SAME_HIERARCHY_ARCHITECTURAL_ABLATION",
        "no_shared_full_primary_pop_semantics":
            NO_SHARED_FULL_POP_SEMANTICS,
        "scale_adapter_disclosure": (
            "READY_VALID_HOLDING_AND_TILE_ID_ARE_REQUIRED_IN_BOTH_VARIANTS;_"
            "D2_NO_SHARED_ABLATION_IS_NOT_BYTE_IDENTICAL_ORIGINAL_RTL"
        ),
    }:
        raise AssayError("ablation comparison contract changed")
    common = result["common"]
    if not isinstance(common, dict):
        raise AssayError("ablation common configuration must be an object")
    hierarchy = common.get("hierarchy")
    leaf_shell = common.get("leaf_shell")
    if not isinstance(hierarchy, dict) or not isinstance(leaf_shell, dict):
        raise AssayError("ablation common topology is malformed")
    if hierarchy != {
        "fanin": 8,
        "fifo_depth_per_output_lane": 2,
        "merge_node_count": 902,
        "root_output_lanes": 2,
        "root_ready_policy": "BOTH_LANES_ALWAYS_READY",
        "stage_node_counts": [675, 169, 43, 11, 3, 1],
    } or leaf_shell != {
        "center_periphery_row_scheduler": "IDENTICAL",
        "leaf_count": 2700,
        "logical_leaf_shape": [4, 4],
        "primary_depth_per_source": 2,
        "ready_valid_output_holding_lanes": 2,
        "sources_per_leaf": 16,
        "tile_id_width": 12,
    }:
        raise AssayError("ablation common architecture changed")
    if common.get("input_domain") != {
        "derived_spatial_view": "NONE",
        "sensor_height": 180,
        "sensor_width": 240,
        "spatial_selection": "FULL_SENSOR_COORDINATES_WITH_TIME_ONLY_SELECTION",
    }:
        raise AssayError("ablation input domain changed")
    expected_equations = {
        "accepted_ownership": (
            "accepted=root_retired+end_leaf_resident+"
            "end_hierarchy_resident+hierarchy_transport_loss"
        ),
        "representable_partition": (
            "representable=accepted+leaf_capacity_full+"
            "hierarchy_backpressure_loss"
        ),
        "source_partition": "source=collision+representable",
    }
    if common.get("loss_equations") != expected_equations:
        raise AssayError("ablation loss equations changed")
    clock_period = common.get("clock_period_ps")
    tag_width = common.get("tag_width")
    if (
        isinstance(clock_period, bool)
        or clock_period not in SUPPORTED_CLOCK_PERIODS_PS
        or isinstance(tag_width, bool)
        or not isinstance(tag_width, int)
        or not 1 <= tag_width <= 64
    ):
        raise AssayError("ablation clock/tag configuration is invalid")
    trace = common.get("trace")
    if (
        not isinstance(trace, dict)
        or set(trace) != {
            "adapter_classification_sha256",
            "adapter_manifest_sha256",
            "adapter_receipt_sha256",
            "representable_trace_sha256",
        }
        or any(
            not isinstance(digest, str)
            or _SHA256_RE.fullmatch(digest) is None
            for digest in trace.values()
        )
    ):
        raise AssayError("ablation common trace identity is invalid")
    variants = result["variants"]
    if not isinstance(variants, dict) or set(variants) != {
        D2_NO_SHARED_ABLATION.variant_id,
        D2_BATCH_OV4.variant_id,
    }:
        raise AssayError("ablation variants differ")
    source_occurrences = None
    representable_events = None
    modeled_losses: dict[str, int] = {}
    accepted_counts: dict[str, int] = {}
    for variant_id, expected_architecture in (
        (D2_NO_SHARED_ABLATION.variant_id, D2_NO_SHARED_ABLATION),
        (D2_BATCH_OV4.variant_id, D2_BATCH_OV4),
    ):
        variant = variants[variant_id]
        if not isinstance(variant, dict):
            raise AssayError("ablation variant must be an object")
        architecture = variant.get("architecture")
        counts = variant.get("counts")
        loss = variant.get("loss")
        if not all(isinstance(value, dict) for value in (architecture, counts, loss)):
            raise AssayError("ablation variant payload is malformed")
        if (
            architecture.get("variant_id") != variant_id
            or architecture.get("shared_batch_overflow")
            is not expected_architecture.shared_batch_overflow
            or architecture.get("shared_batch_overflow_depth")
            != expected_architecture.overflow_depth_batches
            or architecture.get("relationship")
            != expected_architecture.relationship
        ):
            raise AssayError("ablation architecture disclosure changed")
        if variant.get("conservation") != {
            "accepted_ownership": expected_equations["accepted_ownership"],
            "all_verified": True,
            "representable_partition":
                expected_equations["representable_partition"],
            "source_partition": expected_equations["source_partition"],
        }:
            raise AssayError("ablation variant conservation contract changed")
        variant_hierarchy = variant.get("hierarchy")
        if (
            not isinstance(variant_hierarchy, dict)
            or variant_hierarchy.get("fanin") != 8
            or variant_hierarchy.get("fifo_depth_per_lane") != 2
            or variant_hierarchy.get("merge_node_count") != 902
            or variant_hierarchy.get("root_ready_policy")
            != "BOTH_LANES_ALWAYS_READY"
            or variant_hierarchy.get("stage_node_counts")
            != [675, 169, 43, 11, 3, 1]
        ):
            raise AssayError("ablation variant hierarchy changed")
        leaf = variant.get("leaf")
        if not isinstance(leaf, dict):
            raise AssayError("ablation variant leaf metrics are malformed")
        for leaf_metrics in (
            leaf.get("actual"),
            leaf.get("counterfactual", {}).get("direct_sink_shadow")
            if isinstance(leaf.get("counterfactual"), dict)
            else None,
        ):
            if (
                not isinstance(leaf_metrics, dict)
                or leaf_metrics.get("variant_id") != variant_id
                or leaf_metrics.get("shared_batch_overflow")
                is not expected_architecture.shared_batch_overflow
                or leaf_metrics.get("overflow_depth_batches")
                != expected_architecture.overflow_depth_batches
                or leaf_metrics.get("full_primary_pop_semantics")
                != NO_SHARED_FULL_POP_SEMANTICS
            ):
                raise AssayError("ablation leaf architecture metrics changed")
        numeric = (
            counts.get("source_occurrences"),
            counts.get("input_representation_collisions"),
            counts.get("representable_events"),
            counts.get("actual_leaf_accepted_events"),
            counts.get("actual_leaf_dropped_events"),
            counts.get("root_retired_events"),
            counts.get("end_leaf_resident_events"),
            counts.get("end_hierarchy_resident_events"),
            counts.get("hierarchy_transport_loss_events"),
            loss.get("LEAF_CAPACITY_FULL", {}).get("events"),
            loss.get("HIERARCHY_BACKPRESSURE_LOSS", {}).get("events"),
        )
        if any(
            isinstance(value, bool)
            or not isinstance(value, int)
            or value < 0
            for value in numeric
        ):
            raise AssayError("ablation counts must be nonnegative integers")
        source = counts["source_occurrences"]
        collision = counts["input_representation_collisions"]
        representable = counts["representable_events"]
        accepted = counts["actual_leaf_accepted_events"]
        capacity_full = loss["LEAF_CAPACITY_FULL"]["events"]
        hierarchy_loss = loss["HIERARCHY_BACKPRESSURE_LOSS"]["events"]
        if source != collision + representable:
            raise AssayError("ablation source partition failed")
        if representable != accepted + capacity_full + hierarchy_loss:
            raise AssayError("ablation representable partition failed")
        if counts["actual_leaf_dropped_events"] != capacity_full + hierarchy_loss:
            raise AssayError("ablation drop partition failed")
        if accepted != (
            counts["root_retired_events"]
            + counts["end_leaf_resident_events"]
            + counts["end_hierarchy_resident_events"]
            + counts["hierarchy_transport_loss_events"]
        ):
            raise AssayError("ablation accepted ownership failed")
        if counts["hierarchy_transport_loss_events"] != 0:
            raise AssayError("ablation hierarchy transport loss")
        if (
            counts["end_leaf_resident_events"] != 0
            or counts["end_hierarchy_resident_events"] != 0
            or counts["root_retired_events"] != accepted
        ):
            raise AssayError("ablation finite drain is incomplete")
        if loss["INPUT_REPRESENTATION_COLLISION"]["events"] != collision:
            raise AssayError("ablation collision count differs from loss bucket")
        total_loss = collision + capacity_full + hierarchy_loss
        if variant.get("rates") != {
            "hierarchy_backpressure_loss_per_representable":
                _rate(hierarchy_loss, representable),
            "input_collision_per_source": _rate(collision, source),
            "leaf_capacity_full_per_representable":
                _rate(capacity_full, representable),
            "total_loss_per_source": _rate(total_loss, source),
        }:
            raise AssayError("ablation rates differ from counts")
        if source_occurrences is None:
            source_occurrences = source
            representable_events = representable
        elif (
            source != source_occurrences
            or representable != representable_events
        ):
            raise AssayError("ablation variants did not receive one trace")
        accepted_counts[variant_id] = accepted
        modeled_losses[variant_id] = capacity_full + hierarchy_loss
    delta = result["delta"]
    if not isinstance(delta, dict) or delta != {
        "accepted_events_batch_minus_no_shared":
            accepted_counts[D2_BATCH_OV4.variant_id]
            - accepted_counts[D2_NO_SHARED_ABLATION.variant_id],
        "modeled_loss_events_no_shared_minus_batch":
            modeled_losses[D2_NO_SHARED_ABLATION.variant_id]
            - modeled_losses[D2_BATCH_OV4.variant_id],
    }:
        raise AssayError("ablation delta mismatch")
    serialized = repr(result).lower()
    if "native_4x4" in serialized or "native 4x4" in serialized:
        raise AssayError("ablation result conflates a physical 4x4 source")
    if result["result_sha256_scope"] != (
        "canonical JSON without result_sha256 field"
    ):
        raise AssayError("ablation result hash scope changed")
    if require_hash:
        digest = result.get("result_sha256")
        if not isinstance(digest, str) or _SHA256_RE.fullmatch(digest) is None:
            raise AssayError("ablation result_sha256 is invalid")
        payload = dict(result)
        del payload["result_sha256"]
        if hashlib.sha256(canonical_json_bytes(payload)).hexdigest() != digest:
            raise AssayError("ablation result_sha256 mismatch")


def validate_result(
    result: object, *, require_hash: bool = True
) -> None:
    if not isinstance(result, dict):
        raise AssayError("result must be an object")
    required = {
        "claims",
        "conservation",
        "counts",
        "event_driven",
        "hashes",
        "hierarchy",
        "leaf",
        "loss",
        "parameters",
        "rates",
        "result_sha256_scope",
        "schema",
        "source",
        "status",
    }
    if require_hash:
        required.add("result_sha256")
    if set(result) != required:
        raise AssayError(
            f"result keys differ: {sorted(set(result) ^ required)}"
        )
    if result["schema"] != RESULT_SCHEMA or result["status"] != STATUS:
        raise AssayError("result schema/status mismatch")
    counts, loss = result["counts"], result["loss"]
    if not isinstance(counts, dict) or not isinstance(loss, dict):
        raise AssayError("result counts/loss must be objects")
    source = counts["source_occurrences"]
    collision = loss["INPUT_REPRESENTATION_COLLISION"]["events"]
    representable = counts["representable_events"]
    leaf_full = loss["LEAF_BATCH_FULL"]["events"]
    hierarchy_loss = loss["HIERARCHY_BACKPRESSURE_LOSS"]["events"]
    accepted = counts["actual_leaf_accepted_events"]
    numeric = (
        source,
        collision,
        representable,
        leaf_full,
        hierarchy_loss,
        accepted,
        counts["actual_leaf_dropped_events"],
        counts["root_retired_events"],
        counts["end_leaf_resident_events"],
        counts["end_hierarchy_resident_events"],
        counts["hierarchy_transport_loss_events"],
    )
    if any(
        isinstance(value, bool)
        or not isinstance(value, int)
        or value < 0
        for value in numeric
    ):
        raise AssayError("result event counts must be nonnegative integers")
    if counts["input_representation_collisions"] != collision:
        raise AssayError("collision count and loss bucket differ")
    if source != collision + representable:
        raise AssayError("validated source partition failed")
    if representable != accepted + leaf_full + hierarchy_loss:
        raise AssayError("validated representable partition failed")
    if counts["actual_leaf_dropped_events"] != leaf_full + hierarchy_loss:
        raise AssayError("validated actual-drop partition failed")
    if accepted != (
        counts["root_retired_events"]
        + counts["end_leaf_resident_events"]
        + counts["end_hierarchy_resident_events"]
        + counts["hierarchy_transport_loss_events"]
    ):
        raise AssayError("validated accepted ownership failed")
    if counts["hierarchy_transport_loss_events"] != 0:
        raise AssayError(
            "ready/valid hierarchy transport lost an owned event"
        )
    if require_hash:
        digest = result["result_sha256"]
        if not isinstance(digest, str) or _SHA256_RE.fullmatch(digest) is None:
            raise AssayError("result_sha256 is invalid")
        payload = dict(result)
        del payload["result_sha256"]
        if (
            hashlib.sha256(canonical_json_bytes(payload)).hexdigest()
            != digest
        ):
            raise AssayError("result_sha256 mismatch")


def canonical_result_json(result: dict[str, object]) -> bytes:
    validate_result(result)
    return canonical_json_bytes(result)


def canonical_ablation_result_json(result: dict[str, object]) -> bytes:
    validate_ablation_result(result)
    return canonical_json_bytes(result)


__all__ = (
    "ABLATION_RESULT_SCHEMA",
    "AssayConfig",
    "AssayError",
    "D2_BATCH_OV4",
    "D2_NO_SHARED_ABLATION",
    "EventDrivenAssay",
    "LeafArchitecture",
    "MANIFEST_SCHEMA",
    "RESULT_SCHEMA",
    "SUPPORTED_CLOCK_PERIODS_PS",
    "SUPPORTED_OV_DEPTHS",
    "build_matrix_manifest",
    "canonical_ablation_result_json",
    "canonical_result_json",
    "run_ablation_comparison",
    "run_assay",
    "validate_ablation_result",
    "validate_result",
)
