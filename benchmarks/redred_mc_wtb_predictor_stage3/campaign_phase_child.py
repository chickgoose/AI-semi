"""Private fixed-dispatch worker for one campaign candidate phase.

The parent invokes this module in an isolated Python process.  A production
worker exclusively creates the rich native-output artifact; a verification
worker reopens that artifact, releases its parsed rich object, independently
replays the same frozen candidate, and requires exact canonical bytes.  Only a
compact sealed response is returned to the parent.
"""

from __future__ import annotations

import hashlib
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


PHASE_REQUEST_SCHEMA = (
    "redred.mc_wtb_predictor_stage3.campaign_phase_request/v2"
)
PHASE_RESPONSE_SCHEMA = (
    "redred.mc_wtb_predictor_stage3.campaign_phase_response/v2"
)
PHASE_RUNTIME_SCHEMA = (
    "redred.mc_wtb_predictor_stage3.campaign_phase_runtime/v1"
)
PHASE_MODES = ("production", "verification")

_REQUEST_FIELDS = frozenset((
    "schema", "mode", "candidate_id", "dataset_directory",
    "native_output_path", "expected_execution_context",
    "expected_execution_context_sha256", "expected_native_output",
    "expected_runtime_manifest",
    "expected_runtime_manifest_sha256", "request_sha256",
))
class CampaignPhaseChildError(ValueError):
    """The isolated phase rejected its request, runtime, or candidate output."""


def _sha(value: object, where: str) -> str:
    if (
        not isinstance(value, str)
        or len(value) != 64
        or any(character not in "0123456789abcdef" for character in value)
    ):
        raise CampaignPhaseChildError("%s must be lowercase SHA-256" % where)
    return value


def runtime_manifest() -> Mapping[str, object]:
    executable = Path(sys.executable).resolve()
    worker = Path(__file__).resolve()
    return {
        "schema": PHASE_RUNTIME_SCHEMA,
        "python_executable_path": str(executable),
        "python_executable_sha256": hashlib.sha256(
            executable.read_bytes()
        ).hexdigest(),
        "python_executable_size_bytes": executable.stat().st_size,
        "python_version": sys.version,
        "python_implementation": sys.implementation.name,
        "python_cache_tag": sys.implementation.cache_tag,
        "isolated": bool(sys.flags.isolated),
        "no_site": bool(sys.flags.no_site),
        "dont_write_bytecode": bool(sys.flags.dont_write_bytecode),
        "repository_root": str(_REPOSITORY_ROOT),
        "worker_path": str(worker),
        "worker_sha256": hashlib.sha256(worker.read_bytes()).hexdigest(),
    }


def _parse_request(raw: bytes, argv_mode: str) -> Mapping[str, object]:
    try:
        value = json.loads(raw.decode("utf-8"))
    except (UnicodeError, ValueError) as exc:
        raise CampaignPhaseChildError("phase request is not JSON") from exc
    if not isinstance(value, dict) or frozenset(value) != _REQUEST_FIELDS:
        raise CampaignPhaseChildError("phase request fields are not exact")
    if canonical_json_bytes(value) != raw:
        raise CampaignPhaseChildError("phase request bytes are not canonical")
    body = {key: item for key, item in value.items() if key != "request_sha256"}
    if value["request_sha256"] != canonical_sha256(body):
        raise CampaignPhaseChildError("phase request seal differs")
    if value["schema"] != PHASE_REQUEST_SCHEMA or value["mode"] != argv_mode:
        raise CampaignPhaseChildError("phase request mode differs")
    if argv_mode not in PHASE_MODES:
        raise CampaignPhaseChildError("phase mode is not fixed dispatch")
    if value["candidate_id"] not in campaign108.FROZEN_CANDIDATE_IDS:
        raise CampaignPhaseChildError("phase candidate is not fixed dispatch")
    for field in (
        "expected_execution_context_sha256",
        "expected_runtime_manifest_sha256",
    ):
        _sha(value[field], field)
    context = campaign108._verify_execution_context(
        value["expected_execution_context"]
    )
    if context["aggregate_sha256"] != value["expected_execution_context_sha256"]:
        raise CampaignPhaseChildError("phase execution context seal differs")
    native = value["expected_native_output"]
    if argv_mode == "production":
        if native is not None:
            raise CampaignPhaseChildError("production native identity differs")
    elif (
        not isinstance(native, dict)
        or set(native) != {"size_bytes", "bytes_sha256", "semantic_sha256"}
        or type(native.get("size_bytes")) is not int
        or native["size_bytes"] <= 0
    ):
        raise CampaignPhaseChildError("verification native identity differs")
    else:
        _sha(native["bytes_sha256"], "verification native bytes")
        _sha(native["semantic_sha256"], "verification native semantic")
    for field in ("dataset_directory", "native_output_path"):
        if not isinstance(value[field], str) or not value[field]:
            raise CampaignPhaseChildError("phase %s differs" % field)
    return value


def run_request(raw: bytes, argv_mode: str) -> bytes:
    if (
        not sys.flags.isolated
        or not sys.flags.no_site
        or not sys.flags.dont_write_bytecode
        or Path.cwd().resolve() != _REPOSITORY_ROOT
    ):
        raise CampaignPhaseChildError("phase runtime flags or root differ")
    request = _parse_request(raw, argv_mode)
    runtime = runtime_manifest()
    if runtime != request["expected_runtime_manifest"]:
        raise CampaignPhaseChildError("phase runtime manifest differs")
    if canonical_sha256(runtime) != request["expected_runtime_manifest_sha256"]:
        raise CampaignPhaseChildError("phase runtime manifest seal differs")

    result = campaign108._execute_candidate_phase(
        argv_mode,
        str(request["candidate_id"]),
        Path(str(request["dataset_directory"])),
        Path(str(request["native_output_path"])),
        request["expected_execution_context"],
        request["expected_native_output"],
    )
    response = campaign108._phase_response(
        argv_mode,
        str(request["candidate_id"]),
        request["expected_execution_context"],
        int(result["native_output_size_bytes"]),
        str(result["native_output_bytes_sha256"]),
        str(result["native_output_semantic_sha256"]),
        runtime,
    )
    return canonical_json_bytes(response)


def main() -> int:
    try:
        if len(sys.argv) != 2 or sys.argv[1] not in PHASE_MODES:
            return 64
        response = run_request(sys.stdin.buffer.read(), sys.argv[1])
        sys.stdout.buffer.write(response)
        sys.stdout.buffer.flush()
        return 0
    except BaseException:
        return 70


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = (
    "CampaignPhaseChildError", "PHASE_MODES", "PHASE_REQUEST_SCHEMA",
    "PHASE_RESPONSE_SCHEMA", "PHASE_RUNTIME_SCHEMA",
)
