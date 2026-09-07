#!/usr/bin/env python3
"""Executable transition-model checks for scale240_merge2.

This is an independent executable specification, not an RTL simulation.  The
SystemVerilog testbench is the RTL check when an HDL simulator is available.
"""

from __future__ import annotations

from collections import deque
import random
from typing import Deque, List, Optional, Set, Tuple
import unittest


class Merge2Model:
    def __init__(self, inputs: int) -> None:
        if inputs < 1:
            raise ValueError("inputs must be positive")
        self.inputs = inputs
        self.cursor = 0
        self.fifos: List[Deque[int]] = [deque(maxlen=2), deque(maxlen=2)]

    def step(
        self,
        valid: List[bool],
        payload: List[int],
        ready: Tuple[bool, bool],
        rst_i: bool = False,
    ) -> Tuple[List[bool], Tuple[Optional[int], Optional[int]]]:
        # One call represents one rising edge. Sampling synchronous active-high
        # rst_i flushes all occupancy and returns the post-reset interface.
        if rst_i:
            self.cursor = 0
            for queue in self.fifos:
                queue.clear()
            return [False] * self.inputs, (None, None)

        outputs = tuple(queue[0] if queue else None for queue in self.fifos)
        selected: Set[int] = set()
        input_ready = [False] * self.inputs
        pushes: List[Optional[int]] = [None, None]
        scan_start = self.cursor

        for lane in range(2):
            # Space comes only from registered occupancy, not downstream ready,
            # matching the intentional one-cycle recovery from full.
            if len(self.fifos[lane]) == 2:
                continue
            for offset in range(self.inputs):
                candidate = scan_start + offset
                if candidate >= self.inputs:
                    candidate -= self.inputs
                if valid[candidate] and candidate not in selected:
                    selected.add(candidate)
                    input_ready[candidate] = True
                    pushes[lane] = payload[candidate]
                    scan_start = 0 if candidate == self.inputs - 1 else candidate + 1
                    self.cursor = scan_start
                    break

        for lane in range(2):
            if outputs[lane] is not None and ready[lane]:
                self.fifos[lane].popleft()
            if pushes[lane] is not None:
                self.fifos[lane].append(pushes[lane])

        return input_ready, outputs


class Merge2ReferenceTest(unittest.TestCase):
    def test_synchronous_active_high_reset(self) -> None:
        model = Merge2Model(8)
        accepted, _ = model.step([True] * 8, list(range(8)), (False, False))
        self.assertEqual(
            tuple(i for i, take in enumerate(accepted) if take), (0, 1)
        )

        accepted, outputs = model.step(
            [True] * 8, list(range(8)), (False, False), rst_i=True
        )
        self.assertFalse(any(accepted))
        self.assertEqual(outputs, (None, None))

        accepted, _ = model.step([True] * 8, list(range(8)), (True, True))
        self.assertEqual(
            tuple(i for i, take in enumerate(accepted) if take), (0, 1)
        )

    def test_deterministic_saturated_round_robin(self) -> None:
        model = Merge2Model(8)
        expected = [(0, 1), (2, 3), (4, 5), (6, 7)] * 4
        for winners in expected:
            accepted, _ = model.step([True] * 8, list(range(8)), (True, True))
            self.assertEqual(tuple(i for i, take in enumerate(accepted) if take), winners)

    def test_stall_stability_and_conservation(self) -> None:
        rng = random.Random(0x240180A3)
        model = Merge2Model(8)
        next_id = list(range(1, 9))
        valid = [True] * 8
        accepted_ids: Set[int] = set()
        retired_ids: Set[int] = set()
        previous_outputs: Tuple[Optional[int], Optional[int]] = (None, None)
        previous_ready = (False, False)

        for cycle in range(1000):
            if cycle < 20:
                ready = (False, False)
            elif cycle < 80:
                ready = (False, True)
            else:
                ready = (bool(rng.getrandbits(1)), bool(rng.getrandbits(1)))

            accepted, outputs = model.step(valid, next_id, ready)
            for lane in range(2):
                if previous_outputs[lane] is not None and not previous_ready[lane]:
                    self.assertEqual(outputs[lane], previous_outputs[lane])
                if outputs[lane] is not None and ready[lane]:
                    self.assertIn(outputs[lane], accepted_ids)
                    self.assertNotIn(outputs[lane], retired_ids)
                    retired_ids.add(outputs[lane])

            for source, take in enumerate(accepted):
                if take:
                    self.assertNotIn(next_id[source], accepted_ids)
                    accepted_ids.add(next_id[source])
                    next_id[source] += 8

            previous_outputs = outputs
            previous_ready = ready

        for _ in range(4):
            accepted, outputs = model.step([False] * 8, next_id, (True, True))
            self.assertFalse(any(accepted))
            for packet in outputs:
                if packet is not None:
                    self.assertIn(packet, accepted_ids)
                    self.assertNotIn(packet, retired_ids)
                    retired_ids.add(packet)

        self.assertEqual(accepted_ids, retired_ids)

    def test_non_power_of_two_and_single_input(self) -> None:
        for inputs in (1, 3, 5, 12):
            model = Merge2Model(inputs)
            counts = [0] * inputs
            for _ in range(inputs * 4):
                accepted, _ = model.step(
                    [True] * inputs, list(range(inputs)), (True, True)
                )
                for source, take in enumerate(accepted):
                    counts[source] += int(take)
            self.assertLessEqual(max(counts) - min(counts), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
