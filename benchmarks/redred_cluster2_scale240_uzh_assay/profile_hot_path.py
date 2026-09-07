"""Reproducible profiler/benchmark driver for the scale240 UZH assay."""

from __future__ import annotations

import argparse
import cProfile
import hashlib
import json
import platform
import statistics
import tempfile
import time
from pathlib import Path

from benchmarks.redred_cluster2_scale240.uzh_adapter import AdapterConfig

from .assay import AssayConfig, canonical_result_json, run_assay


ROOT = Path(__file__).resolve().parents[2]
TRACKED_FIXTURE = (
    ROOT / "tests" / "redred_cluster2_scale240" / "fixtures" / "uzh_events_tiny.txt"
)
TRACKED_FIXTURE_SHA256 = (
    "37fa0af0cfc98f41b24fd281b5eddc9daa7eae7c9fde7a83d34567c354612015"
)


def _write_synthetic(path: Path, leaves: int, cycles: int) -> str:
    digest = hashlib.sha256()
    with path.open("wb") as stream:
        for cycle in range(cycles):
            timestamp = f"0.{cycle * 10:09d}"
            for tile in range(leaves):
                for source in range(16):
                    x = (tile % 60) * 4 + source % 4
                    y = (tile // 60) * 4 + source // 4
                    payload = (
                        f"{timestamp} {x} {y} "
                        f"{(cycle + tile + source) & 1}\n"
                    ).encode("ascii")
                    stream.write(payload)
                    digest.update(payload)
    return digest.hexdigest()


def _run(
    path: Path,
    digest: str,
    *,
    reference_hot_path: bool,
) -> tuple[float, str, str]:
    started = time.perf_counter()
    result = run_assay(
        AdapterConfig(path, digest, 10_000),
        AssayConfig(10_000, 4),
        _reference_hot_path=reference_hot_path,
    )
    elapsed = time.perf_counter() - started
    canonical_digest = hashlib.sha256(canonical_result_json(result)).hexdigest()
    return elapsed, result["result_sha256"], canonical_digest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    workload = parser.add_mutually_exclusive_group(required=True)
    workload.add_argument("--tracked-fixture", action="store_true")
    workload.add_argument("--synthetic", action="store_true")
    parser.add_argument("--leaves", type=int, default=32)
    parser.add_argument("--cycles", type=int, default=250)
    parser.add_argument("--rounds", type=int, default=5)
    parser.add_argument("--profile-out")
    parser.add_argument(
        "--reference-hot-path",
        action="store_true",
        help="retain pre-optimization disposition serialization and resident scans",
    )
    arguments = parser.parse_args()
    if arguments.rounds <= 0:
        parser.error("--rounds must be positive")
    if arguments.leaves <= 0 or arguments.leaves > 2700:
        parser.error("--leaves must be in 1..2700")
    if arguments.cycles <= 0:
        parser.error("--cycles must be positive")

    temporary: tempfile.TemporaryDirectory[str] | None = None
    if arguments.tracked_fixture:
        source = TRACKED_FIXTURE
        digest = TRACKED_FIXTURE_SHA256
        events = 7
        workload_name = "TRACKED_UZH_TINY_FIXTURE"
    else:
        temporary = tempfile.TemporaryDirectory()
        source = Path(temporary.name) / "events.txt"
        digest = _write_synthetic(source, arguments.leaves, arguments.cycles)
        events = arguments.leaves * arguments.cycles * 16
        workload_name = "DETERMINISTIC_FULL_COORDINATE_SYNTHETIC"

    try:
        durations: list[float] = []
        result_hashes: set[str] = set()
        canonical_hashes: set[str] = set()
        for _ in range(arguments.rounds):
            elapsed, result_hash, canonical_hash = _run(
                source,
                digest,
                reference_hot_path=arguments.reference_hot_path,
            )
            durations.append(elapsed)
            result_hashes.add(result_hash)
            canonical_hashes.add(canonical_hash)
        if len(result_hashes) != 1 or len(canonical_hashes) != 1:
            raise RuntimeError("benchmark result was nondeterministic")

        if arguments.profile_out:
            profiler = cProfile.Profile()
            profiler.runcall(
                _run,
                source,
                digest,
                reference_hot_path=arguments.reference_hot_path,
            )
            profiler.dump_stats(arguments.profile_out)

        report = {
            "canonical_result_bytes_sha256": next(iter(canonical_hashes)),
            "cycles": arguments.cycles if arguments.synthetic else None,
            "event_occurrences": events,
            "leaves": arguments.leaves if arguments.synthetic else None,
            "mode": (
                "PREOPT_REFERENCE_HOT_PATH"
                if arguments.reference_hot_path
                else "OPTIMIZED_HOT_PATH"
            ),
            "profile_out": arguments.profile_out,
            "python": platform.python_version(),
            "result_sha256": next(iter(result_hashes)),
            "round_seconds": durations,
            "rounds": arguments.rounds,
            "seconds_max": max(durations),
            "seconds_median": statistics.median(durations),
            "seconds_min": min(durations),
            "source_sha256": digest,
            "source_sha_verified_each_run": True,
            "workload": workload_name,
        }
        print(json.dumps(report, indent=2, sort_keys=True))
        return 0
    finally:
        if temporary is not None:
            temporary.cleanup()


if __name__ == "__main__":
    raise SystemExit(main())
