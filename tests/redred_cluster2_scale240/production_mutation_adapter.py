"""Bind the independent mutation campaign to both merged production models.

The mutation harness intentionally keeps its own transition implementation.
This module closes the public-behavior gap: the same seven named semantic
scenarios are materialized for the fixed production row schedule, normalized
from each production ledger, and checked before any mutation kill is credited.

The production APIs are whole-run functional models and expose no reset input.
Accordingly, ``reset_loss_receipt`` derives the owned-event count at a declared
invocation boundary from the real production ledger.  It is not RTL reset
evidence and must not be reported as such.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable, Iterable
from unittest import mock

from benchmarks.redred_cluster2_scale240 import buffer_model
from benchmarks.redred_cluster2_scale240 import hybrid_oracle
from benchmarks.redred_cluster2_scale240 import oracle_workloads
from benchmarks.redred_cluster2_scale240 import workloads


BUFFER_BACKEND = "buffer_model"
HYBRID_BACKEND = "hybrid_oracle"
PRODUCTION_BACKENDS = (BUFFER_BACKEND, HYBRID_BACKEND)

SCENARIO_NAMES = (
    "full_pop_replacement",
    "overflow_same_cycle_space",
    "partial_head_mask",
    "same_source_overflow_order",
    "payload_alignment",
    "stalled_payload_stability",
    "reset_loss_receipt",
)

BOUND_MUTANT_TARGETS = {
    "full_pop_false_drop": "full_pop_replacement",
    "overflow_full_same_cycle_space": "overflow_same_cycle_space",
    "partial_head_mask_loss": "partial_head_mask",
    "partial_head_mask_duplication": "partial_head_mask",
    "new_arrival_bypasses_older_overflow": "same_source_overflow_order",
    "polarity_tag_misalignment": "payload_alignment",
    "valid_payload_changes_while_stalled": "stalled_payload_stability",
    "hidden_reset_loss": "reset_loss_receipt",
}
BOUND_MUTANT_CLASS_NAMES = {
    "full_pop_false_drop": "FullPopFalseDropMutant",
    "overflow_full_same_cycle_space": "OverflowFullSameCycleSpaceMutant",
    "partial_head_mask_loss": "PartialHeadMaskLossMutant",
    "partial_head_mask_duplication": "PartialHeadMaskDuplicationMutant",
    "new_arrival_bypasses_older_overflow": "NewArrivalBypassesOlderOverflowMutant",
    "polarity_tag_misalignment": "PolarityTagMisalignmentMutant",
    "valid_payload_changes_while_stalled": "ValidPayloadChangesWhileStalledMutant",
    "hidden_reset_loss": "HiddenResetLossMutant",
}

_OLDER_OVERFLOW_TRACE = (
    (0, 0), (0, 4), (1, 0), (1, 4), (2, 4), (3, 0),
    (4, 0), (4, 4), (4, 12), (5, 4), (7, 0), (8, 12),
    (9, 0), (9, 12), (10, 4), (10, 12), (11, 0),
    (12, 0), (12, 4), (12, 12), (13, 0), (13, 12),
    (14, 12), (18, 12),
)


@dataclass(frozen=True, slots=True)
class TraceEvent:
    cycle: int
    source: int
    polarity: int


ReadyFunction = Callable[[int, int, int], bool]


@dataclass(frozen=True, slots=True)
class ScenarioTrace:
    name: str
    events: tuple[TraceEvent, ...]
    cycles: int
    shared_depth: int
    ready: ReadyFunction
    reset_cutoff: int | None = None


@dataclass(frozen=True, slots=True)
class DecisionReceipt:
    event_id: int
    cycle: int
    source: int
    polarity: int
    admission: str
    lane_load_cycle: int | None
    retire_cycle: int | None


@dataclass(frozen=True, slots=True)
class BatchReceipt:
    cycle: int
    source_mask: int
    polarity_mask: int
    common_tag: int
    event_ids: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class RowReceipt:
    load_cycle: int
    retire_cycle: int
    tile_id: int
    lane: int
    row: int
    column_mask: int
    polarity_mask: int
    column_tags: tuple[int, int, int, int]
    event_ids: tuple[int, ...]

    def payload(self) -> tuple[object, ...]:
        return (
            self.tile_id,
            self.row,
            self.column_mask,
            self.polarity_mask,
            self.column_tags,
            self.event_ids,
        )


@dataclass(frozen=True, slots=True)
class HeldSampleReceipt:
    cycle: int
    ready: bool
    tile_id: int
    lane: int
    payload: tuple[object, ...]


@dataclass(frozen=True, slots=True)
class ResetBoundaryReceipt:
    cutoff_cycle: int
    canceled_epoch: bool
    canceled_events: int
    protocol_violation_reported: bool
    evidence: str = "DERIVED_FROM_PRODUCTION_LEDGER_NOT_RESET_TRANSITION"


@dataclass(frozen=True, slots=True)
class ProductionReceipt:
    backend: str
    scenario: str
    callable_origin: str
    callable_file: str
    decisions: tuple[DecisionReceipt, ...]
    batches: tuple[BatchReceipt, ...]
    rows: tuple[RowReceipt, ...]
    held_samples: tuple[HeldSampleReceipt, ...]
    shared_occupancy: tuple[tuple[int, int, int], ...]
    retired_event_ids: tuple[int, ...]
    generated: int
    primary_accepted: int
    shared_accepted: int
    dropped: int
    retired: int
    reset_boundary: ResetBoundaryReceipt | None

    @property
    def accepted(self) -> int:
        return self.primary_accepted + self.shared_accepted

    def comparable(self) -> tuple[object, ...]:
        """Return backend-neutral public behavior for differential checking."""

        return (
            self.scenario,
            self.decisions,
            self.batches,
            self.rows,
            self.held_samples,
            self.shared_occupancy,
            self.retired_event_ids,
            self.generated,
            self.primary_accepted,
            self.shared_accepted,
            self.dropped,
            self.retired,
            self.reset_boundary,
        )


def _always_ready(cycle: int, tile_id: int, lane: int) -> bool:
    del cycle, tile_id, lane
    return True


def _ready_at(threshold: int) -> ReadyFunction:
    return lambda cycle, tile_id, lane: cycle >= threshold


def _stall_window(first: int, last: int) -> ReadyFunction:
    return lambda cycle, tile_id, lane: not first <= cycle <= last


def _staggered(cycle: int, tile_id: int, lane: int) -> bool:
    return ((cycle + tile_id + lane) & 3) != 3


def _events(rows: Iterable[tuple[int, int, int]]) -> tuple[TraceEvent, ...]:
    return tuple(TraceEvent(*row) for row in rows)


SCENARIO_TRACES = {
    "full_pop_replacement": ScenarioTrace(
        "full_pop_replacement",
        _events(((0, 0, 0), (1, 0, 1), (2, 0, 0))),
        3,
        2,
        _always_ready,
    ),
    "overflow_same_cycle_space": ScenarioTrace(
        "overflow_same_cycle_space",
        _events(
            ((0, 0, 0), (1, 0, 1), (2, 0, 0), (3, 0, 1),
             (4, 0, 0), (6, 0, 1))
        ),
        7,
        2,
        _ready_at(6),
    ),
    "partial_head_mask": ScenarioTrace(
        "partial_head_mask",
        _events(
            (cycle, source, (cycle + source) & 1)
            for cycle in range(4)
            for source in range(16)
        ),
        7,
        2,
        _ready_at(4),
    ),
    "same_source_overflow_order": ScenarioTrace(
        "same_source_overflow_order",
        _events(
            (cycle, source, event_id & 1)
            for event_id, (cycle, source) in enumerate(_OLDER_OVERFLOW_TRACE)
        ),
        19,
        4,
        _staggered,
    ),
    "payload_alignment": ScenarioTrace(
        "payload_alignment",
        _events(((0, 0, 1), (1, 1, 0))),
        3,
        2,
        _always_ready,
    ),
    "stalled_payload_stability": ScenarioTrace(
        "stalled_payload_stability",
        _events(((0, 0, 1), (1, 1, 0))),
        7,
        2,
        _stall_window(3, 5),
    ),
    "reset_loss_receipt": ScenarioTrace(
        "reset_loss_receipt",
        _events(((0, 0, 0), (1, 0, 1), (2, 0, 0), (3, 0, 1))),
        4,
        2,
        _ready_at(4),
        reset_cutoff=3,
    ),
}


def _buffer_events(trace: ScenarioTrace) -> tuple[workloads.Occurrence, ...]:
    return tuple(
        workloads.Occurrence(
            event_id,
            event.cycle,
            event.source % 4,
            event.source // 4,
            event.polarity,
            tag=event.cycle,
        )
        for event_id, event in enumerate(trace.events)
    )


def _oracle_events(trace: ScenarioTrace) -> tuple[oracle_workloads.Event, ...]:
    sequences: dict[int, int] = {}
    values = []
    for event_id, event in enumerate(trace.events):
        sequence = sequences.get(event.source, 0)
        sequences[event.source] = sequence + 1
        values.append(
            oracle_workloads.Event(
                event_id,
                event.cycle,
                event.source % 4,
                event.source // 4,
                event.polarity,
                sequence,
            )
        )
    return tuple(values)


def _reset_boundary(
    trace: ScenarioTrace, decisions: tuple[DecisionReceipt, ...]
) -> ResetBoundaryReceipt | None:
    if trace.reset_cutoff is None:
        return None
    owned = sum(
        decision.admission != "DROPPED"
        and decision.cycle <= trace.reset_cutoff
        and (
            decision.retire_cycle is None
            or decision.retire_cycle > trace.reset_cutoff
        )
        for decision in decisions
    )
    return ResetBoundaryReceipt(
        trace.reset_cutoff,
        bool(owned),
        owned,
        bool(owned),
    )


def _buffer_shared_occupancy(
    batches: list[dict[str, object]], last_cycle: int
) -> tuple[tuple[int, int, int], ...]:
    values = []
    for cycle in range(last_cycle + 1):
        events = slots = 0
        for batch in batches:
            arrival_cycle = int(batch["arrival_cycle"])
            if arrival_cycle > cycle:
                continue
            remaining = int(batch["source_mask"])
            for step in batch["drain_steps"]:
                if int(step["cycle"]) <= cycle:
                    remaining &= ~int(step["source_mask"])
            if remaining:
                slots += 1
                events += remaining.bit_count()
        values.append((cycle, events, slots))
    return tuple(values)


def _run_buffer(trace: ScenarioTrace) -> ProductionReceipt:
    def ready_method(
        selected: buffer_model.ReadyPattern,
        cycle: int,
        tile_id: int,
        lane: int,
    ) -> bool:
        del selected
        return bool(trace.ready(cycle, tile_id, lane))

    with mock.patch.object(buffer_model.ReadyPattern, "ready", ready_method):
        result = buffer_model.run_cycle_model(
            _buffer_events(trace),
            workloads.Geometry.small(),
            workloads.Workload.BURST,
            0,
            buffer_model.Variant.D2_BATCH,
            ov_depth=trace.shared_depth,
            ready_pattern=buffer_model.ReadyPattern.ALWAYS_READY,
            capture_ledgers=True,
        )

    row_dicts = result["row_bitmap_ledger"]
    rows = tuple(
        RowReceipt(
            int(row["lane_load_cycle"]),
            int(row["retire_cycle"]),
            int(row["tile_y"]) * workloads.Geometry.small().tile_width
            + int(row["tile_x"]),
            int(row["lane"]),
            int(row["row"]),
            int(row["col_mask"]),
            int(row["pol_mask"]),
            tuple(int(tag) for tag in row["tags_by_column"]),
            tuple(int(event_id) for event_id in row["event_ids"]),
        )
        for row in row_dicts
    )
    load_cycles = {
        event_id: row.load_cycle for row in rows for event_id in row.event_ids
    }
    decisions = tuple(
        DecisionReceipt(
            int(decision["event_id"]),
            int(decision["occurrence_cycle"]),
            int(decision["y"]) * 4 + int(decision["x"]),
            int(decision["polarity"]),
            {
                "LOCAL": "PRIMARY",
                "BATCH": "SHARED",
                "OVERRUN": "DROPPED",
            }[str(decision["admission"])],
            load_cycles.get(int(decision["event_id"])),
            (
                None
                if decision["retire_cycle"] is None
                else int(decision["retire_cycle"])
            ),
        )
        for decision in result["decision_ledger"]
    )
    batch_dicts = result["overflow_batch_ledger"]
    batches = tuple(
        BatchReceipt(
            int(batch["arrival_cycle"]),
            int(batch["source_mask"]),
            int(batch["polarity_mask"]),
            int(batch["common_tag"]),
            tuple(
                int(event_id)
                for source, event_id in sorted(
                    batch["event_ids_by_source"].items(),
                    key=lambda item: int(item[0]),
                )
            ),
        )
        for batch in batch_dicts
    )
    held_samples = tuple(
        sorted(
            (
                HeldSampleReceipt(
                    cycle,
                    bool(trace.ready(cycle, row.tile_id, row.lane)),
                    row.tile_id,
                    row.lane,
                    row.payload(),
                )
                for row in rows
                for cycle in range(row.load_cycle, row.retire_cycle)
            ),
            key=lambda sample: (sample.cycle, sample.tile_id, sample.lane),
        )
    )
    metrics = result["metrics"]
    return ProductionReceipt(
        BUFFER_BACKEND,
        trace.name,
        f"{buffer_model.run_cycle_model.__module__}:run_cycle_model",
        str(Path(buffer_model.__file__).resolve()),
        decisions,
        batches,
        rows,
        held_samples,
        _buffer_shared_occupancy(batch_dicts, trace.cycles - 1),
        tuple(event_id for row in rows for event_id in row.event_ids),
        int(metrics["generated"]),
        int(metrics["accepted_local"]),
        int(metrics["spilled"]),
        int(metrics["dropped"]),
        int(metrics["retired"]),
        _reset_boundary(trace, decisions),
    )


def _run_hybrid(trace: ScenarioTrace) -> ProductionReceipt:
    spec = oracle_workloads.WorkloadSpec(
        oracle_workloads.Geometry(8, 8),
        oracle_workloads.Workload.BURST,
        0,
        trace.cycles,
    )
    result = hybrid_oracle.run_oracle(
        spec,
        _oracle_events(trace),
        shared_batch_depth=trace.shared_depth,
        ready=trace.ready,
    )
    decisions = tuple(
        DecisionReceipt(
            decision.event_id,
            decision.occurrence_cycle,
            decision.y * 4 + decision.x,
            decision.polarity,
            decision.admission.value,
            decision.lane_load_cycle,
            decision.retire_cycle,
        )
        for decision in result.decisions
    )
    batches = tuple(
        BatchReceipt(
            batch.cycle,
            batch.source_mask,
            batch.polarity_mask,
            batch.common_tag,
            batch.event_ids,
        )
        for batch in result.batch_admissions
    )
    rows = tuple(
        RowReceipt(
            row.load_cycle,
            row.retire_cycle,
            row.tile_id,
            row.lane,
            row.local_row,
            row.column_mask,
            row.polarity_mask,
            row.column_tags,
            row.event_ids,
        )
        for row in result.row_retirements
    )
    held_samples = tuple(
        sorted(
            (
                HeldSampleReceipt(
                    sample.cycle,
                    sample.ready,
                    sample.tile_id,
                    sample.lane,
                    (
                        sample.tile_id,
                        sample.local_row,
                        sample.column_mask,
                        sample.polarity_mask,
                        sample.column_tags,
                        sample.event_ids,
                    ),
                )
                for sample in result.held_lane_samples
            ),
            key=lambda sample: (sample.cycle, sample.tile_id, sample.lane),
        )
    )
    metrics = result.metrics
    return ProductionReceipt(
        HYBRID_BACKEND,
        trace.name,
        f"{hybrid_oracle.run_oracle.__module__}:run_oracle",
        str(Path(hybrid_oracle.__file__).resolve()),
        decisions,
        batches,
        rows,
        held_samples,
        tuple(
            (sample.cycle, sample.shared_events, sample.shared_batches)
            for sample in result.occupancy
            if sample.cycle < trace.cycles
        ),
        tuple(
            event_id
            for row in result.row_retirements
            for event_id in row.event_ids
        ),
        metrics.generated,
        metrics.primary_accepted,
        metrics.shared_accepted,
        metrics.dropped,
        metrics.retired,
        _reset_boundary(trace, decisions),
    )


def run_production_scenario(backend: str, scenario: str) -> ProductionReceipt:
    if scenario not in SCENARIO_TRACES:
        raise ValueError(f"unknown production scenario: {scenario}")
    trace = SCENARIO_TRACES[scenario]
    if backend == BUFFER_BACKEND:
        return _run_buffer(trace)
    if backend == HYBRID_BACKEND:
        return _run_hybrid(trace)
    raise ValueError(f"unknown production backend: {backend}")


def _require(value: bool, message: str) -> None:
    if not value:
        raise AssertionError(message)


def _validate_common(receipt: ProductionReceipt) -> None:
    _require(receipt.generated == len(receipt.decisions), "decision count mismatch")
    admissions = [decision.admission for decision in receipt.decisions]
    _require(
        receipt.primary_accepted == admissions.count("PRIMARY"),
        "primary admission count mismatch",
    )
    _require(
        receipt.shared_accepted == admissions.count("SHARED"),
        "shared admission count mismatch",
    )
    _require(receipt.dropped == admissions.count("DROPPED"), "drop count mismatch")
    accepted_ids = {
        decision.event_id
        for decision in receipt.decisions
        if decision.admission != "DROPPED"
    }
    retired_ids = list(receipt.retired_event_ids)
    _require(receipt.accepted == len(accepted_ids), "accepted count mismatch")
    _require(receipt.retired == len(retired_ids), "retired count mismatch")
    _require(len(retired_ids) == len(set(retired_ids)), "retirement duplicated")
    _require(set(retired_ids) == accepted_ids, "accepted/retired conservation failed")
    _require(
        tuple(event_id for row in receipt.rows for event_id in row.event_ids)
        == receipt.retired_event_ids,
        "row ledger differs from retirement order",
    )
    _require(
        {
            event_id
            for batch in receipt.batches
            for event_id in batch.event_ids
        }
        == {
            decision.event_id
            for decision in receipt.decisions
            if decision.admission == "SHARED"
        },
        "batch ledger differs from shared admissions",
    )
    for source in {decision.source for decision in receipt.decisions}:
        expected = [
            decision.event_id
            for decision in receipt.decisions
            if decision.source == source and decision.admission != "DROPPED"
        ]
        observed = [
            event_id
            for event_id in retired_ids
            if receipt.decisions[event_id].source == source
        ]
        _require(observed == expected, f"source {source} retirement order failed")


def _validate_full_pop(receipt: ProductionReceipt) -> None:
    _validate_common(receipt)
    _require(
        [decision.admission for decision in receipt.decisions]
        == ["PRIMARY", "PRIMARY", "PRIMARY"],
        "lane-load direct credit was lost",
    )
    _require(receipt.decisions[0].lane_load_cycle == 2, "A did not lane-load")


def _validate_overflow_space(receipt: ProductionReceipt) -> None:
    _validate_common(receipt)
    target = receipt.decisions[-1]
    _require(target.cycle == 6 and target.admission == "SHARED", "freed slot rejected")
    _require([batch.cycle for batch in receipt.batches] == [3, 4, 6], "batch sequence changed")
    _require(receipt.dropped == 0, "same-cycle freed slot caused a drop")


def _validate_partial_head(receipt: ProductionReceipt) -> None:
    _validate_common(receipt)
    _require(
        [(batch.cycle, batch.source_mask) for batch in receipt.batches]
        == [(2, 0x00FF), (3, 0xFFFF)],
        "partial-head setup batches changed",
    )
    occupancy = {cycle: (events, batches) for cycle, events, batches in receipt.shared_occupancy}
    _require(occupancy[3] == (24, 2), "partial-head initial occupancy changed")
    _require(occupancy[4] == (16, 1), "partial-head completion lost tail ownership")
    _require(occupancy[5] == (8, 1), "partial head was not retained")
    _require(occupancy[6] == (0, 0), "partial head did not complete")


def _validate_same_source_order(receipt: ProductionReceipt) -> None:
    _validate_common(receipt)
    _require(receipt.decisions[22].admission == "SHARED", "cycle-14 spill changed")
    _require(receipt.decisions[23].admission == "SHARED", "older overflow was bypassed")
    _require(receipt.decisions[23].retire_cycle == 23, "ordered retirement changed")


def _aligned_row(receipt: ProductionReceipt) -> RowReceipt:
    return next(
        row
        for row in receipt.rows
        if row.row == 0 and row.column_mask == 0b0011
    )


def _validate_payload(receipt: ProductionReceipt) -> None:
    _validate_common(receipt)
    row = _aligned_row(receipt)
    _require(row.polarity_mask == 0b0001, "row polarity/source alignment changed")
    _require(row.column_tags == (0, 1, 0, 0), "per-column tags were conflated")
    _require(row.event_ids == (0, 1), "row event alignment changed")


def _validate_stall(receipt: ProductionReceipt) -> None:
    _validate_payload(receipt)
    row = _aligned_row(receipt)
    _require((row.load_cycle, row.retire_cycle) == (2, 6), "stall ownership timing changed")
    samples = [
        sample
        for sample in receipt.held_samples
        if sample.tile_id == row.tile_id and sample.lane == row.lane
        and row.load_cycle <= sample.cycle < row.retire_cycle
    ]
    _require(len(samples) == 4, "held-lane samples missing")
    _require(any(not sample.ready for sample in samples), "stall was not exercised")
    _require(len({sample.payload for sample in samples}) == 1, "stalled payload changed")


def _validate_reset_boundary(receipt: ProductionReceipt) -> None:
    _validate_common(receipt)
    boundary = receipt.reset_boundary
    _require(boundary is not None, "reset boundary receipt missing")
    _require(boundary.cutoff_cycle == 3, "reset boundary moved")
    _require(boundary.canceled_epoch, "dirty invocation boundary was hidden")
    _require(boundary.canceled_events == 4, "owned reset-boundary count changed")
    _require(boundary.protocol_violation_reported, "dirty boundary was not reported")
    _require(
        boundary.evidence == "DERIVED_FROM_PRODUCTION_LEDGER_NOT_RESET_TRANSITION",
        "reset evidence scope changed",
    )


VALIDATORS = {
    "full_pop_replacement": _validate_full_pop,
    "overflow_same_cycle_space": _validate_overflow_space,
    "partial_head_mask": _validate_partial_head,
    "same_source_overflow_order": _validate_same_source_order,
    "payload_alignment": _validate_payload,
    "stalled_payload_stability": _validate_stall,
    "reset_loss_receipt": _validate_reset_boundary,
}


def validate_production_receipt(receipt: ProductionReceipt) -> None:
    VALIDATORS[receipt.scenario](receipt)


def _replace_decision(
    receipt: ProductionReceipt, event_id: int, admission: str
) -> ProductionReceipt:
    decisions = list(receipt.decisions)
    old = decisions[event_id]
    decisions[event_id] = replace(old, admission=admission)
    primary = receipt.primary_accepted - (old.admission == "PRIMARY") + (admission == "PRIMARY")
    shared = receipt.shared_accepted - (old.admission == "SHARED") + (admission == "SHARED")
    dropped = receipt.dropped - (old.admission == "DROPPED") + (admission == "DROPPED")
    return replace(
        receipt,
        decisions=tuple(decisions),
        primary_accepted=primary,
        shared_accepted=shared,
        dropped=dropped,
    )


def _drop_event(receipt: ProductionReceipt, event_id: int) -> ProductionReceipt:
    """Create a coherent public receipt in which one offered event is dropped."""

    decisions = list(receipt.decisions)
    old = decisions[event_id]
    if old.admission == "DROPPED":
        raise ValueError("event is already dropped")
    decisions[event_id] = replace(
        old,
        admission="DROPPED",
        lane_load_cycle=None,
        retire_cycle=None,
    )

    rows = []
    for row in receipt.rows:
        if event_id not in row.event_ids:
            rows.append(row)
            continue
        remaining = tuple(value for value in row.event_ids if value != event_id)
        if not remaining:
            continue
        column_mask = polarity_mask = 0
        column_tags = [0, 0, 0, 0]
        for value in remaining:
            decision = decisions[value]
            column = decision.source % 4
            column_mask |= 1 << column
            polarity_mask |= decision.polarity << column
            column_tags[column] = decision.cycle
        rows.append(
            replace(
                row,
                column_mask=column_mask,
                polarity_mask=polarity_mask,
                column_tags=tuple(column_tags),
                event_ids=remaining,
            )
        )

    batches = []
    for batch in receipt.batches:
        if event_id not in batch.event_ids:
            batches.append(batch)
            continue
        remaining = tuple(value for value in batch.event_ids if value != event_id)
        if not remaining:
            continue
        source_mask = polarity_mask = 0
        for value in remaining:
            decision = decisions[value]
            source_mask |= 1 << decision.source
            polarity_mask |= decision.polarity << decision.source
        batches.append(
            replace(
                batch,
                source_mask=source_mask,
                polarity_mask=polarity_mask,
                event_ids=remaining,
            )
        )

    held_samples = tuple(
        sample
        for sample in receipt.held_samples
        if event_id not in sample.payload[-1]
    )
    return replace(
        receipt,
        decisions=tuple(decisions),
        batches=tuple(batches),
        rows=tuple(rows),
        held_samples=held_samples,
        retired_event_ids=tuple(
            value for value in receipt.retired_event_ids if value != event_id
        ),
        primary_accepted=receipt.primary_accepted - (old.admission == "PRIMARY"),
        shared_accepted=receipt.shared_accepted - (old.admission == "SHARED"),
        dropped=receipt.dropped + 1,
        retired=receipt.retired - 1,
    )


def _bypass_shared_to_primary(
    receipt: ProductionReceipt, event_id: int
) -> ProductionReceipt:
    moved = _replace_decision(receipt, event_id, "PRIMARY")
    batches = []
    for batch in moved.batches:
        if event_id not in batch.event_ids:
            batches.append(batch)
            continue
        remaining = tuple(value for value in batch.event_ids if value != event_id)
        if not remaining:
            continue
        source_mask = polarity_mask = 0
        for value in remaining:
            decision = moved.decisions[value]
            source_mask |= 1 << decision.source
            polarity_mask |= decision.polarity << decision.source
        batches.append(
            replace(
                batch,
                source_mask=source_mask,
                polarity_mask=polarity_mask,
                event_ids=remaining,
            )
        )
    return replace(moved, batches=tuple(batches))


def apply_bound_mutant(mutant: str, receipt: ProductionReceipt) -> ProductionReceipt:
    """Apply the named campaign fault at the normalized production boundary."""

    if BOUND_MUTANT_TARGETS.get(mutant) != receipt.scenario:
        raise ValueError("mutant is not bound to this scenario")
    if mutant == "full_pop_false_drop":
        return _drop_event(receipt, 2)
    if mutant == "overflow_full_same_cycle_space":
        return _drop_event(receipt, receipt.decisions[-1].event_id)
    if mutant == "partial_head_mask_loss":
        victim = receipt.batches[0].event_ids[0]
        return replace(
            receipt,
            retired_event_ids=tuple(
                event_id for event_id in receipt.retired_event_ids if event_id != victim
            ),
            retired=receipt.retired - 1,
        )
    if mutant == "partial_head_mask_duplication":
        victim = receipt.batches[0].event_ids[0]
        return replace(
            receipt,
            retired_event_ids=receipt.retired_event_ids + (victim,),
            retired=receipt.retired + 1,
        )
    if mutant == "new_arrival_bypasses_older_overflow":
        return _bypass_shared_to_primary(receipt, 23)
    if mutant == "polarity_tag_misalignment":
        rows = list(receipt.rows)
        index = next(
            index
            for index, row in enumerate(rows)
            if row.row == 0 and row.column_mask == 0b0011
        )
        row = rows[index]
        tags = list(row.column_tags)
        tags[0], tags[1] = tags[1], tags[0]
        changed = replace(
            row,
            polarity_mask=0b0010,
            column_tags=tuple(tags),
        )
        rows[index] = changed
        held_samples = tuple(
            replace(sample, payload=changed.payload())
            if sample.payload == row.payload()
            else sample
            for sample in receipt.held_samples
        )
        return replace(
            receipt,
            rows=tuple(rows),
            held_samples=held_samples,
        )
    if mutant == "valid_payload_changes_while_stalled":
        samples = list(receipt.held_samples)
        index = next(index for index, sample in enumerate(samples) if not sample.ready)
        sample = samples[index]
        payload = list(sample.payload)
        payload[3] = int(payload[3]) ^ 1
        samples[index] = replace(sample, payload=tuple(payload))
        return replace(receipt, held_samples=tuple(samples))
    if mutant == "hidden_reset_loss":
        boundary = receipt.reset_boundary
        if boundary is None:
            raise AssertionError("reset mutation has no boundary receipt")
        return replace(
            receipt,
            reset_boundary=replace(
                boundary,
                canceled_epoch=False,
                canceled_events=0,
                protocol_violation_reported=False,
            ),
        )
    raise ValueError(f"unknown bound mutant: {mutant}")


def _failure_reason(error: BaseException) -> str:
    return f"{type(error).__name__}: {error}"


def run_production_bindings(
    mutants: dict[str, Callable[..., object]],
    mutant_targets: dict[str, str],
    scenario_runner: Callable[[Callable[..., object]], dict[str, str]],
) -> tuple[bool, list[str]]:
    """Run production references, differential checks, and 16 bound kills."""

    if tuple(SCENARIO_TRACES) != SCENARIO_NAMES or tuple(VALIDATORS) != SCENARIO_NAMES:
        return False, ["PRODUCTION_BINDING_FAIL scenario registry/order mismatch"]
    if mutant_targets != BOUND_MUTANT_TARGETS:
        return False, ["PRODUCTION_BINDING_FAIL mutant target registry mismatch"]
    if {
        name: factory.__name__ for name, factory in mutants.items()
    } != BOUND_MUTANT_CLASS_NAMES:
        return False, ["PRODUCTION_BINDING_FAIL mutant class registry mismatch"]

    lines: list[str] = []
    references: dict[str, dict[str, ProductionReceipt]] = {}
    for backend in PRODUCTION_BACKENDS:
        receipts: dict[str, ProductionReceipt] = {}
        for scenario in SCENARIO_NAMES:
            try:
                receipt = run_production_scenario(backend, scenario)
                validate_production_receipt(receipt)
                receipts[scenario] = receipt
            except Exception as error:
                lines.append(
                    f"PRODUCTION_REFERENCE_FAIL backend={backend} "
                    f"scenario={scenario} reason={_failure_reason(error)}"
                )
                return False, lines
        references[backend] = receipts
        lines.append(
            f"PRODUCTION_REFERENCE_PASS backend={backend} "
            "direct_scenarios=6 reset_ledger_derived=1 total=7"
        )

    for scenario in SCENARIO_NAMES:
        left = references[BUFFER_BACKEND][scenario].comparable()
        right = references[HYBRID_BACKEND][scenario].comparable()
        if left != right:
            lines.append(f"PRODUCTION_DIFFERENTIAL_FAIL scenario={scenario}")
            return False, lines
    lines.append(f"PRODUCTION_DIFFERENTIAL_PASS scenarios={len(SCENARIO_NAMES)}")

    survived: list[str] = []
    killed = 0
    for backend in PRODUCTION_BACKENDS:
        for mutant in mutants:
            target = mutant_targets[mutant]
            try:
                # Reinvoke the real backend for each credited kill.  A cached
                # standalone/reference receipt cannot satisfy this binding.
                receipt = run_production_scenario(backend, target)
                mutated = apply_bound_mutant(mutant, receipt)
            except Exception as error:
                lines.append(
                    f"PRODUCTION_BINDING_FAIL backend={backend} name={mutant} "
                    f"target={target} reason={_failure_reason(error)}"
                )
                return False, lines
            if receipt.comparable() != references[backend][target].comparable():
                lines.append(
                    f"PRODUCTION_BINDING_FAIL backend={backend} name={mutant} "
                    f"target={target} reason=production backend is nondeterministic"
                )
                return False, lines
            # Execute the exact existing mutant implementation, not just its
            # registry name, and require its existing named scenario to kill
            # it for this backend pairing.  This prevents an inert replacement
            # class with the same name from receiving production kill credit.
            mutant_failures = scenario_runner(mutants[mutant])
            independent_reason = mutant_failures.get(target, "")
            if not independent_reason.startswith("AssertionError:"):
                lines.append(
                    f"PRODUCTION_BINDING_FAIL backend={backend} name={mutant} "
                    f"target={target} reason=existing mutant was not killed "
                    f"by named scenario failures={mutant_failures!r}"
                )
                return False, lines
            try:
                validate_production_receipt(mutated)
            except AssertionError as error:
                killed += 1
                evidence = (
                    "reset_ledger_derived"
                    if mutant == "hidden_reset_loss"
                    else "normalized_public_behavior"
                )
                lines.append(
                    f"MUTANT_KILLED backend={backend} name={mutant} "
                    f"target={target} independent={independent_reason} "
                    f"boundary={_failure_reason(error)} evidence={evidence}"
                )
            except Exception as error:
                lines.append(
                    f"PRODUCTION_BINDING_FAIL backend={backend} name={mutant} "
                    f"target={target} reason={_failure_reason(error)}"
                )
                return False, lines
            else:
                survived.append(f"{backend}:{mutant}")
                lines.append(
                    f"MUTANT_SURVIVED backend={backend} name={mutant} target={target}"
                )
    if survived:
        lines.append(f"PRODUCTION_MUTATION_FAIL survived={','.join(survived)}")
        return False, lines
    lines.append(
        f"PRODUCTION_MUTATION_PASS backends={len(PRODUCTION_BACKENDS)} "
        f"killed={killed} normalized_public_behavior=14 "
        "reset_ledger_derived=2 survived=0"
    )
    return True, lines


__all__ = (
    "BOUND_MUTANT_TARGETS",
    "BOUND_MUTANT_CLASS_NAMES",
    "BUFFER_BACKEND",
    "HYBRID_BACKEND",
    "PRODUCTION_BACKENDS",
    "SCENARIO_NAMES",
    "ProductionReceipt",
    "apply_bound_mutant",
    "run_production_bindings",
    "run_production_scenario",
    "validate_production_receipt",
)
