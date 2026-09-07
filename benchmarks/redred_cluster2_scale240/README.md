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
It also rejects more than one occurrence for the same physical source in one
cycle because the leaf has exactly one `arrival_i[source]` bit.

### Comparison workload v2 and BURST migration

The comparison workload contract is
`redred.cluster2_scale240.comparison_workload/v2`. BURST v1 incorrectly treated
a source repetition count as 3 or 12 independent occurrences on one physical
input bit in one cycle. BURST v2 preserves the original event budget and the
source repetition counts without reducing or tuning offered traffic:

- each selected tile still contributes exactly 48 events per 32-cycle period;
- an even burst activates all 16 sources for three consecutive cycles;
- an odd burst activates nine sources for two cycles, six sources for three
  cycles, and one hot source for twelve cycles; and
- every `(cycle, tile, source)` is unique.

This changes timing and therefore admission/loss results. New results must not
be described as an improvement over v1: v1 was not representable at the leaf
ingress, so its loss counts are not a valid performance baseline. The event
counts remain 4,608 for 8x8 and 36,864 for 240x180.

The frozen BURST input hashes changed as follows. Seeds and tile/source
selection logic are unchanged; only legal temporal serialization changed.

| Geometry | Seed | v1 SHA-256 | v2 SHA-256 |
| --- | --- | --- | --- |
| 8x8 | `0000000000000000` | `4539e223ade8fce937042630831e319b85e00e2287d05aa9a5285cb364554961` | `c20588c885973f7859584d9f6cb2006b8ccbf9ff8d4fd58e743c13dcf8f12590` |
| 8x8 | `0123456789abcdef` | `dc601652890c66f27807d83c2b5e7b94e2e6c69bbf8937a0025afdf1909d3109` | `e41dbd6d940169fb744cba3a9d81804d1cad96b8068d7fb3363c567c2e773212` |
| 8x8 | `d1b54a32d192ed03` | `4eb60dae595bd60ea4ca83e83d63f5f23ea69c24302a7dd4f43698bca89ff4ab` | `dd2bbd210b790a56e87dfff9509c8f821aae720887a6ba3db13d4178a8322a96` |
| 8x8 | `fedcba9876543210` | `ab2286170b2a5c2686c507740cf15c9c69c59fb1204bcbde33792e6e840e0baa` | `46b6a1533a37a3ff6f7663fa86106c7eb8c18698c8b0bc4c0fb08c14edd17322` |
| 240x180 | `0000000000000000` | `bfc46d747106945c0bba942dbbc0436b6b24c91dd9352123ddb5be58f5a76e3a` | `c893fd96912ee0bea78889351139f0fcdb1115da447a75e8c096808d4fd9d8de` |
| 240x180 | `0123456789abcdef` | `94333635960b782d85c32a4ef3588aece51b0f28189f760dbcf4b31bff70707d` | `5e1b1fa794832a48aa1c6ae8bad756db63fd1dbe7e16298eb33ae8f47ba17729` |
| 240x180 | `d1b54a32d192ed03` | `968df6c3a6ff528d0d2e0038fec9826add13ba5322aaeabae8f49ef501d36ca8` | `647116573c8e037cac193610fe0ac108232578aee91b450de2ec2c7d2c9c3b08` |
| 240x180 | `fedcba9876543210` | `49a612185112de87c1364343cc85ec572f6d822578ab007172cd9752c8446b67` | `22c5239537c8dd0fee600614569469d17e937f0fc3889720f18d1abf529d529b` |

Because the input contract and result fields changed, per-configuration result
documents use `redred.cluster2_scale240.buffer_cycle_result/v3`, and the CLI
envelope uses `redred.cluster2_scale240.buffer_cycle_comparison/v2`.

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

## Production-bound mutation gate

The mutation campaign keeps its private transition model independent, but a
private-model kill is diagnostic only. Campaign PASS additionally requires the
same seven named semantic scenarios to pass through adapters that invoke both
merged production APIs directly:

- `buffer_model.run_cycle_model`; and
- `hybrid_oracle.run_oracle`.

The adapters use production-schedule traces and normalize admission decisions,
overflow batches, row payloads and per-column tags, retirement order, stall
evidence, and conservation. `hybrid_oracle` exposes held-lane samples directly;
for `buffer_model`, the held interval is derived from its retirement ledger and
its production run must also pass the model's internal stall-stability check.
The two production receipts must agree before any boundary mutation kill is
credited. Each exact existing mutant class must still fail its named independent
scenario, and the homologous fault must fail at each normalized production
behavior boundary, for sixteen required boundary kills. Replacing a mutant
with an inert same-named class, or raising a late production assertion, fails
the gate rather than receiving kill credit. A failure or exception from either
production callable makes the whole campaign fail even if all private mutants
are killed.

Run the authoritative Python mutation gate with:

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -B \
  tests/redred_cluster2_scale240/hybrid_mutation_harness.py --campaign
```

The two production APIs are whole-run functional models and have no reset
transition input. For `reset_loss_receipt`, the adapter therefore derives the
owned-event cancellation count at a declared invocation cutoff from the actual
production ledgers. This binds loss accounting at the public behavior boundary;
it is explicitly not evidence that either Python model or RTL executed reset.
Campaign receipts distinguish six direct scenarios plus one ledger-derived
reset scenario per backend, and fourteen normalized public-behavior kills plus
two reset-ledger-derived kills overall.
The gate remains Python model evidence only and does not claim RTL PASS.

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
