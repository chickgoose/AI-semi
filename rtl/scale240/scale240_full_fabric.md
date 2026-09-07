# Deterministic 240x180 full-fabric generator

`generate_scale240_full_fabric.py` emits a synthesizable static top named
`scale240_full_fabric_240x180`. The generated file is deliberately not
committed: at the fixed default it is nearly 10 MB, while the generator,
canonical manifest, and independent structural oracle are sufficient to
reproduce and verify its exact bytes.

Generate it outside the repository with:

```sh
python3 -B rtl/scale240/generate_scale240_full_fabric.py \
  --output /tmp/scale240_full_fabric_240x180.sv --print-sha256
```

Compile sources in this order:

1. `rtl/scale240/scale240_hybrid_overflow_leaf_4x4.sv`
2. `rtl/scale240/scale240_merge2.sv`
3. the generated `scale240_full_fabric_240x180.sv`

## Exact geometry and topology

Inputs and per-pixel outcomes are 43,200-bit global row-major vectors. For
pixel `(x,y)`, the generated static wiring is:

```text
global_pixel = y*240 + x
tile_id      = (y/4)*60 + (x/4)
local_source = (y%4)*4 + (x%4)
```

This covers exactly 60x45 = 2,700 leaves, with tile IDs `0..2699` and local
sources `0..15`. All leaves receive the common `occurrence_tag_i`, use
`ENABLE_STATS=0`, and use synchronous active-high `rst_i`.

Every child has two packet lanes. The default fan-in 8 merge therefore groups
four row-major children. For source node `c` and lane `k`, its unique parent is
`c/4` and its unique parent input is `2*(c%4)+k`. The hierarchy is:

| Merge level | Source nodes | Merge nodes | Active inputs | Zero-valid pads |
|---|---:|---:|---:|---:|
| 1 | 2,700 | 675 | 5,400 | 0 |
| 2 | 675 | 169 | 1,350 | 2 |
| 3 | 169 | 43 | 338 | 6 |
| 4 | 43 | 11 | 86 | 2 |
| 5 | 11 | 3 | 22 | 2 |
| 6/root | 3 | 1 | 6 | 2 |

The total is exactly 902 merge nodes, 7,202 active child-lane connections, and
14 inactive inputs. An inactive input has `valid=0` and an all-zero payload.
The root exposes exactly two independent ready/valid packet lanes.

Each `scale240_merge2` derives input ready only from its registered local FIFO
occupancy. It intentionally does not give a full FIFO same-edge pop credit.
Consequently, parent `in_ready` terminates at the immediately connected child
`out_ready`; root `out_ready_i` cannot form a combinational chain through the
six merge levels.

## Opaque packet format

`PACKET_WIDTH = TILE_ID_W + 4*TAG_W + 10` (150 bits at the defaults). From low
to high, fields are:

```text
[3:0]                         polarity mask
[7:4]                         column-valid mask
[9:8]                         local row
[TILE_ID_W+9:10]              linear global tile ID
[TILE_ID_W+10 + c*TAG_W +: TAG_W], c=0..3  per-column tags
```

The merge hierarchy treats this payload as opaque and never repacks it.

## Claim boundary

The deterministic generator, byte/hash reproduction, full pixel bijection,
edge exact-once structure, padding, instance inventory, root wiring, and
static no-ready-chain contract are structural PASS items.

Full-scale HDL elaboration/simulation, synthesis, CDC/RDC, clock/reset/tag
fanout implementation, timing, power, congestion and P&R remain HOLD. Local
round-robin arbiters are starvation-free, but the padded radix-4 hierarchy is
not globally rate-equal under saturation. Independent output FIFOs also do not
establish per-pixel retirement ordering across lanes. Reset flushes resident
state, so lossless reset requires quiescing arrivals and draining `idle_o`
before asserting `rst_i`. This artifact grants no submission authority and is
not a full 240x180 implementation GO.
