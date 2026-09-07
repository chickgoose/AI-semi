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

## Internal event and overflow-batch representation

A private FIFO entry is `{polarity, occurrence_tag}`; source identity is its
FIFO index. The internal overflow batch is:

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

The occurrence input uses the same common-tag batch shape and is a one-cycle,
non-retryable offer. It exposes per-source accept/drop results rather than an
input `ready`. A malformed input batch fails closed, accepts and drops no event,
and sets `protocol_error_sticky`.

## External two-lane leaf egress

Internal overflow batches are never exposed as leaf output packets. Each of the
two independent output holding lanes owns a row packet after `lane_load`:

```text
tile[11:0]                 // linear leaf ID 0..2699
row[1:0]                   // local row 0..3
col_mask[3:0]
pol_mask[3:0]
tags[4*TAG_W-1:0]          // one tag field per local column
```

For set `col_mask[c]`, `pol_mask[c]` and
`tags[c*TAG_W +: TAG_W]` are that column event's payload. Unselected polarity
and tag fields MUST be zero. Different selected columns MAY have different
tags; requiring a common external tag or conflating the internal and external
formats is forbidden. `tile = leaf_y*60 + leaf_x`.

## Normative edge transition

Reset dominates the transition. Otherwise the following logical phases occur
in this exact order from one pre-edge snapshot; implementations may combine
logic only if the result is cycle-equivalent.

1. **External lane retirement.** For each lane, a row packet retires only on
   `lane_valid && lane_ready`. Retirement releases that holding lane; it does
   not pop a primary FIFO because the lane already owns its events.
2. **Primary-to-lane load.** A lane is open when it is invalid or its old packet
   retires in phase 1. `lane_load` may move selected pre-edge primary heads from
   one local row into an open lane. It removes those events from their primary
   heads and makes the holding lane their sole owner. A newly promoted or
   arriving event cannot load on the same edge. A closed/stalled lane loads
   nothing and advances no selection/fairness state.
3. **Oldest-overflow promotion.** Only the pre-edge overflow head is eligible.
   After accounting for primary slots freed by `lane_load`, form `promote_mask`
   from head sources having a free private slot. Append each selected head event's
   `{polarity, occurrence_tag}` to that source's private tail, then clear the
   selected source and polarity bits from the head. This is ownership movement,
   not a new acceptance or delivery. The overflow entry dequeues only when its
   residual `source_mask` is zero. Later entries never bypass a residual head;
   the resulting cross-source head-of-line blocking is intentional and must be
   measured.
4. **Direct/spill classification.** A source with no pre-edge older overflow is
   direct-primary when a private slot exists after phases 2 and 3. Thus
   `lane_load` supplies same-edge direct credit: with private `[A,B]`, loading A
   into an open lane and accepting new C leaves private `[B,C]`. A source that
   occurs anywhere in pre-edge overflow is never direct on this edge: its
   oldest eligible overflow event promotes first and the new occurrence spills
   behind all older overflow. Direct events append to private tails and store
   polarity and tag. All other offered sources form `spill_candidates`.
5. **Atomic spill enqueue or drop.** If `spill_candidates` is nonzero and an
   overflow slot exists, enqueue exactly one tail batch with
   `source_mask=spill_candidates`, masked polarity, and the common input tag.
   A complete head dequeue in phase 2 may provide the slot for a same-edge
   dequeue/enqueue replacement. A partial head promotion does not. If no slot
   exists, drop the entire spill-candidate subset; partial spill acceptance is
   forbidden. Direct events from the same input beat remain accepted.
6. **Commit state and counters.** Apply all phase results atomically. A newly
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

## Ordering and egress holding

For every source, delivery order MUST equal acceptance order. Private heads
precede later overflow events; overflow batches remain FIFO ordered; and a new
event cannot enter private storage while an older event for that source occurs
anywhere in overflow. Promotion always appends to the private tail.

A `lane_load` may combine selected primary heads only from one local row. It
copies each head's polarity and tag into the corresponding column fields; tag
equality is not required. A source may load into at most one lane on an edge.
Any source already present in a valid holding lane is ineligible for another
`lane_load` until that older held event retires.
Selection among eligible primary heads MUST be drain-live under eventual
downstream readiness, but this leaf contract does not freeze a global hierarchy
fairness policy.

After `lane_load`, the holding lane—not the primary FIFO—owns those events.
While `lane_valid && !lane_ready`, valid, tile, row, both masks, every
per-column tag, and lane selection state MUST remain stable. No retirement,
overwrite, duplicate load, or fairness advance is allowed. A valid empty row
packet is illegal. An open lane may retire its old packet and load a new packet
on the same edge; the old packet is the retired one.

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
- `output_lane_loaded_events` and `leaf_egress_retired_events`;
- `overflow_batch_high_water`, `overflow_event_high_water`, and
  `held_lane_high_water_events`; and
- `protocol_error_sticky` and `counter_overflow_sticky`.

For legal one-cycle input beats:

```text
offered_events = accepted_primary_events + accepted_spill_events
                 + dropped_overflow_full_events
accepted_events = accepted_primary_events + accepted_spill_events
accepted_events = leaf_egress_retired_events
                  + sum(primary occupancies)
                  + sum(popcount(overflow source_mask entries))
                  + sum(popcount(held lane col_mask values))
```

Promotion and lane load change neither accepted nor delivered counts. Lane load
moves ownership from primary storage into holding storage. At the full-system
boundary, `leaf_egress_retired_events` is internal traffic; only root
handshakes count as delivered.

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
batch occupancy is zero, and both holding lanes plus any pipeline egress state
are empty. After drain, accepted equals leaf-egress-retired for the leaf, and the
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
