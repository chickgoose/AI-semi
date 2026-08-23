"""Private fixed-dispatch worker for isolated projection or screen phases.

Each invocation performs exactly one mode.  Projection exits before a fresh
screen process can reconstruct the label-bearing baseline.  Only compact,
sealed identities are returned to the campaign parent.
"""

from __future__ import annotations

import json
from pathlib import Path
import sys
from typing import Mapping


_REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
if str(_REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPOSITORY_ROOT))

from benchmarks.redred_mc_wtb_predictor_stage3 import campaign108  # noqa: E402
from benchmarks.redred_mc_wtb_stage4_contract import (  # noqa: E402
    canonical_json_bytes,
    canonical_sha256,
)


POSTPROCESS_MODES = ("projection", "screen", "verification")
_REQUEST_FIELDS = frozenset((
    "schema", "mode", "candidate_id", "campaign_epoch", "attempt_sha256",
    "dataset_directory", "config_path",
    "cncp_path", "native_output_path", "projection_receipt_path",
    "screen_output_path", "executable_artifact_path", "screen_result_path",
    "expected_execution_context", "expected_execution_context_sha256",
    "expected_native_output", "expected_projection_response",
    "expected_runtime_manifest", "expected_runtime_manifest_sha256",
    "request_sha256",
))


class CampaignPostprocessChildError(ValueError):
    """The isolated postprocess worker rejected its sealed request."""


def runtime_manifest() -> Mapping[str, object]:
    return campaign108._worker_runtime_manifest(Path(__file__).resolve())


def _parse_request(raw: bytes, argv_mode: str) -> Mapping[str, object]:
    try:
        value = json.loads(raw.decode("utf-8"))
    except (UnicodeError, ValueError) as exc:
        raise CampaignPostprocessChildError(
            "postprocess request is not JSON"
        ) from exc
    if not isinstance(value, dict) or frozenset(value) != _REQUEST_FIELDS:
        raise CampaignPostprocessChildError(
            "postprocess request fields are not exact"
        )
    if canonical_json_bytes(value) != raw:
        raise CampaignPostprocessChildError(
            "postprocess request bytes are not canonical"
        )
    body = {key: item for key, item in value.items() if key != "request_sha256"}
    if value["request_sha256"] != canonical_sha256(body):
        raise CampaignPostprocessChildError("postprocess request seal differs")
    if (
        value["schema"] != campaign108.POSTPROCESS_REQUEST_SCHEMA
        or value["mode"] != argv_mode
        or argv_mode not in POSTPROCESS_MODES
        or value["candidate_id"] not in campaign108.FROZEN_CANDIDATE_IDS
    ):
        raise CampaignPostprocessChildError(
            "postprocess request dispatch differs"
        )
    for field in (
        "dataset_directory", "config_path", "cncp_path",
        "native_output_path", "projection_receipt_path", "screen_output_path",
        "executable_artifact_path", "screen_result_path",
    ):
        if not isinstance(value[field], str) or not value[field]:
            raise CampaignPostprocessChildError(
                "postprocess %s differs" % field
            )
    context = campaign108._verify_execution_context(
        value["expected_execution_context"]
    )
    if (
        context["aggregate_sha256"]
        != value["expected_execution_context_sha256"]
    ):
        raise CampaignPostprocessChildError(
            "postprocess execution context differs"
        )
    native = value["expected_native_output"]
    if not isinstance(native, dict) or set(native) != {
        "size_bytes", "bytes_sha256", "semantic_sha256"
    }:
        raise CampaignPostprocessChildError(
            "postprocess native identity differs"
        )
    campaign108._native_identity({
        "native_output_size_bytes": native.get("size_bytes"),
        "native_output_bytes_sha256": native.get("bytes_sha256"),
        "native_output_semantic_sha256": native.get("semantic_sha256"),
    })
    campaign108._campaign_epoch(value["campaign_epoch"])
    campaign108._sha256(value["attempt_sha256"], "postprocess attempt")
    if argv_mode == "projection":
        if value["expected_projection_response"] is not None:
            raise CampaignPostprocessChildError(
                "projection request prior response differs"
            )
    elif not isinstance(value["expected_projection_response"], dict):
        raise CampaignPostprocessChildError(
            "screen request projection response is missing"
        )
    return value


def run_request(raw: bytes, argv_mode: str) -> bytes:
    if (
        not sys.flags.isolated
        or not sys.flags.no_site
        or not sys.flags.dont_write_bytecode
        or Path.cwd().resolve() != _REPOSITORY_ROOT
    ):
        raise CampaignPostprocessChildError(
            "postprocess runtime flags or root differ"
        )
    request = _parse_request(raw, argv_mode)
    runtime = runtime_manifest()
    if (
        runtime != request["expected_runtime_manifest"]
        or canonical_sha256(runtime)
        != request["expected_runtime_manifest_sha256"]
    ):
        raise CampaignPostprocessChildError(
            "postprocess runtime manifest differs"
        )
    paths = {
        name: Path(str(request[field]))
        for name, field in (
            ("native_output", "native_output_path"),
            ("projection_receipt", "projection_receipt_path"),
            ("screen_output", "screen_output_path"),
            ("executable_artifact", "executable_artifact_path"),
            ("screen_result", "screen_result_path"),
        )
    }
    if argv_mode == "projection":
        response = campaign108._execute_projection_phase(
            str(request["candidate_id"]), paths["native_output"],
            paths["projection_receipt"], paths["screen_output"],
            paths["executable_artifact"], Path(str(request["config_path"])),
            request["expected_execution_context"],
            request["expected_native_output"], runtime,
            int(request["campaign_epoch"]), str(request["attempt_sha256"]),
            str(request["request_sha256"]),
        )
    else:
        projection = campaign108._verify_postprocess_response(
            request["expected_projection_response"], "projection",
            str(request["candidate_id"]),
            request["expected_execution_context"], runtime,
            request["expected_native_output"],
            int(request["campaign_epoch"]), str(request["attempt_sha256"]),
            request["expected_projection_response"].get("request_sha256"),
        )
        if argv_mode == "screen":
            response = campaign108._execute_screen_phase(
                str(request["candidate_id"]),
                Path(str(request["dataset_directory"])),
                paths["screen_output"], paths["executable_artifact"],
                Path(str(request["config_path"])),
                Path(str(request["cncp_path"])), paths["screen_result"],
                request["expected_execution_context"],
                request["expected_native_output"], projection, runtime,
                int(request["campaign_epoch"]),
                str(request["attempt_sha256"]),
                str(request["request_sha256"]),
            )
        else:
            response = campaign108._execute_postprocess_verification_phase(
                str(request["candidate_id"]), paths["native_output"],
                paths["projection_receipt"], paths["screen_output"],
                paths["executable_artifact"],
                Path(str(request["config_path"])),
                request["expected_execution_context"],
                request["expected_native_output"], projection, runtime,
                int(request["campaign_epoch"]),
                str(request["attempt_sha256"]),
                str(request["request_sha256"]),
            )
    return canonical_json_bytes(response)


def main() -> int:
    try:
        if len(sys.argv) != 2 or sys.argv[1] not in POSTPROCESS_MODES:
            return 64
        response = run_request(sys.stdin.buffer.read(), sys.argv[1])
        sys.stdout.buffer.write(response)
        sys.stdout.buffer.flush()
        return 0
    except campaign108._ScreenResultValidationError:
        return 72
    except BaseException:
        return 70


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = (
    "CampaignPostprocessChildError", "POSTPROCESS_MODES", "run_request",
    "runtime_manifest",
)
