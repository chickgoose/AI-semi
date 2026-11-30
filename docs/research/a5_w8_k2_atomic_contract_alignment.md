# W8 K2 atomic contract alignment audit

Status: **A5 evaluator corrected; top-three owner comparison HOLD**.

A5 commit `41c425b` used ordered per-cycle accepts plus two independently ready
retire lanes. That representation was too weak for the now-authoritative
scheduler contract. It could not distinguish a count-two offer atomically
committed from the illegal partial acceptance of only lane 0, because a
singleton acceptance is itself a valid scalar prefix. It also charged
candidate-specific lane-stall and accepted-to-retired behavior even though
those belong to a separately buffered common link adapter.

The follow-up evaluator freezes one offer `{grant_count, addresses[]}`, one
`bundle_ready`, and a cumulative committed-microstep observation. It also
requires an evaluator-defined trusted-oracle digest recomputed from the exact
vector, actual-Fovea snapshot transition, and expected microstep count. That
digest does not attest owner RTL, so a separately bound native state witness is
checked for reset and no-commit stability. A stall freezes the complete offer;
a commit advances by exactly count. No partial lane drain is expressible.

## False-pass and unfair-boundary findings

- A count-two offer followed by only lane-0 acceptance was indistinguishable
  from a legal count-one scalar prefix in v1. The v2 count plus atomic ready and
  microstep delta kills that false PASS.
- V1's independent retire readiness could make scheduler results depend on a
  private link buffer. V2 removes retirement and lane stalls from scheduler
  evidence; A4's ordered adapter and A7's link are evaluated separately.
- V1 named a simple weighted row wheel as the authoritative scalar policy. The
  pinned actual Fovea arbiter-tree source (`353ffa6e...`) instead begins with rows `1,2`
  (addresses `4,11` at full demand), not wheel rows `0,1`. Treating the wheel
  as canonical would unfairly fail A3 and conflate aggregate weight with exact
  scalar order. V2 implements the literal pinned arbiter-tree transition and
  performs a source-hash-bound independent bit-level cross-check over 691,200
  state/request cases (not an HDL equivalence proof); only
  `actual_fovea_snapshot_prefix` uses it as a policy oracle.
- Aggregate `[1,5,5,1]`, scalar-prefix grade, and future-trace equivalence are
  independent outputs. No cross-grade scalar score or winner is emitted.
- Frozen-v4 source overrun changes the accepted-event set. Latency comparisons
  therefore use only event IDs accepted by all three owners and report overrun
  separately. Capacity22 remains a subset view, not extra samples.
- A7's rotating K2 trace projection is endpoint stimulus, not scheduler
  evidence, and cannot be substituted for any A2/A3/A4 policy result.

## Independent false-PASS audit closure

The A2 independent audit found four release-blocking evaluator attacks. Each
now has a named negative test in `test_atomic_evaluator.py`:

- A self-hashed, two-cycle, reset-only bundle previously let three synthetic
  fixtures bypass persistent weight, stall, and latency coverage. The bundle
  SHA, every run SHA, name, cycle count, and semantic tag tuple are now literal
  constants in evaluator-owned `atomic_oracle.py`. Rehashing external JSON no
  longer changes the trust root.
- An empty intersection of all-three accepted event IDs previously left pairs
  `ELIGIBLE_SAME_GRADE` while latency was `UNAVAILABLE`. Comparison now requires
  at least seven matched events overall and seven in the frozen sparse latency
  run, plus at least 0.8 per-candidate coverage and 0.8 Jaccard overall and in
  the latency run. Both zero-intersection and 7-common/100-per-candidate churn
  force `HOLD_INSUFFICIENT_MATCHED_COHORT`.
- An owner-supplied counter hash could replace the old policy digest without a
  hard failure. The accepted field is now `trusted_oracle_state_sha256`, whose
  exact value is recomputed by the evaluator. Counter-hash substitution is a
  hard failure in all seven runs.
- A reset digest of all `f` was previously ignored. Reset now recomputes the
  initial trusted-oracle digest and emits `reset_oracle_state_digest` on any
  mismatch.
- Copying a registered candidate/source/binding/runner tuple into fabricated
  JSON is insufficient. Production admission additionally requires exact
  evidence-receipt bytes, pinned runner-output bytes, source and receipt
  commits, policy/edge/commit identity, native reset digest, and actual regular
  Git paths for source, binding, runner, evidence, and output registered as
  `SUPPLIED`. Modes other than `100644`/`100755`, unattached hashes, and
  fabricated output bytes are rejected. No owner is presently supplied.
- Three policies with the same snapshot-prefix `FAIL` label are not equivalent.
  Only two `FULL` results with identical exact policy, edge, and commit IDs can
  become `ELIGIBLE_COMPATIBLE_FULL_BOUNDARY`; every other pair is explicit
  `INCOMPARABLE` or `HOLD` and receives no Pareto/performance bands.

Thresholds are themselves pinned by an evaluator literal SHA. Synthetic
fixtures are limited to the self-test path and yield only `SELF_TEST_PASS` or
`SELF_TEST_HOLD`; the production CLI accepts only exact registered
`OWNER_RTL_V2_EVIDENCE`. A2, A3, and A4 have no supplied v2 binding/runner
receipt at this audit point, so there is deliberately no owner comparison
PASS.

Fairness is split into three layers:

1. atomic boundary correctness is a universal hard gate;
2. aggregate `[1,5,5,1]`, actual-Fovea snapshot-prefix equivalence, and online
   future-arrival divergence are separate; ranking requires a compatible exact
   policy identity with a `FULL` snapshot result; and
3. a single shared A7 atomic link may add link latency/cost after scheduler
   comparison, but no scheduler is rewarded for a private partial-lane model.

Exact binding findings are recorded in
`tests/a5_k2_atomic_evaluator/owner-bindings.json`. A2 follow-up `d74ff96` is
compatible but remains an alternative weighted policy. A3 latest `bd1c1ee`
retains the atomic snapshot-prefix boundary and adds cross-validation, but no
A5 v2 receipt. A4 latest `0e613b6` retains the atomic aggregate-only boundary
and fixes live reset, but likewise has no A5 v2 receipt. A7 `4dcafd8` is a
compatible common atomic link, not a fourth
scheduler candidate. Its follow-up `747db00` adds the explicit atomic frontend
and partial-commit falsifier without becoming a scheduler policy.

No owner file, branch, frozen TB, manifest, or team RTL was edited. No owner
candidate PASS or top-three ranking is asserted.
