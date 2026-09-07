"""Streaming exact-decimal UZH DAVIS240C ``events.txt`` adapter.

The UZH text stream can contain more than one occurrence of a physical pixel
in one hardware clock cycle.  A scale240 leaf has only one ``arrival_i`` bit
per physical pixel and cycle, so this adapter classifies later occurrences as
input-representation collisions before the buffer model.  They are never
silently merged and are never reported as buffer overflow.

The adapter uses bounded memory: it retains only the pixels and population
counts for the current clock cycle.  The complete source is SHA-256 verified
before parsing, including when a bounded time window is selected.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterator

from .workloads import Occurrence


MANIFEST_SCHEMA = "redred.cluster2_scale240.uzh_davis240c_adapter_manifest/v1"
RECEIPT_SCHEMA = "redred.cluster2_scale240.uzh_davis240c_adapter_receipt/v1"
CLASSIFICATION_TRACE_SCHEMA = (
    "redred.cluster2_scale240.uzh_davis240c_classification_trace/v1"
)
MODEL_TRACE_SCHEMA = "redred.cluster2_scale240.buffer_model_occurrence_trace/v1"
STATUS = "PASS_STREAMING_UZH_DAVIS240C_ADAPTER_SCOPED"
CLAIM_SCOPE = "DATA_ADAPTER_REFERENCE_ONLY"
COLLISION_REASON = "SAME_PIXEL_SAME_CYCLE_INPUT_COLLISION"

SENSOR_WIDTH = 240
SENSOR_HEIGHT = 180
TILE_SIZE = 4
TILE_WIDTH = 60
TILE_HEIGHT = 45
MAX_LINE_BYTES = 96
DEFAULT_TAG_WIDTH = 16

_SHA256_RE = re.compile(r"[0-9a-f]{64}\Z")
_TIMESTAMP_RE = re.compile(rb"(0|[1-9][0-9]*)\.([0-9]{9})\Z")
_EVENT_LINE_RE = re.compile(
    rb"(0|[1-9][0-9]*)\.([0-9]{9}) "
    rb"(0|[1-9][0-9]*) (0|[1-9][0-9]*) ([01])\n\Z"
)


class UZHAdapterError(ValueError):
    """Raised when the source, configuration, or stream contract is invalid."""


def canonical_json_bytes(value: object) -> bytes:
    """Return the canonical ASCII JSON encoding used by manifests and hashes."""

    try:
        return (
            json.dumps(
                value,
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=True,
                allow_nan=False,
            )
            + "\n"
        ).encode("ascii")
    except (TypeError, ValueError) as error:
        raise UZHAdapterError(f"value is not canonical JSON: {error}") from error


def _timestamp_ps(token: str | bytes, where: str) -> int:
    try:
        raw = token.encode("ascii") if isinstance(token, str) else token
    except UnicodeEncodeError as error:
        raise UZHAdapterError(f"{where} must contain ASCII decimal text") from error
    match = _TIMESTAMP_RE.fullmatch(raw)
    if match is None:
        raise UZHAdapterError(
            f"{where} must be canonical seconds with exactly nine fractional digits"
        )
    return int(match.group(1)) * 1_000_000_000_000 + int(match.group(2)) * 1_000


def _positive_int(value: object, where: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise UZHAdapterError(f"{where} must be a positive integer")
    return value


@dataclass(frozen=True, slots=True)
class AdapterConfig:
    """Caller-bound source and exact clock/window configuration."""

    events_path: str | os.PathLike[str]
    required_sha256: str
    clock_period_ps: int
    tag_width: int = DEFAULT_TAG_WIDTH
    window_start: str | None = None
    window_end: str | None = None

    def __post_init__(self) -> None:
        try:
            locator = os.fspath(self.events_path)
        except TypeError as error:
            raise UZHAdapterError("events_path must be a caller-supplied path") from error
        if not isinstance(locator, str) or not locator or "\x00" in locator:
            raise UZHAdapterError("events_path must be a nonempty path string")
        if not isinstance(self.required_sha256, str) or _SHA256_RE.fullmatch(
            self.required_sha256
        ) is None:
            raise UZHAdapterError("required_sha256 must be a lowercase SHA-256")
        _positive_int(self.clock_period_ps, "clock_period_ps")
        tag_width = _positive_int(self.tag_width, "tag_width")
        if tag_width > 64:
            raise UZHAdapterError("tag_width must be in 1..64")
        if (self.window_start is None) != (self.window_end is None):
            raise UZHAdapterError(
                "window_start and window_end must either both be set or both be absent"
            )
        if self.window_start is not None:
            if not isinstance(self.window_start, str) or not isinstance(
                self.window_end, str
            ):
                raise UZHAdapterError("window bounds must be exact-decimal strings")
            start_ps = _timestamp_ps(self.window_start, "window_start")
            end_ps = _timestamp_ps(self.window_end, "window_end")
            if start_ps >= end_ps:
                raise UZHAdapterError("window must be nonempty and half-open [start,end)")

    @property
    def caller_locator(self) -> str:
        return os.fspath(self.events_path)

    @property
    def bounded(self) -> bool:
        return self.window_start is not None


@dataclass(frozen=True, slots=True)
class AdaptedEvent:
    """One selected UZH occurrence and its explicit adapter disposition."""

    source_event_id: int
    selected_event_id: int
    model_event_id: int | None
    timestamp_text: str
    timestamp_ps: int
    absolute_cycle: int
    occurrence_cycle: int
    x: int
    y: int
    polarity: int
    tile_x: int
    tile_y: int
    tile_id: int
    local_x: int
    local_y: int
    source: int
    tag: int
    disposition: str
    collides_with_source_event_id: int | None

    @property
    def representable(self) -> bool:
        return self.model_event_id is not None

    def to_occurrence(self) -> Occurrence | None:
        """Return the model occurrence, or ``None`` for an input collision."""

        if self.model_event_id is None:
            return None
        return Occurrence(
            event_id=self.model_event_id,
            occurrence_cycle=self.occurrence_cycle,
            x=self.x,
            y=self.y,
            polarity=self.polarity,
            tag=self.tag,
        )

    def classification_payload(self) -> dict[str, object]:
        return {
            "absolute_cycle": self.absolute_cycle,
            "collides_with_source_event_id": self.collides_with_source_event_id,
            "disposition": self.disposition,
            "local_x": self.local_x,
            "local_y": self.local_y,
            "model_event_id": self.model_event_id,
            "occurrence_cycle": self.occurrence_cycle,
            "polarity": self.polarity,
            "selected_event_id": self.selected_event_id,
            "source": self.source,
            "source_event_id": self.source_event_id,
            "tag": self.tag,
            "tile_id": self.tile_id,
            "tile_x": self.tile_x,
            "tile_y": self.tile_y,
            "timestamp_ps": self.timestamp_ps,
            "timestamp_text": self.timestamp_text,
            "x": self.x,
            "y": self.y,
        }


@dataclass(frozen=True, slots=True)
class _FileIdentity:
    device: int
    inode: int
    mode: int
    size: int
    mtime_ns: int
    ctime_ns: int

    @classmethod
    def from_stat(cls, value: os.stat_result) -> "_FileIdentity":
        return cls(
            value.st_dev,
            value.st_ino,
            value.st_mode,
            value.st_size,
            value.st_mtime_ns,
            value.st_ctime_ns,
        )


class _PopulationAccumulator:
    """O(1) aggregate state for selected nonempty cycles."""

    def __init__(self) -> None:
        self.nonempty_cycles = 0
        self.first_cycle: int | None = None
        self.last_cycle: int | None = None
        self.source_total = 0
        self.representable_total = 0
        self.collision_total = 0
        self.source_min: int | None = None
        self.representable_min: int | None = None
        self.collision_min: int | None = None
        self.source_max = 0
        self.representable_max = 0
        self.collision_max = 0
        self.max_representable_per_leaf = 0
        self.max_selected_pixel_multiplicity = 0
        self.cycles_with_collisions = 0
        self._hasher = hashlib.sha256()

    def add(
        self,
        cycle: int,
        source_count: int,
        representable_count: int,
        collision_count: int,
        max_representable_per_leaf: int,
        max_selected_pixel_multiplicity: int,
    ) -> None:
        if source_count <= 0 or source_count != representable_count + collision_count:
            raise AssertionError("cycle population conservation failed")
        if self.last_cycle is not None and cycle <= self.last_cycle:
            raise AssertionError("selected cycles are not strictly increasing")
        if self.first_cycle is None:
            self.first_cycle = cycle
        self.last_cycle = cycle
        self.nonempty_cycles += 1
        self.source_total += source_count
        self.representable_total += representable_count
        self.collision_total += collision_count
        self.source_min = (
            source_count if self.source_min is None else min(self.source_min, source_count)
        )
        self.representable_min = (
            representable_count
            if self.representable_min is None
            else min(self.representable_min, representable_count)
        )
        self.collision_min = (
            collision_count
            if self.collision_min is None
            else min(self.collision_min, collision_count)
        )
        self.source_max = max(self.source_max, source_count)
        self.representable_max = max(self.representable_max, representable_count)
        self.collision_max = max(self.collision_max, collision_count)
        self.max_representable_per_leaf = max(
            self.max_representable_per_leaf, max_representable_per_leaf
        )
        self.max_selected_pixel_multiplicity = max(
            self.max_selected_pixel_multiplicity, max_selected_pixel_multiplicity
        )
        if collision_count:
            self.cycles_with_collisions += 1
        self._hasher.update(
            canonical_json_bytes(
                {
                    "cycle": cycle,
                    "representable_count": representable_count,
                    "same_pixel_same_cycle_collision_count": collision_count,
                    "source_count": source_count,
                }
            )
        )

    @staticmethod
    def _metric(total: int, minimum: int | None, maximum: int, denominator: int) -> dict[str, object]:
        return {
            "max_per_nonempty_cycle": maximum if denominator else None,
            "mean_denominator": denominator,
            "mean_numerator": total,
            "min_per_nonempty_cycle": minimum,
            "total": total,
        }

    def result(self) -> dict[str, object]:
        span = (
            0
            if self.first_cycle is None or self.last_cycle is None
            else self.last_cycle - self.first_cycle + 1
        )
        return {
            "collision_population": self._metric(
                self.collision_total,
                self.collision_min,
                self.collision_max,
                self.nonempty_cycles,
            ),
            "cycles_with_collisions": self.cycles_with_collisions,
            "empty_cycle_count_in_span": span - self.nonempty_cycles,
            "first_cycle": self.first_cycle,
            "last_cycle": self.last_cycle,
            "max_representable_population_per_leaf_per_cycle": self.max_representable_per_leaf,
            "max_selected_pixel_multiplicity_per_cycle": self.max_selected_pixel_multiplicity,
            "nonempty_cycle_count": self.nonempty_cycles,
            "population_trace_sha256": self._hasher.hexdigest(),
            "representable_population": self._metric(
                self.representable_total,
                self.representable_min,
                self.representable_max,
                self.nonempty_cycles,
            ),
            "source_population": self._metric(
                self.source_total,
                self.source_min,
                self.source_max,
                self.nonempty_cycles,
            ),
            "span_cycle_count": span,
            "statistics_scope": "SELECTED_NONEMPTY_CYCLES; gaps reported separately",
        }


def build_manifest(config: AdapterConfig) -> dict[str, object]:
    """Build the deterministic semantic manifest without accessing the source."""

    if not isinstance(config, AdapterConfig):
        raise TypeError("config must be AdapterConfig")
    selection: dict[str, object]
    if config.bounded:
        selection = {
            "end_timestamp_exclusive": config.window_end,
            "mode": "BOUNDED_TIME_WINDOW",
            "start_timestamp_inclusive": config.window_start,
        }
    else:
        selection = {
            "end_timestamp_exclusive": None,
            "mode": "STREAMING_FULL_FILE",
            "start_timestamp_inclusive": None,
        }
    manifest: dict[str, object] = {
        "claim_scope": CLAIM_SCOPE,
        "clock": {
            "absolute_cycle_formula": "floor(timestamp_ps/clock_period_ps)",
            "clock_period_ps": config.clock_period_ps,
            "frequency_hz_denominator": config.clock_period_ps,
            "frequency_hz_numerator": 1_000_000_000_000,
            "model_cycle_formula": "absolute_cycle-origin_absolute_cycle",
            "origin_policy": (
                "floor(window_start_ps/clock_period_ps)"
                if config.bounded
                else "absolute_cycle_of_first_source_event"
            ),
        },
        "collision_policy": {
            "buffer_overflow": False,
            "hardware_input_limit": "one arrival bit per physical pixel per cycle",
            "later_occurrence_disposition": COLLISION_REASON,
            "winner": "first occurrence in source order",
        },
        "identity_policy": {
            "model_event_id": "dense zero-based ID for representable selected occurrences",
            "source_event_id": "zero-based physical source line index, including collisions",
        },
        "input_format": {
            "fields": ["timestamp", "x", "y", "polarity"],
            "line_termination": "LF",
            "max_line_bytes": MAX_LINE_BYTES,
            "separator": "single ASCII space",
            "timestamp_fractional_digits": 9,
        },
        "mapping": {
            "local_source_formula": "4*(y%4)+(x%4)",
            "policy": "native x,y direct; no transform, flip, crop, or scale",
            "tile_id_formula": "(y//4)*60+(x//4)",
        },
        "manifest_sha256_scope": "canonical JSON without manifest_sha256 field",
        "schema": MANIFEST_SCHEMA,
        "selection": selection,
        "sensor": {
            "height": SENSOR_HEIGHT,
            "leaf_height": TILE_SIZE,
            "leaf_width": TILE_SIZE,
            "leaf_x_count": TILE_WIDTH,
            "leaf_y_count": TILE_HEIGHT,
            "model_geometry": "240x180",
            "name": "UZH DAVIS240C",
            "pixel_origin": "top_left_0_0",
            "width": SENSOR_WIDTH,
        },
        "source": {
            "caller_locator": config.caller_locator,
            "locator_kind": (
                "CALLER_SUPPLIED_ABSOLUTE_PATH"
                if Path(config.caller_locator).is_absolute()
                else "CALLER_SUPPLIED_RELATIVE_PATH"
            ),
            "required_sha256": config.required_sha256,
        },
        "streaming": {
            "dense_cycle_history": False,
            "full_source_sha256_required_in_all_modes": True,
            "retained_state": "current cycle pixels and aggregate counters only",
        },
        "tag": {
            "formula": "absolute_cycle modulo 2**tag_width",
            "tag_width": config.tag_width,
            "unique_occurrence_identity": False,
            "wrap_is_expected": True,
        },
        "trace": {
            "classification_schema": CLASSIFICATION_TRACE_SCHEMA,
            "model_schema": MODEL_TRACE_SCHEMA,
        },
    }
    manifest["manifest_sha256"] = hashlib.sha256(canonical_json_bytes(manifest)).hexdigest()
    return manifest


def _open_verified(config: AdapterConfig) -> tuple[object, _FileIdentity, str]:
    path = Path(config.caller_locator)
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(path, flags)
    except OSError as error:
        raise UZHAdapterError(f"cannot open caller-supplied events path: {error}") from error
    stream = os.fdopen(descriptor, "rb")
    try:
        before = os.fstat(descriptor)
        identity = _FileIdentity.from_stat(before)
        if not stat.S_ISREG(identity.mode):
            raise UZHAdapterError("events source must be a regular file")
        digest = hashlib.sha256()
        while True:
            chunk = stream.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
        after_hash = _FileIdentity.from_stat(os.fstat(descriptor))
        if after_hash != identity:
            raise UZHAdapterError("events source changed during SHA-256 verification")
        observed = digest.hexdigest()
        if observed != config.required_sha256:
            raise UZHAdapterError(
                f"events SHA-256 mismatch: required {config.required_sha256}, observed {observed}"
            )
        stream.seek(0)
        return stream, identity, observed
    except Exception:
        stream.close()
        raise


def _parse_line(raw: bytes, line_number: int) -> tuple[str, int, int, int, int]:
    if len(raw) > MAX_LINE_BYTES:
        raise UZHAdapterError(f"events.txt:{line_number}: line exceeds {MAX_LINE_BYTES} bytes")
    match = _EVENT_LINE_RE.fullmatch(raw)
    if match is None:
        raise UZHAdapterError(
            f"events.txt:{line_number}: expected exact 'timestamp x y polarity\\n' format"
        )
    timestamp_raw = match.group(1) + b"." + match.group(2)
    timestamp_text = timestamp_raw.decode("ascii")
    timestamp_ps = int(match.group(1)) * 1_000_000_000_000 + int(match.group(2)) * 1_000
    x = int(match.group(3))
    y = int(match.group(4))
    polarity = int(match.group(5))
    if x >= SENSOR_WIDTH or y >= SENSOR_HEIGHT:
        raise UZHAdapterError(
            f"events.txt:{line_number}: coordinate ({x},{y}) is outside 240x180"
        )
    return timestamp_text, timestamp_ps, x, y, polarity


def _model_payload(occurrence: Occurrence) -> dict[str, int]:
    return {
        "event_id": occurrence.event_id,
        "occurrence_cycle": occurrence.occurrence_cycle,
        "polarity": occurrence.polarity,
        "tag": occurrence.tag,
        "x": occurrence.x,
        "y": occurrence.y,
    }


def scan_events(
    config: AdapterConfig,
    *,
    event_sink: Callable[[AdaptedEvent], None] | None = None,
) -> dict[str, object]:
    """Verify and stream the source, returning a deterministic receipt.

    ``event_sink`` is called once for every selected source occurrence,
    including collision records.  Consumers must treat the run as qualified
    only after this function returns its receipt.
    """

    if not isinstance(config, AdapterConfig):
        raise TypeError("config must be AdapterConfig")
    if event_sink is not None and not callable(event_sink):
        raise TypeError("event_sink must be callable or None")
    manifest = build_manifest(config)
    stream, identity, observed_sha256 = _open_verified(config)
    parse_hasher = hashlib.sha256()
    classification_hasher = hashlib.sha256()
    model_hasher = hashlib.sha256()
    population = _PopulationAccumulator()

    start_ps = _timestamp_ps(config.window_start, "window_start") if config.bounded else None
    end_ps = _timestamp_ps(config.window_end, "window_end") if config.bounded else None
    origin_absolute_cycle = (
        start_ps // config.clock_period_ps if start_ps is not None else None
    )
    previous_timestamp_ps: int | None = None
    current_absolute_cycle: int | None = None
    seen_pixels: dict[tuple[int, int], int] = {}

    selected_cycle: int | None = None
    cycle_source_count = cycle_representable_count = cycle_collision_count = 0
    cycle_leaf_counts: dict[int, int] = {}
    cycle_selected_pixel_counts: dict[tuple[int, int], int] = {}

    source_file_line_count = source_count = representable_count = collision_count = 0
    model_event_id = 0
    first_selected_source_event_id: int | None = None
    last_selected_source_event_id: int | None = None
    first_selected_timestamp: str | None = None
    last_selected_timestamp: str | None = None
    first_selected_absolute_cycle: int | None = None
    last_selected_absolute_cycle: int | None = None

    def flush_selected_cycle() -> None:
        nonlocal cycle_source_count, cycle_representable_count, cycle_collision_count
        nonlocal cycle_leaf_counts, cycle_selected_pixel_counts
        if selected_cycle is None:
            return
        population.add(
            selected_cycle,
            cycle_source_count,
            cycle_representable_count,
            cycle_collision_count,
            max(cycle_leaf_counts.values(), default=0),
            max(cycle_selected_pixel_counts.values(), default=0),
        )
        cycle_source_count = cycle_representable_count = cycle_collision_count = 0
        cycle_leaf_counts = {}
        cycle_selected_pixel_counts = {}

    try:
        line_number = 0
        while True:
            raw = stream.readline(MAX_LINE_BYTES + 1)
            if not raw:
                break
            line_number += 1
            parse_hasher.update(raw)
            source_event_id = line_number - 1
            source_file_line_count += 1
            timestamp_text, timestamp_ps, x, y, polarity = _parse_line(raw, line_number)
            if previous_timestamp_ps is not None and timestamp_ps < previous_timestamp_ps:
                raise UZHAdapterError(
                    f"events.txt:{line_number}: timestamp moved backwards"
                )
            previous_timestamp_ps = timestamp_ps
            absolute_cycle = timestamp_ps // config.clock_period_ps
            if origin_absolute_cycle is None:
                origin_absolute_cycle = absolute_cycle
            if current_absolute_cycle != absolute_cycle:
                current_absolute_cycle = absolute_cycle
                seen_pixels = {}
            pixel = (x, y)
            prior_source_event_id = seen_pixels.get(pixel)
            if prior_source_event_id is None:
                seen_pixels[pixel] = source_event_id

            selected = (
                True
                if start_ps is None or end_ps is None
                else start_ps <= timestamp_ps < end_ps
            )
            if not selected:
                continue
            occurrence_cycle = absolute_cycle - origin_absolute_cycle
            if occurrence_cycle < 0:
                raise AssertionError("selected event precedes its configured cycle origin")
            if selected_cycle != occurrence_cycle:
                flush_selected_cycle()
                selected_cycle = occurrence_cycle

            selected_event_id = source_count
            source_count += 1
            cycle_source_count += 1
            cycle_selected_pixel_counts[pixel] = cycle_selected_pixel_counts.get(pixel, 0) + 1
            is_collision = prior_source_event_id is not None
            assigned_model_id = None if is_collision else model_event_id
            tile_x, local_x = divmod(x, TILE_SIZE)
            tile_y, local_y = divmod(y, TILE_SIZE)
            tile_id = tile_y * TILE_WIDTH + tile_x
            tag = absolute_cycle & ((1 << config.tag_width) - 1)
            disposition = COLLISION_REASON if is_collision else "REPRESENTABLE"
            adapted = AdaptedEvent(
                source_event_id=source_event_id,
                selected_event_id=selected_event_id,
                model_event_id=assigned_model_id,
                timestamp_text=timestamp_text,
                timestamp_ps=timestamp_ps,
                absolute_cycle=absolute_cycle,
                occurrence_cycle=occurrence_cycle,
                x=x,
                y=y,
                polarity=polarity,
                tile_x=tile_x,
                tile_y=tile_y,
                tile_id=tile_id,
                local_x=local_x,
                local_y=local_y,
                source=local_y * TILE_SIZE + local_x,
                tag=tag,
                disposition=disposition,
                collides_with_source_event_id=prior_source_event_id,
            )
            classification_hasher.update(canonical_json_bytes(adapted.classification_payload()))
            if is_collision:
                collision_count += 1
                cycle_collision_count += 1
            else:
                occurrence = adapted.to_occurrence()
                if occurrence is None:
                    raise AssertionError("representable event lacks a model occurrence")
                model_hasher.update(canonical_json_bytes(_model_payload(occurrence)))
                representable_count += 1
                cycle_representable_count += 1
                cycle_leaf_counts[tile_id] = cycle_leaf_counts.get(tile_id, 0) + 1
                model_event_id += 1
            if first_selected_source_event_id is None:
                first_selected_source_event_id = source_event_id
                first_selected_timestamp = timestamp_text
                first_selected_absolute_cycle = absolute_cycle
            last_selected_source_event_id = source_event_id
            last_selected_timestamp = timestamp_text
            last_selected_absolute_cycle = absolute_cycle
            if event_sink is not None:
                event_sink(adapted)
        flush_selected_cycle()
        final_identity = _FileIdentity.from_stat(os.fstat(stream.fileno()))
        if final_identity != identity:
            raise UZHAdapterError("events source changed during parsing")
        if parse_hasher.hexdigest() != observed_sha256:
            raise UZHAdapterError("events bytes changed between verification and parsing")
    finally:
        stream.close()

    if source_file_line_count == 0:
        raise UZHAdapterError("events source is empty")
    if source_count != representable_count + collision_count:
        raise AssertionError("adapter conservation failed")

    receipt: dict[str, object] = {
        "assay": {
            "clock_period_ps": config.clock_period_ps,
            "frequency_hz_denominator": config.clock_period_ps,
            "frequency_hz_numerator": 1_000_000_000_000,
            "tag_width": config.tag_width,
            "window_end_exclusive": config.window_end,
            "window_start_inclusive": config.window_start,
        },
        "claim_scope": CLAIM_SCOPE,
        "collision_accounting": {
            "buffer_overflow": False,
            "classified_before_buffer_model": True,
            "reason": COLLISION_REASON,
        },
        "conservation": {
            "equation": "source_count=representable_count+same_pixel_same_cycle_collision_count",
            "verified": True,
        },
        "manifest_sha256": manifest["manifest_sha256"],
        "metrics": {
            "representable_count": representable_count,
            "same_pixel_same_cycle_collision_count": collision_count,
            "source_count": source_count,
        },
        "model_stream": {
            "event_id_first": 0 if representable_count else None,
            "event_id_last": representable_count - 1 if representable_count else None,
            "event_id_policy": "dense over representable selected occurrences",
            "frozen_scale240_3072_cycle_compatible": (
                population.last_cycle is None or population.last_cycle < 3072
            ),
            "cycle_model_execution_note": "current cycle model has a frozen 3072-cycle stimulus",
            "cycle_model_execution_status": "NOT_RUN_BY_ADAPTER",
            "max_occurrence_cycle": population.last_cycle,
            "model_trace_schema": MODEL_TRACE_SCHEMA,
            "tag_formula": "absolute_cycle modulo 2**tag_width",
            "trace_sha256": model_hasher.hexdigest(),
        },
        "physical_status": "NOT_EVALUATED",
        "population": population.result(),
        "receipt_sha256_scope": "canonical JSON without receipt_sha256 field",
        "rtl_status": "NOT_EVALUATED",
        "schema": RECEIPT_SCHEMA,
        "selection": {
            "first_absolute_cycle": first_selected_absolute_cycle,
            "first_source_event_id": first_selected_source_event_id,
            "first_timestamp": first_selected_timestamp,
            "last_absolute_cycle": last_selected_absolute_cycle,
            "last_source_event_id": last_selected_source_event_id,
            "last_timestamp": last_selected_timestamp,
            "mode": manifest["selection"]["mode"],
            "origin_absolute_cycle": origin_absolute_cycle,
            "selected_scope_is_empty": source_count == 0,
        },
        "source_identity": {
            "basename": Path(config.caller_locator).name,
            "caller_locator": config.caller_locator,
            "observed_sha256": observed_sha256,
            "required_sha256": config.required_sha256,
            "size_bytes": identity.size,
            "source_file_line_count": source_file_line_count,
        },
        "status": STATUS,
        "trace": {
            "classification_trace_schema": CLASSIFICATION_TRACE_SCHEMA,
            "classification_trace_sha256": classification_hasher.hexdigest(),
            "record_count": source_count,
            "trace_sha256": model_hasher.hexdigest(),
        },
    }
    receipt["receipt_sha256"] = hashlib.sha256(canonical_json_bytes(receipt)).hexdigest()
    return receipt


def scan_model_occurrences(
    config: AdapterConfig,
    *,
    occurrence_sink: Callable[[Occurrence], None],
) -> dict[str, object]:
    """Stream only representable events as dense-ID model ``Occurrence`` values."""

    if not callable(occurrence_sink):
        raise TypeError("occurrence_sink must be callable")

    def consume(adapted: AdaptedEvent) -> None:
        occurrence = adapted.to_occurrence()
        if occurrence is not None:
            occurrence_sink(occurrence)

    return scan_events(config, event_sink=consume)


__all__ = (
    "AdapterConfig",
    "AdaptedEvent",
    "CLASSIFICATION_TRACE_SCHEMA",
    "CLAIM_SCOPE",
    "COLLISION_REASON",
    "MANIFEST_SCHEMA",
    "MODEL_TRACE_SCHEMA",
    "RECEIPT_SCHEMA",
    "STATUS",
    "UZHAdapterError",
    "build_manifest",
    "canonical_json_bytes",
    "scan_events",
    "scan_model_occurrences",
)
