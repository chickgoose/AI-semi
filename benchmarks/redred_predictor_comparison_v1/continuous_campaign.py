"""Root-owned frozen continuous confirmation of the sole passing screen finalist.

No parameter search, boxes input, AER changes or hardware promotion. Failures
retain unique prefix artifacts and never invoke the full-stream truth scorer.
"""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import platform
import resource
import time

from .campaign import ROOT, implementation, sha, write
from .engine import ReplayError, canonical_bytes
from .selection import select_screen

PROTOCOL = ROOT / "docs/research/predictor_continuous_protocol_20260914.md"
REQUIRED_CONTINUOUS_SUITES = {
    "redred_predictor_continuous_v1", "redred_predictor_stability_v1",
    "redred_predictor_continuous_inputs_v1", "redred_predictor_continuous_evidence_v1",
    "redred_predictor_continuous_gates_v1", "redred_predictor_continuous_campaign_v1",
}
SOURCE_PINS = {
    "events.txt": "d0b66503613354d1d274c56c979dfd89ba80b256c31eaba459a52adb7d03ffda",
    "groundtruth.txt": "bb62c320a51c1be412e17065eb86cfffa9041841290d439c23e447f1991aabdb",
    "calib.txt": "ab797c55a990c03656fbddac2473d3eace2a22f87fea4ca3b0497862b50545cd",
}


def validated_screen(directory):
    """Check existing evidence bytes and recompute frozen admission, not scores."""
    directory = Path(directory).resolve()
    receipt = json.loads((directory / "run-receipt.json").read_text())
    if receipt.get("status") != "SCREEN_COMPLETE":
        raise ReplayError("continuous execution requires completed screen evidence")
    required = {"scores.json", "screen-decision.json", "source-coverage.json",
                "pre-score-freeze.json", "replay/predictions.seal.json"}
    artifacts = receipt.get("artifacts", {})
    if not required.issubset(artifacts):
        raise ReplayError("screen receipt lacks required artifact bindings")
    for name, expected in artifacts.items():
        target = (directory / name).resolve()
        if directory not in target.parents or sha(target) != expected:
            raise ReplayError("screen artifact path or hash differs")
    seal = json.loads((directory / "replay/predictions.seal.json").read_text())
    if sha(directory / "replay/predictions.jsonl") != seal["predictions_sha256"]:
        raise ReplayError("screen prediction bytes differ")
    coverage = json.loads((directory / "source-coverage.json").read_text())
    # The source receipt is byte-authenticated above; scores are selected again
    # under the unchanged screen rules, not a new hardware/resource ranking.
    if coverage.get("source_event_scan_complete") is not True or coverage.get("window_count") != 108:
        raise ReplayError("screen source EOF coverage is absent")
    scores = json.loads((directory / "scores.json").read_text())
    recomputed = select_screen(scores, source_coverage_verified=True, correctness_verified=True)
    decision = json.loads((directory / "screen-decision.json").read_text())
    if canonical_bytes(recomputed) != canonical_bytes(decision):
        raise ReplayError("screen decision does not reproduce from bound scores")
    if decision.get("continuous_finalists") != ["DSPB"] or decision.get("final_winner") is not None:
        raise ReplayError("this frozen follow-up requires DSPB as sole screen finalist")
    return decision


def validated_correctness(path, code):
    receipt = json.loads(Path(path).read_text())
    if (receipt.get("status") != "PASS" or not receipt.get("test_count")
            or any(receipt.get(k) != 0 for k in ("failures", "errors", "skips"))
            or receipt.get("implementation_unchanged") is not True
            or receipt.get("implementation_sha256") != code
            or not REQUIRED_CONTINUOUS_SUITES.issubset(receipt.get("suites", []))):
        raise ReplayError("current integrated continuous correctness receipt required")
    return receipt


def run(dataset, screen_directory, output, correctness_path):
    from .continuous_inputs import open_locked_shapes_continuous, open_postseal_shapes_truth
    from .continuous_evidence import configuration, write_inputs, score_evidence

    start = time.monotonic()
    screen_decision = validated_screen(screen_directory)
    code = implementation()
    correctness = validated_correctness(correctness_path, code)
    source_hashes = {name: sha(dataset / name) for name in SOURCE_PINS}
    if source_hashes != SOURCE_PINS:
        raise ReplayError("continuous source bytes differ from locked shapes source")
    sources = dict(source_hashes,
                   screen_run_receipt=sha(screen_directory / "run-receipt.json"),
                   correctness_receipt=sha(correctness_path))
    bindings = {"source_sha256": sources, "implementation_sha256": code,
                "protocol_sha256": sha(PROTOCOL)}
    output.mkdir(parents=True, exist_ok=False)
    freeze = {"timestamp_utc": datetime.now(timezone.utc).isoformat(),
              "python": platform.python_version(), "bindings": bindings,
              "configuration": configuration(), "screen_finalists": screen_decision["continuous_finalists"],
              "correctness_test_count": correctness["test_count"],
              "scope": "continuous shapes, same-source withheld SLERP targets, no hardware winner"}
    write(output / "pre-run-freeze.json", freeze)
    print("FROZEN: continuous DSPB replay starts, no target access", flush=True)
    inputs = open_locked_shapes_continuous(dataset)
    seal = write_inputs(inputs, output / "replay", bindings=bindings, early_stop=True)
    # A prefix can be authenticated against the complete source hashes without
    # claiming the model consumed the complete source. Keep those facts separate.
    after_hashes = {name: sha(dataset / name) for name in SOURCE_PINS}
    if (after_hashes != source_hashes or implementation() != code
            or sha(PROTOCOL) != bindings["protocol_sha256"]):
        raise ReplayError("source, implementation or protocol changed during replay")
    write(output / "source-integrity.json", {
        "before_sha256": source_hashes, "after_sha256": after_hashes,
        "full_file_bytes_unchanged": True, "model_source_eof": seal["source_eof"],
        "prefix_is_not_full_coverage": not seal["source_eof"],
    })
    accuracy = None
    if seal["source_eof"]:
        print("SEALED: source EOF verified; offline full accuracy starts", flush=True)
        accuracy = score_evidence(output / "replay",
                                  lambda path: open_postseal_shapes_truth(dataset, path))
        if implementation() != code or sha(PROTOCOL) != bindings["protocol_sha256"]:
            raise ReplayError("implementation/protocol changed during scoring")
    elif seal["status"] != "FAIL_PREFIX" or not seal["operational_gates"].get("counterexample"):
        raise ReplayError("incomplete source has no operational failure proof")
    passed = accuracy is not None and accuracy["status"] == "ALL_DECLARED_GATES_PASS"
    decision = {
        "screen_leader": "DSPB", "screen_result_preserved": True,
        "continuous_status": accuracy["status"] if accuracy else "FAIL_PREFIX",
        "model_stage_recommendation_on_consumed_shapes": "DSPB" if passed else None,
        "final_winner": None,
        "retained_baseline": "CAV", "hardware_winner": None,
        "disposition": ("MODEL_STAGE_DSPB_RECOMMENDED_ON_CONSUMED_SHAPES" if passed
                        else "RETAIN_CAV_NO_CONFIRMED_UPGRADE"),
        "full_stream_score_available": accuracy is not None,
        "model_source_eof": seal["source_eof"],
        "counterexample": seal["operational_gates"].get("counterexample"),
        "numerical_divergence_inferred": False,
        "limitations": ["development workload, not held-out generalization",
                        "same supplied pose source, not independent sensing",
                        "service promotion policy is not an organizer requirement",
                        "no RTL, synthesis, PPA or physical winner from these model scores"],
        "decision_actor": "Codex agents using predeclared development rules; user directed scope",
    }
    write(output / "decision.json", decision)
    receipt = {"status": "CONTINUOUS_CONFIRMATION_FINISHED", "elapsed_seconds": time.monotonic()-start,
               "maxrss_kib_linux": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
               "continuous_status": decision["continuous_status"],
               "event_count": seal["event_count"], "pose_count": seal["pose_count"],
               "model_source_eof": seal["source_eof"],
               "model_stage_recommendation_on_consumed_shapes": decision["model_stage_recommendation_on_consumed_shapes"],
               "final_winner": None, "hardware_winner": None,
               "artifacts": {str(p.relative_to(output)): sha(p)
                             for p in sorted(output.rglob("*.json"))}}
    write(output / "run-receipt.json", receipt)
    print(json.dumps({k:v for k,v in receipt.items() if k != "artifacts"}, sort_keys=True), flush=True)
    return decision


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--screen", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--correctness-receipt", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("use a new output directory; previous attempts are never overwritten")
    try:
        run(args.dataset, args.screen, args.output, args.correctness_receipt)
    except Exception as exc:
        if args.output.is_dir() and not (args.output / "failure.json").exists():
            write(args.output / "failure.json", {"status": "ERROR_NOT_A_CANDIDATE_VERDICT",
                  "error": f"{type(exc).__name__}:{exc}", "final_winner": None})
        raise


if __name__ == "__main__":
    main()
