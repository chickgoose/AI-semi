"""Memory-bounded UZH inputs for the NEW_DEVELOPMENT_V1 predictor assay.

The production stream contains only score-blind event and pose fields.  The
independent ground-truth interpolation and selector strata are deliberately
available through separate functions so they cannot be passed to the replay
engine as part of a window.

This module does not select a cohort.  It accepts an already materialized
registry and authenticates that registry against the committed NEW108 lock.
Consequently, a missing registry is a hard blocker rather than an invitation
to choose replacement windows.
"""

from __future__ import annotations

from bisect import bisect_left
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
from typing import Callable, Dict, Iterable, Iterator, Mapping, Optional, Sequence, Tuple

from benchmarks.redred_mc_wtb_so3_axis_audit.selector import (
    EXPECTED_WINDOW_COUNT,
    OFFICIAL_SOURCE_LOCK_SHA256,
)
from benchmarks.redred_mc_wtb_stage4_assay.source import (
    OFFICIAL_SOURCE_PINS,
    Calibration,
    PoseSample,
    SourcePins,
    canonicalize_quaternion,
    iter_event_samples,
    load_pose_samples,
    parse_calibration_bytes,
    sensor_ray,
    shortest_arc_slerp,
)
from benchmarks.redred_mc_wtb_stage4_contract import canonical_sha256
from benchmarks.redred_mc_wtb_stage4_cyclemodel import (
    pose_timestamp_to_cycle,
    timestamp_to_cycle,
)


PREROLL_NS = 50_000_000
LEGACY_REGISTRY_WARMUP_NS = 1_000_000
PRODUCTION_REGISTRY_SHA256 = (
    "4d022cfde62c609c19c275add2e374d656babde3d4e1e6e1a849c5f384bb7e0d"
)
_REGISTRY_SCHEMA = "redred.mc_wtb_so3_axis_audit.cohort_registry/v1"
_REGISTRY_FIELDS = frozenset(
    ("schema", "contract", "bindings", "window_count", "windows", "registry_sha256")
)
_WINDOW_FIELDS = frozenset(
    (
        "candidate_id",
        "query_start_ns",
        "warmup_start_ns",
        "query_end_ns_exclusive",
        "axis",
        "sign",
        "motion_bin",
        "rotation_vector_rad",
        "purity",
        "motion_proxy",
        "axis_pose_support_indices",
        "oracle_pose_support_indices",
        "dataset_pose_support_indices",
        "pose_support_indices",
        "warmup_event_ids",
        "query_event_ids",
        "warmup_event_ids_sha256",
        "query_event_ids_sha256",
        "selected_raw_event_lines_sha256",
        "rank_sha256",
    )
)
_SHA256_RE = re.compile(r"[0-9a-f]{64}\Z")


class InputAdapterError(ValueError):
    """A source, registry, stream, causality, or truth invariant failed."""


@dataclass(frozen=True)
class PreparedUZHSources:
    """Small-source-authenticated paths; events authenticate while streaming.

    ``events.txt`` is intentionally not read during construction.  Its size is
    checked immediately, and its complete digest and line count are checked as
    the window iterator reaches EOF.  A caller must exhaust the iterator before
    treating a replay output as sealable.
    """

    events_path: Path
    groundtruth_path: Path
    calibration_path: Path
    calibration: Calibration
    pins: SourcePins


@dataclass(frozen=True)
class _WindowPlan:
    registry_ordinal: int
    window_id: str
    start_ns: int
    query_start_ns: int
    query_end_ns: int
    legacy_warmup_ids: Tuple[int, ...]
    query_ids: Tuple[int, ...]
    selected_raw_sha256: str


@dataclass
class _WindowBuffer:
    plan: _WindowPlan
    events: list
    legacy_warmup_ids: list
    query_ids: list
    selected_raw_digest: object


WindowFactory = Callable[..., object]


class CoverageAudit:
    """Mutable-until-EOF holder for a score-free source coverage receipt."""

    def __init__(self) -> None:
        self._rows: list[Mapping[str, object]] = []
        self._receipt: Optional[Mapping[str, object]] = None

    def _append(self, row: Mapping[str, object]) -> None:
        if self._receipt is not None:
            raise InputAdapterError("coverage audit was already finalized")
        self._rows.append(dict(row))

    def _finalize(
        self, sources: PreparedUZHSources, registry_sha256: str, window_count: int
    ) -> None:
        if len(self._rows) != window_count:
            raise InputAdapterError("coverage audit window count differs")
        body = {
            "schema": "redred.predictor_comparison_v1.source_coverage/v1",
            "assay": "NEW_DEVELOPMENT_V1",
            "source_member_sha256": {
                "events": sources.pins.events_sha256,
                "poses": sources.pins.groundtruth_sha256,
                "calibration": sources.pins.calibration_sha256,
            },
            "selector_registry_sha256": registry_sha256,
            "pre_roll_ns": PREROLL_NS,
            "source_event_scan_complete": True,
            "window_count": window_count,
            "windows": list(self._rows),
        }
        self._receipt = dict(body, aggregate_sha256=canonical_sha256(body))

    @property
    def complete(self) -> bool:
        return self._receipt is not None

    def to_mapping(self) -> Mapping[str, object]:
        """Return the attestation only after the source iterator reached EOF."""

        if self._receipt is None:
            raise InputAdapterError(
                "source coverage is not attested until the window stream reaches EOF"
            )
        return dict(self._receipt)


class UZHWindowStream:
    """Single-use window iterator with a separate EOF-gated coverage receipt."""

    def __init__(self, iterator: Iterator[object], audit: CoverageAudit) -> None:
        self._iterator = iterator
        self._audit = audit
        self._started = False

    def __iter__(self) -> "UZHWindowStream":
        self._started = True
        return self

    def __next__(self) -> object:
        if not self._started:
            self._started = True
        return next(self._iterator)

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
        raise InputAdapterError("cannot read source: %s" % path.name) from exc
    return digest.hexdigest()


def _strict_json(path: Path) -> Mapping[str, object]:
    def pairs(values: Iterable[Tuple[str, object]]) -> Dict[str, object]:
        result: Dict[str, object] = {}
        for key, value in values:
            if key in result:
                raise InputAdapterError("registry contains a duplicate JSON key")
            result[key] = value
        return result

    def reject_constant(value: str) -> object:
        raise InputAdapterError("registry contains a non-finite JSON value: %s" % value)

    try:
        value = json.loads(
            Path(path).read_text(encoding="ascii"),
            object_pairs_hook=pairs,
            parse_constant=reject_constant,
        )
    except InputAdapterError:
        raise
    except (OSError, UnicodeError, ValueError) as exc:
        raise InputAdapterError("cannot parse registry snapshot") from exc
    if not isinstance(value, Mapping):
        raise InputAdapterError("registry snapshot must be an object")
    return value


def load_locked_new108_registry(path: Path) -> Mapping[str, object]:
    """Load a materialized registry only if it matches the committed NEW108 lock."""

    registry = _strict_json(Path(path))
    _window_plans(
        registry,
        OFFICIAL_SOURCE_PINS,
        expected_registry_sha256=PRODUCTION_REGISTRY_SHA256,
        expected_window_count=EXPECTED_WINDOW_COUNT,
    )
    return registry


def prepare_uzh_sources(
    dataset_directory: Path, pins: SourcePins = OFFICIAL_SOURCE_PINS
) -> PreparedUZHSources:
    """Authenticate small members and prepare a deferred full event scan.

    This performs no archive fetch and no ``events.txt`` hash.  The latter is
    folded into the mandatory single streaming pass.
    """

    if type(pins) is not SourcePins:
        raise InputAdapterError("pins must have the exact SourcePins type")
    root = Path(dataset_directory)
    events = root / "events.txt"
    poses = root / "groundtruth.txt"
    calibration_path = root / "calib.txt"
    for path in (events, poses, calibration_path):
        if not path.is_file():
            raise InputAdapterError("missing source: %s" % path.name)
    try:
        if events.stat().st_size != pins.events_size_bytes:
            raise InputAdapterError("events.txt size differs from source lock")
        calibration_bytes = calibration_path.read_bytes()
    except OSError as exc:
        raise InputAdapterError("cannot inspect UZH source") from exc
    if _sha256_file(poses) != pins.groundtruth_sha256:
        raise InputAdapterError("groundtruth.txt hash differs from source lock")
    if hashlib.sha256(calibration_bytes).hexdigest() != pins.calibration_sha256:
        raise InputAdapterError("calib.txt hash differs from source lock")
    try:
        calibration = parse_calibration_bytes(calibration_bytes)
    except ValueError as exc:
        raise InputAdapterError("cannot parse locked calibration") from exc
    return PreparedUZHSources(events, poses, calibration_path, calibration, pins)


def _integer(value: object, where: str, minimum: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise InputAdapterError("%s must be an integer >= %d" % (where, minimum))
    return value


def _digest(value: object, where: str) -> str:
    if type(value) is not str or _SHA256_RE.fullmatch(value) is None:
        raise InputAdapterError("%s must be lowercase SHA-256" % where)
    return value


def _ordered_ids(value: object, where: str) -> Tuple[int, ...]:
    if not isinstance(value, list) or not value:
        raise InputAdapterError("%s must be a non-empty list" % where)
    output = tuple(_integer(item, where) for item in value)
    if any(right <= left for left, right in zip(output, output[1:])):
        raise InputAdapterError("%s must increase strictly" % where)
    return output


def _ids_sha256(values: Sequence[int]) -> str:
    digest = hashlib.sha256()
    for value in values:
        digest.update((str(value) + "\n").encode("ascii"))
    return digest.hexdigest()


def _window_plans(
    registry: Mapping[str, object],
    pins: SourcePins,
    *,
    expected_registry_sha256: str,
    expected_window_count: int,
) -> Tuple[_WindowPlan, ...]:
    if not isinstance(registry, Mapping) or frozenset(registry) != _REGISTRY_FIELDS:
        raise InputAdapterError("registry field schema differs")
    if registry.get("schema") != _REGISTRY_SCHEMA:
        raise InputAdapterError("registry schema differs")
    supplied_sha = _digest(registry.get("registry_sha256"), "registry_sha256")
    expected_sha = _digest(expected_registry_sha256, "expected_registry_sha256")
    unsigned = dict(registry)
    unsigned.pop("registry_sha256")
    if canonical_sha256(unsigned) != supplied_sha or supplied_sha != expected_sha:
        raise InputAdapterError("registry content does not match its expected lock")
    count = _integer(registry.get("window_count"), "window_count", 1)
    if count != expected_window_count:
        raise InputAdapterError("registry window count differs from expected lock")
    bindings = registry.get("bindings")
    if not isinstance(bindings, Mapping):
        raise InputAdapterError("registry source bindings are absent")
    if bindings.get("source_lock_sha256") != OFFICIAL_SOURCE_LOCK_SHA256 and pins == OFFICIAL_SOURCE_PINS:
        raise InputAdapterError("official registry source-lock binding differs")
    member_sha = bindings.get("source_member_sha256")
    member_lines = bindings.get("source_member_line_count")
    expected_members = {
        "events": pins.events_sha256,
        "poses": pins.groundtruth_sha256,
        "calibration": pins.calibration_sha256,
    }
    if member_sha != expected_members:
        raise InputAdapterError("registry source-member hashes differ from source pins")
    if not isinstance(member_lines, Mapping) or member_lines.get("events") != pins.events_line_count:
        raise InputAdapterError("registry event line count differs from source pins")

    rows = registry.get("windows")
    if not isinstance(rows, list) or len(rows) != count:
        raise InputAdapterError("registry windows differ from declared count")
    plans = []
    global_query_ids = set()
    identifiers = set()
    for ordinal, row in enumerate(rows):
        if not isinstance(row, Mapping) or frozenset(row) != _WINDOW_FIELDS:
            raise InputAdapterError("registry window field schema differs")
        window_id = row.get("candidate_id")
        if type(window_id) is not str or not window_id or window_id in identifiers:
            raise InputAdapterError("registry window IDs must be unique non-empty text")
        identifiers.add(window_id)
        query_start = _integer(row.get("query_start_ns"), "query_start_ns", PREROLL_NS)
        query_end = _integer(row.get("query_end_ns_exclusive"), "query_end_ns", 1)
        if row.get("warmup_start_ns") != query_start - LEGACY_REGISTRY_WARMUP_NS:
            raise InputAdapterError("registry legacy warmup boundary differs")
        if query_end <= query_start:
            raise InputAdapterError("registry query interval is empty")
        warmup_ids = _ordered_ids(row.get("warmup_event_ids"), "warmup_event_ids")
        query_ids = _ordered_ids(row.get("query_event_ids"), "query_event_ids")
        if set(warmup_ids) & set(query_ids):
            raise InputAdapterError("registry warmup/query event IDs overlap")
        if global_query_ids.intersection(query_ids):
            raise InputAdapterError("registry query event IDs repeat across windows")
        global_query_ids.update(query_ids)
        if _digest(row.get("warmup_event_ids_sha256"), "warmup IDs digest") != _ids_sha256(warmup_ids):
            raise InputAdapterError("registry warmup event IDs digest differs")
        if _digest(row.get("query_event_ids_sha256"), "query IDs digest") != _ids_sha256(query_ids):
            raise InputAdapterError("registry query event IDs digest differs")
        plans.append(
            _WindowPlan(
                ordinal,
                window_id,
                query_start - PREROLL_NS,
                query_start,
                query_end,
                warmup_ids,
                query_ids,
                _digest(row.get("selected_raw_event_lines_sha256"), "raw event digest"),
            )
        )
    chronological = tuple(sorted(plans, key=lambda item: (item.start_ns, item.window_id)))
    if any(right.query_start_ns == left.query_start_ns for left, right in zip(chronological, chronological[1:])):
        raise InputAdapterError("registry query starts repeat")
    return chronological


class _CapturedEventStream:
    def __init__(self, stream: object) -> None:
        self.stream = stream
        self.current = b""
        self.count = 0
        self.size = 0
        self.digest = hashlib.sha256()

    def __iter__(self) -> Iterator[bytes]:
        for raw in self.stream:  # type: ignore[union-attr]
            self.current = raw
            self.count += 1
            self.size += len(raw)
            self.digest.update(raw)
            yield raw


def _default_window_factory(**values: object) -> object:
    try:
        from .engine import Window
    except (ImportError, ModuleNotFoundError) as exc:
        raise InputAdapterError("runner Window is unavailable; provide window_factory") from exc
    return Window(**values)  # type: ignore[arg-type]


def _pose_rows(
    plan: _WindowPlan, poses: Sequence[PoseSample]
) -> Iterator[Mapping[str, object]]:
    for pose in poses:
        if plan.start_ns <= pose.timestamp_ns < plan.query_end_ns:
            yield {
                "window_id": plan.window_id,
                "pose_id": pose.pose_id,
                "timestamp_ns": pose.timestamp_ns,
                "commit_cycle": pose_timestamp_to_cycle(pose.timestamp_ns, plan.start_ns),
                "q_xyzw": pose.quaternion_xyzw,
            }


def _load_pinned_poses(sources: PreparedUZHSources) -> Tuple[PoseSample, ...]:
    if _sha256_file(sources.groundtruth_path) != sources.pins.groundtruth_sha256:
        raise InputAdapterError("groundtruth.txt changed after source preparation")
    try:
        return load_pose_samples(sources.groundtruth_path)
    except ValueError as exc:
        raise InputAdapterError("cannot parse locked groundtruth poses") from exc


def _finish_window(
    buffer: _WindowBuffer,
    poses: Sequence[PoseSample],
    window_factory: WindowFactory,
    audit: CoverageAudit,
) -> object:
    plan = buffer.plan
    if tuple(buffer.legacy_warmup_ids) != plan.legacy_warmup_ids:
        raise InputAdapterError("%s legacy warmup event IDs differ" % plan.window_id)
    if tuple(buffer.query_ids) != plan.query_ids:
        raise InputAdapterError("%s query event IDs differ" % plan.window_id)
    if buffer.selected_raw_digest.hexdigest() != plan.selected_raw_sha256:
        raise InputAdapterError("%s selected raw event lines differ" % plan.window_id)
    pose_values = tuple(_pose_rows(plan, poses))
    event_values = tuple(buffer.events)
    query_count = len(buffer.query_ids)
    audit._append(
        {
            "window_id": plan.window_id,
            "window_start_ns_inclusive": plan.start_ns,
            "query_start_ns_inclusive": plan.query_start_ns,
            "query_end_ns_exclusive": plan.query_end_ns,
            "event_count": len(event_values),
            "warmup_event_count": len(event_values) - query_count,
            "query_event_count": query_count,
            "pose_count": len(pose_values),
            "ordered_event_ids_sha256": canonical_sha256(
                [row["event_id"] for row in event_values]
            ),
            "event_production_fields_sha256": canonical_sha256(event_values),
            "pose_production_fields_sha256": canonical_sha256(pose_values),
            "legacy_selected_raw_event_lines_sha256": plan.selected_raw_sha256,
        }
    )
    return window_factory(
        window_id=plan.window_id,
        query_start_ns=plan.query_start_ns,
        query_end_ns=plan.query_end_ns,
        events=iter(event_values),
        poses=iter(pose_values),
    )


def _stream_uzh_windows_core(
    sources: PreparedUZHSources,
    registry: Mapping[str, object],
    *,
    expected_registry_sha256: str,
    expected_window_count: int,
    window_factory: WindowFactory,
    audit: CoverageAudit,
) -> Iterator[object]:
    """Yield chronological, single-pass 50 ms windows from one event-file scan.

    The generator buffers only concurrently overlapping windows.  It validates
    the complete source digest/count at EOF, including if the last selected
    window occurs before the end of the dataset.  Therefore callers must fully
    exhaust it before sealing prediction output.
    """

    if type(sources) is not PreparedUZHSources:
        raise InputAdapterError("sources must have the exact PreparedUZHSources type")
    plans = _window_plans(
        registry,
        sources.pins,
        expected_registry_sha256=expected_registry_sha256,
        expected_window_count=expected_window_count,
    )
    poses = _load_pinned_poses(sources)

    active: list[_WindowBuffer] = []
    next_plan = 0
    with sources.events_path.open("rb") as raw_stream:
        captured = _CapturedEventStream(raw_stream)
        try:
            samples = iter_event_samples(captured)  # type: ignore[arg-type]
            for sample in samples:
                while next_plan < len(plans) and plans[next_plan].start_ns <= sample.timestamp_ns:
                    plan = plans[next_plan]
                    active.append(_WindowBuffer(plan, [], [], [], hashlib.sha256()))
                    next_plan += 1

                completed = [item for item in active if item.plan.query_end_ns <= sample.timestamp_ns]
                active = [item for item in active if item.plan.query_end_ns > sample.timestamp_ns]
                for item in completed:
                    yield _finish_window(item, poses, window_factory, audit)

                for item in active:
                    plan = item.plan
                    if not plan.start_ns <= sample.timestamp_ns < plan.query_end_ns:
                        continue
                    item.events.append(
                        {
                            "window_id": plan.window_id,
                            "event_id": sample.event_id,
                            "timestamp_ns": sample.timestamp_ns,
                            "decision_cycle": timestamp_to_cycle(sample.timestamp_ns, plan.start_ns),
                            "ray_xyz": sensor_ray(sample, sources.calibration),
                        }
                    )
                    if sample.timestamp_ns >= plan.query_start_ns:
                        item.query_ids.append(sample.event_id)
                    elif sample.timestamp_ns >= plan.query_start_ns - LEGACY_REGISTRY_WARMUP_NS:
                        item.legacy_warmup_ids.append(sample.event_id)
                    if sample.timestamp_ns >= plan.query_start_ns - LEGACY_REGISTRY_WARMUP_NS:
                        item.selected_raw_digest.update(captured.current)
        except InputAdapterError:
            raise
        except ValueError as exc:
            raise InputAdapterError("UZH event stream or sensor geometry is invalid") from exc

    if next_plan != len(plans):
        raise InputAdapterError("event source ended before every registry window began")
    for item in active:
        yield _finish_window(item, poses, window_factory, audit)
    if captured.count != sources.pins.events_line_count:
        raise InputAdapterError("events.txt line count differs from source lock")
    if captured.size != sources.pins.events_size_bytes:
        raise InputAdapterError("events.txt consumed size differs from source lock")
    if captured.digest.hexdigest() != sources.pins.events_sha256:
        raise InputAdapterError("events.txt hash differs from source lock")
    audit._finalize(sources, str(registry["registry_sha256"]), len(plans))


def stream_uzh_windows(
    sources: PreparedUZHSources,
    registry: Mapping[str, object],
    *,
    expected_registry_sha256: str,
    expected_window_count: int,
    window_factory: Optional[WindowFactory] = None,
) -> UZHWindowStream:
    """Return a single-use chronological stream with an EOF-gated audit."""

    factory = _default_window_factory if window_factory is None else window_factory
    if not callable(factory):
        raise InputAdapterError("window_factory must be callable")
    audit = CoverageAudit()
    iterator = _stream_uzh_windows_core(
        sources,
        registry,
        expected_registry_sha256=expected_registry_sha256,
        expected_window_count=expected_window_count,
        window_factory=factory,
        audit=audit,
    )
    return UZHWindowStream(iterator, audit)


def stream_locked_new108_windows(
    dataset_directory: Path,
    registry: Mapping[str, object],
    *,
    window_factory: Optional[WindowFactory] = None,
) -> UZHWindowStream:
    """Production NEW108 entry point; no cohort discovery or replacement."""

    sources = prepare_uzh_sources(dataset_directory, OFFICIAL_SOURCE_PINS)
    return stream_uzh_windows(
        sources,
        registry,
        expected_registry_sha256=PRODUCTION_REGISTRY_SHA256,
        expected_window_count=EXPECTED_WINDOW_COUNT,
        window_factory=window_factory,
    )


def strata_sidecar(
    registry: Mapping[str, object],
    *,
    expected_registry_sha256: str = PRODUCTION_REGISTRY_SHA256,
    expected_window_count: int = EXPECTED_WINDOW_COUNT,
    pins: SourcePins = OFFICIAL_SOURCE_PINS,
) -> Mapping[str, Mapping[str, str]]:
    """Return scorer-only strata, never embedded in production windows."""

    plans = _window_plans(
        registry,
        pins,
        expected_registry_sha256=expected_registry_sha256,
        expected_window_count=expected_window_count,
    )
    rows = registry["windows"]
    assert isinstance(rows, list)
    by_id = {str(row["candidate_id"]): row for row in rows if isinstance(row, Mapping)}
    return {
        plan.window_id: {
            "axis": str(by_id[plan.window_id]["axis"]),
            "sign": str(by_id[plan.window_id]["sign"]),
            "motion_bin": str(by_id[plan.window_id]["motion_bin"]),
        }
        for plan in plans
    }


def _truth_quaternion(
    poses: Sequence[PoseSample], timestamps: Sequence[int], timestamp_ns: int
) -> Tuple[float, float, float, float]:
    right = bisect_left(timestamps, timestamp_ns)
    if right < len(poses) and timestamps[right] == timestamp_ns:
        return canonicalize_quaternion(poses[right].quaternion_xyzw)
    left = right - 1
    if left < 0 or right >= len(poses):
        raise InputAdapterError("query event lacks an independent GT pose bracket")
    before = poses[left]
    after = poses[right]
    return shortest_arc_slerp(
        before.quaternion_xyzw,
        after.quaternion_xyzw,
        timestamp_ns - before.timestamp_ns,
        after.timestamp_ns - before.timestamp_ns,
    )


def stream_independent_gt_truth(
    sources: PreparedUZHSources,
    registry: Mapping[str, object],
    *,
    expected_registry_sha256: str,
    expected_window_count: int,
) -> Iterator[Mapping[str, object]]:
    """Yield post-output, future-bracketed GT truth for the exact query Q.

    This entry point is intentionally separate from :func:`stream_uzh_windows`.
    It supplies no event ray or production pose record and must only be opened
    after the prediction bytes have been serialized and hash sealed.
    """

    if type(sources) is not PreparedUZHSources:
        raise InputAdapterError("sources must have the exact PreparedUZHSources type")
    plans = _window_plans(
        registry,
        sources.pins,
        expected_registry_sha256=expected_registry_sha256,
        expected_window_count=expected_window_count,
    )
    poses = _load_pinned_poses(sources)
    timestamps = tuple(pose.timestamp_ns for pose in poses)
    owner: Dict[int, str] = {}
    expected_order = []
    for plan in plans:
        for event_id in plan.query_ids:
            owner[event_id] = plan.window_id
            expected_order.append(event_id)
    expected_order.sort()
    observed = []
    captured: Optional[_CapturedEventStream] = None
    with sources.events_path.open("rb") as raw_stream:
        captured = _CapturedEventStream(raw_stream)
        try:
            for sample in iter_event_samples(captured):  # type: ignore[arg-type]
                window_id = owner.get(sample.event_id)
                if window_id is None:
                    continue
                observed.append(sample.event_id)
                yield {
                    "window_id": window_id,
                    "event_id": sample.event_id,
                    "q_xyzw": _truth_quaternion(poses, timestamps, sample.timestamp_ns),
                    "truth_kind": "independent_gt",
                }
        except ValueError as exc:
            raise InputAdapterError("cannot construct independent GT truth") from exc
    assert captured is not None
    if observed != expected_order:
        raise InputAdapterError("independent GT truth query population differs")
    if (
        captured.count != sources.pins.events_line_count
        or captured.size != sources.pins.events_size_bytes
        or captured.digest.hexdigest() != sources.pins.events_sha256
    ):
        raise InputAdapterError("truth pass source identity differs from source lock")


def stream_locked_new108_truth(
    dataset_directory: Path, registry: Mapping[str, object]
) -> Iterator[Mapping[str, object]]:
    """Production post-output truth entry point for the locked NEW108 query Q."""

    sources = prepare_uzh_sources(dataset_directory, OFFICIAL_SOURCE_PINS)
    return stream_independent_gt_truth(
        sources,
        registry,
        expected_registry_sha256=PRODUCTION_REGISTRY_SHA256,
        expected_window_count=EXPECTED_WINDOW_COUNT,
    )


__all__ = [
    "InputAdapterError",
    "LEGACY_REGISTRY_WARMUP_NS",
    "PREROLL_NS",
    "PRODUCTION_REGISTRY_SHA256",
    "PreparedUZHSources",
    "CoverageAudit",
    "UZHWindowStream",
    "load_locked_new108_registry",
    "prepare_uzh_sources",
    "strata_sidecar",
    "stream_independent_gt_truth",
    "stream_locked_new108_truth",
    "stream_locked_new108_windows",
    "stream_uzh_windows",
]
