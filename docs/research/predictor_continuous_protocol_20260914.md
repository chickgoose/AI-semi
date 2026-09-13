# DSPB continuous confirmation — before continuous results

This follows screen-v1 (source checkpoint 874b503). DSPB alone passed its
predeclared development screen; RG3 and SO3-PLL are not runner-up finalists.
The screen's formulas, scores and ranking are immutable. This stage may reject
DSPB; it cannot promote a failed screen candidate or tune any formula.

## Scope and interpretation

- Replay unmodified shapes_rotation once from recording start, every event and
  every supplied pose, retaining controller state across all recording seconds.
- Existing source counts: 23,126,288 events and 11,883 poses. Supplied GT is not
  estimated from events. Original af2294a DSPB numerical policy is unchanged;
  history compaction preserves current numerical state, not historical receipt
  ancestry. Differential tests must cover that distinction.
- Predictions/pose transitions are serialized before target access. Compact
  lossless binary records are permitted; no event downsampling to save time.
  Use persistent disk for large artifacts, not memory-backed /tmp.
- GT targets are same-source future-bracket SLERP, not independent sensing.
  Events before the first GT sample have no legitimate left bracket. Retain
  their identities and operational checks with explicit truth-unavailable
  status. Numerical accuracy uses the common bracket-available event subset,
  reporting its count and the unavailable count; never invent a target.

## Operational definitions and predeclared gates

The numerical limits come from section 5 of the historical Stage12 contract,
not organizer rules. That contract explicitly records selection of E0/current
CAV as baseline-model fallback (section 4, lines near 207).

DSPB bank lock means a valid published selected expert, including E0. This is
not PLL's lock bit. Initial acquisition/reacquisition must occur within 10
subsequent valid pose commits. Ordinary selection of E0 does not unlock the
bank, but remains baseline-model fallback in event service accounting.

Operational fallback is an event whose delivered method is not a non-E0
candidate prediction, including E0 selection, unlocked/guarded states and
baseline ineligibility. After the first published bank lock it must be <=10%.
Counts are based on actual output, not the existence of a valid unused expert.

A clean interval is between consecutive valid, chronological supplied poses
in this unperturbed replay. Count completed intervals after first acquisition;
an interval demonstrates candidate service if at least one event actually uses
a non-E0 candidate. An eventless or invalid-pose interval cannot establish
service or a counterexample; report it separately and break the consecutive
no-service chain rather than infer behavior across it. More than 10 consecutive observed
clean intervals without such service fails confirmation. This is the explicit
development-test interpretation of 'without a valid candidate', not a claim
that returning E0 corrupts an event or violates AER correctness.

Interval ownership is by decision visibility: a valid pose committed at cycle
`c` starts its interval at effective cycle `c+1`; the right endpoint is the next
valid pose's effective cycle (exclusive). An event on that next pose's commit
edge still belongs to the old interval. Exclude the interval containing initial
acquisition/reacquisition from a consecutive full-post-lock-interval proof;
begin with the following complete interval. Preserve boundary pose IDs and
effective cycles, event counts and candidate-use flags for any counterexample.
This deliberately conservative promotion policy does not equate E0 selection
with numerical instability or loss of bank lock.

Zero correctness/unhandled numerical failures is mandatory. If the full run
completes, require pooled candidate improvement versus CAV >0 and every
defined 1-second block >=-1%; undefined accuracy support remains HOLD.

## Early stopping and conclusion

A demonstrated noncompensatory violation may stop this candidate immediately:
for example, 11 completed observed clean intervals without candidate service,
or failure to acquire/reacquire within the allowed valid commits. Preserve
the exact prefix records and causal counterexample. Mark FAIL_PREFIX with
source EOF=false, no full-stream score, no FULL_STREAM_STABILITY_PASS and no
final winner. Do not infer a whole-recording fallback percentage from a prefix.

If the gate proves a poor fit for a useful adaptive model that often chooses
E0, report that engineering limitation explicitly. Changing this criterion
would be a new, prospectively approved study, not a retroactive DSPB victory.
Passing all criteria permits only a consumed-shapes model-stage recommendation;
RTL/PPA and generalization remain HOLD.
