"""Root integration: one exact shapes screen, then offline selection.

Use --dataset and --registry explicitly. No boxes download, tuning, RTL or
automatic finalist execution. A failed attempt remains on disk unmodified.
"""

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import platform
import resource
import time

from .engine import canonical_bytes, frozen_configuration, ReplayError
from .runner import predict
from .selection import CONFIGURATION, select_screen

ROOT = Path(__file__).resolve().parents[2]
PROTOCOL = ROOT / "docs/research/predictor_restart_protocol_20260914.md"


def sha(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write(path, value):
    with Path(path).open("xb") as stream:
        stream.write(canonical_bytes(value))


def implementation():
    # Intentionally conservative: all benchmark Python sources, not just the
    # hand-selected candidate file. This also binds transitive helpers/scoring.
    return {str(p.relative_to(ROOT)): sha(p) for p in sorted((ROOT / "benchmarks").rglob("*.py"))}


def screen(dataset, registry_path, output, correctness_receipt):
    from .inputs import load_locked_new108_registry, stream_locked_new108_windows
    registry = load_locked_new108_registry(registry_path)
    output.mkdir(parents=True, exist_ok=False)
    start = time.monotonic()
    verified = json.loads(correctness_receipt.read_text())
    if verified.get("status") != "PASS" or not verified.get("test_count", 0):
        raise ReplayError("root correctness receipt is absent or not PASS")
    code = implementation()
    if verified.get("implementation_sha256") != code:
        raise ReplayError("correctness receipt does not bind current implementation")
    sources = {name: sha(dataset / name) for name in ("events.txt", "groundtruth.txt", "calib.txt")}
    sources["registry.json"] = sha(registry_path)
    sources["correctness.json"] = sha(correctness_receipt)
    bindings = {"source_sha256": sources, "implementation_sha256": code,
                "protocol_sha256": sha(PROTOCOL)}
    freeze = {"timestamp_utc": datetime.now(timezone.utc).isoformat(),
              "python": platform.python_version(), "bindings": bindings,
              "selection": CONFIGURATION, "candidate_configuration": frozen_configuration(),
              "registry_semantic_sha256": registry["registry_sha256"],
              "scope": "NEW_DEVELOPMENT independent GT shapes108, not legacy SCREEN108"}
    write(output / "pre-score-freeze.json", freeze)
    print("FROZEN: production replay starts; truth scoring not opened", flush=True)
    windows = stream_locked_new108_windows(dataset, registry)
    seal = predict(windows, output / "replay", bindings=bindings)
    coverage = windows.coverage_attestation()
    write(output / "source-coverage.json", coverage)
    if seal["window_count"] != 108 or seal["prediction_count"] != 44029:
        raise ReplayError("expected locked 108 windows / 44029 queries")
    if implementation() != code or sha(PROTOCOL) != bindings["protocol_sha256"]:
        raise ReplayError("implementation/protocol changed after freeze")
    print("SEALED: 108 windows / 44029 predictions; offline truth starts", flush=True)
    from .inputs import stream_locked_new108_truth, strata_sidecar
    from .metrics import score
    strata = strata_sidecar(registry)
    def labelled_truth():
        for row in stream_locked_new108_truth(dataset, registry):
            label = strata[row["window_id"]]
            yield dict(row, stratum="|".join(label[key] for key in ("axis", "sign", "motion_bin")))
    scores = score(output / "replay", labelled_truth())
    if implementation() != code or sha(PROTOCOL) != bindings["protocol_sha256"]:
        raise ReplayError("implementation/protocol changed during scoring")
    write(output / "scores.json", scores)
    decision = select_screen(scores, source_coverage_verified=True, correctness_verified=True)
    write(output / "screen-decision.json", decision)
    receipt = {"status": "SCREEN_COMPLETE", "elapsed_seconds": time.monotonic()-start,
               "maxrss_kib_linux": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
               "artifacts": {str(p.relative_to(output)): sha(p) for p in sorted(output.rglob("*.json"))},
               "screen_status": decision["screen_status"], "screen_leader": decision["screen_leader"],
               "final_winner": None, "hardware_winner": None}
    write(output / "run-receipt.json", receipt)
    print(json.dumps(receipt, sort_keys=True), flush=True)
    return decision


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", required=True, type=Path)
    parser.add_argument("--registry", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--correctness-receipt", required=True, type=Path)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("output already exists; choose a new attempt directory")
    try:
        screen(args.dataset, args.registry, args.output, args.correctness_receipt)
    except Exception as exc:
        if args.output.is_dir() and not (args.output / "failure.json").exists():
            write(args.output / "failure.json", {"type": type(exc).__name__, "message": str(exc)})
        raise


if __name__ == "__main__":
    main()
