"""Sparse deterministic cycle model for candidate-neutral tile buffering.

The selected hybrid uses a FIFO of arrival-cycle batches per 4x4 leaf. A batch
contains at most one event for each leaf source. This is not the legacy scalar
shared-capacity abstraction.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter, deque
from dataclasses import dataclass, field
from enum import Enum
from typing import Deque, Iterable, Iterator

from .workloads import (
    INGRESS_CONTRACT,
    WORKLOAD_SCHEMA,
    Geometry,
    Occurrence,
    Workload,
    generate_workload,
    service_rows,
)


RESULT_SCHEMA = "redred.cluster2_scale240.buffer_cycle_result/v3"
CLAIM_SCOPE = "CANDIDATE_NEUTRAL_REFERENCE_MODEL_ONLY"
ARCHITECTURE = "PER_4X4_LEAF_ARRIVAL_CYCLE_BATCH_FIFO"
TILE_SIZE = 4
SOURCES_PER_TILE = 16
OV_DEPTHS = (2, 4, 8, 16)
DRAIN_LIMIT = 70
DEFAULT_TAG_WIDTH = 16


class ModelError(ValueError):
    """Raised when an input or mandatory model invariant fails."""


class Variant(str, Enum):
    D2 = "D2"
    D4 = "D4"
    D2_BATCH = "D2_BATCH"

    @property
    def local_depth(self) -> int:
        return 4 if self is Variant.D4 else 2


class ReadyPattern(str, Enum):
    ALWAYS_READY = "ALWAYS_READY"
    STAGGERED_3_OF_4 = "STAGGERED_3_OF_4"

    def ready(self, cycle: int, tile_id: int, lane: int) -> bool:
        if self is ReadyPattern.ALWAYS_READY:
            return True
        return ((cycle + tile_id + lane) & 3) != 3


@dataclass(slots=True)
class OverflowBatch:
    arrival_cycle: int
    common_tag: int
    events: dict[int, Occurrence] = field(default_factory=dict)
    ledger_index: int | None = None

    @property
    def source_mask(self) -> int:
        return sum(1 << source for source in self.events)

    @property
    def polarity_mask(self) -> int:
        return sum(event.polarity << source for source, event in self.events.items())


@dataclass(frozen=True, slots=True)
class RowPacket:
    load_cycle: int
    tile_id: int
    local_row: int
    events: tuple[tuple[int, Occurrence], ...]


@dataclass(slots=True)
class TileState:
    local: list[Deque[Occurrence]] = field(
        default_factory=lambda: [deque() for _ in range(SOURCES_PER_TILE)]
    )
    overflow: Deque[OverflowBatch] = field(default_factory=deque)
    lanes: list[RowPacket | None] = field(default_factory=lambda: [None, None])

    def local_total(self) -> int:
        return sum(len(queue) for queue in self.local)

    def overflow_events(self) -> int:
        return sum(len(batch.events) for batch in self.overflow)

    def resident(self) -> int:
        return self.local_total() + self.overflow_events() + self.held_events()

    def held_events(self) -> int:
        return sum(len(packet.events) for packet in self.lanes if packet is not None)

    def overflow_source_mask(self) -> int:
        mask = 0
        for batch in self.overflow:
            mask |= batch.source_mask
        return mask


def canonical_json_bytes(value: object) -> bytes:
    return (json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n").encode()


def result_json(result: dict[str, object]) -> str:
    """Serialize a result using the model's canonical machine-readable form."""

    return canonical_json_bytes(result).decode("utf-8")


def _event_payload(event: Occurrence) -> dict[str, int]:
    return {
        "event_id": event.event_id,
        "occurrence_cycle": event.occurrence_cycle,
        "polarity": event.polarity,
        "tag": event.tag,
        "x": event.x,
        "y": event.y,
    }


def _next_or_none(iterator: Iterator[Occurrence]) -> Occurrence | None:
    try:
        return next(iterator)
    except StopIteration:
        return None


def _quantile(histogram: Counter[int], count: int, percent: int) -> int | None:
    if not count:
        return None
    target = (percent * count + 99) // 100
    cumulative = 0
    for latency in sorted(histogram):
        cumulative += histogram[latency]
        if cumulative >= target:
            return latency
    raise AssertionError("latency histogram count differs")


def _configuration(variant: Variant, ov_depth: int | None) -> str:
    return f"D2_BATCH_OV{ov_depth}" if variant is Variant.D2_BATCH else variant.value


def _validated_ov_depth(variant: Variant, ov_depth: int | None) -> int:
    if variant is Variant.D2_BATCH:
        if isinstance(ov_depth, bool) or ov_depth not in OV_DEPTHS:
            raise ModelError("D2_BATCH requires ov_depth in 2,4,8,16")
        return int(ov_depth)
    if ov_depth is not None:
        raise ModelError("ov_depth is valid only for D2_BATCH")
    return 0


def run_generated(
    geometry: Geometry,
    workload: Workload | str,
    seed: int,
    variant: Variant | str,
    *,
    ov_depth: int | None = None,
    ready_pattern: ReadyPattern | str = ReadyPattern.ALWAYS_READY,
    tag_width: int = DEFAULT_TAG_WIDTH,
    capture_ledgers: bool = False,
) -> dict[str, object]:
    """Generate and run one frozen workload as a single-pass event stream."""

    selected_workload = Workload(workload)
    return run_cycle_model(
        generate_workload(geometry, selected_workload, seed),
        geometry,
        selected_workload,
        seed,
        variant,
        ov_depth=ov_depth,
        ready_pattern=ready_pattern,
        tag_width=tag_width,
        capture_ledgers=capture_ledgers,
    )


def run_cycle_model(
    events: Iterable[Occurrence],
    geometry: Geometry,
    workload: Workload | str,
    seed: int,
    variant: Variant | str,
    *,
    ov_depth: int | None = None,
    ready_pattern: ReadyPattern | str = ReadyPattern.ALWAYS_READY,
    tag_width: int = DEFAULT_TAG_WIDTH,
    capture_ledgers: bool = False,
) -> dict[str, object]:
    """Run the exact lane-pop, older-batch-promotion, then admission model."""

    selected_variant = Variant(variant)
    selected_workload = Workload(workload)
    selected_ov_depth = _validated_ov_depth(selected_variant, ov_depth)
    selected_ready = ReadyPattern(ready_pattern)
    if isinstance(tag_width, bool) or not isinstance(tag_width, int) or not 1 <= tag_width <= 64:
        raise ModelError("tag_width must be an integer in 1..64")
    if not isinstance(capture_ledgers, bool):
        raise TypeError("capture_ledgers must be boolean")

    states: dict[int, TileState] = {}
    event_iterator = iter(events)
    pending_event = _next_or_none(event_iterator)
    expected_event_id = 0
    input_hasher = hashlib.sha256()
    generated = accepted_local = spilled = dropped = retired = 0
    retired_during_stimulus = row_records_count = full_records = 0
    batch_events_promoted = batches_created = batches_completed = 0
    head_blocked_cycles = invariant_checks = 0
    lane_load_events = lane_stall_cycles = 0
    max_local_source = max_tile_local = max_tile_total = 0
    max_batch_slots = max_batch_events = max_active_tiles = max_held_events = 0
    latency_histogram: Counter[int] = Counter()
    latency_sum = 0
    loss_causes = {"BATCH_OVERFLOW_FULL": 0, "LOCAL_FIFO_FULL": 0}
    last_retired: dict[tuple[int, int], int] = {}
    decisions: list[dict[str, object]] = []
    decision_indexes: dict[int, int] = {}
    row_records: list[dict[str, object]] = []
    batch_records: list[dict[str, object]] = []

    def validate_event(event: Occurrence, cycle: int) -> None:
        nonlocal expected_event_id
        if not isinstance(event, Occurrence):
            raise ModelError("events must contain Occurrence values")
        if event.event_id != expected_event_id:
            raise ModelError("event IDs must be contiguous from zero")
        if event.occurrence_cycle != cycle:
            raise ModelError("event stream is not ordered by cycle and event ID")
        if not 0 <= event.x < geometry.width or not 0 <= event.y < geometry.height:
            raise ModelError("event coordinate is outside the selected geometry")
        if not 0 <= event.tag < 1 << tag_width:
            raise ModelError("event tag does not fit tag_width")
        expected_event_id += 1

    def locate(event: Occurrence) -> tuple[int, int]:
        tile_x, local_x = divmod(event.x, TILE_SIZE)
        tile_y, local_y = divmod(event.y, TILE_SIZE)
        return tile_y * geometry.tile_width + tile_x, local_y * TILE_SIZE + local_x

    def update_high_water(tile: TileState) -> None:
        nonlocal max_local_source, max_tile_local, max_tile_total
        nonlocal max_batch_slots, max_batch_events, max_held_events
        local_lengths = [len(queue) for queue in tile.local]
        local_total = sum(local_lengths)
        batch_events = tile.overflow_events()
        held_events = tile.held_events()
        max_local_source = max(max_local_source, max(local_lengths))
        max_tile_local = max(max_tile_local, local_total)
        max_batch_slots = max(max_batch_slots, len(tile.overflow))
        max_batch_events = max(max_batch_events, batch_events)
        max_held_events = max(max_held_events, held_events)
        max_tile_total = max(max_tile_total, local_total + batch_events + held_events)

    def check_invariants() -> None:
        nonlocal invariant_checks
        resident = 0
        for tile in states.values():
            resident += tile.resident()
            if any(len(queue) > selected_variant.local_depth for queue in tile.local):
                raise ModelError("local FIFO capacity invariant failed")
            if len(tile.overflow) > selected_ov_depth:
                raise ModelError("batch overflow depth invariant failed")
            previous_batch_cycle = -1
            batch_ids_by_source = [[] for _ in range(SOURCES_PER_TILE)]
            held_ids_by_source = [[] for _ in range(SOURCES_PER_TILE)]
            for lane, packet in enumerate(tile.lanes):
                if packet is None:
                    continue
                if len(packet.events) > 4:
                    raise ModelError("held row packet exceeds four columns")
                for source, event in packet.events:
                    if source // TILE_SIZE != packet.local_row:
                        raise ModelError("held packet mixes local rows")
                    held_ids_by_source[source].append(event.event_id)
            for batch in tile.overflow:
                if batch.arrival_cycle <= previous_batch_cycle:
                    raise ModelError("more than one batch per tile arrival cycle")
                previous_batch_cycle = batch.arrival_cycle
                if not batch.events or len(batch.events) > SOURCES_PER_TILE:
                    raise ModelError("batch population invariant failed")
                for source, event in batch.events.items():
                    if not 0 <= source < SOURCES_PER_TILE:
                        raise ModelError("batch source invariant failed")
                    if event.tag != batch.common_tag:
                        raise ModelError("overflow batch contains unequal tags")
                    batch_ids_by_source[source].append(event.event_id)
            for source, queue in enumerate(tile.local):
                local_ids = [event.event_id for event in queue]
                batch_ids = batch_ids_by_source[source]
                held_ids = held_ids_by_source[source]
                if local_ids != sorted(local_ids) or batch_ids != sorted(batch_ids):
                    raise ModelError("per-source FIFO order invariant failed")
                if len(held_ids) > 1:
                    raise ModelError("source appears in more than one held packet")
                if held_ids and local_ids and held_ids[-1] >= local_ids[0]:
                    raise ModelError("primary event bypasses held output event")
                if held_ids and batch_ids and held_ids[-1] >= batch_ids[0]:
                    raise ModelError("batch event bypasses held output event")
                if local_ids and batch_ids and local_ids[-1] >= batch_ids[0]:
                    raise ModelError("same-source batch bypass invariant failed")
        if generated != dropped + retired + resident:
            raise ModelError("prefix conservation invariant failed")
        if accepted_local + spilled != retired + resident:
            raise ModelError("accepted conservation invariant failed")
        invariant_checks += 1

    def run_cycle(cycle: int, arrivals: list[Occurrence]) -> None:
        nonlocal accepted_local, spilled, dropped, retired
        nonlocal retired_during_stimulus, row_records_count, full_records
        nonlocal batch_events_promoted, batches_created, batches_completed
        nonlocal head_blocked_cycles, latency_sum, max_active_tiles
        nonlocal lane_load_events, lane_stall_cycles

        # All admission decisions below are derived from this pre-edge view.
        # In particular, promotion on this edge cannot erase the older-overflow
        # barrier for a new occurrence from the same source.
        overflow_sources_pre = {
            tile_id: tile.overflow_source_mask() for tile_id, tile in states.items()
        }

        tags_by_tile: dict[int, int] = {}
        sources_seen: set[tuple[int, int]] = set()
        for event in arrivals:
            tile_id, source = locate(event)
            source_key = (tile_id, source)
            if source_key in sources_seen:
                raise ModelError(
                    "at most one occurrence per physical source per cycle is representable"
                )
            sources_seen.add(source_key)
            prior_tag = tags_by_tile.setdefault(tile_id, event.tag)
            if event.tag != prior_tag:
                raise ModelError("one tile arrival cycle contains more than one common tag")

        stalled_packets: dict[tuple[int, int], RowPacket] = {}
        for tile_id in sorted(states):
            tile = states[tile_id]
            scheduled_rows = service_rows(tile_id, cycle)
            for lane, local_row in enumerate(scheduled_rows):
                held = tile.lanes[lane]
                ready = selected_ready.ready(cycle, tile_id, lane)
                if held is not None and not ready:
                    stalled_packets[(tile_id, lane)] = held
                    lane_stall_cycles += 1
                    continue

                if held is not None:
                    column_mask = polarity_mask = tags_packed = 0
                    tags_by_column = [0] * TILE_SIZE
                    retired_ids = []
                    for source, event in held.events:
                        if event.event_id <= last_retired.get((tile_id, source), -1):
                            raise ModelError("per-source retirement order invariant failed")
                        last_retired[(tile_id, source)] = event.event_id
                        local_x = source % TILE_SIZE
                        column_mask |= 1 << local_x
                        polarity_mask |= event.polarity << local_x
                        tags_by_column[local_x] = event.tag
                        tags_packed |= event.tag << (local_x * tag_width)
                        latency = cycle - event.occurrence_cycle
                        if latency <= 0:
                            raise ModelError("same-cycle or time-reversed retirement")
                        latency_histogram[latency] += 1
                        latency_sum += latency
                        retired += 1
                        if cycle < geometry.stimulus_cycles:
                            retired_during_stimulus += 1
                        retired_ids.append(event.event_id)
                        if capture_ledgers:
                            decisions[decision_indexes[event.event_id]]["retire_cycle"] = cycle
                    if polarity_mask & ~column_mask:
                        raise ModelError("polarity bits outside the column mask are nonzero")
                    row_records_count += 1
                    if len(retired_ids) == TILE_SIZE:
                        full_records += 1
                    if capture_ledgers:
                        row_records.append(
                            {
                                "col_mask": column_mask,
                                "event_ids": retired_ids,
                                "lane": lane,
                                "lane_load_cycle": held.load_cycle,
                                "pol_mask": polarity_mask,
                                "retire_cycle": cycle,
                                "row": held.local_row,
                                "tags_by_column": tags_by_column,
                                "tags_packed": tags_packed,
                                "tile_x": tile_id % geometry.tile_width,
                                "tile_y": tile_id // geometry.tile_width,
                            }
                        )
                    tile.lanes[lane] = None

                heads = []
                for local_x in range(TILE_SIZE):
                    source = local_row * TILE_SIZE + local_x
                    if tile.local[source]:
                        heads.append((source, tile.local[source].popleft()))
                if heads:
                    tile.lanes[lane] = RowPacket(
                        cycle, tile_id, local_row, tuple(heads)
                    )
                    lane_load_events += len(heads)
            update_high_water(tile)

        if selected_variant is Variant.D2_BATCH:
            for tile_id in sorted(states):
                tile = states[tile_id]
                if not tile.overflow:
                    continue
                batch = tile.overflow[0]
                promoted_mask = 0
                for source in sorted(tuple(batch.events)):
                    if len(tile.local[source]) < selected_variant.local_depth:
                        event = batch.events.pop(source)
                        tile.local[source].append(event)
                        promoted_mask |= 1 << source
                        batch_events_promoted += 1
                if capture_ledgers and promoted_mask:
                    batch_records[batch.ledger_index]["drain_steps"].append(
                        {"cycle": cycle, "source_mask": promoted_mask}
                    )
                if not batch.events:
                    tile.overflow.popleft()
                    batches_completed += 1
                    if capture_ledgers:
                        batch_records[batch.ledger_index]["completion_cycle"] = cycle
                elif promoted_mask == 0:
                    head_blocked_cycles += 1
                update_high_water(tile)

        current_batches: dict[int, OverflowBatch] = {}
        for event in arrivals:
            tile_id, source = locate(event)
            tile = states.setdefault(tile_id, TileState())
            queue = tile.local[source]
            admission: str
            loss_cause: str | None = None
            source_had_older_overflow = bool(
                overflow_sources_pre.get(tile_id, 0) & (1 << source)
            )
            if len(queue) < selected_variant.local_depth and not source_had_older_overflow:
                queue.append(event)
                accepted_local += 1
                admission = "LOCAL"
            elif selected_variant is Variant.D2_BATCH:
                batch = current_batches.get(tile_id)
                if batch is None and len(tile.overflow) >= selected_ov_depth:
                    admission = "OVERRUN"
                    loss_cause = "BATCH_OVERFLOW_FULL"
                else:
                    if batch is None:
                        batch = OverflowBatch(cycle, event.tag)
                        tile.overflow.append(batch)
                        current_batches[tile_id] = batch
                        batches_created += 1
                        if capture_ledgers:
                            batch.ledger_index = len(batch_records)
                            batch_records.append(
                                {
                                    "arrival_cycle": cycle,
                                    "common_tag": event.tag,
                                    "completion_cycle": None,
                                    "drain_steps": [],
                                    "event_ids_by_source": {},
                                    "polarity_mask": 0,
                                    "source_mask": 0,
                                    "tile_x": tile_id % geometry.tile_width,
                                    "tile_y": tile_id // geometry.tile_width,
                                }
                            )
                    if event.tag != batch.common_tag:
                        raise ModelError("one overflow batch contains unequal tags")
                    batch.events[source] = event
                    spilled += 1
                    admission = "BATCH"
                    if capture_ledgers:
                        record = batch_records[batch.ledger_index]
                        record["source_mask"] = int(record["source_mask"]) | (1 << source)
                        record["polarity_mask"] = (
                            int(record["polarity_mask"]) | (event.polarity << source)
                        )
                        record["event_ids_by_source"][str(source)] = event.event_id
                if loss_cause is not None:
                    dropped += 1
                    loss_causes[loss_cause] += 1
            else:
                dropped += 1
                admission = "OVERRUN"
                loss_cause = "LOCAL_FIFO_FULL"
                loss_causes[loss_cause] += 1
            update_high_water(tile)
            if capture_ledgers:
                decision_indexes[event.event_id] = len(decisions)
                decisions.append(
                    {
                        **_event_payload(event),
                        "admission": admission,
                        "loss_cause": loss_cause,
                        "retire_cycle": None,
                    }
                )

        for (tile_id, lane), packet in stalled_packets.items():
            if states[tile_id].lanes[lane] is not packet:
                raise ModelError("held lane payload changed while stalled")

        empty_tiles = [tile_id for tile_id, tile in states.items() if tile.resident() == 0]
        for tile_id in empty_tiles:
            del states[tile_id]
        max_active_tiles = max(max_active_tiles, len(states))
        check_invariants()

    for cycle in range(geometry.stimulus_cycles):
        arrivals = []
        while pending_event is not None and pending_event.occurrence_cycle == cycle:
            validate_event(pending_event, cycle)
            input_hasher.update(canonical_json_bytes(_event_payload(pending_event)))
            arrivals.append(pending_event)
            generated += 1
            pending_event = _next_or_none(event_iterator)
        if pending_event is not None and pending_event.occurrence_cycle < cycle:
            raise ModelError("event stream moved backwards")
        run_cycle(cycle, arrivals)

    if pending_event is not None:
        raise ModelError("event occurs outside the frozen stimulus window")

    drain_cycles_used = 0
    while states and drain_cycles_used < DRAIN_LIMIT:
        run_cycle(geometry.stimulus_cycles + drain_cycles_used, [])
        drain_cycles_used += 1
    if states:
        raise ModelError("state did not empty within the 70-cycle drain bound")

    latency_count = sum(latency_histogram.values())
    if latency_count != retired:
        raise ModelError("latency histogram differs from retirement count")
    metrics: dict[str, object] = {
        "accepted": accepted_local + spilled,
        "accepted_local": accepted_local,
        "batch_events_promoted": batch_events_promoted,
        "batches_completed": batches_completed,
        "batches_created": batches_created,
        "dropped": dropped,
        "full_four_event_records": full_records,
        "generated": generated,
        "head_batch_blocked_cycles": head_blocked_cycles,
        "invariant_checks": invariant_checks,
        "lane_load_events": lane_load_events,
        "lane_stall_cycles": lane_stall_cycles,
        "latency": {
            "count": latency_count,
            "max_cycles": max(latency_histogram) if latency_histogram else None,
            "min_cycles": min(latency_histogram) if latency_histogram else None,
            "p50_cycles": _quantile(latency_histogram, latency_count, 50),
            "p95_cycles": _quantile(latency_histogram, latency_count, 95),
            "p99_cycles": _quantile(latency_histogram, latency_count, 99),
            "sum_cycles": latency_sum,
        },
        "loss_causes": loss_causes,
        "max_occupancy": {
            "active_tile_states": max_active_tiles,
            "batch_events_per_tile": max_batch_events,
            "batch_slots_per_tile": max_batch_slots,
            "held_lane_events_per_tile": max_held_events,
            "local_per_source": max_local_source,
            "local_per_tile": max_tile_local,
            "total_events_per_tile": max_tile_total,
        },
        "pending_after_drain": 0,
        "retired": retired,
        "retired_during_stimulus": retired_during_stimulus,
        "row_bitmap_records": row_records_count,
        "spilled": spilled,
    }
    result: dict[str, object] = {
        "architecture": ARCHITECTURE if selected_variant is Variant.D2_BATCH else "LOCAL_ONLY",
        "capture_ledgers": capture_ledgers,
        "claim_scope": CLAIM_SCOPE,
        "configuration": _configuration(selected_variant, ov_depth),
        "drain_cycles_used": drain_cycles_used,
        "geometry": {
            "height": geometry.height,
            "tile_count": geometry.tile_count,
            "tile_height": geometry.tile_height,
            "tile_width": geometry.tile_width,
            "width": geometry.width,
        },
        "input_event_count": generated,
        "input_sha256": input_hasher.hexdigest(),
        "internal_overflow_format": (
            "source_mask[15:0],polarity_mask[15:0],common_tag"
            if selected_variant is Variant.D2_BATCH else None
        ),
        "ingress_contract": INGRESS_CONTRACT,
        "metrics": metrics,
        "model_invariants": "PASS",
        "ov_depth_batches": selected_ov_depth if selected_variant is Variant.D2_BATCH else None,
        "physical_status": "NOT_EVALUATED",
        "ready_pattern": selected_ready.value,
        "row_egress_format": "tile,row,col_mask,pol_mask,per_column_tags[4*TAG_W]",
        "rtl_status": "NOT_EVALUATED",
        "schema": RESULT_SCHEMA,
        "seed": seed,
        "stimulus_cycles": geometry.stimulus_cycles,
        "tag_width": tag_width,
        "variant": selected_variant.value,
        "workload": selected_workload.value,
        "workload_schema": WORKLOAD_SCHEMA,
    }
    if capture_ledgers:
        result["decision_ledger"] = decisions
        result["overflow_batch_ledger"] = batch_records
        result["row_bitmap_ledger"] = row_records
    result["result_sha256"] = hashlib.sha256(canonical_json_bytes(result)).hexdigest()
    return result
