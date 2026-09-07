# Scale240 hybrid overflow leaf

`scale240_hybrid_overflow_leaf_4x4.sv` is a new implementation beside the
pinned polarity-v1 authority. It does not modify or replace
`rtl/aer_tx16_trad_rowcol_fovea_cluster2_steal_buf_polarity.v`.

## Interface contract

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

## Queue policy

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

## Optional statistics

`accepted_count_o`, `retired_count_o`, and `drop_count_o` are saturating
`STAT_W` counters. They are generated only with `ENABLE_STATS=1`; the default
is zero to avoid multiplying three debug counters across 2700 leaves.
`drop_seen_o` is always present and sticky until reset.

## Test

From the repository root:

```text
tests/scale240_overflow_leaf/run.sh
```

The runner uses Icarus, Verilator, or Xcelium when available and exits 77 with
an explicit SKIP otherwise. The self-checking test covers full-plus-pop,
16-source spill batching, partial replay, stable independent lane stalls,
shared-FIFO drops, reset flush, and source-local tag/polarity order.
