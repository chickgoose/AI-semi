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
