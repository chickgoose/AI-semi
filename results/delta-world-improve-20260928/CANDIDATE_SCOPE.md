# Source-bundle and adoption boundaries

`prepare_candidate.py` assembles `candidate_v2` from unchanged frozen vendor RTL,
the measured two-entry FIFO map top, and the tested disposition wrapper. This is
an optional integration candidate, not a replacement of the production baseline.

Two distinct tops:

- `closure_global_target`: original 2048×1024 logic-only target with FIFO. This is
  the top used for Genus/Innovus comparison. External SRAM, pad integration and
  the disposition wrapper are **not** included in those PPA numbers.
- `disposition_map_top_v2`: explicit-invalid/ordinal-span/readiness wrapper over
  that FIFO core. Tested on 1,030 actual source samples plus adversarial cases.
  Its correctness-first single-outstanding policy reduces concurrency. The full
  wrapper has not been physically qualified. No timing claim transfers from the
  smaller core automatically.

## Event / pose contract

BEGIN snapshots coefficients, immutable packet ID, source `[start,stop)` and
dependency ordinal. Publish requires accepted observed-prefix and matching
pose-ready handshakes. Residency commits only on the loader's publication pulse.
Source ordinal is immutable, and pose spans on slot reuse must be disjoint.
Same-span pose revisions need full event packet/generation binding; unsupported
revisions must be rejected upstream, not aliased onto a one-bit slot.

Terminal codes: 0 updated/equal-merged, 1 invalid pose, 2 nonresident slot,
3 core range/unmapped, 4 stale (no write), 5 ordinal/span mismatch (no access).
Code 5 is a new ABI extension, not silently interpreted by the old0–4 checker.
Always account accepted = terminal + reset-aborted + still-pending.

The observation producer must certify a contiguous observed prefix. Hardware
barriers cannot prove truthfulness of a host watermark or causal feature
generation. Full-graph feature TRAIN assignment is retrospective; the offline
recording results are not an end-to-end online estimator.

## Reset and memory

Bare v2 `rst` assumes external memory quiesced/cancelled. Resetting the core and
immediately opening a new read can misassociate a late old response. That failure
was reproduced, not waived. Separate `candidate_v3` adds a tested warm-reset
fence and full outer top: block new input/read offers, retain stalled old offers,
finish admitted memory operations through writer completion, then reset/reopen.
Root reran all1,030 saved real rows, nine adversarial admissions, and the real
frontend delayed-response/reset counterexample successfully. See
`final_replay_fifo/receipt.json` and `final_replay_no_fifo/receipt.json`.
`candidate_v3_no_fifo` has the same safety wrapper over the original no-FIFO
core, with a separate source manifest. Both variants pass the saved functional
workloads; no physical core result qualifies either full wrapper. This is not full-source replay or physical
qualification of the larger wrapper. Do not use unfenced v2 for runtime reset.

V3 top is `reset_safe_disposition_map_top`: `cold_reset` is only for externally
quiesced startup/recovery; `reset_request` is the runtime operation. Upstream
must consume retained aborts via ready/valid. Abort is not rollback: an event
whose write already committed but whose terminal was unconsumed can be aborted.
Memory must deliver exactly one response per accepted read and guarantee
read-after-write visibility after accepted writes. A stuck controller may keep
reset fenced indefinitely; no fabricated timeout completion is allowed.

Quantized arithmetic, event conservation, geometric accuracy, and physical
closure are separate qualification gates. Improved proxy geometry remains HOLD
until its numerical/evaluation limitations are resolved; source packaging does
not promote it. Frozen rigid remains the diagnostic geometry reference.
