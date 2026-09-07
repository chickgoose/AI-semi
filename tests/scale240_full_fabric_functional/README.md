# Sparse 240x180 full-fabric functional test

This is the first directed functional test of the generated full-size fabric.
It intentionally drives only one to four selected pixels per sensor edge,
rather than randomizing all 43,200 input bits every cycle.

The trace covers:

- tile 0, middle tile 1350, and tail tiles 2696 through 2699;
- the tile-2699 path through every partial hierarchy group and inactive pad;
- a three-column same-row bitmap with exact tag and polarity packing;
- simultaneous sparse traffic from four spatially separated leaves;
- deterministic one-source pressure that produces both accepted and overrun
  outcomes with `OV_DEPTH=2`;
- both root lanes held stalled, then each lane released independently;
- complete drain and accepted-occurrence/root-occurrence conservation.

The scoreboard records only the pixels driven on each directed edge. For every
accepted occurrence it stores `{global pixel, tag, polarity}`. Each column in a
root packet must consume exactly one such record after tile/row/column decode;
phantom, duplicate, corrupted, or missing occurrences fail the test. Packet
valid and payload must also remain stable while either root lane is stalled.

Run on the Xcelium server with:

```sh
tests/scale240_full_fabric_functional/run_all.sh
```

The runner regenerates the full top under `/tmp`, verifies it against the
committed manifest, builds a temporary filelist, compiles/elaborates the sparse
testbench, runs the snapshot, and requires the testbench's exact PASS marker.
It defines `SYNTHESIS` to omit thousands of component-local diagnostic
assertions during this full-size run; the testbench's ingress, payload, stall,
and conservation scoreboard remains active and is the functional verdict.
Generated RTL, simulator work data, and logs remain temporary and are never
committed. Without `xrun`, the runner prints `HOLD_SIMULATOR` and exits 77; that
is not a functional PASS.
