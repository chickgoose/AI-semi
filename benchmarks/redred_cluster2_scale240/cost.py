#!/usr/bin/env python3
"""Account raw storage bits for leaf-local scale240 hybrid queues.

This is an architectural storage calculator, not a synthesis, area, timing, or
power estimator.  The shared overflow contract is a batch FIFO per leaf: one
entry stores a source mask, a polarity mask, and one occurrence tag shared by
all active source bits in that arrival clock.
"""

from __future__ import annotations

import argparse
import json
import re
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Sequence


SCHEMA = "redred.cluster2_scale240.storage_cost/v1"
STATUS = "LEAF_STORAGE_ONLY_LOWER_BOUND"
_FIELD_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")
_BATCH_RESERVED = frozenset(("source_mask", "polarity_mask", "occurrence_tag"))


def _integer(value: int, name: str, *, minimum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an integer")
    if value < minimum:
        raise ValueError(f"{name} must be >= {minimum}")
    return value


def _ceil_log2(value: int) -> int:
    """Return ceil(log2(value)) exactly for a positive integer."""

    _integer(value, "log2 value", minimum=1)
    return (value - 1).bit_length()


def _ratio(numerator: int, denominator: int) -> dict[str, int | str]:
    fraction = Fraction(numerator, denominator)
    return {
        "numerator_bits": fraction.numerator,
        "denominator_events": fraction.denominator,
        "exact_bits_per_event": (
            str(fraction.numerator)
            if fraction.denominator == 1
            else f"{fraction.numerator}/{fraction.denominator}"
        ),
    }


@dataclass(frozen=True, slots=True)
class EntryField:
    """One stored field that appears once per primary or batch entry."""

    name: str
    bits: int

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not _FIELD_NAME.fullmatch(self.name):
            raise ValueError("field name must match [A-Za-z][A-Za-z0-9_]*")
        _integer(self.bits, f"field {self.name!r} bits", minimum=1)


@dataclass(frozen=True, slots=True)
class CostParameters:
    """Inputs to the leaf-local raw-storage accounting model."""

    primary_depth: int
    overflow_depth: int
    tag_width: int
    sensor_width: int = 240
    sensor_height: int = 180
    leaf_width: int = 4
    leaf_height: int = 4
    primary_fields: tuple[EntryField, ...] = (EntryField("polarity", 1),)
    batch_common_fields: tuple[EntryField, ...] = ()

    def __post_init__(self) -> None:
        for name in (
            "primary_depth",
            "overflow_depth",
            "sensor_width",
            "sensor_height",
            "leaf_width",
            "leaf_height",
        ):
            _integer(getattr(self, name), name, minimum=1)
        _integer(self.tag_width, "tag_width", minimum=0)
        if (self.leaf_width, self.leaf_height) != (4, 4):
            raise ValueError("the selected batch FIFO contract requires a 4x4 leaf")
        if self.sensor_width % self.leaf_width:
            raise ValueError("sensor_width must be divisible by leaf_width")
        if self.sensor_height % self.leaf_height:
            raise ValueError("sensor_height must be divisible by leaf_height")

        primary_fields = tuple(self.primary_fields)
        batch_fields = tuple(self.batch_common_fields)
        object.__setattr__(self, "primary_fields", primary_fields)
        object.__setattr__(self, "batch_common_fields", batch_fields)
        if not all(isinstance(field, EntryField) for field in primary_fields):
            raise TypeError("primary_fields entries must be EntryField values")
        if not all(isinstance(field, EntryField) for field in batch_fields):
            raise TypeError("batch_common_fields entries must be EntryField values")
        if not primary_fields:
            raise ValueError("primary_fields must include polarity")
        if sum(field.name == "polarity" for field in primary_fields) != 1:
            raise ValueError("primary_fields must contain exactly one polarity field")
        polarity = next(field for field in primary_fields if field.name == "polarity")
        if polarity.bits != 1:
            raise ValueError("the selected batch contract requires one polarity bit/event")
        self._check_unique(primary_fields, "primary_fields")
        self._check_unique(batch_fields, "batch_common_fields")
        for field in primary_fields:
            if field.name == "occurrence_tag":
                raise ValueError("occurrence_tag is supplied by tag_width")
        for field in batch_fields:
            if field.name in _BATCH_RESERVED:
                raise ValueError(f"batch field {field.name!r} is reserved by the contract")

    @staticmethod
    def _check_unique(fields: tuple[EntryField, ...], name: str) -> None:
        field_names = [field.name for field in fields]
        if len(field_names) != len(set(field_names)):
            raise ValueError(f"{name} names must be unique")


def _field_rows(fields: Sequence[EntryField]) -> list[dict[str, int | str]]:
    return [{"name": field.name, "bits": field.bits} for field in fields]


def account_storage(parameters: CostParameters) -> dict[str, object]:
    """Return exact leaf-only storage counts for *parameters*.

    The returned document contains integers and exact rational strings only;
    it intentionally contains no technology or PPA extrapolation.
    """

    pixels = parameters.sensor_width * parameters.sensor_height
    leaf_sources = parameters.leaf_width * parameters.leaf_height
    leaf_columns = parameters.sensor_width // parameters.leaf_width
    leaf_rows = parameters.sensor_height // parameters.leaf_height
    leaves = leaf_columns * leaf_rows

    tag_field = (
        EntryField("occurrence_tag", parameters.tag_width)
        if parameters.tag_width
        else None
    )
    primary_fields = list(parameters.primary_fields)
    if tag_field is not None:
        primary_fields.append(tag_field)
    primary_entry_bits = sum(field.bits for field in primary_fields)
    primary_counter_width = _ceil_log2(parameters.primary_depth + 1)
    primary_payload_leaf = leaf_sources * parameters.primary_depth * primary_entry_bits
    primary_counter_leaf = leaf_sources * primary_counter_width
    primary_total_leaf = primary_payload_leaf + primary_counter_leaf
    primary_capacity_leaf = leaf_sources * parameters.primary_depth

    source_mask = EntryField("source_mask", leaf_sources)
    polarity_mask = EntryField("polarity_mask", leaf_sources)
    batch_fields = [source_mask, polarity_mask]
    if tag_field is not None:
        batch_fields.append(tag_field)
    batch_fields.extend(parameters.batch_common_fields)
    batch_entry_bits = sum(field.bits for field in batch_fields)
    overflow_pointer_width = _ceil_log2(parameters.overflow_depth)
    overflow_count_width = _ceil_log2(parameters.overflow_depth + 1)
    overflow_payload_leaf = parameters.overflow_depth * batch_entry_bits
    overflow_read_pointer_leaf = overflow_pointer_width
    overflow_write_pointer_leaf = overflow_pointer_width
    overflow_count_leaf = overflow_count_width
    overflow_control_leaf = (
        overflow_read_pointer_leaf + overflow_write_pointer_leaf + overflow_count_leaf
    )
    overflow_total_leaf = overflow_payload_leaf + overflow_control_leaf
    combined_total_leaf = primary_total_leaf + overflow_total_leaf

    def array(bits_per_leaf: int) -> int:
        return leaves * bits_per_leaf

    sparse_overflow_events_leaf = parameters.overflow_depth
    dense_overflow_events_leaf = parameters.overflow_depth * leaf_sources
    sparse_hybrid_events_leaf = primary_capacity_leaf + sparse_overflow_events_leaf
    dense_hybrid_events_leaf = primary_capacity_leaf + dense_overflow_events_leaf

    result: dict[str, object] = {
        "schema": SCHEMA,
        "status": STATUS,
        "claim_scope": {
            "classification": "RAW_ARCHITECTURAL_STORAGE_BITS",
            "boundary": "PRIMARY_AND_LEAF_LOCAL_BATCH_FIFO_STORAGE_ONLY",
            "shared_overflow_contract": "PER_LEAF_ARRIVAL_CLOCK_BATCH_FIFO",
            "not_claimed": [
                "mapped_area",
                "placed_or_routed_area",
                "timing",
                "power",
                "frequency",
                "full_array_physical_implementation",
            ],
            "excluded_from_bits": [
                "arbitration_and_compaction_logic",
                "output_and_aggregation_pipeline",
                "clock_reset_and_scan",
                "ecc_or_parity",
                "routing_and_physical_overhead",
            ],
        },
        "parameters": {
            "primary_depth": parameters.primary_depth,
            "OV_DEPTH": parameters.overflow_depth,
            "TAG_W": parameters.tag_width,
            "sensor_width": parameters.sensor_width,
            "sensor_height": parameters.sensor_height,
            "leaf_width": parameters.leaf_width,
            "leaf_height": parameters.leaf_height,
            "primary_fields": _field_rows(parameters.primary_fields),
            "batch_common_fields": _field_rows(parameters.batch_common_fields),
        },
        "geometry": {
            "pixels": pixels,
            "leaf_sources": leaf_sources,
            "leaf_columns": leaf_columns,
            "leaf_rows": leaf_rows,
            "leaves": leaves,
        },
        "primary": {
            "organization": "DEDICATED_SHIFT_SLOTS_PER_PIXEL",
            "entry_fields": _field_rows(primary_fields),
            "entry_bits": primary_entry_bits,
            "payload_bits_per_leaf": primary_payload_leaf,
            "payload_bits_array": array(primary_payload_leaf),
            "occupancy_counter_width": primary_counter_width,
            "occupancy_counter_bits_per_leaf": primary_counter_leaf,
            "occupancy_counter_bits_array": array(primary_counter_leaf),
            "pointer_bits_per_leaf": 0,
            "pointer_model": "NO_PRIMARY_POINTERS_SHIFT_SLOT_LOWER_BOUND",
            "total_bits_per_leaf": primary_total_leaf,
            "total_bits_array": array(primary_total_leaf),
            "event_capacity_per_leaf": primary_capacity_leaf,
            "event_capacity_array": array(primary_capacity_leaf),
            "allocated_bits_per_capacity_event": _ratio(
                primary_total_leaf, primary_capacity_leaf
            ),
        },
        "shared_batch_fifo": {
            "organization": "ONE_FIFO_PER_LEAF_ONE_ENTRY_PER_ARRIVAL_CLOCK",
            "entry_semantics": (
                "source_mask active bits are separate events; polarity_mask bits "
                "align by source; occurrence_tag is common to the batch"
            ),
            "entry_fields": _field_rows(batch_fields),
            "source_mask_bits_per_entry": leaf_sources,
            "polarity_mask_bits_per_entry": leaf_sources,
            "common_tag_bits_per_entry": parameters.tag_width,
            "entry_bits": batch_entry_bits,
            "batch_payload_bits_per_leaf": overflow_payload_leaf,
            "batch_payload_bits_array": array(overflow_payload_leaf),
            "read_pointer_width": overflow_pointer_width,
            "read_pointer_bits_per_leaf": overflow_read_pointer_leaf,
            "read_pointer_bits_array": array(overflow_read_pointer_leaf),
            "write_pointer_width": overflow_pointer_width,
            "write_pointer_bits_per_leaf": overflow_write_pointer_leaf,
            "write_pointer_bits_array": array(overflow_write_pointer_leaf),
            "occupancy_count_width": overflow_count_width,
            "occupancy_count_bits_per_leaf": overflow_count_leaf,
            "occupancy_count_bits_array": array(overflow_count_leaf),
            "control_bits_per_leaf": overflow_control_leaf,
            "control_bits_array": array(overflow_control_leaf),
            "total_bits_per_leaf": overflow_total_leaf,
            "total_bits_array": array(overflow_total_leaf),
            "batch_capacity_per_leaf": parameters.overflow_depth,
            "batch_capacity_array": array(parameters.overflow_depth),
            "sparse_worst_case": {
                "active_events_per_batch": 1,
                "overflow_event_capacity_per_leaf": sparse_overflow_events_leaf,
                "overflow_event_capacity_array": array(sparse_overflow_events_leaf),
                "hybrid_event_capacity_per_leaf": sparse_hybrid_events_leaf,
                "hybrid_event_capacity_array": array(sparse_hybrid_events_leaf),
                "entry_payload_bits_per_active_event": _ratio(batch_entry_bits, 1),
                "allocated_overflow_bits_per_active_event": _ratio(
                    overflow_total_leaf, sparse_overflow_events_leaf
                ),
            },
            "dense_best_case": {
                "active_events_per_batch": leaf_sources,
                "overflow_event_capacity_per_leaf": dense_overflow_events_leaf,
                "overflow_event_capacity_array": array(dense_overflow_events_leaf),
                "hybrid_event_capacity_per_leaf": dense_hybrid_events_leaf,
                "hybrid_event_capacity_array": array(dense_hybrid_events_leaf),
                "entry_payload_bits_per_active_event": _ratio(
                    batch_entry_bits, leaf_sources
                ),
                "allocated_overflow_bits_per_active_event": _ratio(
                    overflow_total_leaf, dense_overflow_events_leaf
                ),
            },
        },
        "leaf_only_lower_bounds": {
            "label": STATUS,
            "primary_bits_per_leaf": primary_total_leaf,
            "shared_batch_bits_per_leaf": overflow_total_leaf,
            "combined_bits_per_leaf": combined_total_leaf,
            "primary_bits_array": array(primary_total_leaf),
            "shared_batch_bits_array": array(overflow_total_leaf),
            "combined_bits_array": array(combined_total_leaf),
            "note": (
                "Raw storage only. These integers are not mapped/P&R area or a "
                "linear PPA extrapolation."
            ),
        },
    }
    return result


def _parse_field(text: str) -> EntryField:
    for separator in ("=", ":"):
        if separator in text:
            name, raw_bits = text.split(separator, 1)
            try:
                bits = int(raw_bits, 10)
            except ValueError as error:
                raise argparse.ArgumentTypeError(
                    f"field {text!r} width must be an integer"
                ) from error
            try:
                return EntryField(name, bits)
            except (TypeError, ValueError) as error:
                raise argparse.ArgumentTypeError(str(error)) from error
    raise argparse.ArgumentTypeError("field must use NAME=BITS or NAME:BITS")


def _positive(text: str) -> int:
    try:
        value = int(text, 10)
    except ValueError as error:
        raise argparse.ArgumentTypeError("must be an integer") from error
    if value < 1:
        raise argparse.ArgumentTypeError("must be >= 1")
    return value


def _nonnegative(text: str) -> int:
    try:
        value = int(text, 10)
    except ValueError as error:
        raise argparse.ArgumentTypeError("must be an integer") from error
    if value < 0:
        raise argparse.ArgumentTypeError("must be >= 0")
    return value


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--primary-depth", type=_positive, required=True)
    parser.add_argument("--ov-depth", type=_positive, required=True, dest="overflow_depth")
    parser.add_argument("--tag-w", type=_nonnegative, required=True, dest="tag_width")
    parser.add_argument("--sensor-width", type=_positive, default=240)
    parser.add_argument("--sensor-height", type=_positive, default=180)
    parser.add_argument("--leaf-width", type=_positive, default=4)
    parser.add_argument("--leaf-height", type=_positive, default=4)
    parser.add_argument(
        "--primary-field",
        type=_parse_field,
        action="append",
        help="repeatable non-tag primary entry field; default: polarity=1",
    )
    parser.add_argument(
        "--batch-common-field",
        type=_parse_field,
        action="append",
        default=[],
        help="repeatable field stored once per batch in addition to masks and tag",
    )
    parser.add_argument("--output", type=Path, help="write canonical JSON to this path")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    primary_fields = (
        tuple(args.primary_field)
        if args.primary_field is not None
        else (EntryField("polarity", 1),)
    )
    try:
        parameters = CostParameters(
            primary_depth=args.primary_depth,
            overflow_depth=args.overflow_depth,
            tag_width=args.tag_width,
            sensor_width=args.sensor_width,
            sensor_height=args.sensor_height,
            leaf_width=args.leaf_width,
            leaf_height=args.leaf_height,
            primary_fields=primary_fields,
            batch_common_fields=tuple(args.batch_common_field),
        )
    except (TypeError, ValueError) as error:
        build_parser().error(str(error))
    document = account_storage(parameters)
    encoded = json.dumps(document, indent=2, sort_keys=True) + "\n"
    if args.output is None:
        print(encoded, end="")
    else:
        args.output.write_text(encoded, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
