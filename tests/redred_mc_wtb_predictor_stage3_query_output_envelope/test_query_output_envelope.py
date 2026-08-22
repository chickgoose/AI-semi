from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
import json
import math
from pathlib import Path
import unittest

from jsonschema.validators import validator_for

from benchmarks.redred_mc_wtb_predictor_stage3 import (
    candidate_authority,
    dspb_output,
    pll_output,
    query_output_envelope as envelope_module,
    rg3_output,
)
from benchmarks.redred_mc_wtb_predictor_stage3.execution_authority import (
    Stage3ExecutionAuthorityError,
    build_stage3_execution_input,
)
from benchmarks.redred_mc_wtb_predictor_stage3.query_output_envelope import (
    GENERIC_QUERY_OUTPUT_ENVELOPE_HOLD_SCHEMA,
    NATIVE_STREAM_AUTHORITY_SCHEMA,
    PRODUCTION_STATUS,
    QueryOutputEnvelopeError,
    VerifiedWarmupEvidence,
    build_generic_query_output_envelope_hold,
    build_native_stream_authority,
    build_warmup_evidence_artifacts,
    verify_generic_query_output_envelope_hold,
    verify_warmup_evidence_artifacts,
)
from benchmarks.redred_mc_wtb_so3_axis_audit.evaluator import (
    NeutralEventInput,
    NeutralPoseInput,
    NeutralRegistryWindow,
    canonical_event_content_sha256,
    canonical_pose_value_sha256,
    evaluate_current_cav_registry,
)
from benchmarks.redred_mc_wtb_stage4_contract import canonical_sha256
from benchmarks.redred_mc_wtb_stage4_cyclemodel import (
    pose_timestamp_to_cycle,
    run_cycle_model,
)


ROOT = Path(__file__).resolve().parents[2]
SOURCE_ADAPTER_SHA256 = "7" * 64
GENERIC_WINDOW_ID = "X_POSITIVE_HIGH_rank00"
REAL_PRODUCTION_WINDOW_ID = "shapes_rotation/query_start_ns=43321000000"


@dataclass(frozen=True)
class LogicalIngressProfile:
    profile_id: str = "TEST_QUERY_ENVELOPE_8X2_V1"
    raw_ingress_lanes: int = 8
    ingress_staging_entries: int = 8
    event_service_lanes: int = 2
    scope: str = "MODEL_ONLY_LOGICAL_REPLAY"

    def to_mapping(self):
        return {
            "schema": "test.query_envelope.logical_ingress/v1",
            "profile_id": self.profile_id,
            "raw_ingress_lanes": self.raw_ingress_lanes,
            "ingress_staging_entries": self.ingress_staging_entries,
            "event_service_lanes": self.event_service_lanes,
            "scope": self.scope,
        }


def _logical_cycle_runner(**arguments):
    arguments.pop("ingress_profile")
    return run_cycle_model(**arguments)


class OneShotRows:
    """Non-materializable iterator that records exactly what was consumed."""

    def __init__(self, rows):
        self._rows = rows
        self._started = False
        self.yielded_ids = []

    def __iter__(self):
        if self._started:
            raise AssertionError("iterator traversed twice")
        self._started = True
        for row in self._rows:
            self.yielded_ids.append(row["decision"]["event_id"])
            yield row

    def __len__(self):
        raise AssertionError("iterator was materialized")

    def __getitem__(self, _index):
        raise AssertionError("iterator was indexed")


def _rotation_z(angle):
    return (0.0, 0.0, math.sin(0.5 * angle), math.cos(0.5 * angle))


def _ray(angle):
    return (math.cos(angle), math.sin(angle), 0.0)


def _pose(pose_id, timestamp_ns, start_ns, angle):
    quaternion = _rotation_z(angle)
    return NeutralPoseInput(
        pose_id,
        timestamp_ns,
        pose_timestamp_to_cycle(timestamp_ns, start_ns),
        quaternion,
        canonical_pose_value_sha256(pose_id, timestamp_ns, quaternion),
    )


def _event(event_id, timestamp_ns, query_ns, angle, pose_id):
    sensor_ray = _ray(angle)
    is_query = timestamp_ns >= query_ns
    polarity = event_id % 2
    return NeutralEventInput(
        event_id,
        timestamp_ns,
        polarity,
        is_query,
        sensor_ray,
        pose_id,
        canonical_event_content_sha256(
            event_id, timestamp_ns, polarity, is_query, sensor_ray, pose_id,
        ),
    )


def _fixture(window_id=GENERIC_WINDOW_ID):
    start = 0
    query = 50_000_000
    registry = (
        NeutralRegistryWindow(
            window_id, start, query, query + 500_000,
        ),
    )
    angles = tuple(
        math.radians(value)
        for value in (0, 1, 3, 6, 10, 15, 21, 28, 36, 45)
    )
    poses = {
        window_id: tuple(
            _pose(index, start + index * 5_000_000, start, angle)
            for index, angle in enumerate(angles)
        )
    }
    events = {
        window_id: (
            _event(20_000_001, 45_000_000, query, 0.00, 8),
            _event(20_000_002, 45_000_000, query, 0.01, 8),
            _event(20_000_003, 49_200_000, query, 0.02, 9),
            _event(20_000_004, 49_800_000, query, 0.03, 9),
            _event(30_000_001, query, query, 0.04, 9),
            _event(30_000_002, query, query, 0.05, 9),
        )
    }
    baseline = evaluate_current_cav_registry(registry, events, poses)
    execution = build_stage3_execution_input(
        registry,
        events,
        poses,
        source_events_authority={
            "source_events_path": "external/new108/events.txt",
            "source_events_sha256": "1" * 64,
            "source_events_size_bytes": 1234,
            "source_events_line_count": 6,
        },
        cycle_profile=LogicalIngressProfile(),
        cycle_runner=_logical_cycle_runner,
        repo_root=ROOT,
    )

    @dataclass(frozen=True)
    class Bundle:
        neutral_registry: tuple
        event_streams: dict
        pose_streams: dict
        provenance_seal: dict

    bundle = Bundle(
        registry, events, poses, {"aggregate_sha256": SOURCE_ADAPTER_SHA256},
    )
    native = {
        "RG3": rg3_output.generate_locked_rg3_output(
            registry, events, poses, SOURCE_ADAPTER_SHA256,
        ),
        "DSPB": dspb_output.generate_dspb_candidate_output(
            registry, events, poses, SOURCE_ADAPTER_SHA256,
        ),
        "PLL": pll_output.generate_locked_pll_output(bundle, baseline),
    }
    return execution, native


def _rows(native, execution, query):
    by_id = {
        event["event_id"]: event
        for window in execution["windows"]
        for event in window["events"]
    }
    result = []
    for window in native["windows"]:
        for decision in window["events"]:
            if by_id[decision["event_id"]]["is_query"] is query:
                result.append({
                    "window_id": window["window_id"],
                    "decision": deepcopy(decision),
                })
    return result


def _reseal(row, field):
    row[field] = canonical_sha256({
        key: value for key, value in row.items() if key != field
    })


def _reseal_envelope(envelope):
    for window in envelope["windows"]:
        for record in window["query_records"]:
            _reseal(record, "record_sha256")
        ids = [record["event_id"] for record in window["query_records"]]
        window["query_event_count"] = len(ids)
        window["ordered_query_event_ids_sha256"] = canonical_sha256(ids)
        window["query_records_sha256"] = canonical_sha256(window["query_records"])
    ids = [
        record["event_id"]
        for window in envelope["windows"]
        for record in window["query_records"]
    ]
    envelope["query_event_count"] = len(ids)
    envelope["ordered_query_event_ids_sha256"] = canonical_sha256(ids)
    envelope["windows_sha256"] = canonical_sha256(envelope["windows"])
    _reseal(envelope, "aggregate_sha256")


class QueryOutputEnvelopeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.execution, cls.native = _fixture()

    def _products(self, name):
        manifest = candidate_authority.build_candidate_authority(name, ROOT)
        authority = build_native_stream_authority(
            self.execution,
            manifest,
            source_adapter_aggregate_sha256=SOURCE_ADAPTER_SHA256,
            repo_root=ROOT,
        )
        first = OneShotRows(_rows(self.native[name], self.execution, False))
        artifacts = build_warmup_evidence_artifacts(
            self.execution,
            authority,
            first,
            source_adapter_aggregate_sha256=SOURCE_ADAPTER_SHA256,
            repo_root=ROOT,
        )
        replay = OneShotRows(_rows(self.native[name], self.execution, False))
        verified = verify_warmup_evidence_artifacts(
            artifacts,
            self.execution,
            authority,
            replay,
            source_adapter_aggregate_sha256=SOURCE_ADAPTER_SHA256,
            repo_root=ROOT,
        )
        query = OneShotRows(_rows(self.native[name], self.execution, True))
        envelope = build_generic_query_output_envelope_hold(
            self.execution,
            authority,
            query,
            verified,
            source_adapter_aggregate_sha256=SOURCE_ADAPTER_SHA256,
            repo_root=ROOT,
        )
        return authority, artifacts, verified, envelope, first, replay, query

    def test_actual_rg3_dspb_pll_authorities_ids_and_native_rows_pass(self):
        for name in candidate_authority.CANDIDATE_NAMES:
            with self.subTest(candidate=name):
                authority, _, _, envelope, _, _, _ = self._products(name)
                self.assertEqual(authority["schema"], NATIVE_STREAM_AUTHORITY_SCHEMA)
                self.assertEqual(
                    authority["native_candidate_id"],
                    candidate_authority.candidate_native_id(name),
                )
                self.assertEqual(
                    authority["native_output_schema"], self.native[name]["schema"],
                )
                self.assertEqual(
                    envelope["schema"], GENERIC_QUERY_OUTPUT_ENVELOPE_HOLD_SCHEMA,
                )
                self.assertEqual(envelope["windows"][0]["window_id"], GENERIC_WINDOW_ID)
                self.assertEqual(
                    [row["event_id"] for row in envelope["windows"][0]["query_records"]],
                    [30_000_001, 30_000_002],
                )

    def test_nonmaterializable_warmup_is_consumed_once_and_never_serialized(self):
        _, artifacts, _, envelope, first, replay, query = self._products("RG3")
        self.assertEqual(first.yielded_ids, [20_000_001, 20_000_002, 20_000_003, 20_000_004])
        self.assertEqual(replay.yielded_ids, first.yielded_ids)
        self.assertEqual(query.yielded_ids, [30_000_001, 30_000_002])
        self.assertIn("banks", artifacts[0]["reference_snapshot"])
        self.assertNotIn("transcript", envelope["windows"][0])
        self.assertNotIn("reference_snapshot", envelope["windows"][0])
        serialized = json.dumps(envelope, sort_keys=True)
        for event_id in first.yielded_ids:
            self.assertNotIn('"event_id": %d' % event_id, serialized)

    def test_source_adapter_and_execution_input_authorities_are_distinct(self):
        authority, _, _, envelope, _, _, _ = self._products("PLL")
        self.assertEqual(
            authority["source_adapter_aggregate_sha256"], SOURCE_ADAPTER_SHA256,
        )
        self.assertEqual(
            authority["execution_input_aggregate_sha256"],
            self.execution["aggregate_sha256"],
        )
        self.assertNotEqual(
            envelope["source_adapter_aggregate_sha256"],
            envelope["execution_input_aggregate_sha256"],
        )
        with self.assertRaises(QueryOutputEnvelopeError):
            build_warmup_evidence_artifacts(
                self.execution,
                authority,
                _rows(self.native["PLL"], self.execution, False),
                source_adapter_aggregate_sha256="8" * 64,
                repo_root=ROOT,
            )

    def test_coordinated_authority_reseals_cannot_substitute_schema_id_or_hashes(self):
        authority, _, verified, _, _, _, _ = self._products("RG3")
        mutations = {
            "native_output_schema": dspb_output.CANDIDATE_OUTPUT_SCHEMA,
            "native_candidate_id": candidate_authority.candidate_native_id("DSPB"),
            "candidate_executable_sha256": "2" * 64,
            "candidate_config_sha256": "3" * 64,
            "candidate_dependency_aggregate_sha256": "4" * 64,
            "execution_input_aggregate_sha256": "5" * 64,
        }
        for field, replacement in mutations.items():
            with self.subTest(field=field):
                changed = deepcopy(authority)
                changed[field] = replacement
                _reseal(changed, "authority_sha256")
                with self.assertRaises(QueryOutputEnvelopeError):
                    build_generic_query_output_envelope_hold(
                        self.execution,
                        changed,
                        _rows(self.native["RG3"], self.execution, True),
                        verified,
                        source_adapter_aggregate_sha256=SOURCE_ADAPTER_SHA256,
                        repo_root=ROOT,
                    )

    def test_actual_warmup_transcript_and_reference_snapshot_reseal_fail(self):
        authority, artifacts, _, _, _, _, _ = self._products("DSPB")
        mutations = []
        transcript = deepcopy(artifacts)
        transcript[0]["transcript"]["warmup_decisions_sha256"] = "9" * 64
        _reseal(transcript[0]["transcript"], "transcript_sha256")
        _reseal(transcript[0], "evidence_sha256")
        mutations.append(transcript)
        snapshot = deepcopy(artifacts)
        snapshot[0]["reference_snapshot"]["banks"][0][0]["ray"] = [0.0, 1.0, 0.0]
        _reseal(snapshot[0]["reference_snapshot"], "snapshot_sha256")
        _reseal(snapshot[0], "evidence_sha256")
        mutations.append(snapshot)
        for changed in mutations:
            with self.assertRaises(QueryOutputEnvelopeError):
                verify_warmup_evidence_artifacts(
                    changed,
                    self.execution,
                    authority,
                    _rows(self.native["DSPB"], self.execution, False),
                    source_adapter_aggregate_sha256=SOURCE_ADAPTER_SHA256,
                    repo_root=ROOT,
                )

    def test_native_closed_schema_and_coordinated_reseal_mutations_fail(self):
        authority, _, verified, _, _, _, _ = self._products("PLL")
        base = _rows(self.native["PLL"], self.execution, True)
        mutations = []
        extra = deepcopy(base)
        extra[0]["decision"]["unexpected"] = True
        _reseal(extra[0]["decision"], "decision_sha256")
        mutations.append(extra)
        relabel = deepcopy(base)
        relabel[0]["decision"]["event_id"] = 30_000_002
        _reseal(relabel[0]["decision"], "decision_sha256")
        mutations.append(relabel)
        scored = deepcopy(base)
        scored[0]["decision"]["score"] = 0.0
        _reseal(scored[0]["decision"], "decision_sha256")
        mutations.append(scored)
        for changed in mutations:
            with self.assertRaises(QueryOutputEnvelopeError):
                build_generic_query_output_envelope_hold(
                    self.execution,
                    authority,
                    changed,
                    verified,
                    source_adapter_aggregate_sha256=SOURCE_ADAPTER_SHA256,
                    repo_root=ROOT,
                )

    def test_query_drop_duplicate_reorder_and_envelope_reseal_fail(self):
        authority, _, verified, envelope, _, _, _ = self._products("RG3")
        base = _rows(self.native["RG3"], self.execution, True)
        for changed in (base[:-1], base + base[-1:], list(reversed(base))):
            with self.assertRaises(QueryOutputEnvelopeError):
                build_generic_query_output_envelope_hold(
                    self.execution,
                    authority,
                    changed,
                    verified,
                    source_adapter_aggregate_sha256=SOURCE_ADAPTER_SHA256,
                    repo_root=ROOT,
                )
        changed_envelope = deepcopy(envelope)
        changed_envelope["windows"][0]["query_records"] = changed_envelope[
            "windows"
        ][0]["query_records"][:1]
        _reseal_envelope(changed_envelope)
        with self.assertRaises(QueryOutputEnvelopeError):
            verify_generic_query_output_envelope_hold(
                changed_envelope,
                self.execution,
                authority,
                base,
                verified,
                source_adapter_aggregate_sha256=SOURCE_ADAPTER_SHA256,
                repo_root=ROOT,
            )

    def test_verified_token_cannot_be_forged_from_bare_digests(self):
        authority, artifacts, _, _, _, _, _ = self._products("RG3")
        forged = VerifiedWarmupEvidence(
            self.execution["aggregate_sha256"],
            authority["authority_sha256"],
            artifacts,
            canonical_sha256(artifacts),
            object(),
        )
        with self.assertRaises(QueryOutputEnvelopeError):
            build_generic_query_output_envelope_hold(
                self.execution,
                authority,
                _rows(self.native["RG3"], self.execution, True),
                forged,
                source_adapter_aggregate_sha256=SOURCE_ADAPTER_SHA256,
                repo_root=ROOT,
            )

    def test_committed_json_schema_is_closed(self):
        schema_path = ROOT / (
            "benchmarks/redred_mc_wtb_predictor_stage3/"
            "query_output_envelope.schema.json"
        )
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        validator = validator_for(schema)
        validator.check_schema(schema)
        self.assertEqual(
            schema["$id"], GENERIC_QUERY_OUTPUT_ENVELOPE_HOLD_SCHEMA,
        )
        self.assertFalse(schema["additionalProperties"])
        self.assertFalse(schema["$defs"]["window"]["additionalProperties"])
        self.assertFalse(schema["$defs"]["record"]["additionalProperties"])
        for candidate in ("rg3Decision", "dspbDecision", "pllDecision"):
            self.assertFalse(schema["$defs"][candidate]["additionalProperties"])
        for name in candidate_authority.CANDIDATE_NAMES:
            with self.subTest(candidate=name):
                validator(schema).validate(self._products(name)[3])

    def test_real_selector_window_id_keeps_production_api_on_hold(self):
        self.assertEqual(
            PRODUCTION_STATUS,
            "HOLD_EXECUTION_AUTHORITY_REJECTS_SELECTOR_WINDOW_IDS",
        )
        self.assertFalse(hasattr(envelope_module, "build_query_output_envelope"))
        with self.assertRaises(Stage3ExecutionAuthorityError):
            _fixture(REAL_PRODUCTION_WINDOW_ID)


if __name__ == "__main__":
    unittest.main()
