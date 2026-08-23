"""Fail-closed and lifetime contracts for campaign candidate phase isolation."""

from __future__ import annotations

import ast
from contextlib import ExitStack
from dataclasses import replace
import gc
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import tracemalloc
import unittest
from unittest import mock
import weakref

from benchmarks.redred_mc_wtb_predictor_stage3 import campaign108
from benchmarks.redred_mc_wtb_predictor_stage3 import (
    dspb_output,
    pll_output,
    rg3_output,
)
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
POSTPROCESS_WORKER = (
    ROOT / "benchmarks" / "redred_mc_wtb_predictor_stage3"
    / "campaign_postprocess_child.py"
)
FIXTURE_HARNESS = Path(__file__).with_name("phase_child_fixture_harness.py")
POSTPROCESS_FIXTURE_HARNESS = Path(__file__).with_name(
    "postprocess_child_fixture_harness.py"
)
POSTPROCESS_RLIMIT_HARNESS = Path(__file__).with_name(
    "postprocess_child_rlimit_harness.py"
)
FIXTURE_EPOCH = 1
FIXTURE_ATTEMPT_SHA256 = "8" * 64


def _response(request, runtime):
    body = {
        "schema": campaign108.PHASE_RESPONSE_SCHEMA,
        "mode": request["mode"],
        "candidate_id": request["candidate_id"],
        "adapter_aggregate_sha256": request[
            "expected_execution_context"
        ]["adapter_aggregate_sha256"],
        "neutral_input_sha256": request["expected_execution_context"][
            "neutral_input_sha256"
        ],
        "execution_context_sha256": request[
            "expected_execution_context_sha256"
        ],
        "native_output_size_bytes": 123,
        "native_output_bytes_sha256": "a" * 64,
        "native_output_semantic_sha256": "b" * 64,
        "runtime_manifest": runtime,
        "runtime_manifest_sha256": canonical_sha256(runtime),
    }
    return canonical_json_bytes(dict(
        body, aggregate_sha256=canonical_sha256(body)
    ))


def _context(adapter_sha="1" * 64, neutral_sha="2" * 64, window_id="window"):
    body = {
        "schema": campaign108.EXECUTION_CONTEXT_SCHEMA,
        "adapter_aggregate_sha256": adapter_sha,
        "neutral_input_sha256": neutral_sha,
        "ordered_window_ids": [window_id],
        "window_count": 1,
    }
    return dict(body, aggregate_sha256=canonical_sha256(body))


class RichOutput(dict):
    """Weak-referenceable mapping used to prove candidate-output release."""


class CampaignPhaseIsolationTests(unittest.TestCase):
    def _postprocess_fixture(self, root, event_repetitions=0):
        candidate_id = campaign108.RG3_ID
        bundle, baseline = campaign_test_support._fixture()
        neutral = campaign108._neutral_view(bundle)
        compact = campaign108._neutral_baseline_view(baseline, neutral)
        context = campaign108._execution_context(neutral, compact)
        config, cncp = campaign_test_support.Campaign108Tests()._files(
            root, candidate_id
        )
        campaign_dir = root / "campaign"
        campaign_dir.mkdir()
        paths = campaign108._artifact_paths(campaign_dir, candidate_id)
        output = campaign108._candidate(candidate_id).adapter(neutral, compact)
        if event_repetitions:
            output = dict(output)
            windows = [dict(window) for window in output["windows"]]
            events = [
                dict(event)
                for unused in range(event_repetitions)
                for event in windows[0]["events"]
            ]
            windows[0]["events"] = events
            windows[0]["events_sha256"] = canonical_sha256(events)
            output["windows"] = windows
            unsigned = dict(output)
            unsigned.pop("aggregate_sha256")
            output["aggregate_sha256"] = canonical_sha256(unsigned)
        output = campaign108._validate_native_output_context(
            output, campaign108._candidate(candidate_id), context
        )
        size, digest = campaign108._stream_native_output(
            paths["native_output"], output, "production"
        )
        native_identity = {
            "size_bytes": size,
            "bytes_sha256": digest,
            "semantic_sha256": output["aggregate_sha256"],
        }
        runtime = campaign108._postprocess_runtime_manifest()
        return (
            candidate_id, config, cncp, paths, context, native_identity,
            runtime,
        )

    def test_sources_parse_as_python38(self):
        for path in (
            Path(campaign108.__file__), WORKER, POSTPROCESS_WORKER,
            FIXTURE_HARNESS, POSTPROCESS_FIXTURE_HARNESS,
            POSTPROCESS_RLIMIT_HARNESS, Path(__file__)
        ):
            ast.parse(path.read_text(encoding="utf-8"), feature_version=(3, 8))

    def test_phase_timeout_is_fixed_at_one_hour(self):
        self.assertEqual(campaign108._PHASE_TIMEOUT_SECONDS, 3600)

    def test_capped_subprocess_enforces_phase_timeout(self):
        command = (
            str(Path(sys.executable).resolve()), "-I", "-S", "-B", "-c",
            "import time; time.sleep(60)",
        )
        with mock.patch.object(
            campaign108, "_PHASE_TIMEOUT_SECONDS", 0.05
        ), self.assertRaises(subprocess.TimeoutExpired) as raised:
            campaign108._run_capped_subprocess(command, b"")
        self.assertEqual(raised.exception.cmd, command)
        self.assertEqual(raised.exception.timeout, 0.05)

    def test_fixed_subprocess_command_environment_and_compact_response(self):
        runtime = campaign108._phase_runtime_manifest()
        context = _context()

        def run(command, request_bytes):
            request = json.loads(request_bytes.decode("utf-8"))
            self.assertEqual(canonical_json_bytes(request), request_bytes)
            self.assertEqual(command, (
                str(Path(sys.executable).resolve()), "-I", "-S", "-B",
                str(WORKER), "production",
            ))
            return subprocess.CompletedProcess(
                command, 0, _response(request, runtime), b""
            )

        with mock.patch.object(campaign108, "_phase_runtime_manifest", return_value=runtime), mock.patch.object(
            campaign108, "_run_capped_subprocess", side_effect=run
        ) as invoked:
            response = campaign108._invoke_candidate_phase(
                "production", campaign108.RG3_ID, Path("dataset"),
                Path("campaign/rg3.native-output.json"), context,
            )
        self.assertEqual(invoked.call_count, 1)
        self.assertNotIn("candidate_output", response)
        self.assertNotIn("windows", response)
        self.assertEqual(response["native_output_size_bytes"], 123)

    def test_actual_projection_then_fresh_screen_children_preserve_bytes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (
                candidate_id, config, cncp, paths, context,
                native_identity, runtime,
            ) = self._postprocess_fixture(root)
            native = campaign108._read_json_bytes(
                paths["native_output"].read_bytes(), "fixture native output"
            )
            legacy = campaign108._validate_projection(
                native, campaign108._project_native_output(native),
                campaign108._candidate(candidate_id),
            )
            expected_projection = campaign108._json_bytes(legacy[1])
            expected_screen = campaign108._json_bytes(legacy[0])
            expected_executable = legacy[2]
            del native, legacy
            gc.collect()

            projection_request = campaign108._postprocess_request(
                "projection", candidate_id, root / "dataset", config, cncp,
                paths, context, native_identity, runtime, FIXTURE_EPOCH,
                FIXTURE_ATTEMPT_SHA256,
            )
            projection_command = (
                str(Path(sys.executable).resolve()), "-I", "-S", "-B",
                str(POSTPROCESS_WORKER), "projection",
            )
            processes = []
            real_popen = subprocess.Popen

            def spawn(*args, **kwargs):
                process = real_popen(*args, **kwargs)
                processes.append(process)
                return process

            with mock.patch.object(
                campaign108.subprocess, "Popen", side_effect=spawn
            ):
                projection_completed = campaign108._run_capped_subprocess(
                    projection_command, canonical_json_bytes(projection_request)
                )
            self.assertEqual(projection_completed.returncode, 0)
            self.assertEqual(projection_completed.stderr, b"")
            projection = campaign108._verify_postprocess_response(
                json.loads(projection_completed.stdout), "projection",
                candidate_id, context, runtime, native_identity,
                FIXTURE_EPOCH, FIXTURE_ATTEMPT_SHA256,
                projection_request["request_sha256"],
            )
            self.assertFalse(projection["labels_accessed"])
            self.assertEqual(
                paths["projection_receipt"].read_bytes(), expected_projection
            )
            self.assertEqual(paths["screen_output"].read_bytes(), expected_screen)
            self.assertEqual(
                paths["executable_artifact"].read_bytes(), expected_executable
            )

            screen_request = campaign108._postprocess_request(
                "screen", candidate_id, root / "dataset", config, cncp,
                paths, context, native_identity, runtime, FIXTURE_EPOCH,
                FIXTURE_ATTEMPT_SHA256, projection,
            )
            screen_command = (
                str(Path(sys.executable).resolve()), "-I", "-S", "-B",
                str(POSTPROCESS_FIXTURE_HARNESS), "screen",
            )
            with mock.patch.object(
                campaign108.subprocess, "Popen", side_effect=spawn
            ):
                screen_completed = campaign108._run_capped_subprocess(
                    screen_command, canonical_json_bytes(screen_request)
                )
            self.assertEqual(screen_completed.returncode, 0)
            self.assertEqual(screen_completed.stderr, b"")
            screen = campaign108._verify_postprocess_response(
                json.loads(screen_completed.stdout), "screen", candidate_id,
                context, runtime, native_identity, FIXTURE_EPOCH,
                FIXTURE_ATTEMPT_SHA256, screen_request["request_sha256"],
            )
            self.assertTrue(screen["labels_accessed"])
            self.assertEqual(
                screen["projection_phase_response_sha256"],
                projection["aggregate_sha256"],
            )
            result = json.loads(paths["screen_result"].read_text(encoding="utf-8"))
            self.assertTrue(result["labels_accessed"])
            self.assertNotEqual(result["screen_process_id"], os.getpid())
            verification_request = campaign108._postprocess_request(
                "verification", candidate_id, root / "dataset", config, cncp,
                paths, context, native_identity, runtime, FIXTURE_EPOCH,
                FIXTURE_ATTEMPT_SHA256, projection,
            )
            verification_command = projection_command[:-1] + ("verification",)
            with mock.patch.object(
                campaign108.subprocess, "Popen", side_effect=spawn
            ):
                verification_completed = campaign108._run_capped_subprocess(
                    verification_command,
                    canonical_json_bytes(verification_request),
                )
            self.assertEqual(verification_completed.returncode, 0)
            verification = campaign108._verify_postprocess_response(
                json.loads(verification_completed.stdout), "verification",
                candidate_id, context, runtime, native_identity,
                FIXTURE_EPOCH, FIXTURE_ATTEMPT_SHA256,
                verification_request["request_sha256"],
            )
            self.assertFalse(verification["labels_accessed"])
            self.assertEqual(
                verification["projection_phase_response_sha256"],
                projection["aggregate_sha256"],
            )
            self.assertEqual(len(processes), 3)
            self.assertEqual(len({process.pid for process in processes}), 3)
            self.assertTrue(all(
                process.returncode is not None for process in processes
            ))

    def test_screen_child_rejects_projection_artifact_mutation(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (
                candidate_id, config, cncp, paths, context,
                native_identity, runtime,
            ) = self._postprocess_fixture(root)
            projection_request = campaign108._postprocess_request(
                "projection", candidate_id, root / "dataset", config, cncp,
                paths, context, native_identity, runtime, FIXTURE_EPOCH,
                FIXTURE_ATTEMPT_SHA256,
            )
            projection = campaign108._execute_projection_phase(
                candidate_id, paths["native_output"],
                paths["projection_receipt"], paths["screen_output"],
                paths["executable_artifact"], config, context,
                native_identity, runtime, FIXTURE_EPOCH,
                FIXTURE_ATTEMPT_SHA256,
                projection_request["request_sha256"],
            )
            paths["screen_output"].write_bytes(
                paths["screen_output"].read_bytes() + b"mutation"
            )
            request = campaign108._postprocess_request(
                "screen", candidate_id, root / "dataset", config, cncp,
                paths, context, native_identity, runtime, FIXTURE_EPOCH,
                FIXTURE_ATTEMPT_SHA256, projection,
            )
            command = (
                str(Path(sys.executable).resolve()), "-I", "-S", "-B",
                str(POSTPROCESS_FIXTURE_HARNESS), "screen",
            )
            completed = campaign108._run_capped_subprocess(
                command, canonical_json_bytes(request)
            )
            self.assertNotEqual(completed.returncode, 0)
            self.assertEqual(completed.stdout, b"")
            self.assertEqual(completed.stderr, b"")
            self.assertFalse(paths["screen_result"].exists())

    def test_postprocess_authority_and_response_mutations_fail_closed(self):
        context = _context()
        native = {
            "size_bytes": 10,
            "bytes_sha256": "3" * 64,
            "semantic_sha256": "4" * 64,
        }
        runtime = campaign108._postprocess_runtime_manifest()
        paths = {
            name: Path("campaign") / (name + ".artifact")
            for name in (
                "native_output", "projection_receipt", "screen_output",
                "executable_artifact", "screen_result",
            )
        }
        authority = dict(campaign108._postprocess_authority(
            context, runtime, native, FIXTURE_EPOCH,
            FIXTURE_ATTEMPT_SHA256, Path("dataset"), Path("config"),
            Path("cncp"), paths,
        ))
        authority["worker_sha256"] = "0" * 64
        unsigned = dict(authority)
        unsigned.pop("aggregate_sha256")
        authority["aggregate_sha256"] = canonical_sha256(unsigned)
        with self.assertRaisesRegex(
            campaign108.Campaign108Error, "postprocess authority seal"
        ):
            campaign108._verify_postprocess_authority(authority)

        artifact = {
            "size_bytes": 7,
            "bytes_sha256": "5" * 64,
            "semantic_sha256": "6" * 64,
        }
        executable = dict(artifact, semantic_sha256="5" * 64)
        response = dict(campaign108._postprocess_response(
            "projection", campaign108.RG3_ID, context, native,
            artifact, artifact, executable, "7" * 64, runtime,
            FIXTURE_EPOCH, FIXTURE_ATTEMPT_SHA256, "9" * 64,
        ))
        response["labels_accessed"] = True
        unsigned = dict(response)
        unsigned.pop("aggregate_sha256")
        response["aggregate_sha256"] = canonical_sha256(unsigned)
        with self.assertRaisesRegex(
            campaign108.Campaign108Error, "label boundary"
        ):
            campaign108._verify_postprocess_response(
                response, "projection", campaign108.RG3_ID,
                context, runtime, native, FIXTURE_EPOCH,
                FIXTURE_ATTEMPT_SHA256, "9" * 64,
            )

    def test_postprocess_stale_epoch_and_request_response_fail_closed(self):
        context = _context()
        native = {
            "size_bytes": 10,
            "bytes_sha256": "3" * 64,
            "semantic_sha256": "4" * 64,
        }
        artifact = {
            "size_bytes": 7,
            "bytes_sha256": "5" * 64,
            "semantic_sha256": "6" * 64,
        }
        executable = dict(artifact, semantic_sha256="5" * 64)
        runtime = campaign108._postprocess_runtime_manifest()
        paths = {
            name: Path("campaign") / (name + ".artifact")
            for name in (
                "native_output", "projection_receipt", "screen_output",
                "executable_artifact", "screen_result",
            )
        }
        projection_request = campaign108._postprocess_request(
            "projection", campaign108.RG3_ID, Path("dataset"),
            Path("config"), Path("cncp"), paths, context, native, runtime,
            FIXTURE_EPOCH, FIXTURE_ATTEMPT_SHA256,
        )
        projection = campaign108._postprocess_response(
            "projection", campaign108.RG3_ID, context, native, artifact,
            artifact, executable, "7" * 64, runtime, FIXTURE_EPOCH,
            FIXTURE_ATTEMPT_SHA256, projection_request["request_sha256"],
        )
        with self.assertRaisesRegex(
            campaign108.Campaign108Error, "response binding"
        ):
            campaign108._postprocess_request(
                "screen", campaign108.RG3_ID, Path("dataset"),
                Path("config"), Path("cncp"), paths, context, native,
                runtime, 2, FIXTURE_ATTEMPT_SHA256, projection,
            )
        with self.assertRaisesRegex(
            campaign108.Campaign108Error, "response binding"
        ):
            campaign108._postprocess_request(
                "screen", campaign108.RG3_ID, Path("dataset"),
                Path("config"), Path("cncp"), paths, context, native,
                runtime, FIXTURE_EPOCH, "f" * 64, projection,
            )

        mutated = dict(projection)
        mutated["request_sha256"] = "0" * 64
        unsigned = dict(mutated)
        unsigned.pop("aggregate_sha256")
        mutated["aggregate_sha256"] = canonical_sha256(unsigned)
        with self.assertRaisesRegex(
            campaign108.Campaign108Error, "response binding"
        ):
            campaign108._verify_postprocess_response(
                mutated, "projection", campaign108.RG3_ID, context, runtime,
                native, FIXTURE_EPOCH, FIXTURE_ATTEMPT_SHA256,
                projection_request["request_sha256"],
            )

    def test_postprocess_invocation_uses_shared_stdout_cap(self):
        context = _context()
        native = {
            "size_bytes": 10,
            "bytes_sha256": "3" * 64,
            "semantic_sha256": "4" * 64,
        }
        paths = {
            name: Path("campaign") / (name + ".artifact")
            for name in (
                "native_output", "projection_receipt", "screen_output",
                "executable_artifact", "screen_result",
            )
        }
        with mock.patch.object(
            campaign108, "_run_capped_subprocess",
            side_effect=campaign108.Campaign108Error(
                "candidate phase output exceeds byte cap"
            ),
        ) as capped, self.assertRaisesRegex(
            campaign108.Campaign108Error, "exceeds byte cap"
        ):
            campaign108._invoke_postprocess_phase(
                "projection", campaign108.RG3_ID, Path("dataset"),
                Path("config"), Path("cncp"), paths, context, native,
                campaign108._postprocess_runtime_manifest(), FIXTURE_EPOCH,
                FIXTURE_ATTEMPT_SHA256,
            )
        command = capped.call_args.args[0]
        self.assertEqual(command[-2:], (str(POSTPROCESS_WORKER), "projection"))

    def test_parent_attempt_has_no_rich_postprocess_graph_calls(self):
        source = ast.parse(Path(campaign108.__file__).read_text(encoding="utf-8"))
        attempt = next(
            node for node in source.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name == "_run_campaign108_attempt"
        )
        called = {
            node.func.id
            for node in ast.walk(attempt)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
        }
        self.assertNotIn("_read_regular_bytes", called)
        self.assertNotIn("_project_native_output", called)
        self.assertNotIn("_validate_projection", called)
        self.assertNotIn("run_locked_screen108", called)

    def test_phase_process_failures_and_framing_fail_closed(self):
        context = _context()
        completed = (
            subprocess.CompletedProcess((), 1, b"", b""),
            subprocess.CompletedProcess((), 0, b"{}", b"error"),
            subprocess.CompletedProcess((), 0, b"", b""),
            subprocess.CompletedProcess((), 0, b"{}\n\n", b""),
            subprocess.CompletedProcess((), 0, b'{"x": 1}', b""),
        )
        for index, result in enumerate(completed):
            with self.subTest(index=index), mock.patch.object(
                campaign108, "_run_capped_subprocess", return_value=result
            ), self.assertRaises(campaign108.Campaign108Error):
                campaign108._invoke_candidate_phase(
                    "production", campaign108.RG3_ID, Path("dataset"),
                    Path("campaign/rg3.native-output.json"), context,
                )
        with mock.patch.object(
            campaign108, "_run_capped_subprocess",
            side_effect=subprocess.TimeoutExpired(
                ("python",), campaign108._PHASE_TIMEOUT_SECONDS
            ),
        ), self.assertRaises(campaign108.Campaign108Error):
            campaign108._invoke_candidate_phase(
                "production", campaign108.RG3_ID, Path("dataset"),
                Path("campaign/rg3.native-output.json"), context,
            )

    def test_candidate_rich_objects_do_not_overlap_and_bytes_are_append_only(self):
        candidate_id = campaign108.RG3_ID
        original = campaign108._candidate(candidate_id)
        bundle, baseline = campaign_test_support._fixture()
        neutral = campaign108._neutral_view(bundle)
        expected = campaign108._json_bytes(original.adapter(neutral, baseline))
        references = []
        validated_references = []
        real_validate = campaign108._validate_native_output_context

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

        def validate(value, selected, context):
            output = RichOutput(real_validate(
                value, selected, context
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
                campaign108, "_validate_native_output_context", new=validate
            ))
            compact = campaign108._neutral_baseline_view(baseline, neutral)
            context = campaign108._execution_context(neutral, compact)
            production = campaign108._execute_candidate_phase(
                "production", candidate_id, root / "dataset", native_path,
                context,
            )
            gc.collect()
            self.assertIsNone(references[0]())
            verification = campaign108._execute_candidate_phase(
                "verification", candidate_id, root / "dataset", native_path,
                context, {
                    "size_bytes": production["native_output_size_bytes"],
                    "bytes_sha256": production["native_output_bytes_sha256"],
                    "semantic_sha256": production[
                        "native_output_semantic_sha256"
                    ],
                },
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
                    context,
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
        real_compact = campaign108._compact_neutral_baseline_view
        real_neutral_view = campaign108._neutral_view
        real_validate_context = campaign108._validate_native_output_context
        baseline_references = []
        neutral_references = []
        native_references = []
        projection_references = []
        inside_child = [False]

        with tempfile.TemporaryDirectory() as temporary, ExitStack() as stack:
            root = Path(temporary)
            config, cncp = helper._files(root, candidate_id)
            campaign_dir = root / "campaign"
            helper._run_patches(
                stack, spec, bundle, baseline,
                campaign_test_support._fake_projection,
            )

            def compact(view):
                result = real_compact(view)
                baseline_references.append(weakref.ref(result))
                return result

            def neutral_view(candidate_bundle):
                result = real_neutral_view(candidate_bundle)
                neutral_references.append(weakref.ref(result))
                return result

            def validate_context(value, selected, context):
                result = real_validate_context(value, selected, context)
                if not inside_child[0]:
                    result = RichOutput(result)
                    native_references.append(weakref.ref(result))
                return result

            def project(native):
                result = campaign_test_support._fake_projection(native)
                projection_references.append(weakref.ref(result))
                return result

            def screen(dataset, output_path, executable_path, config_path, cncp_value):
                gc.collect()
                self.assertTrue(all(ref() is None for ref in native_references))
                self.assertTrue(all(ref() is None for ref in projection_references))
                return helper._screen(candidate_id)(
                    dataset, output_path, executable_path, config_path, cncp_value
                )

            def invoke(
                mode, selected, dataset, native_path, context,
                expected_runtime=None, expected_native_output=None,
            ):
                gc.collect()
                self.assertTrue(all(ref() is None for ref in baseline_references))
                self.assertTrue(all(ref() is None for ref in neutral_references))
                phase_order.append(mode)
                native_identity = None if expected_native_output is None else {
                    "size_bytes": expected_native_output[
                        "native_output_size_bytes"
                    ],
                    "bytes_sha256": expected_native_output[
                        "native_output_bytes_sha256"
                    ],
                    "semantic_sha256": expected_native_output[
                        "native_output_semantic_sha256"
                    ],
                }
                inside_child[0] = True
                try:
                    result = real_execute(
                        mode, selected, dataset, native_path, context,
                        native_identity,
                    )
                finally:
                    inside_child[0] = False
                runtime = (
                    campaign108._phase_runtime_manifest()
                    if expected_runtime is None else expected_runtime
                )
                return campaign108._phase_response(
                    mode, selected, context,
                    result["native_output_size_bytes"],
                    result["native_output_bytes_sha256"],
                    result["native_output_semantic_sha256"], runtime,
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
                campaign108, "_compact_neutral_baseline_view", new=compact
            ))
            stack.enter_context(mock.patch.object(
                campaign108, "_neutral_view", new=neutral_view
            ))
            stack.enter_context(mock.patch.object(
                campaign108, "_validate_native_output_context",
                new=validate_context,
            ))
            stack.enter_context(mock.patch.object(
                campaign108, "_project_native_output", new=project
            ))
            stack.enter_context(mock.patch.object(
                campaign108.screen108, "run_locked_screen108", new=screen
            ))
            stack.enter_context(mock.patch.object(
                campaign108, "_read_json_bytes", side_effect=read_json
            ))
            receipt = campaign108.run_campaign108(
                candidate_id, root / "dataset", config, cncp, campaign_dir
            )
            self.assertEqual(phase_order, ["production", "verification"])
            self.assertEqual(
                [
                    call.args[0]
                    for call in campaign108._invoke_postprocess_phase.call_args_list
                ],
                ["projection", "screen"],
            )
            gc.collect()
            self.assertTrue(all(ref() is None for ref in native_references))
            self.assertTrue(all(ref() is None for ref in projection_references))
            self.assertEqual(
                campaign108.verify_campaign108_receipt(receipt, campaign_dir),
                receipt["receipt_sha256"],
            )
            self.assertEqual(
                campaign108._invoke_postprocess_phase.call_args_list[-1].args[0],
                "verification",
            )

    def test_public_verifier_never_parses_rich_artifacts_in_parent(self):
        source = ast.parse(Path(campaign108.__file__).read_text(encoding="utf-8"))
        verifier = next(
            node for node in source.body
            if isinstance(node, ast.FunctionDef)
            and node.name == "verify_campaign108_receipt"
        )
        parent_json_artifacts = {
            node.args[0].value
            for node in ast.walk(verifier)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "json"
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, str)
        }
        self.assertTrue({
            "campaign_authority", "phase_authority",
            "postprocess_authority", "replay", "generator_evidence",
            "attempt", "screen_result",
        }.issuperset(parent_json_artifacts))
        self.assertTrue({
            "native_output", "projection_receipt", "screen_output",
        }.isdisjoint(parent_json_artifacts))
        modes = [
            node.args[0].value
            for node in ast.walk(verifier)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "_invoke_postprocess_phase"
            and node.args
            and isinstance(node.args[0], ast.Constant)
        ]
        self.assertEqual(modes, ["verification"])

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

    def test_actual_isolated_child_production_and_verification_end_to_end(self):
        candidate_id = campaign108.RG3_ID
        bundle, baseline = campaign_test_support._fixture()
        neutral = campaign108._neutral_view(bundle)
        compact = campaign108._neutral_baseline_view(baseline, neutral)
        context = campaign108._execution_context(neutral, compact)
        runtime = campaign108._phase_runtime_manifest()
        expected_output = campaign108._json_bytes(
            campaign108._candidate(candidate_id).adapter(neutral, compact)
        )
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            campaign_dir = root / "campaign"
            campaign_dir.mkdir()
            native_path = campaign108._artifact_paths(
                campaign_dir, candidate_id
            )["native_output"]
            command = (
                str(Path(sys.executable).resolve()), "-I", "-S", "-B",
                str(FIXTURE_HARNESS), "production",
            )
            production_request = campaign108._phase_request(
                "production", candidate_id, root / "dataset", native_path,
                context, runtime,
            )
            completed = campaign108._run_capped_subprocess(
                command, canonical_json_bytes(production_request)
            )
            self.assertEqual(completed.returncode, 0)
            self.assertEqual(completed.stderr, b"")
            production = campaign108._verify_phase_response(
                json.loads(completed.stdout), "production", candidate_id,
                context, runtime,
            )
            self.assertEqual(native_path.read_bytes(), expected_output)

            verification_request = campaign108._phase_request(
                "verification", candidate_id, root / "dataset", native_path,
                context, runtime, production,
            )
            verification_command = command[:-1] + ("verification",)
            completed = campaign108._run_capped_subprocess(
                verification_command, canonical_json_bytes(verification_request)
            )
            self.assertEqual(completed.returncode, 0)
            self.assertEqual(completed.stderr, b"")
            verification = campaign108._verify_phase_response(
                json.loads(completed.stdout), "verification", candidate_id,
                context, runtime,
            )
            for field in (
                "native_output_size_bytes", "native_output_bytes_sha256",
                "native_output_semantic_sha256",
            ):
                self.assertEqual(production[field], verification[field])
            self.assertEqual(native_path.read_bytes(), expected_output)

    def test_bounded_hash_and_streaming_artifact_preserve_exact_bytes(self):
        value = {
            "ascii": "x" * 200000,
            "escaped": "한글\n\"",
            "nested": [{"z": index, "a": [True, None, -0.0]} for index in range(50)],
        }
        self.assertEqual(
            campaign108._bounded_canonical_sha256(value),
            canonical_sha256(value),
        )
        expected = campaign108._json_bytes(value)
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "native.json"
            size, digest = campaign108._stream_native_output(
                path, value, "production"
            )
            self.assertEqual(path.read_bytes(), expected)
            self.assertEqual(size, len(expected))
            self.assertEqual(digest, hashlib.sha256(expected).hexdigest())
            self.assertEqual(
                campaign108._stream_native_output(path, value, "verification"),
                (len(expected), hashlib.sha256(expected).hexdigest()),
            )

    def test_streaming_hash_peak_does_not_scale_as_a_second_payload(self):
        value = {
            "rows": [
                {"event_id": index, "digest": "%064x" % index}
                for index in range(30000)
            ]
        }
        payload_size = len(canonical_json_bytes(value))
        gc.collect()
        tracemalloc.start()
        try:
            observed = campaign108._bounded_canonical_sha256(value)
            unused_current, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        self.assertEqual(observed, canonical_sha256(value))
        self.assertLess(peak, payload_size // 2)

    def test_generated_sequence_hash_is_exactly_canonical(self):
        values = [
            {"index": index, "text": "row-%d" % index}
            for index in range(20)
        ]
        self.assertEqual(
            campaign108._bounded_sequence_sha256(iter(values)),
            canonical_sha256(values),
        )

    def test_parent_streaming_identity_peak_is_independent_of_total_bytes(self):
        peaks = []
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            payload = b"x" * (2 * 1024 * 1024)
            paths = []
            for index in range(4):
                path = root / ("artifact-%d.bin" % index)
                path.write_bytes(payload)
                paths.append(path)
            del payload
            for count in (1, 2, 4):
                gc.collect()
                tracemalloc.start()
                try:
                    for path in paths[:count]:
                        campaign108._regular_file_identity(path, "scaled artifact")
                    unused_current, peak = tracemalloc.get_traced_memory()
                finally:
                    tracemalloc.stop()
                peaks.append(peak)
        self.assertLess(peaks[2], peaks[0] * 3 // 2 + 256 * 1024)

    def test_public_verifier_parent_peak_stays_flat_as_native_grows(self):
        helper = campaign_test_support.Campaign108Tests()
        original = campaign108._candidate(campaign108.RG3_ID)
        bundle, baseline = campaign_test_support._fixture()
        peaks = []

        for repetitions in (250, 500, 1000):
            def adapter(neutral, compact, count=repetitions):
                output = dict(original.adapter(neutral, compact))
                windows = [dict(window) for window in output["windows"]]
                events = [
                    dict(event)
                    for unused in range(count)
                    for event in windows[0]["events"]
                ]
                windows[0]["events"] = events
                windows[0]["events_sha256"] = canonical_sha256(events)
                output["windows"] = windows
                unsigned = dict(output)
                unsigned.pop("aggregate_sha256")
                output["aggregate_sha256"] = canonical_sha256(unsigned)
                return output

            spec = replace(original, adapter=adapter)
            with tempfile.TemporaryDirectory() as temporary, ExitStack() as stack:
                root = Path(temporary)
                config, cncp = helper._files(root, original.candidate_id)
                campaign_dir = root / "campaign"
                helper._run_patches(
                    stack, spec, bundle, baseline,
                    campaign_test_support._fake_projection,
                )
                receipt = campaign108.run_campaign108(
                    original.candidate_id, root / "dataset", config, cncp,
                    campaign_dir,
                )

                def compact_verification(
                    mode, candidate_id, dataset, config_path, cncp_path,
                    paths, context, native_identity, runtime, campaign_epoch,
                    attempt_sha256, projection,
                ):
                    self.assertEqual(mode, "verification")
                    request = campaign108._postprocess_request(
                        mode, candidate_id, dataset, config_path, cncp_path,
                        paths, context, native_identity, runtime,
                        campaign_epoch, attempt_sha256, projection,
                    )
                    identities = campaign108._projection_identities(projection)
                    return campaign108._postprocess_response(
                        mode, candidate_id, context, native_identity,
                        identities[0], identities[1], identities[2],
                        projection["candidate_config_bytes_sha256"], runtime,
                        campaign_epoch, attempt_sha256,
                        request["request_sha256"], None,
                        projection["aggregate_sha256"],
                    )

                gc.collect()
                tracemalloc.start()
                try:
                    with mock.patch.object(
                        campaign108, "_invoke_postprocess_phase",
                        side_effect=compact_verification,
                    ):
                        campaign108.verify_campaign108_receipt(
                            receipt, campaign_dir
                        )
                    unused_current, peak = tracemalloc.get_traced_memory()
                finally:
                    tracemalloc.stop()
                peaks.append(peak)
        self.assertLess(peaks[1], peaks[0] * 2)
        self.assertLess(peaks[2], peaks[0] * 2)

    def test_verifier_child_phase_peak_scales_roughly_linearly(self):
        peaks = []
        sizes = (100, 200, 400)
        for event_repetitions in sizes:
            with tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                (
                    candidate_id, config, cncp, paths, context,
                    native_identity, runtime,
                ) = self._postprocess_fixture(root, event_repetitions)
                projection_request = campaign108._postprocess_request(
                    "projection", candidate_id, root / "dataset", config,
                    cncp, paths, context, native_identity, runtime,
                    FIXTURE_EPOCH, FIXTURE_ATTEMPT_SHA256,
                )
                projection = campaign108._execute_projection_phase(
                    candidate_id, paths["native_output"],
                    paths["projection_receipt"], paths["screen_output"],
                    paths["executable_artifact"], config, context,
                    native_identity, runtime, FIXTURE_EPOCH,
                    FIXTURE_ATTEMPT_SHA256,
                    projection_request["request_sha256"],
                )
                verification_request = campaign108._postprocess_request(
                    "verification", candidate_id, root / "dataset", config,
                    cncp, paths, context, native_identity, runtime,
                    FIXTURE_EPOCH, FIXTURE_ATTEMPT_SHA256, projection,
                )
                gc.collect()
                tracemalloc.start()
                try:
                    campaign108._execute_postprocess_verification_phase(
                        candidate_id, paths["native_output"],
                        paths["projection_receipt"], paths["screen_output"],
                        paths["executable_artifact"], config, context,
                        native_identity, projection, runtime, FIXTURE_EPOCH,
                        FIXTURE_ATTEMPT_SHA256,
                        verification_request["request_sha256"],
                    )
                    unused_current, peak = tracemalloc.get_traced_memory()
                finally:
                    tracemalloc.stop()
                peaks.append(peak)
        self.assertLess(peaks[1], peaks[0] * 11 // 4)
        self.assertLess(peaks[2], peaks[0] * 5)
        self.assertLess(peaks[2], peaks[1] * 5 // 2)

    def test_verifier_child_releases_each_decoded_graph_before_next(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (
                candidate_id, config, cncp, paths, context,
                native_identity, runtime,
            ) = self._postprocess_fixture(root, 40)
            projection_request = campaign108._postprocess_request(
                "projection", candidate_id, root / "dataset", config, cncp,
                paths, context, native_identity, runtime, FIXTURE_EPOCH,
                FIXTURE_ATTEMPT_SHA256,
            )
            projection = campaign108._execute_projection_phase(
                candidate_id, paths["native_output"],
                paths["projection_receipt"], paths["screen_output"],
                paths["executable_artifact"], config, context,
                native_identity, runtime, FIXTURE_EPOCH,
                FIXTURE_ATTEMPT_SHA256,
                projection_request["request_sha256"],
            )
            verification_request = campaign108._postprocess_request(
                "verification", candidate_id, root / "dataset", config,
                cncp, paths, context, native_identity, runtime,
                FIXTURE_EPOCH, FIXTURE_ATTEMPT_SHA256, projection,
            )
            real_read_json = campaign108._read_json_bytes
            real_validate_native = campaign108._validate_native_output_context
            references = []

            def read_json(payload, where):
                gc.collect()
                self.assertTrue(all(reference() is None for reference in references))
                value = RichOutput(real_read_json(payload, where))
                references.append(weakref.ref(value))
                return value

            def validate_native(value, spec, execution_context):
                return RichOutput(
                    real_validate_native(value, spec, execution_context)
                )

            with mock.patch.object(
                campaign108, "_read_json_bytes", new=read_json
            ), mock.patch.object(
                campaign108, "_validate_native_output_context",
                new=validate_native,
            ):
                campaign108._execute_postprocess_verification_phase(
                    candidate_id, paths["native_output"],
                    paths["projection_receipt"], paths["screen_output"],
                    paths["executable_artifact"], config, context,
                    native_identity, projection, runtime, FIXTURE_EPOCH,
                    FIXTURE_ATTEMPT_SHA256,
                    verification_request["request_sha256"],
                )
            gc.collect()
            self.assertEqual(len(references), 3)
            self.assertTrue(all(reference() is None for reference in references))

    def test_public_verifier_child_fits_when_old_aggregate_fails_rlimit(self):
        helper = campaign_test_support.Campaign108Tests()
        original = campaign108._candidate(campaign108.RG3_ID)
        bundle, baseline = campaign_test_support._fixture()
        real_postprocess = campaign108._invoke_postprocess_phase
        real_projector = campaign108._project_native_output
        repetitions = 5000

        def adapter(neutral, compact):
            output = dict(original.adapter(neutral, compact))
            windows = [dict(window) for window in output["windows"]]
            events = [
                dict(event)
                for unused in range(repetitions)
                for event in windows[0]["events"]
            ]
            windows[0]["events"] = events
            windows[0]["events_sha256"] = canonical_sha256(events)
            output["windows"] = windows
            unsigned = dict(output)
            unsigned.pop("aggregate_sha256")
            output["aggregate_sha256"] = canonical_sha256(unsigned)
            return output

        spec = replace(original, adapter=adapter)
        with tempfile.TemporaryDirectory() as temporary, ExitStack() as stack:
            root = Path(temporary)
            config, cncp = helper._files(root, original.candidate_id)
            campaign_dir = root / "campaign"
            helper._run_patches(
                stack, spec, bundle, baseline, real_projector,
            )
            receipt = campaign108.run_campaign108(
                original.candidate_id, root / "dataset", config, cncp,
                campaign_dir,
            )
            paths = campaign108._artifact_paths(
                campaign_dir, original.candidate_id
            )
            rich_paths = (
                paths["native_output"], paths["screen_output"],
                paths["projection_receipt"],
            )
            slack = 40 * 1024 * 1024

            decode_script = (
                "import json,os,resource,sys;"
                "page=os.sysconf('SC_PAGE_SIZE');"
                "current=int(open('/proc/self/statm').read().split()[0])*page;"
                "slack=int(sys.argv[1]);"
                "resource.setrlimit(resource.RLIMIT_AS,"
                "(current+slack,current+slack));"
                "payloads=[open(path,'rb').read() for path in sys.argv[2:]];"
                "graphs=[json.loads(payload) for payload in payloads];"
                "assert len(graphs)==len(payloads)"
            )
            decode_command = (
                str(Path(sys.executable).resolve()), "-I", "-S", "-B", "-c",
                decode_script, str(slack),
            )
            for path in rich_paths:
                completed = subprocess.run(
                    decode_command + (str(path),), stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE, timeout=60, check=False,
                )
                self.assertEqual(completed.returncode, 0, completed.stderr)
            aggregate = subprocess.run(
                decode_command + tuple(str(path) for path in rich_paths),
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                timeout=60, check=False,
            )
            self.assertNotEqual(aggregate.returncode, 0)
            self.assertIn(b"MemoryError", aggregate.stderr)

            real_run_capped = campaign108._run_capped_subprocess

            def limited_run(command, request_bytes):
                self.assertEqual(command[-1], "verification")
                harness_command = (
                    str(Path(sys.executable).resolve()), "-I", "-S", "-B",
                    str(POSTPROCESS_RLIMIT_HARNESS), str(slack),
                    "verification",
                )
                return real_run_capped(harness_command, request_bytes)

            with mock.patch.object(
                campaign108, "_invoke_postprocess_phase", new=real_postprocess
            ), mock.patch.object(
                campaign108, "_run_capped_subprocess", new=limited_run
            ):
                self.assertEqual(
                    campaign108.verify_campaign108_receipt(
                        receipt, campaign_dir
                    ),
                    receipt["receipt_sha256"],
                )

    def test_actual_subprocess_stdout_and_stderr_caps_fail_closed(self):
        cases = (
            ("stdout", "sys.stdout.buffer.write(b'x'*4096)"),
            ("stderr", "sys.stderr.buffer.write(b'x'*4096)"),
        )
        for name, statement in cases:
            command = (
                str(Path(sys.executable).resolve()), "-I", "-S", "-B", "-c",
                "import sys;sys.stdin.buffer.read();" + statement,
            )
            with self.subTest(stream=name), mock.patch.multiple(
                campaign108,
                _PHASE_STDOUT_MAX_BYTES=1024,
                _PHASE_STDERR_MAX_BYTES=1024,
            ), self.assertRaisesRegex(
                campaign108.Campaign108Error, "exceeds byte cap"
            ):
                campaign108._run_capped_subprocess(command, b"request")

    def test_context_mutation_fails_before_candidate_execution(self):
        candidate_id = campaign108.RG3_ID
        original = campaign108._candidate(candidate_id)
        bundle, baseline = campaign_test_support._fixture()
        neutral = campaign108._neutral_view(bundle)
        compact = campaign108._neutral_baseline_view(baseline, neutral)
        context = dict(campaign108._execution_context(neutral, compact))
        context["ordered_window_ids"] = ["mutated-window"]
        context["window_count"] = 1
        unsigned = dict(context)
        unsigned.pop("aggregate_sha256")
        context["aggregate_sha256"] = canonical_sha256(unsigned)
        spec = replace(original, adapter=mock.Mock(side_effect=original.adapter))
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
            with self.assertRaisesRegex(
                campaign108.Campaign108Error, "execution context differs"
            ):
                campaign108._execute_candidate_phase(
                    "production", candidate_id, root / "dataset", native_path,
                    context,
                )
        spec.adapter.assert_not_called()

    def test_rg3_and_dspb_release_baseline_before_top_level_seal(self):
        bundle, baseline = campaign_test_support._fixture()
        for candidate_id, output_module in (
            (campaign108.RG3_ID, rg3_output),
            (campaign108.DSPB_ID, dspb_output),
        ):
            with self.subTest(candidate_id=candidate_id), tempfile.TemporaryDirectory() as temporary, ExitStack() as stack:
                root = Path(temporary)
                campaign_dir = root / "campaign"
                campaign_dir.mkdir()
                native_path = campaign108._artifact_paths(
                    campaign_dir, candidate_id
                )["native_output"]
                neutral = campaign108._neutral_view(bundle)
                compact = campaign108._neutral_baseline_view(baseline, neutral)
                context = campaign108._execution_context(neutral, compact)
                expected_bytes = campaign108._json_bytes(
                    campaign108._candidate(candidate_id).adapter(neutral, compact)
                )
                references = []
                real_compact = campaign108._compact_neutral_baseline_view
                real_hash = campaign108._bounded_canonical_sha256
                sealed = []

                def capture_compact(view):
                    candidate_baseline = real_compact(view)
                    references.append(weakref.ref(candidate_baseline))
                    return candidate_baseline

                def capture_hash(value):
                    if (
                        isinstance(value, dict)
                        and value.get("schema") == output_module.CANDIDATE_OUTPUT_SCHEMA
                    ):
                        gc.collect()
                        self.assertIsNone(references[-1]())
                        sealed.append(True)
                    return real_hash(value)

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
                    campaign108, "_compact_neutral_baseline_view",
                    new=capture_compact,
                ))
                stack.enter_context(mock.patch.object(
                    campaign108, "_bounded_canonical_sha256",
                    side_effect=capture_hash,
                ))
                campaign108._execute_candidate_phase(
                    "production", candidate_id, root / "dataset", native_path,
                    context,
                )
                self.assertTrue(sealed)
                self.assertEqual(native_path.read_bytes(), expected_bytes)

    def test_pll_raw_body_releases_baseline_before_envelope_seal(self):
        bundle, baseline = campaign_test_support._fixture()
        neutral = campaign108._neutral_view(bundle)
        control_baseline = campaign108._neutral_baseline_view(baseline, neutral)
        expected = pll_output.generate_locked_pll_output(
            neutral, control_baseline
        )
        bounded_baseline = campaign108._neutral_baseline_view(baseline, neutral)
        reference = weakref.ref(bounded_baseline)
        real_hash = campaign108._bounded_canonical_sha256
        sealed = []

        def capture_hash(value):
            if (
                isinstance(value, dict)
                and value.get("schema") == pll_output.CANDIDATE_OUTPUT_SCHEMA
            ):
                gc.collect()
                self.assertIsNone(reference())
                sealed.append(True)
            return real_hash(value)

        holder = [bounded_baseline]
        del bounded_baseline
        with mock.patch.object(
            campaign108, "_bounded_canonical_sha256", side_effect=capture_hash
        ):
            actual = campaign108._bounded_pll_output(neutral, holder)
        self.assertTrue(sealed)
        self.assertEqual(campaign108._json_bytes(actual), campaign108._json_bytes(expected))


if __name__ == "__main__":
    unittest.main()
