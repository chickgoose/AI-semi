#!/usr/bin/env python3
"""Run finite-leaf integrated 8x8 stress scenarios and emit JSON."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Sequence

from .hierarchy_model import PHYSICAL_STATUS, RTL_STATUS
from .integrated_8x8_model import (
    INTEGRATED_STATUS,
    run_independent_stalls,
    run_sustained_overload,
)


CLI_SCHEMA = "ai-semi.scale240.integrated-8x8-run/v1"


def build_report() -> dict[str, object]:
    scenarios = []
    for name, run in (
        ("SUSTAINED_OVERLOAD", run_sustained_overload),
        ("INDEPENDENT_ROOT_STALLS", run_independent_stalls),
    ):
        receipt = run()
        receipt["name"] = name
        scenarios.append(receipt)
    return {
        "schema": CLI_SCHEMA,
        "status": INTEGRATED_STATUS,
        "classification": "PYTHON_INTEGRATED_REFERENCE_MODEL_ONLY",
        "rtl_status": RTL_STATUS,
        "physical_status": PHYSICAL_STATUS,
        "scenario_count": len(scenarios),
        "scenarios": scenarios,
    }


def canonical_json(report: object) -> str:
    return json.dumps(report, indent=2, sort_keys=True) + "\n"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="write JSON report here")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = _parser().parse_args(argv)
    encoded = canonical_json(build_report())
    if arguments.output is None:
        print(encoded, end="")
    else:
        arguments.output.write_text(encoded, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
