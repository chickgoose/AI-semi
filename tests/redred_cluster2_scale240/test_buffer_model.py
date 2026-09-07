import unittest

from benchmarks.redred_cluster2_scale240.buffer_model import (
    CLAIM_SCOPE,
    ModelError,
    ReadyPattern,
    Variant,
    result_json,
    run_cycle_model,
    run_generated,
)
from benchmarks.redred_cluster2_scale240.workloads import (
    FROZEN_SEEDS,
    Geometry,
    Occurrence,
    SplitMix64,
    Workload,
    generate_workload,
)


SEED = 0x0123456789ABCDEF


class WorkloadGenerationTest(unittest.TestCase):
    def test_splitmix64_frozen_vector(self) -> None:
        generator = SplitMix64(0)
        self.assertEqual(
            [generator.next_u64() for _ in range(3)],
            [0xE220A8397B1DCDAF, 0x6E789E6AA1B965F4, 0x06C45D188009454F],
        )

    def test_generators_are_repeatable_and_ordered(self) -> None:
        geometry = Geometry.small()
        for workload in Workload:
            with self.subTest(workload=workload.value):
                first = list(generate_workload(geometry, workload, SEED))
                second = list(generate_workload(geometry, workload, SEED))
                self.assertEqual(first, second)
                self.assertEqual(
                    [event.event_id for event in first], list(range(len(first)))
                )
                self.assertEqual(
                    [(event.occurrence_cycle, event.event_id) for event in first],
                    sorted((event.occurrence_cycle, event.event_id) for event in first),
                )

    def test_all_frozen_seeds_repeat_with_identical_input_hashes(self) -> None:
        for seed in FROZEN_SEEDS:
            with self.subTest(seed=f"0x{seed:016x}"):
                first = run_generated(
                    Geometry.small(), Workload.HOTSPOT, seed, Variant.D2
                )
                second = run_generated(
                    Geometry.small(), Workload.HOTSPOT, seed, Variant.D4
                )
                self.assertEqual(first["input_sha256"], second["input_sha256"])

    def test_exact_generated_counts_at_both_geometries(self) -> None:
        expected = {
            (8, Workload.HOTSPOT): 1536,
            (8, Workload.BURST): 4608,
            (8, Workload.SAME_PIXEL_RETRIGGER): 1024,
            (8, Workload.SUSTAINED_OVERLOAD): 49152,
            (240, Workload.HOTSPOT): 6144,
            (240, Workload.BURST): 36864,
            (240, Workload.SAME_PIXEL_RETRIGGER): 8192,
            (240, Workload.SUSTAINED_OVERLOAD): 393216,
        }
        for geometry in (Geometry.small(), Geometry.scale240()):
            for workload in Workload:
                with self.subTest(width=geometry.width, workload=workload.value):
                    count = sum(1 for _ in generate_workload(geometry, workload, SEED))
                    self.assertEqual(count, expected[(geometry.width, workload)])


class CycleSemanticsTest(unittest.TestCase):
    def test_same_cycle_source_collision_and_local_full_loss_cause(self) -> None:
        events = [Occurrence(index, 0, 0, 0, index & 1) for index in range(3)]
        result = run_cycle_model(
            events, Geometry.small(), Workload.BURST, SEED, Variant.D2,
            capture_ledgers=True,
        )
        metrics = result["metrics"]
        self.assertEqual(metrics["generated"], 3)
        self.assertEqual(metrics["accepted"], 2)
        self.assertEqual(metrics["dropped"], 1)
        self.assertEqual(metrics["loss_causes"]["LOCAL_FIFO_FULL"], 1)
        ledger = result["decision_ledger"]
        self.assertEqual([row["admission"] for row in ledger], ["LOCAL", "LOCAL", "OVERRUN"])
        self.assertGreater(ledger[0]["retire_cycle"], 0)
        self.assertGreater(ledger[1]["retire_cycle"], ledger[0]["retire_cycle"])

    def test_one_batch_per_cycle_and_one_event_per_source(self) -> None:
        events = [Occurrence(index, 0, 0, 0, index & 1) for index in range(40)]
        result = run_cycle_model(
            events, Geometry.small(), Workload.BURST, SEED, Variant.D2_BATCH,
            ov_depth=16,
            capture_ledgers=True,
        )
        metrics = result["metrics"]
        self.assertEqual(metrics["accepted_local"], 2)
        self.assertEqual(metrics["spilled"], 1)
        self.assertEqual(metrics["accepted"], 3)
        self.assertEqual(metrics["dropped"], 37)
        self.assertEqual(metrics["loss_causes"]["BATCH_SOURCE_COLLISION"], 37)
        self.assertEqual(metrics["max_occupancy"]["batch_slots_per_tile"], 1)
        self.assertEqual(metrics["max_occupancy"]["batch_events_per_tile"], 1)
        accepted = [row for row in result["decision_ledger"] if row["admission"] != "OVERRUN"]
        self.assertEqual([row["event_id"] for row in accepted], [0, 1, 2])
        self.assertEqual(
            [row["retire_cycle"] for row in accepted],
            sorted(row["retire_cycle"] for row in accepted),
        )
        self.assertEqual(len(result["overflow_batch_ledger"]), 1)
        batch = result["overflow_batch_ledger"][0]
        self.assertEqual(batch["source_mask"], 1)
        self.assertEqual(batch["polarity_mask"], 0)
        self.assertEqual(batch["common_tag"], 0)
        self.assertEqual(metrics["pending_after_drain"], 0)

    def test_batch_depth_is_explicit_and_restricted(self) -> None:
        with self.assertRaises(ModelError):
            run_cycle_model(
                [], Geometry.small(), Workload.HOTSPOT, SEED, Variant.D2_BATCH
            )
        with self.assertRaises(ModelError):
            run_cycle_model(
                [], Geometry.small(), Workload.HOTSPOT, SEED, Variant.D2_BATCH,
                ov_depth=3,
            )
        with self.assertRaises(ModelError):
            run_cycle_model(
                [], Geometry.small(), Workload.HOTSPOT, SEED, Variant.D2,
                ov_depth=2,
            )

    def test_row_bitmap_and_polarity_are_exact(self) -> None:
        events = [
            Occurrence(0, 0, 0, 0, 1),
            Occurrence(1, 0, 1, 0, 0),
            Occurrence(2, 0, 2, 0, 1),
            Occurrence(3, 0, 3, 0, 1),
        ]
        result = run_cycle_model(
            events, Geometry.small(), Workload.HOTSPOT, SEED, Variant.D2,
            capture_ledgers=True,
        )
        self.assertEqual(
            result["row_bitmap_ledger"],
            [{
                "col_mask": 0b1111,
                "event_ids": [0, 1, 2, 3],
                "lane": 0,
                "lane_load_cycle": 2,
                "pol_mask": 0b1101,
                "retire_cycle": 3,
                "row": 0,
                "tags_by_column": [0, 0, 0, 0],
                "tags_packed": 0,
                "tile_x": 0,
                "tile_y": 0,
            }],
        )

    def test_direct_primary_credit_preserves_b_and_c_after_loading_a(self) -> None:
        events = [
            Occurrence(0, 0, 0, 0, 0, tag=10),
            Occurrence(1, 0, 0, 0, 1, tag=10),
            Occurrence(2, 2, 0, 0, 0, tag=12),
        ]
        result = run_cycle_model(
            events, Geometry.small(), Workload.SAME_PIXEL_RETRIGGER, SEED,
            Variant.D2, capture_ledgers=True,
        )
        ledger = result["decision_ledger"]
        self.assertEqual([row["admission"] for row in ledger], ["LOCAL"] * 3)
        self.assertEqual([row["event_id"] for row in ledger], [0, 1, 2])
        self.assertEqual(
            [row["event_id"] for row in sorted(ledger, key=lambda row: row["retire_cycle"])],
            [0, 1, 2],
        )

    def test_older_batch_promotes_before_new_arrival_spills(self) -> None:
        events = [
            Occurrence(0, 0, 0, 0, 0, tag=10),
            Occurrence(1, 0, 0, 0, 1, tag=10),
            Occurrence(2, 0, 0, 0, 0, tag=10),
            Occurrence(3, 2, 0, 0, 1, tag=12),
        ]
        result = run_cycle_model(
            events, Geometry.small(), Workload.SAME_PIXEL_RETRIGGER, SEED,
            Variant.D2_BATCH, ov_depth=4, capture_ledgers=True,
        )
        ledger = result["decision_ledger"]
        self.assertEqual(
            [row["admission"] for row in ledger],
            ["LOCAL", "LOCAL", "BATCH", "BATCH"],
        )
        self.assertEqual(
            [row["event_id"] for row in sorted(ledger, key=lambda row: row["retire_cycle"])],
            [0, 1, 2, 3],
        )
        batches = result["overflow_batch_ledger"]
        self.assertEqual([row["arrival_cycle"] for row in batches], [0, 2])
        self.assertEqual(batches[0]["completion_cycle"], 2)
        self.assertEqual(batches[1]["drain_steps"][0]["cycle"], 4)

    def test_held_lane_stalls_stably_and_egress_keeps_per_column_tags(self) -> None:
        events = [
            Occurrence(0, 0, 3, 0, 1, tag=1),
            Occurrence(1, 2, 0, 0, 0, tag=2),
            Occurrence(2, 3, 1, 0, 1, tag=3),
        ]
        result = run_cycle_model(
            events, Geometry.small(), Workload.HOTSPOT, SEED, Variant.D2,
            ready_pattern=ReadyPattern.STAGGERED_3_OF_4,
            tag_width=4,
            capture_ledgers=True,
        )
        self.assertGreater(result["metrics"]["lane_stall_cycles"], 0)
        mixed = [
            row for row in result["row_bitmap_ledger"]
            if row["event_ids"] == [1, 2]
        ]
        self.assertEqual(len(mixed), 1)
        self.assertEqual(mixed[0]["tags_by_column"], [2, 3, 0, 0])
        self.assertEqual(mixed[0]["tags_packed"], 2 | (3 << 4))
        self.assertEqual(mixed[0]["col_mask"], 0b0011)

    def test_tile_arrival_cycle_requires_one_common_tag(self) -> None:
        with self.assertRaises(ModelError):
            run_cycle_model(
                [
                    Occurrence(0, 0, 0, 0, 0, tag=1),
                    Occurrence(1, 0, 1, 0, 1, tag=2),
                ],
                Geometry.small(), Workload.BURST, SEED, Variant.D2_BATCH,
                ov_depth=2,
            )

    def test_invalid_order_and_geometry_fail_closed(self) -> None:
        with self.assertRaises(ModelError):
            run_cycle_model(
                [Occurrence(1, 0, 0, 0, 0)],
                Geometry.small(), Workload.HOTSPOT, SEED, Variant.D2,
            )
        with self.assertRaises(ModelError):
            run_cycle_model(
                [Occurrence(0, 0, 8, 0, 0)],
                Geometry.small(), Workload.HOTSPOT, SEED, Variant.D2,
            )


class DirectedComparisonTest(unittest.TestCase):
    def test_exact_8x8_directed_counts_for_every_variant(self) -> None:
        configurations = [
            (Variant.D2, None),
            (Variant.D4, None),
            (Variant.D2_BATCH, 2),
            (Variant.D2_BATCH, 4),
            (Variant.D2_BATCH, 8),
            (Variant.D2_BATCH, 16),
        ]
        expected = {
            Workload.HOTSPOT: [
                (1536, 1536, 0, 0),
                (1536, 1536, 0, 0),
                (1536, 1536, 0, 0),
                (1536, 1536, 0, 0),
                (1536, 1536, 0, 0),
                (1536, 1536, 0, 0),
            ],
            Workload.BURST: [
                (4608, 3072, 0, 1536),
                (4608, 4224, 0, 384),
                (4608, 4176, 1104, 432),
                (4608, 4176, 1104, 432),
                (4608, 4176, 1104, 432),
                (4608, 4176, 1104, 432),
            ],
            Workload.SAME_PIXEL_RETRIGGER: [
                (1024, 608, 0, 416),
                (1024, 736, 0, 288),
                (1024, 736, 512, 288),
                (1024, 864, 640, 160),
                (1024, 1024, 800, 0),
                (1024, 1024, 800, 0),
            ],
            Workload.SUSTAINED_OVERLOAD: [
                (49152, 24672, 0, 24480),
                (49152, 24800, 0, 24352),
                (49152, 24768, 24544, 24384),
                (49152, 24896, 24672, 24256),
                (49152, 25152, 24928, 24000),
                (49152, 25664, 25440, 23488),
            ],
        }
        input_hashes = {}
        for workload, expected_rows in expected.items():
            for (variant, ov_depth), counts in zip(configurations, expected_rows):
                with self.subTest(
                    workload=workload.value, variant=variant.value, ov_depth=ov_depth
                ):
                    result = run_generated(
                        Geometry.small(), workload, SEED, variant, ov_depth=ov_depth
                    )
                    metrics = result["metrics"]
                    self.assertEqual(
                        (
                            metrics["generated"], metrics["accepted"],
                            metrics["spilled"], metrics["dropped"],
                        ),
                        counts,
                    )
                    self.assertEqual(metrics["retired"], metrics["accepted"])
                    self.assertEqual(metrics["pending_after_drain"], 0)
                    self.assertEqual(result["claim_scope"], CLAIM_SCOPE)
                    self.assertEqual(result["rtl_status"], "NOT_EVALUATED")
                    self.assertEqual(result["physical_status"], "NOT_EVALUATED")
                    input_hashes.setdefault(workload, result["input_sha256"])
                    self.assertEqual(input_hashes[workload], result["input_sha256"])

    def test_repeat_run_is_byte_and_hash_deterministic(self) -> None:
        first = run_generated(
            Geometry.small(), Workload.BURST, SEED, Variant.D2_BATCH, ov_depth=8
        )
        second = run_generated(
            Geometry.small(), Workload.BURST, SEED, Variant.D2_BATCH, ov_depth=8
        )
        self.assertEqual(first, second)
        self.assertEqual(result_json(first), result_json(second))

    def test_scale240_streaming_metrics_without_dense_tile_state(self) -> None:
        expected = {
            Workload.HOTSPOT: (6144, 6144, 0),
            Workload.BURST: (36864, 33408, 3456),
            Workload.SAME_PIXEL_RETRIGGER: (8192, 8192, 0),
            Workload.SUSTAINED_OVERLOAD: (393216, 197760, 195456),
        }
        for workload, counts in expected.items():
            with self.subTest(workload=workload.value):
                result = run_generated(
                    Geometry.scale240(), workload, SEED, Variant.D2_BATCH,
                    ov_depth=8,
                )
                metrics = result["metrics"]
                self.assertEqual(
                    (metrics["generated"], metrics["accepted"], metrics["dropped"]),
                    counts,
                )
                self.assertLessEqual(metrics["max_occupancy"]["active_tile_states"], 8)
                self.assertNotIn("decision_ledger", result)
                self.assertNotIn("row_bitmap_ledger", result)


if __name__ == "__main__":
    unittest.main()
