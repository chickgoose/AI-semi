#!/usr/bin/env python3
"""Bind and exhaustively cross-check the Python snapshot oracle to pinned Fovea RTL."""

from __future__ import annotations

import hashlib
from pathlib import Path
import subprocess

from atomic_oracle import (CANONICAL_ARBITER2_SOURCE_SHA256,
                           CANONICAL_ARBITER4_SOURCE_SHA256,
                           CANONICAL_FOVEA_SOURCE_SHA256, PolicyState,
                           scalar_step)


HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
PINNED_COMMIT = "41c425bec79aca6c84f5856ca7dee2a4865a6447"
SOURCES = {
    "tests/a5_fovea_a7_structural/fixtures/aer_tx16_trad_rowcol_fovea.v":
        CANONICAL_FOVEA_SOURCE_SHA256,
    "tests/a5_fovea_a7_structural/fixtures/arbiter4_tree.v":
        CANONICAL_ARBITER4_SOURCE_SHA256,
    "tests/a5_fovea_a7_structural/fixtures/arbiter2.v":
        CANONICAL_ARBITER2_SOURCE_SHA256,
}


class OracleBindingError(RuntimeError):
    pass


def pinned_source(path: str) -> bytes:
    result = subprocess.run(
        ["git", "show", f"{PINNED_COMMIT}:{path}"], cwd=PROJECT,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
    if result.returncode:
        raise OracleBindingError(f"missing pinned source {path}")
    expected = SOURCES[path]
    observed = hashlib.sha256(result.stdout).hexdigest()
    if observed != expected:
        raise OracleBindingError(f"pinned source SHA mismatch {path}: {observed}")
    return result.stdout


def rtl_arb2(request: int, last: int) -> tuple[int, int]:
    grant1 = ((request >> 1) & 1) & (int(last == 0) | int(not (request & 1)))
    grant0 = (request & 1) & (1 - grant1)
    grant = grant0 | (grant1 << 1)
    return grant, (grant1 if request else last)


def rtl_arb4(request: int, state: int) -> tuple[int, int]:
    low, low_next = rtl_arb2(request & 3, state & 1)
    high, high_next = rtl_arb2((request >> 2) & 3, (state >> 1) & 1)
    groups = int(bool(request & 3)) | (int(bool(request & 12)) << 1)
    group, top_next = rtl_arb2(groups, (state >> 2) & 1)
    grant = low if group == 1 else high << 2 if group == 2 else 0
    return grant, low_next | (high_next << 1) | (top_next << 2)


def bit_index(one_hot: int) -> int:
    return (one_hot & -one_hot).bit_length() - 1


def rtl_snapshot_step(pending: int, state: PolicyState) -> tuple[int | None, PolicyState]:
    rows = sum(int(bool(pending & (15 << (4 * row)))) << row for row in range(4))
    center_available = bool(rows & 0b0110)
    peripheral_available = bool(rows & 0b1001)
    prefer_center = state.round != 5
    use_center = (prefer_center and center_available) or (
        not prefer_center and not peripheral_available and center_available)
    use_peripheral = (not prefer_center and peripheral_available) or (
        prefer_center and not center_available and peripheral_available)
    center_grant, center_next = rtl_arb4(rows & 0b0110 if use_center else 0, state.center)
    peripheral_grant, peripheral_next = rtl_arb4(
        rows & 0b1001 if use_peripheral else 0, state.peripheral)
    row_grant = center_grant if use_center else peripheral_grant if use_peripheral else 0
    if not row_grant:
        return None, PolicyState(state.round, center_next, peripheral_next, state.column)
    row = bit_index(row_grant)
    column_grant, column_next = rtl_arb4((pending >> (4 * row)) & 15, state.column)
    source = row * 4 + bit_index(column_grant)
    return source, PolicyState(
        0 if state.round == 5 else state.round + 1,
        center_next, peripheral_next, column_next)


def verify() -> int:
    texts = {path: pinned_source(path).decode() for path in SOURCES}
    fovea = texts[next(path for path in SOURCES if path.endswith("fovea.v"))]
    arbiter2 = texts[next(path for path in SOURCES if path.endswith("arbiter2.v"))]
    for fragment in ("wire prefer_center = (round != WEIGHT[RW-1:0]);",
                     "round <= {RW{1'b0}};", "round + 1'b1"):
        if fragment not in fovea:
            raise OracleBindingError(f"pinned Fovea transition fragment missing: {fragment}")
    for fragment in ("last_gnt <= 1'b1;",
                     "gnt[1] = req[1] & (prefer1 | ~req[0])"):
        if fragment not in arbiter2:
            raise OracleBindingError(f"pinned arbiter transition fragment missing: {fragment}")

    cases = 0
    for round_state in range(6):
        for center in range(8):
            for peripheral in range(8):
                for column in range(8):
                    state = PolicyState(round_state, center, peripheral, column)
                    for row_mask in range(1, 16):
                        base = sum(1 << (4 * row) for row in range(4)
                                   if row_mask & (1 << row))
                        chosen, _ = rtl_snapshot_step(base, state)
                        if chosen is None:
                            raise OracleBindingError("nonempty row mask produced no winner")
                        chosen_row = chosen >> 2
                        for columns in range(1, 16):
                            pending = (base & ~(15 << (4 * chosen_row))) | (
                                columns << (4 * chosen_row))
                            expected = rtl_snapshot_step(pending, state)
                            observed = scalar_step(pending, state)
                            if observed != expected:
                                raise OracleBindingError(
                                    f"oracle mismatch state={state} pending={pending:#06x} "
                                    f"expected={expected} observed={observed}")
                            cases += 1
    first, after = scalar_step(0xFFFF, PolicyState())
    second, _ = scalar_step(0xFFFF & ~(1 << first), after)
    if [first, second] != [4, 11]:
        raise OracleBindingError(f"round0 pinned Fovea prefix is not [4,11]: {[first, second]}")
    return cases


def main() -> int:
    try:
        cases = verify()
    except OracleBindingError as exc:
        print(f"A5_ACTUAL_FOVEA_ORACLE_FAIL {exc}")
        return 2
    print("A5_ACTUAL_FOVEA_ORACLE_PASS "
          f"source_sha256={CANONICAL_FOVEA_SOURCE_SHA256} cases={cases} first_bundle=4,11")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
