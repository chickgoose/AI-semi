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


def main() -> int:
    try:
        schema = load_schema()
        validate_architecture(load_json(ARCHITECTURE_PATH), schema)
        validate_runtime_parameters({"OV_DEPTH": 1, "TAG_W": 1}, schema)
        validate_batch({"source_mask": 1, "polarity_mask": 1,
                        "occurrence_tag": 0}, 1, schema)
    except ContractValidationError as exc:
        print(f"SCALE240_CLUSTER2_LEAF_OVERFLOW_FAIL: {exc}")
        return 1
    print("SCALE240_CLUSTER2_LEAF_OVERFLOW_PASS primary_depth=2 "
          "overflow_scope=leaf full_scale_lossless=0")
    return 0


if __name__ == "__main__":
    sys.exit(main())
