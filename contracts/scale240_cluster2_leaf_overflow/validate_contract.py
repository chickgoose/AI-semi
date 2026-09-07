#!/usr/bin/env python3
"""Validate the frozen scale240 leaf-overflow architecture and runtime batches."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator


CONTRACT_DIR = Path(__file__).resolve().parent
SCHEMA_PATH = CONTRACT_DIR / "architecture.schema.json"
ARCHITECTURE_PATH = CONTRACT_DIR / "architecture.json"


class ContractValidationError(ValueError):
    """Raised when schema or cross-field semantics are invalid."""


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ContractValidationError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def load_json(path: Path) -> dict[str, Any]:
    try:
        with path.open("r", encoding="utf-8") as stream:
            value = json.load(stream, object_pairs_hook=_reject_duplicate_keys)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ContractValidationError(f"cannot read {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise ContractValidationError(f"JSON root must be an object: {path}")
    return value


def load_schema() -> dict[str, Any]:
    schema = load_json(SCHEMA_PATH)
    Draft202012Validator.check_schema(schema)
    return schema


def validate_architecture(document: dict[str, Any],
                          schema: dict[str, Any] | None = None) -> None:
    schema = schema or load_schema()
    errors = sorted(Draft202012Validator(schema).iter_errors(document),
                    key=lambda item: list(item.absolute_path))
    if errors:
        error = errors[0]
        location = ".".join(str(part) for part in error.absolute_path) or "$"
        raise ContractValidationError(f"architecture.{location}: {error.message}")


def _defs_validator(name: str, schema: dict[str, Any]) -> Draft202012Validator:
    return Draft202012Validator(schema["$defs"][name])


def validate_runtime_parameters(parameters: dict[str, Any],
                                schema: dict[str, Any] | None = None) -> None:
    schema = schema or load_schema()
    errors = list(_defs_validator("runtime_parameters", schema).iter_errors(parameters))
    if errors:
        raise ContractValidationError(f"runtime parameters: {errors[0].message}")


def validate_batch(batch: dict[str, Any], tag_w: int,
                   schema: dict[str, Any] | None = None) -> None:
    schema = schema or load_schema()
    validate_runtime_parameters({"OV_DEPTH": 1, "TAG_W": tag_w}, schema)
    errors = list(_defs_validator("batch", schema).iter_errors(batch))
    if errors:
        raise ContractValidationError(f"batch: {errors[0].message}")

    source_mask = batch["source_mask"]
    polarity_mask = batch["polarity_mask"]
    occurrence_tag = batch["occurrence_tag"]
    if polarity_mask & ~source_mask:
        raise ContractValidationError("batch polarity is nonzero outside source_mask")
    if occurrence_tag >= 1 << tag_w:
        raise ContractValidationError("batch occurrence_tag does not fit TAG_W")


def validate_row_packet(packet: dict[str, Any], tag_w: int,
                        schema: dict[str, Any] | None = None) -> None:
    schema = schema or load_schema()
    validate_runtime_parameters({"OV_DEPTH": 1, "TAG_W": tag_w}, schema)
    errors = list(_defs_validator("row_packet", schema).iter_errors(packet))
    if errors:
        raise ContractValidationError(f"row packet: {errors[0].message}")

    col_mask = packet["col_mask"]
    if packet["pol_mask"] & ~col_mask:
        raise ContractValidationError("row packet polarity is nonzero outside col_mask")
    for column, tag in enumerate(packet["tags"]):
        if tag >= 1 << tag_w:
            raise ContractValidationError("row packet tag does not fit TAG_W")
        if not (col_mask >> column) & 1 and tag != 0:
            raise ContractValidationError("row packet tag is nonzero outside col_mask")


def compute_direct_mask(offered_mask: int, primary_occupancy: list[int],
                        lane_load_mask: int, promote_mask: int,
                        overflow_contains_pre: int) -> int:
    """Executable admission equation after lane load and older promotion."""
    if len(primary_occupancy) != 16 or any(value not in (0, 1, 2)
                                           for value in primary_occupancy):
        raise ContractValidationError("primary occupancy must be 16 values in 0..2")
    for name, value in (("offered_mask", offered_mask),
                        ("lane_load_mask", lane_load_mask),
                        ("promote_mask", promote_mask),
                        ("overflow_contains_pre", overflow_contains_pre)):
        if type(value) is not int or value < 0 or value > 0xFFFF:
            raise ContractValidationError(f"{name} must be a 16-bit mask")

    direct_mask = 0
    for source, occupancy in enumerate(primary_occupancy):
        loaded = (lane_load_mask >> source) & 1
        promoted = (promote_mask >> source) & 1
        after_older_moves = occupancy - loaded + promoted
        if after_older_moves < 0 or after_older_moves > 2:
            raise ContractValidationError("lane-load/promotion occupancy is illegal")
        if ((offered_mask >> source) & 1
                and ((overflow_contains_pre >> source) & 1) == 0
                and after_older_moves < 2):
            direct_mask |= 1 << source
    return direct_mask


def main() -> int:
    try:
        schema = load_schema()
        validate_architecture(load_json(ARCHITECTURE_PATH), schema)
        validate_runtime_parameters({"OV_DEPTH": 1, "TAG_W": 1}, schema)
        validate_batch({"source_mask": 1, "polarity_mask": 1,
                        "occurrence_tag": 0}, 1, schema)
        validate_row_packet({"tile": 0, "row": 0, "col_mask": 1,
                             "pol_mask": 1, "tags": [0, 0, 0, 0]},
                            1, schema)
        if compute_direct_mask(1, [2] + [0] * 15, 1, 0, 0) != 1:
            raise ContractValidationError("same-edge lane-load direct credit is absent")
    except ContractValidationError as exc:
        print(f"SCALE240_CLUSTER2_LEAF_OVERFLOW_FAIL: {exc}")
        return 1
    print("SCALE240_CLUSTER2_LEAF_OVERFLOW_PASS primary_depth=2 "
          "overflow_scope=leaf full_scale_lossless=0")
    return 0


if __name__ == "__main__":
    sys.exit(main())
