#!/usr/bin/env python3
"""Static checks for the sparse full-fabric functional test and runner."""

from __future__ import annotations

from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
TEST_DIR = ROOT / "tests" / "scale240_full_fabric_functional"
TB = TEST_DIR / "scale240_full_fabric_sparse_tb.sv"
RUNNER = TEST_DIR / "run_xcelium_functional.sh"
FILELIST = TEST_DIR / "xcelium_sources.f"
GENERATED = ROOT / "rtl" / "scale240" / "scale240_full_fabric_240x180.sv"
EVIDENCE_DIR = ROOT / "results" / "scale240_full_fabric"
STRICT_RECEIPT = EVIDENCE_DIR / "xcelium_strict_sparse_20260907.receipt.json"
OBSERVABLE_MARKER = (
    "SCALE240_FULL_FABRIC_OBSERVABLE_MULTISET_PASS "
    "EXACT_IDENTITY_UNPROVABLE SCOPE_SPARSE_NO_CYCLE_MODEL"
)


def pixel_from_tile(tile_id: int, row: int, column: int) -> int:
    tile_x = tile_id % 60
    tile_y = tile_id // 60
    return ((tile_y * 4 + row) * 240) + tile_x * 4 + column


def bag_match(preedge, observed):
    remaining = Counter(preedge)
    observed_bag = Counter(observed)
    if any(observed_bag[key] > remaining[key] for key in observed_bag):
        return False, remaining
    remaining.subtract(observed_bag)
    return True, +remaining


def incorrect_admit_then_match(preedge, admitted, observed):
    expanded = Counter(preedge)
    expanded.update(admitted)
    return bag_match(expanded, observed)[0]


class SparseFunctionalStructureTest(unittest.TestCase):
    def test_strict_xcelium_receipt_is_hash_bound_and_scoped(self) -> None:
        receipt = json.loads(STRICT_RECEIPT.read_text(encoding="utf-8"))
        transcript = ROOT / receipt["run"]["transcript"]
        transcript_bytes = transcript.read_bytes()

        self.assertEqual(
            hashlib.sha256(transcript_bytes).hexdigest(),
            receipt["run"]["transcript_sha256"],
        )
        self.assertEqual(len(transcript_bytes), receipt["run"]["transcript_bytes"])
        marker = receipt["run"]["tb_marker"]
        transcript_text = transcript_bytes.decode("utf-8")
        self.assertEqual(transcript_text.count(marker), 1)
        self.assertEqual(receipt["run"]["runner_exit_code"], 0)
        self.assertEqual(
            receipt["counters"]["generated"],
            receipt["counters"]["accepted"] + receipt["counters"]["overrun"],
        )
        self.assertEqual(
            receipt["counters"]["accepted"],
            receipt["counters"]["retired"] + receipt["counters"]["flushed"],
        )
        self.assertTrue(receipt["claim"]["observable_multiset_pass"])
        self.assertEqual(
            receipt["claim"]["exact_identity"], "UNPROVABLE_FROM_WIRE_SIGNATURE"
        )
        for unsupported_claim in (
            "cycle_exact_pass",
            "full_workload_pass",
            "full_uzh_pass",
            "synthesis_pass",
            "ppa_pass",
            "pnr_pass",
        ):
            self.assertFalse(receipt["claim"][unsupported_claim])

        for relative, expected in receipt["source_binding"]["source_sha256"].items():
            self.assertEqual(
                hashlib.sha256((ROOT / relative).read_bytes()).hexdigest(), expected
            )

    def test_preedge_ordering_regression_rejects_alias_phantom(self) -> None:
        signature = (43199, 0x77, 1)
        self.assertTrue(
            incorrect_admit_then_match([], [signature], [signature]),
            "the pre-fix ordering must demonstrate the false-PASS counterexample",
        )
        matched, _remaining = bag_match([], [signature])
        self.assertFalse(
            matched,
            "root observation must be checked before same-edge alias admission",
        )

    def test_two_lane_bag_is_unordered_and_preserves_multiplicity(self) -> None:
        alias = (100, 7, 0)
        other = (43199, 9, 1)
        preedge = [alias, alias, other]
        for lane_order in ([other, alias, alias], [alias, alias, other]):
            matched, remaining = bag_match(preedge, lane_order)
            self.assertTrue(matched)
            self.assertEqual(remaining, Counter())
        matched, _remaining = bag_match([alias], [alias, alias])
        self.assertFalse(matched)

    def test_directed_mapping_and_padding_tail(self) -> None:
        self.assertEqual(pixel_from_tile(0, 0, 0), 0)
        self.assertEqual(pixel_from_tile(1350, 2, 1), 21721)
        self.assertEqual(pixel_from_tile(2699, 3, 0), 43196)
        self.assertEqual(pixel_from_tile(2699, 3, 2), 43198)
        self.assertEqual(pixel_from_tile(2699, 3, 3), 43199)

        # The last leaf is child 3 at L1, then the final real child at each
        # padded upper level: 2699 -> 674 -> 168 -> 42 -> 10 -> 2 -> root 0.
        source = 2699
        path = [source]
        input_lanes = []
        for _level in range(6):
            input_lanes.append((2 * (source % 4), 2 * (source % 4) + 1))
            source //= 4
            path.append(source)
        self.assertEqual(path, [2699, 674, 168, 42, 10, 2, 0])
        self.assertEqual(input_lanes, [(6, 7), (4, 5), (0, 1), (4, 5), (4, 5), (4, 5)])

    def test_tb_is_sparse_and_self_checking(self) -> None:
        source = TB.read_text(encoding="utf-8")
        self.assertIn("module scale240_full_fabric_sparse_tb", source)
        self.assertIn("localparam integer PIXEL_COUNT = SENSOR_WIDTH * SENSOR_HEIGHT", source)
        self.assertIn("task automatic pulse_sparse", source)
        self.assertIn("input integer count", source)
        self.assertIn("(count < 1) || (count > 4)", source)
        self.assertNotRegex(source, r"for\s*\([^;]*pixel[^;]*<\s*PIXEL_COUNT")
        self.assertIn("accepted_o | overrun_o", source)
        self.assertIn("accepted_count + overrun_count", source)
        self.assertIn("root observed bag exceeds pre-edge multiplicity", source)
        self.assertIn("observed_pixel[observed_count] = global_pixel", source)
        self.assertIn("matched_record[drive_index] = match_index", source)
        self.assertLess(source.index("Phase 2: match"), source.index("Phase 3: only after"))
        self.assertIn("identity_alias_count", source)
        self.assertIn("wire_alias_count", source)
        self.assertIn("EXACT_IDENTITY_UNPROVABLE", source)
        self.assertIn("columns == 4'b1101", source)
        self.assertIn("tile_id_value >= 2696", source)
        self.assertIn("dut.level_1_in_valid[168][column_index]", source)
        self.assertIn("dut.level_2_in_valid[42][column_index]", source)
        self.assertIn("dut.level_3_in_valid[10][column_index]", source)
        self.assertIn("dut.level_4_in_valid[2][column_index]", source)
        self.assertIn("dut.level_5_in_valid[0][column_index]", source)
        self.assertIn("previous_output_stall", source)
        self.assertIn("out_ready_i = 2'b10", source)
        self.assertIn("out_ready_i = 2'b01", source)
        self.assertIn("drain_and_check(4096)", source)
        self.assertIn("generated_count != 79", source)
        self.assertIn("packet_count != (retired_count - 2)", source)
        self.assertIn("if (overrun_count == 0)", source)
        self.assertIn("sampled_reset_and_quarantine", source)
        self.assertIn("reset_flushed_count", source)
        self.assertIn("reset_ignored_arrivals != 1", source)
        self.assertIn(OBSERVABLE_MARKER, source)
        self.assertNotIn("EXACT_IDENTITY_PASS", source)
        self.assertEqual(source.count("pulse_sparse(4,"), 6)
        self.assertIn("burst_index < 48", source)

    def test_filelist_and_generated_artifact_policy(self) -> None:
        entries = [
            line
            for line in FILELIST.read_text(encoding="utf-8").splitlines()
            if line and not line.startswith("#")
        ]
        self.assertEqual(
            entries,
            [
                "rtl/scale240/scale240_hybrid_overflow_leaf_4x4.sv",
                "rtl/scale240/scale240_merge2.sv",
                "tests/scale240_full_fabric_functional/scale240_full_fabric_sparse_tb.sv",
            ],
        )
        self.assertTrue(all(not Path(entry).is_absolute() for entry in entries))
        self.assertFalse(GENERATED.exists())

    def test_runner_is_fail_closed_and_uses_temporary_outputs(self) -> None:
        source = RUNNER.read_text(encoding="utf-8")
        self.assertIn("mktemp -d /tmp/scale240-full-fabric-functional.XXXXXX", source)
        self.assertIn("--output \"$generated_rtl\"", source)
        self.assertIn("verify_generated_artifact.py", source)
        self.assertLess(source.index("verify_generated_artifact.py"), source.index("command -v"))
        self.assertIn("exit 77", source)
        self.assertIn("HOLD_SIMULATOR", source)
        self.assertNotIn("-define SYNTHESIS", source)
        self.assertIn("-top scale240_full_fabric_sparse_tb", source)
        self.assertIn("-snapshot \"$snapshot\" -elaborate", source)
        self.assertIn("-R -snapshot \"$snapshot\"", source)
        self.assertIn("grep -q '^" + OBSERVABLE_MARKER + " '", source)
        functional_pass = source.index(
            "SCALE240_FULL_FABRIC_SPARSE_OBSERVABLE_RUN_COMPLETE"
        )
        simulation = source.index("-R -snapshot")
        result_gate = source.index("grep -q '^" + OBSERVABLE_MARKER + " '")
        self.assertLess(simulation, result_gate)
        self.assertLess(result_gate, functional_pass)

    def test_fake_xrun_needs_result_marker_and_receives_full_filelist(self) -> None:
        with tempfile.TemporaryDirectory(prefix="scale240-functional-fake-") as tmp:
            temporary = Path(tmp)
            fake_xrun = temporary / "fake_xrun"
            filelist_receipt = temporary / "runtime.f"
            fake_xrun.write_text(
                "#!/usr/bin/env bash\n"
                "set -euo pipefail\n"
                "previous=\n"
                "log_path=\n"
                "run_mode=0\n"
                "for argument in \"$@\"; do\n"
                "  if [[ \"$previous\" == -f ]]; then\n"
                "    cp \"$argument\" \"$FAKE_XRUN_FILELIST\"\n"
                "  fi\n"
                "  if [[ \"$previous\" == -l ]]; then\n"
                "    log_path=\"$argument\"\n"
                "  fi\n"
                "  if [[ \"$argument\" == -R ]]; then\n"
                "    run_mode=1\n"
                "  fi\n"
                "  previous=\"$argument\"\n"
                "done\n"
                "if [[ -n \"$log_path\" ]]; then\n"
                "  : > \"$log_path\"\n"
                "fi\n"
                "if [[ \"$run_mode\" -eq 1 && \"${FAKE_EMIT_RESULT:-0}\" == 1 ]]; then\n"
                "  printf '%s\\n' '"
                + OBSERVABLE_MARKER
                + " synthetic-runner-check' > \"$log_path\"\n"
                "fi\n",
                encoding="utf-8",
            )
            fake_xrun.chmod(0o755)

            environment = dict(os.environ)
            environment["SCALE240_XRUN"] = str(fake_xrun)
            environment["FAKE_XRUN_FILELIST"] = str(filelist_receipt)
            without_result = subprocess.run(
                [str(RUNNER)],
                cwd=ROOT,
                env=environment,
                check=False,
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            self.assertNotEqual(without_result.returncode, 0)
            self.assertNotIn(
                "SCALE240_FULL_FABRIC_SPARSE_OBSERVABLE_RUN_COMPLETE",
                without_result.stdout,
            )

            environment["FAKE_EMIT_RESULT"] = "1"
            with_result = subprocess.run(
                [str(RUNNER)],
                cwd=ROOT,
                env=environment,
                check=False,
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            self.assertEqual(with_result.returncode, 0, with_result.stderr)
            self.assertIn(
                "SCALE240_FULL_FABRIC_SPARSE_OBSERVABLE_RUN_COMPLETE",
                with_result.stdout,
            )
            runtime_sources = filelist_receipt.read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(runtime_sources), 4)
            self.assertEqual(
                runtime_sources[:2],
                [
                    str(ROOT / "rtl/scale240/scale240_hybrid_overflow_leaf_4x4.sv"),
                    str(ROOT / "rtl/scale240/scale240_merge2.sv"),
                ],
            )
            self.assertTrue(
                runtime_sources[2].endswith("/scale240_full_fabric_240x180.sv")
            )
            self.assertEqual(
                runtime_sources[3],
                str(ROOT / "tests/scale240_full_fabric_functional/scale240_full_fabric_sparse_tb.sv"),
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
