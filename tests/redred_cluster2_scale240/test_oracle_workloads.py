import unittest

from benchmarks.redred_cluster2_scale240.oracle_workloads import (
    FROZEN_SEEDS,
    Geometry,
    SplitMix64,
    Workload,
    default_spec,
    iter_events,
    sink_ready,
    workload_receipt,
)


GOLDEN_SEED0 = {
    (8, 8): {
        Workload.SAME_PIXEL_RETRIGGER: (
            512,
            4,
            "56baa2d7ecded96f2f7822eaf77c808b8f4d5ea36650465304022022f768d127",
        ),
        Workload.ALL16_SIMULTANEOUS: (
            512,
            64,
            "3e4ca39323e8a686794463e172f8e1e07d1f1d83712e6b6255ef622e56944bc3",
        ),
        Workload.ROW_HOTSPOT: (
            4096,
            16,
            "b783989e24836d197d0ac89a82982f1dec2789cb5715213bca9ed74c9388f58b",
        ),
        Workload.MOVING_HOTSPOT: (
            1024,
            4,
            "0ab423b0636bf5f19ecdd93cfd229c83f290a5c3c578d1bf9ad7ecc3c8254734",
        ),
        Workload.BURST: (
            2048,
            64,
            "e833e140789523233c51fcc307043a6808a2683f478b970b319d600a878382e7",
        ),
        Workload.SINK_STALL: (
            4096,
            16,
            "db52ab53408ec6da81a25b3e204b342d56aeb4384b66ad4a1044b92d97db361d",
        ),
        Workload.SUSTAINED_OVERLOAD: (
            16384,
            64,
            "3e9f38f28165fdac8bd94dbe4346ac6a73425aaa01e09b6ef92b048c046ec4f2",
        ),
    },
    (240, 180): {
        Workload.SAME_PIXEL_RETRIGGER: (
            2048,
            8,
            "a317bee6d988116b52efe43d618b3a536fe440d1f50a28b8e66920787ee37694",
        ),
        Workload.ALL16_SIMULTANEOUS: (
            2048,
            128,
            "8483c8b5ea1d7eaf330addc894ae6ca1bfa4aaf9b92018e650b36659a9aca607",
        ),
        Workload.ROW_HOTSPOT: (
            16384,
            32,
            "4c31fc77e1403b5a2db5eb0798ac710753b416d2111246ab9ef6e0dad8d14b12",
        ),
        Workload.MOVING_HOTSPOT: (
            2048,
            4,
            "947c87a57b55477ab790f46f3d34cfb53624394de6d6c02f555501fba9184f6d",
        ),
        Workload.BURST: (
            8192,
            128,
            "64f5bfe324752fb7721b670adeef2d28cc46519facaeda73f350c378842efed5",
        ),
        Workload.SINK_STALL: (
            16384,
            32,
            "d061e955adb496ddd519ff2b003a2e57fc73b57c0cb84b9d335e3ec10a03fee2",
        ),
        Workload.SUSTAINED_OVERLOAD: (
            65536,
            128,
            "9cb9413344e1041dcbcac373c87e71afc7cb67fabd360e96e109902d9874bd17",
        ),
    },
}


class GeometryAndPrngTest(unittest.TestCase):
    def test_frozen_geometries(self) -> None:
        small = Geometry(8, 8)
        scale = Geometry(240, 180)
        self.assertEqual(
            (small.tile_cols, small.tile_rows, small.tile_count), (2, 2, 4)
        )
        self.assertEqual(
            (scale.tile_cols, scale.tile_rows, scale.tile_count), (60, 45, 2700)
        )
        self.assertEqual(scale.locate(239, 179), (2699, 15))
        self.assertEqual(scale.tile_origin(2699), (236, 176))

    def test_geometry_rejects_nonintegral_tiles_and_bad_types(self) -> None:
        for value in ((7, 8), (240, 181), (0, 8)):
            with self.subTest(value=value), self.assertRaises(ValueError):
                Geometry(*value)
        with self.assertRaises(TypeError):
            Geometry(True, 8)

    def test_splitmix64_and_seeds_are_frozen(self) -> None:
        self.assertEqual(
            FROZEN_SEEDS,
            (0, 0x0123456789ABCDEF, 0xD1B54A32D192ED03, 0xFEDCBA9876543210),
        )
        rng = SplitMix64(0)
        self.assertEqual(
            [rng.next_u64() for _ in range(4)],
            [
                0xE220A8397B1DCDAF,
                0x6E789E6AA1B965F4,
                0x06C45D188009454F,
                0xF88BB8A8724C81EC,
            ],
        )


class WorkloadGenerationTest(unittest.TestCase):
    def test_seed0_receipts_are_frozen_at_both_geometries(self) -> None:
        for geometry, expected_by_workload in GOLDEN_SEED0.items():
            for workload, (generated, peak, digest) in expected_by_workload.items():
                with self.subTest(geometry=geometry, workload=workload):
                    receipt = workload_receipt(
                        default_spec(*geometry, workload, FROZEN_SEEDS[0])
                    )
                    self.assertEqual(receipt["generated"], generated)
                    self.assertEqual(receipt["peak_events_per_cycle"], peak)
                    self.assertEqual(receipt["events_sha256"], digest)
                    self.assertEqual(receipt["topology_fields"], [])
                    self.assertIsNone(receipt["candidate_id"])
                    self.assertEqual(receipt["rtl_status"], "NOT_RUN")

    def test_every_8x8_trace_is_repeatable_for_every_frozen_seed(self) -> None:
        for workload in Workload:
            for seed in FROZEN_SEEDS:
                with self.subTest(workload=workload, seed=seed):
                    spec = default_spec(8, 8, workload, seed)
                    first = workload_receipt(spec)
                    second = workload_receipt(spec)
                    self.assertEqual(first, second)

    def test_source_sequences_and_cycle_source_uniqueness(self) -> None:
        for geometry in ((8, 8), (240, 180)):
            for workload in Workload:
                with self.subTest(geometry=geometry, workload=workload):
                    sequences = {}
                    seen = set()
                    previous_cycle = -1
                    for event in iter_events(default_spec(*geometry, workload, 0)):
                        if event.occurrence_cycle != previous_cycle:
                            previous_cycle = event.occurrence_cycle
                            seen.clear()
                        key = (event.x, event.y)
                        self.assertNotIn(key, seen)
                        seen.add(key)
                        self.assertEqual(event.source_sequence, sequences.get(key, 0))
                        sequences[key] = event.source_sequence + 1

    def test_all16_workload_really_offers_whole_leaves_atomically(self) -> None:
        for geometry in ((8, 8), (240, 180)):
            spec = default_spec(*geometry, Workload.ALL16_SIMULTANEOUS, 0)
            by_cycle_tile = {}
            for event in iter_events(spec):
                tile, source = spec.geometry.locate(event.x, event.y)
                by_cycle_tile.setdefault((event.occurrence_cycle, tile), set()).add(
                    source
                )
            self.assertTrue(by_cycle_tile)
            self.assertTrue(
                all(sources == set(range(16)) for sources in by_cycle_tile.values())
            )

    def test_same_pixel_retrigger_has_sixteen_on_then_sixteen_off(self) -> None:
        spec = default_spec(8, 8, Workload.SAME_PIXEL_RETRIGGER, 0)
        cycles = {event.occurrence_cycle for event in iter_events(spec)}
        for epoch in range(0, spec.cycles, 32):
            self.assertTrue(all(cycle in cycles for cycle in range(epoch, epoch + 16)))
            self.assertTrue(
                all(cycle not in cycles for cycle in range(epoch + 16, epoch + 32))
            )

    def test_moving_hotspot_spans_scale_tiles_without_hierarchy_metadata(self) -> None:
        spec = default_spec(240, 180, Workload.MOVING_HOTSPOT, 0)
        receipt = workload_receipt(spec)
        self.assertEqual(receipt["unique_tiles"], 64)
        self.assertEqual(receipt["topology_fields"], [])
        self.assertGreater(receipt["unique_pixels"], 16)

    def test_sink_stall_schedule_is_frozen_and_recovers_for_drain(self) -> None:
        spec = default_spec(8, 8, Workload.SINK_STALL, 0)
        self.assertTrue(sink_ready(spec, 63, 0))
        self.assertFalse(sink_ready(spec, 64, 0))
        self.assertFalse(sink_ready(spec, 191, 0))
        self.assertTrue(sink_ready(spec, 192, 0))
        self.assertTrue(sink_ready(spec, spec.cycles, 0))


if __name__ == "__main__":
    unittest.main()
