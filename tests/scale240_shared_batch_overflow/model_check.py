#!/usr/bin/env python3
"""Deterministic contract checks for the shared batch-overflow state model.

This does not execute or qualify the SystemVerilog. It checks the transition
rules used by the independent RTL testbench so useful contract evidence remains
available on hosts without an HDL simulator.
"""

from __future__ import annotations

from dataclasses import dataclass
import random


SOURCE_MASK = (1 << 16) - 1


@dataclass(frozen=True)
class Batch:
    mask: int
    polarity: int
    tag: int

    def __post_init__(self) -> None:
        assert 0 < self.mask <= SOURCE_MASK
        assert self.polarity & ~self.mask == 0


@dataclass(frozen=True)
class Result:
    queue: tuple[Batch, ...]
    ready: bool
    stored: bool
    drained: int
    protocol_error: bool


def transition(
    queue: tuple[Batch, ...],
    depth: int,
    *,
    enqueue_valid: bool,
    enqueue_mask: int,
    enqueue_polarity: int,
    enqueue_tag: int,
    head_ready: bool,
    drain_mask: int,
    prior_error: bool = False,
) -> Result:
    """Apply one clock edge using the README's exact transition contract."""

    assert 1 <= depth
    assert len(queue) <= depth
    assert 0 <= enqueue_mask <= SOURCE_MASK
    assert 0 <= enqueue_polarity <= SOURCE_MASK
    assert 0 <= drain_mask <= SOURCE_MASK

    head = queue[0] if queue else None
    drained = (drain_mask & head.mask) if (head is not None and head_ready) else 0
    pop = head is not None and drained != 0 and drained == head.mask
    ready = len(queue) < depth or pop
    stored = enqueue_valid and ready and enqueue_mask != 0
    protocol_error = prior_error or (
        head is not None
        and head_ready
        and (drained == 0 or (drain_mask & ~head.mask) != 0)
    )

    updated = list(queue)
    if pop:
        updated.pop(0)
    elif drained:
        assert head is not None
        remaining = head.mask & ~drained
        updated[0] = Batch(remaining, head.polarity & remaining, head.tag)

    if stored:
        updated.append(
            Batch(enqueue_mask, enqueue_polarity & enqueue_mask, enqueue_tag)
        )

    assert len(updated) <= depth
    return Result(tuple(updated), ready, stored, drained, protocol_error)


def check_all_masks() -> int:
    checks = 0
    for mask in range(SOURCE_MASK + 1):
        polarity = mask ^ 0xA5A5
        result = transition(
            (),
            1,
            enqueue_valid=True,
            enqueue_mask=mask,
            enqueue_polarity=polarity,
            enqueue_tag=mask + 1,
            head_ready=False,
            drain_mask=0,
        )
        assert result.ready
        assert result.stored == (mask != 0)
        assert len(result.queue) == (mask != 0)
        if mask:
            assert result.queue[0] == Batch(mask, polarity & mask, mask + 1)
        checks += 1
    return checks


def check_every_head_bit() -> int:
    checks = 0
    for head_mask in range(1, SOURCE_MASK + 1):
        head = Batch(head_mask, 0x5A5A & head_mask, head_mask)

        full = transition(
            (head,),
            1,
            enqueue_valid=True,
            enqueue_mask=0x8001,
            enqueue_polarity=0xFFFF,
            enqueue_tag=100_000,
            head_ready=True,
            drain_mask=head_mask,
        )
        assert full.ready and full.stored and full.drained == head_mask
        assert full.queue == (Batch(0x8001, 0x8001, 100_000),)
        checks += 1

        bits = head_mask
        while bits:
            bit = bits & -bits
            partial = transition(
                (head,),
                2,
                enqueue_valid=False,
                enqueue_mask=0,
                enqueue_polarity=0,
                enqueue_tag=0,
                head_ready=True,
                drain_mask=bit,
            )
            assert partial.drained == bit
            if bit == head_mask:
                assert not partial.queue
            else:
                assert partial.queue[0].mask == head_mask & ~bit
                assert partial.queue[0].tag == head.tag
            checks += 1
            bits &= bits - 1

        absent = (~head_mask) & SOURCE_MASK
        if absent:
            bad_bit = absent & -absent
            malformed = transition(
                (head,),
                1,
                enqueue_valid=False,
                enqueue_mask=0,
                enqueue_polarity=0,
                enqueue_tag=0,
                head_ready=True,
                drain_mask=bad_bit,
            )
            assert malformed.protocol_error
            assert malformed.drained == 0
            assert malformed.queue == (head,)
            checks += 1
    return checks


def check_fifo_order() -> int:
    rng = random.Random(0x2400A7B7)
    depth = 5
    queue: tuple[Batch, ...] = ()
    pending: tuple[int, int, int] | None = None
    next_tag = 1
    last_tag = [0] * 16
    checks = 0

    for _ in range(50_000):
        if pending is None and rng.randrange(4) != 0:
            pending = (rng.randrange(1, 1 << 16), rng.randrange(1 << 16), next_tag)
            next_tag += 1
        enqueue_valid = pending is not None
        enqueue_mask, enqueue_polarity, enqueue_tag = pending or (0, 0, 0)

        head_ready = bool(queue) and rng.randrange(4) != 0
        if head_ready:
            head_mask = queue[0].mask
            drain_mask = rng.randrange(1 << 16) & head_mask
            if drain_mask == 0:
                drain_mask = head_mask & -head_mask
        else:
            drain_mask = 0

        old_head_tag = queue[0].tag if queue else 0
        result = transition(
            queue,
            depth,
            enqueue_valid=enqueue_valid,
            enqueue_mask=enqueue_mask,
            enqueue_polarity=enqueue_polarity,
            enqueue_tag=enqueue_tag,
            head_ready=head_ready,
            drain_mask=drain_mask,
        )
        for source in range(16):
            if result.drained & (1 << source):
                assert old_head_tag > last_tag[source]
                last_tag[source] = old_head_tag
                checks += 1
        if enqueue_valid and result.ready:
            pending = None
        queue = result.queue

    while queue:
        head = queue[0]
        result = transition(
            queue,
            depth,
            enqueue_valid=False,
            enqueue_mask=0,
            enqueue_polarity=0,
            enqueue_tag=0,
            head_ready=True,
            drain_mask=head.mask,
        )
        for source in range(16):
            if result.drained & (1 << source):
                assert head.tag > last_tag[source]
                last_tag[source] = head.tag
                checks += 1
        queue = result.queue
    return checks


def main() -> None:
    mask_checks = check_all_masks()
    head_checks = check_every_head_bit()
    order_checks = check_fifo_order()
    print(
        "SCALE240_BATCH_MODEL_PASS "
        f"mask_checks={mask_checks} head_transition_checks={head_checks} "
        f"source_order_checks={order_checks}"
    )


if __name__ == "__main__":
    main()
