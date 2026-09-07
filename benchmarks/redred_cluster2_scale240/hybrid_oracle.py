"""Candidate-neutral cycle oracle for the selected hybrid 4x4 leaf.

The model has sixteen depth-2 primary source FIFOs, one FIFO of shared overflow
*batches*, and two stallable output holding lanes.  An internal overflow batch
stores ``source_mask[15:0]``, ``polarity_mask[15:0]``, and one common occurrence
tag.  An external row packet instead carries four independent per-column tags;
columns in one packet need not have equal tags.

This is an executable Python oracle, not RTL evidence.  Its fixed row service
schedule is exogenous and deliberately contains no center/periphery, hierarchy,
or candidate arbitration policy.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from enum import Enum
import hashlib
from typing import Callable, Iterable

from .oracle_workloads import (
    Event,
    Geometry,
    WorkloadSpec,
    canonical_json_bytes,
    iter_events,
    sink_ready as frozen_sink_ready,
)


PRIMARY_DEPTH = 2
DEFAULT_SHARED_BATCH_DEPTH = 4
SUPPORTED_SHARED_BATCH_DEPTHS = (2, 4, 8, 16)


class OracleViolation(AssertionError):
    """The input or model violated a frozen invariant."""


class Admission(str, Enum):
    PRIMARY = "PRIMARY"
    SHARED = "SHARED"
    DROPPED = "DROPPED"


@dataclass(frozen=True, slots=True)
class Decision:
    event_id: int
    occurrence_cycle: int
    x: int
    y: int
    polarity: int
    source_sequence: int
    admission: Admission
    shared_batch_tag: int | None
    lane_load_cycle: int | None
    retire_cycle: int | None

    def mapping(self) -> dict[str, object]:
        return {
            "admission": self.admission.value,
            "event_id": self.event_id,
            "lane_load_cycle": self.lane_load_cycle,
            "occurrence_cycle": self.occurrence_cycle,
            "polarity": self.polarity,
            "retire_cycle": self.retire_cycle,
            "shared_batch_tag": self.shared_batch_tag,
            "source_sequence": self.source_sequence,
            "x": self.x,
            "y": self.y,
        }


@dataclass(frozen=True, slots=True)
class BatchAdmission:
    cycle: int
    tile_id: int
    source_mask: int
    polarity_mask: int
    common_tag: int
    event_ids: tuple[int, ...]

    @property
    def population(self) -> int:
        return self.source_mask.bit_count()

    def mapping(self) -> dict[str, object]:
        return {
            "common_tag": self.common_tag,
            "cycle": self.cycle,
            "event_ids": list(self.event_ids),
            "polarity_mask": self.polarity_mask,
            "source_mask": self.source_mask,
            "tile_id": self.tile_id,
        }


@dataclass(frozen=True, slots=True)
class RowPacket:
    cycle: int
    tile_id: int
    lane: int
    local_row: int
    column_mask: int
    polarity_mask: int
    column_tags: tuple[int, int, int, int]
    event_ids: tuple[int, ...]

    @property
    def population(self) -> int:
        return self.column_mask.bit_count()

    def mapping(self) -> dict[str, object]:
        return {
            "column_mask": self.column_mask,
            "column_tags": list(self.column_tags),
            "cycle": self.cycle,
            "event_ids": list(self.event_ids),
            "lane": self.lane,
            "local_row": self.local_row,
            "polarity_mask": self.polarity_mask,
            "tile_id": self.tile_id,
        }


@dataclass(frozen=True, slots=True)
class RowRetirement:
    load_cycle: int
    retire_cycle: int
    tile_id: int
    lane: int
    local_row: int
    column_mask: int
    polarity_mask: int
    column_tags: tuple[int, int, int, int]
    event_ids: tuple[int, ...]

    @property
    def population(self) -> int:
        return self.column_mask.bit_count()

    def mapping(self) -> dict[str, object]:
        return {
            "column_mask": self.column_mask,
            "column_tags": list(self.column_tags),
            "event_ids": list(self.event_ids),
            "lane": self.lane,
            "load_cycle": self.load_cycle,
            "local_row": self.local_row,
            "polarity_mask": self.polarity_mask,
            "retire_cycle": self.retire_cycle,
            "tile_id": self.tile_id,
        }


@dataclass(frozen=True, slots=True)
class HeldLaneSample:
    cycle: int
    ready: bool
    tile_id: int
    lane: int
    local_row: int
    column_mask: int
    polarity_mask: int
    column_tags: tuple[int, int, int, int]
    event_ids: tuple[int, ...]

    def payload(self) -> tuple[object, ...]:
        return (
            self.tile_id,
            self.local_row,
            self.column_mask,
            self.polarity_mask,
            self.column_tags,
            self.event_ids,
        )


@dataclass(frozen=True, slots=True)
class OccupancySample:
    cycle: int
    primary_events: int
    shared_events: int
    shared_batches: int
    held_lane_events: int
    held_lanes: int
    total_events: int


@dataclass(frozen=True, slots=True)
class Metrics:
    generated: int
    primary_accepted: int
    spilled: int
    shared_accepted: int
    dropped: int
    lane_loaded: int
    retired: int
    retired_during_stimulus: int
    shared_batches_accepted: int
    shared_promoted: int
    max_primary_events_per_leaf: int
    max_shared_events_per_leaf: int
    max_shared_batches_per_leaf: int
    max_held_lane_events_per_leaf: int
    max_total_events_per_leaf: int
    max_total_events_global: int
    final_occupancy: int
    drain_cycles_used: int
    conservation_checks: int
    stall_stability_checks: int

    @property
    def accepted(self) -> int:
        return self.primary_accepted + self.shared_accepted

    def mapping(self) -> dict[str, int]:
        return {
            "accepted": self.accepted,
            "conservation_checks": self.conservation_checks,
            "drain_cycles_used": self.drain_cycles_used,
            "dropped": self.dropped,
            "final_occupancy": self.final_occupancy,
            "generated": self.generated,
            "lane_loaded": self.lane_loaded,
            "max_held_lane_events_per_leaf": self.max_held_lane_events_per_leaf,
            "max_primary_events_per_leaf": self.max_primary_events_per_leaf,
            "max_shared_batches_per_leaf": self.max_shared_batches_per_leaf,
            "max_shared_events_per_leaf": self.max_shared_events_per_leaf,
            "max_total_events_global": self.max_total_events_global,
            "max_total_events_per_leaf": self.max_total_events_per_leaf,
            "primary_accepted": self.primary_accepted,
            "retired": self.retired,
            "retired_during_stimulus": self.retired_during_stimulus,
            "shared_accepted": self.shared_accepted,
            "shared_batches_accepted": self.shared_batches_accepted,
            "shared_promoted": self.shared_promoted,
            "spilled": self.spilled,
            "stall_stability_checks": self.stall_stability_checks,
        }


@dataclass(frozen=True, slots=True)
class OracleResult:
    spec: WorkloadSpec
    shared_batch_depth: int
    decisions: tuple[Decision, ...]
    batch_admissions: tuple[BatchAdmission, ...]
    lane_loads: tuple[RowPacket, ...]
    row_retirements: tuple[RowRetirement, ...]
    held_lane_samples: tuple[HeldLaneSample, ...]
    occupancy: tuple[OccupancySample, ...]
    metrics: Metrics
    input_sha256: str
    per_source_order_sha256: str
    result_sha256: str
    status: str = "PASS_PYTHON_ORACLE_NOT_RTL"


@dataclass(slots=True)
class _DecisionState:
    event: Event
    admission: Admission
    shared_batch_tag: int | None
    lane_load_cycle: int | None = None
    retire_cycle: int | None = None


@dataclass(slots=True)
class _Batch:
    common_tag: int
    events: dict[int, Event]

    @property
    def source_mask(self) -> int:
        return sum(1 << source for source in self.events)

    @property
    def polarity_mask(self) -> int:
        return sum(event.polarity << source for source, event in self.events.items())


@dataclass(slots=True)
class _HeldPacket:
    load_cycle: int
    tile_id: int
    lane: int
    local_row: int
    column_mask: int
    polarity_mask: int
    column_tags: tuple[int, int, int, int]
    events: tuple[Event, ...]

    def payload(self) -> tuple[object, ...]:
        return (
            self.tile_id,
            self.local_row,
            self.column_mask,
            self.polarity_mask,
            self.column_tags,
            tuple(event.event_id for event in self.events),
        )


class _Leaf:
    def __init__(self) -> None:
        self.primary = tuple(deque() for _ in range(16))
        self.shared: deque[_Batch] = deque()
        self.lanes: list[_HeldPacket | None] = [None, None]

    def primary_count(self) -> int:
        return sum(len(queue) for queue in self.primary)

    def shared_count(self) -> int:
        return sum(len(batch.events) for batch in self.shared)

    def held_count(self) -> int:
        return sum(len(packet.events) for packet in self.lanes if packet is not None)

    def total_count(self) -> int:
        return self.primary_count() + self.shared_count() + self.held_count()

    def source_in_shared(self, source: int) -> bool:
        return any(source in batch.events for batch in self.shared)


ReadyFunction = Callable[[int, int, int], bool]


def _validate_event(
    spec: WorkloadSpec,
    event: Event,
    expected_id: int,
    expected_sequences: dict[tuple[int, int], int],
) -> tuple[int, int]:
    if not isinstance(event, Event):
        raise OracleViolation("input rows must be Event")
    fields = (
        event.event_id,
        event.occurrence_cycle,
        event.x,
        event.y,
        event.polarity,
        event.source_sequence,
    )
    if any(isinstance(value, bool) or not isinstance(value, int) for value in fields):
        raise OracleViolation("event fields must be strict integers")
    if event.event_id != expected_id:
        raise OracleViolation("event IDs must be contiguous from zero")
    if not 0 <= event.occurrence_cycle < spec.cycles:
        raise OracleViolation("event outside stimulus window")
    if event.polarity not in (0, 1):
        raise OracleViolation("polarity must be binary")
    try:
        tile_id, source = spec.geometry.locate(event.x, event.y)
    except (TypeError, ValueError) as exc:
        raise OracleViolation(str(exc)) from exc
    key = (event.x, event.y)
    expected = expected_sequences.get(key, 0)
    if event.source_sequence != expected:
        raise OracleViolation("source_sequence differs from generated source order")
    expected_sequences[key] = expected + 1
    return tile_id, source


def run_oracle(
    spec: WorkloadSpec,
    events: Iterable[Event] | None = None,
    *,
    shared_batch_depth: int = DEFAULT_SHARED_BATCH_DEPTH,
    ready: ReadyFunction | None = None,
    drain_limit: int | None = None,
) -> OracleResult:
    """Execute the integrated-leaf ownership model and assert every prefix."""

    if not isinstance(spec, WorkloadSpec):
        raise TypeError("spec must be WorkloadSpec")
    if isinstance(shared_batch_depth, bool) or not isinstance(shared_batch_depth, int):
        raise TypeError("shared_batch_depth must be an integer")
    if shared_batch_depth <= 0:
        raise ValueError("shared_batch_depth must be positive")
    if drain_limit is None:
        drain_limit = 4 * (40 + 16 * shared_batch_depth) + 24
    if isinstance(drain_limit, bool) or not isinstance(drain_limit, int):
        raise TypeError("drain_limit must be an integer")
    if drain_limit <= 0:
        raise ValueError("drain_limit must be positive")

    ready_function = ready or (
        lambda cycle, tile, lane: frozen_sink_ready(spec, cycle, tile, lane)
    )
    stream = iter(iter_events(spec) if events is None else events)
    next_event = next(stream, None)
    leaves: dict[int, _Leaf] = {}
    decisions_by_id: dict[int, _DecisionState] = {}
    batch_admissions: list[BatchAdmission] = []
    lane_loads: list[RowPacket] = []
    row_retirements: list[RowRetirement] = []
    held_samples: list[HeldLaneSample] = []
    occupancy: list[OccupancySample] = []
    accepted_ids: dict[tuple[int, int], list[int]] = {}
    retired_ids: dict[tuple[int, int], list[int]] = {}
    expected_sequences: dict[tuple[int, int], int] = {}
    stalled_payloads: dict[tuple[int, int], tuple[object, ...]] = {}
    input_hash = hashlib.sha256()

    generated = primary_accepted = spilled = shared_accepted = dropped = 0
    lane_loaded = retired = retired_during_stimulus = 0
    shared_batches_accepted = shared_promoted = 0
    max_primary_leaf = max_shared_events_leaf = max_shared_batches_leaf = 0
    max_held_leaf = max_total_leaf = max_total_global = 0
    conservation_checks = stall_stability_checks = 0

    def mark_accepted(event: Event) -> None:
        accepted_ids.setdefault((event.x, event.y), []).append(event.event_id)

    def retire_lanes(cycle: int, tile_id: int, leaf: _Leaf) -> int:
        nonlocal stall_stability_checks
        retired_here = 0
        for lane in range(2):
            packet = leaf.lanes[lane]
            stall_key = (tile_id, lane)
            if packet is None:
                stalled_payloads.pop(stall_key, None)
                continue
            is_ready = bool(ready_function(cycle, tile_id, lane))
            payload = packet.payload()
            if not is_ready:
                previous = stalled_payloads.get(stall_key)
                if previous is not None and payload != previous:
                    raise OracleViolation("held lane payload changed while stalled")
                stalled_payloads[stall_key] = payload
                stall_stability_checks += 1
                continue
            previous = stalled_payloads.pop(stall_key, None)
            if previous is not None and payload != previous:
                raise OracleViolation("held lane payload changed before stall release")
            event_ids = tuple(event.event_id for event in packet.events)
            for event in packet.events:
                state = decisions_by_id[event.event_id]
                if (
                    state.admission is Admission.DROPPED
                    or state.retire_cycle is not None
                ):
                    raise OracleViolation("retirement is phantom or duplicated")
                key = (event.x, event.y)
                retired_for_source = retired_ids.setdefault(key, [])
                expected = accepted_ids[key][len(retired_for_source)]
                if event.event_id != expected:
                    raise OracleViolation("per-source accepted order was not preserved")
                retired_for_source.append(event.event_id)
                state.retire_cycle = cycle
                retired_here += 1
            row_retirements.append(
                RowRetirement(
                    packet.load_cycle,
                    cycle,
                    tile_id,
                    lane,
                    packet.local_row,
                    packet.column_mask,
                    packet.polarity_mask,
                    packet.column_tags,
                    event_ids,
                )
            )
            leaf.lanes[lane] = None
        return retired_here

    def load_lanes(cycle: int, tile_id: int, leaf: _Leaf) -> int:
        loaded_events = 0
        rows = (0, 1) if ((cycle + tile_id) & 1) == 0 else (2, 3)
        for lane, row in enumerate(rows):
            if leaf.lanes[lane] is not None:
                continue
            column_mask = polarity_mask = 0
            tags = [0, 0, 0, 0]
            packet_events: list[Event] = []
            for column in range(4):
                source = row * 4 + column
                if not leaf.primary[source]:
                    continue
                event = leaf.primary[source].popleft()
                column_mask |= 1 << column
                polarity_mask |= event.polarity << column
                tags[column] = event.occurrence_cycle
                packet_events.append(event)
                decisions_by_id[event.event_id].lane_load_cycle = cycle
            if not packet_events:
                continue
            packet = _HeldPacket(
                cycle,
                tile_id,
                lane,
                row,
                column_mask,
                polarity_mask,
                tuple(tags),
                tuple(packet_events),
            )
            leaf.lanes[lane] = packet
            lane_loads.append(
                RowPacket(
                    cycle,
                    tile_id,
                    lane,
                    row,
                    column_mask,
                    polarity_mask,
                    tuple(tags),
                    tuple(event.event_id for event in packet_events),
                )
            )
            loaded_events += len(packet_events)
        return loaded_events

    def promote_head(leaf: _Leaf) -> int:
        if not leaf.shared:
            return 0
        head = leaf.shared[0]
        promoted = 0
        for source in sorted(tuple(head.events)):
            if len(leaf.primary[source]) >= PRIMARY_DEPTH:
                continue
            leaf.primary[source].append(head.events.pop(source))
            promoted += 1
        if not head.events:
            leaf.shared.popleft()
        return promoted

    def admit_leaf(
        cycle: int,
        tile_id: int,
        leaf: _Leaf,
        arrivals: list[tuple[int, Event]],
        older_overflow_sources: set[int],
    ) -> None:
        nonlocal primary_accepted, spilled, shared_accepted, dropped
        nonlocal shared_batches_accepted
        spill_events: dict[int, Event] = {}
        for source, event in arrivals:
            direct_credit = (
                source not in older_overflow_sources
                and not leaf.source_in_shared(source)
                and len(leaf.primary[source]) < PRIMARY_DEPTH
            )
            if direct_credit:
                leaf.primary[source].append(event)
                decisions_by_id[event.event_id] = _DecisionState(
                    event, Admission.PRIMARY, None
                )
                mark_accepted(event)
                primary_accepted += 1
            else:
                spill_events[source] = event
        spilled += len(spill_events)
        if not spill_events:
            return
        if len(leaf.shared) >= shared_batch_depth:
            for event in spill_events.values():
                decisions_by_id[event.event_id] = _DecisionState(
                    event, Admission.DROPPED, None
                )
                dropped += 1
            return
        if any(event.occurrence_cycle != cycle for event in spill_events.values()):
            raise OracleViolation("overflow batch events do not share the common tag")
        batch = _Batch(cycle, dict(spill_events))
        leaf.shared.append(batch)
        ordered_sources = sorted(spill_events)
        batch_admissions.append(
            BatchAdmission(
                cycle,
                tile_id,
                batch.source_mask,
                batch.polarity_mask,
                cycle,
                tuple(spill_events[source].event_id for source in ordered_sources),
            )
        )
        for source in ordered_sources:
            event = spill_events[source]
            decisions_by_id[event.event_id] = _DecisionState(
                event, Admission.SHARED, cycle
            )
            mark_accepted(event)
            shared_accepted += 1
        shared_batches_accepted += 1

    def record_and_check(cycle: int) -> None:
        nonlocal max_primary_leaf, max_shared_events_leaf, max_shared_batches_leaf
        nonlocal max_held_leaf, max_total_leaf, max_total_global
        nonlocal conservation_checks
        primary_total = shared_total = batch_total = held_total = held_lanes = 0
        for tile_id, leaf in sorted(leaves.items()):
            primary_count = leaf.primary_count()
            shared_count = leaf.shared_count()
            held_count = leaf.held_count()
            if any(len(queue) > PRIMARY_DEPTH for queue in leaf.primary):
                raise OracleViolation("primary capacity exceeded")
            if len(leaf.shared) > shared_batch_depth:
                raise OracleViolation("shared batch capacity exceeded")
            if any(not batch.events for batch in leaf.shared):
                raise OracleViolation("empty batch remained resident")
            for lane, packet in enumerate(leaf.lanes):
                if packet is None:
                    continue
                held_samples.append(
                    HeldLaneSample(
                        cycle,
                        bool(ready_function(cycle, tile_id, lane)),
                        tile_id,
                        lane,
                        packet.local_row,
                        packet.column_mask,
                        packet.polarity_mask,
                        packet.column_tags,
                        tuple(event.event_id for event in packet.events),
                    )
                )
                held_lanes += 1
            max_primary_leaf = max(max_primary_leaf, primary_count)
            max_shared_events_leaf = max(max_shared_events_leaf, shared_count)
            max_shared_batches_leaf = max(max_shared_batches_leaf, len(leaf.shared))
            max_held_leaf = max(max_held_leaf, held_count)
            max_total_leaf = max(
                max_total_leaf, primary_count + shared_count + held_count
            )
            primary_total += primary_count
            shared_total += shared_count
            batch_total += len(leaf.shared)
            held_total += held_count
        resident = primary_total + shared_total + held_total
        max_total_global = max(max_total_global, resident)
        if generated != primary_accepted + shared_accepted + dropped:
            raise OracleViolation("generated admission conservation failed")
        if spilled != shared_accepted + dropped:
            raise OracleViolation("spill conservation failed")
        if primary_accepted + shared_accepted != retired + resident:
            raise OracleViolation("accepted ownership conservation failed")
        occupancy.append(
            OccupancySample(
                cycle,
                primary_total,
                shared_total,
                batch_total,
                held_total,
                held_lanes,
                resident,
            )
        )
        conservation_checks += 1

    for cycle in range(spec.cycles):
        arrivals_by_tile: dict[int, list[tuple[int, Event]]] = {}
        seen_cycle_sources: set[tuple[int, int]] = set()
        while next_event is not None and next_event.occurrence_cycle == cycle:
            tile_id, source = _validate_event(
                spec, next_event, generated, expected_sequences
            )
            key = (next_event.x, next_event.y)
            if key in seen_cycle_sources:
                raise OracleViolation("same source appeared twice in one cycle")
            seen_cycle_sources.add(key)
            input_hash.update(canonical_json_bytes(next_event.canonical_mapping()))
            arrivals_by_tile.setdefault(tile_id, []).append((source, next_event))
            generated += 1
            next_event = next(stream, None)
        if next_event is not None and next_event.occurrence_cycle < cycle:
            raise OracleViolation("events are not sorted by occurrence cycle")

        for tile_id in sorted(set(leaves) | set(arrivals_by_tile)):
            leaf = leaves.setdefault(tile_id, _Leaf())
            retired_here = retire_lanes(cycle, tile_id, leaf)
            retired += retired_here
            retired_during_stimulus += retired_here
            lane_loaded += load_lanes(cycle, tile_id, leaf)
            older_overflow_sources = {
                source for batch in leaf.shared for source in batch.events
            }
            shared_promoted += promote_head(leaf)
            admit_leaf(
                cycle,
                tile_id,
                leaf,
                arrivals_by_tile.get(tile_id, []),
                older_overflow_sources,
            )
        record_and_check(cycle)

    if next_event is not None:
        raise OracleViolation("event stream extends beyond stimulus cycles")

    drain_cycles_used = 0
    while any(leaf.total_count() for leaf in leaves.values()):
        if drain_cycles_used >= drain_limit:
            raise OracleViolation("bounded drain failed")
        cycle = spec.cycles + drain_cycles_used
        for tile_id in sorted(leaves):
            leaf = leaves[tile_id]
            retired += retire_lanes(cycle, tile_id, leaf)
            lane_loaded += load_lanes(cycle, tile_id, leaf)
            shared_promoted += promote_head(leaf)
        record_and_check(cycle)
        drain_cycles_used += 1

    accepted = primary_accepted + shared_accepted
    if accepted != retired or lane_loaded != retired:
        raise OracleViolation("accepted events did not load and retire exactly once")
    for key, accepted_for_source in accepted_ids.items():
        if retired_ids.get(key, []) != accepted_for_source:
            raise OracleViolation("final per-source retirement order differs")

    decisions = tuple(
        Decision(
            state.event.event_id,
            state.event.occurrence_cycle,
            state.event.x,
            state.event.y,
            state.event.polarity,
            state.event.source_sequence,
            state.admission,
            state.shared_batch_tag,
            state.lane_load_cycle,
            state.retire_cycle,
        )
        for _, state in sorted(decisions_by_id.items())
    )
    if tuple(decision.event_id for decision in decisions) != tuple(range(generated)):
        raise OracleViolation("decision ledger is not in event-ID order")
    if any(
        decision.admission is not Admission.DROPPED
        and (
            decision.lane_load_cycle is None
            or decision.retire_cycle is None
            or decision.lane_load_cycle >= decision.retire_cycle
        )
        for decision in decisions
    ):
        raise OracleViolation("accepted event ownership timing is invalid")

    order_mapping = {
        f"{y * spec.geometry.width + x}": {
            "accepted": accepted_ids.get((x, y), []),
            "retired": retired_ids.get((x, y), []),
        }
        for x, y in sorted(
            set(accepted_ids) | set(retired_ids), key=lambda p: (p[1], p[0])
        )
    }
    order_sha = hashlib.sha256(canonical_json_bytes(order_mapping)).hexdigest()
    metrics = Metrics(
        generated,
        primary_accepted,
        spilled,
        shared_accepted,
        dropped,
        lane_loaded,
        retired,
        retired_during_stimulus,
        shared_batches_accepted,
        shared_promoted,
        max_primary_leaf,
        max_shared_events_leaf,
        max_shared_batches_leaf,
        max_held_leaf,
        max_total_leaf,
        max_total_global,
        0,
        drain_cycles_used,
        conservation_checks,
        stall_stability_checks,
    )
    result_preimage = {
        "schema": "redred.cluster2_scale240.hybrid_oracle_result/v2",
        "claim": "PYTHON_ORACLE_ONLY_NOT_RTL",
        "geometry": [spec.geometry.width, spec.geometry.height],
        "workload": spec.workload.value,
        "seed": f"0x{spec.seed:016x}",
        "cycles": spec.cycles,
        "shared_batch_depth": shared_batch_depth,
        "input_sha256": input_hash.hexdigest(),
        "per_source_order_sha256": order_sha,
        "metrics": metrics.mapping(),
        "batch_admissions_sha256": hashlib.sha256(
            canonical_json_bytes([batch.mapping() for batch in batch_admissions])
        ).hexdigest(),
        "lane_loads_sha256": hashlib.sha256(
            canonical_json_bytes([packet.mapping() for packet in lane_loads])
        ).hexdigest(),
        "row_retirements_sha256": hashlib.sha256(
            canonical_json_bytes([row.mapping() for row in row_retirements])
        ).hexdigest(),
        "decisions_sha256": hashlib.sha256(
            canonical_json_bytes([decision.mapping() for decision in decisions])
        ).hexdigest(),
    }
    return OracleResult(
        spec,
        shared_batch_depth,
        decisions,
        tuple(batch_admissions),
        tuple(lane_loads),
        tuple(row_retirements),
        tuple(held_samples),
        tuple(occupancy),
        metrics,
        input_hash.hexdigest(),
        order_sha,
        hashlib.sha256(canonical_json_bytes(result_preimage)).hexdigest(),
    )


__all__ = (
    "DEFAULT_SHARED_BATCH_DEPTH",
    "PRIMARY_DEPTH",
    "SUPPORTED_SHARED_BATCH_DEPTHS",
    "Admission",
    "BatchAdmission",
    "Decision",
    "HeldLaneSample",
    "Metrics",
    "OccupancySample",
    "OracleResult",
    "OracleViolation",
    "RowPacket",
    "RowRetirement",
    "run_oracle",
)
