# Predictor screen-v1 technical decision note (2026-09-14)

## Decision boundary

The NEW DEVELOPMENT v1 screen identifies DSPB as the sole screen finalist and
screen leader. It does **not** select a final winner or hardware winner, and it
does **not** establish that continuous evaluation passed. The recorded baseline
disposition is `RETAIN_CAV_PENDING_FULL_STREAM`; `continuous_required` is true,
while both `final_winner` and `hardware_winner` are null.

This result is limited to the 108-window shapes development screen with
independent ground truth. The result explicitly says it is not the legacy
SCREEN108 campaign.

## Actual result evidence

- [screen-decision.json](/tmp/predictor-comparison-20260914/results/predictor-restart-20260914/screen-v1/screen-decision.json): group improvements, frozen screen checks, finalist status, baseline disposition, and null final/hardware winners.
- [scores.json](/tmp/predictor-comparison-20260914/results/predictor-restart-20260914/screen-v1/scores.json): 44,029-query aggregate errors and candidate-use counts.
- [run-receipt.json](/tmp/predictor-comparison-20260914/results/predictor-restart-20260914/screen-v1/run-receipt.json): `SCREEN_COMPLETE`, `PASS_WITH_FINALISTS`, DSPB screen leader, and null final/hardware winners.
- [pre-score-freeze.json](/tmp/predictor-comparison-20260914/results/predictor-restart-20260914/screen-v1/pre-score-freeze.json): selection configuration frozen before score use.
- [predictions.seal.json](/tmp/predictor-comparison-20260914/results/predictor-restart-20260914/screen-v1/replay/predictions.seal.json): `NEW_DEVELOPMENT_V1` replay identity and candidate configuration.
- [source-coverage.json](/tmp/predictor-comparison-20260914/results/predictor-restart-20260914/screen-v1/source-coverage.json): source scan and 108-window coverage evidence.

Percentages below are `predictor_vs_CAV * 100` from the actual JSON, rounded
to three decimals. Positive values reduce summed angular error relative to CAV.

| Model | OVERALL | LOW | MID | HIGH | Candidate used | Screen result |
|---|---:|---:|---:|---:|---:|---|
| DSPB | +2.819% | +0.229% | +4.699% | +2.387% | 2,095 / 44,029 = 4.758% | pass; sole screen finalist |
| RG3 | -11.143% | -7.996% | -7.882% | -13.208% | 37,792 / 44,029 = 85.834% | fail |
| SO3-PLL | -3.859% | -1.056% | -20.451% | +3.409% | 42,681 / 44,029 = 96.938% | fail |

DSPB's 4.758% candidate-use fraction is a route count, not a standalone
accuracy rate. The aggregate result includes exact common fallback behavior on
the other events. The observed screen improvement therefore supports the
selective DSPB policy on this development workload; it does not imply that
using DSPB geometry more often would improve the score.

## Functional decision versus payload estimate

The following state values come from the source-derived
[cost basis](predictor_cost_basis_20260914.md), not from RTL, synthesis, or
physical measurement. They assume 64 bits for each numeric component and
timestamp (`Q=T=64`), shared pose fields, one steady live state bank, and no
receipt/history storage. They are payload estimates only.

| Model | Live payload estimate only | Pose-update work | Per-event work | Screen implication |
|---|---:|---|---|---|
| RG3 | 968 bits | pose shift/store; no learned update | common CAV first, then two logs, three transports, and one exp/composition on a successful RG3 attempt | smallest estimated payload does not offset negative LOW/MID/HIGH and OVERALL screen effects |
| SO3-PLL | 1,285 bits | forecast, residual log, three transports, PI/lock update | one exp/composition when locked; otherwise common fallback | smaller estimate than DSPB and best aggregate HIGH result, but negative MID, LOW, and OVERALL fail the multi-bin screen |
| DSPB | 2,191 bits | four-expert scoring, credit/winner update, disagreement checks; heaviest pose-edge path of the three source models | selected expert uses one exp/composition; otherwise common fallback | only model positive in LOW, MID, HIGH, and OVERALL; advances to continuous evaluation despite larger estimated payload |

These estimates do not establish actual hardware state, area, power, timing,
energy, precision sufficiency, or implementation feasibility. Likewise, the
operator descriptions are source-level kernel inventories, not instantiated
hardware-unit counts.

## Why smaller state or HIGH-only gain did not advance

The screen is not a state-minimization or HIGH-only contest. Its frozen checks
require positive OVERALL, MID, and HIGH improvement plus the LOW floor before
ranking admitted candidates. Hardware-winner selection is explicitly disabled.

- RG3 has the smallest estimated live payload, but its -11.143% OVERALL result
  and negative result in every motion bin fail the functional admission checks.
- SO3-PLL has a smaller payload estimate than DSPB and its +3.409% HIGH result
  exceeds DSPB's +2.387% HIGH result. It nevertheless records -20.451% MID,
  -1.056% LOW, and -3.859% OVERALL, so it fails the preregistered multi-bin
  admission checks. Choosing it from HIGH alone would change the decision rule
  after observing results.
- DSPB is not preferred because of a fabricated cost score. It advances because
  it is the only candidate satisfying the frozen functional screen checks:
  +2.819% OVERALL, +4.699% MID, +2.387% HIGH, and +0.229% LOW.

## Current disposition

DSPB is the screen-v1 finalist for the required continuous full-stream stage.
CAV remains the retained baseline pending that stage. There is no final model
selection and no hardware winner. Payload estimates remain a separate
engineering tradeoff for later accuracy-qualified implementation work; they do
not override the frozen functional screen and must not be combined into an
invented PPA index.
