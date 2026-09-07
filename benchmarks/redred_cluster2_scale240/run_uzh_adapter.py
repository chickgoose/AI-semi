"""CLI for the streaming exact-decimal UZH DAVIS240C scale240 adapter."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from .uzh_adapter import (
    AdapterConfig,
    UZHAdapterError,
    build_manifest,
    canonical_json_bytes,
    scan_events,
)


def _positive_int(text: str) -> int:
    try:
        value = int(text, 10)
    except ValueError as error:
        raise argparse.ArgumentTypeError("must be a base-10 integer") from error
    if value <= 0:
        raise argparse.ArgumentTypeError("must be positive")
    return value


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
        raise UZHAdapterError(f"cannot exclusively create {label}: {error}") from error


def _preflight_outputs(source: str, manifest: str | None, receipt: str | None) -> None:
    outputs = [("manifest", manifest), ("receipt", receipt)]
    source_identity = os.path.realpath(source)
    normalized: dict[str, str] = {}
    for label, path in outputs:
        if path is None:
            continue
        identity = os.path.realpath(path)
        if identity == source_identity:
            raise UZHAdapterError(f"{label} output must not alias the events source")
        if identity in normalized:
            raise UZHAdapterError(
                f"{label} output must not alias the {normalized[identity]} output"
            )
        normalized[identity] = label
        try:
            Path(path).lstat()
        except FileNotFoundError:
            pass
        except OSError as error:
            raise UZHAdapterError(f"cannot inspect {label} output: {error}") from error
        else:
            raise UZHAdapterError(f"{label} output already exists; refusing to overwrite")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--events", required=True, help="caller-supplied events.txt path")
    parser.add_argument("--source-sha256", required=True, help="required lowercase SHA-256")
    parser.add_argument("--clock-period-ps", required=True, type=_positive_int)
    parser.add_argument("--tag-width", type=_positive_int, default=16)
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument("--full-file", action="store_true")
    selection.add_argument(
        "--window-start",
        help="inclusive exact-decimal timestamp; requires --window-end",
    )
    parser.add_argument("--window-end", help="exclusive exact-decimal timestamp")
    parser.add_argument("--manifest-out")
    parser.add_argument("--receipt-out")
    arguments = parser.parse_args(argv)

    if arguments.full_file and arguments.window_end is not None:
        parser.error("--window-end is invalid with --full-file")
    if arguments.window_start is not None and arguments.window_end is None:
        parser.error("--window-start requires --window-end")

    try:
        _preflight_outputs(
            arguments.events, arguments.manifest_out, arguments.receipt_out
        )
        config = AdapterConfig(
            events_path=arguments.events,
            required_sha256=arguments.source_sha256,
            clock_period_ps=arguments.clock_period_ps,
            tag_width=arguments.tag_width,
            window_start=arguments.window_start,
            window_end=arguments.window_end,
        )
        manifest = build_manifest(config)
        receipt = scan_events(config)
        manifest_payload = canonical_json_bytes(manifest)
        receipt_payload = canonical_json_bytes(receipt)
        if arguments.manifest_out:
            _write_exclusive(arguments.manifest_out, manifest_payload, "manifest")
        if arguments.receipt_out:
            _write_exclusive(arguments.receipt_out, receipt_payload, "receipt")
        sys.stdout.buffer.write(receipt_payload)
        return 0
    except (UZHAdapterError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
