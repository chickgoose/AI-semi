from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from benchmarks.redred_cluster2_scale240.buffer_model import Variant, run_cycle_model
from benchmarks.redred_cluster2_scale240.uzh_adapter import (
    AdapterConfig,
    COLLISION_REASON,
    UZHAdapterError,
    build_manifest,
    canonical_json_bytes,
    scan_events,
    scan_model_occurrences,
)
from benchmarks.redred_cluster2_scale240.workloads import Geometry, Occurrence, Workload


ROOT = Path(__file__).resolve().parents[2]
FIXTURE_MANIFEST = (
    ROOT
    / "tests"
    / "redred_cluster2_scale240"
    / "fixtures"
    / "uzh_events_tiny_manifest.json"
)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(4096):
            digest.update(chunk)
    return digest.hexdigest()


def fixture_spec() -> dict[str, object]:
    return json.loads(FIXTURE_MANIFEST.read_text(encoding="ascii"))


def fixture_path() -> Path:
    return ROOT / str(fixture_spec()["fixture_path"])


def fixture_config(*, bounded: bool = False, path: str | Path | None = None) -> AdapterConfig:
    spec = fixture_spec()
    return AdapterConfig(
        events_path=fixture_path() if path is None else path,
        required_sha256=str(spec["fixture_sha256"]),
        clock_period_ps=int(spec["clock_period_ps"]),
        tag_width=int(spec["tag_width"]),
        window_start="1.000000004" if bounded else None,
        window_end="1.000000020" if bounded else None,
    )


class UZHAdapterFixtureTest(unittest.TestCase):
    maxDiff = None

    def test_tracked_fixture_identity_and_frozen_receipt_fields(self) -> None:
        spec = fixture_spec()
        source = fixture_path()
        self.assertEqual(source.stat().st_size, spec["fixture_size_bytes"])
        self.assertEqual(sha256_file(source), spec["fixture_sha256"])

        first = scan_events(fixture_config())
        second = scan_events(fixture_config())
        self.assertEqual(canonical_json_bytes(first), canonical_json_bytes(second))
        expected = spec["expected"]
        self.assertEqual(first["metrics"]["source_count"], expected["source_count"])
        self.assertEqual(
            first["metrics"]["representable_count"], expected["representable_count"]
        )
        self.assertEqual(
            first["metrics"]["same_pixel_same_cycle_collision_count"],
            expected["same_pixel_same_cycle_collision_count"],
        )
        self.assertEqual(first["trace"]["trace_sha256"], expected["trace_sha256"])
        self.assertEqual(
            first["trace"]["classification_trace_sha256"],
            expected["classification_trace_sha256"],
        )
        self.assertEqual(
            first["population"]["population_trace_sha256"],
            expected["population_trace_sha256"],
        )
        self.assertTrue(first["model_stream"]["frozen_scale240_3072_cycle_compatible"])
        self.assertEqual(first["model_stream"]["max_occurrence_cycle"], 2)
        manifest = build_manifest(fixture_config())
        manifest_digest = manifest.pop("manifest_sha256")
        self.assertEqual(
            manifest_digest, hashlib.sha256(canonical_json_bytes(manifest)).hexdigest()
        )
        receipt_digest = first.pop("receipt_sha256")
        self.assertEqual(
            receipt_digest, hashlib.sha256(canonical_json_bytes(first)).hexdigest()
        )

    def test_exact_10ns_cycles_mapping_polarity_and_dual_ids(self) -> None:
        records = []
        receipt = scan_events(fixture_config(), event_sink=records.append)
        self.assertEqual([row.source_event_id for row in records], list(range(7)))
        self.assertEqual([row.occurrence_cycle for row in records], [0, 0, 0, 0, 1, 1, 2])
        self.assertEqual(
            [row.model_event_id for row in records], [0, None, None, 1, 2, 3, 4]
        )
        self.assertEqual([row.polarity for row in records], [1, 0, 1, 1, 0, 1, 0])
        self.assertEqual(
            [row.disposition for row in records],
            ["REPRESENTABLE", COLLISION_REASON, COLLISION_REASON]
            + ["REPRESENTABLE"] * 4,
        )
        self.assertEqual(
            [row.collides_with_source_event_id for row in records],
            [None, 0, 0, None, None, None, None],
        )
        expected_tags = [cycle & 0xFFFF for cycle in [100_000_000] * 4 + [100_000_001] * 2 + [100_000_002]]
        self.assertEqual([row.tag for row in records], expected_tags)

        corners = {
            0: (0, 0, 0, 0, 0, 0, 0),
            3: (1, 0, 0, 0, 0, 1, 1),
            5: (239, 179, 59, 44, 2699, 3, 15),
            6: (4, 4, 1, 1, 61, 0, 0),
        }
        for index, expected in corners.items():
            row = records[index]
            self.assertEqual(
                (row.x, row.y, row.tile_x, row.tile_y, row.tile_id, row.local_x, row.source),
                expected,
            )
        self.assertEqual(
            receipt["metrics"]["source_count"],
            receipt["metrics"]["representable_count"]
            + receipt["metrics"]["same_pixel_same_cycle_collision_count"],
        )

    def test_bounded_half_open_window_uses_physical_clock_grid_and_prior_collision(self) -> None:
        records = []
        receipt = scan_events(fixture_config(bounded=True), event_sink=records.append)
        self.assertEqual([row.source_event_id for row in records], [1, 2, 3, 4, 5])
        self.assertEqual([row.selected_event_id for row in records], list(range(5)))
        self.assertEqual([row.occurrence_cycle for row in records], [0, 0, 0, 1, 1])
        self.assertEqual([row.model_event_id for row in records], [None, None, 0, 1, 2])
        self.assertEqual(records[0].collides_with_source_event_id, 0)
        self.assertEqual(
            receipt["metrics"],
            {
                "representable_count": 3,
                "same_pixel_same_cycle_collision_count": 2,
                "source_count": 5,
            },
        )
        self.assertEqual(receipt["selection"]["origin_absolute_cycle"], 100_000_000)
        self.assertEqual(receipt["source_identity"]["source_file_line_count"], 7)

    def test_population_stats_are_sparse_and_include_cycle_gaps(self) -> None:
        payload = b"0.000000000 0 0 0\n10.000000000 1 0 1\n"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "events.txt"
            path.write_bytes(payload)
            receipt = scan_events(
                AdapterConfig(path, hashlib.sha256(payload).hexdigest(), 10_000)
            )
        population = receipt["population"]
        self.assertEqual(population["nonempty_cycle_count"], 2)
        self.assertEqual(population["span_cycle_count"], 1_000_000_001)
        self.assertEqual(population["empty_cycle_count_in_span"], 999_999_999)
        self.assertEqual(population["source_population"]["mean_numerator"], 2)
        self.assertEqual(population["source_population"]["mean_denominator"], 2)
        self.assertFalse(
            receipt["model_stream"]["frozen_scale240_3072_cycle_compatible"]
        )

    def test_tag_wrap_and_fractional_clock_use_integer_arithmetic(self) -> None:
        payload = (
            b"0.000655350 0 0 0\n"
            b"0.000655360 0 0 1\n"
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "events.txt"
            path.write_bytes(payload)
            rows = []
            scan_events(
                AdapterConfig(path, hashlib.sha256(payload).hexdigest(), 10_000),
                event_sink=rows.append,
            )
        self.assertEqual([row.absolute_cycle for row in rows], [65535, 65536])
        self.assertEqual([row.occurrence_cycle for row in rows], [0, 1])
        self.assertEqual([row.tag for row in rows], [65535, 0])

        payload = b"0.000000001 0 0 0\n0.000000002 1 0 1\n"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "events.txt"
            path.write_bytes(payload)
            rows = []
            scan_events(
                AdapterConfig(path, hashlib.sha256(payload).hexdigest(), 1_500),
                event_sink=rows.append,
            )
        self.assertEqual([row.absolute_cycle for row in rows], [0, 1])
        self.assertEqual([row.occurrence_cycle for row in rows], [0, 1])

    def test_model_handoff_excludes_collisions_and_matches_trace_hash(self) -> None:
        occurrences: list[Occurrence] = []
        receipt = scan_model_occurrences(
            fixture_config(), occurrence_sink=occurrences.append
        )
        self.assertEqual([event.event_id for event in occurrences], list(range(5)))
        result = run_cycle_model(
            occurrences,
            Geometry.scale240(),
            Workload.HOTSPOT,
            seed=0,
            variant=Variant.D2,
        )
        self.assertEqual(result["input_sha256"], receipt["trace"]["trace_sha256"])
        self.assertEqual(result["metrics"]["generated"], 5)
        self.assertEqual(result["metrics"]["dropped"], 0)
        self.assertEqual(result["metrics"]["loss_causes"]["LOCAL_FIFO_FULL"], 0)

    def test_collision_key_is_physical_pixel_and_resets_each_cycle(self) -> None:
        payload = (
            b"0.000000000 0 0 0\n"
            b"0.000000001 4 0 1\n"  # same local source, different physical pixel
            b"0.000000010 0 0 1\n"  # same physical pixel, next cycle
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "events.txt"
            path.write_bytes(payload)
            rows = []
            receipt = scan_events(
                AdapterConfig(path, hashlib.sha256(payload).hexdigest(), 10_000),
                event_sink=rows.append,
            )
        self.assertEqual([row.model_event_id for row in rows], [0, 1, 2])
        self.assertEqual(receipt["metrics"]["same_pixel_same_cycle_collision_count"], 0)


class UZHAdapterValidationTest(unittest.TestCase):
    def _assert_bad_payload(self, payload: bytes, message: str | None = None) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "events.txt"
            path.write_bytes(payload)
            with self.assertRaises(UZHAdapterError) as caught:
                scan_events(AdapterConfig(path, hashlib.sha256(payload).hexdigest(), 10_000))
        if message is not None:
            self.assertIn(message, str(caught.exception))

    def test_exact_format_bounds_order_and_lf_are_enforced(self) -> None:
        invalid = (
            b"1.0 0 0 1\n",
            b"1.000000000 00 0 1\n",
            b"1.000000000 0 0 1 \n",
            b"1.000000000\t0 0 1\n",
            b"1.000000000 240 0 1\n",
            b"1.000000000 0 180 1\n",
            b"1.000000000 0 0 2\n",
            b"1.000000000 0 0 1\r\n",
            b"1.000000000 0 0 1",
            b"",
        )
        for payload in invalid:
            with self.subTest(payload=payload):
                self._assert_bad_payload(payload)
        self._assert_bad_payload(
            b"1.000000001 0 0 0\n1.000000000 1 0 0\n", "moved backwards"
        )
        self._assert_bad_payload(b"1.000000000 0 0 1" + b" " * 1024, "exceeds")

    def test_required_sha_is_validated_before_any_sink_callback(self) -> None:
        calls = []
        with self.assertRaises(UZHAdapterError):
            scan_events(
                AdapterConfig(fixture_path(), "0" * 64, 10_000), event_sink=calls.append
            )
        self.assertEqual(calls, [])
        for digest in ("ABC", "A" * 64, "0" * 63):
            with self.subTest(digest=digest), self.assertRaises(UZHAdapterError):
                AdapterConfig(fixture_path(), digest, 10_000)

    def test_bounded_mode_authenticates_bytes_after_the_window(self) -> None:
        original = fixture_path().read_bytes()
        altered = original[:-2] + b"1\n"
        self.assertNotEqual(hashlib.sha256(altered).hexdigest(), fixture_spec()["fixture_sha256"])
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "events.txt"
            path.write_bytes(altered)
            calls = []
            with self.assertRaises(UZHAdapterError):
                scan_events(
                    AdapterConfig(
                        path,
                        str(fixture_spec()["fixture_sha256"]),
                        10_000,
                        window_start="1.000000000",
                        window_end="1.000000010",
                    ),
                    event_sink=calls.append,
                )
        self.assertEqual(calls, [])

    def test_empty_bounded_selection_is_explicit(self) -> None:
        receipt = scan_events(
            AdapterConfig(
                fixture_path(),
                str(fixture_spec()["fixture_sha256"]),
                10_000,
                window_start="2.000000000",
                window_end="2.000000001",
            )
        )
        self.assertEqual(receipt["metrics"]["source_count"], 0)
        self.assertTrue(receipt["selection"]["selected_scope_is_empty"])
        self.assertIsNone(receipt["population"]["first_cycle"])

    def test_config_rejects_invalid_clock_tag_and_window(self) -> None:
        digest = "0" * 64
        for period in (0, -1, True, 1.5):
            with self.subTest(period=period), self.assertRaises(UZHAdapterError):
                AdapterConfig("events.txt", digest, period)  # type: ignore[arg-type]
        for width in (0, 65, True, 1.5):
            with self.subTest(width=width), self.assertRaises(UZHAdapterError):
                AdapterConfig("events.txt", digest, 1, tag_width=width)  # type: ignore[arg-type]
        with self.assertRaises(UZHAdapterError):
            AdapterConfig("events.txt", digest, 1, window_start="1.000000000")
        with self.assertRaises(UZHAdapterError):
            AdapterConfig(
                "events.txt",
                digest,
                1,
                window_start="2.000000000",
                window_end="1.000000000",
            )

    def test_manifest_records_caller_path_without_resolving_it(self) -> None:
        relative = Path("tests/redred_cluster2_scale240/fixtures/uzh_events_tiny.txt")
        manifest = build_manifest(fixture_config(path=relative))
        self.assertEqual(manifest["source"]["caller_locator"], str(relative))
        self.assertEqual(manifest["source"]["locator_kind"], "CALLER_SUPPLIED_RELATIVE_PATH")
        absolute = build_manifest(fixture_config(path=fixture_path()))
        self.assertEqual(absolute["source"]["caller_locator"], str(fixture_path()))
        self.assertEqual(absolute["source"]["locator_kind"], "CALLER_SUPPLIED_ABSOLUTE_PATH")

    def test_cli_emits_canonical_receipt_and_optional_artifacts(self) -> None:
        spec = fixture_spec()
        with tempfile.TemporaryDirectory() as directory:
            manifest_path = Path(directory) / "manifest.json"
            receipt_path = Path(directory) / "receipt.json"
            command = [
                sys.executable,
                "-m",
                "benchmarks.redred_cluster2_scale240.run_uzh_adapter",
                "--events",
                str(fixture_path()),
                "--source-sha256",
                str(spec["fixture_sha256"]),
                "--clock-period-ps",
                "10000",
                "--full-file",
            ]
            command_with_outputs = command + [
                "--manifest-out",
                str(manifest_path),
                "--receipt-out",
                str(receipt_path),
            ]
            first = subprocess.run(
                command_with_outputs,
                cwd=ROOT,
                check=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            second = subprocess.run(
                command, cwd=ROOT, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE
            )
            self.assertEqual(first.stdout, second.stdout)
            self.assertEqual(first.stdout, receipt_path.read_bytes())
            receipt = json.loads(first.stdout)
            manifest = json.loads(manifest_path.read_bytes())
            self.assertEqual(receipt["manifest_sha256"], manifest["manifest_sha256"])
            self.assertEqual(receipt["metrics"]["source_count"], 7)
            self.assertEqual(receipt["rtl_status"], "NOT_EVALUATED")
            self.assertEqual(receipt["physical_status"], "NOT_EVALUATED")

    def test_cli_refuses_output_overwrite_and_aliases_without_truncation(self) -> None:
        source_bytes = fixture_path().read_bytes()
        digest = hashlib.sha256(source_bytes).hexdigest()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "events.txt"
            source.write_bytes(source_bytes)
            base = [
                sys.executable,
                "-m",
                "benchmarks.redred_cluster2_scale240.run_uzh_adapter",
                "--events",
                str(source),
                "--source-sha256",
                digest,
                "--clock-period-ps",
                "10000",
                "--full-file",
            ]
            aliases_source = subprocess.run(
                base + ["--receipt-out", str(source)],
                cwd=ROOT,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            self.assertEqual(aliases_source.returncode, 2)
            self.assertEqual(source.read_bytes(), source_bytes)

            shared = root / "shared.json"
            aliases_each_other = subprocess.run(
                base
                + [
                    "--manifest-out",
                    str(shared),
                    "--receipt-out",
                    str(shared),
                ],
                cwd=ROOT,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            self.assertEqual(aliases_each_other.returncode, 2)
            self.assertFalse(shared.exists())

            existing = root / "existing.json"
            existing.write_bytes(b"keep\n")
            refuses_existing = subprocess.run(
                base + ["--receipt-out", str(existing)],
                cwd=ROOT,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            self.assertEqual(refuses_existing.returncode, 2)
            self.assertEqual(existing.read_bytes(), b"keep\n")

    def test_cli_requires_explicit_selection_and_sha(self) -> None:
        base = [
            sys.executable,
            "-m",
            "benchmarks.redred_cluster2_scale240.run_uzh_adapter",
            "--events",
            str(fixture_path()),
            "--clock-period-ps",
            "10000",
        ]
        missing_sha = subprocess.run(
            base + ["--full-file"],
            cwd=ROOT,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.assertNotEqual(missing_sha.returncode, 0)
        missing_mode = subprocess.run(
            base + ["--source-sha256", str(fixture_spec()["fixture_sha256"])],
            cwd=ROOT,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.assertNotEqual(missing_mode.returncode, 0)


if __name__ == "__main__":
    unittest.main()
