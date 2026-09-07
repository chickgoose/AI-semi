import unittest
from unittest import mock

from benchmarks.redred_cluster2_scale240.buffer_model import (
    CLAIM_SCOPE,
    ModelError,
    ReadyPattern,
    TileState,
    Variant,
    result_json,
    run_cycle_model,
    run_generated,
)
from benchmarks.redred_cluster2_scale240.workloads import (
    FROZEN_SEEDS,
    BURST_EVENTS_PER_TILE,
    BURST_PERIOD_CYCLES,
    INGRESS_CONTRACT,
    WORKLOAD_SCHEMA,
    Geometry,
    Occurrence,
    SplitMix64,
    Workload,
    generate_workload,
)


SEED = 0x0123456789ABCDEF

OLDER_OVERFLOW_TRACE = (
    (0, 0), (0, 4), (1, 0), (1, 4), (2, 4), (3, 0),
    (4, 0), (4, 4), (4, 12), (5, 4), (7, 0), (8, 12),
    (9, 0), (9, 12), (10, 4), (10, 12), (11, 0),
    (12, 0), (12, 4), (12, 12), (13, 0), (13, 12),
    (14, 12), (18, 12),
)


def older_overflow_events() -> list[Occurrence]:
    return [
        Occurrence(
            event_id,
            cycle,
            source % 4,
            source // 4,
            event_id & 1,
            tag=cycle,
        )
        for event_id, (cycle, source) in enumerate(OLDER_OVERFLOW_TRACE)
    ]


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
                self.assertEqual(
                    len({(event.occurrence_cycle, event.x, event.y) for event in first}),
                    len(first),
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

    def test_burst_v2_preserves_event_budget_and_source_repetition_counts(self) -> None:
        for geometry in (Geometry.small(), Geometry.scale240()):
            events = list(generate_workload(geometry, Workload.BURST, SEED))
            counts: dict[tuple[int, int], dict[int, int]] = {}
            for event in events:
                tile_id = (event.y // 4) * geometry.tile_width + event.x // 4
                burst = event.occurrence_cycle // BURST_PERIOD_CYCLES
                by_source = counts.setdefault((burst, tile_id), {})
                source = (event.y % 4) * 4 + event.x % 4
                by_source[source] = by_source.get(source, 0) + 1
            for (burst, _tile_id), by_source in counts.items():
                self.assertEqual(sum(by_source.values()), BURST_EVENTS_PER_TILE)
                self.assertEqual(set(by_source), set(range(16)))
                expected = [3] * 16 if burst % 2 == 0 else [2] * 9 + [3] * 6 + [12]
                self.assertEqual(sorted(by_source.values()), expected)

    def test_burst_v2_input_hashes_are_frozen_for_both_geometries(self) -> None:
        expected = {
            (8, 0x0000000000000000): "c20588c885973f7859584d9f6cb2006b8ccbf9ff8d4fd58e743c13dcf8f12590",
            (8, 0x0123456789ABCDEF): "e41dbd6d940169fb744cba3a9d81804d1cad96b8068d7fb3363c567c2e773212",
            (8, 0xD1B54A32D192ED03): "dd2bbd210b790a56e87dfff9509c8f821aae720887a6ba3db13d4178a8322a96",
            (8, 0xFEDCBA9876543210): "46b6a1533a37a3ff6f7663fa86106c7eb8c18698c8b0bc4c0fb08c14edd17322",
            (240, 0x0000000000000000): "c893fd96912ee0bea78889351139f0fcdb1115da447a75e8c096808d4fd9d8de",
            (240, 0x0123456789ABCDEF): "5e1b1fa794832a48aa1c6ae8bad756db63fd1dbe7e16298eb33ae8f47ba17729",
            (240, 0xD1B54A32D192ED03): "647116573c8e037cac193610fe0ac108232578aee91b450de2ec2c7d2c9c3b08",
            (240, 0xFEDCBA9876543210): "22c5239537c8dd0fee600614569469d17e937f0fc3889720f18d1abf529d529b",
        }
        for geometry in (Geometry.small(), Geometry.scale240()):
            for seed in FROZEN_SEEDS:
                with self.subTest(width=geometry.width, seed=f"0x{seed:016x}"):
                    result = run_generated(
                        geometry, Workload.BURST, seed, Variant.D2_BATCH,
                        ov_depth=8,
                    )
                    self.assertEqual(
                        result["input_sha256"], expected[(geometry.width, seed)]
                    )


class CycleSemanticsTest(unittest.TestCase):
    def test_duplicate_cycle_source_is_rejected_at_physical_ingress(self) -> None:
        events = [Occurrence(index, 0, 0, 0, index & 1) for index in range(2)]
        for variant, ov_depth in ((Variant.D2, None), (Variant.D2_BATCH, 4)):
            with self.subTest(variant=variant.value):
                with self.assertRaisesRegex(ModelError, "one occurrence per physical source"):
                    run_cycle_model(
                        events, Geometry.small(), Workload.BURST, SEED, variant,
                        ov_depth=ov_depth,
                    )

    def test_representable_burst_batches_have_unique_sources(self) -> None:
        result = run_cycle_model(
            generate_workload(Geometry.small(), Workload.BURST, SEED),
            Geometry.small(), Workload.BURST, SEED, Variant.D2_BATCH,
            ov_depth=16,
            capture_ledgers=True,
        )
        metrics = result["metrics"]
        self.assertEqual(metrics["generated"], 4608)
        self.assertEqual(metrics["accepted"], metrics["retired"])
        self.assertGreater(metrics["spilled"], 0)
        self.assertNotIn("BATCH_SOURCE_COLLISION", metrics["loss_causes"])
        self.assertTrue(result["overflow_batch_ledger"])
        for batch in result["overflow_batch_ledger"]:
            self.assertEqual(
                batch["source_mask"].bit_count(),
                len(batch["event_ids_by_source"]),
            )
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
            Occurrence(1, 1, 0, 0, 1, tag=11),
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
        result = run_cycle_model(
            older_overflow_events(), Geometry.small(), Workload.SAME_PIXEL_RETRIGGER,
            SEED, Variant.D2_BATCH, ov_depth=4,
            ready_pattern=ReadyPattern.STAGGERED_3_OF_4,
            capture_ledgers=True,
        )
        ledger = result["decision_ledger"]
        self.assertEqual(ledger[22]["admission"], "BATCH")
        self.assertEqual(ledger[22]["retire_cycle"], 20)
        self.assertEqual(ledger[23]["admission"], "BATCH")
        self.assertEqual(ledger[23]["retire_cycle"], 23)
        self.assertEqual(
            [
                row["event_id"]
                for row in sorted(ledger, key=lambda row: row["retire_cycle"])
                if (row["x"], row["y"]) == (0, 3)
            ],
            [8, 11, 13, 15, 19, 21, 22, 23],
        )
        batches = result["overflow_batch_ledger"]
        self.assertEqual([row["arrival_cycle"] for row in batches][-2:], [14, 18])
        self.assertEqual(batches[-2]["completion_cycle"], 18)
        self.assertEqual(batches[-1]["drain_steps"][0]["cycle"], 19)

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


class F1F2MutationGuardTest(unittest.TestCase):
    def test_post_promotion_barrier_mutant_changes_the_regression_decision(self) -> None:
        arguments = (
            older_overflow_events(), Geometry.small(),
            Workload.SAME_PIXEL_RETRIGGER, SEED, Variant.D2_BATCH,
        )
        corrected = run_cycle_model(
            *arguments, ov_depth=4,
            ready_pattern=ReadyPattern.STAGGERED_3_OF_4,
            capture_ledgers=True,
        )
        with mock.patch.object(TileState, "overflow_source_mask", return_value=0):
            mutant = run_cycle_model(
                *arguments, ov_depth=4,
                ready_pattern=ReadyPattern.STAGGERED_3_OF_4,
                capture_ledgers=True,
            )
        self.assertEqual(corrected["decision_ledger"][23]["admission"], "BATCH")
        self.assertEqual(mutant["decision_ledger"][23]["admission"], "LOCAL")

    def test_collapsed_single_edge_burst_mutant_is_rejected(self) -> None:
        first_burst = [
            event
            for event in generate_workload(Geometry.small(), Workload.BURST, SEED)
            if event.occurrence_cycle < BURST_PERIOD_CYCLES
        ]
        self.assertEqual(
            [event.event_id for event in first_burst], list(range(len(first_burst)))
        )
        collapsed = [
            Occurrence(
                event.event_id, 0, event.x, event.y, event.polarity, tag=0
            )
            for event in first_burst
        ]
        with self.assertRaisesRegex(ModelError, "one occurrence per physical source"):
            run_cycle_model(
                collapsed, Geometry.small(), Workload.BURST, SEED, Variant.D2_BATCH,
                ov_depth=8,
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
                (4608, 4394, 0, 214),
                (4608, 4490, 0, 118),
                (4608, 4490, 288, 118),
                (4608, 4586, 384, 22),
                (4608, 4608, 406, 0),
                (4608, 4608, 406, 0),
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
                    self.assertEqual(result["ingress_contract"], INGRESS_CONTRACT)
                    self.assertEqual(result["workload_schema"], WORKLOAD_SCHEMA)
                    self.assertEqual(
                        result["schema"],
                        "redred.cluster2_scale240.buffer_cycle_result/v3",
                    )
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
            Workload.BURST: (36864, 36864, 0),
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
