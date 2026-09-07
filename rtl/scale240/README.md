# Scale240 RTL components

## Shared batch-overflow primitive

`scale240_shared_batch_overflow.sv` is a synthesizable shared overflow FIFO for
the 16 source positions of one vector batch. It stores batch order rather than
creating 16 independent source queues. This makes source-local temporal order a
direct consequence of FIFO order: no event from a later batch is observable
until every remaining event in the current head batch has drained.

### Interface

The interface uses one `clk_i` domain and synchronous active-high `rst_i`.

| Signal | Direction | Width | Meaning |
|---|---|---:|---|
| `batch_valid_i` | input | 1 | enqueue offer |
| `batch_ready_o` | output | 1 | complete batch can be accepted this edge |
| `batch_mask_i` | input | 16 | one occurrence bit per source |
| `batch_polarity_i` | input | 16 | polarity bit corresponding to each source |
| `batch_tag_i` | input | `TAG_W` | common occurrence tag for the batch |
| `head_valid_o` | output | 1 | a nonempty head batch is observable |
| `head_ready_i` | input | 1 | qualify `head_drain_mask_i` on this edge |
| `head_drain_mask_i` | input | 16 | requested subset of the current head |
| `head_mask_o` | output | 16 | occurrences remaining in the oldest batch |
| `head_polarity_o` | output | 16 | polarity of remaining head occurrences |
| `head_tag_o` | output | `TAG_W` | common tag of the oldest batch |
| `drain_fire_mask_o` | output | 16 | exact head bits removed on this edge |
| `empty_o`, `full_o` | output | 1 each | occupancy boundary state |
| `occupancy_o` | output | `clog2(OV_DEPTH+1)` | resident nonempty batches |
| `enqueue_blocked_o` | output | 1 | valid enqueue currently held by full storage |
| `drain_protocol_error_o` | output | 1 | sticky invalid drain request diagnostic |

`TAG_W >= 1` and `OV_DEPTH >= 1`. `OV_DEPTH` need not be a power of two.

### Enqueue semantics

An input transfer occurs on a rising edge when:

```text
batch_valid_i && batch_ready_o
```

The producer must hold valid, mask, polarity, and tag stable while valid is high
and ready is low. A transferred nonzero mask consumes one FIFO slot. A
transferred zero mask is a legal no-op and consumes no slot, matching the
scale240 row-bitmap reference. Polarity bits outside the mask are ignored and
stored as zero.

When full, `batch_ready_o` is low unless the current head is completely drained
on that same edge. Thus a dequeue/enqueue replacement sustains one batch per
cycle without an artificial bubble, including `OV_DEPTH=1`. A blocked valid
enqueue is backpressure, not a drop; `enqueue_blocked_o` is diagnostic only.
An upstream source that cannot hold the offer must account for its own overrun.

### Partial head drain

When `head_valid_o && head_ready_i`, the primitive removes:

```text
drain_fire_mask_o = head_drain_mask_i & head_mask_o
```

A proper consumer requests a nonzero subset of `head_mask_o`. A partial subset
updates only the head mask and clears the corresponding polarity bits. Removing
the complete remaining mask pops the batch. A request containing absent bits,
or containing no current head bits, sets `drain_protocol_error_o`. Only the
intersection is ever removed, so a malformed request cannot corrupt another
source or a later batch. The sticky diagnostic clears only on reset.

While the head is not drained, its remaining mask, polarity, and tag do not
change. Tail enqueue cannot change the observable head. When empty, all head
payload outputs and `drain_fire_mask_o` are zero.

### Ordering and tag boundary

Each mask bit represents at most one occurrence in a batch. `batch_tag_i` is
common to all asserted sources. Sources with different occurrence tags must be
split into different batches (or use a wider, per-source-tag primitive). Since
only the oldest batch can drain, occurrences for any source preserve enqueue
batch order even when different masks are partially drained in different ways.

### Verification

Run:

```bash
tests/scale240_shared_batch_overflow/run_all.sh
```

The self-checking RTL test runs depths 1, 3, and 5. It exhausts all 65,536 enqueue
masks at depth 1, checks empty masks and polarity canonicalization, exercises
partial drain, invalid-drain containment, full replacement, simultaneous
dequeue/enqueue, and then uses a cycle-accurate reference queue under randomized
backpressure. The runner selects Xcelium or Icarus and performs a Yosys
synthesis/check pass when Yosys is present.

Before RTL simulation, `model_check.py` deterministically checks all 65,536
enqueue masks, every head mask and each of its set bits, full replacement, error
containment, and 50,000 cycles of per-source FIFO ordering. This model check is
not RTL qualification. If no HDL simulator is installed, `run_all.sh` prints
`HOLD_SIMULATOR` and exits with status 77 after the model check instead of
claiming an RTL pass. Set `SCALE240_SIMULATOR=xrun` on the integration server to
force the intended Xcelium run.
## Hybrid overflow leaf

`scale240_hybrid_overflow_leaf_4x4.sv` is a new implementation beside the
pinned polarity-v1 authority. It does not modify or replace
`rtl/aer_tx16_trad_rowcol_fovea_cluster2_steal_buf_polarity.v`.

### Interface contract

- `arrival_i[source]` is one occurrence per asserted source per rising edge;
  it is not a held request. All events on an edge share `occurrence_tag_i`.
- `accepted_o`, `primary_accept_o`, `overflow_accept_o`, and `overrun_o` are
  same-edge admission outcomes. `accepted_o | overrun_o == arrival_i`, and the
  sets are disjoint. `overrun_o` is a drop report, not backpressure or retry.
- Each output lane is an atomic ready/valid row bundle. A transfer consumes all
  columns selected by `laneN_col_mask_o`. Payload remains stable during stall.
- `laneN_tags_o[col*TAG_W +: TAG_W]` and
  `laneN_polarity_mask_o[col]` belong to that selected column. Unselected
  polarity and tag fields are zero.
- `TILE_ID` is static. A 60x45 wrapper sets
  `TILE_ID = tile_y*60 + tile_x` and can reconstruct
  `x=tile_x*4+col`, `y=tile_y*4+row`.
- Reset is synchronous and active high. It flushes all primary, overflow, and
  output-valid state. Exact-once system reset must therefore stop arrivals and
  wait for `idle_o` first.

### Queue policy

Each of 16 sources owns a two-entry `{tag,polarity}` FIFO. A same-cycle output
load/pop creates primary admission capacity, including when the old depth is
two. Events that cannot enter primary form one atomic shared overflow batch for
that edge. A batch stores a 16-bit source mask, 16-bit polarity mask, and one
common tag.

Only the head overflow batch replays. Every head source with primary capacity
replays on the edge, so a head can be consumed partially. Per-source overflow
counts prevent later direct arrivals from bypassing an older spilled event;
such arrivals join a later overflow batch or are explicitly dropped when no
batch slot is available.

### Optional statistics

`accepted_count_o`, `retired_count_o`, and `drop_count_o` are saturating
`STAT_W` counters. They are generated only with `ENABLE_STATS=1`; the default
is zero to avoid multiplying three debug counters across 2700 leaves.
`drop_seen_o` is always present and sticky until reset.

### Test

From the repository root:

```text
tests/scale240_overflow_leaf/run.sh
```

The runner uses Icarus, Verilator, or Xcelium when available and exits 77 with
an explicit SKIP otherwise. The self-checking test covers full-plus-pop,
16-source spill batching, partial replay, stable independent lane stalls,
shared-FIFO drops, reset flush, and source-local tag/polarity order.
