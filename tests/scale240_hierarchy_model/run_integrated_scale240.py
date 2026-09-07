#!/usr/bin/env python3
"""Run exact 240x180 finite-leaf hierarchy workloads and emit JSON."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Sequence

from .hierarchy_model import PHYSICAL_STATUS, RTL_STATUS
from .integrated_scale240_model import (
    SCALE240_INTEGRATED_STATUS,
    run_all_scale240_workloads,
)


CLI_SCHEMA = "ai-semi.scale240.integrated-full-run/v1"


def build_report() -> dict[str, object]:
    workloads = run_all_scale240_workloads()
    return {
        "schema": CLI_SCHEMA,
        "status": SCALE240_INTEGRATED_STATUS,
        "classification": "PYTHON_INTEGRATED_REFERENCE_MODEL_ONLY",
        "rtl_status": RTL_STATUS,
        "physical_status": PHYSICAL_STATUS,
        "workload_count": len(workloads),
        "workloads": workloads,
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
