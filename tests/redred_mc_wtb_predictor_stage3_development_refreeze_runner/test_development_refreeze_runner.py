from __future__ import annotations

from copy import deepcopy
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import unittest

import jsonschema

from benchmarks.redred_mc_wtb_stage4_contract import canonical_sha256
from benchmarks.redred_mc_wtb_predictor_stage3 import development_refreeze as dr
from benchmarks.redred_mc_wtb_predictor_stage3 import development_refreeze_runner as runner
from benchmarks.redred_mc_wtb_predictor_stage3.execution_authority import (
    build_stage3_execution_input,
    build_stage3_label_authority,
)
from tests.redred_mc_wtb_predictor_stage3_development_refreeze.test_development_refreeze import (
    ReceiptFixture,
)
from tests.redred_mc_wtb_predictor_stage3_execution_authority.test_execution_authority import (
    LogicalIngressProfile,
    labels,
    logical_cycle_runner,
    neutral_fixture,
    selector_authority,
    source_authority,
)


ROOT = Path(__file__).resolve().parents[2]


def _reseal(value, field):
    unsigned = dict(value)
    unsigned.pop(field, None)
    value[field] = canonical_sha256(unsigned)


def _bound_fixture(anchor, execution, label_authority):
    fixture = ReceiptFixture(anchor)
    bindings = fixture.proposal["bindings"]
    bindings["ordered_query_ids_sha256"] = execution[
        "ordered_query_event_ids_sha256"
    ]
    bindings["source_split_plan_sha256"] = label_authority[
        "selector_authority"
    ]["stage12_source_split_plan_sha256"]
    bindings["selector_labels_sidecar_sha256"] = label_authority[
        "selector_labels_sidecar_sha256"
    ]
    _reseal(fixture.proposal, "proposal_sha256")
    fixture.direction["proposal_sha256"] = fixture.proposal["proposal_sha256"]
    _reseal(fixture.direction, "direction_sha256")
    fixture.authority["proposal_sha256"] = fixture.proposal["proposal_sha256"]
    fixture.authority["direction_sha256"] = fixture.direction["direction_sha256"]
    fixture.authority["bindings"] = deepcopy(bindings)
    _reseal(fixture.authority, "authority_sha256")
    return fixture


def _native_output(execution, candidate_id):
    query_ids = [
        event["event_id"]
        for window in execution["windows"]
        for event in window["events"]
        if event["is_query"]
    ]
    body = {
        "schema": runner.COMPACT_OUTPUT_SCHEMA,
        "candidate_id": candidate_id,
        "candidate_output_schema": "test.native_query_result/v1",
        "execution_input_aggregate_sha256": execution["aggregate_sha256"],
        "ordered_query_ids_sha256": canonical_sha256(query_ids),
        "warmup_transcript_sha256": "8" * 64,
        "warmup_snapshot_sha256": "9" * 64,
        "query_outputs": [
            {
                "event_id": event_id,
                "query_result": {"world_ray": [1.0, 0.0, 0.0]},
                "query_result_sha256": canonical_sha256({
                    "world_ray": [1.0, 0.0, 0.0]
                }),
            }
            for event_id in query_ids
        ],
    }
    return dict(body, aggregate_sha256=canonical_sha256(body))


def _measurement_commitment(candidate_id, output, label_authority, proof):
    body = {
        "schema": runner.MEASUREMENT_COMMITMENT_SCHEMA,
        "status": "DEVELOPMENT_MEASUREMENT_COMMITTED",
        "candidate_id": candidate_id,
        "candidate_output_aggregate_sha256": output["aggregate_sha256"],
        "label_authority_aggregate_sha256": label_authority[
            "aggregate_sha256"
        ],
        "output_verification_sha256": proof["proof_sha256"],
        "measurement_artifact_sha256": "d" * 64,
        "measurement_artifact_size_bytes": 123,
        "metrics_embedded": False,
        "scores_embedded": False,
    }
    return dict(body, commitment_sha256=canonical_sha256(body))


class DevelopmentRefreezeRunnerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        registry, events, poses = neutral_fixture()
        cls.execution = build_stage3_execution_input(
            registry,
            events,
            poses,
            source_events_authority=source_authority(),
            cycle_profile=LogicalIngressProfile(),
            cycle_runner=logical_cycle_runner,
            repo_root=ROOT,
        )
        cls.labels = build_stage3_label_authority(
            cls.execution,
            labels(),
            selector_authority=selector_authority(),
            repo_root=ROOT,
        )

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.anchor = Path(self.temporary.name).resolve()
        self.fixture = _bound_fixture(
            self.anchor, self.execution, self.labels
        )
        self.output = self.anchor / "development-run-rg3"
        self.order = []
        self.verifier_source_path = Path(__file__).resolve()
        self.verifier_sha256 = hashlib.sha256(
            self.verifier_source_path.read_bytes()
        ).hexdigest()
        execution_authority_body = {
            "schema": runner.EXECUTION_AUTHORITY_SCHEMA,
            "status": "DEVELOPMENT_REFREEZE_EXECUTION_AUTHORIZED",
            "authority_domain": "CONSUMED_NEW108_DEVELOPMENT",
            "refreeze_id": self.fixture.authority["refreeze_id"],
            "candidate_id": dr.CANDIDATE_IDS[0],
            "development_refreeze_authority_sha256": self.fixture.authority[
                "authority_sha256"
            ],
            "execution_input_aggregate_sha256": self.execution[
                "aggregate_sha256"
            ],
            "ordered_query_ids_sha256": self.execution[
                "ordered_query_event_ids_sha256"
            ],
            "artifact_anchor_sha256": canonical_sha256(str(self.anchor)),
            "warmup_transcript_sha256": "8" * 64,
            "warmup_snapshot_sha256": "9" * 64,
            "output_verifier_sha256": self.verifier_sha256,
            "labels_visible_to_candidate": False,
            "evaluator_visible_to_candidate": False,
            "compact_query_output_required": True,
            "full_warmup_event_rows_allowed": False,
        }
        self.execution_authority = dict(
            execution_authority_body,
            authority_sha256=canonical_sha256(execution_authority_body),
        )

    def tearDown(self):
        self.temporary.cleanup()

    def callbacks(
        self, *, candidate=None, verifier=None, evaluator=None,
        labels_callback=None
    ):
        candidate_id = dr.CANDIDATE_IDS[0]

        def build():
            self.order.append("build")
            return deepcopy(self.execution)

        def execute(execution):
            self.order.append("candidate")
            self.assertNotIn("labels", self.order)
            self.assertNotIn("evaluator", self.order)
            if candidate is not None:
                return candidate(execution)
            return _native_output(execution, candidate_id)

        def load_labels():
            self.order.append("labels")
            self.assertTrue(
                (self.output / "rg3.candidate-output.json").is_file()
            )
            self.assertTrue(
                (self.output / "rg3.output-verification.json").is_file()
            )
            if labels_callback is not None:
                return labels_callback()
            return deepcopy(self.labels)

        def verify_output(execution, output):
            self.order.append("verifier")
            self.assertNotIn("labels", self.order)
            self.assertNotIn("evaluator", self.order)
            self.assertFalse(
                (self.output / "rg3.candidate-output.json").exists()
            )
            if verifier is not None:
                return verifier(execution, output)
            query_ids = [row["event_id"] for row in output["query_outputs"]]
            body = {
                "schema": runner.OUTPUT_VERIFICATION_SCHEMA,
                "status": "LABEL_FREE_COMPACT_QUERY_OUTPUT_VERIFIED",
                "candidate_id": output["candidate_id"],
                "compact_output_schema": output["schema"],
                "compact_output_aggregate_sha256": output["aggregate_sha256"],
                "execution_input_aggregate_sha256": execution[
                    "aggregate_sha256"
                ],
                "ordered_query_ids": query_ids,
                "ordered_query_ids_sha256": canonical_sha256(query_ids),
                "query_output_count": len(query_ids),
                "warmup_transcript_sha256": output[
                    "warmup_transcript_sha256"
                ],
                "warmup_snapshot_sha256": output["warmup_snapshot_sha256"],
                "output_verifier_sha256": self.execution_authority[
                    "output_verifier_sha256"
                ],
                "labels_absent": True,
                "evaluator_dependencies_absent": True,
                "full_warmup_event_rows_absent": True,
            }
            return dict(body, proof_sha256=canonical_sha256(body))

        def evaluate(execution, output, label_authority, output_proof):
            self.order.append("evaluator")
            sealed = self.output / "rg3.candidate-output.json"
            self.assertTrue(sealed.is_file())
            self.assertTrue(
                (self.output / "rg3.output-verification.json").is_file()
            )
            self.assertEqual(
                json.loads(sealed.read_text(encoding="ascii")), output
            )
            if evaluator is not None:
                return evaluator(execution, output, label_authority, output_proof)
            return _measurement_commitment(
                candidate_id, output, label_authority, output_proof
            )

        bindings = self.fixture.authority["bindings"]
        return runner.DevelopmentRefreezeCallbacks(
            neutral_input_builder_sha256=bindings[
                "neutral_input_builder_sha256"
            ],
            stage3_adapter_sha256=bindings["stage3_adapter_sha256"],
            output_verifier_sha256=self.execution_authority[
                "output_verifier_sha256"
            ],
            output_verifier_source_path=self.verifier_source_path,
            evaluator_sha256=bindings["evaluator_sha256"],
            build_execution_input=build,
            execute_candidate=execute,
            verify_label_free_output=verify_output,
            load_label_authority=load_labels,
            evaluate=evaluate,
        )

    def invoke(self, **extra):
        return runner.run_development_refreeze(
            candidate_id=dr.CANDIDATE_IDS[0],
            artifact_stem="rg3",
            artifact_anchor=self.anchor,
            output_directory=self.output,
            legacy_hold_receipt=self.fixture.legacy,
            proposal=self.fixture.proposal,
            direction=self.fixture.direction,
            authority=self.fixture.authority,
            execution_authority=self.execution_authority,
            callbacks=extra.pop("callbacks", self.callbacks()),
            repo_root=ROOT,
            **extra
        )

    def test_happy_path_is_exclusive_bound_and_label_ordered(self):
        result = self.invoke()
        self.assertEqual(
            self.order,
            ["build", "candidate", "verifier", "labels", "evaluator"],
        )
        self.assertEqual(result["status"], "DEVELOPMENT_MEASUREMENT_RECORDED")
        self.assertNotIn("measurement", result)
        self.assertEqual(result["policy"]["cohort_role"], "DEVELOPMENT_CONSUMED")
        self.assertEqual(result["policy"]["legacy_outcomes_unseen"], "UNKNOWN")
        for field in (
            "development_comparison_allowed",
            "unbiased_claim_allowed",
            "generalization_claim_allowed",
            "promotion_allowed",
            "rtl_ppa_allowed",
            "epoch2_authorized",
            "holdout_reconstituted",
            "retry_performed",
            "tuning_performed",
            "labels_accessed_before_candidate_output_seal",
            "evaluator_started_before_candidate_output_seal",
        ):
            self.assertFalse(result["policy"][field])
        self.assertEqual(
            result["bindings"]["development_refreeze_authority_sha256"],
            self.fixture.authority["authority_sha256"],
        )
        self.assertEqual(
            result["bindings"]["execution_input_aggregate_sha256"],
            self.execution["aggregate_sha256"],
        )
        self.assertEqual(
            runner.verify_development_refreeze_result(
                result,
                self.output,
                self.anchor,
                expected_authority_sha256=self.fixture.authority[
                    "authority_sha256"
                ],
            ),
            result["receipt_sha256"],
        )

    def test_epoch_and_predecessor_arguments_are_rejected_before_callbacks(self):
        for arguments in (
            {"campaign_epoch": None},
            {"epoch": 2},
            {"predecessor_failure_receipts": ()},
            {"predecessor_failures": []},
        ):
            with self.subTest(arguments=arguments):
                with self.assertRaises(runner.DevelopmentRefreezeRunnerError):
                    self.invoke(**arguments)
                self.assertEqual(self.order, [])

    def test_callback_hashes_must_match_pre_execution_authority(self):
        callbacks = self.callbacks()
        callbacks = runner.DevelopmentRefreezeCallbacks(
            neutral_input_builder_sha256="0" * 64,
            stage3_adapter_sha256=callbacks.stage3_adapter_sha256,
            output_verifier_sha256=callbacks.output_verifier_sha256,
            output_verifier_source_path=callbacks.output_verifier_source_path,
            evaluator_sha256=callbacks.evaluator_sha256,
            build_execution_input=callbacks.build_execution_input,
            execute_candidate=callbacks.execute_candidate,
            verify_label_free_output=callbacks.verify_label_free_output,
            load_label_authority=callbacks.load_label_authority,
            evaluate=callbacks.evaluate,
        )
        with self.assertRaises(runner.DevelopmentRefreezeRunnerError):
            self.invoke(callbacks=callbacks)
        self.assertEqual(self.order, [])
        self.assertFalse(self.output.exists())

    def test_all_three_exact_frozen_native_ids_are_supported(self):
        for index, candidate_id in enumerate(dr.CANDIDATE_IDS):
            with self.subTest(candidate_id=candidate_id):
                output = self.anchor / ("native-id-%d" % index)
                stem = dr.CANDIDATE_ORDER[index].lower()
                bindings = self.fixture.authority["bindings"]
                selected_execution_authority = deepcopy(self.execution_authority)
                selected_execution_authority["candidate_id"] = candidate_id
                _reseal(selected_execution_authority, "authority_sha256")

                def execute(execution, selected=candidate_id):
                    return _native_output(execution, selected)

                callbacks = runner.DevelopmentRefreezeCallbacks(
                    neutral_input_builder_sha256=bindings[
                        "neutral_input_builder_sha256"
                    ],
                    stage3_adapter_sha256=bindings["stage3_adapter_sha256"],
                    output_verifier_sha256=self.verifier_sha256,
                    output_verifier_source_path=self.verifier_source_path,
                    evaluator_sha256=bindings["evaluator_sha256"],
                    build_execution_input=lambda: deepcopy(self.execution),
                    execute_candidate=execute,
                    verify_label_free_output=lambda execution, output: {
                        "schema": runner.OUTPUT_VERIFICATION_SCHEMA,
                        "status": "LABEL_FREE_COMPACT_QUERY_OUTPUT_VERIFIED",
                        "candidate_id": candidate_id,
                        "compact_output_schema": output["schema"],
                        "compact_output_aggregate_sha256": output[
                            "aggregate_sha256"
                        ],
                        "execution_input_aggregate_sha256": execution[
                            "aggregate_sha256"
                        ],
                        "ordered_query_ids": [
                            row["event_id"] for row in output["query_outputs"]
                        ],
                        "ordered_query_ids_sha256": output[
                            "ordered_query_ids_sha256"
                        ],
                        "query_output_count": len(output["query_outputs"]),
                        "warmup_transcript_sha256": "8" * 64,
                        "warmup_snapshot_sha256": "9" * 64,
                        "output_verifier_sha256": self.verifier_sha256,
                        "labels_absent": True,
                        "evaluator_dependencies_absent": True,
                        "full_warmup_event_rows_absent": True,
                        "proof_sha256": canonical_sha256({
                            "schema": runner.OUTPUT_VERIFICATION_SCHEMA,
                            "status": "LABEL_FREE_COMPACT_QUERY_OUTPUT_VERIFIED",
                            "candidate_id": candidate_id,
                            "compact_output_schema": output["schema"],
                            "compact_output_aggregate_sha256": output[
                                "aggregate_sha256"
                            ],
                            "execution_input_aggregate_sha256": execution[
                                "aggregate_sha256"
                            ],
                            "ordered_query_ids": [
                                row["event_id"]
                                for row in output["query_outputs"]
                            ],
                            "ordered_query_ids_sha256": output[
                                "ordered_query_ids_sha256"
                            ],
                            "query_output_count": len(output["query_outputs"]),
                            "warmup_transcript_sha256": "8" * 64,
                            "warmup_snapshot_sha256": "9" * 64,
                            "output_verifier_sha256": self.verifier_sha256,
                            "labels_absent": True,
                            "evaluator_dependencies_absent": True,
                            "full_warmup_event_rows_absent": True,
                        }),
                    },
                    load_label_authority=lambda: deepcopy(self.labels),
                    evaluate=lambda execution, candidate_output, label_authority, proof: (
                        _measurement_commitment(
                            candidate_id,
                            candidate_output,
                            label_authority,
                            proof,
                        )
                    ),
                )
                result = runner.run_development_refreeze(
                    candidate_id=candidate_id,
                    artifact_stem=stem,
                    artifact_anchor=self.anchor,
                    output_directory=output,
                    legacy_hold_receipt=self.fixture.legacy,
                    proposal=self.fixture.proposal,
                    direction=self.fixture.direction,
                    authority=self.fixture.authority,
                    execution_authority=selected_execution_authority,
                    callbacks=callbacks,
                    repo_root=ROOT,
                )
                self.assertEqual(result["candidate_id"], candidate_id)

    def test_invalid_output_never_invokes_labels_or_evaluator(self):
        def invalid(execution):
            value = _native_output(execution, dr.CANDIDATE_IDS[0])
            value["candidate_id"] = dr.CANDIDATE_IDS[1]
            _reseal(value, "aggregate_sha256")
            return value

        with self.assertRaises(runner.DevelopmentRefreezeRunnerError):
            self.invoke(callbacks=self.callbacks(candidate=invalid))
        self.assertEqual(self.order, ["build", "candidate"])
        self.assertTrue((self.output / "rg3.attempt.json").is_file())
        self.assertFalse(
            (self.output / "rg3.candidate-output.json").exists()
        )

    def test_full_warmup_windows_are_structurally_rejected(self):
        def rich_output(execution):
            output = _native_output(execution, dr.CANDIDATE_IDS[0])
            output["windows"] = [{
                "window_id": "w0",
                "events": [{
                    "event_id": 100,
                    "timestamp_ns": 20_000_000,
                    "is_query": False,
                    "polarity": 0,
                }],
            }]
            _reseal(output, "aggregate_sha256")
            return output

        with self.assertRaises(runner.DevelopmentRefreezeRunnerError):
            self.invoke(callbacks=self.callbacks(candidate=rich_output))
        self.assertEqual(self.order, ["build", "candidate"])
        self.assertFalse(
            (self.output / "rg3.candidate-output.json").exists()
        )

    def test_disguised_nested_warmup_event_rows_are_rejected(self):
        def disguised(execution):
            output = _native_output(execution, dr.CANDIDATE_IDS[0])
            result = output["query_outputs"][0]["query_result"]
            result["archive"] = [{
                "event_id": 100,
                "timestamp_ns": 20_000_000,
                "is_query": False,
                "sensor_ray": [1.0, 0.0, 0.0],
            }]
            output["query_outputs"][0]["query_result_sha256"] = (
                canonical_sha256(result)
            )
            _reseal(output, "aggregate_sha256")
            return output

        with self.assertRaises(runner.DevelopmentRefreezeRunnerError):
            self.invoke(callbacks=self.callbacks(candidate=disguised))
        self.assertEqual(self.order, ["build", "candidate"])
        self.assertFalse(
            (self.output / "rg3.candidate-output.json").exists()
        )

    def test_query_or_warmup_proof_mismatch_stops_before_output_seal(self):
        for field, replacement in (
            ("ordered_query_ids", [999]),
            ("warmup_transcript_sha256", "0" * 64),
            ("warmup_snapshot_sha256", "1" * 64),
        ):
            with self.subTest(field=field):
                def invalid_proof(execution, output, changed=field, value=replacement):
                    query_ids = [
                        row["event_id"] for row in output["query_outputs"]
                    ]
                    body = {
                        "schema": runner.OUTPUT_VERIFICATION_SCHEMA,
                        "status": "LABEL_FREE_COMPACT_QUERY_OUTPUT_VERIFIED",
                        "candidate_id": output["candidate_id"],
                        "compact_output_schema": output["schema"],
                        "compact_output_aggregate_sha256": output[
                            "aggregate_sha256"
                        ],
                        "execution_input_aggregate_sha256": execution[
                            "aggregate_sha256"
                        ],
                        "ordered_query_ids": query_ids,
                        "ordered_query_ids_sha256": canonical_sha256(query_ids),
                        "query_output_count": len(query_ids),
                        "warmup_transcript_sha256": "8" * 64,
                        "warmup_snapshot_sha256": "9" * 64,
                        "output_verifier_sha256": self.verifier_sha256,
                        "labels_absent": True,
                        "evaluator_dependencies_absent": True,
                        "full_warmup_event_rows_absent": True,
                    }
                    body[changed] = value
                    if changed == "ordered_query_ids":
                        body["ordered_query_ids_sha256"] = canonical_sha256(value)
                        body["query_output_count"] = len(value)
                    return dict(body, proof_sha256=canonical_sha256(body))

                with self.assertRaises(runner.DevelopmentRefreezeRunnerError):
                    self.invoke(
                        callbacks=self.callbacks(verifier=invalid_proof)
                    )
                self.assertEqual(self.order, ["build", "candidate", "verifier"])
                self.assertFalse(
                    (self.output / "rg3.candidate-output.json").exists()
                )
                self.tearDown()
                self.setUp()

    def test_output_verifier_digest_is_pre_execution_bound(self):
        callbacks = self.callbacks()
        callbacks = runner.DevelopmentRefreezeCallbacks(
            neutral_input_builder_sha256=callbacks.neutral_input_builder_sha256,
            stage3_adapter_sha256=callbacks.stage3_adapter_sha256,
            output_verifier_sha256="b" * 64,
            output_verifier_source_path=callbacks.output_verifier_source_path,
            evaluator_sha256=callbacks.evaluator_sha256,
            build_execution_input=callbacks.build_execution_input,
            execute_candidate=callbacks.execute_candidate,
            verify_label_free_output=callbacks.verify_label_free_output,
            load_label_authority=callbacks.load_label_authority,
            evaluate=callbacks.evaluate,
        )
        with self.assertRaises(runner.DevelopmentRefreezeRunnerError):
            self.invoke(callbacks=callbacks)
        self.assertEqual(self.order, [])
        self.assertFalse(self.output.exists())

    def test_authority_consumption_blocks_new_directory_retry(self):
        first = self.invoke()
        marker = self.anchor / first["consumption"]["path"]
        marker_bytes = marker.read_bytes()
        self.output = self.anchor / "development-run-rg3-retry"
        self.order = []
        with self.assertRaises(runner.DevelopmentRefreezeRunnerError):
            self.invoke()
        self.assertEqual(self.order, [])
        self.assertFalse(self.output.exists())
        self.assertEqual(marker.read_bytes(), marker_bytes)

    def test_failed_candidate_consumes_authority_fail_closed(self):
        def crash(unused_execution):
            raise RuntimeError("synthetic candidate crash")

        with self.assertRaises(RuntimeError):
            self.invoke(callbacks=self.callbacks(candidate=crash))
        markers = list(
            self.anchor.glob("development-refreeze-consumed.*.json")
        )
        self.assertEqual(len(markers), 1)
        self.output = self.anchor / "development-run-after-crash"
        self.order = []
        with self.assertRaises(runner.DevelopmentRefreezeRunnerError):
            self.invoke()
        self.assertEqual(self.order, [])
        self.assertFalse(self.output.exists())

    def test_authority_cannot_be_replayed_from_cloned_legacy_anchor(self):
        clone = self.anchor / "cloned-anchor"
        clone.mkdir()
        for root in self.fixture.legacy["preserved_roots"]:
            shutil.copytree(
                self.anchor / root["path"], clone / root["path"]
            )
        self.output = clone / "development-run-rg3"
        self.order = []
        with self.assertRaises(runner.DevelopmentRefreezeRunnerError):
            runner.run_development_refreeze(
                candidate_id=dr.CANDIDATE_IDS[0],
                artifact_stem="rg3",
                artifact_anchor=clone,
                output_directory=self.output,
                legacy_hold_receipt=self.fixture.legacy,
                proposal=self.fixture.proposal,
                direction=self.fixture.direction,
                authority=self.fixture.authority,
                execution_authority=self.execution_authority,
                callbacks=self.callbacks(),
                repo_root=ROOT,
            )
        self.assertEqual(self.order, ["build"])
        self.assertFalse(self.output.exists())

    def test_existing_or_preserved_output_location_is_rejected(self):
        self.output.mkdir()
        with self.assertRaises(runner.DevelopmentRefreezeRunnerError):
            self.invoke()
        self.assertEqual(self.order, [])

        self.tearDown()
        self.setUp()
        preserved = self.anchor / self.fixture.legacy["preserved_roots"][0]["path"]
        self.output = preserved / "development-run"
        with self.assertRaises(runner.DevelopmentRefreezeRunnerError):
            self.invoke()
        self.assertEqual(self.order, [])

    def test_v4_mutation_is_detected_before_label_access(self):
        legacy_path = self.anchor / self.fixture.legacy["artifacts"][0]["path"]

        def mutate(execution):
            legacy_path.write_bytes(legacy_path.read_bytes() + b"\n")
            return _native_output(execution, dr.CANDIDATE_IDS[0])

        with self.assertRaises(runner.DevelopmentRefreezeRunnerError):
            self.invoke(callbacks=self.callbacks(candidate=mutate))
        self.assertEqual(self.order, ["build", "candidate", "verifier"])
        self.assertTrue(
            (self.output / "rg3.candidate-output.json").is_file()
        )

    def test_refreeze_label_binding_mismatch_stops_before_evaluator(self):
        bad_labels = deepcopy(self.labels)
        bad_labels["selector_authority"][
            "stage12_source_split_plan_sha256"
        ] = "f" * 64
        _reseal(bad_labels, "aggregate_sha256")
        with self.assertRaises(runner.DevelopmentRefreezeRunnerError):
            self.invoke(
                callbacks=self.callbacks(labels_callback=lambda: bad_labels)
            )
        self.assertEqual(
            self.order, ["build", "candidate", "verifier", "labels"]
        )

    def test_measurement_values_are_never_persisted_or_recorded(self):
        def unsafe(*unused):
            return {"values": [100, 100]}

        with self.assertRaises(runner.DevelopmentRefreezeRunnerError):
            self.invoke(callbacks=self.callbacks(evaluator=unsafe))
        self.assertEqual(
            self.order,
            ["build", "candidate", "verifier", "labels", "evaluator"],
        )
        self.assertFalse(
            (self.output / "development-measurement.json").exists()
        )
        self.assertFalse(
            (self.output / "rg3.measurement-commitment.json").exists()
        )
        persisted = list(self.output.glob("*.json")) + list(
            self.anchor.glob("development-refreeze-consumed.*.json")
        )

        def contains_values(value):
            if value == [100, 100]:
                return True
            if isinstance(value, dict):
                return any(contains_values(child) for child in value.values())
            if isinstance(value, list):
                return any(contains_values(child) for child in value)
            return False

        for path in persisted:
            self.assertFalse(
                contains_values(json.loads(path.read_text(encoding="ascii"))),
                path,
            )

    def test_result_and_artifact_mutation_are_rejected(self):
        result = self.invoke()
        mutated = deepcopy(result)
        mutated["policy"]["generalization_claim_allowed"] = True
        _reseal(mutated, "receipt_sha256")
        with self.assertRaises(runner.DevelopmentRefreezeRunnerError):
            runner.verify_development_refreeze_result(
                mutated, self.output, self.anchor
            )

        candidate_path = self.output / "rg3.candidate-output.json"
        candidate_path.write_bytes(candidate_path.read_bytes() + b"\n")
        with self.assertRaises(runner.DevelopmentRefreezeRunnerError):
            runner.verify_development_refreeze_result(
                result, self.output, self.anchor
            )

    def test_consumption_marker_mutation_is_rejected(self):
        result = self.invoke()
        marker = self.anchor / result["consumption"]["path"]
        marker.write_bytes(marker.read_bytes() + b"\n")
        with self.assertRaises(runner.DevelopmentRefreezeRunnerError):
            runner.verify_development_refreeze_result(
                result, self.output, self.anchor
            )

    def test_new_schemas_are_closed_and_accept_outputs(self):
        result = self.invoke()
        directory = Path(runner.__file__).parent
        attempt = json.loads(
            (self.output / "rg3.attempt.json").read_text(encoding="ascii")
        )
        execution_authority = json.loads(
            (self.output / "rg3.execution-authority.json").read_text(
                encoding="ascii"
            )
        )
        output_verification = json.loads(
            (self.output / "rg3.output-verification.json").read_text(
                encoding="ascii"
            )
        )
        compact_output = json.loads(
            (self.output / "rg3.candidate-output.json").read_text(
                encoding="ascii"
            )
        )
        measurement_commitment = json.loads(
            (self.output / "rg3.measurement-commitment.json").read_text(
                encoding="ascii"
            )
        )
        consumption = json.loads(
            (self.anchor / result["consumption"]["path"]).read_text(
                encoding="ascii"
            )
        )
        for name, instance in (
            ("development_refreeze_attempt.schema.json", attempt),
            (
                "development_refreeze_execution_authority.schema.json",
                execution_authority,
            ),
            (
                "compact_query_output_verification.schema.json",
                output_verification,
            ),
            ("compact_query_output.schema.json", compact_output),
            (
                "development_measurement_commitment.schema.json",
                measurement_commitment,
            ),
            ("development_authority_consumption.schema.json", consumption),
            ("development_refreeze_result.schema.json", result),
        ):
            schema = json.loads((directory / name).read_text(encoding="utf-8"))
            self.assertFalse(schema["additionalProperties"])
            self.assertEqual(set(schema["required"]), set(schema["properties"]))
            jsonschema.Draft202012Validator(schema).validate(instance)


if __name__ == "__main__":
    unittest.main()
