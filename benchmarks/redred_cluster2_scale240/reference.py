"""Exact, topology-neutral 4x4 tiling reference for a 240x180 sensor.

This module describes only coordinate representation.  It deliberately has no
lane, arbitration, timing, or RTL policy.  A sensor pixel ``(x, y)`` maps to a
tile and a coordinate within that tile as::

    tile_x = x // 4       local_x = x % 4
    tile_y = y // 4       local_y = y % 4

A row-bitmap record addresses one local row in one tile.  Each asserted bit
``column_mask[local_x]`` expands to one sensor event.  The corresponding bit
of ``polarity_mask`` is that event's binary polarity; polarity-mask bits for
unselected columns are intentionally ignored.
"""

from __future__ import annotations

from dataclasses import dataclass


SENSOR_WIDTH = 240
SENSOR_HEIGHT = 180
TILE_SIZE = 4
TILE_WIDTH = SENSOR_WIDTH // TILE_SIZE
TILE_HEIGHT = SENSOR_HEIGHT // TILE_SIZE
_LOCAL_MASK = (1 << TILE_SIZE) - 1


def _bounded_integer(value: int, name: str, upper_bound: int) -> int:
    """Return *value* after strict integer and half-open range validation."""

    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an integer")
    if not 0 <= value < upper_bound:
        raise ValueError(f"{name} must be in [0, {upper_bound})")
    return value


@dataclass(frozen=True, slots=True)
class TileLocalCoordinate:
    """A coordinate in the 60x45 tile grid and its 4x4 tile-local position."""

    tile_x: int
    tile_y: int
    local_x: int
    local_y: int

    def __post_init__(self) -> None:
        _bounded_integer(self.tile_x, "tile_x", TILE_WIDTH)
        _bounded_integer(self.tile_y, "tile_y", TILE_HEIGHT)
        _bounded_integer(self.local_x, "local_x", TILE_SIZE)
        _bounded_integer(self.local_y, "local_y", TILE_SIZE)


@dataclass(frozen=True, slots=True)
class RowBitmapRecord:
    """One tile-local row bitmap with a polarity bit for every column.

    ``column_mask`` and ``polarity_mask`` are four-bit unsigned integers.  An
    empty column mask is legal and expands to no events.  Only polarity bits
    selected by ``column_mask`` carry meaning.
    """

    tile_x: int
    tile_y: int
    local_row: int
    column_mask: int
    polarity_mask: int

    def __post_init__(self) -> None:
        _bounded_integer(self.tile_x, "tile_x", TILE_WIDTH)
        _bounded_integer(self.tile_y, "tile_y", TILE_HEIGHT)
        _bounded_integer(self.local_row, "local_row", TILE_SIZE)
        _bounded_integer(self.column_mask, "column_mask", _LOCAL_MASK + 1)
        _bounded_integer(self.polarity_mask, "polarity_mask", _LOCAL_MASK + 1)


@dataclass(frozen=True, slots=True)
class PolarizedPixel:
    """One expanded sensor-space event with binary polarity."""

    x: int
    y: int
    polarity: int

    def __post_init__(self) -> None:
        _bounded_integer(self.x, "x", SENSOR_WIDTH)
        _bounded_integer(self.y, "y", SENSOR_HEIGHT)
        _bounded_integer(self.polarity, "polarity", 2)


def pixel_to_tile_local(x: int, y: int) -> TileLocalCoordinate:
    """Map one 240x180 sensor coordinate to its exact 4x4 tile coordinate."""

    checked_x = _bounded_integer(x, "x", SENSOR_WIDTH)
    checked_y = _bounded_integer(y, "y", SENSOR_HEIGHT)
    return TileLocalCoordinate(
        tile_x=checked_x // TILE_SIZE,
        tile_y=checked_y // TILE_SIZE,
        local_x=checked_x % TILE_SIZE,
        local_y=checked_y % TILE_SIZE,
    )


def tile_local_to_pixel(
    tile_x: int,
    tile_y: int,
    local_x: int,
    local_y: int,
) -> tuple[int, int]:
    """Invert :func:`pixel_to_tile_local` and return sensor ``(x, y)``."""

    coordinate = TileLocalCoordinate(tile_x, tile_y, local_x, local_y)
    return (
        coordinate.tile_x * TILE_SIZE + coordinate.local_x,
        coordinate.tile_y * TILE_SIZE + coordinate.local_y,
    )


def expand_row_bitmap(record: RowBitmapRecord) -> tuple[PolarizedPixel, ...]:
    """Expand a row bitmap into sensor events in ascending local-column order."""

    if not isinstance(record, RowBitmapRecord):
        raise TypeError("record must be a RowBitmapRecord")

    events = []
    for local_x in range(TILE_SIZE):
        if record.column_mask & (1 << local_x):
            x, y = tile_local_to_pixel(
                record.tile_x,
                record.tile_y,
                local_x,
                record.local_row,
            )
            events.append(
                PolarizedPixel(
                    x=x,
                    y=y,
                    polarity=(record.polarity_mask >> local_x) & 1,
                )
            )
    return tuple(events)
