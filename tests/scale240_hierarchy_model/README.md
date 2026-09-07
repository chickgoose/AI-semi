# scale240 bounded-hierarchy Python model

This directory contains an independent atomic-edge model of the actual
`scale240_merge2` hierarchy. It consumes the public leaf row-packet contract
and the public topology manifest; it does not call `buffer_model` or
`hybrid_oracle` transition functions.

Each modeled merge node has a selectable fan-in of 8 or 12, two independent
depth-two output FIFOs, deterministic cyclic round-robin admission, and at
most two input handshakes per edge. Input credit is derived only from
registered pre-edge FIFO occupancy. A same-edge downstream pop from a full
lane does not create combinational upstream credit. Ready propagates
independently through the two output lanes at every hierarchy level.

Two exact shapes are covered:

- a spatial 8x8 wrapper containing four 4x4 leaves and one root, with four
  inactive suffix ports when fan-in 12 is selected;
- the 240x180 fan-in-8 topology emitted by `topology.py`: 5,400 leaf streams,
  six stages, and 902 merge nodes; and
- the 240x180 fan-in-12 topology emitted by `topology.py`: 5,400 leaf streams,
  five stages, and 542 merge nodes.

The full-scale scenario activates only 32 spatially spread leaf streams. Root
stalls are long enough to propagate backpressure to those leaves. Verification
metadata supplies unique packet and event identities outside the opaque wire
payload, allowing exact conservation and duplication checks without treating
occurrence tags as unique IDs.

The receipt reports conservation, maximum aggregate and per-node occupancy for
every merge level, and an independent FIFO-order check for every physical
ready/valid stream. The two root lanes are independent handshakes, so the model
does not invent a total delivery order across them. It separately reports
origin-stream sequence inversions caused by asymmetric lane stalls; this does
not weaken exact packet/event ownership or payload-integrity checks.

Run the unit tests and all four deterministic configurations with:

```text
tests/scale240_hierarchy_model/run_all.sh
```

Run the JSON CLI directly with:

```text
python3 -B -m tests.scale240_hierarchy_model.run_model \
  --geometry all --fan-in all
```

`--fan-in 8` and `--fan-in 12` run either configuration independently. The
default `--fan-in all` receipt runs both. Combined with `--geometry all`, the
deterministic suite emits four scenario receipts.

The result status is `PYTHON_REFERENCE_MODEL_PASS`, with
`rtl_status=NOT_EVALUATED` and `physical_status=NOT_EVALUATED`. This is a
reference-model result only: it is not RTL compilation, RTL simulation,
equivalence, synthesis, timing, power, or PPA evidence.

## Finite production-leaf boundary

`integrated_8x8_model.py` closes the intentionally separate hierarchy model's
pre-leaf ownership gap for the small 8x8 shape. Four production-policy leaves
feed the eight inputs of the fan-in-8 root. Each leaf has 16 depth-two primary
source FIFOs, a parameterized finite shared batch-overflow FIFO, and two held
row-packet lanes. There is no queue in front of a leaf.

An input bit is a one-cycle occurrence, not a ready/valid request. On its edge
the occurrence is classified exactly once as primary accepted, overflow
accepted, or overrun dropped. It is never retried when the leaf is full. Leaf
lane valid and payload remain stable until the root advertises ready; the root
still derives input credit from registered pre-edge FIFO occupancy.

The integrated model checks event ownership every cycle using
`generated = root-retired + overrun-dropped + resident`. It also compares the
shared batches against an independently updated per-source overflow-residency
counter, checks polarity/tag/coordinate integrity at packetization, and checks
stable held payloads at both the leaf and root boundaries. The finite leaf
event bound is `16*2 + 16*OV_DEPTH + 2*4`.

The deterministic integrated suite contains a 64-cycle all-source overload
while both root lanes are stalled, an asymmetric independent-lane stall run,
and a directed depth-one partial-overflow-head case proving that a full shared
FIFO drops a simultaneous new occurrence batch rather than overwriting its
resident tail. Run its JSON receipt directly with:

```text
python3 -B -m tests.scale240_hierarchy_model.run_integrated_8x8 \
  --output /tmp/scale240-integrated-8x8-report.json
```

Its status is `PYTHON_INTEGRATED_REFERENCE_MODEL_PASS`, explicitly scoped as
`PYTHON_INTEGRATED_REFERENCE_MODEL_ONLY`; RTL and physical statuses remain
`NOT_EVALUATED`.

## Exact 240x180 finite hierarchy

`integrated_scale240_model.py` generalizes the finite occurrence boundary to
the exact fan-in-8 manifest: 2,700 logical finite leaves, 5,400 leaf lanes,
and 902 merge nodes across levels `[675,169,43,11,3,1]`. The inactive padding
ports per level are `[0,2,6,2,2,2]`.

Reset-state leaves and merge nodes consume no Python object state. A leaf or
node is materialized only after traffic reaches it, while its logical ports
and route still come from the complete topology. Touched state is retained so
round-robin history remains exact. There is no pre-leaf queue, workload
schedule, generated-event history, or retired-event history. Identity maps
contain only currently resident events and packets, so the data-plane oracle
is bounded by finite leaf and merge capacity rather than stimulus duration.

Four streaming deterministic workloads are included:

- `boundary`: sensor corners and tile-row boundaries;
- `padding`: the final tile's path through every padded last node;
- `hotspot`: 32 contiguous central leaves under asymmetric root stalls; and
- `sustained_overload`: all 16 sources on 64 spatially spread leaves while
  both root lanes are stalled throughout the 64-cycle stimulus.

Every receipt reports exact accepted and overrun counts by loss cause,
per-level logical capacity and maximum occupancy, materialized state, padding
coverage, independent root-lane retirement, event/packet latency, propagated
backpressure, and final conservation. Run it directly with:

```text
python3 -B -m tests.scale240_hierarchy_model.run_integrated_scale240 \
  --output /tmp/scale240-integrated-full-report.json
```

This remains a Python reference result. It does not parse UZH input and does
not compile, simulate, or modify production RTL or adapters.
