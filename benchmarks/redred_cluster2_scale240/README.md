# Scale-240 reference tools

The independent corrected-semantics verification oracle intentionally uses a
separate workload implementation; see `ORACLE_README.md`. Keeping it distinct
from the candidate comparison model prevents the implementation and its oracle
from sharing the same workload logic by accident.

## Storage-cost accounting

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
## Candidate-neutral buffer model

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

## Deterministic merge-topology plan

`topology.py` emits a machine-readable connectivity plan for the exact
240x180 sensor: 60x45 row-major 4x4 leaves, two streams per leaf, and a fixed
eight-input `scale240_merge2` hierarchy. Every node exposes all eight ports;
tail groups use explicit inactive ports with the wiring contract
`valid=0,payload=0`. A twelve-input hierarchy is available only when selected
explicitly with `--input-count 12`.

```bash
python3 -m benchmarks.redred_cluster2_scale240.topology \
  --input-count 8 --payload-width 22 \
  --output /tmp/scale240-topology.json
```

The ordering is deterministic row-major stream chunking, not a claim that each
merge group is a rectangular spatial tile. The manifest enumerates every leaf,
pixel, lane stream, merge port, inactive pad, node output, and leaf-lane node
ancestry. Since `scale240_merge2` dynamically chooses either output lane, the
unique path is a chain of merge nodes ending at the root lane pair; it is not a
static promise that a leaf always exits on one particular root lane.

Raw state accounting follows the declarations in `scale240_merge2`: four
payload words, eight FIFO pointer/count bits, and one round-robin pointer per
node. It excludes leaf storage, assertion-only history, combinational logic,
wiring, and physical overhead. These counts are raw source-declaration bits,
not synthesized, mapped, placed-and-routed, timing, frequency, power, or PPA
evidence. The manifest is topology/wiring metadata only and is not a complete
RTL integration or RTL pass.

The default payload width of 22 is the merge primitive's minimum untagged row
bundle. If the current leaf's four per-column tags are carried with its default
12-bit tile ID, the caller must explicitly use `PAYLOAD_WIDTH=22+4*TAG_W`; the
planner keeps this width parameterized and does not silently discard tag bits.

Run the topology tests with:

```bash
python3 -m unittest discover -s tests/scale240_topology -p 'test_*.py' -v
```
