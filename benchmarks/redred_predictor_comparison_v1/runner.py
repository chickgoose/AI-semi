"""Streaming artifact writer and CLI for the NEW DEVELOPMENT assay.

Predict: python -m benchmarks.redred_predictor_comparison_v1.runner predict
         --manifest windows.jsonl --output new-directory
Score:   python -m benchmarks.redred_predictor_comparison_v1.runner score
         --output directory --truth truth.jsonl

Manifest lines: window_id, query_start_ns, query_end_ns, events_path, poses_path.
Paths are relative to the manifest. Each source is normalized JSONL. Truth is
only opened by the score command after prediction serialization and sealing.
"""

import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path
import re

from . import ASSAY
from .engine import ReplayError, Window, WindowEngine, canonical_bytes, frozen_configuration

MAX_JSONL_BYTES = 1_048_576


def jsonl(path):
    """Read one bounded line at a time; never silently ignore empty records."""
    with Path(path).open("rb") as stream:
        while True:
            line = stream.readline(MAX_JSONL_BYTES + 1)
            if not line:
                return
            if len(line) > MAX_JSONL_BYTES:
                raise ReplayError("JSONL record exceeds resource limit")
            value = json.loads(line)
            if not isinstance(value, dict):
                raise ReplayError("JSONL records must be objects")
            yield value


def manifest_windows(path):
    path = Path(path)
    for row in jsonl(path):
        if set(row) != {"window_id", "query_start_ns", "query_end_ns", "events_path", "poses_path"}:
            raise ReplayError("manifest fields differ from normalized window schema")
        yield Window(row["window_id"], row["query_start_ns"], row["query_end_ns"],
                     jsonl(path.parent / row["events_path"]), jsonl(path.parent / row["poses_path"]))


def _bindings(value):
    if value is None:
        return None
    # Only hashes reach the run seal; authority remains the root's pre-score
    # source/protocol freeze. This function cannot attest external file bytes.
    if not isinstance(value, dict) or set(value) != {
        "source_sha256", "implementation_sha256", "protocol_sha256"
    }:
        raise ReplayError("bindings need source_sha256, implementation_sha256 and protocol_sha256")
    def digest(item):
        return type(item) is str and re.fullmatch("[0-9a-f]{64}", item) is not None
    if not digest(value["protocol_sha256"]):
        raise ReplayError("protocol binding must be a full SHA256")
    for key in ("source_sha256", "implementation_sha256"):
        entries = value[key]
        if not isinstance(entries, dict) or not entries or len(entries) > 256:
            raise ReplayError("source/implementation bindings must be nonempty bounded hash maps")
        if any(type(name) is not str or not name or len(name) > 1024 or not digest(sha)
               for name, sha in entries.items()):
            raise ReplayError("source/implementation binding needs bounded names and full SHA256")
    return json.loads(canonical_bytes(value))


def predict(windows, output_dir, *, bindings=None):
    """Write all predictions before a final seal; no truth argument is accepted.

    A failed run leaves inspectable partial artifacts without a seal. It must
    be rerun in a new directory. Source/protocol freeze is root-owned; this
    seal authenticates serialized predictions only, not campaign authority.
    """
    bindings = _bindings(bindings)
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=False)
    prediction_hash, window_hash, query_hash = (hashlib.sha256() for _ in range(3))
    count = window_count = maximum_poses = 0
    candidate_failed_windows = dict.fromkeys(("RG3", "DSPB", "SO3_PLL"), 0)
    # Keep exact-once window IDs on disk; an in-memory set grows with cohort size.
    import sqlite3
    with closing(sqlite3.connect(output / "window_ids.sqlite")) as identities:
        identities.execute("PRAGMA cache_size=-1024")
        identities.execute("CREATE TABLE window_ids (id TEXT PRIMARY KEY)")
        with (output / "predictions.jsonl").open("xb") as predictions, \
                (output / "windows.jsonl").open("xb") as summaries:
            for window in windows:
                engine = WindowEngine(window)
                try:
                    identities.execute("INSERT INTO window_ids VALUES (?)", (window.window_id,))
                except sqlite3.IntegrityError as exc:
                    raise ReplayError("duplicate window_id") from exc
                for row in engine.rows():
                    payload = canonical_bytes(row)
                    predictions.write(payload)
                    prediction_hash.update(payload)
                    query_hash.update(canonical_bytes({key: row[key] for key in
                        ("window_id", "event_id", "timestamp_ns", "decision_cycle", "ray_xyz")}))
                    count += 1
                summary = engine.summary()
                payload = canonical_bytes(summary)
                summaries.write(payload)
                window_hash.update(payload)
                maximum_poses = max(maximum_poses, summary["pose_count"])
                for name in summary["candidate_errors"]:
                    candidate_failed_windows[name] += 1
                window_count += 1
                identities.commit()
    if not count:
        raise ReplayError("no predictions; cannot seal empty assay")
    configuration = frozen_configuration()
    failed = any(candidate_failed_windows.values())
    seal = {"assay": ASSAY, "status": "PREDICTIONS_SEALED",
            "legacy_campaign_authority": False, "configuration": configuration,
            "configuration_sha256": hashlib.sha256(canonical_bytes(configuration)).hexdigest(),
            "bindings": bindings, "binding_status": "ROOT_SUPPLIED" if bindings else "UNBOUND",
            "candidate_failed_window_counts": candidate_failed_windows,
            "technical_comparison_status": "HOLD_CANDIDATE_ERRORS" if failed else "NO_NATIVE_ERRORS_OBSERVED",
            "selection_status": "HOLD_CANDIDATE_ERRORS" if failed else "NOT_EVALUATED",
            "prediction_count": count, "window_count": window_count,
            "predictions_sha256": prediction_hash.hexdigest(),
            "windows_sha256": window_hash.hexdigest(), "query_sha256": query_hash.hexdigest(),
            "maximum_poses_per_window": maximum_poses,
            "retained_event_history": 0,
            "source_coverage_attested": False, "source_freeze_authority": "root_owned"}
    with (output / "predictions.seal.json").open("xb") as target:
        target.write(canonical_bytes(seal))
    return seal


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    production = commands.add_parser("predict")
    production.add_argument("--manifest", required=True)
    production.add_argument("--output", required=True)
    production.add_argument("--bindings", help="root-owned pre-score source/executable/protocol SHA256 JSON")
    scoring = commands.add_parser("score")
    scoring.add_argument("--output", required=True)
    scoring.add_argument("--truth", required=True)
    args = parser.parse_args(argv)
    if args.command == "predict":
        bindings = None if args.bindings is None else json.loads(Path(args.bindings).read_text())
        result = predict(manifest_windows(args.manifest), args.output, bindings=bindings)
    else:
        # Lazy import and lazy truth iterator preserve the production boundary.
        from .metrics import score
        result = score(args.output, jsonl(args.truth))
        with (Path(args.output) / "scores.json").open("xb") as target:
            target.write(canonical_bytes(result))
    print(json.dumps(result, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
