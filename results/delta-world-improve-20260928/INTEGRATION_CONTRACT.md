# Head integration requirements before adoption

1. Causal use of a pose fitted from bin j requires the entire bin buffered until
   stop_j-1 has been observed, then actual compute/config/drain completion.
   Merely attaching available_after_ordinal to offline metadata is insufficient.
   Timestamp values are not calibrated hardware arrivals. Frozen full-graph
   TRAIN track ownership is retrospective; filtering edges by time does not
   automatically make feature extraction or validation ownership causal.
2. Existing map writer has up to four simultaneous, unbackpressured bank
   completions and a separate unmapped retirement path. A one-entry output mux
   would lose completions. Credit reservation / sufficient capture / explicit
   unordered uniquely tagged completion is necessary.
3. Existing payload tag x,y,t,p,slot can repeat and is NOT a unique event ID.
   New terminal-accounting contract needs unique ingress sequence/ordinal in
   verification and implementation as appropriate; no false duplicate inference
   from equal event payloads.
4. Original valid-only byte/cycle equivalence is a special configuration check,
   not a license to omit invalid events or reset cancellations from conservation.
   Distinguish accepted, queued, written, stale, invalid, out-of-range and aborted.
5. SO3 reference-plane homography requires bounded denominator and explicit
   mapping validity. Its coordinate error is separate from the pose pair metric.
   Existing global Q14 affine RTL cannot be silently treated as projective RTL.

These constraints come from independent frozen-code review during the new
campaign, not new external competition requirements. Root requires them in
integration even if an isolated producer declares PASS.

Final implementation boundary: v2/v3 conservatively admit only one event until
its terminal is consumed. This prevents simultaneous legal completions and
avoids needing a multi-event collector in this candidate; it does NOT implement
the concurrent collector required by item2 for a future higher-throughput path.
The terminal ABI now includes code5 for ordinal/span mismatch. V3 additionally
drains actual memory work before runtime reset and retains explicit abort IDs;
see CANDIDATE_SCOPE.md for memory assumptions and no-rollback semantics.
