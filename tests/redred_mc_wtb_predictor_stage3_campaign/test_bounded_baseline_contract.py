"""Synthetic lifetime and byte-identity contracts for bounded Stage3 baselines."""

from __future__ import annotations

import ast
from contextlib import ExitStack
import gc
import inspect
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock
import weakref

from benchmarks.redred_mc_wtb_predictor_stage3 import (
    campaign108,
    candidate_authority,
    logical_cav_evaluator,
    screen108,
)
from tests.redred_mc_wtb_predictor_stage3_campaign.test_campaign108 import (
    _fake_projection,
)
from tests.redred_mc_wtb_predictor_stage3_screen.test_screen108 import (
    CONFIG,
    CONFIG_SHA,
    EXECUTABLE,
    EXECUTABLE_SHA,
    _cncp,
    _fixture,
)


def _json_bytes(value):
    return (
        json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n"
    ).encode("utf-8")


def _campaign_authority(spec):
    selected = {
        "candidate": spec.authority_name,
        "native_candidate_id": spec.candidate_id,
        "config_sha256": candidate_authority.candidate_config_sha256(
            spec.authority_name
        ),
        "manifest_sha256": "a" * 64,
    }
    body = {
        "schema": candidate_authority.CAMPAIGN_SCHEMA,
        "candidate_order": list(candidate_authority.CANDIDATE_NAMES),
        "candidates": [selected],
    }
    authority = dict(
        body,
        aggregate_sha256=campaign108.canonical_sha256(body),
    )
    return authority, selected, ()


def _fixture_screen(candidate_id):
    def run(dataset, output_path, executable_path, config_path, cncp):
        del dataset
        output = json.loads(output_path.read_text(encoding="utf-8"))
        body = {
            "schema": "fixture-screen-result/v1",
            "status": "FIXTURE_ONLY",
            "candidate_id": candidate_id,
            "cncp": {"declared_values": cncp},
            "provenance": {
                "candidate_output_sha256": output["aggregate_sha256"],
                "candidate_executable_sha256": campaign108._sha256_bytes(
                    executable_path.read_bytes()
                ),
                "candidate_config_sha256": campaign108._sha256_bytes(
                    config_path.read_bytes()
                ),
            },
        }
        return dict(body, result_sha256=campaign108.canonical_sha256(body))

    return run


class _SingletonLifetimeProbe:
    def __init__(self, testcase, registry):
        self.testcase = testcase
        self.expected_ids = [row.window_id for row in registry]
        self.calls = []
        self.partial_refs = []
        self.real_evaluate = logical_cav_evaluator.evaluate_current_cav_registry

    def __call__(self, registry, event_streams, pose_streams):
        gc.collect()
        if self.partial_refs:
            prior, prior_simulation = self.partial_refs[-1]
            self.testcase.assertIsNone(
                prior(), "previous rich singleton evaluation remained live"
            )
            self.testcase.assertIsNone(
                prior_simulation(), "previous rich cycle simulation remained live"
            )
        self.testcase.assertEqual(len(registry), 1)
        window_id = registry[0].window_id
        self.testcase.assertEqual(list(event_streams), [window_id])
        self.testcase.assertEqual(list(pose_streams), [window_id])
        self.calls.append(window_id)
        result = self.real_evaluate(registry, event_streams, pose_streams)
        self.partial_refs.append((
            weakref.ref(result), weakref.ref(result.windows[0].simulation)
        ))
        return result

    def assert_complete(self, repetitions=1):
        gc.collect()
        self.testcase.assertEqual(self.calls, self.expected_ids * repetitions)
        self.testcase.assertTrue(all(
            partial() is None and simulation() is None
            for partial, simulation in self.partial_refs
        ))


class BoundedBaselineContractTests(unittest.TestCase):
    def test_shared_builder_and_verifier_are_ordered_bounded_and_exact(self):
        bundle, full, output, frozen = _fixture()
        build = getattr(
            logical_cav_evaluator, "evaluate_current_cav_registry_bounded"
        )
        verify = getattr(
            logical_cav_evaluator,
            "verify_current_cav_evaluation_integrity_bounded",
        )

        build_probe = _SingletonLifetimeProbe(self, bundle.neutral_registry)
        with mock.patch.object(
            logical_cav_evaluator,
            "evaluate_current_cav_registry",
            side_effect=build_probe,
        ):
            bounded = build(
                bundle.neutral_registry,
                bundle.event_streams,
                bundle.pose_streams,
            )
        build_probe.assert_complete()

        verify_probe = _SingletonLifetimeProbe(self, bundle.neutral_registry)
        with mock.patch.object(
            logical_cav_evaluator,
            "evaluate_current_cav_registry",
            side_effect=verify_probe,
        ):
            self.assertEqual(verify(bounded), full.neutral_input_sha256)
        verify_probe.assert_complete()

        control_result = screen108._evaluate_verified(
            bundle, full, output, EXECUTABLE_SHA, CONFIG_SHA, _cncp(), frozen,
            Path(__file__).resolve().parents[2],
        )
        bounded_result = screen108._evaluate_verified(
            bundle, bounded, output, EXECUTABLE_SHA, CONFIG_SHA, _cncp(), frozen,
            Path(__file__).resolve().parents[2],
        )
        self.assertEqual(_json_bytes(bounded_result), _json_bytes(control_result))

    def test_campaign_path_uses_shared_singleton_builder_and_preserves_receipt(self):
        bundle, full, unused_output, unused_frozen = _fixture()
        del unused_output, unused_frozen
        candidate_id = campaign108.RG3_ID
        spec = campaign108._candidate(candidate_id)
        neutral = campaign108._neutral_view(bundle)
        control_baseline = campaign108._neutral_baseline_view(full, neutral)
        control_context = campaign108.NeutralExecutionContext(
            control_baseline.neutral_input_sha256
        )
        expected_native = campaign108._json_bytes(
            spec.adapter(neutral, control_context)
        )
        shared_builder = getattr(
            logical_cav_evaluator, "evaluate_current_cav_registry_bounded"
        )
        probe = _SingletonLifetimeProbe(self, bundle.neutral_registry)

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config = root / "config.json"
            cncp = root / "cncp.json"
            config.write_bytes(campaign108.frozen_candidate_config_bytes(candidate_id))
            cncp.write_bytes(_json_bytes(_cncp()))
            campaign_dir = root / "campaign"
            with ExitStack() as stack:
                stack.enter_context(mock.patch.object(
                    campaign108, "_CANDIDATES", {candidate_id: spec}
                ))
                stack.enter_context(mock.patch.object(
                    campaign108,
                    "_campaign_authority",
                    return_value=_campaign_authority(spec),
                ))
                stack.enter_context(mock.patch.object(
                    campaign108, "_check_authority_unchanged", return_value=None
                ))
                stack.enter_context(mock.patch.object(
                    campaign108,
                    "build_locked_stage3_new108_adapter",
                    return_value=bundle,
                ))
                stack.enter_context(mock.patch.object(
                    campaign108,
                    "verify_stage3_new108_adapter",
                    return_value=bundle.provenance_seal["aggregate_sha256"],
                ))
                bounded_call = stack.enter_context(mock.patch.object(
                    campaign108,
                    "evaluate_current_cav_registry_bounded",
                    wraps=shared_builder,
                ))
                stack.enter_context(mock.patch.object(
                    logical_cav_evaluator,
                    "evaluate_current_cav_registry",
                    side_effect=probe,
                ))
                stack.enter_context(mock.patch.object(
                    campaign108,
                    "_project_native_output",
                    side_effect=_fake_projection,
                ))
                stack.enter_context(mock.patch.object(
                    screen108,
                    "run_locked_screen108",
                    side_effect=_fixture_screen(candidate_id),
                ))
                stack.enter_context(mock.patch.object(
                    screen108,
                    "verify_screen108_result_envelope",
                    side_effect=lambda value: value["result_sha256"],
                ))
                receipt = campaign108.run_campaign108(
                    candidate_id, root / "dataset", config, cncp, campaign_dir
                )
                self.assertRegex(
                    campaign108.verify_campaign108_receipt(receipt, campaign_dir),
                    r"^[0-9a-f]{64}$",
                )

            bounded_call.assert_called_once()
            probe.assert_complete()
            paths = campaign108._artifact_paths(campaign_dir, candidate_id)
            self.assertEqual(paths["native_output"].read_bytes(), expected_native)
            expected_projection = _fake_projection(json.loads(expected_native))
            self.assertEqual(
                paths["projection_receipt"].read_bytes(),
                campaign108._json_bytes(expected_projection.projection_receipt),
            )
            self.assertEqual(
                paths["screen_output"].read_bytes(),
                campaign108._json_bytes(expected_projection.screen_output),
            )
            self.assertEqual(
                paths["executable_artifact"].read_bytes(),
                expected_projection.executable_artifact_bytes,
            )
            replay = json.loads(paths["replay"].read_text(encoding="utf-8"))
            self.assertEqual(
                replay["production_native_bytes_sha256"],
                replay["replay_native_bytes_sha256"],
            )
            self.assertEqual(
                paths["campaign_receipt"].read_bytes(),
                campaign108._json_bytes(receipt),
            )

    def test_candidate_context_lifetimes_release_before_adapter_and_screen(self):
        real_neutral_view = campaign108._neutral_view
        real_compact = campaign108._compact_neutral_baseline_view

        for candidate_id in campaign108.FROZEN_CANDIDATE_IDS:
            with self.subTest(candidate_id=candidate_id), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                original = campaign108._candidate(candidate_id)
                bundle_refs = []
                neutral_refs = []
                baseline_refs = []
                simulation_refs = []
                context_refs = []

                def build_transient(unused_dataset):
                    del unused_dataset
                    bundle, full, output, frozen = _fixture()
                    del full, output, frozen
                    bundle_refs.append(weakref.ref(bundle))
                    return bundle

                def verify_transient(bundle, unused_dataset):
                    del unused_dataset
                    return bundle.provenance_seal["aggregate_sha256"]

                def neutral_view(bundle):
                    neutral = real_neutral_view(bundle)
                    neutral_refs.append(weakref.ref(neutral))
                    return neutral

                def compact(neutral):
                    baseline = real_compact(neutral)
                    baseline_refs.append(weakref.ref(baseline))
                    simulation_refs.append(weakref.ref(
                        baseline.windows[0].simulation
                    ))
                    return baseline

                def adapter(neutral, context):
                    gc.collect()
                    if original.rich_baseline_required:
                        self.assertIs(baseline_refs[-1](), context)
                        self.assertIs(
                            type(context), campaign108.NeutralBaselineView
                        )
                    else:
                        self.assertIsNone(baseline_refs[-1]())
                        self.assertIsNone(simulation_refs[-1]())
                        self.assertIs(
                            type(context), campaign108.NeutralExecutionContext
                        )
                    context_refs.append(weakref.ref(context))
                    return original.adapter(neutral, context)

                spec = campaign108.FrozenCandidate(
                    original.authority_name,
                    original.artifact_stem,
                    original.candidate_id,
                    original.native_schema,
                    adapter,
                    original.rich_baseline_required,
                    original.config_bytes,
                    original.executable_sha256,
                )
                fixture_screen = _fixture_screen(candidate_id)

                def screen(*args):
                    gc.collect()
                    parent_locals = inspect.currentframe().f_back.f_locals
                    for name in (
                        "attempt_bytes", "authority_bytes", "native_bytes",
                        "replay_bytes", "replay_bytes_artifact",
                        "projection_bytes", "screen_output_bytes",
                        "evidence_bytes",
                    ):
                        self.assertNotIn(name, parent_locals)
                    self.assertIsNone(bundle_refs[-1]())
                    self.assertTrue(all(ref() is None for ref in neutral_refs))
                    self.assertIsNone(baseline_refs[-1]())
                    self.assertIsNone(simulation_refs[-1]())
                    self.assertTrue(all(ref() is None for ref in context_refs))
                    return fixture_screen(*args)

                config = root / "config.json"
                cncp = root / "cncp.json"
                config.write_bytes(
                    campaign108.frozen_candidate_config_bytes(candidate_id)
                )
                cncp.write_bytes(_json_bytes(_cncp()))
                with mock.patch.object(
                    campaign108, "_CANDIDATES", {candidate_id: spec}
                ), mock.patch.object(
                    campaign108, "_campaign_authority",
                    new=lambda unused_spec: _campaign_authority(unused_spec),
                ), mock.patch.object(
                    campaign108, "_check_authority_unchanged",
                    new=lambda *unused: None,
                ), mock.patch.object(
                    campaign108, "build_locked_stage3_new108_adapter",
                    new=build_transient,
                ), mock.patch.object(
                    campaign108, "verify_stage3_new108_adapter",
                    new=verify_transient,
                ), mock.patch.object(
                    campaign108, "_neutral_view", new=neutral_view,
                ), mock.patch.object(
                    campaign108, "_compact_neutral_baseline_view", new=compact,
                ), mock.patch.object(
                    campaign108, "_project_native_output", new=_fake_projection,
                ), mock.patch.object(
                    screen108, "run_locked_screen108", new=screen,
                ), mock.patch.object(
                    screen108, "verify_screen108_result_envelope",
                    new=lambda value: value["result_sha256"],
                ):
                    campaign108.run_campaign108(
                        candidate_id,
                        root / "dataset",
                        config,
                        cncp,
                        root / "campaign",
                    )

                self.assertEqual(len(context_refs), 2)

    def test_digest_only_context_mutation_and_pll_hold_contract(self):
        bundle, full, unused_output, unused_frozen = _fixture()
        del unused_output, unused_frozen
        neutral = campaign108._neutral_view(bundle)
        baseline = campaign108._neutral_baseline_view(full, neutral)
        context = campaign108.NeutralExecutionContext(
            baseline.neutral_input_sha256
        )

        for candidate_id in (campaign108.RG3_ID, campaign108.DSPB_ID):
            with self.subTest(candidate_id=candidate_id):
                spec = campaign108._candidate(candidate_id)
                output = spec.adapter(neutral, context)
                mutated = campaign108.NeutralExecutionContext("f" * 64)
                with self.assertRaisesRegex(
                    campaign108.Campaign108Error, "frozen binding"
                ):
                    campaign108._validate_native_output(
                        output, spec, neutral, mutated
                    )
                with self.assertRaisesRegex(
                    campaign108.Campaign108Error, "execution context"
                ):
                    spec.adapter(neutral, baseline)

        pll = campaign108._candidate(campaign108.SO3_PLL_ID)
        self.assertTrue(pll.rich_baseline_required)

    def test_campaign_source_parses_with_python38_grammar(self):
        source = Path(campaign108.__file__).read_text(encoding="utf-8")
        ast.parse(source, filename=str(campaign108.__file__), feature_version=8)

    def test_screen_path_uses_shared_singleton_builder_and_verifier_exactly(self):
        bundle, full, output, frozen = _fixture()
        control_result = screen108._evaluate_verified(
            bundle, full, output, EXECUTABLE_SHA, CONFIG_SHA, _cncp(), frozen,
            Path(__file__).resolve().parents[2],
        )
        shared_builder = getattr(
            logical_cav_evaluator, "evaluate_current_cav_registry_bounded"
        )
        shared_verifier = getattr(
            logical_cav_evaluator,
            "verify_current_cav_evaluation_integrity_bounded",
        )
        probe = _SingletonLifetimeProbe(self, bundle.neutral_registry)

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            output_path = root / "candidate.json"
            executable_path = root / "candidate.bin"
            config_path = root / "config.json"
            output_path.write_bytes(_json_bytes(output))
            executable_path.write_bytes(EXECUTABLE)
            config_path.write_bytes(CONFIG)
            with mock.patch.object(
                screen108, "_verify_freeze", return_value=frozen
            ), mock.patch.object(
                screen108,
                "build_locked_stage3_new108_adapter",
                return_value=bundle,
            ), mock.patch.object(
                screen108,
                "verify_stage3_new108_adapter",
                return_value=bundle.provenance_seal["aggregate_sha256"],
            ), mock.patch.object(
                screen108,
                "evaluate_current_cav_registry_bounded",
                wraps=shared_builder,
            ) as build, mock.patch.object(
                screen108,
                "verify_current_cav_evaluation_integrity_bounded",
                wraps=shared_verifier,
            ) as verify, mock.patch.object(
                logical_cav_evaluator,
                "evaluate_current_cav_registry",
                side_effect=probe,
            ), mock.patch.multiple(
                screen108,
                EXPECTED_LABEL_SIDECAR_SHA256=bundle.provenance_seal[
                    "selector_labels_sidecar_sha256"
                ],
                EXPECTED_SELECTOR_REGISTRY_SHA256=bundle.provenance_seal[
                    "selector_registry_sha256"
                ],
                EXPECTED_EVALUATOR_SHA256=screen108._file_sha256(
                    Path(logical_cav_evaluator.__file__), "fixture evaluator"
                ),
            ):
                result = screen108.run_locked_screen108(
                    root, output_path, executable_path, config_path, _cncp()
                )

        build.assert_called_once()
        verify.assert_called_once()
        probe.assert_complete(repetitions=2)
        self.assertEqual(_json_bytes(result), _json_bytes(control_result))


if __name__ == "__main__":
    unittest.main()
