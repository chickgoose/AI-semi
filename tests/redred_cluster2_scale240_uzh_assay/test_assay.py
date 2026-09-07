from __future__ import annotations

import copy
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from collections import deque
from dataclasses import replace
from pathlib import Path

from benchmarks.redred_cluster2_scale240.uzh_adapter import (
    AdaptedEvent,
    AdapterConfig,
    canonical_json_bytes,
)
from benchmarks.redred_cluster2_scale240_uzh_assay.assay import (
    AssayConfig,
    AssayError,
    Batch,
    EventDrivenAssay,
    LeafArray,
    LeafState,
    MergeHierarchy,
    Packet,
    SUPPORTED_CLOCK_PERIODS_PS,
    SUPPORTED_OV_DEPTHS,
    build_matrix_manifest,
    canonical_result_json,
    run_assay,
    validate_result,
)


ROOT = Path(__file__).resolve().parents[2]
FIXTURE = (
    ROOT
    / "tests"
    / "redred_cluster2_scale240"
    / "fixtures"
    / "uzh_events_tiny.txt"
)
FIXTURE_SHA256 = "37fa0af0cfc98f41b24fd281b5eddc9daa7eae7c9fde7a83d34567c354612015"


def event(event_id: int, cycle: int, tile: int, source: int) -> AdaptedEvent:
    x = (tile % 60) * 4 + source % 4
    y = (tile // 60) * 4 + source // 4
    return AdaptedEvent(
        source_event_id=event_id,
        selected_event_id=event_id,
        model_event_id=event_id,
        timestamp_text="0.000000000",
        timestamp_ps=cycle * 10_000,
        absolute_cycle=cycle,
        occurrence_cycle=cycle,
        x=x,
        y=y,
        polarity=event_id & 1,
        tile_x=tile % 60,
        tile_y=tile // 60,
        tile_id=tile,
        local_x=source % 4,
        local_y=source // 4,
        source=source,
        tag=cycle & 0xFFFF,
        disposition="REPRESENTABLE",
        collides_with_source_event_id=None,
    )


def traffic_payload(*, leaves: int, cycles: int) -> bytes:
    lines = []
    for cycle in range(cycles):
        timestamp = f"0.{cycle * 10:09d}"
        for tile in range(leaves):
            for source in range(16):
                x = (tile % 60) * 4 + source % 4
                y = (tile // 60) * 4 + source // 4
                lines.append(
                    f"{timestamp} {x} {y} {(cycle + tile + source) & 1}\n"
                )
    return "".join(lines).encode("ascii")


def run_payload(payload: bytes, depth: int) -> dict[str, object]:
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "events.txt"
        path.write_bytes(payload)
        digest = hashlib.sha256(payload).hexdigest()
        return run_assay(
            AdapterConfig(path, digest, 10_000),
            AssayConfig(10_000, depth),
        )


class FrozenManifestAndSchemaTest(unittest.TestCase):
    def test_matrix_is_exact_and_preregistered_hold_is_explicit(self) -> None:
        manifest = build_matrix_manifest("caller/events.txt", "0" * 64)
        expected = [
            (clock, depth)
            for clock in SUPPORTED_CLOCK_PERIODS_PS
            for depth in SUPPORTED_OV_DEPTHS
        ]
        observed = [
            (case["clock_period_ps"], case["ov_depth_batches"])
            for case in manifest["cases"]
        ]
        self.assertEqual(observed, expected)
        self.assertEqual(manifest["case_count"], 12)
        self.assertEqual(
            manifest["authorization"]["full_59_8s_trace"],
            "HOLD_SUPERVISOR_DECISION_NOT_RUN",
        )
        digest = manifest.pop("manifest_sha256")
        self.assertEqual(
            digest, hashlib.sha256(canonical_json_bytes(manifest)).hexdigest()
        )

    def test_loss_schema_has_three_disjoint_named_causes(self) -> None:
        schema_path = (
            ROOT
            / "benchmarks"
            / "redred_cluster2_scale240_uzh_assay"
            / "loss_accounting.schema.json"
        )
        schema = json.loads(schema_path.read_text(encoding="ascii"))
        loss = schema["properties"]["loss"]
        self.assertEqual(
            set(loss["required"]),
            {
                "INPUT_REPRESENTATION_COLLISION",
                "LEAF_BATCH_FULL",
                "HIERARCHY_BACKPRESSURE_LOSS",
            },
        )
        self.assertFalse(loss["additionalProperties"])
        self.assertEqual(
            schema["properties"]["counts"]["properties"][
                "hierarchy_transport_loss_events"
            ]["const"],
            0,
        )

    def test_config_and_manifest_reject_unfrozen_values(self) -> None:
        for clock in (1, 9_999, True):
            with self.subTest(clock=clock), self.assertRaises(AssayError):
                AssayConfig(clock, 2)  # type: ignore[arg-type]
        for depth in (1, 16, True):
            with self.subTest(depth=depth), self.assertRaises(AssayError):
                AssayConfig(10_000, depth)  # type: ignore[arg-type]
        with self.assertRaises(AssayError):
            build_matrix_manifest("events.txt", "A" * 64)


class IntegratedLeafContractTest(unittest.TestCase):
    def test_full_primary_pop_gives_direct_credit(self) -> None:
        leaf = LeafArray(AssayConfig(10_000, 2), direct_sink=True)
        state = LeafState()
        a, b, c = (event(index, index, 0, 0) for index in range(3))
        held = event(99, 0, 0, 0)
        state.primary[0] = deque((a, b))
        state.lanes[1] = Packet(99, 0, 0, (held,))
        leaf.states[0] = state
        leaf.nonempty.add(0)

        admission = leaf.step(2, {}, {0: [c]})

        self.assertTrue(admission[c.model_event_id])
        self.assertEqual([row.source_event_id for row in state.primary[0]], [1, 2])
        self.assertEqual(
            [row.source_event_id for row in state.lanes[1].events], [0]
        )
        self.assertEqual(len(state.overflow), 0)

    def test_older_overflow_promotes_before_new_arrival_spills(self) -> None:
        leaf = LeafArray(AssayConfig(10_000, 2), direct_sink=True)
        state = LeafState()
        a, b, old, fresh = (event(index, index, 0, 0) for index in range(4))
        held = event(99, 0, 0, 0)
        state.primary[0] = deque((a, b))
        state.overflow.append(Batch(1, 1, {0: old}))
        state.lanes[1] = Packet(99, 0, 0, (held,))
        leaf.states[0] = state
        leaf.nonempty.add(0)

        admission = leaf.step(3, {}, {0: [fresh]})

        self.assertTrue(admission[fresh.model_event_id])
        self.assertEqual([row.source_event_id for row in state.primary[0]], [1, 2])
        self.assertEqual(len(state.overflow), 1)
        self.assertEqual(
            state.overflow[0].events[0].source_event_id, fresh.source_event_id
        )
        self.assertEqual(leaf.primary_accepted, 0)
        self.assertEqual(leaf.overflow_accepted, 1)

    def test_external_row_packet_preserves_independent_column_tags(self) -> None:
        leaf = LeafArray(AssayConfig(10_000, 2), direct_sink=True)
        state = LeafState()
        first = event(0, 10, 0, 0)
        second = event(1, 23, 0, 1)
        state.primary[0].append(first)
        state.primary[1].append(second)
        leaf.states[0] = state
        leaf.nonempty.add(0)

        leaf.step(24, {}, {})

        packet = state.lanes[1]
        self.assertIsNotNone(packet)
        self.assertEqual([row.tag for row in packet.events], [10, 23])
        self.assertEqual([row.polarity for row in packet.events], [0, 1])
        self.assertNotEqual(packet.events[0].tag, packet.events[1].tag)

    def test_mixed_internal_batch_tags_fail_closed(self) -> None:
        leaf = LeafArray(AssayConfig(10_000, 2), direct_sink=True)
        first = event(0, 0, 0, 0)
        second = replace(event(1, 0, 0, 1), tag=1)
        with self.assertRaises(AssayError):
            leaf.step(0, {}, {0: [first, second]})


class AssayFixtureAndAdversarialTest(unittest.TestCase):
    maxDiff = None

    def test_tiny_fixture_all_twelve_cases_and_collision_partition(self) -> None:
        self.assertEqual(hashlib.sha256(FIXTURE.read_bytes()).hexdigest(), FIXTURE_SHA256)
        expected = {
            10_000: (7, 2, 5, 3, 11),
            20_000: (7, 3, 4, 2, 10),
            100_000: (7, 3, 4, 1, 10),
            1_000_000: (7, 3, 4, 1, 10),
        }
        for clock in SUPPORTED_CLOCK_PERIODS_PS:
            for depth in SUPPORTED_OV_DEPTHS:
                with self.subTest(clock=clock, depth=depth):
                    result = run_assay(
                        AdapterConfig(FIXTURE, FIXTURE_SHA256, clock),
                        AssayConfig(clock, depth),
                    )
                    counts = result["counts"]
                    source, collision, representable, arrival_cycles, stepped = expected[clock]
                    self.assertEqual(counts["source_occurrences"], source)
                    self.assertEqual(counts["input_representation_collisions"], collision)
                    self.assertEqual(counts["representable_events"], representable)
                    self.assertEqual(counts["actual_leaf_accepted_events"], representable)
                    self.assertEqual(counts["root_retired_events"], representable)
                    self.assertEqual(result["event_driven"]["arrival_cycles"], arrival_cycles)
                    self.assertEqual(result["event_driven"]["cycles_stepped"], stepped)
                    self.assertEqual(
                        result["loss"]["INPUT_REPRESENTATION_COLLISION"]["events"],
                        collision,
                    )
                    self.assertEqual(result["loss"]["LEAF_BATCH_FULL"]["events"], 0)
                    self.assertEqual(
                        result["loss"]["HIERARCHY_BACKPRESSURE_LOSS"]["events"], 0
                    )
                    self.assertTrue(result["conservation"]["all_verified"])
                    self.assertEqual(
                        result["claims"]["full_59_8s_trace"],
                        "HOLD_SUPERVISOR_DECISION_NOT_RUN",
                    )

    def test_leaf_batch_full_goldens_across_depths(self) -> None:
        payload = traffic_payload(leaves=1, cycles=12)
        expected = {
            2: (144, 48, 6, 3),
            4: (176, 16, 8, 1),
            8: (192, 0, 9, 0),
        }
        for depth, (accepted, dropped, accepted_batches, rejected_batches) in expected.items():
            with self.subTest(depth=depth):
                result = run_payload(payload, depth)
                self.assertEqual(result["counts"]["actual_leaf_accepted_events"], accepted)
                self.assertEqual(result["counts"]["actual_leaf_dropped_events"], dropped)
                self.assertEqual(result["loss"]["LEAF_BATCH_FULL"]["events"], dropped)
                self.assertEqual(
                    result["loss"]["HIERARCHY_BACKPRESSURE_LOSS"]["events"], 0
                )
                actual = result["leaf"]["actual"]
                self.assertEqual(actual["batches_created"], accepted_batches)
                self.assertEqual(actual["batches_rejected"], rejected_batches)
                self.assertEqual(actual["batches_created"], actual["batches_completed"])
                self.assertEqual(
                    actual["overflow_accepted_events"], actual["promoted_events"]
                )
                self.assertLessEqual(actual["max_overflow_batches_per_leaf"], depth)

    def test_bounded_window_keeps_collision_accounting_and_selection(self) -> None:
        result = run_assay(
            AdapterConfig(
                FIXTURE,
                FIXTURE_SHA256,
                10_000,
                window_start="1.000000004",
                window_end="1.000000020",
            ),
            AssayConfig(10_000, 2),
        )
        self.assertEqual(result["counts"]["source_occurrences"], 5)
        self.assertEqual(result["counts"]["input_representation_collisions"], 2)
        self.assertEqual(result["counts"]["representable_events"], 3)
        self.assertEqual(result["counts"]["root_retired_events"], 3)
        self.assertEqual(result["source"]["selection_mode"], "BOUNDED_TIME_WINDOW")
        self.assertEqual(result["source"]["window_start_inclusive"], "1.000000004")
        self.assertEqual(result["source"]["window_end_exclusive"], "1.000000020")

    def test_hierarchy_backpressure_is_separate_from_leaf_batch_full(self) -> None:
        payload = traffic_payload(leaves=8, cycles=12)
        expected = {
            2: (640, 368, 528, 16),
            4: (896, 128, 512, 0),
            8: (1408, 0, 128, 0),
        }
        for depth, (accepted, leaf_full, hierarchy_loss, divergence) in expected.items():
            with self.subTest(depth=depth):
                result = run_payload(payload, depth)
                counts = result["counts"]
                self.assertEqual(counts["actual_leaf_accepted_events"], accepted)
                self.assertEqual(result["loss"]["LEAF_BATCH_FULL"]["events"], leaf_full)
                self.assertEqual(
                    result["loss"]["HIERARCHY_BACKPRESSURE_LOSS"]["events"],
                    hierarchy_loss,
                )
                self.assertEqual(
                    result["leaf"]["counterfactual"][
                        "actual_accept_shadow_drop_events"
                    ],
                    divergence,
                )
                self.assertEqual(counts["hierarchy_transport_loss_events"], 0)
                self.assertEqual(counts["root_retired_events"], accepted)
                self.assertGreater(result["hierarchy"]["input_blocked_valid_cycles"], 0)
                self.assertGreater(result["hierarchy"]["stall_payload_stability_checks"], 0)
                self.assertEqual(
                    result["leaf"]["actual"]["source_order_lane_load_checks"],
                    accepted,
                )
                self.assertGreater(result["hierarchy"]["fifo_head_identity_checks"], 0)
                self.assertEqual(
                    accepted + leaf_full + hierarchy_loss,
                    counts["representable_events"],
                )
                self.assertEqual(
                    result["rates"]["hierarchy_backpressure_loss_per_representable"],
                    {
                        "numerator": hierarchy_loss,
                        "denominator": counts["representable_events"],
                    },
                )

    def test_result_is_deterministic_and_mutation_fails_closed(self) -> None:
        payload = traffic_payload(leaves=8, cycles=6)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "events.txt"
            path.write_bytes(payload)
            digest = hashlib.sha256(payload).hexdigest()
            adapter = AdapterConfig(path, digest, 10_000)
            assay = AssayConfig(10_000, 4)
            first = run_assay(adapter, assay)
            second = run_assay(adapter, assay)
        self.assertEqual(canonical_result_json(first), canonical_result_json(second))
        self.assertEqual(first["hashes"], second["hashes"])
        altered = copy.deepcopy(first)
        altered["counts"]["hierarchy_transport_loss_events"] = 1
        with self.assertRaises(AssayError):
            validate_result(altered)


class SparseExecutionTest(unittest.TestCase):
    def test_huge_empty_gap_is_jumped_without_dense_history(self) -> None:
        engine = EventDrivenAssay(AssayConfig(10_000, 2))
        engine.feed(event(0, 0, 0, 0))
        engine.feed(event(1, 5_980_000_000, 2699, 15))
        engine.finish()
        metrics = engine.event_driven_metrics()
        self.assertEqual(metrics["cycle_jump_count"], 1)
        self.assertEqual(metrics["empty_cycles_skipped"], 5_979_999_991)
        self.assertEqual(metrics["cycles_stepped"], 18)
        self.assertFalse(metrics["dense_cycle_history_allocated"])
        self.assertEqual(metrics["max_current_cycle_arrivals"], 1)
        self.assertEqual(len(engine.actual.states), 2)
        self.assertLessEqual(len(engine.hierarchy.states), 12)

    def test_resident_queues_are_drained_before_the_jump(self) -> None:
        engine = EventDrivenAssay(AssayConfig(10_000, 2))
        identity = 0
        for tile in range(8):
            for source in range(16):
                engine.feed(event(identity, 0, tile, source))
                identity += 1
        engine.feed(event(identity, 5_980_000_000, 10, 1))
        engine.finish()
        metrics = engine.event_driven_metrics()
        self.assertEqual(metrics["cycle_jump_count"], 1)
        self.assertGreater(metrics["jump_precondition_checks"], 9)
        self.assertLess(metrics["empty_cycles_skipped"], 5_979_999_991)
        self.assertEqual(metrics["max_current_cycle_arrivals"], 128)
        self.assertTrue(metrics["jump_allowed_only_when_all_finite_queues_empty"])

    def test_hierarchy_topology_and_storage_bounds(self) -> None:
        hierarchy = MergeHierarchy()
        self.assertEqual(hierarchy.stage_node_counts, [675, 169, 43, 11, 3, 1])
        self.assertEqual(len(hierarchy.nodes), 902)
        self.assertEqual(len(hierarchy.root_streams), 2)


class CommandLineTest(unittest.TestCase):
    def test_manifest_only_does_not_need_to_open_source(self) -> None:
        command = [
            sys.executable,
            "-m",
            "benchmarks.redred_cluster2_scale240_uzh_assay.run_assay",
            "--events",
            "caller/does-not-need-to-exist.txt",
            "--source-sha256",
            "0" * 64,
            "--manifest-only",
        ]
        completed = subprocess.run(
            command, cwd=ROOT, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE
        )
        manifest = json.loads(completed.stdout)
        self.assertEqual(manifest["case_count"], 12)
        self.assertEqual(
            manifest["authorization"]["full_59_8s_trace"],
            "HOLD_SUPERVISOR_DECISION_NOT_RUN",
        )

    def test_cli_runs_one_case_and_writes_canonical_artifacts(self) -> None:
        relative_fixture = "tests/redred_cluster2_scale240/fixtures/uzh_events_tiny.txt"
        with tempfile.TemporaryDirectory() as directory:
            manifest_path = Path(directory) / "manifest.json"
            result_path = Path(directory) / "result.json"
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
                "--ov-depth",
                "2",
                "--full-file",
                "--manifest-out",
                str(manifest_path),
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
            self.assertEqual(result["counts"]["source_occurrences"], 7)
            self.assertEqual(result["source"]["caller_locator"], relative_fixture)
            self.assertEqual(result["claims"]["rtl"], "NOT_EVALUATED")
            self.assertEqual(json.loads(manifest_path.read_bytes())["case_count"], 12)


if __name__ == "__main__":
    unittest.main()
