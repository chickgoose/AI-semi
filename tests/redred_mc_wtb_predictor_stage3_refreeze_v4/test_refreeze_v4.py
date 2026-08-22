from __future__ import annotations

import ast
import copy
from dataclasses import asdict
import json
from pathlib import Path
import unittest
from unittest import mock

from jsonschema import Draft202012Validator, ValidationError

from benchmarks.redred_mc_wtb_predictor_stage3.dspb import DSPBConfig
from benchmarks.redred_mc_wtb_predictor_stage3.dspb_query_stream import (
    generate_dspb_query_stream,
)
from benchmarks.redred_mc_wtb_predictor_stage3.execution_authority import (
    build_stage3_execution_input,
)
from benchmarks.redred_mc_wtb_predictor_stage3.pll_query_stream import (
    generate_pll_query_stream,
)
from benchmarks.redred_mc_wtb_predictor_stage3.pll_query_stream_core import (
    PLL_STREAM_CONFIG_BYTES,
    PLL_STREAM_CONFIG_SHA256,
)
from benchmarks.redred_mc_wtb_predictor_stage3.refreeze_v4 import (
    DSPB_REFREEZE_V4_SCHEMA,
    EXTERNAL_AUTHORITY_SCHEMA,
    FILESYSTEM_PUBLICATION_HOLD,
    PLL_REFREEZE_V4_SCHEMA,
    RG3_REFREEZE_V4_SCHEMA,
    RefreezeV4Error,
    build_refreeze_v4_in_memory,
    verify_dspb_refreeze_v4,
    verify_pll_refreeze_v4,
    verify_rg3_refreeze_v4,
)
from benchmarks.redred_mc_wtb_predictor_stage3.rg3 import RG3_POLICY
from benchmarks.redred_mc_wtb_predictor_stage3.rg3_query_stream import (
    generate_rg3_query_stream,
)
from benchmarks.redred_mc_wtb_predictor_stage3 import refreeze_v4
from benchmarks.redred_mc_wtb_stage4_contract import canonical_sha256
from tests.redred_mc_wtb_predictor_stage3_execution_authority.test_execution_authority import (
    neutral_fixture,
    source_authority,
)


ROOT = Path(__file__).resolve().parents[2]
MODULE = ROOT / "benchmarks" / "redred_mc_wtb_predictor_stage3" / "refreeze_v4.py"
AUTHORITY_SCHEMA_PATH = MODULE.with_name("refreeze_v4_external_authority.schema.json")
RECEIPT_SCHEMA_PATH = MODULE.with_name("refreeze_v4_receipt.schema.json")
CANDIDATE_MANIFEST_SCHEMA = (
    "redred.mc_wtb_predictor_stage3.refreeze_v4_candidate_manifest/v1"
)
CONFIG_MANIFEST_SCHEMA = (
    "redred.mc_wtb_predictor_stage3.refreeze_v4_config_manifest/v1"
)


def _execution():
    registry, events, poses = neutral_fixture()
    return build_stage3_execution_input(
        registry,
        events,
        poses,
        source_events_authority=source_authority(),
        repo_root=ROOT,
    )


def _configuration(candidate_id):
    if candidate_id == RG3_POLICY.candidate_id:
        return {
            "schema": "redred.mc_wtb_predictor_stage3.rg3_query_stream_config/v1",
            "policy": asdict(RG3_POLICY),
        }
    if candidate_id == DSPBConfig().candidate_id:
        return DSPBConfig().to_mapping()
    return json.loads(PLL_STREAM_CONFIG_BYTES.decode("utf-8"))


def _external_authority(stream):
    config = _configuration(stream["candidate_id"])
    if stream["candidate_id"] == DSPBConfig().candidate_id:
        config_sha = DSPBConfig().sha256
    elif stream["candidate_id"] == RG3_POLICY.candidate_id:
        config_sha = canonical_sha256(config)
    else:
        config_sha = PLL_STREAM_CONFIG_SHA256
    candidate_body = {
        "schema": CANDIDATE_MANIFEST_SCHEMA,
        "candidate_id": stream["candidate_id"],
        "query_stream_schema": stream["schema"],
        "candidate_config_sha256": config_sha,
        "candidate_safe_core_manifest_sha256": stream[
            "candidate_safe_core_manifest_sha256"
        ],
        "coordinator_manifest_sha256": stream[
            "coordinator_manifest_sha256"
        ],
    }
    candidate_manifest = dict(
        candidate_body, manifest_sha256=canonical_sha256(candidate_body)
    )
    config_body = {
        "schema": CONFIG_MANIFEST_SCHEMA,
        "candidate_id": stream["candidate_id"],
        "configuration": config,
        "configuration_sha256": config_sha,
    }
    config_manifest = dict(
        config_body, manifest_sha256=canonical_sha256(config_body)
    )
    body = {
        "schema": EXTERNAL_AUTHORITY_SCHEMA,
        "candidate_manifest": candidate_manifest,
        "candidate_manifest_sha256": candidate_manifest["manifest_sha256"],
        "candidate_config_manifest": config_manifest,
        "candidate_config_manifest_sha256": config_manifest[
            "manifest_sha256"
        ],
        "candidate_safe_core_manifest": stream["candidate_safe_core_manifest"],
        "candidate_safe_core_manifest_sha256": stream[
            "candidate_safe_core_manifest_sha256"
        ],
        "coordinator_manifest": stream["coordinator_manifest"],
        "coordinator_manifest_sha256": stream["coordinator_manifest_sha256"],
    }
    return dict(body, authority_sha256=canonical_sha256(body))


def _reseal_authority(authority):
    authority["authority_sha256"] = canonical_sha256({
        key: value for key, value in authority.items()
        if key != "authority_sha256"
    })


class RefreezeV4Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.execution = _execution()
        cls.cases = []
        for generator, expected_schema, verifier in (
            (generate_rg3_query_stream, RG3_REFREEZE_V4_SCHEMA, verify_rg3_refreeze_v4),
            (generate_dspb_query_stream, DSPB_REFREEZE_V4_SCHEMA, verify_dspb_refreeze_v4),
            (generate_pll_query_stream, PLL_REFREEZE_V4_SCHEMA, verify_pll_refreeze_v4),
        ):
            stream = generator(cls.execution)
            cls.cases.append((stream, _external_authority(stream), expected_schema, verifier))
        cls.authority_validator = Draft202012Validator(
            json.loads(AUTHORITY_SCHEMA_PATH.read_text())
        )
        cls.receipt_validator = Draft202012Validator(
            json.loads(RECEIPT_SCHEMA_PATH.read_text())
        )

    def test_all_three_build_validate_and_independently_replay(self):
        for stream, authority, expected_schema, verifier in self.cases:
            with self.subTest(candidate=stream["candidate_id"]):
                self.authority_validator.validate(authority)
                receipt = build_refreeze_v4_in_memory(
                    self.execution,
                    authority,
                    expected_external_authority_sha256=authority[
                        "authority_sha256"
                    ],
                )
                self.receipt_validator.validate(receipt)
                self.assertEqual(receipt["schema"], expected_schema)
                self.assertEqual(receipt["query_stream_aggregate_sha256"], stream["aggregate_sha256"])
                self.assertEqual(receipt["query_stream_replay_sha256"], stream["replay_sha256"])
                self.assertEqual(receipt["query_path_sha256"], stream["query_path_sha256"])
                self.assertEqual(receipt["filesystem_publication_hold"], FILESYSTEM_PUBLICATION_HOLD)
                self.assertEqual(
                    verifier(
                        receipt,
                        self.execution,
                        authority,
                        expected_external_authority_sha256=authority[
                            "authority_sha256"
                        ],
                    ),
                    receipt["aggregate_sha256"],
                )

    def test_external_pin_prevents_self_authorized_manifest_or_config_changes(self):
        _, original, _, _ = self.cases[0]
        for mutation in ("config", "core"):
            authority = copy.deepcopy(original)
            if mutation == "config":
                config_manifest = authority["candidate_config_manifest"]
                config_manifest["configuration"]["policy"][
                    "maximum_pose_interval_ns"
                ] += 1
                config_manifest["configuration_sha256"] = canonical_sha256(
                    config_manifest["configuration"]
                )
                config_manifest["manifest_sha256"] = canonical_sha256({
                    key: value for key, value in config_manifest.items()
                    if key != "manifest_sha256"
                })
                authority["candidate_config_manifest_sha256"] = config_manifest[
                    "manifest_sha256"
                ]
            else:
                authority["candidate_safe_core_manifest"]["files"][0][
                    "sha256"
                ] = "0" * 64
                core = authority["candidate_safe_core_manifest"]
                core["manifest_sha256"] = canonical_sha256({
                    key: value for key, value in core.items()
                    if key != "manifest_sha256"
                })
                authority["candidate_safe_core_manifest_sha256"] = core[
                    "manifest_sha256"
                ]
            _reseal_authority(authority)
            with self.subTest(mutation=mutation), self.assertRaises(RefreezeV4Error):
                build_refreeze_v4_in_memory(
                    self.execution,
                    authority,
                    expected_external_authority_sha256=original[
                        "authority_sha256"
                    ],
                )

    def test_closed_receipt_and_independent_replay_reject_resealed_mutations(self):
        _, authority, _, verifier = self.cases[1]
        receipt = build_refreeze_v4_in_memory(
            self.execution,
            authority,
            expected_external_authority_sha256=authority["authority_sha256"],
        )
        extra = copy.deepcopy(receipt)
        extra["outcome_score"] = 1.0
        extra["aggregate_sha256"] = canonical_sha256({
            key: value for key, value in extra.items() if key != "aggregate_sha256"
        })
        with self.assertRaises(ValidationError):
            self.receipt_validator.validate(extra)
        with self.assertRaises(RefreezeV4Error):
            verifier(
                extra,
                self.execution,
                authority,
                expected_external_authority_sha256=authority["authority_sha256"],
            )
        changed = copy.deepcopy(receipt)
        changed["query_event_count"] += 1
        changed["aggregate_sha256"] = canonical_sha256({
            key: value for key, value in changed.items()
            if key != "aggregate_sha256"
        })
        with self.assertRaises(RefreezeV4Error):
            verifier(
                changed,
                self.execution,
                authority,
                expected_external_authority_sha256=authority["authority_sha256"],
            )

    def test_invalid_v3_fails_before_candidate_replay(self):
        stream, authority, _, _ = self.cases[0]
        invalid = copy.deepcopy(self.execution)
        invalid["query_event_count"] += 1
        with mock.patch(
            "benchmarks.redred_mc_wtb_predictor_stage3.refreeze_v4.generate_rg3_query_stream"
        ) as generator:
            with self.assertRaises(RefreezeV4Error):
                build_refreeze_v4_in_memory(
                    invalid,
                    authority,
                    expected_external_authority_sha256=authority[
                        "authority_sha256"
                    ],
                )
            generator.assert_not_called()
        self.assertEqual(stream["candidate_id"], RG3_POLICY.candidate_id)

    def test_differing_independent_replays_fail_closed(self):
        stream, authority, _, _ = self.cases[0]
        changed = copy.deepcopy(stream)
        changed["query_event_count"] += 1
        changed["aggregate_sha256"] = canonical_sha256({
            key: value for key, value in changed.items()
            if key != "aggregate_sha256"
        })
        with mock.patch(
            "benchmarks.redred_mc_wtb_predictor_stage3.refreeze_v4.generate_rg3_query_stream",
            side_effect=(stream, changed),
        ):
            with self.assertRaisesRegex(RefreezeV4Error, "independent.*differ"):
                build_refreeze_v4_in_memory(
                    self.execution,
                    authority,
                    expected_external_authority_sha256=authority[
                        "authority_sha256"
                    ],
                )

    def test_fixed_root_and_candidate_specific_public_verifier(self):
        _, authority, _, _ = self.cases[0]
        real = refreeze_v4.verify_stage3_execution_input
        with mock.patch.object(
            refreeze_v4,
            "verify_stage3_execution_input",
            wraps=real,
        ) as verifier:
            receipt = build_refreeze_v4_in_memory(
                self.execution,
                authority,
                expected_external_authority_sha256=authority[
                    "authority_sha256"
                ],
            )
        self.assertEqual(verifier.call_args.kwargs["repo_root"], ROOT)
        with self.assertRaisesRegex(RefreezeV4Error, "candidate-specific"):
            verify_dspb_refreeze_v4(
                receipt,
                self.execution,
                authority,
                expected_external_authority_sha256=authority[
                    "authority_sha256"
                ],
            )
        serialized = json.dumps(receipt, sort_keys=True)
        for forbidden in ("label", "selector", "evaluator", "score"):
            self.assertNotIn(forbidden, serialized.lower())

    def test_schemas_are_valid_and_recursively_close_every_object(self):
        for path in (AUTHORITY_SCHEMA_PATH, RECEIPT_SCHEMA_PATH):
            schema = json.loads(path.read_text())
            Draft202012Validator.check_schema(schema)
            stack = [schema]
            while stack:
                value = stack.pop()
                if isinstance(value, dict):
                    if value.get("type") == "object":
                        self.assertIs(
                            value.get("additionalProperties"),
                            False,
                            msg=str(path),
                        )
                    stack.extend(value.values())
                elif isinstance(value, list):
                    stack.extend(value)

    def test_no_old_runner_evaluator_label_or_publication_api_and_py38(self):
        source = MODULE.read_text()
        tree = ast.parse(source, feature_version=(3, 8))
        imported = []
        public_functions = []
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                imported.append(node.module or "")
            elif isinstance(node, ast.Import):
                imported.extend(alias.name for alias in node.names)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if not node.name.startswith("_"):
                    public_functions.append(node.name)
        self.assertFalse(any("development_refreeze" in name for name in imported))
        self.assertFalse(any("evaluator" in name for name in imported))
        self.assertFalse(any("label" in name for name in imported))
        self.assertFalse(any("publish" in name or "write" in name for name in public_functions))


if __name__ == "__main__":
    unittest.main()
