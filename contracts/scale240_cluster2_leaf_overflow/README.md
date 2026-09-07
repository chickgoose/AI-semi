# Cluster2 scale240 leaf overflow contract

Status: **normative architecture contract; implementation and full-scale
qualification are pending**

This contract freezes the storage unit used by each of the 2,700 4x4 leaves in
the 240x180 sensor. Each leaf has 16 sources, a private FIFO of exactly two
events per source, and one shared batch overflow FIFO. `OV_DEPTH` is the number
of overflow **batch entries**, not events. `TAG_W` is the occurrence-tag width.
Both parameters MUST be at least one.

The canonical machine-readable instance is `architecture.json`; its strict
Draft 2020-12 schema is `architecture.schema.json`.

```sh
python3 -B contracts/scale240_cluster2_leaf_overflow/validate_contract.py
python3 -B -m unittest tests/scale240_cluster2_leaf_overflow/test_contract_schema.py
```

## Event and batch representation

A private FIFO entry is `{polarity, occurrence_tag}`; source identity is its
FIFO index. The overflow and leaf-egress batch is:

```text
source_mask[15:0]
polarity_mask[15:0]
occurrence_tag[TAG_W-1:0]
```

`source_mask[s]` represents exactly one event for source `s`.
`polarity_mask[s]` is that event's polarity and MUST be zero when
`source_mask[s]` is zero. An occupied/valid batch MUST have nonzero
`source_mask`. Every set source shares the one `occurrence_tag`; different
tags MUST NOT be merged. A source can offer at most one occurrence per input
beat.

Tags are opaque payload. FIFO position, never numeric tag comparison, defines
order. Tag wrap and reuse are legal; a tag is not a globally unique event ID.
At runtime `occurrence_tag < 2**TAG_W` is required.

The occurrence input is a one-cycle, non-retryable batch. It exposes per-source
accept/drop results rather than an input `ready`. The leaf egress is an atomic
ready/valid batch interface. A malformed input batch fails closed, accepts and
drops no event, and sets `protocol_error_sticky`.

## Normative edge transition

Reset dominates the transition. Otherwise the following logical phases occur
in this exact order from one pre-edge snapshot; implementations may combine
logic only if the result is cycle-equivalent.

1. **Egress transfer and primary pop.** `pop_mask` is the held egress
   `source_mask` only when `out_valid && out_ready`; otherwise it is zero.
   One oldest private entry is removed for every set bit. A stall pops nothing
   and advances no selection/fairness state.
2. **Oldest-overflow promotion.** Only the pre-edge overflow head is eligible.
   After accounting for successful primary pops, form `promote_mask` from head
   sources having a free private slot. Append each selected head event's
   `{polarity, occurrence_tag}` to that source's private tail, then clear the
   selected source and polarity bits from the head. This is ownership movement,
   not a new acceptance or delivery. The overflow entry dequeues only when its
   residual `source_mask` is zero. Later entries never bypass a residual head;
   the resulting cross-source head-of-line blocking is intentional and must be
   measured.
3. **Conservative direct/spill classification.** Classify the current legal
   input against the **pre-edge** private occupancy and the OR of all pre-edge
   overflow source masks. A source is direct-primary exactly when its private
   occupancy is below two and it occurs in no overflow entry. Same-edge pop or
   promotion does not turn a pre-edge-full/overflowed source into a direct
   admission. Direct events append to private tails and store both polarity and
   tag. All other offered sources form `spill_candidates`.
4. **Atomic spill enqueue or drop.** If `spill_candidates` is nonzero and an
   overflow slot exists, enqueue exactly one tail batch with
   `source_mask=spill_candidates`, masked polarity, and the common input tag.
   A complete head dequeue in phase 2 may provide the slot for a same-edge
   dequeue/enqueue replacement. A partial head promotion does not. If no slot
   exists, drop the entire spill-candidate subset; partial spill acceptance is
   forbidden. Direct events from the same input beat remain accepted.
5. **Commit state and counters.** Apply all phase results atomically. A newly
   enqueued overflow tail cannot promote or reach egress on that edge.

Thus:

```text
accepted_primary_mask = direct_mask
accepted_spill_mask   = spill_candidates if spill enqueue commits, else 0
drop_mask             = spill_candidates if spill enqueue cannot commit, else 0
offered_source_mask   = accepted_primary_mask |
                        accepted_spill_mask | drop_mask
```

The three result masks are disjoint. No event already accepted into either
storage class may later be relabeled as a drop.

## Ordering and egress

For every source, delivery order MUST equal acceptance order. Private heads
precede later overflow events; overflow batches remain FIFO ordered; and a new
event cannot enter private storage while an older event for that source occurs
anywhere in overflow. Promotion always appends to the private tail.

An egress batch may combine private heads only when their occurrence tags are
equal. Its source bits identify the exact private heads selected and its
polarity bits come from those heads. Selection among eligible primary heads
MUST be drain-live under eventual downstream readiness, but this leaf contract
does not freeze a global hierarchy fairness policy.

An egress batch transfers atomically only on `out_valid && out_ready`. While
`out_valid && !out_ready`, `out_valid`, all three batch fields, selection state,
and the referenced private heads MUST remain stable. No primary pop, duplicate
offer, or fairness advance is allowed. A valid empty batch is illegal.

## Conservation and counters

Counters are per reset epoch and use the units stated below. They MUST not
silently wrap. A finite hardware counter may saturate only if it also sets
`counter_overflow_sticky`.

Required counters are:

- `offered_events`;
- `accepted_primary_events`, `accepted_spill_events`, and `accepted_events`;
- `dropped_overflow_full_events` and `dropped_batches`;
- `overflow_batches_enqueued` and `overflow_batches_dequeued`;
- `overflow_events_promoted`;
- `leaf_output_transferred_events`;
- `overflow_batch_high_water` and `overflow_event_high_water`; and
- `protocol_error_sticky` and `counter_overflow_sticky`.

For legal one-cycle input beats:

```text
offered_events = accepted_primary_events + accepted_spill_events
                 + dropped_overflow_full_events
accepted_events = accepted_primary_events + accepted_spill_events
accepted_events = leaf_output_transferred_events
                  + sum(primary occupancies)
                  + sum(popcount(overflow source_mask entries))
```

Promotion changes neither accepted nor delivered counts. An egress offer is a
view of still-owned private heads, so it is not an additional occupancy term.
At the full-system boundary, `leaf_output_transferred_events` is internal
traffic; only root handshakes count as delivered.

`OV_DEPTH` entries hold between `OV_DEPTH` and `16*OV_DEPTH` events depending
on masks. The upper number is not guaranteed for an arbitrary arrival pattern.
Raw overflow payload storage per leaf is
`OV_DEPTH * (32 + TAG_W)` bits, excluding pointers, residual-mask update logic,
counters, and ready/valid state.

## Reset and drain

Reset is a destructive flush. While reset is asserted, no occurrence is
accepted or dropped, egress valid is low, and private FIFOs, overflow entries
and pointers, held selection, scheduler state, and epoch counters clear. No
pre-reset event may appear after reset release.

The lossless operational sequence is quiesce, drain, then reset. Quiesce closes
the occurrence input without counting new offers or drops. With downstream
eventually ready, the leaf continues egress transfers and oldest-head
promotions. `drain_idle` is true only when every private FIFO is empty, overflow
batch occupancy is zero, and no held/pipeline egress transaction remains.
After drain, accepted equals leaf-output-transferred for the leaf, and the
system must separately prove accepted equals root-delivered.

Reset asserted before `drain_idle` cancels owned work and invalidates any
losslessness claim for that epoch. It MUST be reported as a reset-protocol
violation or an explicitly canceled epoch; canceled events are neither
delivery nor overflow drop.

## Claim boundary

This architecture guarantees exact-once movement only for events it accepts,
under legal reset and eventual downstream readiness. Finite overflow may drop
non-retryable input before acceptance.

This contract makes **no claim** of:

- full-scale or arbitrary-traffic losslessness;
- losslessness under sustained root overload or unbounded output stall;
- equivalence to private depth 4;
- unique identity from `occurrence_tag`;
- verified global fairness, independent output-lane stalls, CDC/RDC, PPA,
  Fmax, power, place-and-route, or signoff; or
- verification of the new tags, overflow, ready/valid, hierarchy, or 240x180
  implementation by the pinned 4x4 polarity-leaf evidence.

All overflow, tagging, masking, stall, counter, and drain logic is
synthesizable candidate logic and belongs inside the implementation/PPA
boundary. This contract does not alter or extend any submission authority.
