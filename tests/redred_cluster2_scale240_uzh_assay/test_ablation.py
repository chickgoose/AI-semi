from __future__ import annotations

import copy
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from collections import deque
from pathlib import Path

from jsonschema import Draft202012Validator, ValidationError

from benchmarks.redred_cluster2_scale240.uzh_adapter import AdapterConfig
from benchmarks.redred_cluster2_scale240_uzh_assay.assay import (
    ABLATION_RESULT_SCHEMA,
    AssayConfig,
    AssayError,
    D2_BATCH_OV4,
    D2_NO_SHARED_ABLATION,
    LeafArray,
    LeafState,
    Packet,
    canonical_ablation_result_json,
    run_ablation_comparison,
    validate_ablation_result,
)
from tests.redred_cluster2_scale240_uzh_assay.test_assay import (
    FIXTURE_SHA256,
    event,
    traffic_payload,
)


ROOT = Path(__file__).resolve().parents[2]
PACKAGE = ROOT / "benchmarks" / "redred_cluster2_scale240_uzh_assay"
FIXTURE = ROOT / "tests" / "redred_cluster2_scale240" / "fixtures" / "uzh_events_tiny.txt"


def run_comparison(payload: bytes, *, tag_width: int = 16) -> dict[str, object]:
    with tempfile.TemporaryDirectory() as directory:
        source = Path(directory) / "events.txt"
        source.write_bytes(payload)
        digest = hashlib.sha256(payload).hexdigest()
        return run_ablation_comparison(
            AdapterConfig(source, digest, 10_000, tag_width=tag_width),
            AssayConfig(10_000, 4, tag_width=tag_width),
        )


class NoSharedCycleSemanticsTest(unittest.TestCase):
    def test_full_pop_lane_load_is_credit_and_preserves_b_then_c(self) -> None:
        leaf = LeafArray(
            AssayConfig(10_000, 4),
            direct_sink=True,
            architecture=D2_NO_SHARED_ABLATION,
        )
        state = LeafState()
        a, b, c = (event(index, index, 0, 0) for index in range(3))
        previously_held = event(99, 0, 0, 0)
        state.primary[0] = deque((a, b))
        state.lanes[1] = Packet(99, 0, 0, (previously_held,))
        leaf.states[0] = state
        leaf.nonempty.add(0)

        admission = leaf.step(2, {}, {0: [c]})

        self.assertTrue(admission[c.model_event_id])
        self.assertEqual(
            [item.source_event_id for item in state.lanes[1].events], [0]
        )
        self.assertEqual(
            [item.source_event_id for item in state.primary[0]], [1, 2]
        )
        self.assertFalse(state.overflow)
        self.assertEqual(leaf.metrics()["overflow_depth_batches"], 0)

    def test_retirement_without_same_edge_lane_load_is_not_credit(self) -> None:
        leaf = LeafArray(
            AssayConfig(10_000, 4),
            direct_sink=False,
            architecture=D2_NO_SHARED_ABLATION,
        )
        state = LeafState()
        a, b, c = (event(index, index, 0, 0) for index in range(3))
        retiring = event(98, 0, 0, 4)
        blocking = event(99, 0, 0, 0)
        state.primary[0] = deque((a, b))
        state.lanes[0] = Packet(98, 0, 1, (retiring,))
        state.lanes[1] = Packet(99, 0, 0, (blocking,))
        leaf.states[0] = state
        leaf.nonempty.add(0)

        admission = leaf.step(2, {0: (True, False)}, {0: [c]})

        self.assertFalse(admission[c.model_event_id])
        self.assertIsNone(state.lanes[0])
        self.assertIsNotNone(state.lanes[1])
        self.assertEqual(
            [item.source_event_id for item in state.primary[0]], [0, 1]
        )
        self.assertFalse(state.overflow)
        self.assertEqual(leaf.dropped, 1)
        self.assertEqual(leaf.capacity_rejected_groups, 1)
        self.assertEqual(leaf.batches_rejected, 0)
        self.assertEqual(
            leaf.metrics()["full_primary_pop_semantics"],
            "ONLY_SAME_EDGE_PRIMARY_TO_HOLDING_LANE_LOAD_GIVES_CREDIT;"
            "OLD_BACK_IS_PRESERVED_BEFORE_NEW_TAIL",
        )


class PairedAblationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.burst = run_comparison(traffic_payload(leaves=1, cycles=12))
        cls.overload = run_comparison(traffic_payload(leaves=8, cycles=12))

    def test_shared_batch_wins_on_finite_burst(self) -> None:
        variants = self.burst["variants"]
        no_shared = variants[D2_NO_SHARED_ABLATION.variant_id]
        batch = variants[D2_BATCH_OV4.variant_id]
        self.assertEqual(no_shared["counts"]["actual_leaf_accepted_events"], 120)
        self.assertEqual(batch["counts"]["actual_leaf_accepted_events"], 176)
        self.assertGreater(
            batch["counts"]["actual_leaf_accepted_events"],
            no_shared["counts"]["actual_leaf_accepted_events"],
        )
        self.assertEqual(
            self.burst["delta"]["modeled_loss_events_no_shared_minus_batch"],
            56,
        )

    def test_shared_batch_cannot_eliminate_sustained_overload_loss(self) -> None:
        variants = self.overload["variants"]
        batch = variants[D2_BATCH_OV4.variant_id]
        no_shared = variants[D2_NO_SHARED_ABLATION.variant_id]
        batch_loss = sum(
            batch["loss"][name]["events"]
            for name in ("LEAF_CAPACITY_FULL", "HIERARCHY_BACKPRESSURE_LOSS")
        )
        no_shared_loss = sum(
            no_shared["loss"][name]["events"]
            for name in ("LEAF_CAPACITY_FULL", "HIERARCHY_BACKPRESSURE_LOSS")
        )
        self.assertEqual(batch_loss, 640)
        self.assertGreater(batch_loss, 0)
        self.assertGreater(no_shared_loss, batch_loss)
        self.assertEqual(self.overload["claims"]["production_loss_rate"], "NOT_CLAIMED")

    def test_both_variants_conserve_and_use_one_frozen_fabric(self) -> None:
        common = self.overload["common"]
        self.assertEqual(common["clock_period_ps"], 10_000)
        self.assertEqual(common["tag_width"], 16)
        self.assertEqual(common["leaf_shell"]["leaf_count"], 2_700)
        self.assertEqual(common["leaf_shell"]["primary_depth_per_source"], 2)
        self.assertEqual(
            common["leaf_shell"]["center_periphery_row_scheduler"], "IDENTICAL"
        )
        self.assertEqual(common["hierarchy"]["fanin"], 8)
        self.assertEqual(common["hierarchy"]["merge_node_count"], 902)
        self.assertEqual(common["hierarchy"]["stage_node_counts"], [675, 169, 43, 11, 3, 1])
        self.assertEqual(common["hierarchy"]["root_ready_policy"], "BOTH_LANES_ALWAYS_READY")
        self.assertEqual(len(common["trace"]["representable_trace_sha256"]), 64)

        equations = common["loss_equations"]
        for variant in self.overload["variants"].values():
            counts = variant["counts"]
            loss = variant["loss"]
            self.assertEqual(
                counts["source_occurrences"],
                counts["input_representation_collisions"] + counts["representable_events"],
            )
            self.assertEqual(
                counts["representable_events"],
                counts["actual_leaf_accepted_events"]
                + loss["LEAF_CAPACITY_FULL"]["events"]
                + loss["HIERARCHY_BACKPRESSURE_LOSS"]["events"],
            )
            self.assertEqual(
                counts["actual_leaf_accepted_events"], counts["root_retired_events"]
            )
            self.assertEqual(counts["end_leaf_resident_events"], 0)
            self.assertEqual(counts["end_hierarchy_resident_events"], 0)
            self.assertEqual(counts["hierarchy_transport_loss_events"], 0)
            self.assertTrue(variant["conservation"]["all_verified"])
            self.assertEqual(
                set(equations.values()),
                {
                    variant["conservation"]["accepted_ownership"],
                    variant["conservation"]["representable_partition"],
                    variant["conservation"]["source_partition"],
                },
            )
            self.assertEqual(variant["hierarchy"]["stage_node_counts"], [675, 169, 43, 11, 3, 1])

    def test_paired_retirement_hashes_guard_identical_hierarchy_wiring(self) -> None:
        expected = {
            "burst": {
                D2_NO_SHARED_ABLATION.variant_id:
                    "1aebc536a246d8578e1eff66cc59269b099d1cadfa145c5c47af7aa51d31f0b6",
                D2_BATCH_OV4.variant_id:
                    "a1f7341df450ff2a32dc7540a4d8de88b318374965e18ef47fcb0dbf3e2fc72b",
            },
            "overload": {
                D2_NO_SHARED_ABLATION.variant_id:
                    "9c41046c1d19098e36a0a347429bc3052e087e8796a6b7f400eb592d567cec44",
                D2_BATCH_OV4.variant_id:
                    "db40b683f2f964007fd2f34c5153a94b9f71fd15aa0e58a7bdfbcea4d822786c",
            },
        }
        for workload, receipt in (
            ("burst", self.burst),
            ("overload", self.overload),
        ):
            for variant_id, digest in expected[workload].items():
                observed = receipt["variants"][variant_id]["hashes"][
                    "root_retirement_sha256"
                ]
                with self.subTest(workload=workload, variant=variant_id):
                    self.assertEqual(observed, digest)

    def test_paired_service_receipts_guard_common_root_ready_policy(self) -> None:
        expected = {
            "burst": {
                D2_NO_SHARED_ABLATION.variant_id: (23, 0),
                D2_BATCH_OV4.variant_id: (30, 0),
            },
            "overload": {
                D2_NO_SHARED_ABLATION.variant_id: (60, 742),
                D2_BATCH_OV4.variant_id: (120, 1702),
            },
        }
        for workload, receipt in (
            ("burst", self.burst),
            ("overload", self.overload),
        ):
            for variant_id, service in expected[workload].items():
                variant = receipt["variants"][variant_id]
                observed = (
                    variant["event_driven"]["cycles_stepped"],
                    variant["hierarchy"]["input_blocked_valid_cycles"],
                )
                with self.subTest(workload=workload, variant=variant_id):
                    self.assertEqual(observed, service)

    def test_result_discloses_scale_shell_and_never_claims_crop(self) -> None:
        encoded = canonical_ablation_result_json(self.burst).decode("ascii").lower()
        self.assertNotIn("native_4x4", encoded)
        self.assertNotIn("native 4x4", encoded)
        self.assertEqual(
            self.burst["common"]["input_domain"]["spatial_selection"],
            "FULL_SENSOR_COORDINATES_WITH_TIME_ONLY_SELECTION",
        )
        self.assertEqual(self.burst["common"]["input_domain"]["derived_spatial_view"], "NONE")
        self.assertIn(
            "NOT_BYTE_IDENTICAL_ORIGINAL_RTL",
            self.burst["comparison"]["scale_adapter_disclosure"],
        )
        no_shared = self.burst["variants"][D2_NO_SHARED_ABLATION.variant_id]
        self.assertFalse(no_shared["architecture"]["shared_batch_overflow"])
        self.assertEqual(no_shared["architecture"]["shared_batch_overflow_depth"], 0)

    def test_schema_and_fail_closed_validator(self) -> None:
        schema = json.loads(
            (PACKAGE / "ablation_comparison.schema.json").read_text(encoding="ascii")
        )
        Draft202012Validator.check_schema(schema)
        Draft202012Validator(schema).validate(self.burst)
        self.assertEqual(schema["$id"], ABLATION_RESULT_SCHEMA)

        altered = copy.deepcopy(self.burst)
        altered["common"]["hierarchy"]["merge_node_count"] = 901
        with self.assertRaises(AssayError):
            validate_ablation_result(altered)
        with self.assertRaises(ValidationError):
            Draft202012Validator(schema).validate(altered)


class PairedCommandLineTest(unittest.TestCase):
    def test_cli_emits_canonical_paired_result_without_ov_depth(self) -> None:
        relative_fixture = "tests/redred_cluster2_scale240/fixtures/uzh_events_tiny.txt"
        with tempfile.TemporaryDirectory() as directory:
            result_path = Path(directory) / "paired.json"
            command = [
                sys.executable,
                "-m",
                "benchmarks.redred_cluster2_scale240_uzh_assay.run_assay",
                "--events",
                relative_fixture,
                "--source-sha256",
                FIXTURE_SHA256,
                "--clock-period-ps",
                "10000",
                "--tag-width",
                "13",
                "--ablation-comparison",
                "--full-file",
                "--result-out",
                str(result_path),
            ]
            completed = subprocess.run(
                command,
                cwd=ROOT,
                check=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            self.assertEqual(completed.stdout, result_path.read_bytes())
            result = json.loads(completed.stdout)
            self.assertEqual(result["schema"], ABLATION_RESULT_SCHEMA)
            self.assertEqual(result["common"]["tag_width"], 13)
            self.assertEqual(
                set(result["variants"]),
                {D2_NO_SHARED_ABLATION.variant_id, D2_BATCH_OV4.variant_id},
            )

    def test_cli_rejects_override_of_frozen_batch_depth(self) -> None:
        command = [
            sys.executable,
            "-m",
            "benchmarks.redred_cluster2_scale240_uzh_assay.run_assay",
            "--events",
            str(FIXTURE),
            "--source-sha256",
            FIXTURE_SHA256,
            "--clock-period-ps",
            "10000",
            "--ov-depth",
            "4",
            "--ablation-comparison",
            "--full-file",
        ]
        completed = subprocess.run(
            command, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE
        )
        self.assertEqual(completed.returncode, 2)
        self.assertIn(b"does not accept --ov-depth", completed.stderr)


if __name__ == "__main__":
    unittest.main()
