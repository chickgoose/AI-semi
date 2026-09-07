# `scale240_wrapper_8x8` verification

Run deterministic structural/mapping checks only:

```sh
tests/scale240_wrapper_8x8/run_reference.sh
```

Run those checks followed by the self-checking SystemVerilog testbench:

```sh
tests/scale240_wrapper_8x8/run_all.sh
```

The runner selects Xcelium (`xrun`) first, then Icarus/`vvp`, then Verilator.
Set `SCALE240_SIMULATOR=xrun`, `iverilog`, or `verilator` to force one. It does
not install tools. When no simulator exists, it reports `HOLD_SIMULATOR` and
exits 77 after the Python PASS.

Python exhaustively checks the 64-pixel mapping bijection, boundary pixels,
linear tile IDs 0/1/60/61, exact packet field offsets, four-leaf/eight-input
structure, disabled leaf statistics, and dependency ordering in the filelists.

The RTL testbench checks synchronous reset and pending-work flush, every pixel
through the packed output decoder, exact same-edge accepted/overrun outcomes,
dense simultaneous traffic from all four leaves, forced overruns, prolonged
and independent output stalls, stable payload under stall, and accepted-event
conservation through final drain. Its scoreboard intentionally permits output
reordering because the two root lanes handshake independently. Per-pixel
retirement ordering is therefore HOLD for this prototype.
