#!/usr/bin/env python3
"""Schema and mutation tests for the scale240 leaf-overflow contract."""

from __future__ import annotations

import copy
import importlib.util
import subprocess
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
CONTRACT_DIR = ROOT / "contracts/scale240_cluster2_leaf_overflow"
VERIFY_PATH = CONTRACT_DIR / "validate_contract.py"
SPEC = importlib.util.spec_from_file_location("scale240_contract_validator", VERIFY_PATH)
validator = importlib.util.module_from_spec(SPEC)
assert SPEC.loader
sys.modules[SPEC.name] = validator
SPEC.loader.exec_module(validator)


class Scale240LeafOverflowContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.schema = validator.load_schema()
        cls.architecture = validator.load_json(CONTRACT_DIR / "architecture.json")

    def assert_architecture_rejected(self, mutate) -> None:
        document = copy.deepcopy(self.architecture)
        mutate(document)
        with self.assertRaises(validator.ContractValidationError):
            validator.validate_architecture(document, self.schema)

    def test_canonical_architecture_and_cli_pass(self) -> None:
        validator.validate_architecture(self.architecture, self.schema)
        run = subprocess.run(
            [sys.executable, "-B", str(VERIFY_PATH)],
            cwd=ROOT,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            check=False,
        )
        self.assertEqual(run.returncode, 0, run.stdout)
        self.assertIn("SCALE240_CLUSTER2_LEAF_OVERFLOW_PASS", run.stdout)
        self.assertIn("full_scale_lossless=0", run.stdout)

    def test_geometry_and_primary_depth_are_frozen(self) -> None:
        self.assert_architecture_rejected(
            lambda value: value["geometry"].__setitem__("leaf_count", 2699))
        self.assert_architecture_rejected(
            lambda value: value["parameters"].__setitem__("primary_depth", 4))

    def test_parameter_names_minima_and_capacity_unit_are_frozen(self) -> None:
        self.assert_architecture_rejected(
            lambda value: value["parameters"]["overflow_depth"].__setitem__(
                "minimum", 0))
        self.assert_architecture_rejected(
            lambda value: value["parameters"]["occurrence_tag_width"].__setitem__(
                "name", "TAG_BITS"))
        self.assert_architecture_rejected(
            lambda value: value["storage"].__setitem__(
                "overflow_capacity_unit", "EVENTS"))

    def test_ordering_and_atomic_spill_cannot_be_weakened(self) -> None:
        self.assert_architecture_rejected(
            lambda value: value["edge_order"].reverse())
        self.assert_architecture_rejected(
            lambda value: value["admission"].__setitem__(
                "spill_enqueue_atomic", False))
        self.assert_architecture_rejected(
            lambda value: value["storage"].__setitem__(
                "later_batch_bypass", True))
        self.assert_architecture_rejected(
            lambda value: value["storage"].__setitem__(
                "overflow_head_drain", "ATOMIC_ALL_SOURCES"))

    def test_batch_mask_and_common_tag_contract_is_frozen(self) -> None:
        self.assert_architecture_rejected(
            lambda value: value["formats"]["internal_overflow_batch"].__setitem__(
                "source_mask_width", 15))
        self.assert_architecture_rejected(
            lambda value: value["formats"]["internal_overflow_batch"].__setitem__(
                "common_tag_for_all_set_sources", False))
        self.assert_architecture_rejected(
            lambda value: value["formats"]["internal_overflow_batch"].__setitem__(
                "tag_is_unique_identity", True))

    def test_external_row_packet_is_not_internal_batch_format(self) -> None:
        self.assert_architecture_rejected(
            lambda value: value["formats"]["external_leaf_egress"].__setitem__(
                "lanes", 1))
        self.assert_architecture_rejected(
            lambda value: value["formats"]["external_leaf_egress"].__setitem__(
                "different_selected_column_tags_allowed", False))
        self.assert_architecture_rejected(
            lambda value: value["formats"]["external_leaf_egress"].__setitem__(
                "internal_overflow_format_exposed", True))

    def test_lane_load_credit_and_holding_ownership_are_frozen(self) -> None:
        self.assert_architecture_rejected(
            lambda value: value["admission"].__setitem__(
                "same_edge_lane_load_gives_direct_primary_credit", False))
        self.assert_architecture_rejected(
            lambda value: value["admission"].__setitem__(
                "full_primary_lane_load_then_direct_result", "PRIMARY_B_SPILL_C"))
        self.assert_architecture_rejected(
            lambda value: value["ownership"].__setitem__(
                "held_lane_events_are_conservation_state", False))

    def test_full_primary_lane_load_accepts_c_but_overflow_barrier_spills(self) -> None:
        full_source_zero = [2] + [0] * 15
        direct = validator.compute_direct_mask(
            offered_mask=1,
            primary_occupancy=full_source_zero,
            lane_load_mask=1,
            promote_mask=0,
            overflow_contains_pre=0,
        )
        self.assertEqual(direct, 1)  # lane owns A; primary retains B then C

        blocked = validator.compute_direct_mask(
            offered_mask=1,
            primary_occupancy=full_source_zero,
            lane_load_mask=1,
            promote_mask=1,
            overflow_contains_pre=1,
        )
        self.assertEqual(blocked, 0)  # older overflow promotes; new C spills

    def test_ready_valid_stall_and_retire_are_frozen(self) -> None:
        self.assert_architecture_rejected(
            lambda value: value["ready_valid"].__setitem__(
                "retire_without_transfer", True))
        self.assert_architecture_rejected(
            lambda value: value["ready_valid"].__setitem__(
                "stable_while_stalled", ["LANE_VALID"]))

    def test_losslessness_and_authority_claims_fail_closed(self) -> None:
        for key in (
            "full_scale_lossless",
            "arbitrary_traffic_lossless",
            "sustained_root_overload_lossless",
            "scaled_rtl_verified",
            "ppa_or_physical_signoff",
            "submission_authority_modified",
        ):
            self.assert_architecture_rejected(
                lambda value, claim=key: value["claim_boundaries"].__setitem__(
                    claim, True))

    def test_extra_fields_are_rejected(self) -> None:
        self.assert_architecture_rejected(
            lambda value: value.__setitem__("release_authority", True))

    def test_runtime_parameter_bounds(self) -> None:
        validator.validate_runtime_parameters(
            {"OV_DEPTH": 1, "TAG_W": 1}, self.schema)
        for parameters in (
            {"OV_DEPTH": 0, "TAG_W": 1},
            {"OV_DEPTH": 1, "TAG_W": 0},
            {"OV_DEPTH": 1, "TAG_W": 1, "EXTRA": 1},
        ):
            with self.assertRaises(validator.ContractValidationError):
                validator.validate_runtime_parameters(parameters, self.schema)

    def test_batch_shape_masking_and_tag_width(self) -> None:
        validator.validate_batch(
            {"source_mask": 0x0005, "polarity_mask": 0x0004,
             "occurrence_tag": 15},
            tag_w=4,
            schema=self.schema,
        )
        invalid = (
            ({"source_mask": 0, "polarity_mask": 0, "occurrence_tag": 0}, 1),
            ({"source_mask": 0x10000, "polarity_mask": 0,
              "occurrence_tag": 0}, 1),
            ({"source_mask": 1, "polarity_mask": 2,
              "occurrence_tag": 0}, 1),
            ({"source_mask": 1, "polarity_mask": 1,
              "occurrence_tag": 16}, 4),
            ({"source_mask": 1, "polarity_mask": 1,
              "occurrence_tag": -1}, 4),
        )
        for batch, tag_w in invalid:
            with self.assertRaises(validator.ContractValidationError):
                validator.validate_batch(batch, tag_w, self.schema)

    def test_external_row_packet_allows_different_selected_tags(self) -> None:
        validator.validate_row_packet(
            {"tile": 2699, "row": 3, "col_mask": 0b0011,
             "pol_mask": 0b0010, "tags": [1, 2, 0, 0]},
            tag_w=2,
            schema=self.schema,
        )
        invalid = (
            {"tile": 2700, "row": 0, "col_mask": 1,
             "pol_mask": 0, "tags": [0, 0, 0, 0]},
            {"tile": 0, "row": 4, "col_mask": 1,
             "pol_mask": 0, "tags": [0, 0, 0, 0]},
            {"tile": 0, "row": 0, "col_mask": 0,
             "pol_mask": 0, "tags": [0, 0, 0, 0]},
            {"tile": 0, "row": 0, "col_mask": 1,
             "pol_mask": 2, "tags": [0, 0, 0, 0]},
            {"tile": 0, "row": 0, "col_mask": 1,
             "pol_mask": 0, "tags": [0, 1, 0, 0]},
            {"tile": 0, "row": 0, "col_mask": 1,
             "pol_mask": 0, "tags": [4, 0, 0, 0]},
        )
        for packet in invalid:
            with self.assertRaises(validator.ContractValidationError):
                validator.validate_row_packet(packet, 2, self.schema)


if __name__ == "__main__":
    unittest.main()
