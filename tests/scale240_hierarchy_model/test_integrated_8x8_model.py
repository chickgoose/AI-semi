from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.scale240_hierarchy_model.integrated_8x8_model import (
    INTEGRATED_STATUS,
    Occurrence,
    ProductionLeaf,
    run_independent_stalls,
    run_sustained_overload,
)


ROOT = Path(__file__).resolve().parents[2]


def beat(cycle: int, first_event_id: int) -> tuple[Occurrence, ...]:
    return tuple(
        Occurrence(
            event_id=first_event_id + source,
            occurrence_cycle=cycle,
            source=source,
            polarity=(cycle ^ source) & 1,
            tag=0x1200 + cycle,
        )
        for source in range(16)
    )


class ProductionLeafBoundaryTest(unittest.TestCase):
    def test_overflow_depth_uses_production_legal_range(self) -> None:
        for depth in (0, 65536):
            with self.subTest(depth=depth), self.assertRaises(ValueError):
                ProductionLeaf(tile_id=0, ov_depth=depth)

    def test_partial_head_at_full_drops_new_occurrences_without_overwrite(self) -> None:
        leaf = ProductionLeaf(tile_id=0, ov_depth=1)
        transferred = []

        first = leaf.transition(beat(0, 0), (False, False), 0)
        second = leaf.transition(beat(1, 16), (False, False), 1)
        fill = leaf.transition(beat(2, 32), (False, False), 2)
        partial = leaf.transition(beat(3, 48), (True, False), 3)
        transferred.extend(partial.transferred_packets)

        self.assertEqual(first.primary_accept_mask, 0xFFFF)
        self.assertEqual(second.primary_accept_mask, 0xFFFF)
        self.assertEqual(fill.primary_accept_mask, 0x00FF)
        self.assertEqual(fill.overflow_accept_mask, 0xFF00)
        self.assertEqual(partial.accepted_mask, 0)
        self.assertEqual(partial.overrun_mask, 0xFFFF)
        self.assertEqual(len(leaf.overflow), 1)
        self.assertEqual(set(leaf.overflow[0].events), set(range(12, 16)))
        self.assertEqual(leaf.overflow_source_count_oracle[8:12], [0] * 4)
        self.assertEqual(leaf.overflow_source_count_oracle[12:16], [1] * 4)

        cycle = 4
        while not leaf.idle() and cycle < 64:
            receipt = leaf.transition((), (True, True), cycle)
            transferred.extend(receipt.transferred_packets)
            cycle += 1
        self.assertTrue(leaf.idle())

        retired_ids = {
            event_id
            for packet in transferred
            for event_id in packet.event_ids
            if event_id is not None
        }
        for packet in transferred:
            self.assertEqual(packet.payload.tile_id, 0)
            for column, event_id in enumerate(packet.event_ids):
                if event_id is None:
                    continue
                occurrence_cycle, source = divmod(event_id, 16)
                self.assertEqual(packet.payload.local_row, source // 4)
                self.assertEqual(column, source % 4)
                self.assertEqual(
                    packet.payload.column_tags[column], 0x1200 + occurrence_cycle
                )
                self.assertEqual(
                    (packet.payload.polarity_mask >> column) & 1,
                    (occurrence_cycle ^ source) & 1,
                )
        self.assertEqual(retired_ids, set(range(48)))
        self.assertTrue(set(range(32, 48)).issubset(retired_ids))
        self.assertTrue(set(range(48, 64)).isdisjoint(retired_ids))
        self.assertEqual(leaf.generated_events, 64)
        self.assertEqual(leaf.accepted_primary_events, 40)
        self.assertEqual(leaf.accepted_overflow_events, 8)
        self.assertEqual(leaf.overrun_events, 16)
        self.assertEqual(leaf.egress_transfer_events, 48)
        self.assertEqual(leaf.overflow_source_count_oracle, [0] * 16)
        self.assertTrue(all(not queue for queue in leaf.expected_source_order))


class IntegratedHierarchyStressTest(unittest.TestCase):
    def assert_common(self, result: dict[str, object]) -> None:
        self.assertEqual(result["status"], INTEGRATED_STATUS)
        self.assertEqual(result["claim_scope"]["rtl_status"], "NOT_EVALUATED")
        conservation = result["conservation"]
        self.assertEqual(
            conservation["generated_events"],
            conservation["root_retired_events"]
            + conservation["overrun_dropped_events"]
            + conservation["resident_events"],
        )
        self.assertEqual(conservation["resident_events"], 0)
        self.assertEqual(
            conservation["accepted_events"],
            conservation["root_retired_events"],
        )
        self.assertTrue(conservation["each_occurrence_has_one_same_edge_outcome"])
        self.assertEqual(
            sum(leaf["generated_events"] for leaf in result["leaf_admission"].values()),
            conservation["generated_events"],
        )
        self.assertEqual(
            sum(
                leaf["accepted_primary_events"]
                + leaf["accepted_overflow_events"]
                + leaf["overrun_dropped_events"]
                for leaf in result["leaf_admission"].values()
            ),
            conservation["generated_events"],
        )
        self.assertTrue(
            result["ordering"][
                "accepted_per_source_leaf_packetization_order_verified"
            ]
        )
        self.assertFalse(result["ordering"]["root_cross_lane_total_order_guaranteed"])
        finite = result["finite_ownership"]
        self.assertFalse(finite["unbounded_preleaf_queue"])
        self.assertTrue(finite["per_source_overflow_count_projection_verified"])
        self.assertTrue(
            all(
                high_water <= finite["per_leaf_event_bound"]
                for high_water in finite["per_leaf_resident_high_water"].values()
            )
        )
        self.assertLessEqual(
            result["cycles"]["drain_cycles"], result["cycles"]["drain_bound"]
        )

    def test_sustained_overload_has_exact_drop_and_finite_residency(self) -> None:
        result = run_sustained_overload()
        self.assert_common(result)
        conservation = result["conservation"]
        self.assertEqual(conservation["generated_events"], 4096)
        self.assertEqual(conservation["accepted_events"], 288)
        self.assertEqual(conservation["overrun_dropped_events"], 3808)
        self.assertEqual(conservation["root_retired_events"], 288)
        self.assertEqual(
            result["finite_ownership"]["per_leaf_resident_high_water"],
            {"0": 72, "1": 72, "60": 64, "61": 64},
        )
        self.assertEqual(
            result["finite_ownership"]["per_leaf_overflow_batch_high_water"],
            {"0": 2, "1": 2, "60": 2, "61": 2},
        )
        self.assertGreater(
            result["backpressure"]["leaf_held_lane_stability_checks"], 0
        )
        self.assertGreater(result["backpressure"]["root_stability_checks"], 0)

    def test_independent_root_stalls_reach_finite_leaves(self) -> None:
        first = run_independent_stalls()
        second = run_independent_stalls()
        self.assertEqual(first, second)
        self.assert_common(first)
        self.assertEqual(first["conservation"]["generated_events"], 1536)
        self.assertEqual(first["conservation"]["accepted_events"], 280)
        self.assertEqual(first["conservation"]["overrun_dropped_events"], 1256)
        self.assertEqual(
            first["backpressure"]["root_stalled_valid_cycles_per_lane"], [15, 23]
        )
        self.assertTrue(
            all(count > 0 for count in first["root"]["retired_packets_per_lane"])
        )
        self.assertNotEqual(
            first["root"]["retired_packets_per_lane"][0],
            first["root"]["retired_packets_per_lane"][1],
        )


class IntegratedCliTest(unittest.TestCase):
    def test_cli_receipt_is_python_only_and_machine_readable(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "integrated.json"
            completed = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    "-m",
                    "tests.scale240_hierarchy_model.run_integrated_8x8",
                    "--output",
                    str(output),
                ],
                cwd=ROOT,
                check=False,
                capture_output=True,
                text=True,
            )
            self.assertEqual(completed.returncode, 0, completed.stderr)
            report = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(report["status"], INTEGRATED_STATUS)
        self.assertEqual(report["classification"], "PYTHON_INTEGRATED_REFERENCE_MODEL_ONLY")
        self.assertEqual(report["rtl_status"], "NOT_EVALUATED")
        self.assertEqual(report["physical_status"], "NOT_EVALUATED")
        self.assertEqual(report["scenario_count"], 2)
        self.assertEqual(
            [scenario["name"] for scenario in report["scenarios"]],
            ["SUSTAINED_OVERLOAD", "INDEPENDENT_ROOT_STALLS"],
        )


if __name__ == "__main__":
    unittest.main()
