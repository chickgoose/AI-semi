import unittest

from benchmarks.redred_cluster2_scale240.hybrid_oracle import (
    Admission,
    OracleViolation,
    SUPPORTED_SHARED_BATCH_DEPTHS,
    run_oracle,
)
from benchmarks.redred_cluster2_scale240.oracle_workloads import (
    FROZEN_SEEDS,
    Event,
    Geometry,
    Workload,
    WorkloadSpec,
    default_spec,
    iter_events,
)


def events(rows):
    """Build events from ``(cycle,x,y,polarity)`` with source sequences."""

    sequences = {}
    built = []
    for event_id, (cycle, x, y, polarity) in enumerate(rows):
        key = (x, y)
        sequence = sequences.get(key, 0)
        sequences[key] = sequence + 1
        built.append(Event(event_id, cycle, x, y, polarity, sequence))
    return tuple(built)


def custom_spec(cycles):
    return WorkloadSpec(Geometry(8, 8), Workload.BURST, 0, cycles)


class DirectedOwnershipTest(unittest.TestCase):
    def test_full_primary_same_cycle_lane_load_gives_direct_credit(self) -> None:
        # Row 0 is lane-load eligible at cycle 2. A moves to the open holding
        # lane, leaving B in primary; C must use that direct-primary credit.
        trace = events(((0, 0, 0, 0), (1, 0, 0, 1), (2, 0, 0, 0)))
        result = run_oracle(custom_spec(3), trace)
        self.assertEqual(
            [decision.admission for decision in result.decisions],
            [Admission.PRIMARY, Admission.PRIMARY, Admission.PRIMARY],
        )
        self.assertEqual(result.decisions[0].lane_load_cycle, 2)
        self.assertEqual(result.metrics.spilled, 0)
        self.assertEqual(result.metrics.primary_accepted, 3)
        self.assertEqual(result.metrics.retired, 3)

    def test_older_overflow_promotes_and_new_arrival_spills_behind_it(self) -> None:
        # Keep A held in lane 0. B/C occupy primary, D spills. At cycle 4 A
        # retires, B lane-loads, D promotes, and concurrent E must spill into
        # the just-freed batch slot rather than bypass D into primary.
        trace = events(
            (
                (0, 0, 0, 0),
                (1, 0, 0, 1),
                (2, 0, 0, 0),
                (3, 0, 0, 1),
                (4, 0, 0, 0),
            )
        )

        def ready(cycle, tile, lane):
            del tile
            return lane == 1 or cycle >= 4

        result = run_oracle(custom_spec(5), trace, shared_batch_depth=1, ready=ready)
        self.assertEqual(
            [decision.admission for decision in result.decisions],
            [
                Admission.PRIMARY,
                Admission.PRIMARY,
                Admission.PRIMARY,
                Admission.SHARED,
                Admission.SHARED,
            ],
        )
        self.assertEqual(
            [batch.common_tag for batch in result.batch_admissions], [3, 4]
        )
        self.assertEqual(result.metrics.dropped, 0)
        self.assertEqual(
            [
                decision.event_id
                for decision in result.decisions
                if decision.retire_cycle is not None
            ],
            list(range(5)),
        )
        retire_order = [
            event_id
            for packet in result.row_retirements
            for event_id in packet.event_ids
        ]
        self.assertEqual(retire_order, list(range(5)))

    def test_full_batch_without_head_removal_drops_whole_new_spill(self) -> None:
        trace = events(
            (
                (0, 0, 0, 0),
                (1, 0, 0, 1),
                (2, 0, 0, 0),
                (3, 0, 0, 1),
                (4, 0, 0, 0),
            )
        )

        def stalled_until_drain(cycle, tile, lane):
            del tile, lane
            return cycle >= 5

        result = run_oracle(
            custom_spec(5), trace, shared_batch_depth=1, ready=stalled_until_drain
        )
        self.assertEqual(result.decisions[3].admission, Admission.SHARED)
        self.assertEqual(result.decisions[4].admission, Admission.DROPPED)
        self.assertEqual(result.metrics.spilled, 2)
        self.assertEqual(result.metrics.shared_accepted, 1)
        self.assertEqual(result.metrics.dropped, 1)

    def test_one_overflow_entry_captures_all_sixteen_sources(self) -> None:
        rows = []
        for cycle in range(4):
            for source in range(16):
                rows.append((cycle, source % 4, source // 4, (cycle + source) & 1))
        trace = events(rows)

        def stalled(cycle, tile, lane):
            del tile, lane
            return cycle >= 4

        result = run_oracle(custom_spec(4), trace, shared_batch_depth=2, ready=stalled)
        dense = [
            batch for batch in result.batch_admissions if batch.source_mask == 0xFFFF
        ]
        self.assertEqual(len(dense), 1)
        self.assertEqual(dense[0].common_tag, 3)
        self.assertEqual(dense[0].population, 16)
        self.assertEqual(dense[0].polarity_mask, 0x5555)
        self.assertEqual(len(dense[0].event_ids), 16)
        self.assertEqual(result.metrics.retired, result.metrics.accepted)

    def test_partial_head_mask_is_retained_until_every_source_promotes(self) -> None:
        # Four dense clocks fill primary, then create an 8-source head batch
        # followed by a 16-source tail batch. Once the head drains, rows 2/3
        # of the tail promote first; its remaining rows 0/1 stay at the head
        # for one more cycle rather than allowing the FIFO tail to bypass.
        trace = events(
            tuple(
                (cycle, source % 4, source // 4, (cycle + source) & 1)
                for cycle in range(4)
                for source in range(16)
            )
        )

        def stalled_until_drain(cycle, tile, lane):
            del tile, lane
            return cycle >= 4

        result = run_oracle(
            custom_spec(4), trace, shared_batch_depth=2, ready=stalled_until_drain
        )
        by_cycle = {sample.cycle: sample for sample in result.occupancy}
        self.assertEqual(
            (by_cycle[3].shared_events, by_cycle[3].shared_batches), (24, 2)
        )
        self.assertEqual(
            (by_cycle[4].shared_events, by_cycle[4].shared_batches), (16, 1)
        )
        self.assertEqual(
            (by_cycle[5].shared_events, by_cycle[5].shared_batches), (8, 1)
        )
        self.assertEqual(
            (by_cycle[6].shared_events, by_cycle[6].shared_batches), (0, 0)
        )
        tail = [
            decision
            for decision in result.decisions
            if decision.shared_batch_tag == 3
        ]
        self.assertEqual(
            {decision.lane_load_cycle for decision in tail if decision.y >= 2}, {9}
        )
        self.assertEqual(
            {decision.lane_load_cycle for decision in tail if decision.y < 2}, {10}
        )

    def test_internal_common_tag_and_external_tags_are_distinct_formats(self) -> None:
        # Sources 0 and 1 arrive at different cycles but combine when row 0
        # lane-loads at cycle 2. External tags therefore must differ.
        trace = events(((0, 0, 0, 0), (1, 1, 0, 1)))
        result = run_oracle(custom_spec(2), trace)
        packet = next(
            packet for packet in result.lane_loads if packet.column_mask == 0b0011
        )
        self.assertEqual(packet.column_tags, (0, 1, 0, 0))
        self.assertEqual(packet.polarity_mask, 0b0010)
        self.assertFalse(result.batch_admissions)

    def test_holding_lane_owns_events_and_is_stable_until_handshake(self) -> None:
        trace = events(((0, 0, 0, 1), (0, 1, 0, 0)))

        def ready(cycle, tile, lane):
            del tile
            return lane == 1 or cycle < 3 or cycle >= 6

        result = run_oracle(custom_spec(3), trace, ready=ready)
        packet = next(packet for packet in result.lane_loads if packet.local_row == 0)
        retirement = next(
            packet for packet in result.row_retirements if packet.local_row == 0
        )
        self.assertEqual(packet.cycle, 2)
        self.assertEqual(retirement.retire_cycle, 6)
        held = [
            sample
            for sample in result.held_lane_samples
            if sample.tile_id == packet.tile_id
            and sample.lane == packet.lane
            and 2 <= sample.cycle < 6
        ]
        self.assertEqual(len({sample.payload() for sample in held}), 1)
        self.assertTrue(any(not sample.ready for sample in held))
        self.assertGreaterEqual(result.metrics.stall_stability_checks, 3)
        cycle2 = result.occupancy[2]
        self.assertEqual(cycle2.held_lane_events, 2)
        self.assertEqual(cycle2.total_events, 2)

    def test_new_lane_load_cannot_retire_on_its_load_edge(self) -> None:
        trace = events(((0, 0, 0, 1),))
        result = run_oracle(
            custom_spec(1), trace, ready=lambda cycle, tile, lane: True
        )
        decision = result.decisions[0]
        self.assertEqual(decision.lane_load_cycle, 2)
        self.assertEqual(decision.retire_cycle, 3)
        self.assertEqual(len(result.lane_loads), 1)
        self.assertEqual(len(result.row_retirements), 1)
        self.assertEqual(result.row_retirements[0].load_cycle, 2)
        self.assertEqual(result.row_retirements[0].retire_cycle, 3)


class ModelInvariantTest(unittest.TestCase):
    def test_all_8x8_workloads_and_frozen_seeds_conserve_and_repeat(self) -> None:
        for workload in Workload:
            for seed in FROZEN_SEEDS:
                with self.subTest(workload=workload, seed=seed):
                    spec = default_spec(8, 8, workload, seed)
                    first = run_oracle(spec)
                    second = run_oracle(spec)
                    metrics = first.metrics
                    self.assertEqual(first.result_sha256, second.result_sha256)
                    self.assertEqual(
                        metrics.generated,
                        metrics.primary_accepted
                        + metrics.shared_accepted
                        + metrics.dropped,
                    )
                    self.assertEqual(
                        metrics.spilled, metrics.shared_accepted + metrics.dropped
                    )
                    self.assertEqual(metrics.accepted, metrics.retired)
                    self.assertEqual(metrics.lane_loaded, metrics.retired)
                    self.assertEqual(metrics.final_occupancy, 0)
                    self.assertEqual(first.status, "PASS_PYTHON_ORACLE_NOT_RTL")

    def test_batch_depth_sweep_preserves_conservation(self) -> None:
        spec = default_spec(8, 8, Workload.SUSTAINED_OVERLOAD, 0)
        accepted = []
        for depth in SUPPORTED_SHARED_BATCH_DEPTHS:
            with self.subTest(depth=depth):
                result = run_oracle(spec, shared_batch_depth=depth)
                self.assertEqual(result.metrics.accepted, result.metrics.retired)
                self.assertEqual(result.metrics.final_occupancy, 0)
                self.assertLessEqual(result.metrics.max_shared_batches_per_leaf, depth)
                accepted.append(result.metrics.accepted)
        self.assertEqual(accepted, sorted(accepted))

    def test_sink_stall_blocks_external_retirement_and_then_drains(self) -> None:
        spec = default_spec(8, 8, Workload.SINK_STALL, 0)
        result = run_oracle(spec)
        middle = range(spec.cycles // 4, (3 * spec.cycles) // 4)
        self.assertFalse(
            any(packet.retire_cycle in middle for packet in result.row_retirements)
        )
        self.assertGreater(result.metrics.stall_stability_checks, 0)
        self.assertGreater(result.metrics.max_held_lane_events_per_leaf, 0)
        self.assertEqual(result.metrics.accepted, result.metrics.retired)

    def test_sustained_overload_is_honestly_lossy_not_a_rate_claim(self) -> None:
        for geometry in ((8, 8), (240, 180)):
            with self.subTest(geometry=geometry):
                result = run_oracle(
                    default_spec(*geometry, Workload.SUSTAINED_OVERLOAD, 0)
                )
                self.assertGreater(result.metrics.dropped, 0)
                self.assertEqual(
                    result.metrics.generated,
                    result.metrics.accepted + result.metrics.dropped,
                )
                self.assertEqual(result.metrics.accepted, result.metrics.retired)
                self.assertEqual(result.metrics.final_occupancy, 0)

    def test_240x180_runs_use_sparse_active_tile_state(self) -> None:
        for workload in (Workload.MOVING_HOTSPOT, Workload.BURST, Workload.SINK_STALL):
            with self.subTest(workload=workload):
                spec = default_spec(240, 180, workload, 0)
                result = run_oracle(spec)
                touched_tiles = {
                    spec.geometry.locate(decision.x, decision.y)[0]
                    for decision in result.decisions
                }
                self.assertLessEqual(len(touched_tiles), spec.cycles)
                self.assertLess(len(touched_tiles), spec.geometry.tile_count)
                self.assertEqual(result.metrics.accepted, result.metrics.retired)

    def test_bad_ids_sequences_and_duplicate_cycle_source_fail_closed(self) -> None:
        spec = custom_spec(2)
        with self.assertRaisesRegex(OracleViolation, "event IDs"):
            run_oracle(spec, (Event(1, 0, 0, 0, 0, 0),))
        with self.assertRaisesRegex(OracleViolation, "source_sequence"):
            run_oracle(spec, (Event(0, 0, 0, 0, 0, 1),))
        with self.assertRaisesRegex(OracleViolation, "same source"):
            run_oracle(
                spec,
                (
                    Event(0, 0, 0, 0, 0, 0),
                    Event(1, 0, 0, 0, 1, 1),
                ),
            )

    def test_too_small_drain_bound_fails(self) -> None:
        spec = custom_spec(1)
        trace = events(tuple((0, source % 4, source // 4, 0) for source in range(16)))
        with self.assertRaisesRegex(OracleViolation, "bounded drain"):
            run_oracle(spec, trace, drain_limit=1)


if __name__ == "__main__":
    unittest.main()
