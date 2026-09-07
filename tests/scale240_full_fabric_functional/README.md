# Sparse 240x180 full-fabric functional test

This is the first directed functional test of the generated full-size fabric.
It intentionally drives only one to four selected pixels per sensor edge,
rather than randomizing all 43,200 input bits every cycle.

The trace covers:

- tile 0, middle tile 1350, and tail tiles 2696 through 2699;
- the tile-2699 path through every partial hierarchy group and inactive pad;
- a three-column same-row bitmap with exact tag and polarity packing;
- simultaneous sparse traffic from four spatially separated leaves;
- an intentional same-pixel/tag/polarity alias pair whose observable
  multiplicity is conserved while exact hidden identity remains unprovable;
- graceful and destructive reset epochs with explicit flushed ownership and
  one reset-edge arrival counted only as reset-ignored stimulus;
- deterministic one-source pressure that produces both accepted and overrun
  outcomes with `OV_DEPTH=2`;
- both root lanes held stalled, then each lane released independently;
- complete drain and accepted-occurrence/root-occurrence conservation.

The scoreboard records only the pixels driven on each directed edge. It first
decodes both root lanes into one unordered observed bag and matches the bag
against the pre-edge expected multiset. Only then does it add same-edge accepted
occurrences. For every accepted occurrence it stores `{epoch, global pixel,
tag, polarity}` with multiplicity. Each column in a root packet must consume
one live record after tile/row/column decode; phantom, over-multiplicity,
corruption, or missing occurrences fail. Packet valid and payload must remain
stable while either root lane is stalled. The alias subtest must report
`OBSERVABLE_MULTISET_PASS` together with `EXACT_IDENTITY_UNPROVABLE` and
`SCOPE_SPARSE_NO_CYCLE_MODEL`; it never claims that identical wire signatures
recover hidden attempt identity or that the full functional contract passed.

Run on the Xcelium server with:

```sh
tests/scale240_full_fabric_functional/run_all.sh
```

The runner regenerates the full top under `/tmp`, verifies it against the
committed manifest, builds a temporary filelist, compiles/elaborates the sparse
testbench with production assertions enabled, runs the snapshot, and requires
the testbench's exact sparse-observable/identity-unprovable marker.
Generated RTL, simulator work data, and logs remain temporary and are never
committed. Without `xrun`, the runner prints `HOLD_SIMULATOR` and exits 77; that
is not an RTL PASS. This directed test has no independent cycle-exact full-tree
model and is not the T0-T14 full functional gate.
