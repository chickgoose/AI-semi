"""Fail-closed and lifetime contracts for campaign candidate phase isolation."""

from __future__ import annotations

import ast
from contextlib import ExitStack
from dataclasses import replace
import gc
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import weakref

from benchmarks.redred_mc_wtb_predictor_stage3 import campaign108
from benchmarks.redred_mc_wtb_stage4_contract import (
    canonical_json_bytes,
    canonical_sha256,
)
from tests.redred_mc_wtb_predictor_stage3_campaign import (
    test_campaign108 as campaign_test_support,
)


ROOT = Path(__file__).resolve().parents[2]
WORKER = (
    ROOT / "benchmarks" / "redred_mc_wtb_predictor_stage3"
    / "campaign_phase_child.py"
)


def _response(request, runtime):
    body = {
        "schema": campaign108.PHASE_RESPONSE_SCHEMA,
        "mode": request["mode"],
        "candidate_id": request["candidate_id"],
        "adapter_aggregate_sha256": request[
            "expected_adapter_aggregate_sha256"
        ],
        "neutral_input_sha256": request["expected_neutral_input_sha256"],
        "native_output_size_bytes": 123,
        "native_output_bytes_sha256": "a" * 64,
        "native_output_semantic_sha256": "b" * 64,
        "runtime_manifest": runtime,
        "runtime_manifest_sha256": canonical_sha256(runtime),
    }
    return canonical_json_bytes(dict(
        body, aggregate_sha256=canonical_sha256(body)
    ))


class RichOutput(dict):
    """Weak-referenceable mapping used to prove candidate-output release."""


class CampaignPhaseIsolationTests(unittest.TestCase):
    def test_sources_parse_as_python38(self):
        for path in (Path(campaign108.__file__), WORKER, Path(__file__)):
            ast.parse(path.read_text(encoding="utf-8"), feature_version=(3, 8))

    def test_fixed_subprocess_command_environment_and_compact_response(self):
        runtime = campaign108._phase_runtime_manifest()

        def run(command, **kwargs):
            request = json.loads(kwargs["input"].decode("utf-8"))
            self.assertEqual(canonical_json_bytes(request), kwargs["input"])
            self.assertEqual(command, (
                str(Path(sys.executable).resolve()), "-I", "-S", "-B",
                str(WORKER), "production",
            ))
            self.assertEqual(kwargs["cwd"], str(ROOT))
            self.assertEqual(
                kwargs["env"], {"LANG": "C", "LC_ALL": "C", "TZ": "UTC"}
            )
            self.assertEqual(kwargs["timeout"], 600)
            self.assertIs(kwargs["close_fds"], True)
            return subprocess.CompletedProcess(
                command, 0, _response(request, runtime), b""
            )

        with mock.patch.object(campaign108, "_phase_runtime_manifest", return_value=runtime), mock.patch.object(
            campaign108.subprocess, "run", side_effect=run
        ) as invoked:
            response = campaign108._invoke_candidate_phase(
                "production", campaign108.RG3_ID, Path("dataset"),
                Path("campaign/rg3.native-output.json"), "1" * 64,
                "2" * 64,
            )
        self.assertEqual(invoked.call_count, 1)
        self.assertNotIn("candidate_output", response)
        self.assertNotIn("windows", response)
        self.assertEqual(response["native_output_size_bytes"], 123)

    def test_phase_process_failures_and_framing_fail_closed(self):
        completed = (
            subprocess.CompletedProcess((), 1, b"", b""),
            subprocess.CompletedProcess((), 0, b"{}", b"error"),
            subprocess.CompletedProcess((), 0, b"", b""),
            subprocess.CompletedProcess((), 0, b"{}\n\n", b""),
            subprocess.CompletedProcess((), 0, b'{"x": 1}', b""),
        )
        for index, result in enumerate(completed):
            with self.subTest(index=index), mock.patch.object(
                campaign108.subprocess, "run", return_value=result
            ), self.assertRaises(campaign108.Campaign108Error):
                campaign108._invoke_candidate_phase(
                    "production", campaign108.RG3_ID, Path("dataset"),
                    Path("campaign/rg3.native-output.json"), "1" * 64,
                    "2" * 64,
                )
        with mock.patch.object(
            campaign108.subprocess, "run",
            side_effect=subprocess.TimeoutExpired(("python",), 600),
        ), self.assertRaises(campaign108.Campaign108Error):
            campaign108._invoke_candidate_phase(
                "production", campaign108.RG3_ID, Path("dataset"),
                Path("campaign/rg3.native-output.json"), "1" * 64,
                "2" * 64,
            )

    def test_candidate_rich_objects_do_not_overlap_and_bytes_are_append_only(self):
        candidate_id = campaign108.RG3_ID
        original = campaign108._candidate(candidate_id)
        bundle, baseline = campaign_test_support._fixture()
        neutral = campaign108._neutral_view(bundle)
        expected = campaign108._json_bytes(original.adapter(neutral, baseline))
        references = []
        validated_references = []
        real_validate = campaign108._validate_native_output

        def adapter(phase_neutral, phase_baseline):
            gc.collect()
            self.assertTrue(all(
                reference() is None for reference in references
            ), "production rich candidate output survived into replay")
            self.assertTrue(all(
                reference() is None for reference in validated_references
            ), "validated production rich output survived into replay")
            output = RichOutput(original.adapter(phase_neutral, phase_baseline))
            references.append(weakref.ref(output))
            return output

        def validate(value, selected, phase_neutral, phase_baseline):
            output = RichOutput(real_validate(
                value, selected, phase_neutral, phase_baseline
            ))
            validated_references.append(weakref.ref(output))
            return output

        spec = replace(original, adapter=adapter)
        with tempfile.TemporaryDirectory() as temporary, ExitStack() as stack:
            root = Path(temporary)
            campaign_dir = root / "campaign"
            campaign_dir.mkdir()
            native_path = campaign108._artifact_paths(
                campaign_dir, candidate_id
            )["native_output"]
            stack.enter_context(mock.patch.object(
                campaign108, "_CANDIDATES", {candidate_id: spec}
            ))
            stack.enter_context(mock.patch.object(
                campaign108, "build_locked_stage3_new108_adapter",
                return_value=bundle,
            ))
            stack.enter_context(mock.patch.object(
                campaign108, "verify_stage3_new108_adapter",
                return_value=bundle.provenance_seal["aggregate_sha256"],
            ))
            stack.enter_context(mock.patch.object(
                campaign108, "evaluate_current_cav_registry_bounded",
                return_value=baseline,
            ))
            stack.enter_context(mock.patch.object(
                campaign108, "_validate_native_output", new=validate
            ))
            adapter_sha = str(bundle.provenance_seal["aggregate_sha256"])
            neutral_sha = campaign108._neutral_projection_sha256(neutral)
            production = campaign108._execute_candidate_phase(
                "production", candidate_id, root / "dataset", native_path,
                adapter_sha, neutral_sha,
            )
            gc.collect()
            self.assertIsNone(references[0]())
            verification = campaign108._execute_candidate_phase(
                "verification", candidate_id, root / "dataset", native_path,
                adapter_sha, neutral_sha,
            )
            gc.collect()
            self.assertTrue(all(reference() is None for reference in references))
            self.assertTrue(all(
                reference() is None for reference in validated_references
            ))
            self.assertEqual(production, verification)
            self.assertEqual(native_path.read_bytes(), expected)
            preserved = native_path.read_bytes()
            with self.assertRaisesRegex(
                campaign108.Campaign108Error, "rich native output"
            ):
                campaign108._execute_candidate_phase(
                    "production", candidate_id, root / "dataset", native_path,
                    adapter_sha, neutral_sha,
                )
            self.assertEqual(native_path.read_bytes(), preserved)

    def test_parent_reopens_rich_output_only_after_verification(self):
        helper = campaign_test_support.Campaign108Tests()
        candidate_id = campaign108.RG3_ID
        spec = campaign108._candidate(candidate_id)
        bundle, baseline = campaign_test_support._fixture()
        phase_order = []
        real_execute = campaign108._execute_candidate_phase
        real_read_json = campaign108._read_json_bytes

        with tempfile.TemporaryDirectory() as temporary, ExitStack() as stack:
            root = Path(temporary)
            config, cncp = helper._files(root, candidate_id)
            campaign_dir = root / "campaign"
            helper._run_patches(
                stack, spec, bundle, baseline,
                campaign_test_support._fake_projection,
            )

            def invoke(
                mode, selected, dataset, native_path, adapter_sha, neutral_sha,
                expected_runtime=None,
            ):
                phase_order.append(mode)
                return real_execute(
                    mode, selected, dataset, native_path, adapter_sha, neutral_sha
                )

            def read_json(payload, where):
                if where == "rich native output":
                    self.assertEqual(
                        phase_order, ["production", "verification"]
                    )
                return real_read_json(payload, where)

            stack.enter_context(mock.patch.object(
                campaign108, "_invoke_candidate_phase", side_effect=invoke
            ))
            stack.enter_context(mock.patch.object(
                campaign108, "_read_json_bytes", side_effect=read_json
            ))
            receipt = campaign108.run_campaign108(
                candidate_id, root / "dataset", config, cncp, campaign_dir
            )
            self.assertEqual(phase_order, ["production", "verification"])
            self.assertEqual(
                campaign108.verify_campaign108_receipt(receipt, campaign_dir),
                receipt["receipt_sha256"],
            )

    def test_direct_worker_rejects_unknown_or_noncanonical_requests_silently(self):
        command = (
            str(Path(sys.executable).resolve()), "-I", "-S", "-B",
            str(WORKER), "production",
        )
        for raw, mode in ((b"{}\n", "production"), (b"{}", "unknown")):
            actual = command[:-1] + (mode,)
            result = subprocess.run(
                actual, input=raw, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, cwd=str(ROOT),
                env={"LANG": "C", "LC_ALL": "C", "TZ": "UTC"},
                timeout=30, check=False, close_fds=True,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, b"")
            self.assertEqual(result.stderr, b"")


if __name__ == "__main__":
    unittest.main()
