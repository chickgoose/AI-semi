# RG3 / DSPB / SO3-PLL cost basis (2026-09-14)

## Status and limits

This is a source-derived cost inventory for the actual frozen model cores at
repository base `af2294a`. It is not RTL, synthesis, PPA, or a selection result.
No candidate score, label, selector outcome, or post-hoc weight was used. The
OLD comparison contract remains unchanged: each window has a 50 ms causal
pre-roll, only poses visible before the event decision edge may be used, event
Q and event routing are common, and candidate score cannot influence state.

The evidence here is **source inference plus bounded static checks**. It is not
a measured hardware result. Software timing, if the NEW DEVELOPMENT v1 assay
later records it, is a Python implementation property and must not be presented
as silicon latency or throughput.

Primary source authorities:

- [RG3 model](../../benchmarks/redred_mc_wtb_predictor_stage3/rg3.py) and its
  [bounded query core](../../benchmarks/redred_mc_wtb_predictor_stage3/rg3_query_stream_core.py)
- [DSPB model](../../benchmarks/redred_mc_wtb_predictor_stage3/dspb.py) and its
  [bounded query core](../../benchmarks/redred_mc_wtb_predictor_stage3/dspb_query_stream_core.py)
- [SO3-PLL model](../../benchmarks/redred_mc_wtb_predictor_stage3/so3_pll.py)
  and its [bounded query core](../../benchmarks/redred_mc_wtb_predictor_stage3/pll_query_stream_core.py)
- the shared [current-CAV / ZOH fallback](../../benchmarks/redred_mc_wtb_pose_recovery/geometry.py)

## Accounting boundary

Three different notions must not be collapsed into one number.

1. **Live algorithmic state** is information that must survive from one pose or
   event boundary to a later one to reproduce numerical route decisions.
2. **Software evidence state** comprises IDs, cycles, state versions, SHA-256
   chains, source-pose lists, canonical JSON receipts, reason strings, exact-once
   sets, retained input, and emitted result rows. These prove the assay but are
   not inherently predictor datapath state.
3. **Operators** below are source-level kernels invoked on successful paths.
   They do not imply one operator instance per invocation: a hardware design
   could time-multiplex, pipeline, approximate, or duplicate them, and those
   choices change latency, throughput, area, and numerical behavior.

Pre-edge semantics also do not inherently require two physical register banks.
The Python adapters retain effective and pending objects so software calls can
model publication order. A synchronous implementation can read the old live
bank and clock the next value at the edge. Consequently, the live-state table
counts one steady live bank and excludes combinational next-state temporaries.

The actual software-retention facts remain visible separately:

| Candidate | Direct model history | Bounded query-core retention |
|---|---|---|
| RG3 | `recover_rg3_cav` is stateless per call | two baseline-pose references, three candidate-pose references, zero retained event rows |
| DSPB | all valid poses, pose receipts, event decisions, exact-once ID sets, published/pending epochs | at most 256 native valid poses per window; event/pose histories and ID sets cleared; published/pending state evidence retained |
| SO3-PLL | append-only pose, state, pose-ID, and update-receipt lists | latest two valid poses, at most effective plus pending native states, zero native receipts, rolling dependency count/digest |

The coordinators also retain the verified input and emitted query evidence.
Those whole-assay buffers are common software orchestration/evidence costs and
are not represented by the candidate live-state formulas below.

## Precision assumptions and reproducible bit formulas

Let `Q` be bits per quaternion/rate/acceleration/residual/credit numeric
component and `T` bits per nanosecond timestamp or interval. The source uses
Python floats (normally IEEE-754 binary64 storage) and validates timestamps in
a 64-bit unsigned domain. Therefore the source-storage illustration uses
`Q=64, T=64`. A second `Q=32, T=64` column is only a fixed-width sizing
illustration; there is no evidence that 32 bits preserves accuracy, gates, or
ranking. Neither case specifies fixed-point range, rounding, transcendental
implementation, or error budget, so neither is an implementation proposal.

The formulas make these sharing assumptions:

- an accepted pose payload is one quaternion plus its measurement timestamp,
  `4Q+T`; IDs, commit cycles, and digests are receipt/control-plane metadata;
- PLL and DSPB share their anchor quaternion/timestamp with the newest retained
  pose;
- DSPB shares E0's previous quaternion with the second-newest pose, derives the
  interval from timestamps, and hardwires the zero accelerations of E0/E1/E3;
- a two-bit saturating counter suffices for the frozen DSPB minimum-credit
  threshold of two, a two-bit counter suffices for PLL's lock threshold of two,
  and DSPB needs three selector bits for `none` plus four experts.

| Candidate | Live algorithmic payload formula | `Q=64,T=64` | `Q=32,T=64` |
|---|---:|---:|---:|
| RG3 | `3*(4Q+T+2)+2` | 968 bits | 584 bits |
| DSPB | `3*(4Q+T)+12Q+3Q+4Q+4*2+4+3` | 2,191 bits | 1,199 bits |
| SO3-PLL | `2*(4Q+T)+9Q+T+2+3` | 1,285 bits | 741 bits |

These are shared-field payload counts, not total memories and not lower bounds
on cell area. They exclude input buffering, result buffering, event sensor-ray
rotation, fallback/common front-end logic, clock/reset, protection bits,
coefficient storage, pipeline registers, arithmetic scratch storage, Python
object overhead, and all evidence state. The companion
[costs.py](../../benchmarks/redred_predictor_comparison_v1/costs.py) implements
exactly these formulas and returns separate candidates; it has no rank or
combined-index function.

The common current-CAV fallback numerically needs the latest two accepted pose
payloads, `2*(4Q+T)` (640 bits at `Q=T=64`, 384 bits at `Q=32,T=64`). It is
already contained in the pose-history counts above; adding it again would
double-count shared state. RG3's third pose is its principal state increment
over that common two-pose basis. This statement concerns payload only, not the
additional RG3 arithmetic.

## Decision-facing tradeoffs

| Model | Estimated live payload (`Q=T=64`) | Pose-update work | Per-event work | Tradeoff visible from source |
|---|---:|---|---|---|
| RG3 | 968-bit shared-field estimate | Shift/store one pose occurrence; no learned update arithmetic | Common CAV gate first; successful RG3 then uses two SO(3) logs, three vector transports, one SO(3) exp/composition, and guards | Smallest estimated payload here; recomputes the candidate on eligible events |
| DSPB | 2,191-bit shared-field estimate | All-four-valid path can reach two CAV forecasts, six non-E0 exp forecasts, twelve logs, seven transports, and credit/winner logic | Selected E1/E2/E3 uses a polynomial rotation vector and one SO(3) exp/composition; other paths use common fallback | Largest estimated payload and most pose-edge work here; candidate event path uses a preselected expert |
| SO3-PLL | 1,285-bit shared-field estimate | After initialization: one forecast exp/composition, one residual log, three transports, and bounded PI/lock guards | Locked path uses a horizon guard and one SO(3) exp/composition; unlocked/guarded paths use common fallback | Intermediate estimated payload; moves feedback work to pose edges while retaining a light locked-event forecast |

The payload column is calculated field storage under the assumptions above,
not actual hardware state after RTL design, accuracy qualification, synthesis,
or physical implementation. The work columns count source-level kernel
invocations, not latency, throughput, area, power, or instantiated arithmetic
units. These observations expose tradeoffs; they do not define dominance or a
winner.

## Candidate inventories

### RG3

Functional state inferred from the core:

- The bounded stream retains the latest two visible poses for current-CAV and
  the latest three post-reset pose occurrences for RG3. With shared records,
  the numerical live set is three occurrences once RG3 is eligible.
- Each RG3 occurrence must retain quaternion, timestamp, and the two supplied
  validity flags. A small fill count distinguishes fewer than three poses.
- RG3 does not learn from events and stores no velocity or acceleration across
  decisions. Those values are recomputed from the last three poses on each
  candidate attempt.
- Pose IDs, commit cycles, visible-pose count/state version, query-row digests,
  and the source pose cursor belong to causal proof/coordinator operation, not
  the numerical predictor state under an ordered pre-edge interface.

Successful candidate attempt, **in addition to the already-run CAV gate**:

- two shortest-arc SO(3) logarithms for the completed pose intervals;
- three quaternion vector transports (prior rate, latest rate, acceleration);
- one residual subtraction and acceleration derivation, direction/rate-change/
  acceleration-horizon guards, and vector scaling/addition;
- one SO(3) exponential and one quaternion composition for the prediction;
- source-visible normalization, dot, norm/square-root, division, `atan2`,
  `sin`, and `cos` kernels used by those operations.

RG3 therefore pays the common CAV prediction first even on a successful RG3
event. Gate failures return the exact CAV/ZOH/bypass result; their operation
count depends on which guard exits.

### DSPB

Functional state inferred from the core:

- Three accepted poses suffice for the numerical E0/E2/E3 construction and
  for the shared CAV fallback. E1 additionally needs its prior stored rate.
- Four expert body-rate vectors are live. Only E2 has a material acceleration
  vector; the other three acceleration fields are source-level zeros.
- Each of four experts has an EWMA pose-residual credit and a sample threshold
  state. Four validity bits and a five-way selection state (`none`, E0-E3) are
  necessary controls.
- The published epoch's common anchor is the newest retained pose. E0's
  previous quaternion and interval are recoverable from the last two poses.
- The numerical bank updates only on authoritative pose commits. Event clusters
  read one immutable pre-edge epoch and do not train the bank.

With all four prior experts valid, a pose update may invoke:

- four prior-pose forecasts (one E0 CAV kernel and three polynomial-vector
  SO(3)-exponential forecasts) and four SO(3) angular-error logarithms;
- two interval-rate logarithms and their relative quaternion work;
- up to seven body-vector transports while constructing E1/E2/E3 (including
  source-repeated calculations present in the frozen Python implementation);
- four disagreement-probe forecasts and up to six pairwise angular-error
  logarithms;
- four credit EWMAs, minimum/tie/switch comparisons, axis coherence and signed
  speed gates, rate/acceleration norms, and the winner validity checks.

Thus a fully valid pose commit can structurally reach two CAV forecasts, six
non-E0 SO(3)-exponential forecasts, twelve angular-error/interval logarithms,
and seven vector transports. This is an invocation inventory, not a primitive
multiply count; invalid experts and early guards execute fewer kernels.

On a candidate-used event, selected E1/E2/E3 performs a linear or quadratic
rotation-vector forecast, norm/near-pi guard, SO(3) exponential, quaternion
composition, and normalization. E0 selection or any failed candidate path
invokes the common CAV/ZOH/bypass chain instead.

Software-only retention is materially larger. Native `DSPBModel` keeps all
valid poses and expands E1 source-pose provenance. The bounded query core caps
window poses at 256, clears event/pose receipt histories and seen-ID sets after
verified transitions, and retains current/pending state receipts plus expanding
dependency-pose IDs. The 256-pose and eight-event-cluster caps are explicitly a
NEW DEVELOPMENT policy and are not guarantees of `execution_input/v3`; inputs
outside that narrower domain fail closed. Those lists/caps must be reported as
assay evidence cost, not silently charged as necessary numerical bank state.

### SO3-PLL

Functional state inferred from the core:

- The oscillator state comprises the anchor pose, body angular velocity,
  integral correction, previous body residual, previous interval, lock streak,
  lock/presence flags, and frozen configuration constants.
- The newest anchor is shared with the two accepted poses retained for exact
  CAV/ZOH fallback. The payload formula therefore counts two pose records plus
  the three additional 3-vectors and previous interval, rather than duplicating
  the anchor.
- A pose update forecasts the old state to the measurement time, computes the
  shortest-arc residual, transports residual/rate/integral into the new body
  frame, applies bounded PI correction and lock/limit-cycle gates, then publishes
  the new state for the following edge.
- A locked candidate event needs one horizon check and one SO(3) exponential /
  quaternion composition from anchor and angular rate. An unlocked or guarded
  event uses the common CAV/ZOH/bypass chain.

The direct `SO3PLLModel` appends pose, state, and receipt histories. The bounded
query core reduces native storage to latest two valid poses and at most effective
plus pending software snapshots, clears native receipts, and represents full
dependency history with a count and SHA-256 chain endpoint. State versions,
pose IDs, source commit cycles, receipt mappings, text status/fault reasons, and
the 256-bit dependency digest are evidence fields excluded from the live
algorithmic payload table. As with DSPB, effective/pending software snapshots
are not automatically two physical state banks.

## Speed evidence and Pareto use

A genuine NEW DEVELOPMENT v1 timing assay should preserve the frozen workload,
process, interpreter, dependency versions, CPU affinity/power policy, and
measurement method for all candidates. It should time candidate execution only
after the common execution input is already verified, while separately reporting
verification, receipt serialization/hashing, and output writing. At minimum it
should retain raw per-window observations and report:

- pose-commit time and event-query time separately, because DSPB and PLL move
  substantial work to low-rate pose edges while RG3 recomputes on event queries;
- counts of pose commits, queried events, warmup events, equal-time clusters,
  candidate attempts/uses, and each fallback route;
- end-to-end candidate-core time and the consistency decomposition
  `T_core = sum(pose-transition durations) + sum(cluster-query durations)`
  under the declared timer placement, without pretending one microbenchmark
  call represents a complete window;
- repeat count, order randomization/interleaving, warm/cold policy, clock used,
  and dispersion rather than only a best run.

No speed result exists in this document. Static operator invocations are not
timings, Python wall time is not hardware throughput, and neither may be
substituted for synthesis.

Selection should use explicit Pareto dimensions, not a combined cost index:

- preregistered functional quality/gates from the unchanged common assay;
- measured candidate-core event and pose timing with the receipts above;
- live state payload under one declared, accuracy-qualified precision;
- source-level expensive-kernel counts, kept separate from measured timing;
- implementation feasibility/accuracy holds, including the DSPB narrowed input
  domain and the absence of RTL/synthesis evidence for all three.

A candidate is dominated only when another is no worse on every admitted
dimension and strictly better on at least one, with uncertainty handled before
declaring dominance. If the Pareto frontier contains multiple candidates, the
comparison must report that frontier or preregister an application constraint
(for example a hard state ceiling or event-latency ceiling) before seeing the
results. It must not pick a winner by adding post-hoc weights, relaxing gates,
or normalizing dimensions against the observed candidates.

## What this document does not claim

- no area, power, frequency, energy, primitive multiplier count, RAM mapping,
  or technology-node estimate;
- no proof that binary32/fixed-point widths preserve the binary64 candidate
  behavior or the functional ranking;
- no speed result and no extrapolation from source line count;
- no legacy sealed-campaign equivalence for a new v1 runner;
- no winner, preferred candidate, combined score, or relaxed gate.
