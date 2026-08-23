"""Bounded-memory regression tests for the RG3 output sealer."""

from __future__ import annotations

import gc
from collections.abc import Mapping
import unittest
from unittest.mock import patch
import weakref

from benchmarks.redred_mc_wtb_predictor_stage3 import rg3_output
from benchmarks.redred_mc_wtb_stage4_contract import (
    canonical_json_bytes,
    canonical_sha256,
)
from benchmarks.redred_mc_wtb_stage4_contract import contract


ADAPTER_SHA256 = "a" * 64
NEUTRAL_SHA256 = "b" * 64


def _event(window_index: int, event_index: int) -> dict[str, object]:
    # A few KiB is enough for the copy guard to distinguish an event from an
    # accumulated window without depending on host memory or a 509 MB input.
    return {
        "event_id": "w%d-e%d" % (window_index, event_index),
        "ordinal": event_index,
        "payload": ("%d:%d:" % (window_index, event_index)) + "x" * 4096,
    }


def _windows() -> list[dict[str, object]]:
    return [
        {
            "window_id": "w%d" % window_index,
            "events": [
                _event(window_index, event_index) for event_index in range(4)
            ],
        }
        for window_index in range(3)
    ]


def _control_seal(
    windows: list[dict[str, object]],
) -> Mapping[str, object]:
    sealed_windows = []
    for supplied in windows:
        events = []
        for event in supplied["events"]:
            body = dict(event)
            events.append(dict(body, decision_sha256=canonical_sha256(body)))
        sealed_windows.append({
            "window_id": supplied["window_id"],
            "events": events,
            "events_sha256": canonical_sha256(events),
        })
    body = {
        "schema": rg3_output.CANDIDATE_OUTPUT_SCHEMA,
        "candidate_id": rg3_output.RG3_OUTPUT_CANDIDATE_ID,
        "adapter_aggregate_sha256": ADAPTER_SHA256,
        "neutral_input_sha256": NEUTRAL_SHA256,
        "candidate_executable_sha256": rg3_output.RG3_EXECUTABLE_SHA256,
        "candidate_config_sha256": rg3_output.RG3_CONFIG_SHA256,
        "windows": sealed_windows,
    }
    return dict(body, aggregate_sha256=canonical_sha256(body))


class _OneShotEvents:
    def __init__(self, rows: list[dict[str, object]], journal: list[str]):
        self._rows = rows
        self._journal = journal
        self._started = False

    def __iter__(self):
        if self._started:
            raise AssertionError("RG3 sealer iterated an event window more than once")
        self._started = True
        for row in self._rows:
            self._journal.append(str(row["event_id"]))
            yield row


class _WeakPayload(bytearray):
    """A buffer-compatible canonical payload that supports weak references."""


class StreamingSealMemoryTest(unittest.TestCase):
    def test_collection_hashes_do_not_build_full_canonical_payload_copies(self):
        windows = _windows()
        expected = _control_seal(windows)
        real_canonical_json_bytes = contract.canonical_json_bytes
        blocked_shapes = []

        def bounded_canonical_json_bytes(value):
            is_accumulated = isinstance(value, (list, tuple)) or (
                isinstance(value, Mapping)
                and ("events" in value or "windows" in value)
            )
            if is_accumulated:
                blocked_shapes.append(type(value).__name__)
                raise MemoryError("synthetic full-payload copy limit")
            return real_canonical_json_bytes(value)

        with patch.object(
            contract, "canonical_json_bytes", bounded_canonical_json_bytes
        ):
            actual = rg3_output._seal(windows, ADAPTER_SHA256, NEUTRAL_SHA256)

        self.assertEqual(blocked_shapes, [])
        self.assertEqual(canonical_json_bytes(actual), canonical_json_bytes(expected))
        self.assertEqual(actual["aggregate_sha256"], expected["aggregate_sha256"])
        self.assertEqual(
            [window["events_sha256"] for window in actual["windows"]],
            [window["events_sha256"] for window in expected["windows"]],
        )
        self.assertEqual(
            [
                event["decision_sha256"]
                for window in actual["windows"]
                for event in window["events"]
            ],
            [
                event["decision_sha256"]
                for window in expected["windows"]
                for event in window["events"]
            ],
        )

    def test_events_are_consumed_once_and_appended_in_original_order(self):
        source = _windows()
        expected = _control_seal(source)
        journal = []
        supplied = [
            {
                "window_id": window["window_id"],
                "events": _OneShotEvents(window["events"], journal),
            }
            for window in source
        ]

        actual = rg3_output._seal(supplied, ADAPTER_SHA256, NEUTRAL_SHA256)

        expected_order = [
            event["event_id"]
            for window in source
            for event in window["events"]
        ]
        actual_order = [
            event["event_id"]
            for window in actual["windows"]
            for event in window["events"]
        ]
        self.assertEqual(journal, expected_order)
        self.assertEqual(actual_order, expected_order)
        self.assertEqual(canonical_json_bytes(actual), canonical_json_bytes(expected))
        self.assertNotIn("decision_sha256", source[0]["events"][0])

    def test_temporary_canonical_payload_is_collectible_before_next_hash(self):
        windows = _windows()
        expected = _control_seal(windows)
        real_canonical_json_bytes = contract.canonical_json_bytes
        payload_refs = []

        def watched_canonical_json_bytes(value):
            if payload_refs:
                gc.collect()
                self.assertIsNone(
                    payload_refs[-1](),
                    "previous canonical payload survived into the next hash",
                )
            payload = _WeakPayload(real_canonical_json_bytes(value))
            payload_refs.append(weakref.ref(payload))
            return payload

        with patch.object(
            contract, "canonical_json_bytes", watched_canonical_json_bytes
        ):
            actual = rg3_output._seal(windows, ADAPTER_SHA256, NEUTRAL_SHA256)

        gc.collect()
        self.assertTrue(payload_refs)
        self.assertTrue(all(reference() is None for reference in payload_refs))
        self.assertEqual(canonical_json_bytes(actual), canonical_json_bytes(expected))


if __name__ == "__main__":
    unittest.main()
