from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.scale240_hierarchy_model.hierarchy_model import (
    HierarchyCycleModel,
    HierarchyTopology,
    LeafRowPacket,
    PacketEnvelope,
    RESULT_STATUS,
    make_sparse_schedule,
    run_named_scenario,
    run_schedule,
)


ROOT = Path(__file__).resolve().parents[2]


def packet_for(
    topology: HierarchyTopology,
    stream: str,
    packet_id: int,
    *,
    offered_cycle: int = 0,
) -> PacketEnvelope:
    return PacketEnvelope(
        packet_id=packet_id,
        source_sequence=0,
        offered_cycle=offered_cycle,
        source_stream_id=stream,
        payload=LeafRowPacket(
            tile_id=topology.stream_tile_ids[stream],
            local_row=packet_id & 3,
            column_mask=0b1011,
            polarity_mask=0b1001,
            column_tags=(packet_id, packet_id ^ 3, 0, packet_id ^ 5),
        ),
        event_ids=(packet_id * 3, packet_id * 3 + 1, None, packet_id * 3 + 2),
    )


class PublicPacketContractTest(unittest.TestCase):
    def test_selected_columns_expand_and_inactive_fields_are_zero(self) -> None:
        packet = LeafRowPacket(61, 3, 0b1011, 0b1001, (7, 8, 0, 9))
        self.assertEqual(packet.event_count, 3)

        with self.assertRaises(ValueError):
            LeafRowPacket(0, 0, 0, 0, (0, 0, 0, 0))
        with self.assertRaises(ValueError):
            LeafRowPacket(0, 0, 1, 2, (1, 0, 0, 0))
        with self.assertRaises(ValueError):
            LeafRowPacket(0, 0, 1, 0, (1, 2, 0, 0))

    def test_transport_identity_is_not_in_the_wire_payload(self) -> None:
        topology = HierarchyTopology.wrapper_8x8()
        first = packet_for(topology, topology.leaf_stream_ids[0], 4)
        second = packet_for(topology, topology.leaf_stream_ids[1], 5)
        self.assertNotEqual(first.packet_id, second.packet_id)
        self.assertEqual(
            set(LeafRowPacket.__dataclass_fields__),
            {"tile_id", "local_row", "column_mask", "polarity_mask", "column_tags"},
        )


class ExactWrapperCycleTest(unittest.TestCase):
    def setUp(self) -> None:
        self.topology = HierarchyTopology.wrapper_8x8()

    def test_exact_8x8_shape_and_padding_for_both_fanins(self) -> None:
        for fan_in, inactive in ((8, 0), (12, 4)):
            topology = HierarchyTopology.wrapper_8x8(fan_in)
            with self.subTest(fan_in=fan_in):
                self.assertEqual(topology.stage_count, 1)
                self.assertEqual(topology.node_count, 1)
                self.assertEqual(len(topology.leaf_stream_ids), 8)
                self.assertEqual(
                    tuple(topology.stream_tile_ids[stream]
                          for stream in topology.leaf_stream_ids),
                    (0, 0, 1, 1, 60, 60, 61, 61),
                )
                ports = topology.stages[0][0].input_stream_ids
                self.assertEqual(ports[:8], topology.leaf_stream_ids)
                self.assertEqual(ports[8:], (None,) * inactive)

    def test_registered_credit_rr_and_independent_ready_propagation(self) -> None:
        model = HierarchyCycleModel(self.topology)
        for packet_id, stream in enumerate(self.topology.leaf_stream_ids):
            model.offer(packet_for(self.topology, stream, packet_id))

        first = model.step((False, False))
        second = model.step((False, False))
        self.assertEqual(first.leaf_ready_streams, self.topology.leaf_stream_ids[0:2])
        self.assertEqual(second.leaf_ready_streams, self.topology.leaf_stream_ids[2:4])

        # Both output FIFOs are full. Even a simultaneous root pop supplies no
        # combinational input credit on this edge.
        pop_full = model.step((True, True))
        self.assertEqual(pop_full.leaf_ready_streams, ())
        self.assertEqual(
            tuple(packet.packet_id for packet in pop_full.root_deliveries), (0, 1)
        )

        refill = model.step((True, False))
        self.assertEqual(refill.leaf_ready_streams, self.topology.leaf_stream_ids[4:6])
        held_lane1 = refill.root_outputs[1]
        self.assertIsNotNone(held_lane1)

        # Lane 0 recovered credit; lane 1 remained full. Only one input can
        # propagate ready and lane 1's head stays bit-for-bit stable.
        independent = model.step((True, False))
        self.assertEqual(independent.leaf_ready_streams,
                         (self.topology.leaf_stream_ids[6],))
        self.assertEqual(independent.root_outputs[1], held_lane1)

        for _ in range(32):
            if model.idle():
                break
            model.step((True, True))
        result = model.result(stimulus_cycles=1, drain_bound=32)
        self.assertEqual(result["conservation"]["root_delivered_packets"], 8)
        self.assertGreater(result["checks"]["stall_stability_comparisons"], 0)


class EndToEndHierarchyTest(unittest.TestCase):
    def assert_common_receipt(
        self, result: dict[str, object], expected_packets: int, expected_events: int
    ) -> None:
        conservation = result["conservation"]
        self.assertEqual(result["status"], RESULT_STATUS)
        self.assertEqual(result["claim_scope"]["rtl_status"], "NOT_EVALUATED")
        self.assertEqual(conservation["offered_packets"], expected_packets)
        self.assertEqual(conservation["leaf_admitted_packets"], expected_packets)
        self.assertEqual(conservation["root_delivered_packets"], expected_packets)
        self.assertEqual(conservation["offered_events"], expected_events)
        self.assertEqual(conservation["root_delivered_events"], expected_events)
        self.assertTrue(conservation["opaque_payload_integrity"])
        ordering = result["ordering"]
        self.assertTrue(ordering["per_physical_stream_fifo_order_verified"])
        self.assertFalse(ordering["root_total_order_guaranteed"])
        expected_transfers = expected_packets * (result["topology"]["stage_count"] + 1)
        self.assertEqual(ordering["physical_stream_transfer_checks"], expected_transfers)
        for level in result["per_level_occupancy"]:
            self.assertLessEqual(level["maximum_resident_packets"],
                                 level["capacity_packets"])
            self.assertLessEqual(level["maximum_single_node_packets"], 4)
            self.assertGreater(level["maximum_resident_packets"], 0)
        self.assertLessEqual(result["cycles"]["drain_cycles"],
                             result["cycles"]["drain_bound"])

    def test_8x8_conservation_latency_stalls_and_bounded_drain(self) -> None:
        for fan_in in (8, 12):
            result = run_named_scenario("8x8", fan_in)
            with self.subTest(fan_in=fan_in):
                self.assert_common_receipt(result, 128, 288)
                self.assertEqual(result["topology"]["leaf_stream_count"], 8)
                self.assertEqual(result["topology"]["fan_in"], fan_in)
                self.assertEqual(
                    result["topology"]["inactive_padding_per_stage"],
                    [fan_in - 8],
                )
                self.assertGreater(
                    result["leaf_backpressure"]["blocked_stream_cycles"], 0
                )
                self.assertGreater(
                    result["root"]["end_to_end_latency_cycles"]["maximum"], 1
                )

    def test_full_scale_both_fanins_padding_and_sparse_stress(self) -> None:
        expected = {
            8: (
                [675, 169, 43, 11, 3, 1],
                [0, 2, 6, 2, 2, 2],
                [128, 128, 128, 44, 12, 4],
                902,
            ),
            12: (
                [450, 75, 13, 3, 1],
                [0, 0, 6, 10, 6],
                [128, 128, 52, 12, 4],
                542,
            ),
        }
        for fan_in, (
            stage_nodes,
            padding,
            maximum_occupancy,
            node_count,
        ) in expected.items():
            topology = HierarchyTopology.scale240(fan_in)
            self.assertEqual(len(topology.leaf_stream_ids), 5_400)
            self.assertEqual([len(stage) for stage in topology.stages], stage_nodes)
            self.assertEqual(topology.node_count, node_count)

            result = run_named_scenario("240x180", fan_in)
            with self.subTest(fan_in=fan_in):
                self.assert_common_receipt(result, 1_024, 2_304)
                self.assertEqual(result["topology"]["fan_in"], fan_in)
                self.assertEqual(result["topology"]["inactive_padding_per_stage"],
                                 padding)
                self.assertEqual(
                    [
                        level["maximum_resident_packets"]
                        for level in result["per_level_occupancy"]
                    ],
                    maximum_occupancy,
                )
                self.assertGreater(
                    result["checks"]["inactive_padding_port_cycle_checks"], 0
                )
                self.assertEqual(
                    result["leaf_backpressure"]["offered_leaf_stream_count"], 32
                )
                self.assertLess(
                    result["leaf_backpressure"]["offered_stream_fraction"], 0.01
                )
                self.assertGreater(
                    result["leaf_backpressure"]["blocked_stream_cycles"], 0
                )
                self.assertGreater(
                    result["leaf_backpressure"]["stalled_leaf_stream_count"], 0
                )
                self.assertGreater(result["checks"]["stall_stability_comparisons"], 0)
                self.assertGreater(result["root"]["stalled_valid_cycles_per_lane"][0], 0)
                self.assertGreater(result["root"]["stalled_valid_cycles_per_lane"][1], 0)
                self.assertEqual(
                    result["root"]["ready_pattern"],
                    "INDEPENDENT_DUAL_LANE_BURSTY",
                )
                self.assertGreater(
                    result["ordering"]["cross_lane_source_sequence_inversions"], 0
                )
                self.assertFalse(
                    result["ordering"][
                        "origin_stream_order_preserved_across_root_lanes"
                    ]
                )
                self.assertLessEqual(
                    result["root"]["throughput_packets_per_cycle"], 2.0
                )

    def test_full_scale_single_packet_latency_matches_registered_stages(self) -> None:
        for fan_in, expected_latency in ((8, 6), (12, 5)):
            topology = HierarchyTopology.scale240(fan_in)
            stream = topology.leaf_stream_ids[-1]
            schedule = {0: (packet_for(topology, stream, 0),)}
            result = run_schedule(
                topology,
                schedule,
                stimulus_cycles=1,
                root_ready=lambda _cycle: (True, True),
                root_ready_name="ALWAYS_READY",
            )
            with self.subTest(fan_in=fan_in):
                self.assertEqual(
                    result["root"]["post_leaf_admission_latency_cycles"],
                    {
                        "minimum": expected_latency,
                        "p50": expected_latency,
                        "p95": expected_latency,
                        "maximum": expected_latency,
                    },
                )

    def test_repeat_run_is_deterministic(self) -> None:
        for fan_in in (8, 12):
            self.assertEqual(
                run_named_scenario("8x8", fan_in),
                run_named_scenario("8x8", fan_in),
            )


class CliStatusTest(unittest.TestCase):
    def test_cli_is_machine_readable_and_explicitly_not_rtl(self) -> None:
        completed = subprocess.run(
            [
                sys.executable,
                "-B",
                "-m",
                "tests.scale240_hierarchy_model.run_model",
                "--geometry",
                "8x8",
                "--fan-in",
                "all",
            ],
            cwd=ROOT,
            check=True,
            text=True,
            capture_output=True,
        )
        report = json.loads(completed.stdout)
        self.assertEqual(report["status"], RESULT_STATUS)
        self.assertEqual(report["classification"], "PYTHON_REFERENCE_MODEL_ONLY")
        self.assertEqual(report["rtl_status"], "NOT_EVALUATED")
        self.assertEqual(report["physical_status"], "NOT_EVALUATED")
        self.assertEqual(report["fan_ins"], [8, 12])
        self.assertEqual(report["scenario_count"], 2)

    def test_cli_output_file_is_deterministic(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            first = Path(temporary) / "first.json"
            second = Path(temporary) / "second.json"
            for output in (first, second):
                subprocess.run(
                    [
                        sys.executable,
                        "-B",
                        "-m",
                        "tests.scale240_hierarchy_model.run_model",
                        "--geometry",
                        "8x8",
                        "--fan-in",
                        "12",
                        "--output",
                        str(output),
                    ],
                    cwd=ROOT,
                    check=True,
                )
            self.assertEqual(first.read_bytes(), second.read_bytes())


if __name__ == "__main__":
    unittest.main(verbosity=2)
