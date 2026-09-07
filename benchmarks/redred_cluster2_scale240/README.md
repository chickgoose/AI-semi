# Cluster2 scale workload and Python-oracle package

This package is candidate-neutral verification infrastructure for a selected
4x4 hybrid leaf study. It is **not** an RTL model, RTL simulation receipt, or
physical-scale result.

## Selected storage and ownership contract

Each 4x4 leaf has:

- sixteen source-local FIFO queues of depth two;
- one parameterized FIFO of shared overflow batches (`2/4/8/16` entries are
  exercised); and
- two ready/valid output holding lanes.

One internal overflow entry represents one arrival clock:

```text
{source_mask[15:0], polarity_mask[15:0], common_occurrence_tag}
```

Each active source bit is a separate accepted event. Only the FIFO head may
promote, but every head bit whose primary source has room may promote in the
same cycle; the remaining mask stays at the head. An entry is removed only
when its source mask becomes zero. Removal and tail insertion may occur in one
cycle. A full shared FIFO with no head removal drops the complete new spill
batch.

External leaf packets are intentionally a different format:

```text
{tile_id, local_row, col_mask[3:0], pol_mask[3:0],
 per_column_tag[0:3]}
```

Different active columns may carry different tags. Inactive tag and polarity
positions are canonical zero in this oracle. Tests reject any assumption that
an external packet has the internal batch's one-common-tag representation.

Cycle ownership is:

1. pre-existing held packets retire only on `lane_valid && lane_ready`;
2. an open lane loads its scheduled row, moving the selected primary heads into
   the holding register;
3. the oldest overflow head promotes into newly available primary slots; and
4. new occurrences enter primary only when they have direct credit and their
   source had no older overflow; otherwise they form that leaf's one spill
   batch for the clock.

Thus `[A,B]` in a full primary FIFO may become held `A` plus primary `[B,C]`
when an open lane loads on C's arrival edge. If older overflow exists, it takes
the released primary slot first and the new occurrence spills behind it.

Conservation includes every ownership location:

```text
generated = primary_accepted + shared_accepted + dropped
spilled = shared_accepted + dropped
primary_accepted + shared_accepted
  = retired + primary_resident + shared_resident + held_lane_resident
```

After bounded drain, accepted equals retired and every occupancy is zero.
Per-source accepted event IDs must retire in exact FIFO order. A held packet's
tile, row, masks, four tags, and event identities remain stable on every stalled
cycle.

## Candidate-neutral service and traffic

The oracle supplies a fixed exogenous row schedule: rows `(0,1)` and `(2,3)`
alternate by `(cycle + tile_id) & 1`. Lane 0 owns the first row and lane 1 the
second. This is a verification service opportunity, not a Cluster2 arbitration
claim and not a global topology.

`workloads.py` freezes four SplitMix64 seeds and provides:

- same-pixel retrigger;
- all-16-source simultaneous arrivals;
- stationary row hotspot;
- moving hotspot;
- multi-tile burst;
- a central-half sink stall; and
- sustained overload.

The 8x8 stage uses four leaves for 256 stimulus cycles. The topology-neutral
240x180 stage uses the same generator over a 60x45 leaf grid for 512 cycles and
touches only the workload's active leaves; it never allocates a dense
`43,200 x cycles` history. Receipts contain canonical event and cycle-count
hashes, explicit `topology_fields: []`, and `rtl_status: NOT_RUN`.

## Run

From the repository root:

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover \
  -s tests/redred_cluster2_scale240 -p 'test_*.py' -v
```

The tests first exhaust the existing coordinate map, then freeze both-geometry
workload hashes, exercise all seven 8x8 workloads across all four seeds, test
shared depths 2/4/8/16, run representative full-geometry oracle cases, and
directly check full+lane-load credit, partial/shared behavior, same-source
no-bypass, per-column tags, stall stability, overload loss, conservation,
ordering, and bounded drain.

Passing these tests supports only `PASS_PYTHON_ORACLE_NOT_RTL`. It cannot be
used as an RTL, hierarchy, timing, PPA, or 240x180 hardware PASS.
