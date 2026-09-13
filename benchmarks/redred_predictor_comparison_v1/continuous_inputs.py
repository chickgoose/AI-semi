"""Score-blind full-recording UZH inputs for continuous predictor replay.

Production event and pose iterators expose only the fields accepted by a4's
``ContinuousReplay``.  Each authenticates its complete raw source member at
EOF.  Independent interpolated ground truth is available only from the
separate post-seal entry point near the end of this module.
"""

from __future__ import annotations

from bisect import bisect_left
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import hashlib
import json
import math
from pathlib import Path
import re
from typing import Dict, Iterable, Iterator, Mapping, Optional, Tuple

from benchmarks.redred_mc_wtb_stage4_assay.source import (
    OFFICIAL_SOURCE_PINS,
    Calibration,
    PoseSample,
    SourcePins,
    canonicalize_quaternion,
    iter_event_samples,
    parse_calibration_bytes,
    sensor_ray,
    shortest_arc_slerp,
)
from benchmarks.redred_mc_wtb_stage4_contract import (
    canonical_json_bytes,
    canonical_sha256,
)
from benchmarks.redred_mc_wtb_stage4_cyclemodel import (
    CLOCK_PERIOD_PS,
    pose_timestamp_to_cycle,
    timestamp_to_cycle,
)


ASSAY = "NEW_DEVELOPMENT_CONTINUOUS_V1"
OFFICIAL_STREAM_ID = "shapes_rotation/full_chronological"
_SHA256_RE = re.compile(r"[0-9a-f]{64}\Z")
_POSE_TIMESTAMP_RE = re.compile(rb"(?:0|[1-9][0-9]*)\.[0-9]{9}\Z")


class ContinuousInputError(ValueError):
    """A metadata, source, EOF coverage, or post-seal invariant failed."""


@dataclass(frozen=True)
class ContinuousMetadata:
    stream_id: str
    start_ns: int
    end_ns_exclusive: int
    event_count: int
    first_event_timestamp_ns: int
    last_event_timestamp_ns: int
    pose_count: int
    first_pose_timestamp_ns: int
    last_pose_timestamp_ns: int
    events_size_bytes: int
    poses_size_bytes: int
    calibration_size_bytes: int

    def __post_init__(self) -> None:
        if type(self.stream_id) is not str or not self.stream_id:
            raise ContinuousInputError("stream_id must be non-empty text")
        for field in (
            "start_ns",
            "end_ns_exclusive",
            "event_count",
            "first_event_timestamp_ns",
            "last_event_timestamp_ns",
            "pose_count",
            "first_pose_timestamp_ns",
            "last_pose_timestamp_ns",
            "events_size_bytes",
            "poses_size_bytes",
            "calibration_size_bytes",
        ):
            value = getattr(self, field)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ContinuousInputError("%s must be a non-negative integer" % field)
        if self.event_count < 1 or self.pose_count < 1:
            raise ContinuousInputError("continuous source counts must be positive")
        if (
            min(self.first_event_timestamp_ns, self.first_pose_timestamp_ns)
            != self.start_ns
        ):
            raise ContinuousInputError("continuous start must equal the first source timestamp")
        if (
            max(self.last_event_timestamp_ns, self.last_pose_timestamp_ns) + 1
            != self.end_ns_exclusive
        ):
            raise ContinuousInputError(
                "continuous end must be one ns past the last source timestamp"
            )
        if not (
            self.first_event_timestamp_ns <= self.last_event_timestamp_ns
            and self.first_pose_timestamp_ns <= self.last_pose_timestamp_ns
        ):
            raise ContinuousInputError("continuous source endpoints regress")
        if min(
            self.events_size_bytes,
            self.poses_size_bytes,
            self.calibration_size_bytes,
        ) < 1:
            raise ContinuousInputError("continuous source sizes must be positive")

    def to_mapping(self) -> Mapping[str, object]:
        return {
            "stream_id": self.stream_id,
            "start_ns": self.start_ns,
            "end_ns_exclusive": self.end_ns_exclusive,
            "event_count": self.event_count,
            "first_event_timestamp_ns": self.first_event_timestamp_ns,
            "last_event_timestamp_ns": self.last_event_timestamp_ns,
            "pose_count": self.pose_count,
            "first_pose_timestamp_ns": self.first_pose_timestamp_ns,
            "last_pose_timestamp_ns": self.last_pose_timestamp_ns,
            "events_size_bytes": self.events_size_bytes,
            "poses_size_bytes": self.poses_size_bytes,
            "calibration_size_bytes": self.calibration_size_bytes,
            "clock_period_ps": CLOCK_PERIOD_PS,
        }


OFFICIAL_METADATA = ContinuousMetadata(
    stream_id=OFFICIAL_STREAM_ID,
    start_ns=0,
    end_ns_exclusive=59_807_415_761,
    event_count=23_126_288,
    first_event_timestamp_ns=0,
    last_event_timestamp_ns=59_798_386_001,
    pose_count=11_883,
    first_pose_timestamp_ns=21_819_287,
    last_pose_timestamp_ns=59_807_415_760,
    events_size_bytes=509_907_771,
    poses_size_bytes=1_379_205,
    calibration_size_bytes=128,
)


@dataclass(frozen=True)
class PreparedContinuousSources:
    events_path: Path
    poses_path: Path
    calibration_path: Path
    calibration: Calibration
    pins: SourcePins
    metadata: ContinuousMetadata


class _CapturedStream:
    def __init__(self, stream: object) -> None:
        self._stream = stream
        self.current = b""
        self.count = 0
        self.size = 0
        self.digest = hashlib.sha256()

    def __iter__(self) -> Iterator[bytes]:
        for raw in self._stream:  # type: ignore[union-attr]
            self.current = raw
            self.count += 1
            self.size += len(raw)
            self.digest.update(raw)
            yield raw


class ContinuousCoverageAudit:
    """Shared EOF gate for independently consumed event and pose iterators."""

    def __init__(self, sources: PreparedContinuousSources) -> None:
        self._sources = sources
        self._members: Dict[str, Mapping[str, object]] = {}
        self._receipt: Optional[Mapping[str, object]] = None

    def _member_complete(self, role: str, row: Mapping[str, object]) -> None:
        if role in self._members or self._receipt is not None:
            raise ContinuousInputError("continuous source member completed twice")
        self._members[role] = dict(row)
        if set(self._members) == {"events", "poses"}:
            sources = self._sources
            body = {
                "schema": "redred.predictor_comparison_v1.continuous_source_coverage/v1",
                "assay": ASSAY,
                "metadata": sources.metadata.to_mapping(),
                "metadata_sha256": canonical_sha256(sources.metadata.to_mapping()),
                "source_member_sha256": {
                    "events": sources.pins.events_sha256,
                    "poses": sources.pins.groundtruth_sha256,
                    "calibration": sources.pins.calibration_sha256,
                },
                "calibration_authenticated_before_stream": True,
                "members": dict(self._members),
                "source_coverage_complete": True,
                "score_truth_or_labels_present": False,
            }
            self._receipt = dict(body, aggregate_sha256=canonical_sha256(body))

    @property
    def complete(self) -> bool:
        return self._receipt is not None

    def to_mapping(self) -> Mapping[str, object]:
        if self._receipt is None:
            raise ContinuousInputError(
                "continuous coverage requires complete event and pose EOF authentication"
            )
        return dict(self._receipt)


class ContinuousInputs:
    """Single-use score-blind arguments for a4 ``ContinuousReplay``."""

    def __init__(
        self,
        sources: PreparedContinuousSources,
        events: Iterator[Mapping[str, object]],
        poses: Iterator[Mapping[str, object]],
        audit: ContinuousCoverageAudit,
    ) -> None:
        self.sources = sources
        self.events = events
        self.poses = poses
        self._audit = audit
        self._arguments_claimed = False

    @property
    def metadata(self) -> ContinuousMetadata:
        return self.sources.metadata

    def replay_arguments(self) -> Mapping[str, object]:
        if self._arguments_claimed:
            raise ContinuousInputError("continuous replay arguments are single-use")
        self._arguments_claimed = True
        metadata = self.metadata
        return {
            "stream_id": metadata.stream_id,
            "events": self.events,
            "poses": self.poses,
            "start_ns": metadata.start_ns,
            "end_ns": metadata.end_ns_exclusive,
            "expected_event_count": metadata.event_count,
            "expected_pose_count": metadata.pose_count,
        }

    @property
    def coverage_complete(self) -> bool:
        return self._audit.complete

    def coverage_attestation(self) -> Mapping[str, object]:
        return self._audit.to_mapping()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    try:
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
    except OSError as exc:
        raise ContinuousInputError("cannot read %s" % path.name) from exc
    return digest.hexdigest()


def prepare_continuous_sources(
    dataset_directory: Path,
    *,
    pins: SourcePins,
    metadata: ContinuousMetadata,
) -> PreparedContinuousSources:
    """Check locked sizes/calibration without scanning events or poses."""

    if type(pins) is not SourcePins or type(metadata) is not ContinuousMetadata:
        raise ContinuousInputError("pins/metadata have the wrong exact type")
    root = Path(dataset_directory)
    events = root / "events.txt"
    poses = root / "groundtruth.txt"
    calibration_path = root / "calib.txt"
    for path in (events, poses, calibration_path):
        if not path.is_file():
            raise ContinuousInputError("missing source: %s" % path.name)
    expected_sizes = {
        events: metadata.events_size_bytes,
        poses: metadata.poses_size_bytes,
        calibration_path: metadata.calibration_size_bytes,
    }
    try:
        for path, expected in expected_sizes.items():
            if path.stat().st_size != expected:
                raise ContinuousInputError("%s size differs from metadata" % path.name)
        calibration_bytes = calibration_path.read_bytes()
    except OSError as exc:
        raise ContinuousInputError("cannot inspect continuous source") from exc
    if metadata.events_size_bytes != pins.events_size_bytes:
        raise ContinuousInputError("event size metadata differs from source pins")
    if hashlib.sha256(calibration_bytes).hexdigest() != pins.calibration_sha256:
        raise ContinuousInputError("calibration hash differs from source pins")
    try:
        calibration = parse_calibration_bytes(calibration_bytes)
    except ValueError as exc:
        raise ContinuousInputError("cannot parse locked calibration") from exc
    return PreparedContinuousSources(
        events, poses, calibration_path, calibration, pins, metadata
    )


def prepare_locked_shapes_sources(
    dataset_directory: Path,
) -> PreparedContinuousSources:
    return prepare_continuous_sources(
        dataset_directory,
        pins=OFFICIAL_SOURCE_PINS,
        metadata=OFFICIAL_METADATA,
    )


def _timestamp_ns(value: bytes, where: str) -> int:
    if _POSE_TIMESTAMP_RE.fullmatch(value) is None:
        raise ContinuousInputError("%s timestamp is not canonical" % where)
    try:
        scaled = Decimal(value.decode("ascii")) * Decimal(1_000_000_000)
    except (InvalidOperation, UnicodeError) as exc:
        raise ContinuousInputError("%s timestamp is invalid" % where) from exc
    integral = scaled.to_integral_value()
    if scaled != integral or integral < 0:
        raise ContinuousInputError("%s timestamp is not nonnegative integer ns" % where)
    return int(integral)


def _parse_pose_line(raw: bytes, pose_id: int) -> PoseSample:
    if not raw.endswith(b"\n"):
        raise ContinuousInputError("pose line %d lacks canonical LF" % (pose_id + 1))
    fields = raw[:-1].split(b" ")
    if len(fields) != 8 or any(not field for field in fields):
        raise ContinuousInputError("pose line %d field schema differs" % (pose_id + 1))
    timestamp_ns = _timestamp_ns(fields[0], "pose line %d" % (pose_id + 1))
    try:
        numeric = tuple(float(field) for field in fields[1:])
    except ValueError as exc:
        raise ContinuousInputError("pose line %d is not numeric" % (pose_id + 1)) from exc
    if not all(math.isfinite(value) for value in numeric):
        raise ContinuousInputError("pose line %d contains non-finite values" % (pose_id + 1))
    try:
        quaternion = canonicalize_quaternion(numeric[3:7])
    except ValueError as exc:
        raise ContinuousInputError("pose line %d quaternion is invalid" % (pose_id + 1)) from exc
    return PoseSample(pose_id, timestamp_ns, quaternion)


def _validate_member_eof(
    captured: _CapturedStream,
    *,
    role: str,
    expected_count: int,
    expected_size: int,
    expected_sha256: str,
    first_timestamp_ns: Optional[int],
    last_timestamp_ns: Optional[int],
    expected_first_timestamp_ns: int,
    expected_last_timestamp_ns: int,
    normalized_sha256: str,
) -> Mapping[str, object]:
    if captured.count != expected_count:
        raise ContinuousInputError("%s source count differs at EOF" % role)
    if captured.size != expected_size:
        raise ContinuousInputError("%s source size differs at EOF" % role)
    if captured.digest.hexdigest() != expected_sha256:
        raise ContinuousInputError("%s source hash differs at EOF" % role)
    if (
        first_timestamp_ns != expected_first_timestamp_ns
        or last_timestamp_ns != expected_last_timestamp_ns
    ):
        raise ContinuousInputError("%s source timestamp endpoints differ" % role)
    return {
        "record_count": captured.count,
        "size_bytes": captured.size,
        "raw_source_sha256": captured.digest.hexdigest(),
        "first_timestamp_ns": first_timestamp_ns,
        "last_timestamp_ns": last_timestamp_ns,
        "normalized_records_sha256": normalized_sha256,
        "eof_authenticated": True,
    }


def _event_iterator(
    sources: PreparedContinuousSources, audit: ContinuousCoverageAudit
) -> Iterator[Mapping[str, object]]:
    metadata = sources.metadata
    normalized = hashlib.sha256()
    first_timestamp = None
    last_timestamp = None
    try:
        with sources.events_path.open("rb") as stream:
            captured = _CapturedStream(stream)
            for event in iter_event_samples(captured):  # type: ignore[arg-type]
                if not metadata.start_ns <= event.timestamp_ns < metadata.end_ns_exclusive:
                    raise ContinuousInputError("event lies outside continuous metadata bounds")
                if first_timestamp is None:
                    first_timestamp = event.timestamp_ns
                last_timestamp = event.timestamp_ns
                row = {
                    "window_id": metadata.stream_id,
                    "event_id": event.event_id,
                    "timestamp_ns": event.timestamp_ns,
                    "decision_cycle": timestamp_to_cycle(
                        event.timestamp_ns, metadata.start_ns
                    ),
                    "ray_xyz": sensor_ray(event, sources.calibration),
                }
                normalized.update(canonical_json_bytes(row))
                yield row
    except ContinuousInputError:
        raise
    except (OSError, ValueError) as exc:
        raise ContinuousInputError("continuous event source is invalid") from exc
    member = _validate_member_eof(
        captured,
        role="events",
        expected_count=metadata.event_count,
        expected_size=metadata.events_size_bytes,
        expected_sha256=sources.pins.events_sha256,
        first_timestamp_ns=first_timestamp,
        last_timestamp_ns=last_timestamp,
        expected_first_timestamp_ns=metadata.first_event_timestamp_ns,
        expected_last_timestamp_ns=metadata.last_event_timestamp_ns,
        normalized_sha256=normalized.hexdigest(),
    )
    audit._member_complete("events", member)


def _pose_iterator(
    sources: PreparedContinuousSources, audit: ContinuousCoverageAudit
) -> Iterator[Mapping[str, object]]:
    metadata = sources.metadata
    normalized = hashlib.sha256()
    first_timestamp = None
    last_timestamp = None
    previous_timestamp = None
    try:
        with sources.poses_path.open("rb") as stream:
            captured = _CapturedStream(stream)
            for pose_id, raw in enumerate(captured):
                pose = _parse_pose_line(raw, pose_id)
                if previous_timestamp is not None and pose.timestamp_ns <= previous_timestamp:
                    raise ContinuousInputError("pose timestamps do not increase strictly")
                previous_timestamp = pose.timestamp_ns
                if not metadata.start_ns <= pose.timestamp_ns < metadata.end_ns_exclusive:
                    raise ContinuousInputError("pose lies outside continuous metadata bounds")
                if first_timestamp is None:
                    first_timestamp = pose.timestamp_ns
                last_timestamp = pose.timestamp_ns
                row = {
                    "window_id": metadata.stream_id,
                    "pose_id": pose.pose_id,
                    "timestamp_ns": pose.timestamp_ns,
                    "commit_cycle": pose_timestamp_to_cycle(
                        pose.timestamp_ns, metadata.start_ns
                    ),
                    "q_xyzw": pose.quaternion_xyzw,
                }
                normalized.update(canonical_json_bytes(row))
                yield row
    except ContinuousInputError:
        raise
    except OSError as exc:
        raise ContinuousInputError("continuous pose source is invalid") from exc
    member = _validate_member_eof(
        captured,
        role="poses",
        expected_count=metadata.pose_count,
        expected_size=metadata.poses_size_bytes,
        expected_sha256=sources.pins.groundtruth_sha256,
        first_timestamp_ns=first_timestamp,
        last_timestamp_ns=last_timestamp,
        expected_first_timestamp_ns=metadata.first_pose_timestamp_ns,
        expected_last_timestamp_ns=metadata.last_pose_timestamp_ns,
        normalized_sha256=normalized.hexdigest(),
    )
    audit._member_complete("poses", member)


def open_continuous_inputs(sources: PreparedContinuousSources) -> ContinuousInputs:
    if type(sources) is not PreparedContinuousSources:
        raise ContinuousInputError("sources have the wrong exact type")
    audit = ContinuousCoverageAudit(sources)
    return ContinuousInputs(
        sources,
        _event_iterator(sources, audit),
        _pose_iterator(sources, audit),
        audit,
    )


def open_locked_shapes_continuous(dataset_directory: Path) -> ContinuousInputs:
    """Open official shapes inputs without pre-scanning events or poses."""

    return open_continuous_inputs(prepare_locked_shapes_sources(dataset_directory))


def _read_json(path: Path, where: str) -> Mapping[str, object]:
    def pairs(values: Iterable[Tuple[str, object]]) -> Dict[str, object]:
        result: Dict[str, object] = {}
        for key, value in values:
            if key in result:
                raise ContinuousInputError("%s contains duplicate keys" % where)
            result[key] = value
        return result

    def reject_constant(value: str) -> object:
        raise ContinuousInputError("%s contains non-finite JSON" % where)

    try:
        value = json.loads(
            Path(path).read_text(encoding="utf-8"),
            object_pairs_hook=pairs,
            parse_constant=reject_constant,
        )
    except ContinuousInputError:
        raise
    except (OSError, UnicodeError, ValueError) as exc:
        raise ContinuousInputError("cannot read %s" % where) from exc
    if not isinstance(value, Mapping):
        raise ContinuousInputError("%s must be an object" % where)
    return value


def _validate_postseal(
    seal_path: Path, metadata: ContinuousMetadata
) -> Mapping[str, object]:
    path = Path(seal_path)
    suffix = ".seal.json"
    if not str(path).endswith(suffix):
        raise ContinuousInputError("prediction seal path must end in .seal.json")
    output_path = Path(str(path)[: -len(suffix)])
    if not output_path.is_file():
        raise ContinuousInputError("sealed prediction output is missing")
    seal = _read_json(path, "prediction seal")
    digest = seal.get("output_sha256")
    if type(digest) is not str or _SHA256_RE.fullmatch(digest) is None:
        raise ContinuousInputError("prediction seal output digest is invalid")
    if _sha256_file(output_path) != digest:
        raise ContinuousInputError("prediction output differs from its seal")
    expected = {
        "assay": ASSAY,
        "stream_id": metadata.stream_id,
        "start_ns": metadata.start_ns,
        "end_ns": metadata.end_ns_exclusive,
        "event_count": metadata.event_count,
        "pose_count": metadata.pose_count,
    }
    if any(seal.get(key) != value for key, value in expected.items()):
        raise ContinuousInputError("prediction seal continuous metadata differs")
    return {
        "seal_path": str(path),
        "output_path": str(output_path),
        "output_sha256": digest,
        "seal_sha256": _sha256_file(path),
    }


def _load_truth_poses(sources: PreparedContinuousSources) -> Tuple[PoseSample, ...]:
    poses = []
    first_timestamp = None
    last_timestamp = None
    previous_timestamp = None
    with sources.poses_path.open("rb") as stream:
        captured = _CapturedStream(stream)
        for pose_id, raw in enumerate(captured):
            pose = _parse_pose_line(raw, pose_id)
            if previous_timestamp is not None and pose.timestamp_ns <= previous_timestamp:
                raise ContinuousInputError("truth pose timestamps do not increase strictly")
            previous_timestamp = pose.timestamp_ns
            first_timestamp = pose.timestamp_ns if first_timestamp is None else first_timestamp
            last_timestamp = pose.timestamp_ns
            poses.append(pose)
    _validate_member_eof(
        captured,
        role="truth poses",
        expected_count=sources.metadata.pose_count,
        expected_size=sources.metadata.poses_size_bytes,
        expected_sha256=sources.pins.groundtruth_sha256,
        first_timestamp_ns=first_timestamp,
        last_timestamp_ns=last_timestamp,
        expected_first_timestamp_ns=sources.metadata.first_pose_timestamp_ns,
        expected_last_timestamp_ns=sources.metadata.last_pose_timestamp_ns,
        normalized_sha256=canonical_sha256(
            [
                {
                    "pose_id": pose.pose_id,
                    "timestamp_ns": pose.timestamp_ns,
                    "q_xyzw": pose.quaternion_xyzw,
                }
                for pose in poses
            ]
        ),
    )
    return tuple(poses)


class PostsealTruthStream:
    """One explicit truth-status row per event after output-seal verification."""

    def __init__(
        self,
        sources: PreparedContinuousSources,
        seal_binding: Mapping[str, object],
    ) -> None:
        self.sources = sources
        self.seal_binding = dict(seal_binding)
        self._iterator = self._rows()
        self.complete = False
        self._available_count = 0
        self._unavailable_count = 0

    def __iter__(self) -> "PostsealTruthStream":
        return self

    def __next__(self) -> Mapping[str, object]:
        return next(self._iterator)

    def _rows(self) -> Iterator[Mapping[str, object]]:
        poses = _load_truth_poses(self.sources)
        pose_times = tuple(pose.timestamp_ns for pose in poses)
        metadata = self.sources.metadata
        first_timestamp = None
        last_timestamp = None
        with self.sources.events_path.open("rb") as stream:
            captured = _CapturedStream(stream)
            try:
                for event in iter_event_samples(captured):  # type: ignore[arg-type]
                    first_timestamp = (
                        event.timestamp_ns if first_timestamp is None else first_timestamp
                    )
                    last_timestamp = event.timestamp_ns
                    right = bisect_left(pose_times, event.timestamp_ns)
                    quaternion = None
                    reason = None
                    if right < len(poses) and pose_times[right] == event.timestamp_ns:
                        quaternion = poses[right].quaternion_xyzw
                    elif right == 0:
                        reason = "no_left_bracket"
                    elif right >= len(poses):
                        reason = "no_right_bracket"
                    else:
                        before, after = poses[right - 1], poses[right]
                        quaternion = shortest_arc_slerp(
                            before.quaternion_xyzw,
                            after.quaternion_xyzw,
                            event.timestamp_ns - before.timestamp_ns,
                            after.timestamp_ns - before.timestamp_ns,
                        )
                    available = quaternion is not None
                    self._available_count += int(available)
                    self._unavailable_count += int(not available)
                    yield {
                        "window_id": metadata.stream_id,
                        "event_id": event.event_id,
                        "timestamp_ns": event.timestamp_ns,
                        "q_xyzw": quaternion,
                        "truth_kind": "independent_gt",
                        "truth_available": available,
                        "unavailable_reason": reason,
                    }
            except ValueError as exc:
                raise ContinuousInputError("continuous truth event source is invalid") from exc
        _validate_member_eof(
            captured,
            role="truth events",
            expected_count=metadata.event_count,
            expected_size=metadata.events_size_bytes,
            expected_sha256=self.sources.pins.events_sha256,
            first_timestamp_ns=first_timestamp,
            last_timestamp_ns=last_timestamp,
            expected_first_timestamp_ns=metadata.first_event_timestamp_ns,
            expected_last_timestamp_ns=metadata.last_event_timestamp_ns,
            normalized_sha256=canonical_sha256(
                {
                    "available_count": self._available_count,
                    "unavailable_count": self._unavailable_count,
                }
            ),
        )
        self.complete = True

    def summary(self) -> Mapping[str, object]:
        if not self.complete:
            raise ContinuousInputError("truth summary requires complete EOF")
        return {
            "schema": "redred.predictor_comparison_v1.continuous_truth_summary/v1",
            "stream_id": self.sources.metadata.stream_id,
            "event_count": self.sources.metadata.event_count,
            "truth_available_count": self._available_count,
            "truth_unavailable_count": self._unavailable_count,
            "unavailable_rows_retained": True,
            "prediction_seal_binding": dict(self.seal_binding),
        }


def open_postseal_continuous_truth(
    sources: PreparedContinuousSources, prediction_seal_path: Path
) -> PostsealTruthStream:
    if type(sources) is not PreparedContinuousSources:
        raise ContinuousInputError("truth sources have the wrong exact type")
    binding = _validate_postseal(prediction_seal_path, sources.metadata)
    return PostsealTruthStream(sources, binding)


def open_postseal_shapes_truth(
    dataset_directory: Path, prediction_seal_path: Path
) -> PostsealTruthStream:
    """Open official independent GT only after authenticating prediction bytes."""

    sources = prepare_locked_shapes_sources(dataset_directory)
    return open_postseal_continuous_truth(sources, prediction_seal_path)


__all__ = [
    "ASSAY",
    "ContinuousCoverageAudit",
    "ContinuousInputError",
    "ContinuousInputs",
    "ContinuousMetadata",
    "OFFICIAL_METADATA",
    "OFFICIAL_STREAM_ID",
    "PostsealTruthStream",
    "PreparedContinuousSources",
    "open_continuous_inputs",
    "open_locked_shapes_continuous",
    "open_postseal_continuous_truth",
    "open_postseal_shapes_truth",
    "prepare_continuous_sources",
    "prepare_locked_shapes_sources",
]
