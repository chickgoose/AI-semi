import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from benchmarks.redred_cluster2_scale240.cost import (
    SCHEMA,
    STATUS,
    CostParameters,
    EntryField,
    account_storage,
)


ROOT = Path(__file__).resolve().parents[2]


class StorageCostSweepTest(unittest.TestCase):
    def test_default_geometry_primary_golden_totals(self) -> None:
        expected = {
            2: {0: 172_800, 8: 864_000, 16: 1_555_200, 32: 2_937_600},
            4: {0: 302_400, 8: 1_684_800, 16: 3_067_200, 32: 5_832_000},
        }
        for depth, tag_totals in expected.items():
            for tag_width, expected_bits in tag_totals.items():
                with self.subTest(depth=depth, tag_width=tag_width):
                    result = account_storage(CostParameters(depth, 2, tag_width))
                    self.assertEqual(result["primary"]["total_bits_array"], expected_bits)

    def test_polarity_only_batch_fifo_golden_totals(self) -> None:
        expected = {2: 183_600, 4: 364_500, 8: 718_200, 16: 1_417_500}
        for overflow_depth, expected_bits in expected.items():
            with self.subTest(overflow_depth=overflow_depth):
                result = account_storage(CostParameters(2, overflow_depth, 0))
                self.assertEqual(
                    result["shared_batch_fifo"]["total_bits_array"], expected_bits
                )

    def test_primary_depth2_depth4_and_required_tag_widths(self) -> None:
        pixels = 240 * 180
        leaves = (240 // 4) * (180 // 4)
        self.assertEqual((pixels, leaves), (43_200, 2_700))

        for depth in (2, 4):
            for tag_width in (0, 8, 16, 32):
                with self.subTest(depth=depth, tag_width=tag_width):
                    result = account_storage(CostParameters(depth, 2, tag_width))
                    expected_entry = 1 + tag_width
                    expected_counter_width = (depth + 1 - 1).bit_length()
                    expected_payload = pixels * depth * expected_entry
                    expected_counters = pixels * expected_counter_width
                    primary = result["primary"]
                    self.assertEqual(primary["entry_bits"], expected_entry)
                    self.assertEqual(
                        primary["occupancy_counter_width"], expected_counter_width
                    )
                    self.assertEqual(primary["payload_bits_array"], expected_payload)
                    self.assertEqual(
                        primary["occupancy_counter_bits_array"], expected_counters
                    )
                    self.assertEqual(
                        primary["total_bits_array"], expected_payload + expected_counters
                    )
                    self.assertEqual(primary["pointer_bits_per_leaf"], 0)

    def test_batch_fifo_ov_depth_and_tag_sweep(self) -> None:
        leaves = 2_700
        for overflow_depth in (2, 4, 8, 16):
            for tag_width in (0, 8, 16, 32):
                with self.subTest(overflow_depth=overflow_depth, tag_width=tag_width):
                    result = account_storage(
                        CostParameters(2, overflow_depth, tag_width)
                    )
                    batch = result["shared_batch_fifo"]
                    entry_bits = 16 + 16 + tag_width
                    pointer_width = (overflow_depth - 1).bit_length()
                    count_width = overflow_depth.bit_length()
                    control_per_leaf = 2 * pointer_width + count_width
                    payload_per_leaf = overflow_depth * entry_bits
                    total_per_leaf = payload_per_leaf + control_per_leaf
                    self.assertEqual(batch["entry_bits"], entry_bits)
                    self.assertEqual(batch["source_mask_bits_per_entry"], 16)
                    self.assertEqual(batch["polarity_mask_bits_per_entry"], 16)
                    self.assertEqual(batch["common_tag_bits_per_entry"], tag_width)
                    self.assertEqual(batch["read_pointer_width"], pointer_width)
                    self.assertEqual(batch["write_pointer_width"], pointer_width)
                    self.assertEqual(batch["occupancy_count_width"], count_width)
                    self.assertEqual(batch["control_bits_per_leaf"], control_per_leaf)
                    self.assertEqual(
                        batch["batch_payload_bits_per_leaf"], payload_per_leaf
                    )
                    self.assertEqual(batch["total_bits_per_leaf"], total_per_leaf)
                    self.assertEqual(batch["total_bits_array"], leaves * total_per_leaf)

    def test_sparse_and_dense_batch_cost_are_not_scalarized(self) -> None:
        result = account_storage(CostParameters(2, 4, 8))
        batch = result["shared_batch_fifo"]
        self.assertEqual(batch["entry_bits"], 40)
        self.assertEqual(batch["control_bits_per_leaf"], 7)
        self.assertEqual(batch["total_bits_per_leaf"], 167)

        sparse = batch["sparse_worst_case"]
        dense = batch["dense_best_case"]
        self.assertEqual(sparse["active_events_per_batch"], 1)
        self.assertEqual(dense["active_events_per_batch"], 16)
        self.assertEqual(sparse["overflow_event_capacity_per_leaf"], 4)
        self.assertEqual(dense["overflow_event_capacity_per_leaf"], 64)
        self.assertEqual(
            sparse["entry_payload_bits_per_active_event"]["exact_bits_per_event"],
            "40",
        )
        self.assertEqual(
            dense["entry_payload_bits_per_active_event"]["exact_bits_per_event"],
            "5/2",
        )
        self.assertEqual(
            sparse["allocated_overflow_bits_per_active_event"]["exact_bits_per_event"],
            "167/4",
        )
        self.assertEqual(
            dense["allocated_overflow_bits_per_active_event"]["exact_bits_per_event"],
            "167/64",
        )
        self.assertEqual(sparse["hybrid_event_capacity_per_leaf"], 36)
        self.assertEqual(dense["hybrid_event_capacity_per_leaf"], 96)

    def test_geometry_and_additional_entry_fields_are_accounted_exactly(self) -> None:
        result = account_storage(
            CostParameters(
                primary_depth=4,
                overflow_depth=8,
                tag_width=16,
                sensor_width=32,
                sensor_height=20,
                primary_fields=(EntryField("polarity", 1), EntryField("type", 3)),
                batch_common_fields=(EntryField("epoch", 5),),
            )
        )
        self.assertEqual(
            result["geometry"],
            {
                "pixels": 640,
                "leaf_sources": 16,
                "leaf_columns": 8,
                "leaf_rows": 5,
                "leaves": 40,
            },
        )
        self.assertEqual(result["primary"]["entry_bits"], 20)
        self.assertEqual(result["shared_batch_fifo"]["entry_bits"], 53)
        self.assertEqual(
            [field["name"] for field in result["shared_batch_fifo"]["entry_fields"]],
            ["source_mask", "polarity_mask", "occurrence_tag", "epoch"],
        )

    def test_claim_scope_is_explicitly_raw_leaf_storage_only(self) -> None:
        result = account_storage(CostParameters(2, 2, 0))
        self.assertEqual(result["schema"], SCHEMA)
        self.assertEqual(result["status"], STATUS)
        self.assertEqual(
            result["claim_scope"]["classification"],
            "RAW_ARCHITECTURAL_STORAGE_BITS",
        )
        self.assertIn("mapped_area", result["claim_scope"]["not_claimed"])
        self.assertIn("placed_or_routed_area", result["claim_scope"]["not_claimed"])
        self.assertEqual(result["leaf_only_lower_bounds"]["label"], STATUS)
        serialized = json.dumps(result, sort_keys=True).lower()
        self.assertNotIn("mm2", serialized)
        self.assertNotIn("um2", serialized)
        self.assertNotIn("mhz", serialized)


class ValidationAndCliTest(unittest.TestCase):
    def test_invalid_parameters_fail_closed(self) -> None:
        for kwargs in (
            {"primary_depth": 0},
            {"overflow_depth": 0},
            {"tag_width": -1},
            {"sensor_width": 241},
            {"sensor_height": 181},
            {"primary_depth": True},
            {"leaf_width": 2},
            {"leaf_height": 8},
        ):
            values = {"primary_depth": 2, "overflow_depth": 4, "tag_width": 0}
            values.update(kwargs)
            with self.subTest(kwargs=kwargs), self.assertRaises((TypeError, ValueError)):
                CostParameters(**values)

        with self.assertRaisesRegex(ValueError, "exactly one polarity"):
            CostParameters(2, 4, 0, primary_fields=(EntryField("type", 1),))
        with self.assertRaisesRegex(ValueError, "reserved"):
            CostParameters(
                2,
                4,
                0,
                batch_common_fields=(EntryField("source_mask", 1),),
            )

    def test_cli_writes_deterministic_json(self) -> None:
        command = [
            sys.executable,
            "-m",
            "benchmarks.redred_cluster2_scale240.cost",
            "--primary-depth",
            "4",
            "--ov-depth",
            "16",
            "--tag-w",
            "32",
        ]
        first = subprocess.run(
            command,
            cwd=ROOT,
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        second = subprocess.run(
            command,
            cwd=ROOT,
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        self.assertEqual(first, second)
        document = json.loads(first)
        self.assertEqual(document["parameters"]["primary_depth"], 4)
        self.assertEqual(document["parameters"]["OV_DEPTH"], 16)
        self.assertEqual(document["parameters"]["TAG_W"], 32)

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "cost.json"
            subprocess.run(command + ["--output", str(output)], cwd=ROOT, check=True)
            self.assertEqual(output.read_text(encoding="utf-8"), first)


if __name__ == "__main__":
    unittest.main()
