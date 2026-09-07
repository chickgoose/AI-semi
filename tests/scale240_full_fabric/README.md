# scale240 240x180 full-fabric structural tests

Run:

```sh
tests/scale240_full_fabric/run_all.sh
```

The test regenerates the untracked SystemVerilog twice in separate temporary
directories and compares the bytes and SHA-256. An independent oracle checks
all 43,200 pixel mappings, all 7,202 active lane edges, all 14 zero-valid
padding lanes, the 902 merge instances, and the single two-lane root. It also
checks the inherited merge admission block for the registered-occupancy ready
policy that stops a combinational ready chain.

This is a deterministic structural gate. It does not claim full-scale HDL
elaboration, simulation, synthesis, CDC/RDC, timing, power, or place-and-route.
