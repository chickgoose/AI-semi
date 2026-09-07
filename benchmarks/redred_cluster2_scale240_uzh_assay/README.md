# UZH depth-2 plus shared-batch loss assay

This package is a deterministic, standard-library Python reference assay. It
does not modify or invoke production RTL and makes no RTL, timing, area, power,
or physical-design claim.

For reproducible hot-path profiling, byte-equivalence boundaries, and local
before/after measurements, see [`PERFORMANCE.md`](PERFORMANCE.md). The profiling
driver always retains complete source SHA-256 verification in its timed run.

## Frozen matrix and claims

The preregistered matrix is the Cartesian product of clock periods
`10000`, `20000`, `100000`, and `1000000` ps with `OV_DEPTH` values `2`, `4`,
and `8`. Primary depth is two events per physical pixel. The fixture and
adversarial Python checks are reported as `PASS_REFERENCE_ONLY`. Execution of
the 59.8 s source is `HOLD_SUPERVISOR_DECISION_NOT_RUN`; the CLI never starts a
matrix or discovers a local source on its own.

The caller must supply both a relative or absolute `events.txt` path and its
lowercase SHA-256. No local absolute path or UZH source digest is embedded in
the code. The inherited adapter authenticates the complete file before
delivering any selected occurrence.

## Same-hierarchy depth-two ablation

The paired mode compares `D2_NO_SHARED_ABLATION` with `D2_BATCH_OV4` in one
authenticated source scan. The controlled difference is only the four-entry
shared arrival-batch overflow FIFO. Both variants use the same 2,700 logical
4x4 leaves, 16 depth-two source FIFOs per leaf, center/periphery row scheduler,
two ready/valid holding lanes, tile ID, 902-node fan-in-eight hierarchy, two
always-ready root lanes, clock, selected trace, tag width, and loss equations.

`D2_NO_SHARED_ABLATION` is an architectural scale ablation, not a claim of a
byte-identical copy of the original 4x4 RTL. Ready/valid holding and tile ID
are necessary adapters for the scale hierarchy and remain present in both
variants. Here a full source FIFO receives credit only when its old front is
loaded into an open holding lane on that same edge: `[A,B]` plus `C` becomes
`[B,C]`, while the holding lane owns `A`. Retirement of an already-held packet
alone is not source credit unless it also enables that same-edge lane load.
With no such load, a new event at a full source is rejected immediately; the
no-shared variant has no spill state.

The input domain remains the full 240x180 sensor coordinate space with only
time-window selection. A logical 4x4 leaf is a partition of that full sensor;
it is not a physical or native 4x4 crop, and paired results contain no field
that represents one. The shared overflow can absorb finite bursts but is not
claimed to prevent loss under sustained offered load above hierarchy service
capacity.

## Loss accounting

Every source occurrence has exactly one terminal classification:

- `INPUT_REPRESENTATION_COLLISION`: the second or later occurrence of the
  same `(absolute_cycle, x, y)`. It cannot be represented by the one-bit
  `arrival_i` source and never enters the leaf.
- `LEAF_BATCH_FULL`: a representable event rejected by both the integrated
  hierarchy-connected leaf and an identical always-ready direct-sink leaf.
- `HIERARCHY_BACKPRESSURE_LOSS`: a representable event rejected by the
  integrated leaf but accepted by the direct-sink counterfactual. This is loss
  at leaf admission induced by upstream history, not packet loss inside the
  ready/valid hierarchy.

The diagnostic `actual_accept_shadow_drop_events` is retained because the two
schedulers can diverge after stalls. It is not an actual-path loss and is not
folded into a loss bucket. A packet already owned by a leaf holding register or
hierarchy FIFO may never disappear: `hierarchy_transport_loss_events` must be
zero or the run fails.

After finite drain, the checked equations are:

```text
source = input_collision + representable
representable = actual_accepted + leaf_batch_full + hierarchy_backpressure_loss
actual_accepted = root_retired + end_leaf_resident + end_hierarchy_resident
```

All reported rates are exact integer numerator/denominator pairs.

## Modeled storage and cycle boundary

There are 2,700 4x4 leaves. Each leaf has 16 depth-two primary FIFOs, two
output holding lanes, and `OV_DEPTH` shared entries. A shared entry is one
arrival-cycle batch:

```text
{source_mask[15:0], polarity_mask[15:0], one common tag}
```

Only the head batch may promote and it may drain partially. Older overflow for
a source promotes before a new occurrence; that occurrence cannot bypass it.
A primary pop into an open output lane supplies same-edge direct-primary
credit. The external packet is distinct from the internal batch and contains
`{tile,row,col_mask,pol_mask,per-column tags[4*TAG_W]}`; columns may have
different tags. A stalled holding packet remains stable.

The merge hierarchy uses fan-in eight, two depth-two output FIFOs per node,
stage node counts `[675,169,43,11,3,1]`, and two always-ready root lanes. Node
decisions use pre-edge state; a full merge FIFO receives no same-edge pop
credit. Each FIFO lane preserves its own packet order and stall payload. As in
the integrated two-lane merge, independent lanes may reorder packets relative
to one another, so the assay does not claim a total root order. Physical-source
order is checked through leaf lane loading, where the no-bypass contract
applies.

## Memory-bounded event-driven execution

Input is held only for the current nonempty source cycle. Leaf state is bounded
by 2,700 leaves, hierarchy state by 902 nodes, and per-source order state by
43,200 pixels. No sensor-by-cycle history, event ledger, or dense cycle array
is allocated.

The engine advances cycle-by-cycle whenever any primary FIFO, shared batch,
leaf holding lane, hierarchy FIFO, or direct-sink counterfactual queue is
resident. It jumps to the next arrival cycle only when all of those finite
queues are empty. Scheduler/RR history survives a jump.

Emit the frozen matrix manifest without opening the source:

```sh
python3 -m benchmarks.redred_cluster2_scale240_uzh_assay.run_assay \
  --events path/to/events.txt \
  --source-sha256 0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef \
  --manifest-only
```

Run one supervisor-selected bounded case:

```sh
python3 -m benchmarks.redred_cluster2_scale240_uzh_assay.run_assay \
  --events path/to/events.txt --source-sha256 SHA256 \
  --clock-period-ps 10000 --ov-depth 4 \
  --window-start 1.000000000 --window-end 1.010000000 \
  --manifest-out matrix.json --result-out result.json
```

Run the paired no-shared versus batch-OV4 ablation (the OV4 side is frozen, so
`--ov-depth` is intentionally omitted):

```sh
python3 -m benchmarks.redred_cluster2_scale240_uzh_assay.run_assay \
  --events path/to/events.txt --source-sha256 SHA256 \
  --clock-period-ps 10000 --tag-width 16 --ablation-comparison \
  --window-start 1.000000000 --window-end 1.010000000 \
  --result-out ablation.json
```

Use `--full-file` in place of the window only after the supervisor authorizes
the full 59.8 s run. Output files are created exclusively and never
overwritten. Standard output is canonical JSON. Paired output conforms to
`ablation_comparison.schema.json`; single-variant output continues to conform
to `loss_accounting.schema.json`.
