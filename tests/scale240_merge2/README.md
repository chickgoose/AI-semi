# `scale240_merge2` tests

The SystemVerilog testbench instantiates eight packet inputs, representing four
4x4 leaves with two row-packet lanes each. It checks deterministic saturated
RR order, admission fairness, sticky input behavior, full and independent
output stalls, output stability, random ready patterns, unique packet
conservation, complete drain, and the synchronous active-high `rst_i`
contract. No reset-polarity inverter or asynchronous-release synchronizer is
required at the leaf/scale boundary.

Run the RTL test with Icarus Verilog/`vvp`, Verilator, or Xcelium:

```sh
tests/scale240_merge2/run_all.sh
```

`IVERILOG`, `VVP`, `VERILATOR`, and `XRUN` may override executable names.
`SCALE240_SIMULATOR=iverilog|verilator|xrun` selects a tool explicitly; `auto`
uses that order. If none is available, the runner exits 77 and reports
`HOLD_SIMULATOR`. Build products use a temporary directory outside the
repository.

The executable Python transition model covers synchronous active-high reset,
deterministic RR, prolonged and independent stalls, conservation, and input
counts 1, 3, 5, and 12:

```sh
tests/scale240_merge2/run_reference.sh
```

The Python model is an independent executable specification, not evidence that
the SystemVerilog compiled or simulated. A release claim requires the RTL
testbench under an HDL simulator and subsequent synthesis/P&R evidence.
