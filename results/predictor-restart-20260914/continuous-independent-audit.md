# a9 continuous-v1 final read-only audit

Status: PASS — the persisted outcome is a correctly bounded `FAIL_PREFIX`
service-gate counterexample.  No critical integrity issue was found.  It is not
a full-stream score, a numerical-instability finding, or a winner.

## Scope

- Evidence: `/home/chickgoose/projects/a1/results/predictor-restart-20260914/continuous-v1`
- Integrated source: `/tmp/predictor-comparison-20260914` at
  `d12cbafbf35b8751574bc7fe84ad6eb7124a4ea7`
- Read-only audit only: no source replay, truth access, score invocation, or
  code/result modification.

## Hash and test binding

- Recomputed every `run-receipt.json` artifact digest, the seal's self-digest,
  and the sealed hashes of `predictions.bin`, `poses.jsonl`, and the empty
  `seconds.jsonl`: all match.
- The freeze, seal, and current checkout have the same 148-file implementation
  hash map.  The current continuous protocol hash and frozen configuration also
  match their bindings.
- `continuous-tests-v1/correctness.json` hashes to the value frozen before the
  run and binds the same current implementation.  It reports 172 tests across
  15 suites, with 0 failures, 0 errors, and 0 skips; all six required continuous
  suites are present.
- The frozen screen receipt hash recomputes correctly.  Source hashes agree
  among the official pins, pre-run binding, and the campaign's before/after
  integrity receipt.  Per instruction, this audit did not rescan the full raw
  source.  `full_file_bytes_unchanged=true` authenticates unchanged source
  files; it does not claim model EOF.

## Independently reconstructed acquisition witness

All 11 persisted pose rows are valid, have consecutive native pose IDs 0--10,
bind candidate ID `DSPB-A4-E0E1E2E3-V1`, contain no native transition error,
and satisfy
`receipt.next_effective_cycle == state.effective_cycle == commit_cycle + 1`.
For every row, `receipt.next_selected_expert_id` and
`state.selected_expert_id` are both null, so no native DSPB bank lock was
published.

- Anchor: pose 0, timestamp 21,819,287 ns, commit cycle 3,356,814, effective
  cycle 3,356,815, valid-pose ordinal 1.
- Endpoint: pose 10, timestamp 71,818,484 ns, commit cycle 11,048,998,
  effective cycle 11,048,999.
- Recomputed wait: `11 - 1 = 10` subsequent valid commits without lock.

This exactly reproduces the sealed/decision witness for
`acquisition_reacquisition_exceeds_ten_subsequent_valid_commits`.  Under the
frozen rule, lock on the tenth subsequent commit would pass; remaining unlocked
after that commit fails.  The finding is a promotion service-gate failure only.
Both the seal and decision explicitly set `numerical_divergence_inferred=false`.
At the endpoint, the persisted native credit sample counts are E0/E1/E2/E3 =
4/5/1/0 against the frozen two-sample minimum for every expert, consistent with
the recorded `bank_untrained` readiness bottleneck.  This is not a claim of
numerical instability.

## Prefix and read-ahead boundary

- The binary prefix independently decodes to 1,379 records with consecutive
  event IDs 0--1378; its last serialized event is
  `(event_id=1378, timestamp_ns=71,732,001, decision_cycle=11,035,693)`.
- To merge the next pose, the producer read one additional event before the
  gate stopped serialization.  The seal discloses
  `producer_event_read_ahead_count=1` and
  `producer_last_observed_event=[71,845,000, 11,053,077, 1379]`.  That event is
  not counted among the 1,379 serialized predictions.
- The seal and decision consistently state `source_eof=false`,
  `source_coverage=null`, `producer_summary=null`,
  `full_stream_score_available=false`, and `winner_selected=false`.
  Expected full counts remain 23,126,288 events and 11,883 poses.  There is no
  score artifact, and the per-second file is empty because the prefix ends
  before one second.

Conclusion: retain CAV with no confirmed model-stage upgrade.  The exact108
screen result remains historical screen evidence, while this early operational
counterexample prevents DSPB continuous confirmation.  No final or hardware
winner is authorized.  There is no concrete evidence-integrity blocker before
durable final handoff; the semantic limitation above must remain attached to
the result.

## Commands/results

- `git -C /tmp/predictor-comparison-20260914 rev-parse HEAD`: `d12cbaf...`.
- Read-only Python hash/binding verifier: PASS for receipt artifacts, seal and
  payload hashes, current implementation/protocol/configuration, correctness
  receipt, and frozen screen receipt.
- Independent binary decoder (`<8sII` header, `<QQq9dBBBBq` records): PASS,
  1,379 serialized records.
- Independent pose/native-ID/effective-cycle witness reconstruction: PASS,
  exact anchor, endpoint, and ten-commit witness reproduced.
