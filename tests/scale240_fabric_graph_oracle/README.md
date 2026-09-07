# Scale240 fabric elaboration-graph oracle

This directory contains a generator-neutral static-connectivity oracle for a
future full 240x180 SystemVerilog fabric. It is independent of the A3 fabric
generator and does not inspect instance or generate-block names.

The input graph represents elaborated primitive endpoints with bit tokens. An
integer token is one resolved net bit; string tokens are the Yosys-style
constants `0`, `1`, `x`, and `z`. A producer and consumer form one stream only
when their complete `(valid, payload, ready)` signatures match exactly.

For producer endpoints, `valid` and `payload` have SV direction `output` and
`ready` has direction `input`. Merge-input and root-boundary consumers have the
opposite directions. This lets the oracle prove both forward data/valid wiring
and reverse ready wiring without relying on net names.

## Normalized graph boundary

The schema is `redred.cluster2_scale240.fabric_elaboration_graph/v1` and has:

- `provenance`, including a truthful `actual_sv_elaboration` boolean;
- exact topology `parameters` and `geometry`;
- 2,700 logical leaf instances, each with two output-lane endpoints;
- all `scale240_merge2` instances with elaborated `INPUT_COUNT`,
  `PAYLOAD_WIDTH`, every input port, and both output lanes;
- a list `root_boundaries`, which must contain exactly one two-lane boundary.

Instance IDs are opaque. A Yosys/simulator adapter should resolve hierarchical
aliases first, then write the integer/constant bit vectors into this schema.
Packed vectors must preserve elaborator bit order. Primitive module boundaries
should be retained; for Yosys, read leaf and merge RTL as library cells, run
`hierarchy -check -top ...`, and write JSON without flattening or techmapping.

Inactive merge inputs have `valid=0`, an all-zero payload of the selected
width, and one unused ready-output net. The oracle requires that ready net to
have no load. Active payload bits may contain resolved `0` or `1` constants,
which is needed for static tile-ID fields, but active valid/ready must be nets
and `x/z` payload bits are rejected.

`graph_fixture.py` converts `topology.py` output into this normalized shape for
positive and mutation tests. Its provenance is deliberately
`PLAN_DERIVED_TEST_FIXTURE` with `actual_sv_elaboration=false`; it is not
presented as SV-elaboration evidence. An A3 or tool-specific adapter can emit
the same schema with truthful elaboration provenance and run the same oracle.

## Checked invariants

The oracle independently reconstructs logical stages and verifies:

- all 5,400 leaf lanes and all non-root merge lanes have exactly one consumer;
- every active merge input has one producer and every configured port is
  either active or valid-zero/payload-zero padding;
- `valid/payload` run producer to consumer and `ready` runs consumer to
  producer at every stage;
- each leaf or non-root merge's two lanes enter distinct ports of the same
  immediate parent;
- no channel skips or reverses a merge stage;
- exactly one final merge supplies both lanes of exactly one root boundary;
- every leaf lane has one merge-node ancestry to that root pair;
- the elaborated graph matches every logical port and padding assignment in
  the selected fan-in-8 or explicitly selected fan-in-12 manifest;
- all 2,700 tiles retain the exact 43,200-pixel bijection.

The merge primitive dynamically chooses an output lane, so the verified path
is unique node ancestry to two possible root lanes, not a fixed leaf-to-root
lane route.

## Run

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest -v \
  tests.scale240_fabric_graph_oracle.test_oracle
```

For a normalized graph produced from actual elaboration:

```bash
python3 -m tests.scale240_fabric_graph_oracle.oracle \
  --graph /path/to/elaborated-fabric-graph.json \
  --plan /path/to/topology-plan.json \
  --output /tmp/scale240-fabric-graph-report.json
```

The result is a static connectivity report only. It is not RTL simulation,
synthesis, mapped/P&R evidence, timing, power, performance, or PPA.
