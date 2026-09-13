# a3 read-only DSPB screen-v1 output audit

Status: COMPLETE. No model/runner edits, tuning, replay, new scoring, or gate change.
Only existing serialized predictions/receipts were counted; frozen source and
contract text were inspected to interpret their meaning.

## Result and artifact identity

Root's existing `screen-decision.json` reports DSPB screen PASS and pooled
CAV-relative improvement `0.028194718676350594` (+2.8194718676350594%).
That value is quoted from the existing receipt, not recomputed here. It is
NEW_DEVELOPMENT independent GT-interpolation world-ray error, not legacy
SCREEN108 metric equivalence or a final continuous/hardware winner.

Audited directory:
`/tmp/predictor-comparison-20260914/results/predictor-restart-20260914/screen-v1`.

Streaming SHA-256 of existing `replay/predictions.jsonl` matches its seal:
`a7f22557da41a111ea577ba7010a5d995104a8af28a8030709770cb734f2e12c`.
Ordered normalized query-field hash also matches:
`f670716786a82f6c4af7fa5dd12ce969730682502de0dfce8d5180cf10873b03`.
Current integrated dspb.py and engine.py both match their implementation hashes
in that seal, so the inspected policy corresponds to these output bytes.

## Actual output counts

| DSPB output/reason | Query rows | % of all Q | Windows |
|---|---:|---:|---:|
| `bank_untrained` → exact CAV | 36,285 | 82.411592% | 89 |
| `selected_e0_baseline` → exact CAV | 3,959 | 8.991801% | 9 |
| Invalid E3 winner: axis coherence gate | 919 | 2.087261% | 3 |
| Invalid E3 winner: dominant axis incoherent | 225 | 0.511027% | 1 |
| Invalid E2 winner: past-pose residual gate | 546 | 1.240092% | 1 |
| Non-baseline candidate geometry | 2,095 | 4.758228% | 5 |
| **Total** | **44,029** | **100%** | **108** |

Every fallback reason ends in `:guarded_constant_angular_velocity`.
Candidate rows have reason null, route `candidate`, and candidate_used true.
All 41,934 other rows (95.241772%) have route `causal_cav`, candidate_used false,
and quaternion **and** world-ray arrays exactly equal to the same row's CAV.
No candidate-used row has geometry arrays equal to CAV in this serialized output.

Non-baseline expert use:

| Expert | Rows | Windows |
|---|---:|---:|
| E1 EWMA rate | 1,119 | 3 |
| E3 axis-coherent signed speed | 976 | 2 |
| E2 bounded RG3 | 0 | 0 |

The five candidate-used windows are all-use windows; the other 103 windows
are fallback-only. No window mixes DSPB reason categories in its query rows.

| Query start ns | Expert | Rows |
|---:|---|---:|
| 12,730,000,000 | E3 | 518 |
| 13,480,000,000 | E1 | 366 |
| 15,520,000,000 | E3 | 458 |
| 16,020,000,000 | E1 | 296 |
| 23,130,000,000 | E1 | 457 |

No winner-tie, excessive-disagreement, query-horizon, sensor-fixed/ZOH, or
native-error fallback reason appears in these query rows. Absence from query
rows does not prove absence during unscored preroll.

## No candidate-specific dropped queries or quality-filter claim

Actual streaming checks found:

- 44,029 serialized rows and 44,029 unique `(window_id,event_id)` identities;
  zero duplicates.
- Every row has exactly sensor_fixed, CAV, RG3, DSPB, SO3_PLL; zero missing or
  extra method sets. All 44,029 DSPB rows report CAV eligibility/attempted true.
- Each of the 108 serialized window query counts exactly matches the existing
  source-coverage receipt's `query_event_count`; aggregate also matches 44,029.
- Window summaries total 2,228,595 event occurrences, comprising 2,184,566
  unscored preroll occurrences and the 44,029 query occurrences. These are
  per-window replay occurrences, not a unique full-stream source-event count.
- All 108 window summaries have empty candidate_errors; seal reports zero
  candidate-failed windows for all three candidates.

These checks show no DSPB-specific deletion within the sealed common Q and
agreement with existing coverage receipts. They are not a fresh raw-source
rescan. The 2,095 candidate-use count is **geometry choice**, not a retained
quality subset: every fallback stays scored. Since fallback geometry is exactly
CAV, the existing net benefit necessarily comes from the candidate-used rows,
while the official denominator remains all 44,029 queries.

## Why most rows are CAV: proven policy vs likely mechanism

**Proven from reasons plus matching source:**

1. DSPB does not choose the best currently valid expert before training. In
   `_select_winner`, **all four** expert credits must have at least two valid
   supplied-pose residual samples. If even one is short, the whole bank emits
   `bank_untrained`. The observed 36,285 rows/89 windows therefore prove that
   condition held, but do not identify the short-credit expert(s).
2. Credit is updated only when an old immutable expert forecast validly reaches
   a newly committed supplied pose. Event volume does not train credit; the
   2.18 million preroll event occurrences do not become credit samples.
3. E0 participates in the same residual competition. If selected, it deliberately
   produces the exact baseline and candidate_used remains false: 3,959 rows.
4. An expert can retain good historical credit yet be invalid for its new pose
   state. The bank falls back if the minimum-credit winner is invalid; it does
   not simply choose the next-best valid competitor. This explains the recorded
   E3-invalid 1,144 rows and E2-invalid 546 rows at the policy level.
5. Numeric credit EWMA alpha is 0.25; minimum-credit count is two per expert;
   switch margin is 1e-4 rad. All remain frozen. The low use rate is not a
   runner quality selector or evidence of native exceptions.

**Likely contributors, with limits:**

- Each window resets 50 ms before query start. Existing window receipts contain
  only ten supplied poses in 107 windows and nine in one. That affords few
  forecast-credit opportunities, especially because E2/E3 need three-pose
  history and additional gates before they produce valid scored forecasts.
- E3 requires the same dominant axis, at least 0.9 component/norm coherence,
  and consistent signed direction across two completed intervals. It is a
  plausible training bottleneck for mixed-axis motion. The output does not
  serialize credit counts or all expert validity ledgers, so “E3 caused all
  bank_untrained windows” is **not proven**.
- A separate likely bottleneck is the exact frozen 5,000,000 ns forecast horizon.
  The 108 distinct CAV pose pairs visible in query rows have intervals ranging
  4,998,400–5,003,441 ns: 53 exceed 5 ms, 55 are below, none equal. Native credit
  forecasts past 5 ms are invalid; E0 additionally limits the forecast to its
  preceding pose interval. This observed cadence jitter can prevent a pose from
  crediting a prior expert even while CAV remains valid at the nearby event.
  We did not replay hidden preroll forecasts or obtain per-expert credit ledgers,
  so exact attribution across the 89 untrained windows is unavailable. Do not
  widen the horizon or remove a weak expert after seeing these results.

## Old E0/fallback contract and the continuous 10% gate

`docs/MC_WTB_PREDICTOR_STAGE12_CONTRACT_20260822.md:206-209` explicitly states:

> candidate_used means a non-baseline predictor model produced the geometry;
> selection of exact current CAV is recorded as baseline-model fallback.

Thus E0 selection is successful operation of the **composite bank**, but still
baseline-model/operational fallback for this contract. Calling its 3,959 rows
“DSPB candidate use” because DSPB selected E0 would change the definition and
cannot rescue the gate. Invalid-winner and untrained fallbacks also remain Q.

The same contract at lines 296-302 requires initial/relock within ten valid
pose commits, operational fallback <=10% after first lock on the clean stream,
no more than ten clean pose intervals without a valid candidate, positive pooled
CAV-relative improvement, and no 1-second block worse than -1%. Accuracy cannot
compensate for a stability failure. Root's pre-score NEW DEVELOPMENT protocol
and selection configuration reuse those thresholds.

There is a real policy tension: a conservative expert bank can improve error
by making sparse non-baseline corrections and deliberately selecting E0, yet
the full-stream gate demands predominantly non-baseline operation (at least
90% after first lock on the specified clean-stream denominator). The observed
4.758% use / 95.242% fallback screen is incompatible with any claim that this
screen demonstrates that operational requirement. DSPB is a screen leader,
not a continuously qualified predictor or final winner.

**Do not directly score 95.242% against the full-stream 10% threshold.** The
screen consists of 108 separate preroll resets; the gate concerns one continuous
stream after first lock and needs its declared clean-stream denominator. Credits
can accumulate across a continuous stream, and most untrained screen rows might
precede first lock. These outputs therefore do not yet prove a continuous gate
failure or a mathematical impossibility of passing. Conversely they do not prove
that continuous history solves it: E0 competition and invalid-winner behavior
remain, and lock within ten valid commits is independently required.

Keep the gate fixed. If measured continuous evidence exceeds 10%, takes too long
to lock/relock, or otherwise fails a stability criterion, the proper conclusion is
failure/HOLD and retain CAV under the frozen selection procedure—even if DSPB keeps
its positive screen accuracy. Do not relabel E0 as non-baseline, remove fallback
queries, restrict scoring to 2,095 used rows, or retrospectively call the failures
unclean merely to satisfy the denominator.

## Commands/evidence scope

Executed standard-library Python streaming reads of predictions.jsonl using
`Counter`/per-window counts, exact array comparisons, ordered ID uniqueness,
SHA-256 validation, and JSON joins to already-written seal/window/coverage
receipts. The two bounded audit commands exited 0 (reported 1.37 s and 0.75 s).
Used `rg`/`sed` for native `_select_winner`, output routing, and old/current
contract text. No predictor was invoked and no truth/scoring function was run.

Owned source edits: none. Artifact added: this requested task report only.

