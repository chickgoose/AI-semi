"""Deterministic sparse workload generation for the tile buffer cycle model."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Iterator


MASK64 = (1 << 64) - 1
TILE_SIZE = 4
WORKLOAD_SCHEMA = "redred.cluster2_scale240.comparison_workload/v2"
INGRESS_CONTRACT = "AT_MOST_ONE_OCCURRENCE_PER_PHYSICAL_SOURCE_PER_CYCLE"
BURST_PERIOD_CYCLES = 32
BURST_EVENTS_PER_TILE = 48
FROZEN_SEEDS = (
    0x0000000000000000,
    0x0123456789ABCDEF,
    0xD1B54A32D192ED03,
    0xFEDCBA9876543210,
)


class Workload(str, Enum):
    HOTSPOT = "HOTSPOT"
    BURST = "BURST"
    SAME_PIXEL_RETRIGGER = "SAME_PIXEL_RETRIGGER"
    SUSTAINED_OVERLOAD = "SUSTAINED_OVERLOAD"


WORKLOAD_TAGS = {
    Workload.HOTSPOT: 0x484F5453504F5401,
    Workload.BURST: 0x4255525354000001,
    Workload.SAME_PIXEL_RETRIGGER: 0x5245545249470001,
    Workload.SUSTAINED_OVERLOAD: 0x4F5645524C4F4144,
}


@dataclass(frozen=True, slots=True)
class Geometry:
    width: int
    height: int
    stimulus_cycles: int

    def __post_init__(self) -> None:
        expected = {(8, 8): 768, (240, 180): 3072}
        if (self.width, self.height) not in expected:
            raise ValueError("geometry must be exactly 8x8 or 240x180")
        if self.stimulus_cycles != expected[(self.width, self.height)]:
            raise ValueError("stimulus_cycles differs from the frozen geometry")

    @property
    def tile_width(self) -> int:
        return self.width // TILE_SIZE

    @property
    def tile_height(self) -> int:
        return self.height // TILE_SIZE

    @property
    def tile_count(self) -> int:
        return self.tile_width * self.tile_height

    @classmethod
    def small(cls) -> "Geometry":
        return cls(8, 8, 768)

    @classmethod
    def scale240(cls) -> "Geometry":
        return cls(240, 180, 3072)


@dataclass(frozen=True, slots=True)
class Occurrence:
    event_id: int
    occurrence_cycle: int
    x: int
    y: int
    polarity: int
    tag: int = 0

    def __post_init__(self) -> None:
        for name in ("event_id", "occurrence_cycle", "x", "y", "polarity", "tag"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int):
                raise TypeError(f"{name} must be an integer")
        if min(self.event_id, self.occurrence_cycle, self.x, self.y, self.tag) < 0:
            raise ValueError("occurrence integers must be nonnegative")
        if self.polarity not in (0, 1):
            raise ValueError("polarity must be zero or one")


class SplitMix64:
    """Frozen SplitMix64 stream using modulo-bounded choices."""

    def __init__(self, state: int) -> None:
        if isinstance(state, bool) or not isinstance(state, int):
            raise TypeError("state must be an integer")
        if not 0 <= state <= MASK64:
            raise ValueError("state must fit unsigned 64 bits")
        self.state = state

    def next_u64(self) -> int:
        self.state = (self.state + 0x9E3779B97F4A7C15) & MASK64
        value = self.state
        value = ((value ^ (value >> 30)) * 0xBF58476D1CE4E5B9) & MASK64
        value = ((value ^ (value >> 27)) * 0x94D049BB133111EB) & MASK64
        return (value ^ (value >> 31)) & MASK64

    def bounded(self, bound: int) -> int:
        if bound <= 0:
            raise ValueError("bound must be positive")
        return self.next_u64() % bound


def service_rows(tile_id: int, cycle: int) -> tuple[int, int]:
    """Return the exogenous pair of serviceable rows."""

    return (0, 1) if ((cycle + tile_id) & 1) == 0 else (2, 3)


def _select_unique_tiles(prng: SplitMix64, count: int, take: int) -> list[int]:
    population = list(range(count))
    for index in range(take):
        chosen = index + prng.bounded(count - index)
        population[index], population[chosen] = population[chosen], population[index]
    return sorted(population[:take])


def _tile_source_to_pixel(
    geometry: Geometry, tile_id: int, source: int
) -> tuple[int, int]:
    tile_x = tile_id % geometry.tile_width
    tile_y = tile_id // geometry.tile_width
    return tile_x * TILE_SIZE + source % TILE_SIZE, tile_y * TILE_SIZE + source // TILE_SIZE


def _polarity(event_id: int, x: int, y: int, seed: int) -> int:
    return (event_id ^ x ^ (y << 1) ^ (seed & 1)) & 1


def _event(
    event_id: int,
    cycle: int,
    geometry: Geometry,
    tile_id: int,
    source: int,
    seed: int,
) -> Occurrence:
    x, y = _tile_source_to_pixel(geometry, tile_id, source)
    return Occurrence(
        event_id, cycle, x, y, _polarity(event_id, x, y, seed), tag=cycle
    )


def generate_workload(
    geometry: Geometry, workload: Workload | str, seed: int
) -> Iterator[Occurrence]:
    """Yield one frozen workload without constructing a dense sensor history."""

    try:
        selected_workload = Workload(workload)
    except ValueError as error:
        raise ValueError(f"unsupported workload: {workload}") from error
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise TypeError("seed must be an integer")
    if not 0 <= seed <= MASK64:
        raise ValueError("seed must fit unsigned 64 bits")

    state = (
        seed
        ^ WORKLOAD_TAGS[selected_workload]
        ^ ((geometry.width << 32) | geometry.height)
    ) & MASK64
    prng = SplitMix64(state)
    if selected_workload is Workload.HOTSPOT:
        yield from _hotspot(geometry, seed, prng)
    elif selected_workload is Workload.BURST:
        yield from _burst(geometry, seed, prng)
    elif selected_workload is Workload.SAME_PIXEL_RETRIGGER:
        yield from _same_pixel_retrigger(geometry, seed, prng)
    else:
        yield from _sustained_overload(geometry, seed, prng)


def _hotspot(
    geometry: Geometry, seed: int, prng: SplitMix64
) -> Iterator[Occurrence]:
    event_id = 0
    for dwell_start in range(0, geometry.stimulus_cycles, 64):
        tile_id = prng.bounded(geometry.tile_count)
        local_row = prng.bounded(TILE_SIZE)
        for cycle in range(dwell_start, dwell_start + 64):
            if local_row not in service_rows(tile_id, cycle):
                continue
            for local_x in range(TILE_SIZE):
                source = local_row * TILE_SIZE + local_x
                yield _event(event_id, cycle, geometry, tile_id, source, seed)
                event_id += 1


def _burst(
    geometry: Geometry, seed: int, prng: SplitMix64
) -> Iterator[Occurrence]:
    """Emit the original 48 events/tile as legal multi-cycle ingress bursts.

    The v1 generator treated a per-source repetition count as if several
    occurrences could share one physical source bit on one edge.  V2 preserves
    every selected tile and every 2/3/12 source repetition count, but expresses
    intensity as the number of simultaneously active sources and burst
    duration.  The longest source occupies 12 of each 32 available cycles.
    """

    event_id = 0
    active_count = min(geometry.tile_count, 8)
    for burst_index, burst_cycle in enumerate(
        range(0, geometry.stimulus_cycles, BURST_PERIOD_CYCLES)
    ):
        tile_ids = _select_unique_tiles(prng, geometry.tile_count, active_count)
        uniform = (burst_index & 1) == 0
        counts_by_tile: dict[int, list[int]] = {}
        for tile_id in tile_ids:
            if uniform:
                counts = [3] * 16
            else:
                hot_source = prng.bounded(16)
                cold_sources = [source for source in range(16) if source != hot_source]
                for index in range(6):
                    chosen = index + prng.bounded(15 - index)
                    cold_sources[index], cold_sources[chosen] = (
                        cold_sources[chosen],
                        cold_sources[index],
                    )
                three_event_sources = set(cold_sources[:6])
                counts = [
                    12 if source == hot_source else 3 if source in three_event_sources else 2
                    for source in range(16)
                ]
            if sum(counts) != BURST_EVENTS_PER_TILE:
                raise AssertionError("burst event budget changed")
            counts_by_tile[tile_id] = counts

        duration = max(max(counts) for counts in counts_by_tile.values())
        if duration > BURST_PERIOD_CYCLES:
            raise AssertionError("burst serialization exceeds its period")
        for offset in range(duration):
            cycle = burst_cycle + offset
            for tile_id in tile_ids:
                for source, repetitions in enumerate(counts_by_tile[tile_id]):
                    if offset < repetitions:
                        yield _event(event_id, cycle, geometry, tile_id, source, seed)
                        event_id += 1


def _same_pixel_retrigger(
    geometry: Geometry, seed: int, prng: SplitMix64
) -> Iterator[Occurrence]:
    active_count = min(geometry.tile_count, 8)
    tile_ids = _select_unique_tiles(prng, geometry.tile_count, active_count)
    targets = [(tile_id, prng.bounded(16)) for tile_id in tile_ids]
    event_id = 0
    for epoch_start in range(0, geometry.stimulus_cycles, 48):
        for cycle in range(epoch_start, epoch_start + 16):
            for tile_id, source in targets:
                yield _event(event_id, cycle, geometry, tile_id, source, seed)
                event_id += 1


def _sustained_overload(
    geometry: Geometry, seed: int, prng: SplitMix64
) -> Iterator[Occurrence]:
    active_count = min(geometry.tile_count, 8)
    tile_ids = _select_unique_tiles(prng, geometry.tile_count, active_count)
    event_id = 0
    for cycle in range(geometry.stimulus_cycles):
        for tile_id in tile_ids:
            for source in range(16):
                yield _event(event_id, cycle, geometry, tile_id, source, seed)
                event_id += 1
