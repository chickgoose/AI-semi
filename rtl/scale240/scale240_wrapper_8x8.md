# Stage-1 8x8 wrapper contract

`scale240_wrapper_8x8` is a bounded Stage-1 prototype. It instantiates four
`scale240_hybrid_overflow_leaf_4x4` leaves and connects their eight row-packet
lanes to one `scale240_merge2`. It is not a full 240x180 sensor top.

## Pixel and tile mapping

`arrival_i`, `polarity_i`, `accepted_o`, and `overrun_o` are 64-bit global
row-major vectors. Pixel `(x,y)`, where `0 <= x,y < 8`, is bit `y*8+x`.
Each leaf uses local source bit `local_y*4+local_x`.

| 8x8 region | Leaf index | Tile `(x,y)` | Global tile ID |
|---|---:|---:|---:|
| `x=0..3, y=0..3` | 0 | `(0,0)` | 0 |
| `x=4..7, y=0..3` | 1 | `(1,0)` | 1 |
| `x=0..3, y=4..7` | 2 | `(0,1)` | 60 |
| `x=4..7, y=4..7` | 3 | `(1,1)` | 61 |

These IDs preserve the 60x45 full-array convention
`tile_id = tile_y*60 + tile_x`; they are not compact prototype-only IDs.
All asserted pixels on one sensor edge share `occurrence_tag_i`, while
`polarity_i` remains per pixel. Outcomes are same-edge and per pixel:
`accepted_o | overrun_o == arrival_i`, with no overlap. An overrun is an
explicit drop and is not retried by this wrapper. This partition applies when
`rst_i` is low; arrivals must be quiesced while synchronous reset is asserted.

## Output packet

The two outputs are independently handshaken opaque ready/valid lanes. Packet
width is `TILE_ID_W + 4*TAG_W + 10` (150 bits at the defaults). From least to
most significant bit:

| Field | Bit range | Width |
|---|---|---:|
| `polarity_mask` | `[3:0]` | 4 |
| `column_mask` | `[7:4]` | 4 |
| `local_row` | `[9:8]` | 2 |
| `tile_id` | `[TILE_ID_W+9:10]` | `TILE_ID_W` |
| `tags` | `[PACKET_WIDTH-1:TILE_ID_W+10]` | `4*TAG_W` |

For column `c`, packet bits `[(TILE_ID_W+10)+(c*TAG_W)+:TAG_W]` and
`polarity_mask[c]` describe that column when `column_mask[c]` is set.
Unselected polarity and tag fields are zero. Keeping the masks, row, and tile
ID in the low `TILE_ID_W+10` bits preserves the untagged row-bundle prefix;
per-column tags widen it at the MSB side. Global coordinates reconstruct as:

```text
tile_y = tile_id / 60
tile_x = tile_id % 60
global_x = tile_x*4 + column
global_y = tile_y*4 + local_row
```

The merge FIFO owns a packet after its leaf-lane handshake, so output payload
and valid remain stable under stall. A full merge FIFO intentionally does not
grant same-edge input credit merely because its output will pop; this avoids a
downstream-ready combinational chain and costs one recovery cycle after a full
stall.

Occurrence tags may wrap or be reused; they are transported metadata, not a
globally unique event identity or a sufficient reordering key.

The two output lanes handshake independently and may reorder row packets. In
particular, a pixel can appear in different leaf lanes over time, after which
asymmetric root stalls may retire a newer occurrence before an older one.
Conservation and stable payload are in scope; end-to-end per-pixel retirement
order is **HOLD** unless a downstream reorder/sequence mechanism or a coupled
two-lane acceptance contract is added.

## Reset and scope

`rst_i` is synchronous and active high throughout the wrapper, leaves, and
merge. Reset flushes accepted-but-not-retired work; conservation is therefore
defined within a reset epoch. `idle_o` is high only when arrivals are zero, all
four leaves are empty, and both merge FIFOs are empty; quiesce arrivals and wait
for `idle_o` before a lossless reset. The wrapper explicitly instantiates every
leaf with `ENABLE_STATS=0`. No reset inverter/synchronizer wrapper is required.

The dedicated compile/synthesis entry is
`rtl/scale240/scale240_wrapper_8x8.f`; the pre-existing `scale240.f` remains a
component filelist and intentionally was not modified by this isolated task.
Tile placement is fixed to the sensor's top-left 8x8 pixels. Reuse at another
location requires separately reviewed base tile-coordinate parameters; adding
an integer offset alone is unsafe across 60-tile row boundaries.

## Stage-1 PASS/HOLD boundary

| Item | Status |
|---|---|
| Python structural mapping, IDs, packing offsets, filelist closure | PASS |
| RTL compile/simulation, stalls, reset, outcomes, conservation | Requires HDL run |
| Per-pixel retirement order under independent output stalls | HOLD |
| Arbitrary sustained input without explicit overrun | HOLD / impossible with finite storage |
| Full 240x180 integration, CDC/reset tree, synthesis/P&R/signoff | HOLD |

This prototype does not alter submission authority and does not establish a
full-array functional, timing, area, congestion, power, or P&R GO.
