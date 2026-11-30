# Native octahedral/cubemap RTL test

Run from any directory with:

```sh
tests/worldmap/rtl_native_a3/run.sh
```

The runner prefers Xcelium, then PATH Icarus, a9's coordinated extracted
Icarus staging under `/tmp/worldmap_tools_a9/root`, then Verilator. It creates
all build and log artifacts under a temporary directory and returns 77 with
`HOLD_SIMULATOR` when none is available. The a9 staging is not installed into
the host and is an optional session-local fallback.

The self-checking SystemVerilog test uses an independent 64-bit direct-division
oracle for the a2 schema. It covers zero-as-one-error-result, signed-24 extrema,
all axes, cube dominant-axis ties, octahedral lower-fold sign behavior,
deterministic random rays, non-square power-of-two dimensions, output stalls,
reset cancellation, conservation, and the true iterative cycle count.

At `WIDTH_LOG2=3`, `HEIGHT_LOG2=2`, both quotient residuals iterate for three
cycles. A nonzero input first asserts `out_valid` three edges after acceptance
and retires on edge four when ready. Because the intentionally simple FSM does
not accept on the output-retirement edge, consecutive unstalled nonzero input
acceptances are five edges apart. Zero asserts one error result at its
acceptance edge and retires on the following ready edge.

The DUT never uses `/` or `%`. Two restoring quotient streams share the one
captured denominator but have independent 26-bit residuals and explicit
27-bit doubled-residual compare/subtract paths.

`run_memory_protocol.sh` independently tests the head-owned
`wm_world_count_memory` without modifying it. The bounded `ADDRESS_BITS=3`,
`COUNT_BITS=2` test checks synchronous reset scrub, independent repeated ON/OFF
updates to one address, saturating overflow error without wrap, invalid-address
and upstream-error rejection without writes, and stable result ownership while
stalled with a competing input held unaccepted.
