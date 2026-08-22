"""In-memory replacement refreeze authority for Stage-3 query streams.

This module deliberately does not import or call ``development_refreeze``.
It verifies execution_input/v3 at the repository fixed by this source file,
requires a separately supplied and hash-pinned executable authority, and then
replays one of the three query-only coordinators.  The public receipt contains
only hashes and counts; candidate query rows remain in memory and filesystem
publication is explicitly outside this development slice.
"""

from __future__ import annotations

from dataclasses import asdict
import json
from pathlib import Path
from typing import Callable, Mapping, Tuple

from benchmarks.redred_mc_wtb_predictor_stage3.dspb import DSPBConfig
from benchmarks.redred_mc_wtb_predictor_stage3.dspb_query_stream import (
    DSPB_QUERY_STREAM_SCHEMA,
    generate_dspb_query_stream,
)
from benchmarks.redred_mc_wtb_predictor_stage3.execution_authority import (
    EXECUTION_INPUT_SCHEMA,
    verify_stage3_execution_input,
)
from benchmarks.redred_mc_wtb_predictor_stage3.pll_query_stream import (
    PLL_QUERY_STREAM_SCHEMA,
    generate_pll_query_stream,
)
from benchmarks.redred_mc_wtb_predictor_stage3.pll_query_stream_core import (
    PLL_STREAM_CANDIDATE_ID,
    PLL_STREAM_CONFIG_BYTES,
    PLL_STREAM_CONFIG_SHA256,
)
from benchmarks.redred_mc_wtb_predictor_stage3.rg3 import RG3_POLICY
from benchmarks.redred_mc_wtb_predictor_stage3.rg3_query_stream import (
    RG3_QUERY_STREAM_SCHEMA,
    generate_rg3_query_stream,
)
from benchmarks.redred_mc_wtb_stage4_contract import (
    canonical_json_bytes,
    canonical_sha256,
)


EXTERNAL_AUTHORITY_SCHEMA = (
    "redred.mc_wtb_predictor_stage3.refreeze_v4_external_authority/v1"
)
RG3_REFREEZE_V4_SCHEMA = (
    "redred.mc_wtb_predictor_stage3.refreeze_v4_rg3/v4"
)
DSPB_REFREEZE_V4_SCHEMA = (
    "redred.mc_wtb_predictor_stage3.refreeze_v4_dspb/v4"
)
PLL_REFREEZE_V4_SCHEMA = (
    "redred.mc_wtb_predictor_stage3.refreeze_v4_pll/v4"
)
_CANDIDATE_MANIFEST_SCHEMA = (
    "redred.mc_wtb_predictor_stage3.refreeze_v4_candidate_manifest/v1"
)
_CONFIG_MANIFEST_SCHEMA = (
    "redred.mc_wtb_predictor_stage3.refreeze_v4_config_manifest/v1"
)
_REPOSITORY_ROOT = Path(__file__).resolve().parents[2]

FILESYSTEM_PUBLICATION_HOLD = {
    "status": "HOLD",
    "publication_allowed": False,
    "reason": (
        "v4 is an in-memory fail-closed development refreeze; no filesystem "
        "publication authority is implemented"
    ),
}


class RefreezeV4Error(ValueError):
    """A v4 input, authority, replay, or receipt failed closed."""


def _rg3_configuration() -> Mapping[str, object]:
    return {
        "schema": "redred.mc_wtb_predictor_stage3.rg3_query_stream_config/v1",
        "policy": asdict(RG3_POLICY),
    }


def _pll_configuration() -> Mapping[str, object]:
    value = json.loads(PLL_STREAM_CONFIG_BYTES.decode("utf-8"))
    if not isinstance(value, dict):  # pragma: no cover - frozen constant
        raise RefreezeV4Error("PLL configuration is not an object")
    return value


_Descriptor = Tuple[
    str,
    str,
    Callable[[object], Mapping[str, object]],
    Callable[[], Mapping[str, object]],
    Callable[[], str],
]


def _descriptors() -> Mapping[str, _Descriptor]:
    dspb = DSPBConfig()
    return {
        RG3_POLICY.candidate_id: (
            RG3_REFREEZE_V4_SCHEMA,
            RG3_QUERY_STREAM_SCHEMA,
            generate_rg3_query_stream,
            _rg3_configuration,
            lambda: canonical_sha256(_rg3_configuration()),
        ),
        dspb.candidate_id: (
            DSPB_REFREEZE_V4_SCHEMA,
            DSPB_QUERY_STREAM_SCHEMA,
            generate_dspb_query_stream,
            dspb.to_mapping,
            lambda: DSPBConfig().sha256,
        ),
        PLL_STREAM_CANDIDATE_ID: (
            PLL_REFREEZE_V4_SCHEMA,
            PLL_QUERY_STREAM_SCHEMA,
            generate_pll_query_stream,
            _pll_configuration,
            lambda: PLL_STREAM_CONFIG_SHA256,
        ),
    }


def _snapshot(value: object, where: str) -> Mapping[str, object]:
    try:
        decoded = json.loads(canonical_json_bytes(value).decode("utf-8"))
    except (TypeError, ValueError, UnicodeError) as exc:
        raise RefreezeV4Error("%s is not canonical JSON" % where) from exc
    if not isinstance(decoded, dict):
        raise RefreezeV4Error("%s must be an object" % where)
    return decoded


def _exact(value: object, fields: frozenset, where: str) -> Mapping[str, object]:
    if not isinstance(value, dict) or frozenset(value) != fields:
        raise RefreezeV4Error("%s fields are not exact" % where)
    return value


def _sha(value: object, where: str) -> str:
    if (
        not isinstance(value, str)
        or len(value) != 64
        or any(character not in "0123456789abcdef" for character in value)
    ):
        raise RefreezeV4Error("%s must be lowercase SHA-256" % where)
    return value


def _verify_self_seal(
    value: Mapping[str, object], seal_field: str, where: str
) -> None:
    supplied = _sha(value[seal_field], "%s.%s" % (where, seal_field))
    body = {key: item for key, item in value.items() if key != seal_field}
    if supplied != canonical_sha256(body):
        raise RefreezeV4Error("%s self-seal differs" % where)


def _verify_file_manifest(
    value: object,
    *,
    candidate_id: str,
    is_coordinator: bool,
    where: str,
) -> Mapping[str, object]:
    fields = {
        "schema", "candidate_id", "entrypoint", "files", "manifest_sha256"
    }
    if is_coordinator:
        fields.add("candidate_safe_core_manifest_sha256")
    manifest = _exact(value, frozenset(fields), where)
    if manifest["candidate_id"] != candidate_id:
        raise RefreezeV4Error("%s candidate differs" % where)
    if not isinstance(manifest["schema"], str) or not manifest["schema"]:
        raise RefreezeV4Error("%s schema is invalid" % where)
    if not isinstance(manifest["entrypoint"], str) or not manifest["entrypoint"]:
        raise RefreezeV4Error("%s entrypoint is invalid" % where)
    files = manifest["files"]
    if not isinstance(files, list) or not files:
        raise RefreezeV4Error("%s files must be nonempty" % where)
    paths = []
    for index, row in enumerate(files):
        checked = _exact(
            row, frozenset(("path", "sha256")), "%s.files[%d]" % (where, index)
        )
        path = checked["path"]
        if not isinstance(path, str) or not path:
            raise RefreezeV4Error("%s file path is invalid" % where)
        _sha(checked["sha256"], "%s.files[%d].sha256" % (where, index))
        paths.append(path)
    if paths != sorted(paths) or len(paths) != len(set(paths)):
        raise RefreezeV4Error("%s file paths are not unique canonical order" % where)
    if is_coordinator:
        _sha(
            manifest["candidate_safe_core_manifest_sha256"],
            "%s.candidate_safe_core_manifest_sha256" % where,
        )
    _verify_self_seal(manifest, "manifest_sha256", where)
    return manifest


def _verify_external_authority(
    value: object,
    expected_authority_sha256: object,
) -> Tuple[Mapping[str, object], _Descriptor]:
    expected_digest = _sha(
        expected_authority_sha256, "expected_external_authority_sha256"
    )
    authority = _exact(
        value,
        frozenset((
            "schema",
            "candidate_manifest",
            "candidate_manifest_sha256",
            "candidate_config_manifest",
            "candidate_config_manifest_sha256",
            "candidate_safe_core_manifest",
            "candidate_safe_core_manifest_sha256",
            "coordinator_manifest",
            "coordinator_manifest_sha256",
            "authority_sha256",
        )),
        "external_authority",
    )
    if authority["schema"] != EXTERNAL_AUTHORITY_SCHEMA:
        raise RefreezeV4Error("external authority schema differs")
    _verify_self_seal(authority, "authority_sha256", "external_authority")
    if authority["authority_sha256"] != expected_digest:
        raise RefreezeV4Error("external authority is not the preauthorized digest")

    candidate_manifest = _exact(
        authority["candidate_manifest"],
        frozenset((
            "schema",
            "candidate_id",
            "query_stream_schema",
            "candidate_config_sha256",
            "candidate_safe_core_manifest_sha256",
            "coordinator_manifest_sha256",
            "manifest_sha256",
        )),
        "candidate_manifest",
    )
    if candidate_manifest["schema"] != _CANDIDATE_MANIFEST_SCHEMA:
        raise RefreezeV4Error("candidate manifest schema differs")
    candidate_id = candidate_manifest["candidate_id"]
    descriptor = _descriptors().get(candidate_id)
    if descriptor is None:
        raise RefreezeV4Error("candidate is not one of the three v4 query streams")
    _, stream_schema, _, config_factory, config_digest_factory = descriptor
    if candidate_manifest["query_stream_schema"] != stream_schema:
        raise RefreezeV4Error("candidate query stream schema differs")
    _verify_self_seal(candidate_manifest, "manifest_sha256", "candidate_manifest")
    if (
        authority["candidate_manifest_sha256"]
        != candidate_manifest["manifest_sha256"]
    ):
        raise RefreezeV4Error("candidate manifest companion digest differs")

    config_manifest = _exact(
        authority["candidate_config_manifest"],
        frozenset((
            "schema", "candidate_id", "configuration",
            "configuration_sha256", "manifest_sha256",
        )),
        "candidate_config_manifest",
    )
    if config_manifest["schema"] != _CONFIG_MANIFEST_SCHEMA:
        raise RefreezeV4Error("candidate config manifest schema differs")
    if config_manifest["candidate_id"] != candidate_id:
        raise RefreezeV4Error("candidate config manifest candidate differs")
    _verify_self_seal(
        config_manifest, "manifest_sha256", "candidate_config_manifest"
    )
    if (
        authority["candidate_config_manifest_sha256"]
        != config_manifest["manifest_sha256"]
    ):
        raise RefreezeV4Error("candidate config manifest companion digest differs")
    expected_config = _snapshot(config_factory(), "frozen candidate config")
    supplied_config = _snapshot(
        config_manifest["configuration"], "candidate configuration"
    )
    if supplied_config != expected_config:
        raise RefreezeV4Error("candidate config differs from frozen query stream")
    config_sha = config_digest_factory()
    if config_manifest["configuration_sha256"] != config_sha:
        raise RefreezeV4Error("candidate config companion digest differs")
    if candidate_manifest["candidate_config_sha256"] != config_sha:
        raise RefreezeV4Error("candidate manifest config digest differs")

    core = _verify_file_manifest(
        authority["candidate_safe_core_manifest"],
        candidate_id=candidate_id,
        is_coordinator=False,
        where="candidate_safe_core_manifest",
    )
    coordinator = _verify_file_manifest(
        authority["coordinator_manifest"],
        candidate_id=candidate_id,
        is_coordinator=True,
        where="coordinator_manifest",
    )
    core_sha = core["manifest_sha256"]
    coordinator_sha = coordinator["manifest_sha256"]
    for actual, expected, where in (
        (authority["candidate_safe_core_manifest_sha256"], core_sha, "core"),
        (authority["coordinator_manifest_sha256"], coordinator_sha, "coordinator"),
        (candidate_manifest["candidate_safe_core_manifest_sha256"], core_sha, "candidate core"),
        (candidate_manifest["coordinator_manifest_sha256"], coordinator_sha, "candidate coordinator"),
        (coordinator["candidate_safe_core_manifest_sha256"], core_sha, "coordinator core"),
    ):
        if actual != expected:
            raise RefreezeV4Error("%s manifest digest differs" % where)
    return authority, descriptor


def _verify_stream_against_authority(
    stream: Mapping[str, object],
    authority: Mapping[str, object],
    descriptor: _Descriptor,
    execution_digest: str,
) -> None:
    _, stream_schema, _, _, _ = descriptor
    candidate = authority["candidate_manifest"]["candidate_id"]
    if stream.get("schema") != stream_schema:
        raise RefreezeV4Error("query stream schema differs")
    if stream.get("candidate_id") != candidate:
        raise RefreezeV4Error("query stream candidate differs")
    if stream.get("status") != "DEVELOPMENT_HOLD":
        raise RefreezeV4Error("query stream is not development HOLD")
    if stream.get("execution_input_aggregate_sha256") != execution_digest:
        raise RefreezeV4Error("query stream execution binding differs")
    if stream.get("candidate_safe_core_manifest") != authority[
        "candidate_safe_core_manifest"
    ]:
        raise RefreezeV4Error("query stream core manifest is unauthorized")
    if stream.get("coordinator_manifest") != authority["coordinator_manifest"]:
        raise RefreezeV4Error("query stream coordinator manifest is unauthorized")
    if stream.get("candidate_safe_core_manifest_sha256") != authority[
        "candidate_safe_core_manifest_sha256"
    ]:
        raise RefreezeV4Error("query stream core digest is unauthorized")
    if stream.get("coordinator_manifest_sha256") != authority[
        "coordinator_manifest_sha256"
    ]:
        raise RefreezeV4Error("query stream coordinator digest is unauthorized")
    config_manifest = authority["candidate_config_manifest"]
    config_sha = config_manifest["configuration_sha256"]
    if candidate == DSPBConfig().candidate_id:
        if stream.get("candidate_config") != config_manifest["configuration"]:
            raise RefreezeV4Error("DSPB stream config is unauthorized")
        if stream.get("candidate_config_sha256") != config_sha:
            raise RefreezeV4Error("DSPB stream config digest is unauthorized")
    elif candidate == PLL_STREAM_CANDIDATE_ID:
        if stream.get("configuration_sha256") != PLL_STREAM_CONFIG_SHA256:
            raise RefreezeV4Error("PLL stream config digest is unauthorized")
        if config_sha != PLL_STREAM_CONFIG_SHA256:
            raise RefreezeV4Error("PLL authority config digest differs")
    if stream.get("warmup_rows_emitted") != 0:
        raise RefreezeV4Error("query stream emitted warmup rows")
    body = {key: item for key, item in stream.items() if key != "aggregate_sha256"}
    if stream.get("aggregate_sha256") != canonical_sha256(body):
        raise RefreezeV4Error("query stream aggregate seal differs")


_RECEIPT_FIELDS = frozenset((
    "schema",
    "candidate_id",
    "status",
    "execution_input_schema",
    "execution_input_aggregate_sha256",
    "neutral_input_sha256",
    "ordered_query_event_ids_sha256",
    "external_authority_sha256",
    "candidate_manifest_sha256",
    "candidate_config_manifest_sha256",
    "candidate_config_sha256",
    "candidate_safe_core_manifest_sha256",
    "coordinator_manifest_sha256",
    "query_stream_schema",
    "query_stream_aggregate_sha256",
    "query_stream_replay_sha256",
    "query_path_sha256",
    "window_count",
    "query_event_count",
    "warmup_rows_emitted",
    "in_memory_independent_replay_count",
    "in_memory_independent_replay_verified",
    "filesystem_publication_hold",
    "aggregate_sha256",
))


def _build_receipt(
    execution: Mapping[str, object],
    execution_digest: str,
    authority: Mapping[str, object],
    descriptor: _Descriptor,
    stream: Mapping[str, object],
) -> Mapping[str, object]:
    receipt_schema, stream_schema, _, _, _ = descriptor
    body = {
        "schema": receipt_schema,
        "candidate_id": authority["candidate_manifest"]["candidate_id"],
        "status": "DEVELOPMENT_HOLD",
        "execution_input_schema": EXECUTION_INPUT_SCHEMA,
        "execution_input_aggregate_sha256": execution_digest,
        "neutral_input_sha256": execution["neutral_input_sha256"],
        "ordered_query_event_ids_sha256": execution[
            "ordered_query_event_ids_sha256"
        ],
        "external_authority_sha256": authority["authority_sha256"],
        "candidate_manifest_sha256": authority["candidate_manifest_sha256"],
        "candidate_config_manifest_sha256": authority[
            "candidate_config_manifest_sha256"
        ],
        "candidate_config_sha256": authority[
            "candidate_config_manifest"
        ]["configuration_sha256"],
        "candidate_safe_core_manifest_sha256": authority[
            "candidate_safe_core_manifest_sha256"
        ],
        "coordinator_manifest_sha256": authority[
            "coordinator_manifest_sha256"
        ],
        "query_stream_schema": stream_schema,
        "query_stream_aggregate_sha256": stream["aggregate_sha256"],
        "query_stream_replay_sha256": stream["replay_sha256"],
        "query_path_sha256": stream["query_path_sha256"],
        "window_count": len(stream["windows"]),
        "query_event_count": stream["query_event_count"],
        "warmup_rows_emitted": stream["warmup_rows_emitted"],
        "in_memory_independent_replay_count": 2,
        "in_memory_independent_replay_verified": True,
        "filesystem_publication_hold": dict(FILESYSTEM_PUBLICATION_HOLD),
    }
    return dict(body, aggregate_sha256=canonical_sha256(body))


def build_refreeze_v4_in_memory(
    execution_input: object,
    external_authority: object,
    *,
    expected_external_authority_sha256: object,
) -> Mapping[str, object]:
    """Build one hash-only v4 receipt after two authorized in-memory replays."""

    execution = _snapshot(execution_input, "execution_input")
    try:
        execution_digest = verify_stage3_execution_input(
            execution,
            expected_aggregate_sha256=execution.get("aggregate_sha256"),
            repo_root=_REPOSITORY_ROOT,
        )
        authority_snapshot = _snapshot(external_authority, "external_authority")
        authority, descriptor = _verify_external_authority(
            authority_snapshot, expected_external_authority_sha256
        )
        generator = descriptor[2]
        first = _snapshot(generator(execution), "first query stream replay")
        second = _snapshot(generator(execution), "second query stream replay")
    except RefreezeV4Error:
        raise
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        raise RefreezeV4Error("v4 in-memory refreeze failed: %s" % exc) from exc
    if canonical_json_bytes(first) != canonical_json_bytes(second):
        raise RefreezeV4Error("independent query stream replays differ")
    _verify_stream_against_authority(first, authority, descriptor, execution_digest)
    return _build_receipt(
        execution, execution_digest, authority, descriptor, first
    )


def _verify_receipt(
    receipt: object,
    execution_input: object,
    external_authority: object,
    expected_external_authority_sha256: object,
    expected_schema: str,
) -> str:
    checked = _exact(_snapshot(receipt, "receipt"), _RECEIPT_FIELDS, "receipt")
    if checked["schema"] != expected_schema:
        raise RefreezeV4Error("candidate-specific receipt schema differs")
    _verify_self_seal(checked, "aggregate_sha256", "receipt")
    reproduced = build_refreeze_v4_in_memory(
        execution_input,
        external_authority,
        expected_external_authority_sha256=expected_external_authority_sha256,
    )
    if canonical_json_bytes(checked) != canonical_json_bytes(reproduced):
        raise RefreezeV4Error("receipt differs from independent replay")
    return checked["aggregate_sha256"]


def verify_rg3_refreeze_v4(
    receipt: object,
    execution_input: object,
    external_authority: object,
    *,
    expected_external_authority_sha256: object,
) -> str:
    return _verify_receipt(
        receipt, execution_input, external_authority,
        expected_external_authority_sha256, RG3_REFREEZE_V4_SCHEMA,
    )


def verify_dspb_refreeze_v4(
    receipt: object,
    execution_input: object,
    external_authority: object,
    *,
    expected_external_authority_sha256: object,
) -> str:
    return _verify_receipt(
        receipt, execution_input, external_authority,
        expected_external_authority_sha256, DSPB_REFREEZE_V4_SCHEMA,
    )


def verify_pll_refreeze_v4(
    receipt: object,
    execution_input: object,
    external_authority: object,
    *,
    expected_external_authority_sha256: object,
) -> str:
    return _verify_receipt(
        receipt, execution_input, external_authority,
        expected_external_authority_sha256, PLL_REFREEZE_V4_SCHEMA,
    )


__all__ = (
    "DSPB_REFREEZE_V4_SCHEMA",
    "EXTERNAL_AUTHORITY_SCHEMA",
    "FILESYSTEM_PUBLICATION_HOLD",
    "PLL_REFREEZE_V4_SCHEMA",
    "RG3_REFREEZE_V4_SCHEMA",
    "RefreezeV4Error",
    "build_refreeze_v4_in_memory",
    "verify_dspb_refreeze_v4",
    "verify_pll_refreeze_v4",
    "verify_rg3_refreeze_v4",
)
