"""Mutation-focused tests for the Cluster2/CAV functional receipt seal."""

from __future__ import annotations

import ast
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from benchmarks.redred_cluster2_cav_bridge import functional_receipt as functional_module
from benchmarks.redred_cluster2_cav_bridge.functional_receipt import (
    ARTIFACT_ROLES,
    CYCLEMASK_PATH,
    CYCLEMASK_RAW_AUTHORITIES,
    CYCLEMASK_SEMANTIC_LF_SHA256,
    FunctionalReceiptError,
    GRID_CELL_COUNT,
    GRID_HEIGHT,
    GRID_ROW_SCHEMA,
    GRID_WIDTH,
    OFFICIAL_UZH_AUTHORITIES,
    PATH_ORDER,
    PATH_RESULT_SCHEMA,
    PATH_TO_VIEW,
    PINNED_NATIVE_RECEIPT_PATH,
    PINNED_NATIVE_RECEIPT_SHA256,
    POPULATION_COUNT,
    RECEIPT_SCHEMA,
    SIDECAR_ORDER,
    SIDECAR_ROW_SCHEMA,
    SIDECAR_SCHEMA,
    SIDECAR_SEMANTICS,
    build_functional_receipt,
    canonical_functional_receipt_bytes,
    seal_functional_receipt,
    validate_functional_receipt,
)
from benchmarks.redred_cluster2_cav_bridge.contract import (
    SOURCE_EVENT_SCHEMA,
    TRANSPORT_OUTCOME_SCHEMA,
    canonical_event_content_sha256,
    canonical_json_bytes,
)
from benchmarks.redred_cluster2_cav_bridge.world_grid import COORDINATE_CONVENTION


ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = (
    ROOT / "benchmarks" / "redred_cluster2_cav_bridge" / "functional_receipt.py"
)
SCHEMA_PATH = MODULE_PATH.with_suffix(".schema.json")


def sha(label):
    return hashlib.sha256(label.encode("ascii")).hexdigest()


def canonical_sha(value):
    return hashlib.sha256(canonical_json_bytes(value)).hexdigest()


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
            "executable": artifact("python", "runtime/python"),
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
        "artifact": {
            "path": "grids/world_grid.jsonl",
            "sha256": sha("grid-rows"),
        },
        "width": GRID_WIDTH,
        "height": GRID_HEIGHT,
        "cell_count": GRID_CELL_COUNT,
        "coordinate_convention": COORDINATE_CONVENTION,
        "input_coordinate_frame": "WORLD",
        "excluded_coordinate_frame": "SENSOR_FIXED",
        "excluded_sensor_fixed_count": 503,
        "row_order": "source_ordinal",
        "row_count": 8000,
        "ordered_event_ids_sha256": sha("grid-ids"),
        "coordinate_rows_sha256": sha("grid-rows"),
        "unique_cell_count": 787,
        "collision_excess_events": 8000 - 787,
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
        "artifact": {
            "path": "sidecars/native_latency.jsonl",
            "sha256": sha("latency-rows"),
        },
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


def claims(software="HOLD_NOT_EXECUTED"):
    verified = software == "PASS_BOUND_SOFTWARE_ASSAY"
    return {
        "actual_rtl_transport": (
            "PASS_BOUND_NATIVE_OBSERVATION"
            if verified else "HOLD_ARTIFACT_VERIFICATION_NOT_RUN"
        ),
        "observational_latency_sidecar": (
            "PASS_OBSERVATIONAL_ONLY"
            if verified else "HOLD_ARTIFACT_VERIFICATION_NOT_RUN"
        ),
        "software_cav_functional": software,
        "three_view_geometry": "IDENTICAL_OCCURRENCE_TIME_SOFTWARE_GEOMETRY",
        "latency_affected_cav_quality": "HOLD_NOT_EVALUATED",
        "rtl_cav_functional": "HOLD_NOT_EVALUATED",
        "rtl_ppa": "HOLD_NOT_EVALUATED",
        "wire_complete_aer_payload": "HOLD_NOT_EVALUATED",
        "world_grid": "VISUALIZATION_ONLY_NO_SCORE_EFFECT",
    }


class CompleteArtifacts:
    """Small-byte authority tree with the exact production cardinality."""

    def __enter__(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)

        source_rows = []
        projected = []
        for event_id in range(POPULATION_COUNT):
            source_index = event_id % 16
            row = {
                "schema": SOURCE_EVENT_SCHEMA,
                "event_id": event_id,
                "ordinal": event_id,
                "timestamp_ns": 1_000_000 + event_id,
                "source_index": source_index,
                "polarity": event_id % 2,
                "window_id": "functional-window",
                "is_query": True,
                "sensor_ray": [1.0, 0.0, 0.0],
                "causal_pose_source_index": 0,
                "transform_guard_valid": True,
            }
            row["event_content_sha256"] = canonical_event_content_sha256(
                row["event_id"], row["timestamp_ns"], row["polarity"],
                row["is_query"], row["sensor_ray"],
                row["causal_pose_source_index"], row["transform_guard_valid"],
            )
            source_rows.append(row)
            projected.append({
                "source_ordinal": event_id,
                "source_index": source_index,
                "window_id": "functional-window",
                "neutral_input": {
                    "event_id": event_id,
                    "timestamp_ns": row["timestamp_ns"],
                    "polarity": row["polarity"],
                    "is_query": True,
                    "sensor_ray": [1.0, 0.0, 0.0],
                    "causal_pose_source_index": 0,
                    "event_content_sha256": row["event_content_sha256"],
                    "transform_guard_valid": True,
                },
            })
        source_bytes = b"".join(canonical_json_bytes(row) for row in source_rows)

        transport_rows = []
        latency_rows = []
        for event_id in range(POPULATION_COUNT):
            source_index = event_id % 16
            native_row = source_index // 4
            native_col = source_index % 4
            lane = 1 if native_row == 3 else 0
            transport_rows.append({
                "schema": TRANSPORT_OUTCOME_SCHEMA,
                "event_id": event_id,
                "source_index": source_index,
                "occurrence_cycle": event_id,
                "outcome": "DELIVERED",
                "retire_cycle": event_id + 1,
                "retire_native_lane": lane,
                "retire_row": native_row,
                "retire_col": native_col,
            })
            latency_rows.append({
                "schema": SIDECAR_ROW_SCHEMA,
                "event_id": event_id,
                "source_ordinal": event_id,
                "retire_ordinal": event_id,
                "occurrence_cycle": event_id,
                "retire_cycle": event_id + 1,
                "latency_cycles": 1,
                "event_timestamp_ns": 1_000_000 + event_id,
                "latency_ns": 2,
                "latency_injected_timestamp_ns": 1_000_002 + event_id,
                "semantics_label": SIDECAR_SEMANTICS,
                "retire_native_lane": lane,
                "retire_row": native_row,
                "retire_col": native_col,
            })
        transport_bytes = b"".join(
            canonical_json_bytes(row) for row in transport_rows
        )
        latency_bytes = b"".join(
            canonical_json_bytes(row) for row in latency_rows
        )

        grid_rows = [
            {
                "schema": GRID_ROW_SCHEMA,
                "event_id": event_id,
                "x": event_id % GRID_WIDTH,
                "y": event_id // GRID_WIDTH,
                "index": event_id,
            }
            for event_id in range(8000)
        ]
        grid_bytes = b"".join(canonical_json_bytes(row) for row in grid_rows)

        official_payloads = {
            "events": b"synthetic-official-events\n",
            "groundtruth": b"synthetic-groundtruth\n",
            "calibration": b"synthetic-calibration\n",
        }
        official = {
            role: (
                "dataset/%s.txt" % role,
                hashlib.sha256(payload).hexdigest(),
                len(payload),
            )
            for role, payload in official_payloads.items()
        }
        cyclemask_bytes = b"0 0001\n"
        cyclemask_digest = hashlib.sha256(cyclemask_bytes).hexdigest()
        native_receipt = {
            "artifact_digests": {
                "transport_outcomes_jsonl_sha256": hashlib.sha256(
                    transport_bytes
                ).hexdigest()
            }
        }
        native_bytes = json.dumps(native_receipt, sort_keys=True).encode("ascii")
        native_digest = hashlib.sha256(native_bytes).hexdigest()

        self.patchers = (
            patch.dict(OFFICIAL_UZH_AUTHORITIES, official, clear=True),
            patch.dict(CYCLEMASK_RAW_AUTHORITIES, {"LF": cyclemask_digest}, clear=True),
            patch.object(functional_module, "CYCLEMASK_SEMANTIC_LF_SHA256", cyclemask_digest),
            patch.object(functional_module, "PINNED_NATIVE_RECEIPT_SHA256", native_digest),
        )
        for patcher in self.patchers:
            patcher.start()

        authority = input_authority()
        authority["cyclemask"] = {
            "path": CYCLEMASK_PATH,
            "raw_sha256": cyclemask_digest,
            "canonical_semantic_lf_sha256": cyclemask_digest,
            "line_endings": "LF",
        }
        authority["artifacts"]["native_observation_receipt"] = {
            "path": PINNED_NATIVE_RECEIPT_PATH,
            "sha256": native_digest,
        }

        def put(relative, payload):
            target = self.root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(payload)

        for role, payload in official_payloads.items():
            put(authority["official_uzh"][role]["path"], payload)
        put(CYCLEMASK_PATH, cyclemask_bytes)
        for role in ARTIFACT_ROLES:
            if role in ("source_events", "transport_outcomes", "native_observation_receipt"):
                continue
            payload = ("artifact-%s\n" % role).encode("ascii")
            authority["artifacts"][role]["sha256"] = hashlib.sha256(payload).hexdigest()
            put(authority["artifacts"][role]["path"], payload)
        source_artifact = authority["artifacts"]["source_events"]
        source_artifact["sha256"] = hashlib.sha256(source_bytes).hexdigest()
        put(source_artifact["path"], source_bytes)
        transport_artifact = authority["artifacts"]["transport_outcomes"]
        transport_artifact["sha256"] = hashlib.sha256(transport_bytes).hexdigest()
        put(transport_artifact["path"], transport_bytes)
        put(PINNED_NATIVE_RECEIPT_PATH, native_bytes)
        runtime_bytes = b"synthetic-python\n"
        authority["runtime"]["executable"]["sha256"] = hashlib.sha256(
            runtime_bytes
        ).hexdigest()
        put(authority["runtime"]["executable"]["path"], runtime_bytes)

        identifiers = list(range(POPULATION_COUNT))
        common = {
            "source_events": POPULATION_COUNT,
            "delivered_events": POPULATION_COUNT,
            "overrun_events": 0,
            "canonical_order": "source_ordinal",
            "ordered_event_ids_sha256": canonical_sha(identifiers),
            "sorted_event_ids_sha256": canonical_sha(identifiers),
            "projected_neutral_population_sha256": canonical_sha(projected),
            "exact_once": True,
        }
        grid = world_grid()
        grid["artifact"] = {
            "path": "grids/world_grid.jsonl",
            "sha256": hashlib.sha256(grid_bytes).hexdigest(),
        }
        grid["ordered_event_ids_sha256"] = canonical_sha(list(range(8000)))
        grid["coordinate_rows_sha256"] = hashlib.sha256(grid_bytes).hexdigest()
        grid["unique_cell_count"] = 8000
        grid["collision_excess_events"] = 0
        grid["x_range_inclusive"] = [0, 511]
        grid["y_range_inclusive"] = [0, 15]
        grid["index_range_inclusive"] = [0, 7999]
        put(grid["artifact"]["path"], grid_bytes)

        path_values = paths()
        for path_id in PATH_ORDER:
            path_values[path_id]["ordered_event_ids_sha256"] = common[
                "ordered_event_ids_sha256"
            ]
            path_values[path_id]["projected_neutral_population_sha256"] = common[
                "projected_neutral_population_sha256"
            ]
            path_values[path_id]["world_grid"] = deepcopy(grid)
            matched = path_values[path_id]["matched_evaluation"]
            result = {
                "schema": PATH_RESULT_SCHEMA,
                "path_id": path_id,
                "population_count": POPULATION_COUNT,
                "ordered_event_ids_sha256": common["ordered_event_ids_sha256"],
                "projected_neutral_population_sha256": common[
                    "projected_neutral_population_sha256"
                ],
                "matched_evaluation": {
                    key: matched[key]
                    for key in (
                        "matched_event_count", "ordered_matched_event_ids_sha256",
                        "functional_projection_sha256", "metrics_sha256",
                        "axis_groups_sha256",
                    )
                },
                "cav": path_values[path_id]["cav"],
                "world_grid_coordinate_rows_sha256": grid[
                    "coordinate_rows_sha256"
                ],
            }
            result_bytes = canonical_json_bytes(result)
            matched["result_artifact"]["sha256"] = hashlib.sha256(
                result_bytes
            ).hexdigest()
            put(matched["result_artifact"]["path"], result_bytes)

        sidecar = native_latency_sidecar()
        latency_digest = hashlib.sha256(latency_bytes).hexdigest()
        sidecar["artifact"]["sha256"] = latency_digest
        sidecar["rows_sha256"] = latency_digest
        sidecar["retire_order_event_ids_sha256"] = canonical_sha(identifiers)
        sidecar["sorted_event_ids_sha256"] = canonical_sha(identifiers)
        sidecar["latency_cycles"] = {
            "count": POPULATION_COUNT, "mean": 1.0,
            "p50": 1, "p95": 1, "p99": 1, "max": 1,
        }
        sidecar["latency_ns"] = {
            "count": POPULATION_COUNT, "mean": 2.0,
            "p50": 2, "p95": 2, "p99": 2, "max": 2,
        }
        put(sidecar["artifact"]["path"], latency_bytes)

        self.authority = authority
        self.common = common
        self.paths = path_values
        self.sidecar = sidecar
        self.commit = "1" * 40
        self.receipt = build_functional_receipt(
            status="COMPLETE",
            input_authority=authority,
            common_population=common,
            paths=path_values,
            native_latency_sidecar=sidecar,
            claim_scope=claims("PASS_BOUND_SOFTWARE_ASSAY"),
            artifact_root=self.root,
            bridge_commit_authority=self.commit,
        )
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        for patcher in reversed(self.patchers):
            patcher.stop()
        self.temporary.cleanup()


def receipt(status="HOLD"):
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


def rebuild_complete(fixture):
    return build_functional_receipt(
        status="COMPLETE",
        input_authority=fixture.authority,
        common_population=fixture.common,
        paths=fixture.paths,
        native_latency_sidecar=fixture.sidecar,
        claim_scope=claims("PASS_BOUND_SOFTWARE_ASSAY"),
        artifact_root=fixture.root,
        bridge_commit_authority=fixture.commit,
    )


def reseal(value):
    body = deepcopy(value)
    body.pop("result_seal", None)
    return seal_functional_receipt(body)


class FunctionalReceiptHappyPathTests(unittest.TestCase):
    def test_builder_seals_complete_and_hold_receipts(self):
        held = receipt("HOLD")
        with CompleteArtifacts() as fixture:
            complete = fixture.receipt
            self.assertIs(
                validate_functional_receipt(
                    complete, artifact_root=fixture.root,
                    bridge_commit_authority=fixture.commit,
                ),
                complete,
            )
            payload = canonical_functional_receipt_bytes(
                complete, artifact_root=fixture.root,
                bridge_commit_authority=fixture.commit,
            )
            self.assertTrue(payload.endswith(b"\n"))
        self.assertEqual(complete["schema"], RECEIPT_SCHEMA)
        self.assertEqual(
            held["claim_scope"]["software_cav_functional"], "HOLD_NOT_EXECUTED"
        )
        self.assertEqual(
            canonical_functional_receipt_bytes(held),
            json.dumps(
                held, sort_keys=True, separators=(",", ":"), ensure_ascii=True
            ).encode("ascii") + b"\n",
        )

    def test_builder_snapshots_caller_values(self):
        authority = input_authority()
        built = build_functional_receipt(
            status="HOLD",
            input_authority=authority,
            common_population=common_population(),
            paths=paths(),
            native_latency_sidecar=native_latency_sidecar(),
            claim_scope=claims("HOLD_NOT_EXECUTED"),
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
        self.assertIn("Python validator is authoritative", schema["$comment"])
        self.assertEqual(
            schema["$defs"]["xRange"]["items"]["maximum"], GRID_WIDTH - 1
        )
        self.assertEqual(
            schema["$defs"]["indexRange"]["items"]["maximum"],
            GRID_CELL_COUNT - 1,
        )
        cycle_rules = schema["$defs"]["inputAuthority"]["properties"][
            "cyclemask"
        ]["allOf"]
        self.assertEqual(len(cycle_rules), 2)

    def test_actual_rtl_receipt_pin_matches_committed_bytes(self):
        native_receipt = ROOT / PINNED_NATIVE_RECEIPT_PATH
        self.assertEqual(
            hashlib.sha256(native_receipt.read_bytes()).hexdigest(),
            PINNED_NATIVE_RECEIPT_SHA256,
        )

    def test_complete_requires_root_and_hold_rejects_root(self):
        with self.assertRaises(FunctionalReceiptError):
            build_functional_receipt(
                status="COMPLETE", input_authority=input_authority(),
                common_population=common_population(), paths=paths(),
                native_latency_sidecar=native_latency_sidecar(),
                claim_scope=claims("PASS_BOUND_SOFTWARE_ASSAY"),
            )
        with tempfile.TemporaryDirectory() as temporary:
            with self.assertRaises(FunctionalReceiptError):
                build_functional_receipt(
                    status="HOLD", input_authority=input_authority(),
                    common_population=common_population(), paths=paths(),
                    native_latency_sidecar=native_latency_sidecar(),
                    claim_scope=claims("HOLD_NOT_EXECUTED"),
                    artifact_root=Path(temporary),
                )

    def test_world_grid_is_world_only_and_excludes_bypass(self):
        with CompleteArtifacts() as fixture:
            for path_id in PATH_ORDER:
                path = fixture.receipt["paths"][path_id]
                grid = path["world_grid"]
                frames = path["cav"]["coordinate_frame_counts"]
                self.assertEqual(grid["input_coordinate_frame"], "WORLD")
                self.assertEqual(grid["row_count"], frames["WORLD"])
                self.assertEqual(
                    grid["excluded_sensor_fixed_count"], frames["SENSOR_FIXED"]
                )
                self.assertEqual(grid["row_count"], 8000)
                self.assertEqual(grid["excluded_sensor_fixed_count"], 503)


class FunctionalReceiptArtifactRedTeamTests(unittest.TestCase):
    def test_bridge_commit_can_bind_current_artifact_root_head(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            subprocess.run(
                ["git", "-C", str(root), "config", "user.email", "receipt@test.invalid"],
                check=True,
            )
            subprocess.run(
                ["git", "-C", str(root), "config", "user.name", "Receipt Test"],
                check=True,
            )
            marker = root / "marker"
            marker.write_text("authority\n", encoding="ascii")
            subprocess.run(["git", "-C", str(root), "add", "marker"], check=True)
            subprocess.run(
                ["git", "-C", str(root), "commit", "-q", "-m", "authority"],
                check=True,
            )
            head = subprocess.check_output(
                ["git", "-C", str(root), "rev-parse", "HEAD"], text=True
            ).strip()
            self.assertEqual(
                functional_module._bridge_commit_source(root, head, None),
                "CURRENT_REPOSITORY_HEAD",
            )

    def test_complete_rechecks_root_files_and_commit_authority(self):
        with CompleteArtifacts() as fixture:
            with self.assertRaises(FunctionalReceiptError):
                validate_functional_receipt(fixture.receipt)
            with self.assertRaises(FunctionalReceiptError):
                validate_functional_receipt(
                    fixture.receipt, artifact_root=fixture.root,
                    bridge_commit_authority="2" * 40,
                )
            target = fixture.root / fixture.authority["artifacts"]["world_grid"]["path"]
            target.write_bytes(target.read_bytes() + b"tamper")
            with self.assertRaises(FunctionalReceiptError):
                validate_functional_receipt(
                    fixture.receipt, artifact_root=fixture.root,
                    bridge_commit_authority=fixture.commit,
                )

    def test_complete_rejects_missing_authority_file(self):
        with CompleteArtifacts() as fixture:
            relative = fixture.authority["artifacts"]["axis_audit"]["path"]
            (fixture.root / relative).unlink()
            with self.assertRaises(FunctionalReceiptError):
                validate_functional_receipt(
                    fixture.receipt, artifact_root=fixture.root,
                    bridge_commit_authority=fixture.commit,
                )

    def test_pinned_native_transport_digest_must_match_transport_authority(self):
        with CompleteArtifacts() as fixture:
            native = {
                "artifact_digests": {
                    "transport_outcomes_jsonl_sha256": sha("wrong-transport")
                }
            }
            payload = json.dumps(native, sort_keys=True).encode("ascii")
            digest = hashlib.sha256(payload).hexdigest()
            target = fixture.root / PINNED_NATIVE_RECEIPT_PATH
            target.write_bytes(payload)
            fixture.authority["artifacts"]["native_observation_receipt"][
                "sha256"
            ] = digest
            with patch.object(
                functional_module, "PINNED_NATIVE_RECEIPT_SHA256", digest
            ):
                with self.assertRaises(FunctionalReceiptError):
                    rebuild_complete(fixture)

    def test_latency_rows_are_replayed_not_trusted_from_summary(self):
        with CompleteArtifacts() as fixture:
            relative = fixture.sidecar["artifact"]["path"]
            target = fixture.root / relative
            rows = [json.loads(line) for line in target.read_bytes().splitlines()]
            rows[0]["latency_cycles"] = 2
            payload = b"".join(canonical_json_bytes(row) for row in rows)
            digest = hashlib.sha256(payload).hexdigest()
            target.write_bytes(payload)
            fixture.sidecar["artifact"]["sha256"] = digest
            fixture.sidecar["rows_sha256"] = digest
            with self.assertRaises(FunctionalReceiptError):
                rebuild_complete(fixture)

    def test_latency_event_population_and_order_are_replayed(self):
        mutations = ("duplicate_id", "swapped_order")
        for mutation in mutations:
            with self.subTest(mutation=mutation), CompleteArtifacts() as fixture:
                target = fixture.root / fixture.sidecar["artifact"]["path"]
                rows = [json.loads(line) for line in target.read_bytes().splitlines()]
                if mutation == "duplicate_id":
                    rows[1]["event_id"] = rows[0]["event_id"]
                else:
                    rows[0], rows[1] = rows[1], rows[0]
                payload = b"".join(canonical_json_bytes(row) for row in rows)
                digest = hashlib.sha256(payload).hexdigest()
                target.write_bytes(payload)
                fixture.sidecar["artifact"]["sha256"] = digest
                fixture.sidecar["rows_sha256"] = digest
                fixture.sidecar["retire_order_event_ids_sha256"] = canonical_sha(
                    [row["event_id"] for row in rows]
                )
                fixture.sidecar["sorted_event_ids_sha256"] = canonical_sha(
                    sorted(row["event_id"] for row in rows)
                )
                with self.assertRaises(FunctionalReceiptError):
                    rebuild_complete(fixture)

    def test_grid_rows_are_replayed_for_index_and_summary(self):
        with CompleteArtifacts() as fixture:
            grid = fixture.paths["RAW-CAV"]["world_grid"]
            target = fixture.root / grid["artifact"]["path"]
            rows = [json.loads(line) for line in target.read_bytes().splitlines()]
            rows[0]["index"] = 1
            payload = b"".join(canonical_json_bytes(row) for row in rows)
            digest = hashlib.sha256(payload).hexdigest()
            target.write_bytes(payload)
            for path_id in PATH_ORDER:
                fixture.paths[path_id]["world_grid"]["artifact"]["sha256"] = digest
                fixture.paths[path_id]["world_grid"]["coordinate_rows_sha256"] = digest
                result_artifact = fixture.paths[path_id]["matched_evaluation"][
                    "result_artifact"
                ]
                result_path = fixture.root / result_artifact["path"]
                result = json.loads(result_path.read_bytes())
                result["world_grid_coordinate_rows_sha256"] = digest
                result_bytes = canonical_json_bytes(result)
                result_path.write_bytes(result_bytes)
                result_artifact["sha256"] = hashlib.sha256(result_bytes).hexdigest()
            with self.assertRaises(FunctionalReceiptError):
                rebuild_complete(fixture)

    def test_result_artifact_values_are_bound_not_only_hashed(self):
        with CompleteArtifacts() as fixture:
            result_artifact = fixture.paths["AER_OCC-CAV"]["matched_evaluation"][
                "result_artifact"
            ]
            target = fixture.root / result_artifact["path"]
            result = json.loads(target.read_bytes())
            result["cav"]["ray_rows_sha256"] = sha("forged-rays")
            payload = canonical_json_bytes(result)
            target.write_bytes(payload)
            result_artifact["sha256"] = hashlib.sha256(payload).hexdigest()
            with self.assertRaises(FunctionalReceiptError):
                rebuild_complete(fixture)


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
            lambda row: row["input_authority"]["artifacts"]["cav_adapter"].__setitem__("path", "authority//cav_adapter.py"),
            lambda row: row["input_authority"]["artifacts"]["cav_adapter"].__setitem__("path", "authority/cav\x00adapter.py"),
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
            lambda row: row.__setitem__("status", "COMPLETE"),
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
