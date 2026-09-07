# Scale240 storage-cost accounting

`cost.py` computes exact raw storage-bit lower bounds for a rectangular array of
leaf-local hybrid queues. It does not estimate cell area, die area, timing,
frequency, or power.

The selected overflow contract is one batch FIFO per leaf. One batch represents
one arrival clock and stores:

- one source-mask bit per leaf source;
- one aligned polarity-mask bit per leaf source; and
- one `TAG_W`-bit occurrence tag common to all active events in the batch.

For the default 4x4 leaf, these fields are `source_mask[15:0]`,
`polarity_mask[15:0]`, and the common tag. The tool reports the same allocated
storage under sparse worst case (one active event/batch) and dense best case
(16 active events/batch), rather than pretending a batch is one scalar event.

Example:

```bash
python3 -m benchmarks.redred_cluster2_scale240.cost \
  --primary-depth 2 --ov-depth 8 --tag-w 16
```

Sensor geometry is explicit and must tile exactly. The selected leaf contract is
fixed at 4x4; non-4x4 leaf dimensions fail closed:

```bash
python3 -m benchmarks.redred_cluster2_scale240.cost \
  --primary-depth 4 --ov-depth 16 --tag-w 32 \
  --sensor-width 32 --sensor-height 20 \
  --leaf-width 4 --leaf-height 4
```

The canonical primary field is `polarity=1`. Additional per-event primary
fields can be supplied by repeating `--primary-field NAME=BITS`; when this option
is used, `polarity=1` must be included explicitly. Fields common to an entire
overflow batch can be added with `--batch-common-field NAME=BITS`. The occurrence
tag is always controlled only by `--tag-w`.

The JSON status is `LEAF_STORAGE_ONLY_LOWER_BOUND`. Counts include primary
payload slots and occupancy counters, plus overflow batch payload, read/write
pointers, and occupancy count. They exclude arbitration/compaction logic,
output/aggregation storage, clocks/resets/scan, error protection, routing, and
all physical overhead. In particular, none of the output values is mapped or
placed-and-routed evidence.

The unit suite crosses primary depths `{2,4}`, `OV_DEPTH={2,4,8,16}`, and
`TAG_W={0,8,16,32}`, and also pins independent golden totals for the default
240x180/4x4 geometry.

Run it with:

```bash
python3 -m unittest discover -s tests/redred_cluster2_scale240 -p 'test_*.py' -v
```
