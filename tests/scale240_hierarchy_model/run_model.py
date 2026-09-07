#!/usr/bin/env python3
"""Run deterministic scale240 merge-hierarchy scenarios and emit JSON."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Sequence

from .hierarchy_model import (
    PHYSICAL_STATUS,
    RESULT_STATUS,
    RTL_STATUS,
    run_named_scenario,
)


CLI_SCHEMA = "ai-semi.scale240.hierarchy-cycle-model-run/v1"


def build_report(
    geometries: Sequence[str], fan_ins: Sequence[int]
) -> dict[str, object]:
    scenarios = [
        run_named_scenario(geometry, fan_in)
        for fan_in in fan_ins
        for geometry in geometries
    ]
    return {
        "schema": CLI_SCHEMA,
        "status": RESULT_STATUS,
        "classification": "PYTHON_REFERENCE_MODEL_ONLY",
        "rtl_status": RTL_STATUS,
        "physical_status": PHYSICAL_STATUS,
        "scenario_count": len(scenarios),
        "fan_ins": list(fan_ins),
        "scenarios": scenarios,
    }


def canonical_json(report: object) -> str:
    return json.dumps(report, indent=2, sort_keys=True) + "\n"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--geometry",
        choices=("8x8", "240x180", "all"),
        default="all",
        help="topology scenario to execute",
    )
    parser.add_argument(
        "--fan-in",
        choices=("8", "12", "all"),
        default="all",
        help="merge fan-in to execute; all runs both supported values",
    )
    parser.add_argument("--output", type=Path, help="write JSON report to this path")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = _parser().parse_args(argv)
    geometries = (
        ("8x8", "240x180")
        if arguments.geometry == "all"
        else (arguments.geometry,)
    )
    fan_ins = (8, 12) if arguments.fan_in == "all" else (int(arguments.fan_in),)
    encoded = canonical_json(build_report(geometries, fan_ins))
    if arguments.output is None:
        print(encoded, end="")
    else:
        arguments.output.write_text(encoded, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
