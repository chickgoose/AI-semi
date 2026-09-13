# Rotation predictor restart — development protocol v1

Date: 2026-09-14. Status: DESIGN FROZEN BEFORE NEW SCORES; source/cohort/executable binding pending.

## Scope and ownership

The user authorized actual implementation and comparison of RG3, DSPB and SO3-PLL, independently of AER scaling. The user directed separation of predictor improvement from quality filtering, emphasis on MID/HIGH motion, and checking motion-magnitude confounding and temporal continuity. Root selects the execution strategy and provisional ranking below; agents implement and independently verify. These decisions are not retroactively attributed to the user. No personal application or interview text belongs in team technical artifacts.

No new AER, C1/C2, RTL, PPA/P&R, pose estimation from images, depth/parallax, or worldmap architecture is authorized by this protocol. The output is a model-stage engineering recommendation or HOLD/STOP, not a contest result or physical implementation claim.

## Why restart

Baseline source is af2294a on dev/mcwtb-campaign-context-seal. The historical campaign failed before scoring due to adapter object retention; later isolation fixes exist. Rather than relaunch its full provenance stack, use a separately named, bounded development comparator with frozen candidate formulas and independently checked inputs. Never claim byte-equivalence to legacy SCREEN_PASS without evidence. Preserve old histories/results.

Previously discussed hypothetical numerical examples are NOT measurements, target values, cost models, acceptance thresholds, or training data. No winner is presumed. Existing defaults and guard thresholds remain fixed. Every attempt/failure is retained; any evidenced bug fix after scoring requires a new version and rerunning every affected candidate on the same cohort.

## Input and causal contract

- Locate the consumed shapes_rotation source and frozen NEW108 registry first. If unavailable, report missing evidence; do not silently substitute a cohort.
- Bind actual source hashes, calibration/convention, query IDs/times/order, source availability rules, all configs and implementation hashes before the first comparative score.
- Preserve the same query events and 50 ms chronological pre-roll/reset boundary per window for all candidates. Warm-up is not scored and state is not reset at query start.
- Every event uses only poses with measurement timestamp <= event timestamp and commit cycle < event decision cycle. Events precede same-edge pose publication; equal-time event batches share state.
- Candidate failure is explicit frozen-CAV fallback (then fresh ZOH/sensor-fixed as defined), not query deletion. Transform eligibility and differences from the legacy wrapper are stated explicitly.
- Predictions are serialized and hashed before oracle truth or retrospective motion labels are joined. Those fields do not enter candidate APIs.
- Float software implementation and supplied-pose approximation are disclosed. UZH rotation recordings are not evidence of perfectly fixed optical center.

## Metrics and interpretation

Keep two different numerical tasks separate:

1. Legacy-compatible reference-ray angular-loss metric, if fully reproduced: preserve its causal reference construction and report separately. It is not independent pose ground-truth error.
2. Independent geometric diagnostic: analytic synthetic orientation truth; for real data, explicitly labeled GT-bracket-interpolated orientation/world-ray angular error joined after prediction. This must not be labeled the legacy 4.56%/4.91% metric.

For either specified loss, define CAV-relative improvement I(P:A)=1-sum(loss_P)/sum(loss_A). SENSOR_FIXED-relative effect E(P:S)=1-sum(loss_P)/sum(loss_S) is separate. Zero/nonfinite denominators produce undefined/HOLD, not fabricated percentages. Include every common query including fallback. Report pooled and equal-window statistics, absolute error, strict-worse fraction and legacy tie-counting waste separately. An undefined stratum cannot pass a gate.

Report OVERALL, MID, HIGH, LOW and axis/sign strata using existing frozen offline label definitions when recoverable. If a replacement label scheme is necessary, version/freeze it before scoring and label the experiment NEW_DEVELOPMENT, not NEW108-equivalent.

## Selection rule (before observing new scores)

Baseline CAV remains a selectable outcome. Candidate eligibility requires all correctness/causality/deterministic replay checks, positive I(P:A) overall/MID/HIGH, LOW I(P:A)>=-0.0025, and sensor-relative waste no worse than CAV under the same declared convention. These reuse historical developmental gates, not organizer requirements.

The old phrase 'MID/HIGH improvement' did not define how to order competing strata. For this NEW development protocol use descending min(I_MID,I_HIGH) to avoid one stratum hiding the other, then descending pooled MID+HIGH improvement, then lower waste. Report the complete Pareto table, not just a rank. Numerical ties use an explicit tolerance in the executable config frozen before scores; unresolved ties remain ties, not a post-hoc weighting exercise.

At most two passing stateful finalists advance to continuous source replay and predeclared synthetic stop/reversal/dropout checks. Screening alone yields a screening leader, not a final winner. If stability criteria or data support remain unspecified, final recommendation stays HOLD. Full-stream evidence does not replace the screen denominator or rescue a failed screen.

Hardware comparisons list necessary state, operator counts, precision assumptions, latency/II feasibility and nonlinear operations separately. Python RSS and wall time are software execution metrics. No arbitrary combined cost index, synthesized area, power, energy or Fmax is inferred. If quality-vs-cost tradeoffs are incomparable without implementation evidence, preserve Pareto alternatives rather than assert an overall hardware winner.

### Executable freeze clarification, before real comparative scores

`benchmarks/redred_predictor_comparison_v1/selection.py` fixes absolute ranking tie tolerance to `1e-12`; this tolerance does not relax any accuracy gate. A tied tier crossing the two-finalist boundary is HOLD, not resolved by candidate name. Read-only independent Astra review found no selection/source-Q launch blocker.

Full-stream numeric criteria reuse section 5 of `docs/MC_WTB_PREDICTOR_STAGE12_CONTRACT_20260822.md`: zero correctness/unhandled numeric failures, lock/relock within 10 subsequent valid pose commits, operational fallback at most 10% after first lock on the clean stream, at most 10 consecutive clean pose intervals without valid candidate, pooled CAV-relative improvement strictly positive, and no 1-second block below -1%. A finite synthetic stability test is not a substitute for full-source evidence. Dynamic/boxes holdout and RTL remain outside this run.

Independent GT here means withheld future-bracket target, **not independent sensing**: the supplied past poses and interpolation target use the same UZH GT stream. SLERP assumes constant angular velocity between samples, so this measures causal extrapolation agreement with that interpolation target, not recovery of measured inter-sample acceleration. `sensor_fixed` is the identity-orientation ray: sensor-relative effect/waste depend on the dataset world-frame origin. That convention is frozen; CAV-relative ray errors are the primary invariant predictor comparison. Do not substitute these values for legacy 4.56%/4.91% results.

## Evidence and stopping rules

Before scoring: unit tests; same-edge/future-pose/reset/fallback/cluster tests; bounded-vs-native differential tests; source/query equality; independent oracle checks; output sealing and mutation rejection. Small subsets are smoke tests only. Full source runs are coordinated sequentially to stay within memory limits.

Retain source/config/protocol/output/result hashes, tool/runtime versions, full commands, timestamps, test counts, memory/time and every failed attempt. For each decision record: observation, alternative, selection criterion, evidence, actor, conclusion, limit. Publish actual negative outcomes. Missing source or inability to establish comparable semantics is HOLD, not winner-by-default.
