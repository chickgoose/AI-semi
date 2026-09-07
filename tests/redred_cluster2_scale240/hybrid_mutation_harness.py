#!/usr/bin/env python3
"""Independent executable mutation oracle for the integrated scale240 leaf."""
from __future__ import annotations

import argparse
from collections import Counter, deque
from dataclasses import dataclass
import importlib
from pathlib import Path
import sys
from typing import Callable, Iterable, Protocol, Sequence

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


@dataclass(frozen=True, slots=True)
class PrimaryEvent:
    source: int
    polarity: int
    tag: int


@dataclass(frozen=True, slots=True)
class InputBatch:
    """Internal format: all source bits share common_tag."""
    source_mask: int
    polarity_mask: int
    common_tag: int

    def events(self, n: int) -> tuple[PrimaryEvent, ...]:
        return tuple(PrimaryEvent(s, (self.polarity_mask >> s) & 1, self.common_tag)
                     for s in range(n) if self.source_mask & (1 << s))


@dataclass(frozen=True, slots=True)
class RowPacket:
    """External format: atomic row with an independent tag per column."""
    tile: int
    row: int
    col_mask: int
    pol_mask: int
    tags_by_column: tuple[int, int, int, int]

    def events(self) -> tuple[PrimaryEvent, ...]:
        return tuple(PrimaryEvent(self.row * 4 + c, (self.pol_mask >> c) & 1,
                                  self.tags_by_column[c])
                     for c in range(4) if self.col_mask & (1 << c))


@dataclass(frozen=True, slots=True)
class StepResult:
    offered_lanes: tuple[RowPacket | None, RowPacket | None]
    retired_lanes: tuple[RowPacket | None, RowPacket | None]
    accepted_primary_mask: int
    accepted_spill_mask: int
    drop_mask: int


@dataclass(frozen=True, slots=True)
class ResetResult:
    canceled_epoch: bool
    canceled_events: int
    protocol_violation_reported: bool


class HybridMachine(Protocol):
    @property
    def outputs(self) -> tuple[RowPacket | None, RowPacket | None]: ...
    @property
    def drain_idle(self) -> bool: ...
    def step(self, arrival: InputBatch | None = None, *,
             lane_ready: tuple[bool, bool] = (False, False)) -> StepResult: ...
    def reset(self) -> ResetResult: ...
    def outstanding_events(self) -> tuple[PrimaryEvent, ...]: ...
    def conservation_errors(self) -> tuple[str, ...]: ...


MachineFactory = Callable[..., HybridMachine]


class HybridOracle:
    """Pre-edge decision model matching the integrated leaf's ownership rules."""
    def __init__(self, *, num_sources: int = 16, primary_depth: int = 2,
                 overflow_depth: int = 2, tile: int = 0) -> None:
        if not 0 < num_sources <= 16 or primary_depth != 2 or overflow_depth <= 0:
            raise ValueError("requires 1..16 sources, primary depth 2, overflow depth >0")
        self.num_sources, self.primary_depth = num_sources, primary_depth
        self.overflow_depth, self.tile = overflow_depth, tile
        self._limit = (1 << num_sources) - 1
        self._primary = [deque() for _ in range(num_sources)]
        self._overflow: deque[InputBatch] = deque()
        self._lanes: list[RowPacket | None] = [None, None]
        self._center_last, self._periph_last = 1, 1
        self._generated: list[PrimaryEvent] = []
        self._accepted: list[PrimaryEvent] = []
        self._dropped: list[PrimaryEvent] = []
        self._retired: list[PrimaryEvent] = []
        self._drop_full_on_load = self._stale_ov_full = False
        self._partial_loss = self._partial_dup = False
        self._bypass_older = self._misalign = False
        self._unlock_stall = self._hide_reset = False

    @property
    def outputs(self) -> tuple[RowPacket | None, RowPacket | None]:
        return self._lanes[0], self._lanes[1]

    @property
    def drain_idle(self) -> bool:
        return not any(self._primary) and not self._overflow and not any(self._lanes)

    def _validate(self, b: InputBatch) -> None:
        if not isinstance(b, InputBatch) or b.source_mask <= 0 or b.source_mask & ~self._limit:
            raise ValueError("invalid source mask")
        if b.polarity_mask < 0 or b.polarity_mask & ~b.source_mask or b.common_tag < 0:
            raise ValueError("invalid polarity mask or tag")

    def _overflow_sources(self) -> int:
        value = 0
        for batch in self._overflow:
            value |= batch.source_mask
        return value

    def _row_packet(self, row: int) -> RowPacket:
        cols = pols = 0
        tags = [0, 0, 0, 0]
        for col in range(4):
            source = row * 4 + col
            if source < self.num_sources and self._primary[source]:
                event = self._primary[source][0]
                cols |= 1 << col
                pols |= event.polarity << col
                tags[col] = event.tag
        return RowPacket(self.tile, row, cols, pols, tuple(tags))

    def _candidates(self, opened: tuple[bool, bool], blocked: int
                    ) -> tuple[RowPacket | None, RowPacket | None]:
        packets = [self._row_packet(r) for r in range(4)]
        req = [bool(p.col_mask) and not (blocked & (1 << r))
               for r, p in enumerate(packets)]
        ci, pi = not (req[1] or req[2]), not (req[0] or req[3])
        steal_p, steal_c = ci and req[0] and req[3], pi and req[1] and req[2]
        cp = (1 if self._center_last else 2) if req[1] and req[2] else (1 if req[1] else 2)
        pp = (0 if self._periph_last else 3) if req[0] and req[3] else (0 if req[0] else 3)
        r0 = 1 if steal_c else (cp if not ci else (0 if steal_p else None))
        r1 = 3 if steal_p else (pp if not pi else (2 if steal_c else None))
        return (packets[r0] if opened[0] and r0 is not None else None,
                packets[r1] if opened[1] and r1 is not None else None)

    @staticmethod
    def _source_mask(packet: RowPacket | None) -> int:
        return 0 if packet is None else packet.col_mask << (packet.row * 4)

    @staticmethod
    def _misaligned_packet(packet: RowPacket) -> RowPacket:
        active = [col for col in range(4) if packet.col_mask & (1 << col)]
        if len(active) < 2:
            return packet
        left, right = active[:2]
        tags = list(packet.tags_by_column)
        if tags[left] == tags[right]:
            return packet
        tags[left], tags[right] = tags[right], tags[left]
        left_pol, right_pol = (packet.pol_mask >> left) & 1, (packet.pol_mask >> right) & 1
        pols = packet.pol_mask & ~(1 << left) & ~(1 << right)
        pols |= left_pol << right
        pols |= right_pol << left
        return RowPacket(packet.tile, packet.row, packet.col_mask, pols, tuple(tags))

    @staticmethod
    def _changed_stalled_packet(packet: RowPacket) -> RowPacket:
        tags = list(packet.tags_by_column)
        column = next(col for col in range(4) if packet.col_mask & (1 << col))
        tags[column] += 1
        return RowPacket(packet.tile, packet.row, packet.col_mask,
                         packet.pol_mask ^ (1 << column), tuple(tags))

    def step(self, arrival: InputBatch | None = None, *,
             lane_ready: tuple[bool, bool] = (False, False)) -> StepResult:
        if arrival is not None:
            self._validate(arrival)
            self._generated.extend(arrival.events(self.num_sources))
        if len(lane_ready) != 2:
            raise ValueError("lane_ready needs two bits")
        offered = self.outputs
        retired: list[RowPacket | None] = [None, None]
        for lane in range(2):
            if offered[lane] is not None and lane_ready[lane]:
                retired[lane] = offered[lane]
                self._retired.extend(offered[lane].events())
        opened = tuple(offered[i] is None or lane_ready[i] for i in range(2))
        blocked = 0
        for lane in range(2):
            if offered[lane] is not None and not lane_ready[lane]:
                blocked |= 1 << offered[lane].row
        candidates = self._candidates(opened, blocked)
        pop_mask = self._source_mask(candidates[0]) | self._source_mask(candidates[1])
        counts = tuple(map(len, self._primary))
        can_push = tuple(counts[s] < 2 or bool(pop_mask & (1 << s))
                         for s in range(self.num_sources))
        older = self._overflow_sources()
        head = self._overflow[0] if self._overflow else None
        was_full = len(self._overflow) == self.overflow_depth
        replay = 0
        if head:
            for s in range(self.num_sources):
                if head.source_mask & (1 << s) and can_push[s]:
                    replay |= 1 << s
        remaining = 0 if head is None else head.source_mask & ~replay
        head_pop = head is not None and remaining == 0

        direct = spill = forced_drop = 0
        if arrival:
            for s in range(self.num_sources):
                bit = 1 << s
                if not arrival.source_mask & bit:
                    continue
                no_older = self._bypass_older or not (older & bit)
                eligible = no_older and not (replay & bit) and can_push[s]
                if (self._drop_full_on_load and counts[s] == 2 and pop_mask & bit
                        and no_older and not (replay & bit)):
                    forced_drop |= bit
                elif eligible:
                    direct |= bit
                else:
                    spill |= bit

        for packet in candidates:
            if packet:
                for event in packet.events():
                    actual = self._primary[event.source].popleft()
                    if actual != event:
                        raise RuntimeError("lane did not load exact primary head")
        if head:
            for event in head.events(self.num_sources):
                if replay & (1 << event.source):
                    self._primary[event.source].append(event)
            if self._partial_dup and replay:
                remaining, head_pop = head.source_mask, False
            if self._partial_loss and replay and remaining:
                remaining, head_pop = 0, True
            if head_pop:
                self._overflow.popleft()
            elif replay:
                self._overflow[0] = InputBatch(
                    remaining, head.polarity_mask & remaining, head.common_tag)
        by_source = ({e.source: e for e in arrival.events(self.num_sources)}
                     if arrival else {})
        for s in range(self.num_sources):
            if direct & (1 << s):
                self._primary[s].append(by_source[s])

        accepted_spill, dropped = 0, forced_drop
        if arrival and spill:
            has_slot = len(self._overflow) < self.overflow_depth
            if self._stale_ov_full and was_full:
                has_slot = False
            if has_slot:
                batch = InputBatch(spill, arrival.polarity_mask & spill, arrival.common_tag)
                self._overflow.append(batch)
                accepted_spill = spill
            else:
                dropped |= spill
        if arrival:
            accepted = direct | accepted_spill
            self._accepted.extend(by_source[s] for s in range(self.num_sources)
                                  if accepted & (1 << s))
            self._dropped.extend(by_source[s] for s in range(self.num_sources)
                                 if dropped & (1 << s))
        for lane in range(2):
            if opened[lane]:
                packet = candidates[lane]
                if self._misalign and packet is not None:
                    packet = self._misaligned_packet(packet)
                self._lanes[lane] = packet
            elif self._unlock_stall and offered[lane] is not None:
                self._lanes[lane] = self._changed_stalled_packet(offered[lane])
        rows = {p.row for p in candidates if p}
        if 2 in rows: self._center_last = 1
        elif 1 in rows: self._center_last = 0
        if 3 in rows: self._periph_last = 1
        elif 0 in rows: self._periph_last = 0
        return StepResult(offered, (retired[0], retired[1]), direct,
                          accepted_spill, dropped)

    def outstanding_events(self) -> tuple[PrimaryEvent, ...]:
        values: list[PrimaryEvent] = []
        for queue in self._primary: values.extend(queue)
        for batch in self._overflow: values.extend(batch.events(self.num_sources))
        for packet in self._lanes:
            if packet: values.extend(packet.events())
        return tuple(values)

    def reset(self) -> ResetResult:
        owned = len(self.outstanding_events())
        for queue in self._primary: queue.clear()
        self._overflow.clear(); self._lanes = [None, None]
        self._center_last, self._periph_last = 1, 1
        result = ResetResult(bool(owned), owned, bool(owned))
        if self._hide_reset: result = ResetResult(False, 0, False)
        self._generated.clear(); self._accepted.clear()
        self._dropped.clear(); self._retired.clear()
        return result

    def conservation_errors(self) -> tuple[str, ...]:
        errors = []
        if Counter(self._generated) != Counter(self._accepted + self._dropped):
            errors.append("offered != accepted + dropped")
        if Counter(self._accepted) != Counter(self._retired + list(self.outstanding_events())):
            errors.append("accepted != retired + primary + overflow + held_lanes")
        return tuple(errors)


class FullPopFalseDropMutant(HybridOracle):
    def __init__(self, **kw: int) -> None: super().__init__(**kw); self._drop_full_on_load = True
class OverflowFullSameCycleSpaceMutant(HybridOracle):
    def __init__(self, **kw: int) -> None: super().__init__(**kw); self._stale_ov_full = True
class PartialHeadMaskLossMutant(HybridOracle):
    def __init__(self, **kw: int) -> None: super().__init__(**kw); self._partial_loss = True
class PartialHeadMaskDuplicationMutant(HybridOracle):
    def __init__(self, **kw: int) -> None: super().__init__(**kw); self._partial_dup = True
class NewArrivalBypassesOlderOverflowMutant(HybridOracle):
    def __init__(self, **kw: int) -> None: super().__init__(**kw); self._bypass_older = True
class PolarityTagMisalignmentMutant(HybridOracle):
    def __init__(self, **kw: int) -> None: super().__init__(**kw); self._misalign = True
class ValidPayloadChangesWhileStalledMutant(HybridOracle):
    def __init__(self, **kw: int) -> None: super().__init__(**kw); self._unlock_stall = True
class HiddenResetLossMutant(HybridOracle):
    def __init__(self, **kw: int) -> None: super().__init__(**kw); self._hide_reset = True


def _batch(tag: int, values: dict[int, int]) -> InputBatch:
    sources = pols = 0
    for source, polarity in values.items():
        sources |= 1 << source; pols |= polarity << source
    return InputBatch(sources, pols, tag)


def _require(value: bool, message: str) -> None:
    if not value: raise AssertionError(message)


def _retired(result: StepResult) -> list[PrimaryEvent]:
    return [event for packet in result.retired_lanes if packet for event in packet.events()]


def _drain(machine: HybridMachine, limit: int = 128) -> list[PrimaryEvent]:
    values: list[PrimaryEvent] = []
    for _ in range(limit):
        if machine.drain_idle: break
        result = machine.step(lane_ready=(True, True))
        _require(result.drop_mask == 0, "drain created a drop")
        values.extend(_retired(result))
    else: raise AssertionError("drain did not converge")
    _require(machine.drain_idle, "drain left owned state")
    return values


def _tags(events: Sequence[PrimaryEvent], source: int) -> list[int]:
    return [e.tag for e in events if e.source == source]


def scenario_full_pop_replacement(factory: MachineFactory) -> None:
    m = factory(num_sources=16, overflow_depth=2)
    # Occupy lane 0 with another center row so source 4 can reach [A,B].
    m.step(_batch(9, {8: 1})); m.step()
    m.step(_batch(10, {4: 0})); m.step(_batch(11, {4: 1}))
    # The open lane loads A while C arrives. Direct credit must leave [B,C].
    edge = m.step(_batch(12, {4: 0}), lane_ready=(True, False))
    seen = _retired(edge) + _drain(m)
    _require(edge.accepted_primary_mask == 1 << 4, "lane load gave no direct credit")
    _require(edge.accepted_spill_mask == edge.drop_mask == 0, "direct event spilled/dropped")
    _require(_tags(seen, 4) == [10, 11, 12], "A,B,C order broken")
    _require(not m.conservation_errors(), "conservation failed")


def scenario_overflow_same_cycle_space(factory: MachineFactory) -> None:
    m = factory(num_sources=16, overflow_depth=1)
    for tag in (20, 21, 22, 23): m.step(_batch(tag, {4: tag & 1}))
    edge = m.step(_batch(24, {4: 0}), lane_ready=(True, False))
    seen = _retired(edge) + _drain(m)
    _require(edge.accepted_spill_mask == 1 << 4 and edge.drop_mask == 0,
             "complete replay did not free overflow space")
    _require(_tags(seen, 4) == [20, 21, 22, 23, 24], "overflow order broken")
    _require(not m.conservation_errors(), "conservation failed")


def scenario_partial_head_mask(factory: MachineFactory) -> None:
    m = factory(num_sources=16, overflow_depth=2)
    setup = [_batch(30, {0: 0, 4: 1}), _batch(31, {0: 1, 4: 0}),
             _batch(32, {0: 0, 4: 1}), _batch(33, {0: 1, 4: 0})]
    for batch in setup: m.step(batch)
    # Only the peripheral lane opens, so source 0 replays and source 4 remains.
    partial = m.step(lane_ready=(False, True))
    seen = _drain(m); expected = [e for b in setup for e in b.events(16)]
    seen = _retired(partial) + seen
    _require(Counter(seen) == Counter(expected), "partial head lost/duplicated")
    _require(_tags(seen, 0) == [30, 31, 32, 33], "source 0 reordered")
    _require(_tags(seen, 4) == [30, 31, 32, 33], "source 4 reordered")
    _require(not m.conservation_errors(), "conservation failed")


def scenario_same_source_overflow_order(factory: MachineFactory) -> None:
    m = factory(num_sources=16, overflow_depth=3)
    for batch in (_batch(40, {0: 0, 4: 0}), _batch(41, {0: 1, 4: 1}),
                  _batch(42, {0: 0, 4: 0}), _batch(43, {0: 1}),
                  _batch(44, {4: 0})):
        m.step(batch)
    # Source 0's blocked head prevents replay. Source 4's older event is in the
    # second overflow entry, so only the per-source pending guard prevents a
    # new direct admission when lane 0 creates primary space.
    edge = m.step(_batch(45, {4: 1}), lane_ready=(True, False))
    seen = _retired(edge) + _drain(m)
    _require(edge.accepted_primary_mask == 0 and edge.accepted_spill_mask == 1 << 4,
             "new arrival bypassed older overflow")
    _require(_tags(seen, 4) == [40, 41, 42, 44, 45], "same-source order broken")
    _require(not m.conservation_errors(), "conservation failed")


def scenario_payload_alignment(factory: MachineFactory) -> None:
    m = factory(num_sources=16, overflow_depth=2, tile=37)
    setup = [_batch(50, {4: 0, 5: 1}), _batch(51, {4: 1, 5: 0}),
             _batch(52, {4: 0, 5: 1}), _batch(53, {4: 1, 5: 0})]
    for batch in setup: m.step(batch)
    seen = _drain(m)
    _require(Counter(e for e in seen if e.tag == 53) == Counter(setup[3].events(16)),
             "overflow tag/polarity misaligned")
    # Hold row 1 with column 2 while differently tagged columns accumulate.
    m.step(_batch(59, {6: 0})); m.step()
    m.step(_batch(60, {4: 1})); m.step(_batch(61, {5: 0}))
    m.step(lane_ready=(True, False))
    packet = next(p for p in m.outputs if p and p.row == 1)
    _require((packet.tile, packet.col_mask, packet.pol_mask) == (37, 3, 1),
             "row fields misaligned")
    _require(packet.tags_by_column == (60, 61, 0, 0), "per-column tags conflated")
    _require(not m.conservation_errors(), "conservation failed")


def scenario_stalled_payload_stability(factory: MachineFactory) -> None:
    m = factory(num_sources=16, overflow_depth=1, tile=9)
    m.step(_batch(70, {4: 1})); m.step()
    before = m.outputs
    _require(before[0] is not None, "lane 0 not loaded")
    edge = m.step(_batch(71, {8: 0}))
    _require(edge.retired_lanes == (None, None), "stalled packet retired")
    _require(edge.offered_lanes == before and m.outputs == before,
             "valid payload changed while stalled")
    _require(not m.conservation_errors(), "conservation failed")


def scenario_reset_loss_receipt(factory: MachineFactory) -> None:
    m = factory(num_sources=16, overflow_depth=1)
    for tag in (80, 81, 82, 83): m.step(_batch(tag, {4: tag & 1}))
    owned = len(m.outstanding_events())
    _require(owned == 4, "reset setup lacks held/primary/overflow ownership")
    reset = m.reset()
    _require(reset == ResetResult(True, owned, True), "dirty reset hid loss")
    _require(m.drain_idle and m.outputs == (None, None), "reset retained ownership")
    _require(m.reset() == ResetResult(False, 0, False), "clean reset illegal")


SCENARIOS: dict[str, Callable[[MachineFactory], None]] = {
    "full_pop_replacement": scenario_full_pop_replacement,
    "overflow_same_cycle_space": scenario_overflow_same_cycle_space,
    "partial_head_mask": scenario_partial_head_mask,
    "same_source_overflow_order": scenario_same_source_overflow_order,
    "payload_alignment": scenario_payload_alignment,
    "stalled_payload_stability": scenario_stalled_payload_stability,
    "reset_loss_receipt": scenario_reset_loss_receipt,
}
MUTANTS = {
    "full_pop_false_drop": FullPopFalseDropMutant,
    "overflow_full_same_cycle_space": OverflowFullSameCycleSpaceMutant,
    "partial_head_mask_loss": PartialHeadMaskLossMutant,
    "partial_head_mask_duplication": PartialHeadMaskDuplicationMutant,
    "new_arrival_bypasses_older_overflow": NewArrivalBypassesOlderOverflowMutant,
    "polarity_tag_misalignment": PolarityTagMisalignmentMutant,
    "valid_payload_changes_while_stalled": ValidPayloadChangesWhileStalledMutant,
    "hidden_reset_loss": HiddenResetLossMutant,
}
MUTANT_TARGETS = {
    "full_pop_false_drop": "full_pop_replacement",
    "overflow_full_same_cycle_space": "overflow_same_cycle_space",
    "partial_head_mask_loss": "partial_head_mask",
    "partial_head_mask_duplication": "partial_head_mask",
    "new_arrival_bypasses_older_overflow": "same_source_overflow_order",
    "polarity_tag_misalignment": "payload_alignment",
    "valid_payload_changes_while_stalled": "stalled_payload_stability",
    "hidden_reset_loss": "reset_loss_receipt",
}


def run_scenarios(factory: MachineFactory) -> dict[str, str]:
    failures = {}
    for name, scenario in SCENARIOS.items():
        try: scenario(factory)
        except Exception as error: failures[name] = f"{type(error).__name__}: {error}"
    return failures


def run_mutation_campaign() -> tuple[bool, list[str]]:
    failures = run_scenarios(HybridOracle)
    if failures: return False, [f"REFERENCE_FAIL {failures!r}"]
    lines, survived = [f"REFERENCE_PASS scenarios={len(SCENARIOS)}"], []
    for name, mutant in MUTANTS.items():
        target, result = MUTANT_TARGETS[name], run_scenarios(mutant)
        if target in result and result[target].startswith("AssertionError:"):
            lines.append(f"MUTANT_KILLED name={name} target={target} reason={result[target]}")
        else:
            survived.append(name); lines.append(f"MUTANT_SURVIVED name={name} target={target}")
    if survived:
        lines.append(f"MUTATION_CAMPAIGN_FAIL survived={','.join(survived)}")
        return False, lines
    # The private transition model remains an intentionally independent
    # mutation generator.  A campaign PASS additionally requires both merged
    # production models to pass all named scenarios and to kill every named
    # fault at their normalized public-ledger boundary.
    from tests.redred_cluster2_scale240.production_mutation_adapter import (
        run_production_bindings,
    )

    production_passed, production_lines = run_production_bindings(
        MUTANTS, MUTANT_TARGETS, run_scenarios
    )
    lines.extend(production_lines)
    if not production_passed:
        lines.append("MUTATION_CAMPAIGN_FAIL production_bindings=FAIL")
        return False, lines
    lines.append(
        f"MUTATION_CAMPAIGN_PASS standalone_killed={len(MUTANTS)} "
        "normalized_public_behavior=14 "
        "reset_ledger_derived=2 survived=0"
    )
    return True, lines


def _load(name: str) -> MachineFactory:
    if name == "reference": return HybridOracle
    if name in MUTANTS: return MUTANTS[name]
    if ":" not in name: raise ValueError("use reference, mutant, or module:factory")
    module, attribute = name.split(":", 1)
    factory = getattr(importlib.import_module(module), attribute)
    if not callable(factory): raise TypeError("factory is not callable")
    return factory


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--candidate"); group.add_argument("--campaign", action="store_true")
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.campaign:
        passed, lines = run_mutation_campaign(); print("\n".join(lines)); return 0 if passed else 1
    try: factory = _load(args.candidate)
    except (ImportError, AttributeError, TypeError, ValueError) as error:
        print(f"CANDIDATE_LOAD_FAIL {type(error).__name__}: {error}"); return 2
    failures = run_scenarios(factory)
    if failures:
        for scenario, reason in failures.items():
            print(f"SCENARIO_FAIL name={scenario} reason={reason}")
        print(f"CANDIDATE_FAIL candidate={args.candidate} failed={len(failures)} total={len(SCENARIOS)}")
        return 1
    print(f"CANDIDATE_PASS candidate={args.candidate} scenarios={len(SCENARIOS)}")
    return 0


if __name__ == "__main__": raise SystemExit(main())
