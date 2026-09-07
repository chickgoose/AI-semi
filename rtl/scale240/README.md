# Scale-240 bounded-fan-in merge node

`scale240_merge2` is a synthesizable ready/valid aggregation primitive for an
opaque packet. It accepts a parameterized number of input streams and feeds two
independently backpressured output lanes.

The supported parameter range is `1 <= INPUT_COUNT <= 12` and
`PAYLOAD_WIDTH >= 1`. The default input count of eight is the 8x8 prototype's
four leaves times two row-packet lanes. The default 22-bit packet is the
minimum Stage-0 row bundle: six tile-X bits, six tile-Y bits, two local-row
bits, four column-mask bits, and four polarity-mask bits. The logic remains
opaque to those fields and may be widened for timestamp or integrity metadata.

An input producer must hold `in_valid_i` and its payload stable until
`in_valid_i && in_ready_o`. `in_ready_o` is grant-qualified: it is asserted
only for inputs selected for storage on that edge. Total internal capacity is
four packets, two per output lane.

The node contains a depth-two FIFO on each output lane. A lane that is already
full does not advertise enqueue space from a same-cycle dequeue. This creates
one recovery cycle after releasing a full lane, but prevents downstream
`ready` from becoming a combinational path through multiple merge levels. At
the normal one-entry occupancy, dequeue and refill occur on the same edge and
the lane sustains one packet per cycle.

Arbitration is deterministic packet round robin. Available output lanes are
filled in lane order, inputs are scanned cyclically from the saved pointer, and
the pointer moves to one past the last admitted input. An input is selected at
most once per edge. Policy state changes only for real input handshakes.

With both output lanes continuously serviceable, a persistent input is
admitted within `ceil(INPUT_COUNT/2)` admission cycles. If only one FIFO slot
recurs, a persistent input is reached within `INPUT_COUNT` successful input
admissions. These are admission-opportunity bounds, not wall-clock retirement
bounds; a sink may stall indefinitely.

The FIFO owns a packet after its input handshake, so output valid and payload
remain stable through arbitrary stalls. Independent output ready signals may
reorder retirement across the two lanes; this primitive promises conservation
and packet fairness, not global or per-input retirement ordering. If ordering
is required, it must be supplied by an atomic two-lane boundary, a sequence and
reorder layer, or an end-to-end source-inflight rule.

`rst_i` is a synchronous active-high flush, matching the frozen scale contract
and leaf interface. It is sampled only on `clk_i` rising edges and requires no
reset-polarity inverter or asynchronous-release synchronizer wrapper. A sampled
assertion clears the arbitration cursor and all four FIFO valids; buffered
packets are canceled rather than delivered. Conservation/no-loss claims
therefore apply within a reset epoch. A system needing lossless reset must
quiesce and drain before asserting reset.

This module does not instantiate Cluster2 leaves or claim a complete 240x180
fabric. The released leaf still requires a transfer-qualified egress change
before it can safely drive a backpressured hierarchy.
