# Independent audit: rotation predictor comparison restart

Date: 2026-09-14  
Reviewer scope: RG3, DSPB, SO3-PLL model evaluation only  
Base reviewed: `af2294a68adea075caf60225afcbd3eb2a8ca31e`

## Verdict

The frozen `874b503` comparator produced a genuine persisted exact108
`shapes_rotation` screen under `NEW_DEVELOPMENT_V1`.  DSPB is the sole screen
finalist at `I(P:A) = 0.028194718676350594`; RG3 and original-semantics SO3-PLL
are negative overall.  This is an independent-GT development result, not the
legacy SCREEN108 metric.  DSPB is not a final or hardware winner: the sealed
decision retains current CAV pending DSPB's predeclared full-stream stability
phase.

The 2026-08-23 campaign still supplies no reusable historical candidate score;
it stopped before scoring.  The old 4.908276% current-CAV effect relative to
sensor-fixed must not be presented as a candidate score or as equivalent to
the new independent-GT result.

## Evidence classification

### Actual persisted measurement

`results/predictor-restart-20260914/screen-v1/` is the completed
`NEW_DEVELOPMENT_V1` exact108 screen.  Its receipt reports 108 windows, 44,029
queries, 196.504 seconds, 87,092 KiB maximum RSS, and no native candidate-error
windows.  Pooled improvement versus current CAV is DSPB
`+0.028194718676350594`, RG3 `-0.1114328471497279`, and SO3-PLL
`-0.038589680489188316`.  Only DSPB passes every frozen LOW/MID/HIGH screen
gate.  `final_winner` and `hardware_winner` are null.

Read-only verification recomputed all small receipt hashes and cross-file
bindings; reconstructed the ordered-Q digest from all serialized predictions;
confirmed 44,029 unique query identities, exact five-method membership, 108
matching window rows, finite unit world rays, strict-past serialized
dependencies where exposed, all 18 strata pooling to the overall sums, and the
reported `1-sum(P)/sum(CAV)` values.  DSPB is used on 2,095 queries with 41,934
explicit CAV fallbacks; RG3 is used on 37,792 with 6,237 fallbacks; SO3-PLL is
used on 42,681 with 1,348 fallbacks.  No outcome is removed from Q.

The older baseline artifact

`results/redred_mc_wtb_so3_axis_audit/current_cav_axis_motion_checkpoint_20260822.json`
is a scoped current-CAV measurement on the consumed UZH DAVIS240C
`shapes_rotation` sequence.  It reports 108 windows, 44,029 query events and
pooled `1 - sum(CAV loss) / sum(SENSOR_FIXED loss) = 0.0490827648941613`.
Its own scope says it is descriptive, single-sequence, and not candidate,
generalization, or PPA evidence.  Its file SHA-256 in this checkout is
`3a4eae49a378d2851dc855647ee9e9c2a3505ccae076c6bed6da5b252b159263`.

### Actual failed execution, not a model outcome

Commit `8213cc1` records the 2026-08-23 actual RG3 8 GiB acceptance attempt in
`docs/REDRED_MC_WTB_INTERIM_REPORT_20260823.txt`: failure occurred in
`PRODUCTION_ADAPTER`, native output was not sealed, screen was not started,
score was not computed, and labels were not accessed.  The same report states
that DSPB reached about 14.14 GiB before OOM and the PLL wrapper run was
invalidated during resource-protection shutdown.  These are runner/resource
failures, not candidate accuracy failures.

### Executed tests versus source inference

Scoped unit tests exercise formulas, fallback, causal pose visibility,
same-edge behavior, receipt integrity, and deterministic replay on fixtures.
They do not establish accuracy on the real cohort.  Statements below about
legacy implementation behavior are source inference unless the final report
lists a corresponding command under executed tests.

## Legacy metric and authorization audit

The legacy screen implements the denominator split correctly:

- `E(A:S) = 1 - sum(A) / sum(S)` and `E(P:S) = 1 - sum(P) / sum(S)` use
  sensor-fixed loss as denominator.
- `I(P:A) = 1 - sum(P) / sum(A)` uses current-CAV loss as denominator.
- Candidate fallback takes the exact baseline `A.policy_loss` for that query.
- Pooled summaries include all query rows and separately report candidate use,
  attempts, routes and fallback counts.

These facts follow from
`benchmarks/redred_mc_wtb_predictor_stage3/screen108.py` around
`_window_losses()` and `_summarize_group()`.  They do not make the old metric
independent ground-truth error: its loss is produced by the causal
same-polarity reference-ray bank.  A new GT-bracket or analytic-truth assay is
a distinct metric and must be labeled as such.

The legacy envelope hard-codes `promotion_authorized = false`,
`hardware_estimate_boundary_met = false`, and `rtl_ppa_authorized = false` and
its verifier rejects any mutation to true.  Even a
`SCREEN108_MEASURED_PROMOTION_NOT_AUTHORIZED` status is not promotion
authority.

## Causality and information-flow audit of existing paths

Source inspection found the intended controls:

- RG3 filters pose history with both `commit_cycle < event_cycle` and
  `measurement_timestamp_ns <= event_timestamp_ns`; candidate use is attempted
  only after the frozen baseline selected causal CAV.
- DSPB's streaming merge decides every event cluster before committing a pose
  on the same edge.  Native pose residuals score forecasts made from earlier
  pose state, and the resulting state becomes effective on the next edge.
- SO3-PLL's streaming merge likewise emits all same-edge event decisions before
  pose commit.  Native `predict()` is read-only; pose updates use supplied-pose
  residuals, not event score or retrospective labels.
- Legacy candidate cores do not import the selector or scorer in their private
  query-stream implementations.

Important boundary: these controls are properties of the inspected legacy
paths.  A new runner must prove its own merge order.  Merely calling causal
native methods is insufficient if the runner pre-commits a future-measurement
or same-edge pose.

## Cohort and all-outcome requirements for NEW_DEVELOPMENT_V1

For a comparable score, every method (`sensor_fixed`, current CAV, RG3, DSPB,
SO3-PLL) must be present on the identical ordered query set.  Candidate guard
failure must emit the baseline fallback result; it must not remove a query.
The prediction seal must bind at least the ordered `(window_id, event_id)`
sequence, prediction rows, candidate configs/implementation identities,
window boundaries, source identities, and protocol version.

Scoring must fail closed before reading truth if the prediction seal does not
verify.  It must reject missing, extra, reordered, or duplicate truth/query
rows.  Cohort equality cannot be inferred from matching counts alone.  Strata
and truth may join only after predictions are serialized and hash-sealed, and
neither may be passed to candidate APIs.

Pooled candidate improvement must be reported as
`I(P:A) = 1 - sum(loss_P) / sum(loss_A)`.  Sensor-relative effect is separate.
Zero or non-finite denominators are undefined/HOLD.  Equal-window summaries
must average per-window effects only over a predeclared common window set; an
undefined member may not be silently dropped to improve a result.

### Completed exact108 input/receipt inspection

The isolated a7 adapter is narrowly aligned with these requirements by source
inspection.  It accepts rather than discovers a materialized registry; checks
the locked registry digest/count and exact legacy query/1 ms warmup IDs; sorts
all 108 windows chronologically without changing their population; supplies
the complete 50 ms event/pose preroll; and verifies the entire event source
digest/count/size at generator EOF.  The future-bracketed GT iterator and
offline strata accessor are separate from production windows.

The adapter yields windows before the full source scan reaches EOF, but the
runner cannot finish its loop and write a final prediction seal until the
generator reaches EOF and source verification succeeds.  Its separate
coverage attestation becomes available only then.  Root reports the actual
source hashes were independently checked and a materialized exact108 registry
now exists; this audit did not repeat the 510 MB event scan.

The prediction seal deliberately keeps `source_coverage_attested = false`
because coverage is produced only after the streamed generator reaches EOF.
The completed campaign separately persisted a 108-window coverage receipt
with `source_event_scan_complete = true` and `pre_roll_ns = 50000000`, then
bound that receipt, the prediction seal, scores, decision and pre-score freeze
by hash in `run-receipt.json`.  Source identities agree across the freeze,
prediction bindings and coverage receipt.  This closes the earlier campaign-
level binding blocker without falsely relabeling root-supplied hashes as
externally verified evidence.

## Remaining blocker before a final recommendation

DSPB is the sole exact108 screen finalist, but no full chronological
`shapes_rotation` stability result exists yet.  The frozen selection contract
requires that phase before a final recommendation.  Until it passes, current
CAV remains the baseline disposition and `final_winner` stays null.  RG3 and
SO3-PLL failed the exact108 gates and do not advance.

Scope boundary: use original `af2294a` PLL controller semantics.  The proposed
frame-transport change is disputed, not an established bug fix.  Current data
scope is exact108 `shapes_rotation`; no BOXES fetch/run.  Full chronological
shapes replay is reserved for candidates that pass exact108.

## Resolved during this audit

- Independent review found that per-window hard candidate errors were
   initially written only to `windows.jsonl`, allowing disabled-candidate
   fallback to look like a clean CAV tie.  The live a5 source now aggregates
   failed-window counts and a HOLD status into seal/result fields.  The final
   run retains the detailed error map in every `windows.jsonl` row, verifies
   its aggregate, preserves Q, and reports zero candidate-error windows.
- Independent mutation testing found that v1 scoring initially accepted a
    changed `query_sha256` from the prediction seal.  The live a5 source was
    corrected to recompute ordered query identity from verified prediction
    rows and the mutation then passed.  A second test found that the
    configuration and its adjacent digest could be jointly changed.  A5 commit
    `c1b089b` now requires exact live `frozen_configuration()` equality and
    that independent mutation also passes.
- Root-supplied hashes are metadata, not externally verified evidence.  A
    normal v1 result preserves that boundary.  Independent testing found a
    seal-only change from `ROOT_SUPPLIED` to `VERIFIED_EXTERNAL` was initially
    accepted and echoed into the score.  Integration commit `97b1975` now
    requires `ROOT_SUPPLIED` iff valid bindings are present and `UNBOUND`
    otherwise.  Root reports all 120 integrated tests, including this mutation
    case, passed with zero skips at `874b503`.  The audit did not rerun scoring
    after the real shapes job began.

## Applied completion criteria

The exact108 artifacts satisfy the screen requirements in items 1--6 below.
Item 7 continues to prohibit a final winner until DSPB's frozen full-stream
phase passes.

1. Freeze protocol, normalized input schema, full cohort/query digest, source
   hashes, candidate implementation/config hashes, truth method and strata
   authority before scores are observed.
2. Pass scoped native tests plus independent runner tests for strict-past pose
   visibility, event-before-pose same-edge order, equal-time atomicity,
   50 ms preroll without query-start reset, explicit fallback and exact Q.
3. Produce one prediction artifact per frozen source version, serialize and
   seal it before truth access, then independently replay to byte-identical
   prediction rows.
4. Reject every omission, duplication, reorder, cohort mismatch, mutated seal,
   non-finite loss and zero-denominator promotion attempt.
   Candidate hard errors must remain visible and make that candidate
   ineligible; fallback rows still remain in every reported denominator.
5. Score sensor-fixed, CAV and all three predictors on every common query;
   publish absolute losses, `E(P:S)`, `I(P:A)`, fallback/use rates, strict-worse
   rate, tie-inclusive waste and all predeclared strata, including negative and
   undefined outcomes.
6. Retain commands, timestamps, runtime versions, failures, source/config/
   prediction/result hashes and resource observations.  Root owns the full
   data execution and final source hashes.
7. Apply the predeclared screen gates without relaxation.  If no candidate
   passes, report HOLD/STOP.  Any final recommendation remains HOLD until the
   predeclared continuous-state stability phase is also complete.

## Historical previous-score conclusion

Repository-tree and all-ref path searches found no tracked file whose path
represents an RG3, DSPB or SO3-PLL score/result receipt.  The historical
interim report explicitly says `candidate NEW108 score/result =
NOT_PRODUCED_PRE_SCORE_OOM`.  Therefore there was no genuine previous candidate
score to reuse, compare against, or treat as a preselected winner.  The new
`screen-v1` result was produced only by this restart.
