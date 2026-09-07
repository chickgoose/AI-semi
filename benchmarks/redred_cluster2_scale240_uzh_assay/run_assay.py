"""CLI for one scale240 UZH loss-assay case or its frozen matrix manifest."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from benchmarks.redred_cluster2_scale240.uzh_adapter import (
    AdapterConfig,
    UZHAdapterError,
    canonical_json_bytes,
)

from .assay import (
    AssayConfig,
    AssayError,
    SUPPORTED_CLOCK_PERIODS_PS,
    SUPPORTED_OV_DEPTHS,
    build_matrix_manifest,
    canonical_ablation_result_json,
    canonical_result_json,
    run_ablation_comparison,
    run_assay,
)


def _write_exclusive(path: str, payload: bytes, label: str) -> None:
    flags = (
        os.O_WRONLY
        | os.O_CREAT
        | os.O_EXCL
        | getattr(os, "O_CLOEXEC", 0)
        | getattr(os, "O_NOFOLLOW", 0)
    )
    try:
        descriptor = os.open(path, flags, 0o444)
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
    except OSError as error:
        raise AssayError(f"cannot exclusively create {label}: {error}") from error


def _preflight_outputs(
    source: str, manifest: str | None, result: str | None
) -> None:
    source_identity = os.path.realpath(source)
    normalized: dict[str, str] = {}
    for label, path in (("manifest", manifest), ("result", result)):
        if path is None:
            continue
        identity = os.path.realpath(path)
        if identity == source_identity:
            raise AssayError(f"{label} output must not alias the events source")
        if identity in normalized:
            raise AssayError(
                f"{label} output must not alias the {normalized[identity]} output"
            )
        normalized[identity] = label
        try:
            Path(path).lstat()
        except FileNotFoundError:
            pass
        except OSError as error:
            raise AssayError(f"cannot inspect {label} output: {error}") from error
        else:
            raise AssayError(f"{label} output already exists; refusing to overwrite")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--events", required=True, help="caller-supplied events.txt path")
    parser.add_argument(
        "--source-sha256", required=True, help="required lowercase source SHA-256"
    )
    parser.add_argument(
        "--clock-period-ps", type=int, choices=SUPPORTED_CLOCK_PERIODS_PS
    )
    parser.add_argument("--ov-depth", type=int, choices=SUPPORTED_OV_DEPTHS)
    parser.add_argument("--tag-width", type=int, default=16)
    parser.add_argument(
        "--ablation-comparison",
        action="store_true",
        help=(
            "run paired D2_NO_SHARED_ABLATION versus frozen D2_BATCH_OV4; "
            "does not accept --ov-depth"
        ),
    )
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument("--full-file", action="store_true")
    selection.add_argument(
        "--window-start",
        help="inclusive exact-decimal timestamp; requires --window-end",
    )
    selection.add_argument(
        "--manifest-only",
        action="store_true",
        help="emit the frozen 12-case plan without opening the source",
    )
    parser.add_argument("--window-end", help="exclusive exact-decimal timestamp")
    parser.add_argument("--manifest-out")
    parser.add_argument("--result-out")
    arguments = parser.parse_args(argv)

    if arguments.manifest_only:
        if (
            arguments.window_end is not None
            or arguments.result_out is not None
            or arguments.ablation_comparison
        ):
            parser.error(
                "--manifest-only does not accept --window-end, --result-out, "
                "or --ablation-comparison"
            )
    else:
        if arguments.clock_period_ps is None:
            parser.error("an assay run requires --clock-period-ps")
        if arguments.ablation_comparison:
            if arguments.ov_depth is not None:
                parser.error("--ablation-comparison does not accept --ov-depth")
        elif arguments.ov_depth is None:
            parser.error("a single-variant assay requires --ov-depth")
        if arguments.full_file and arguments.window_end is not None:
            parser.error("--window-end is invalid with --full-file")
        if arguments.window_start is not None and arguments.window_end is None:
            parser.error("--window-start requires --window-end")

    try:
        _preflight_outputs(
            arguments.events, arguments.manifest_out, arguments.result_out
        )
        manifest = build_matrix_manifest(
            arguments.events, arguments.source_sha256
        )
        manifest_payload = canonical_json_bytes(manifest)
        if arguments.manifest_only:
            if arguments.manifest_out:
                _write_exclusive(
                    arguments.manifest_out, manifest_payload, "manifest"
                )
            sys.stdout.buffer.write(manifest_payload)
            return 0

        adapter_config = AdapterConfig(
            events_path=arguments.events,
            required_sha256=arguments.source_sha256,
            clock_period_ps=arguments.clock_period_ps,
            tag_width=arguments.tag_width,
            window_start=arguments.window_start,
            window_end=arguments.window_end,
        )
        assay_config = AssayConfig(
            clock_period_ps=arguments.clock_period_ps,
            ov_depth_batches=(
                4 if arguments.ablation_comparison else arguments.ov_depth
            ),
            tag_width=arguments.tag_width,
        )
        if arguments.ablation_comparison:
            result = run_ablation_comparison(adapter_config, assay_config)
            result_payload = canonical_ablation_result_json(result)
        else:
            result = run_assay(adapter_config, assay_config)
            result_payload = canonical_result_json(result)
        if arguments.manifest_out:
            _write_exclusive(arguments.manifest_out, manifest_payload, "manifest")
        if arguments.result_out:
            _write_exclusive(arguments.result_out, result_payload, "result")
        sys.stdout.buffer.write(result_payload)
        return 0
    except (AssayError, UZHAdapterError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
