"""Command-line JSON emitter for the candidate-neutral buffer model."""

from __future__ import annotations

import argparse
import hashlib
import sys

from .buffer_model import (
    CLAIM_SCOPE,
    OV_DEPTHS,
    ReadyPattern,
    Variant,
    canonical_json_bytes,
    run_generated,
)
from .workloads import Geometry, Workload


def _seed(value: str) -> int:
    try:
        parsed = int(value, 0)
    except ValueError as error:
        raise argparse.ArgumentTypeError("seed must be an integer") from error
    if not 0 <= parsed < 1 << 64:
        raise argparse.ArgumentTypeError("seed must fit unsigned 64 bits")
    return parsed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--geometry", choices=("8x8", "240x180"), required=True)
    parser.add_argument("--workload", choices=[item.value for item in Workload], required=True)
    parser.add_argument("--seed", type=_seed, required=True)
    parser.add_argument(
        "--variant",
        choices=("all",) + tuple(item.value for item in Variant),
        default="all",
    )
    parser.add_argument("--ov-depth", choices=OV_DEPTHS, type=int)
    parser.add_argument(
        "--ready-pattern",
        choices=[pattern.value for pattern in ReadyPattern],
        default=ReadyPattern.ALWAYS_READY.value,
    )
    parser.add_argument("--tag-width", type=int, default=16)
    parser.add_argument("--capture-ledgers", action="store_true")
    arguments = parser.parse_args(argv)

    geometry = Geometry.small() if arguments.geometry == "8x8" else Geometry.scale240()
    if arguments.variant == "all":
        configurations = [(Variant.D2, None), (Variant.D4, None)] + [
            (Variant.D2_BATCH, depth)
            for depth in ((arguments.ov_depth,) if arguments.ov_depth else OV_DEPTHS)
        ]
    else:
        variant = Variant(arguments.variant)
        if variant is Variant.D2_BATCH and arguments.ov_depth is None:
            parser.error("--variant D2_BATCH requires --ov-depth")
        if variant is not Variant.D2_BATCH and arguments.ov_depth is not None:
            parser.error("--ov-depth is valid only with D2_BATCH or all")
        configurations = [(variant, arguments.ov_depth)]
    results = [
        run_generated(
            geometry,
            arguments.workload,
            arguments.seed,
            variant,
            ov_depth=ov_depth,
            ready_pattern=arguments.ready_pattern,
            tag_width=arguments.tag_width,
            capture_ledgers=arguments.capture_ledgers,
        )
        for variant, ov_depth in configurations
    ]
    output: dict[str, object] = {
        "claim_scope": CLAIM_SCOPE,
        "physical_status": "NOT_EVALUATED",
        "results": results,
        "rtl_status": "NOT_EVALUATED",
        "schema": "redred.cluster2_scale240.buffer_cycle_comparison/v1",
    }
    output["result_sha256"] = hashlib.sha256(canonical_json_bytes(output)).hexdigest()
    sys.stdout.buffer.write(canonical_json_bytes(output))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
