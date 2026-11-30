# A9 final K2 capability lock

`capability_manifest.json` is A9's fail-closed integration contract for choosing
either the final A2 Batched-IWRR-K2 scheduler or the final A3 Exact-Scalar-
Prefix-K2 scheduler in front of the scheduler-neutral A7 P6 exact-pair endpoint.
It keeps their policy and offer-latency differences explicit while locking the
common atomic K2 seam.

From the A9 repository root, validate the exact claims, pinned repository
revisions, and SHA256 values and then run the negative controls:

```sh
scripts/check_k2_capability_manifest.py --negative-mutations
```

The sibling repositories default to `../a2`, `../a3`, and `../a7`.  Relocated
checkouts can use `--a2-root`, `--a3-root`, and `--a7-root` (or the corresponding
`A9_K2_A2_ROOT`, `A9_K2_A3_ROOT`, and `A9_K2_A7_ROOT` variables).  `--contract-only`
checks the sealed manifest and its mutation suite without external checkouts.

This is a digital contract lock, not physical qualification.  In particular,
P6's six-signal DDR width remains a physical HOLD until its DDR/clock cells,
half-cycle timing, CDC/RDC, PVT, routing, and power are qualified.
