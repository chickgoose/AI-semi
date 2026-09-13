"""Static, assumption-explicit state payload accounting for predictor v1.

This module is deliberately not a benchmark runner.  It does not time a
candidate, read result scores, assign weights, or rank candidates.  The
formulas describe live algorithmic payload fields visible in the frozen
Python cores after sharing duplicated pose fields and excluding receipts,
digests, object overhead, and append-only diagnostic histories.

The returned bit counts are storage payloads under caller-declared precision.
They are not synthesized area, power, timing, or accuracy claims.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping


class CostBasisError(ValueError):
    """A static precision assumption is invalid."""


def _positive_integer(value: object, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise CostBasisError("%s must be a positive integer" % name)
    return value


@dataclass(frozen=True)
class PrecisionAssumptions:
    """Widths used only for the static live-state payload formulas.

    ``numeric_bits`` covers each quaternion, angular-rate, acceleration,
    residual, and credit-error component. ``timestamp_bits`` covers both an
    absolute nanosecond timestamp and an interval. The small counters are
    saturating encodings sufficient for the frozen lock/sample thresholds.
    """

    numeric_bits: int = 64
    timestamp_bits: int = 64
    pll_lock_streak_bits: int = 2
    dspb_credit_count_bits: int = 2
    dspb_selector_bits: int = 3

    def __post_init__(self) -> None:
        for name in (
            "numeric_bits",
            "timestamp_bits",
            "pll_lock_streak_bits",
            "dspb_credit_count_bits",
            "dspb_selector_bits",
        ):
            object.__setattr__(self, name, _positive_integer(getattr(self, name), name))


@dataclass(frozen=True)
class StatePayloadEstimate:
    """One symbolic live-state payload result, never a PPA estimate."""

    candidate: str
    bits: int
    formula: str
    included: str
    excluded: str


@dataclass(frozen=True)
class WorkInventory:
    """Source-level work split by update and query; never a timing claim."""

    candidate: str
    pose_update: str
    event_query: str
    path_dependence: str


def accepted_pose_payload_bits(precision: PrecisionAssumptions) -> int:
    """Quaternion plus measurement timestamp for one accepted pose."""

    if not isinstance(precision, PrecisionAssumptions):
        raise CostBasisError("precision must be PrecisionAssumptions")
    return 4 * precision.numeric_bits + precision.timestamp_bits


def estimate_live_state_payloads(
    precision: PrecisionAssumptions = PrecisionAssumptions(),
) -> Mapping[str, StatePayloadEstimate]:
    """Return separate live-state payload estimates for the three cores.

    Sharing assumptions are explicit in each result.  In particular, the
    latest pose is shared with an oscillator/expert anchor, E0's previous pose
    is shared with pose history, zero expert accelerations are hardwired, and
    timestamp differences are derived rather than stored twice.
    """

    if not isinstance(precision, PrecisionAssumptions):
        raise CostBasisError("precision must be PrecisionAssumptions")
    q = precision.numeric_bits
    t = precision.timestamp_bits

    # Three occurrence records, each with quaternion, timestamp, and the two
    # frozen validity flags.  Two bits encode the 0/1/2/3 fill level.
    rg3_bits = 3 * (4 * q + t + 2) + 2

    # Two accepted poses provide exact CAV fallback.  The newest pose is also
    # the PLL anchor.  Add omega, integral correction, previous residual,
    # previous interval, lock streak, and three presence/lock flags.
    pll_bits = (
        2 * (4 * q + t)
        + 9 * q
        + t
        + precision.pll_lock_streak_bits
        + 3
    )

    # Three accepted poses supply E0/E2/E3.  Shared epoch payload adds four
    # 3-vectors of rate, only E2's nonzero 3-vector acceleration, four EWMA
    # credit errors, four saturating credit counts, four expert-valid bits,
    # and the five-way (none + four experts) selector.
    dspb_bits = (
        3 * (4 * q + t)
        + 12 * q
        + 3 * q
        + 4 * q
        + 4 * precision.dspb_credit_count_bits
        + 4
        + precision.dspb_selector_bits
    )

    common_excluded = (
        "Python object/container overhead; IDs and cycle/version fields used only for "
        "causal/provenance checks; hashes, text reasons, receipts, source-dependency "
        "lists, input/output retention; combinational temporaries"
    )
    return {
        "RG3": StatePayloadEstimate(
            "RG3",
            rg3_bits,
            "3*(4Q+T+2)+2",
            "three post-reset pose occurrences, two validity bits each, fill count",
            common_excluded,
        ),
        "DSPB": StatePayloadEstimate(
            "DSPB",
            dspb_bits,
            "3*(4Q+T)+12Q+3Q+4Q+4Cc+4+Sel",
            (
                "three accepted poses; four expert rates; E2 acceleration; four "
                "credit EWMAs/counts; expert-valid bits; selected expert"
            ),
            common_excluded,
        ),
        "SO3-PLL": StatePayloadEstimate(
            "SO3-PLL",
            pll_bits,
            "2*(4Q+T)+9Q+T+Ls+3",
            (
                "two accepted fallback poses; PLL rate, integral and prior residual; "
                "prior interval; lock/presence control"
            ),
            common_excluded,
        ),
    }


def source_level_work_inventories() -> Mapping[str, WorkInventory]:
    """Return decision-facing kernel inventories from the frozen model paths."""

    return {
        "RG3": WorkInventory(
            "RG3",
            "shift/store one pose occurrence; no learned update arithmetic",
            (
                "run common CAV gate, then on RG3 success: 2 SO(3) logs, "
                "3 vector transports, 1 SO(3) exp/composition plus guards"
            ),
            "RG3 work occurs only after CAV eligibility; gates can exit early",
        ),
        "DSPB": WorkInventory(
            "DSPB",
            (
                "all-four-valid path can reach 2 CAV forecasts, 6 non-E0 "
                "SO(3) exp forecasts, 12 logs, 7 vector transports, credit/winner logic"
            ),
            (
                "selected E1/E2/E3: polynomial rotation vector plus 1 SO(3) "
                "exp/composition; otherwise common fallback"
            ),
            "invalid experts and guards reduce pose-update invocations",
        ),
        "SO3-PLL": WorkInventory(
            "SO3-PLL",
            (
                "after initialization: 1 forecast exp/composition, 1 residual "
                "log, 3 vector transports, bounded PI/lock guards"
            ),
            "when locked: horizon guard plus 1 SO(3) exp/composition; otherwise fallback",
            "fault, unlock, and horizon paths use less candidate work and common fallback",
        ),
    }


__all__ = (
    "CostBasisError",
    "PrecisionAssumptions",
    "StatePayloadEstimate",
    "WorkInventory",
    "accepted_pose_payload_bits",
    "estimate_live_state_payloads",
    "source_level_work_inventories",
)
