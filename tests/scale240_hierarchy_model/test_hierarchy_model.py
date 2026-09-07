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

    def test_exact_8x8_shape(self) -> None:
        self.assertEqual(self.topology.stage_count, 1)
        self.assertEqual(self.topology.node_count, 1)
        self.assertEqual(len(self.topology.leaf_stream_ids), 8)
        self.assertEqual(
            tuple(self.topology.stream_tile_ids[stream]
                  for stream in self.topology.leaf_stream_ids),
            (0, 0, 1, 1, 60, 60, 61, 61),
        )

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
    def test_8x8_conservation_latency_stalls_and_bounded_drain(self) -> None:
        result = run_named_scenario("8x8")
        self.assertEqual(result["status"], RESULT_STATUS)
        self.assertEqual(result["claim_scope"]["rtl_status"], "NOT_EVALUATED")
        self.assertEqual(result["topology"]["leaf_stream_count"], 8)
        self.assertEqual(result["conservation"]["offered_packets"], 128)
        self.assertEqual(result["conservation"]["offered_events"], 288)
        self.assertEqual(result["conservation"]["offered_packets"],
                         result["conservation"]["root_delivered_packets"])
        self.assertGreater(result["leaf_backpressure"]["blocked_stream_cycles"], 0)
        self.assertGreater(result["root"]["end_to_end_latency_cycles"]["maximum"], 1)
        self.assertLessEqual(result["cycles"]["drain_cycles"],
                             result["cycles"]["drain_bound"])

    def test_full_scale_fanin8_topology_with_sparse_traffic(self) -> None:
        topology = HierarchyTopology.scale240()
        self.assertEqual(len(topology.leaf_stream_ids), 5_400)
        self.assertEqual(topology.stage_count, 6)
        self.assertEqual([len(stage) for stage in topology.stages],
                         [675, 169, 43, 11, 3, 1])
        self.assertEqual(topology.node_count, 902)

        result = run_named_scenario("240x180")
        conservation = result["conservation"]
        self.assertEqual(conservation["offered_packets"], 1_024)
        self.assertEqual(conservation["offered_events"], 2_304)
        self.assertEqual(conservation["offered_packets"],
                         conservation["leaf_admitted_packets"])
        self.assertEqual(conservation["offered_packets"],
                         conservation["root_delivered_packets"])
        self.assertEqual(conservation["offered_events"],
                         conservation["root_delivered_events"])
        self.assertTrue(conservation["opaque_payload_integrity"])
        self.assertEqual(result["leaf_backpressure"]["offered_leaf_stream_count"], 32)
        self.assertLess(result["leaf_backpressure"]["offered_stream_fraction"], 0.01)
        self.assertGreater(result["leaf_backpressure"]["blocked_stream_cycles"], 0)
        self.assertGreater(result["leaf_backpressure"]["stalled_leaf_stream_count"], 0)
        self.assertGreater(result["checks"]["stall_stability_comparisons"], 0)
        self.assertGreaterEqual(
            result["root"]["post_leaf_admission_latency_cycles"]["minimum"], 6
        )
        self.assertLessEqual(result["root"]["throughput_packets_per_cycle"], 2.0)
        self.assertLessEqual(result["cycles"]["drain_cycles"],
                             result["cycles"]["drain_bound"])

    def test_full_scale_single_packet_latency_equals_six_registered_stages(self) -> None:
        topology = HierarchyTopology.scale240()
        stream = topology.leaf_stream_ids[-1]
        schedule = {0: (packet_for(topology, stream, 0),)}
        result = run_schedule(
            topology,
            schedule,
            stimulus_cycles=1,
            root_ready=lambda _cycle: (True, True),
        )
        self.assertEqual(
            result["root"]["post_leaf_admission_latency_cycles"],
            {"minimum": 6, "p50": 6, "p95": 6, "maximum": 6},
        )

    def test_repeat_run_is_deterministic(self) -> None:
        self.assertEqual(run_named_scenario("8x8"), run_named_scenario("8x8"))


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
                        "--output",
                        str(output),
                    ],
                    cwd=ROOT,
                    check=True,
                )
            self.assertEqual(first.read_bytes(), second.read_bytes())


if __name__ == "__main__":
    unittest.main(verbosity=2)
