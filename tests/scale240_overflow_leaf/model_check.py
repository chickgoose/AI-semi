#!/usr/bin/env python3
"""Deterministic shared-overflow ring/count checks for the hybrid leaf.

This model does not execute the SystemVerilog and therefore cannot qualify RTL.
It checks the hardened corner-case contract even on a host without a simulator.
"""

from __future__ import annotations

from dataclasses import dataclass


MASK16 = (1 << 16) - 1


def lowest_onehot(value: int) -> int:
    return value & -value


def rotate16(value: int, amount: int) -> int:
    amount %= 16
    return ((value << amount) | (value >> (16 - amount))) & MASK16


@dataclass(frozen=True)
class Batch:
    mask: int
    polarity: int
    tag: int

    def __post_init__(self) -> None:
        assert 0 < self.mask <= MASK16
        assert self.polarity & ~self.mask == 0


class RingOracle:
    def __init__(self, depth: int) -> None:
        assert 1 <= depth <= 65535
        self.depth = depth
        self.memory: list[Batch | None] = [None] * depth
        self.read_pointer = 0
        self.write_pointer = 0
        self.count = 0
        self.reference: list[Batch] = []
        self.source_counts = [0] * 16
        self.read_wraps = 0
        self.write_wraps = 0
        self.transitions = 0

    def _advance_read(self) -> None:
        if self.read_pointer == self.depth - 1:
            self.read_pointer = 0
            self.read_wraps += 1
        else:
            self.read_pointer += 1

    def _advance_write(self) -> None:
        if self.write_pointer == self.depth - 1:
            self.write_pointer = 0
            self.write_wraps += 1
        else:
            self.write_pointer += 1

    def logical_memory(self) -> list[Batch]:
        batches = []
        pointer = self.read_pointer
        for _ in range(self.count):
            batch = self.memory[pointer]
            assert batch is not None
            batches.append(batch)
            pointer = (pointer + 1) % self.depth
        return batches

    def check_invariants(self) -> None:
        assert 0 <= self.count <= self.depth
        assert self.count == len(self.reference)
        assert self.logical_memory() == self.reference
        recomputed = [0] * 16
        for batch in self.reference:
            for source in range(16):
                recomputed[source] += bool(batch.mask & (1 << source))
        assert recomputed == self.source_counts
        assert all(0 <= count <= self.depth for count in self.source_counts)
        projection = sum(
            (1 << source) for source, count in enumerate(self.source_counts) if count
        )
        reference_projection = 0
        for batch in self.reference:
            reference_projection |= batch.mask
        assert projection == reference_projection
        if self.count == self.depth:
            assert self.write_pointer == self.read_pointer

    def step(
        self,
        *,
        replay_mask: int,
        spill_mask: int,
        spill_polarity: int,
        spill_tag: int,
    ) -> tuple[int, int, bool]:
        """Apply leaf overflow replay and one-cycle spill admission."""

        assert 0 <= replay_mask <= MASK16
        assert 0 <= spill_mask <= MASK16
        head = self.reference[0] if self.reference else None
        if head is None:
            assert replay_mask == 0
            remaining = 0
            head_pop = False
        else:
            assert replay_mask & ~head.mask == 0
            remaining = head.mask & ~replay_mask
            head_pop = bool(replay_mask) and remaining == 0

        can_push = self.count < self.depth or head_pop
        accepted = spill_mask if spill_mask and can_push else 0
        overrun = spill_mask if spill_mask and not can_push else 0
        new_batch = (
            Batch(accepted, spill_polarity & accepted, spill_tag) if accepted else None
        )

        for source in range(16):
            if replay_mask & (1 << source):
                self.source_counts[source] -= 1
            if accepted & (1 << source):
                self.source_counts[source] += 1

        if head_pop:
            self.reference.pop(0)
        elif replay_mask:
            assert head is not None
            self.reference[0] = Batch(
                remaining, head.polarity & remaining, head.tag
            )
        if new_batch is not None:
            self.reference.append(new_batch)

        # Match the RTL write ordering. A full pop+push writes the old shared
        # head/tail slot and then advances both pointers.
        if replay_mask and not head_pop:
            assert head is not None
            self.memory[self.read_pointer] = Batch(
                remaining, head.polarity & remaining, head.tag
            )
        if new_batch is not None:
            self.memory[self.write_pointer] = new_batch
        if head_pop:
            self._advance_read()
        if new_batch is not None:
            self._advance_write()

        if new_batch is not None and not head_pop:
            self.count += 1
        elif head_pop and new_batch is None:
            self.count -= 1

        self.transitions += 1
        self.check_invariants()
        return accepted, overrun, head_pop


def check_depth(depth: int) -> tuple[int, int, int, int]:
    ring = RingOracle(depth)
    next_tag = 1
    last_source_tag = [0] * 16
    order_checks = 0
    class_checks = 0

    # Fill every physical slot with a nontrivial mask and distinct payload.
    for slot in range(depth):
        mask = rotate16(0x0F0F, slot)
        accepted, overrun, popped = ring.step(
            replay_mask=0,
            spill_mask=mask,
            spill_polarity=rotate16(0x0505, slot),
            spill_tag=next_tag,
        )
        assert accepted == mask and overrun == 0 and not popped
        next_tag += 1
    assert ring.count == depth

    # Keep the FIFO full while repeatedly replacing the complete head. Every
    # iteration checks old-only, new-only, and both-source count deltas.
    for iteration in range((4 * depth) + 7):
        head = ring.reference[0]
        old_only = lowest_onehot(head.mask)
        both = lowest_onehot(head.mask & ~old_only)
        assert old_only and both
        new_only = lowest_onehot((~head.mask) & MASK16)
        assert new_only
        new_mask = both | new_only
        before = list(ring.source_counts)

        for source in range(16):
            if head.mask & (1 << source):
                assert head.tag > last_source_tag[source]
                last_source_tag[source] = head.tag
                order_checks += 1

        accepted, overrun, popped = ring.step(
            replay_mask=head.mask,
            spill_mask=new_mask,
            spill_polarity=new_only,
            spill_tag=next_tag,
        )
        assert accepted == new_mask and overrun == 0 and popped
        assert ring.count == depth
        assert ring.source_counts[old_only.bit_length() - 1] == (
            before[old_only.bit_length() - 1] - 1
        )
        assert ring.source_counts[new_only.bit_length() - 1] == (
            before[new_only.bit_length() - 1] + 1
        )
        assert ring.source_counts[both.bit_length() - 1] == before[
            both.bit_length() - 1
        ]
        class_checks += 3
        next_tag += 1

    # A partial head drain at full occupancy does not free a slot. The new
    # spill must overrun, while the undrained head and all later batches remain.
    head = ring.reference[0]
    partial = lowest_onehot(head.mask)
    assert partial != head.mask
    blocked_spill = lowest_onehot(head.mask & ~partial)
    old_reference = list(ring.reference)
    accepted, overrun, popped = ring.step(
        replay_mask=partial,
        spill_mask=blocked_spill,
        spill_polarity=blocked_spill,
        spill_tag=next_tag,
    )
    assert accepted == 0 and overrun == blocked_spill and not popped
    expected_head = Batch(head.mask & ~partial, head.polarity & ~partial, head.tag)
    assert ring.count == depth
    assert ring.reference == [expected_head, *old_reference[1:]]

    # Drain completely and check source-local FIFO tag order.
    while ring.reference:
        head = ring.reference[0]
        for source in range(16):
            if head.mask & (1 << source):
                assert head.tag > last_source_tag[source]
                last_source_tag[source] = head.tag
                order_checks += 1
        accepted, overrun, popped = ring.step(
            replay_mask=head.mask,
            spill_mask=0,
            spill_polarity=0,
            spill_tag=0,
        )
        assert accepted == 0 and overrun == 0 and popped

    assert ring.read_wraps >= 2
    assert ring.write_wraps >= 2
    return ring.transitions, class_checks, order_checks, ring.read_wraps + ring.write_wraps


def main() -> None:
    transitions = 0
    class_checks = 0
    order_checks = 0
    wraps = 0
    for depth in (1, 2, 3, 5):
        result = check_depth(depth)
        transitions += result[0]
        class_checks += result[1]
        order_checks += result[2]
        wraps += result[3]
    print(
        "SCALE240_LEAF_OVERFLOW_MODEL_PASS "
        f"depths=1,2,3,5 transitions={transitions} "
        f"source_class_checks={class_checks} source_order_checks={order_checks} "
        f"pointer_wraps={wraps}"
    )


if __name__ == "__main__":
    main()
