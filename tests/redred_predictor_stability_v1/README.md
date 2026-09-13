# Predictor stability v1: frozen synthetic contract

This is a small, independent **NEW DEVELOPMENT** mechanism test.  It does not
consume UZH data, compute accuracy scores, tune any predictor, reproduce the
legacy sealed campaign, or select a winner.

The analytic stop, reversal, and 28 ms dropout ledgers and all gates are
immutable module-level values in `test_stability.py`.  They are declared before
any predictor is executed.  The tests instantiate the frozen RG3, DSPB, and
SO3-PLL defaults from `af2294a` without parameter overrides.

The predeclared hard checks are:

1. every input event produces one decision for every predictor;
2. every non-bypass quaternion is finite and unit norm within `1e-9`;
3. cited pose measurement times are no later than the event and cited commit
   cycles are strictly before its decision edge;
4. a candidate fallback is exactly the frozen current-CAV/ZOH/sensor-fixed
   result and never removes the event;
5. equal-edge dropout publication remains invisible until the following edge;
6. SO3-PLL initial acquisition and recovery from each observed `unlock_reset`
   occur within at most 10 subsequent accepted valid pose commits.

The ten-commit bound comes from
`docs/MC_WTB_PREDICTOR_STAGE12_CONTRACT_20260822.md`, which requires “initial
lock and post-fault relock within 10 subsequent valid pose commits” during
full-stream stability.  This suite checks the literal bound only for SO3-PLL:

- RG3 has no persistent lock state or relock operation.  A successful RG3
  attempt after enough causal poses is candidate availability, not “lock.”
- DSPB has a `selected_expert_id` and a diagnostic `lock_reason`, but the
  historical contract does not define those as equivalent to PLL lock/relock.
  This suite therefore checks DSPB causality, finite output, exact fallback,
  and conservation, but does not fabricate a ten-commit lock receipt.
- Real clean-stream fallback percentages, consecutive-interval limits, and
  block accuracy gates are unsupported here because they require the frozen
  full source and post-seal scoring.  Synthetic behavior cannot satisfy or
  waive those meanings.

The older real-candidate fixtures are read as historical guidance only.  The
new ledgers and assertions do not reuse their harness as an oracle.

