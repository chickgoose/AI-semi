"""Mutation-focused tests for the Cluster2/CAV functional receipt seal."""

from __future__ import annotations

import ast
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import unittest

from benchmarks.redred_cluster2_cav_bridge.functional_receipt import (
    ARTIFACT_ROLES,
    CYCLEMASK_PATH,
    CYCLEMASK_RAW_AUTHORITIES,
    CYCLEMASK_SEMANTIC_LF_SHA256,
    FunctionalReceiptError,
    GRID_CELL_COUNT,
    GRID_HEIGHT,
    GRID_WIDTH,
    OFFICIAL_UZH_AUTHORITIES,
    PATH_ORDER,
    PATH_TO_VIEW,
    PINNED_NATIVE_RECEIPT_PATH,
    PINNED_NATIVE_RECEIPT_SHA256,
    POPULATION_COUNT,
    RECEIPT_SCHEMA,
    SIDECAR_ORDER,
    SIDECAR_SCHEMA,
    SIDECAR_SEMANTICS,
    build_functional_receipt,
    canonical_functional_receipt_bytes,
    seal_functional_receipt,
    validate_functional_receipt,
)
from benchmarks.redred_cluster2_cav_bridge.world_grid import COORDINATE_CONVENTION


ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = (
    ROOT / "benchmarks" / "redred_cluster2_cav_bridge" / "functional_receipt.py"
)
SCHEMA_PATH = MODULE_PATH.with_suffix(".schema.json")


def sha(label):
    return hashlib.sha256(label.encode("ascii")).hexdigest()


def artifact(role, path=None):
    return {
        "path": path or "evidence/functional/%s.json" % role,
        "sha256": sha(role),
    }


def input_authority():
    official = {}
    for role, (path, digest, size) in OFFICIAL_UZH_AUTHORITIES.items():
        official[role] = {"path": path, "sha256": digest, "size_bytes": size}
    artifacts = {
        role: artifact(role, "authority/%02d-%s" % (index, role))
        for index, role in enumerate(ARTIFACT_ROLES)
    }
    artifacts["native_observation_receipt"] = {
        "path": PINNED_NATIVE_RECEIPT_PATH,
        "sha256": PINNED_NATIVE_RECEIPT_SHA256,
    }
    return {
        "official_uzh": official,
        "cyclemask": {
            "path": CYCLEMASK_PATH,
            "raw_sha256": CYCLEMASK_RAW_AUTHORITIES["LF"],
            "canonical_semantic_lf_sha256": CYCLEMASK_SEMANTIC_LF_SHA256,
            "line_endings": "LF",
        },
        "artifacts": artifacts,
        "bridge_commit": "1" * 40,
        "runtime": {
            "python_implementation": "CPython",
            "python_version": "3.8.10",
            "executable_sha256": sha("python"),
        },
    }


def common_population():
    return {
        "source_events": POPULATION_COUNT,
        "delivered_events": POPULATION_COUNT,
        "overrun_events": 0,
        "canonical_order": "source_ordinal",
        "ordered_event_ids_sha256": sha("ordered-ids"),
        "sorted_event_ids_sha256": sha("sorted-ids"),
        "projected_neutral_population_sha256": sha("neutral-population"),
        "exact_once": True,
    }


def world_grid():
    return {
        "width": GRID_WIDTH,
        "height": GRID_HEIGHT,
        "cell_count": GRID_CELL_COUNT,
        "coordinate_convention": COORDINATE_CONVENTION,
        "row_order": "source_ordinal",
        "row_count": POPULATION_COUNT,
        "coordinate_rows_sha256": sha("grid-rows"),
        "unique_cell_count": 787,
        "collision_excess_events": POPULATION_COUNT - 787,
        "x_range_inclusive": [238, 298],
        "y_range_inclusive": [93, 165],
        "index_range_inclusive": [47876, 84754],
    }


def paths():
    result = {}
    for path_id in PATH_ORDER:
        result[path_id] = {
            "bridge_view": PATH_TO_VIEW[path_id],
            "population_count": POPULATION_COUNT,
            "ordered_event_ids_sha256": sha("ordered-ids"),
            "projected_neutral_population_sha256": sha("neutral-population"),
            "matched_evaluation": {
                "matched_event_count": 8000,
                "ordered_matched_event_ids_sha256": sha("matched-ids"),
                "functional_projection_sha256": sha("functional-projection"),
                "metrics_sha256": sha("metrics"),
                "axis_groups_sha256": sha("axes"),
                "result_artifact": artifact(
                    path_id, "results/%s.json" % path_id.lower()
                ),
            },
            "cav": {
                "ray_rows_sha256": sha("rays"),
                "decision_rows_sha256": sha("decisions"),
                "mode_counts": {
                    "causal_cav": 7000,
                    "zoh_fallback": 1000,
                    "sensor_fixed_bypass": 503,
                },
                "coordinate_frame_counts": {
                    "WORLD": 8000,
                    "SENSOR_FIXED": 503,
                },
            },
            "world_grid": world_grid(),
        }
    return result


def native_latency_sidecar():
    return {
        "schema": SIDECAR_SCHEMA,
        "artifact": artifact("native-latency", "sidecars/native_latency.jsonl"),
        "format": "canonical-jsonl/v1",
        "row_count": POPULATION_COUNT,
        "rows_sha256": sha("latency-rows"),
        "order": SIDECAR_ORDER,
        "retire_order_event_ids_sha256": sha("retire-order"),
        "sorted_event_ids_sha256": sha("sorted-ids"),
        "clock_period_ps": 2000,
        "semantics": SIDECAR_SEMANTICS,
        "latency_cycles": {
            "count": POPULATION_COUNT,
            "mean": 2.0,
            "p50": 1,
            "p95": 3,
            "p99": 4,
            "max": 5,
        },
        "latency_ns": {
            "count": POPULATION_COUNT,
            "mean": 4.0,
            "p50": 2,
            "p95": 6,
            "p99": 8,
            "max": 10,
        },
    }


def claims(software="PASS_BOUND_SOFTWARE_ASSAY"):
    return {
        "actual_rtl_transport": "PASS_BOUND_NATIVE_OBSERVATION",
        "observational_latency_sidecar": "PASS_OBSERVATIONAL_ONLY",
        "software_cav_functional": software,
        "three_view_geometry": "IDENTICAL_OCCURRENCE_TIME_SOFTWARE_GEOMETRY",
        "latency_affected_cav_quality": "HOLD_NOT_EVALUATED",
        "rtl_cav_functional": "HOLD_NOT_EVALUATED",
        "rtl_ppa": "HOLD_NOT_EVALUATED",
        "wire_complete_aer_payload": "HOLD_NOT_EVALUATED",
        "world_grid": "VISUALIZATION_ONLY_NO_SCORE_EFFECT",
    }


def receipt(status="COMPLETE"):
    software = (
        "PASS_BOUND_SOFTWARE_ASSAY" if status == "COMPLETE" else "HOLD_NOT_EXECUTED"
    )
    return build_functional_receipt(
        status=status,
        input_authority=input_authority(),
        common_population=common_population(),
        paths=paths(),
        native_latency_sidecar=native_latency_sidecar(),
        claim_scope=claims(software),
    )


def reseal(value):
    body = deepcopy(value)
    body.pop("result_seal", None)
    return seal_functional_receipt(body)


class FunctionalReceiptHappyPathTests(unittest.TestCase):
    def test_builder_seals_complete_and_hold_receipts(self):
        complete = receipt("COMPLETE")
        held = receipt("HOLD")
        self.assertIs(validate_functional_receipt(complete), complete)
        self.assertEqual(complete["schema"], RECEIPT_SCHEMA)
        self.assertEqual(
            held["claim_scope"]["software_cav_functional"], "HOLD_NOT_EXECUTED"
        )
        payload = canonical_functional_receipt_bytes(complete)
        self.assertTrue(payload.endswith(b"\n"))
        self.assertEqual(payload, json.dumps(
            complete, sort_keys=True, separators=(",", ":"), ensure_ascii=True
        ).encode("ascii") + b"\n")

    def test_builder_snapshots_caller_values(self):
        authority = input_authority()
        built = build_functional_receipt(
            status="COMPLETE",
            input_authority=authority,
            common_population=common_population(),
            paths=paths(),
            native_latency_sidecar=native_latency_sidecar(),
            claim_scope=claims(),
        )
        authority["bridge_commit"] = "2" * 40
        self.assertEqual(built["input_authority"]["bridge_commit"], "1" * 40)

    def test_schema_is_strict_json_and_tracks_module_contract(self):
        schema = json.loads(SCHEMA_PATH.read_text(encoding="ascii"))
        self.assertFalse(schema["additionalProperties"])
        self.assertEqual(schema["properties"]["schema"]["const"], RECEIPT_SCHEMA)
        self.assertEqual(schema["properties"]["path_order"]["const"], list(PATH_ORDER))
        self.assertEqual(
            schema["$defs"]["worldGrid"]["properties"]["coordinate_convention"]["const"],
            COORDINATE_CONVENTION,
        )
        self.assertEqual(
            set(schema["$defs"]["inputAuthority"]["properties"]["artifacts"]["required"]),
            set(ARTIFACT_ROLES),
        )

    def test_actual_rtl_receipt_pin_matches_committed_bytes(self):
        native_receipt = ROOT / PINNED_NATIVE_RECEIPT_PATH
        self.assertEqual(
            hashlib.sha256(native_receipt.read_bytes()).hexdigest(),
            PINNED_NATIVE_RECEIPT_SHA256,
        )


class FunctionalReceiptMutationTests(unittest.TestCase):
    def assert_mutation_rejected(self, mutate):
        candidate = receipt()
        mutate(candidate)
        with self.assertRaises(FunctionalReceiptError):
            validate_functional_receipt(candidate)
        # Re-sealing must validate the mutated body, not bless it.
        with self.assertRaises(FunctionalReceiptError):
            reseal(candidate)

    def test_exact_top_nested_and_path_field_sets(self):
        mutations = (
            lambda row: row.__setitem__("extra", 1),
            lambda row: row["common_population"].pop("exact_once"),
            lambda row: row["paths"]["RAW-CAV"].__setitem__("extra", 1),
            lambda row: row["paths"]["AER_OCC-CAV"]["cav"]["mode_counts"].pop("causal_cav"),
            lambda row: row["native_latency_sidecar"]["latency_cycles"].__setitem__("extra", 0),
            lambda row: row["claim_scope"].__setitem__("benefit", "PASS"),
        )
        for mutate in mutations:
            with self.subTest(mutate=mutate):
                self.assert_mutation_rejected(mutate)

    def test_full_authority_paths_hashes_and_official_pins(self):
        mutations = (
            lambda row: row["input_authority"]["official_uzh"]["events"].__setitem__("sha256", sha("wrong")),
            lambda row: row["input_authority"]["official_uzh"]["groundtruth"].__setitem__("size_bytes", 1),
            lambda row: row["input_authority"]["cyclemask"].__setitem__("line_endings", "CRLF"),
            lambda row: row["input_authority"]["artifacts"]["world_grid"].__setitem__("sha256", "abc"),
            lambda row: row["input_authority"]["artifacts"]["native_observation_receipt"].__setitem__("sha256", sha("self-authorized-native")),
            lambda row: row["input_authority"]["artifacts"]["cav_adapter"].__setitem__("path", "../escape.py"),
            lambda row: row["input_authority"]["artifacts"]["cav_adapter"].__setitem__(
                "path", row["input_authority"]["artifacts"]["world_grid"]["path"]
            ),
            lambda row: row["input_authority"].__setitem__("bridge_commit", "1" * 39),
            lambda row: row["input_authority"]["runtime"].__setitem__("executable_sha256", "A" * 64),
        )
        for mutate in mutations:
            with self.subTest(mutate=mutate):
                self.assert_mutation_rejected(mutate)

    def test_exact_8503_common_population_and_view_binding(self):
        mutations = (
            lambda row: row["common_population"].__setitem__("source_events", 8502),
            lambda row: row["common_population"].__setitem__("delivered_events", 8502),
            lambda row: row["common_population"].__setitem__("overrun_events", 1),
            lambda row: row["common_population"].__setitem__("exact_once", 1),
            lambda row: row["path_order"].reverse(),
            lambda row: row["paths"]["RAW-CAV"].__setitem__("bridge_view", "AER_OCC"),
            lambda row: row["paths"]["AER_RET-CAV"].__setitem__("population_count", 8502),
            lambda row: row["paths"]["AER_OCC-CAV"].__setitem__(
                "ordered_event_ids_sha256", sha("other-ids")
            ),
            lambda row: row["paths"]["AER_OCC-CAV"].__setitem__(
                "projected_neutral_population_sha256", sha("other-neutral")
            ),
        )
        for mutate in mutations:
            with self.subTest(mutate=mutate):
                self.assert_mutation_rejected(mutate)

    def test_three_view_functional_and_cav_digest_equality(self):
        mutations = (
            lambda row: row["paths"]["AER_OCC-CAV"]["matched_evaluation"].__setitem__("matched_event_count", 7999),
            lambda row: row["paths"]["AER_RET-CAV"]["matched_evaluation"].__setitem__("metrics_sha256", sha("other-metrics")),
            lambda row: row["paths"]["RAW-CAV"]["matched_evaluation"].__setitem__("functional_projection_sha256", sha("other-functional")),
            lambda row: row["paths"]["AER_OCC-CAV"]["matched_evaluation"].__setitem__("axis_groups_sha256", sha("other-axis")),
            lambda row: row["paths"]["AER_RET-CAV"]["cav"].__setitem__("ray_rows_sha256", sha("other-rays")),
            lambda row: row["paths"]["RAW-CAV"]["cav"].__setitem__("decision_rows_sha256", sha("other-decisions")),
            lambda row: row["cross_path_invariants"].__setitem__("cav_ray_digest_equal", False),
            lambda row: row["cross_path_invariants"].__setitem__("retirement_latency_enters_cav_geometry", True),
        )
        for mutate in mutations:
            with self.subTest(mutate=mutate):
                self.assert_mutation_rejected(mutate)

    def test_cav_mode_and_world_bypass_conservation(self):
        mutations = (
            lambda row: row["paths"]["RAW-CAV"]["cav"]["mode_counts"].__setitem__("causal_cav", 6999),
            lambda row: row["paths"]["AER_OCC-CAV"]["cav"]["coordinate_frame_counts"].__setitem__("WORLD", 7999),
            lambda row: row["paths"]["AER_RET-CAV"]["cav"]["coordinate_frame_counts"].__setitem__("SENSOR_FIXED", True),
            lambda row: row["paths"]["AER_RET-CAV"]["cav"]["mode_counts"].__setitem__("zoh_fallback", 999),
        )
        for mutate in mutations:
            with self.subTest(mutate=mutate):
                self.assert_mutation_rejected(mutate)

    def test_world_grid_size_convention_digest_and_accounting(self):
        mutations = (
            lambda row: row["paths"]["RAW-CAV"]["world_grid"].__setitem__("width", 256),
            lambda row: row["paths"]["AER_OCC-CAV"]["world_grid"].__setitem__("coordinate_convention", "swapped-axis"),
            lambda row: row["paths"]["AER_RET-CAV"]["world_grid"].__setitem__("coordinate_rows_sha256", sha("other-grid")),
            lambda row: row["paths"]["RAW-CAV"]["world_grid"].__setitem__("collision_excess_events", 0),
            lambda row: row["paths"]["AER_OCC-CAV"]["world_grid"].__setitem__("x_range_inclusive", [238, 512]),
            lambda row: row["paths"]["AER_RET-CAV"]["world_grid"].__setitem__("index_range_inclusive", [84754, 47876]),
        )
        for mutate in mutations:
            with self.subTest(mutate=mutate):
                self.assert_mutation_rejected(mutate)

    def test_native_latency_sidecar_population_order_and_distribution(self):
        mutations = (
            lambda row: row["native_latency_sidecar"].__setitem__("row_count", 8502),
            lambda row: row["native_latency_sidecar"].__setitem__("rows_sha256", "0"),
            lambda row: row["native_latency_sidecar"].__setitem__("order", "event_id"),
            lambda row: row["native_latency_sidecar"].__setitem__("sorted_event_ids_sha256", sha("other-set")),
            lambda row: row["native_latency_sidecar"].__setitem__("clock_period_ps", 6500),
            lambda row: row["native_latency_sidecar"].__setitem__("semantics", "PHYSICAL_REPLAY"),
            lambda row: row["native_latency_sidecar"]["latency_cycles"].__setitem__("p95", 0),
            lambda row: row["native_latency_sidecar"]["latency_ns"].__setitem__("p99", 9),
            lambda row: row["native_latency_sidecar"]["latency_ns"].__setitem__("mean", 5.0),
        )
        for mutate in mutations:
            with self.subTest(mutate=mutate):
                self.assert_mutation_rejected(mutate)

    def test_claim_boundaries_and_complete_hold_pairing(self):
        mutations = (
            lambda row: row["claim_scope"].__setitem__("actual_rtl_transport", "PASS_RTL_CAV"),
            lambda row: row["claim_scope"].__setitem__("observational_latency_sidecar", "PASS_FUNCTIONAL"),
            lambda row: row["claim_scope"].__setitem__("rtl_cav_functional", "PASS"),
            lambda row: row["claim_scope"].__setitem__("rtl_ppa", "PASS"),
            lambda row: row["claim_scope"].__setitem__("wire_complete_aer_payload", "PASS"),
            lambda row: row["claim_scope"].__setitem__("world_grid", "QUALITY_SCORE"),
            lambda row: row.__setitem__("status", "HOLD"),
        )
        for mutate in mutations:
            with self.subTest(mutate=mutate):
                self.assert_mutation_rejected(mutate)

    def test_any_body_or_seal_mutation_breaks_seal(self):
        candidate = receipt()
        candidate["result_seal"]["sha256"] = sha("forged")
        with self.assertRaises(FunctionalReceiptError):
            validate_functional_receipt(candidate)

    def test_scalar_subclasses_and_huge_numbers_fail_closed(self):
        class TextSubclass(str):
            pass

        mutations = (
            lambda row: row["claim_scope"].__setitem__(
                "rtl_ppa", TextSubclass("HOLD_NOT_EVALUATED")
            ),
            lambda row: row["paths"]["RAW-CAV"].__setitem__(
                "bridge_view", TextSubclass("RAW4X4_MATCHED")
            ),
            lambda row: row["paths"]["AER_OCC-CAV"].__setitem__(
                "ordered_event_ids_sha256", TextSubclass(sha("ordered-ids"))
            ),
            lambda row: row["native_latency_sidecar"]["latency_cycles"].__setitem__(
                "mean", 10 ** 10000
            ),
        )
        for mutate in mutations:
            with self.subTest(mutate=mutate):
                self.assert_mutation_rejected(mutate)
        candidate = receipt()
        candidate["input_authority"]["bridge_commit"] = "2" * 40
        with self.assertRaises(FunctionalReceiptError):
            validate_functional_receipt(candidate)


class FunctionalReceiptIsolationTests(unittest.TestCase):
    def test_module_imports_no_scoring_or_quality_package(self):
        tree = ast.parse(MODULE_PATH.read_text(encoding="utf-8"))
        imported = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                imported.append(node.module or "")
        self.assertFalse(any("scoring" in name or "evaluator" in name for name in imported))
        self.assertFalse(any("loss" in name for name in imported))

    def test_source_parses_as_python38(self):
        source = MODULE_PATH.read_text(encoding="utf-8")
        ast.parse(source, filename=str(MODULE_PATH), feature_version=(3, 8))


if __name__ == "__main__":
    unittest.main()
