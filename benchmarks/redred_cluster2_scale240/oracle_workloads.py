"""Deterministic, topology-neutral workloads for tiled Cluster2 studies.

The generator knows only sensor geometry and the fixed 4x4 leaf mapping.  It
does not know or model an aggregation tree, lane assignment, arbitration
policy, queue result, or candidate backpressure.  Event IDs and per-source
sequence numbers are verification sideband and are never proposed DUT payload.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import hashlib
import json
import math
from typing import Iterable, Iterator


TILE_SIZE = 4
MASK64 = (1 << 64) - 1
FROZEN_SEEDS = (
    0x0000000000000000,
    0x0123456789ABCDEF,
    0xD1B54A32D192ED03,
    0xFEDCBA9876543210,
)
DEFAULT_CYCLES = {(8, 8): 256, (240, 180): 512}


class Workload(str, Enum):
    SAME_PIXEL_RETRIGGER = "same_pixel_retrigger"
    ALL16_SIMULTANEOUS = "all16_simultaneous"
    ROW_HOTSPOT = "row_hotspot"
    MOVING_HOTSPOT = "moving_hotspot"
    BURST = "burst"
    SINK_STALL = "sink_stall"
    SUSTAINED_OVERLOAD = "sustained_overload"


WORKLOAD_TAGS = {
    Workload.SAME_PIXEL_RETRIGGER: 0x5245545249470002,
    Workload.ALL16_SIMULTANEOUS: 0x414C4C3136000002,
    Workload.ROW_HOTSPOT: 0x524F57484F540002,
    Workload.MOVING_HOTSPOT: 0x4D4F5645484F5402,
    Workload.BURST: 0x4255525354000002,
    Workload.SINK_STALL: 0x5354414C4C000002,
    Workload.SUSTAINED_OVERLOAD: 0x4F5645524C4F0002,
}


def _strict_positive_int(value: int, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an integer")
    if value <= 0:
        raise ValueError(f"{name} must be positive")
    return value


@dataclass(frozen=True, slots=True)
class Geometry:
    width: int
    height: int

    def __post_init__(self) -> None:
        width = _strict_positive_int(self.width, "width")
        height = _strict_positive_int(self.height, "height")
        if width % TILE_SIZE or height % TILE_SIZE:
            raise ValueError("geometry must be exactly divisible into 4x4 leaves")

    @property
    def tile_cols(self) -> int:
        return self.width // TILE_SIZE

    @property
    def tile_rows(self) -> int:
        return self.height // TILE_SIZE

    @property
    def tile_count(self) -> int:
        return self.tile_cols * self.tile_rows

    @property
    def source_count(self) -> int:
        return self.width * self.height

    def tile_origin(self, tile_id: int) -> tuple[int, int]:
        if isinstance(tile_id, bool) or not isinstance(tile_id, int):
            raise TypeError("tile_id must be an integer")
        if not 0 <= tile_id < self.tile_count:
            raise ValueError("tile_id outside geometry")
        return (
            (tile_id % self.tile_cols) * TILE_SIZE,
            (tile_id // self.tile_cols) * TILE_SIZE,
        )

    def locate(self, x: int, y: int) -> tuple[int, int]:
        if isinstance(x, bool) or not isinstance(x, int):
            raise TypeError("x must be an integer")
        if isinstance(y, bool) or not isinstance(y, int):
            raise TypeError("y must be an integer")
        if not 0 <= x < self.width or not 0 <= y < self.height:
            raise ValueError("pixel outside geometry")
        tile_id = (y // TILE_SIZE) * self.tile_cols + (x // TILE_SIZE)
        local_source = (y % TILE_SIZE) * TILE_SIZE + (x % TILE_SIZE)
        return tile_id, local_source


@dataclass(frozen=True, slots=True)
class WorkloadSpec:
    geometry: Geometry
    workload: Workload
    seed: int
    cycles: int

    def __post_init__(self) -> None:
        if not isinstance(self.geometry, Geometry):
            raise TypeError("geometry must be Geometry")
        if not isinstance(self.workload, Workload):
            raise TypeError("workload must be Workload")
        if isinstance(self.seed, bool) or not isinstance(self.seed, int):
            raise TypeError("seed must be an integer")
        if not 0 <= self.seed <= MASK64:
            raise ValueError("seed must be an unsigned 64-bit integer")
        _strict_positive_int(self.cycles, "cycles")


@dataclass(frozen=True, slots=True)
class Event:
    event_id: int
    occurrence_cycle: int
    x: int
    y: int
    polarity: int
    source_sequence: int

    def canonical_mapping(self) -> dict[str, int]:
        return {
            "event_id": self.event_id,
            "occurrence_cycle": self.occurrence_cycle,
            "polarity": self.polarity,
            "source_sequence": self.source_sequence,
            "x": self.x,
            "y": self.y,
        }


class SplitMix64:
    """The frozen unsigned SplitMix64 stream used by every workload."""

    def __init__(self, state: int):
        if isinstance(state, bool) or not isinstance(state, int):
            raise TypeError("state must be an integer")
        if not 0 <= state <= MASK64:
            raise ValueError("state must be an unsigned 64-bit integer")
        self._state = state

    def next_u64(self) -> int:
        self._state = (self._state + 0x9E3779B97F4A7C15) & MASK64
        value = self._state
        value = ((value ^ (value >> 30)) * 0xBF58476D1CE4E5B9) & MASK64
        value = ((value ^ (value >> 27)) * 0x94D049BB133111EB) & MASK64
        return (value ^ (value >> 31)) & MASK64


def default_spec(
    width: int, height: int, workload: Workload, seed: int
) -> WorkloadSpec:
    geometry = Geometry(width, height)
    try:
        cycles = DEFAULT_CYCLES[(width, height)]
    except KeyError as exc:
        raise ValueError("no frozen default cycle count for geometry") from exc
    return WorkloadSpec(geometry, workload, seed, cycles)


def _rng(spec: WorkloadSpec) -> SplitMix64:
    state = (
        spec.seed
        ^ WORKLOAD_TAGS[spec.workload]
        ^ ((spec.geometry.width << 32) | spec.geometry.height)
    ) & MASK64
    return SplitMix64(state)


def _selected_tiles(rng: SplitMix64, tile_count: int, count: int) -> tuple[int, ...]:
    values = list(range(tile_count))
    for index in range(count):
        selected = index + rng.next_u64() % (tile_count - index)
        values[index], values[selected] = values[selected], values[index]
    return tuple(sorted(values[:count]))


def _pixel(geometry: Geometry, tile_id: int, local_source: int) -> tuple[int, int]:
    x0, y0 = geometry.tile_origin(tile_id)
    return x0 + local_source % TILE_SIZE, y0 + local_source // TILE_SIZE


def _raw_events(spec: WorkloadSpec) -> Iterator[tuple[int, int, int]]:
    """Yield ``(cycle,x,y)`` without verification-only identity fields."""

    geometry = spec.geometry
    rng = _rng(spec)
    active_count = min(geometry.tile_count, 8)

    if spec.workload is Workload.SAME_PIXEL_RETRIGGER:
        tiles = _selected_tiles(rng, geometry.tile_count, active_count)
        targets = tuple((tile, rng.next_u64() % 16) for tile in tiles)
        for epoch in range(0, spec.cycles, 32):
            for cycle in range(epoch, min(epoch + 16, spec.cycles)):
                for tile, source in targets:
                    yield (cycle, *_pixel(geometry, tile, source))
        return

    if spec.workload is Workload.ALL16_SIMULTANEOUS:
        for cycle in range(0, spec.cycles, 32):
            for tile in _selected_tiles(rng, geometry.tile_count, active_count):
                for source in range(16):
                    yield (cycle, *_pixel(geometry, tile, source))
        return

    if spec.workload is Workload.ROW_HOTSPOT:
        tiles = _selected_tiles(rng, geometry.tile_count, active_count)
        rows = tuple((tile, rng.next_u64() % 4) for tile in tiles)
        for cycle in range(spec.cycles):
            for tile, row in rows:
                for column in range(4):
                    yield (cycle, *_pixel(geometry, tile, row * 4 + column))
        return

    if spec.workload is Workload.MOVING_HOTSPOT:
        start = rng.next_u64() % geometry.tile_count
        step = (rng.next_u64() % geometry.tile_count) or 1
        while math.gcd(step, geometry.tile_count) != 1:
            step = (step + 1) % geometry.tile_count or 1
        first_row = rng.next_u64() % 4
        for cycle in range(spec.cycles):
            dwell = cycle // 8
            tile = (start + dwell * step) % geometry.tile_count
            row = (first_row + dwell) % 4
            for column in range(4):
                yield (cycle, *_pixel(geometry, tile, row * 4 + column))
        return

    if spec.workload is Workload.BURST:
        for start_cycle in range(0, spec.cycles, 32):
            tiles = _selected_tiles(rng, geometry.tile_count, active_count)
            for cycle in range(start_cycle, min(start_cycle + 4, spec.cycles)):
                for tile in tiles:
                    for source in range(16):
                        yield (cycle, *_pixel(geometry, tile, source))
        return

    if spec.workload is Workload.SINK_STALL:
        tiles = _selected_tiles(rng, geometry.tile_count, active_count)
        row_offsets = tuple(rng.next_u64() % 4 for _ in tiles)
        for cycle in range(spec.cycles):
            for tile, offset in zip(tiles, row_offsets):
                row = (cycle + offset) % 4
                for column in range(4):
                    yield (cycle, *_pixel(geometry, tile, row * 4 + column))
        return
    if spec.workload is Workload.SUSTAINED_OVERLOAD:
        tiles = _selected_tiles(rng, geometry.tile_count, active_count)
        for cycle in range(spec.cycles):
            for tile in tiles:
                for source in range(16):
                    yield (cycle, *_pixel(geometry, tile, source))
        return

    raise AssertionError("unreachable workload")


def iter_events(spec: WorkloadSpec) -> Iterator[Event]:
    """Yield one deterministic trace in cycle/event order.

    The iterator keeps only a sparse per-pixel sequence counter.  It never
    allocates a sensor-by-cycle matrix, including at 240x180.
    """

    if not isinstance(spec, WorkloadSpec):
        raise TypeError("spec must be WorkloadSpec")
    sequences: dict[tuple[int, int], int] = {}
    previous_cycle = -1
    seen_in_cycle: set[tuple[int, int]] = set()
    for event_id, (cycle, x, y) in enumerate(_raw_events(spec)):
        if cycle != previous_cycle:
            if cycle < previous_cycle:
                raise AssertionError("generator produced decreasing cycles")
            previous_cycle = cycle
            seen_in_cycle.clear()
        source = (x, y)
        if source in seen_in_cycle:
            raise AssertionError("generator offered one pixel twice in a cycle")
        seen_in_cycle.add(source)
        sequence = sequences.get(source, 0)
        sequences[source] = sequence + 1
        polarity = (event_id ^ x ^ (y << 1) ^ (spec.seed & 1)) & 1
        yield Event(event_id, cycle, x, y, polarity, sequence)


def sink_ready(
    spec: WorkloadSpec, cycle: int, tile_id: int, lane: int | None = None
) -> bool:
    """Frozen global sink schedule; tile and lane do not affect readiness."""

    if isinstance(cycle, bool) or not isinstance(cycle, int):
        raise TypeError("cycle must be an integer")
    if cycle < 0:
        raise ValueError("cycle must be nonnegative")
    if isinstance(tile_id, bool) or not isinstance(tile_id, int):
        raise TypeError("tile_id must be an integer")
    if not 0 <= tile_id < spec.geometry.tile_count:
        raise ValueError("tile_id outside geometry")
    if lane is not None:
        if isinstance(lane, bool) or not isinstance(lane, int):
            raise TypeError("lane must be an integer")
        if lane not in (0, 1):
            raise ValueError("lane must be zero or one")
    if spec.workload is not Workload.SINK_STALL or cycle >= spec.cycles:
        return True
    return cycle < spec.cycles // 4 or cycle >= (3 * spec.cycles) // 4


def canonical_json_bytes(value: object) -> bytes:
    return (
        json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
        + "\n"
    ).encode("utf-8")


def workload_receipt(
    spec: WorkloadSpec, events: Iterable[Event] | None = None
) -> dict[str, object]:
    """Return a deterministic generation receipt, with no candidate result."""

    stream = iter_events(spec) if events is None else iter(events)
    event_hash = hashlib.sha256()
    cycle_counts = [0] * spec.cycles
    sources: set[tuple[int, int]] = set()
    tiles: set[int] = set()
    count = 0
    for expected_id, event in enumerate(stream):
        if event.event_id != expected_id:
            raise ValueError("event IDs must be contiguous from zero")
        if not 0 <= event.occurrence_cycle < spec.cycles:
            raise ValueError("event outside stimulus window")
        tile, _ = spec.geometry.locate(event.x, event.y)
        cycle_counts[event.occurrence_cycle] += 1
        sources.add((event.x, event.y))
        tiles.add(tile)
        event_hash.update(canonical_json_bytes(event.canonical_mapping()))
        count += 1
    receipt = {
        "schema": "redred.cluster2_scale240.workload_receipt/v1",
        "receipt_state": "GENERATED_MODEL_INPUT_NOT_RTL_EVIDENCE",
        "geometry": {
            "height": spec.geometry.height,
            "source_count": spec.geometry.source_count,
            "tile_cols": spec.geometry.tile_cols,
            "tile_count": spec.geometry.tile_count,
            "tile_rows": spec.geometry.tile_rows,
            "tile_size": TILE_SIZE,
            "width": spec.geometry.width,
        },
        "workload": spec.workload.value,
        "seed_hex": f"0x{spec.seed:016x}",
        "cycles": spec.cycles,
        "generated": count,
        "peak_events_per_cycle": max(cycle_counts, default=0),
        "unique_pixels": len(sources),
        "unique_tiles": len(tiles),
        "events_sha256": event_hash.hexdigest(),
        "cycle_counts_sha256": hashlib.sha256(
            canonical_json_bytes(cycle_counts)
        ).hexdigest(),
        "topology_fields": [],
        "candidate_id": None,
        "rtl_status": "NOT_RUN",
    }
    receipt["receipt_sha256"] = hashlib.sha256(
        canonical_json_bytes(receipt)
    ).hexdigest()
    return receipt


__all__ = (
    "DEFAULT_CYCLES",
    "FROZEN_SEEDS",
    "Event",
    "Geometry",
    "SplitMix64",
    "Workload",
    "WorkloadSpec",
    "canonical_json_bytes",
    "default_spec",
    "iter_events",
    "sink_ready",
    "workload_receipt",
)
