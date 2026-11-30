# A5 atomic K2 top-three evaluator

This package supersedes `tests/a5_k2_common_evaluator/` at the scheduler
boundary. The parent package remains immutable evidence of the earlier audit;
it must not be used for top-three qualification because its two retire-ready
lanes cannot prove one atomic scheduler handshake.

## Frozen scheduler transaction

The sole handshake is `bundle_ready`. Before every indexed edge the owner
reports one offer:

```json
{"grant_count": 2, "addresses": [4, 11]}
```

`grant_count` is exactly 0, 1, or 2 and the address array has exactly that
length. If count is nonzero and `bundle_ready` is false, the complete offer
must remain stable. If ready is true, every address commits as one transaction
and `committed_microsteps` increases by exactly count on the following
observation. There are no lane-ready or partial-commit signals in either
schema.

`trusted_oracle_state_sha256` is not an owner-defined state token. It is the
exact digest of the evaluator's actual-Fovea snapshot state plus expected cumulative
microsteps, recomputed from the frozen vector and committed transition. A
self-reported counter hash, a reset placeholder, or any other rehash fails a
hard gate. It does not attest native RTL state. `native_policy_state_sha256`
therefore remains a distinct bound-runner witness: it must equal the registered
native reset digest on reset and may not change without an atomic commit.

Independent lane stalls, accepted-to-retired latency, link drain, and link
physical cost belong after an atomic bundle has entered a separately buffered
adapter. They are not scheduler metrics. A7 P6 commit `4dcafd8` is compatible
as a shared downstream link; its result is a common addend and must not be
credited selectively to one scheduler.

## Cycle and JSON formats

Generate the SHA-locked vectors:

```sh
python3 tests/a5_k2_atomic_evaluator/generate_atomic_vectors.py \
  --output /tmp/a5-k2-atomic-v2.json
```

The bundle SHA is
`005040bbfe34b0eff08fcbc135a0d3369c2bc92bbc454cf8dbe8be6a62ef9cb2`;
all seven run names, cycle counts, tags, and hashes are duplicated as immutable
evaluator constants. `adversarial-lock.json` is a readable receipt, not a trust
root. A self-consistent replacement bundle is rejected even when it rehashes
itself.

Each input cycle is:

```json
{
  "cycle": 5,
  "reset_n": true,
  "bundle_ready": false,
  "occurrences": [{
    "event_id": "atomic_bundle_stall:c5:s0",
    "source": 0,
    "payload": {"address": 0, "x": 0, "y": 0}
  }]
}
```

Reset is sampled first. Occurrences then enter one-entry source latches before
the offer/ready decision at that edge. `event_id` is TB-only and never enters
owner RTL. A new occurrence on an occupied source is source overrun.

Every evidence cycle is:

```json
{
  "cycle": 5,
  "offer": {"grant_count": 2, "addresses": [4, 11]},
  "committed_microsteps": 0,
  "trusted_oracle_state_sha256": "64-lowercase-hex",
  "native_policy_state_sha256": "64-lowercase-hex",
  "drain_idle": false
}
```

The complete evidence envelope is frozen in
`schemas/atomic-candidate-evidence.schema.json` and illustrated by
`evidence-template.json`; every all-zero identity/digest is a placeholder that
must be replaced. Source, binding, and runner SHA-256 identities are mandatory,
but hashes alone never qualify: each must resolve to its registered path as a
`100644` or `100755` regular Git blob and match its bytes. Symlinks, trees,
submodules, absent paths, and unattached hashes fail closed. Exactly three
distinct evidence files are accepted.

## Fair comparison boundary

All candidates face identical hard gates for atomicity, count/address
consistency, distinct ordered winners, held offer/state stability, exact
microstep delta, occurrence conservation, reset, drain, sparse service, and
persistent committed-event `[10,50,50,10]`.

The snapshot-prefix oracle is bound to pinned actual Fovea RTL source SHA-256
`353ffa6e2530400688561e3cb54f1f40ac0aa2de423b765254fbe06f6a5f806e`
and its pinned arbiter dependencies. `verify_actual_fovea_oracle.py` checks the
independent transition over 691,200 state/request cases and fixes the reset-first
full-demand bundle at `[4,11]`. The old `[0,4]` weighted wheel is never accepted
as the canonical RTL oracle. This is a source-hash-bound bit-level oracle
cross-check, not HDL equivalence proof and not owner RTL execution evidence.

Actual-Fovea snapshot-prefix is a semantic grade, not an automatic universal
gate for `alternative_weighted` designs:

- `FULL`: every offered address list is a pinned actual-Fovea snapshot prefix;
- `PRIMARY_ONLY`: first winners match but at least one longer prefix does not;
- `FAIL`: at least one first winner differs.

Equal failure labels are not functional equivalence. A pair is performance-
eligible only when both have `FULL` snapshot-prefix results and the same exact
`policy_class`, `policy_id`, `edge_semantics_id`, and `commit_semantics_id`;
two alternative candidates that merely share `FAIL` are
`INCOMPARABLE_POLICY_FAILURE`. Incomparable/HOLD pairs emit no performance
bands or Pareto relation. Aggregate `[1,5,5,1]`, snapshot-
prefix grade, and full future-trace equivalence remain separate claims. The
future-arrival witness is excluded from snapshot grading because online K2
precommit is inherently sensitive to future arrivals; an owner claiming full
K1 future-trace equivalence is independently held.

After hard gates and grade matching, fixed-window accepted events/cycle,
source-overrun ratio, and occurrence-to-accept latency use evaluator-hashed
thresholds. Latency uses event IDs accepted by all three candidates. Fewer than
seven all-three matched events overall, or fewer than seven in the required
sparse latency run, forces `HOLD_INSUFFICIENT_MATCHED_COHORT`. The same HOLD is
forced when intersection/candidate coverage or intersection/union Jaccard is
below 0.8 either overall or in the latency run, so a 7-common/100-per-candidate
churn attack cannot pass the floor. `UNAVAILABLE` latency can never remain
comparison-eligible. No weighted aggregate score is emitted.

Run:

```sh
python3 tests/a5_k2_atomic_evaluator/evaluate_atomic_k2.py \
  --vectors /tmp/a5-k2-atomic-v2.json \
  --candidate /owner-a/evidence.json \
  --candidate /owner-b/evidence.json \
  --candidate /owner-c/evidence.json \
  --output /tmp/a5-k2-atomic-result.json
```

## Exact owner binding status

`owner-bindings.json` and `verify_owner_bindings.py` read Git objects at exact
commits; they never read mutable owner files for a qualification decision.

- A2 `d74ff96` (follow-up to requested `7c30d54`): compatible atomic count and
  address boundary. It holds an offer internally across request changes and
  advances its calendar cursor once per committed address. Its policy is an
  alternative weighted calendar, not the actual-Fovea snapshot fold.
- A3 latest `bd1c1ee` (follow-up to `632e68d`): compatible atomic count/address
  boundary and literal actual-Fovea snapshot fold. Its cross-validation files
  are pinned, but they are not an A5 v2 evidence/runner-output receipt.
- A4 latest `0e613b6` (follow-up to `2884eb8`): compatible atomic scheduler
  boundary and corrected live-reset outputs, with lane stalls isolated in
  `a4_pcck2_ordered_link_adapter.sv`. It remains aggregate-only and lacks an
  A5 v2 receipt.
- A7 requested base `4dcafd8`: compatible shared P6 atomic link endpoint, not a
  scheduler. Follow-up `747db00` adds an explicit atomic scheduler frontend and
  partial-pair-commit falsifier; it remains a common link cost.

The A2 committed replay can be independently rerun from an extracted Git
archive:

```sh
python3 tests/a5_k2_atomic_evaluator/verify_owner_bindings.py \
  --run-a2-replay --a1-repo /home/chickgoose/projects/a1
```

Qualification self-test:

```sh
tests/a5_k2_atomic_evaluator/run_all.sh
```

Its `SELF_TEST_PASS` qualifies only the evaluator. Synthetic evidence carries
`TEST_ONLY_NOT_RTL_EVIDENCE`, zero identity SHAs, and is accepted only by the
private self-test API path; the CLI has no switch that can admit it. Comparison
accepts only `OWNER_RTL_V2_EVIDENCE`. Tuple equality is insufficient: a
`SUPPLIED` registry entry must also bind the exact evidence-file byte SHA, the
pinned runner-output artifact SHA, source commit, separate receipt commit,
native reset digest, exact boundary identity, and actual regular-file paths for
the source, binding, runner, evidence, and runner output.
`verify_owner_bindings.py` reads and byte-checks the receipt artifacts from the
receipt commit while the evidence names the source commit. Copying a registered
tuple, fabricating runner output, or attaching a hash to no file therefore
fails. All three scheduler commits are schema-compatible, but none currently
supplies that v2 envelope; their policy identities are also not one comparable
class. The owner result is explicitly INCOMPARABLE/HOLD, never a forced Pareto.
