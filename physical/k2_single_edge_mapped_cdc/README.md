# Single-edge mapped CDC/RDC gate draft

This independent path checks that mapped CDC/RDC evidence is tied to the exact
top, mapped netlist, mapped SDC, and power report already named by a
single-edge vectorless-power diagnostic receipt. It does not modify or import
the endpoint or vectorless implementations.

The required `mapped-cdc-analysis.json` is a per-instance cell/pin inventory.
It must bind the SHA-256 of:

- `diagnostic-receipt.json`;
- the receipt's `mapped_netlist` artifact;
- the receipt's `mapped_sdc` artifact; and
- the receipt's `report_power` artifact.

Every mapped instance must occur exactly once in the inventory. Supported
classifications are `combinational`, `sequential`, and non-inverting
`clock_buffer`. Latches, clock gates, clock generators, unknown kinds,
falling-edge sequential cells, asynchronous controls, missing clock pins,
clocks that cannot be traced to `clk_i`, and reset pins/data cones that cannot
be traced to synchronous `rst_i` all fail closed. Unsupported Verilog syntax,
unknown cells, missing inventory rows, ambiguous pin directions, multiple
drivers, and generated clock expressions also fail. Both candidates must also
match the contract's exact ordered 16-port complete-endpoint ABI, including
directions and widths.

The classifier and vectorless producer are not authenticated by this draft.
Therefore a successful structural result is
`PASS_BOUNDED_STRUCTURAL_MAPPED_CDC_RDC` but always has
`comparison_ready=false`, `release_authority=false`, and maximum decision
`HOLD_UNAUTHENTICATED_ANALYZER_AND_PRODUCER`.

Example:

```sh
python3 physical/k2_single_edge_mapped_cdc/verify.py \
  --attempt-root /absolute/vectorless/a2-attempt \
  --analysis mapped-cdc-analysis.json \
  --output /absolute/vectorless/a2-attempt/mapped-cdc-qualification.json
```

Run the local adversarial suite with:

```sh
tests/k2_single_edge_mapped_cdc/run_all.sh
```
