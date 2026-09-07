from __future__ import annotations

import hashlib
import tempfile
import unittest
from collections import deque
from pathlib import Path

from benchmarks.redred_cluster2_scale240.uzh_adapter import (
    AdapterConfig,
    UZHAdapterError,
)
from benchmarks.redred_cluster2_scale240_uzh_assay.assay import (
    AssayConfig,
    AssayError,
    LeafArray,
    LeafState,
    Packet,
    canonical_ablation_result_json,
    canonical_result_json,
    run_ablation_comparison,
    run_assay,
)
from tests.redred_cluster2_scale240_uzh_assay.test_assay import (
    FIXTURE,
    FIXTURE_SHA256,
    event,
    traffic_payload,
)


ROOT = Path(__file__).resolve().parents[2]
FIXTURE_LOCATOR = "tests/redred_cluster2_scale240/fixtures/uzh_events_tiny.txt"
BASELINE_FIXTURE_RESULT_SHA256 = (
    "652ec738bdf019d898d69526ae452c4685d8588f7a53c43b128da41d23922451"
)
BASELINE_FIXTURE_CANONICAL_BYTES_SHA256 = (
    "012122e298d5fdfe2e070e853b1ce16551e80780696bbeccc3a6a68f7b031e65"
)
BASELINE_OVERLOAD_HASHES = {
    "adapter_classification_sha256":
        "cef15020c40d0dd498d8751fdb6374276dd185614e9bbfd3c5f4a917e151364c",
    "representable_trace_sha256":
        "a2b9b9e09d60e639a8f9fd875692d6e440be38538eb5b35c63c77f69a677bd93",
    "root_retirement_sha256":
        "ab66def7d55d80f3650db264c187172a6e50a2dfc69c9cd6ab49b768b5dcdf3d",
    "terminal_disposition_sha256":
        "42f80006135048e71f44c09d1c9cc545015d28cd46649178fef4f790f2051b70",
}


def baseline_rows(
    state: LeafState, ready: tuple[bool, bool]
) -> tuple[int | None, int | None]:
    blocked = {
        packet.row
        for lane, packet in enumerate(state.lanes)
        if packet is not None and not ready[lane]
    }
    requested = [
        any(state.primary[row * 4 + column] for column in range(4))
        and row not in blocked
        for row in range(4)
    ]
    center_idle = not (requested[1] or requested[2])
    periph_idle = not (requested[0] or requested[3])
    steal_to_periph = center_idle and requested[0] and requested[3]
    steal_to_center = periph_idle and requested[1] and requested[2]
    center_pick = (
        (1 if state.center_last_row else 2)
        if requested[1] and requested[2]
        else 1 if requested[1] else 2
    )
    periph_pick = (
        (0 if state.periph_last_row else 3)
        if requested[0] and requested[3]
        else 0 if requested[0] else 3
    )
    lane0 = (
        1 if steal_to_center
        else center_pick if not center_idle
        else 0 if steal_to_periph
        else None
    )
    lane1 = (
        3 if steal_to_periph
        else periph_pick if not periph_idle
        else 2 if steal_to_center
        else None
    )
    return lane0, lane1


class HotPathDifferentialTest(unittest.TestCase):
    def test_tracked_fixture_matches_preoptimization_bytes_and_hashes(self) -> None:
        adapter = AdapterConfig(FIXTURE_LOCATOR, FIXTURE_SHA256, 10_000)
        assay = AssayConfig(10_000, 4)
        reference = run_assay(adapter, assay, _reference_hot_path=True)
        optimized = run_assay(adapter, assay)
        reference_bytes = canonical_result_json(reference)
        optimized_bytes = canonical_result_json(optimized)

        self.assertEqual(optimized_bytes, reference_bytes)
        self.assertEqual(optimized["hashes"], reference["hashes"])
        self.assertEqual(optimized["result_sha256"], BASELINE_FIXTURE_RESULT_SHA256)
        self.assertEqual(
            hashlib.sha256(optimized_bytes).hexdigest(),
            BASELINE_FIXTURE_CANONICAL_BYTES_SHA256,
        )

    def test_synthetic_overload_all_dispositions_match_reference(self) -> None:
        payload = traffic_payload(leaves=8, cycles=24)
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "events.txt"
            source.write_bytes(payload)
            digest = hashlib.sha256(payload).hexdigest()
            adapter = AdapterConfig(source, digest, 10_000)
            assay = AssayConfig(10_000, 4)
            reference = run_assay(
                adapter, assay, _reference_hot_path=True
            )
            optimized = run_assay(adapter, assay)

        self.assertEqual(
            canonical_result_json(optimized), canonical_result_json(reference)
        )
        self.assertEqual(optimized["hashes"], reference["hashes"])
        self.assertEqual(optimized["hashes"], BASELINE_OVERLOAD_HASHES)
        self.assertGreater(
            optimized["leaf"]["counterfactual"][
                "actual_accept_shadow_drop_events"
            ],
            0,
        )
        self.assertGreater(
            optimized["loss"]["LEAF_BATCH_FULL"]["events"], 0
        )
        self.assertGreater(
            optimized["loss"]["HIERARCHY_BACKPRESSURE_LOSS"]["events"], 0
        )

    def test_row_scheduler_all_request_stall_combinations_match_baseline(self) -> None:
        held = event(999, 0, 0, 0)
        lane_choices = (None, 0, 1, 2, 3)
        for request_mask in range(16):
            for center_last in (0, 1):
                for periph_last in (0, 1):
                    for lane0_row in lane_choices:
                        for lane1_row in lane_choices:
                            state = LeafState(
                                center_last_row=center_last,
                                periph_last_row=periph_last,
                            )
                            for row in range(4):
                                if request_mask & (1 << row):
                                    state.primary[row * 4] = deque((held,))
                            state.lanes[0] = (
                                None
                                if lane0_row is None
                                else Packet(0, 0, lane0_row, (held,))
                            )
                            state.lanes[1] = (
                                None
                                if lane1_row is None
                                else Packet(1, 0, lane1_row, (held,))
                            )
                            for ready in (
                                (False, False),
                                (False, True),
                                (True, False),
                                (True, True),
                            ):
                                self.assertEqual(
                                    LeafArray._rows(state, ready),
                                    baseline_rows(state, ready),
                                )

    def test_paired_ablation_bytes_and_hashes_match_reference(self) -> None:
        adapter = AdapterConfig(FIXTURE, FIXTURE_SHA256, 10_000)
        assay = AssayConfig(10_000, 4)
        reference = run_ablation_comparison(
            adapter, assay, _reference_hot_path=True
        )
        optimized = run_ablation_comparison(adapter, assay)

        self.assertEqual(
            canonical_ablation_result_json(optimized),
            canonical_ablation_result_json(reference),
        )
        for variant_id in optimized["variants"]:
            self.assertEqual(
                optimized["variants"][variant_id]["hashes"],
                reference["variants"][variant_id]["hashes"],
            )

    def test_source_sha_verification_is_not_bypassed(self) -> None:
        with self.assertRaises(UZHAdapterError):
            run_assay(
                AdapterConfig(FIXTURE, "0" * 64, 10_000),
                AssayConfig(10_000, 4),
            )

    def test_incremental_resident_count_keeps_full_state_audits(self) -> None:
        leaf = LeafArray(AssayConfig(10_000, 4), direct_sink=True)
        first = event(0, 0, 0, 0)
        leaf.step(0, {}, {0: [first]})
        self.assertEqual(leaf.resident_events(), leaf.scanned_resident_events())

        leaf.states[0].primary[1].append(event(1, 1, 0, 1))
        with self.assertRaises(AssayError):
            leaf.step(1, {}, {})


if __name__ == "__main__":
    unittest.main()
