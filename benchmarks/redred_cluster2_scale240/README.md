# Scale-240 candidate-neutral buffer model

This standard-library-only reference compares source-local depth 2, source-local
depth 4, and source-local depth 2 with a per-4x4-leaf batch-overflow FIFO. It is
a deterministic cycle model, not RTL, an arbiter proposal, or physical evidence.

The hybrid configuration is `D2_BATCH` and requires `ov_depth` of 2, 4, 8, or
16 **batch entries**. It is not a scalar shared-event pool. A leaf creates at
most one overflow batch per arrival cycle. One batch contains:

```text
source_mask[15:0], polarity_mask[15:0], one common tag
```

Each source has at most one event in a batch. Batches retain FIFO order. Only
the head batch can promote, possibly partially, and a source with older batched
data cannot be bypassed by a newer arrival.

The workload input models one common tag per leaf arrival cycle. Mixed tags in
one leaf/cycle are rejected because they cannot form the selected batch format.

## Cycle boundary

Each leaf has two output holding lanes. At a cycle edge:

1. a held packet retires externally only when `lane_valid && lane_ready`;
2. an empty or retiring lane may load the current scheduled primary row;
3. the resulting primary slots first accept eligible entries from the oldest
   overflow batch; and
4. new arrivals use remaining direct-primary credit, otherwise forming the
   cycle's single overflow batch or recording a precise loss cause.

Thus a full primary `[A,B]` that loads `A` into an open holding lane can accept
new `C` directly as `[B,C]` when that source has no older overflow. A stalled
lane owns its events and keeps its complete packet stable. Conservation counts
primary queues, overflow batches, and held-lane events.

The internal batch is distinct from the external row packet. A retired row
packet is:

```text
tile, row, col_mask, pol_mask, per-column tags[4*TAG_W]
```

Columns in one packet may have different tags because their events may have
entered the leaf in different cycles. Unselected column tags and polarity bits
are canonical zero.

## Sparse execution and JSON metrics

Workloads are streamed in event-ID order. The model allocates state only for
nonempty leaves, stores latency as a histogram, and omits event/packet ledgers
unless `capture_ledgers=True`. This covers 8x8 and 240x180 without allocating a
dense sensor-by-cycle history.

Example comparison across depth 2, depth 4, and all four batch depths:

```text
python3 -m benchmarks.redred_cluster2_scale240.run_model \
  --geometry 8x8 --workload SAME_PIXEL_RETRIGGER --seed 0x1234 --variant all
```

The canonical JSON reports generated, accepted, locally accepted, spilled,
dropped, externally retired, latency quantiles, occupancy high-water marks,
batch activity, lane activity, and loss causes. Every result explicitly reports
`rtl_status=NOT_EVALUATED` and `physical_status=NOT_EVALUATED`.
