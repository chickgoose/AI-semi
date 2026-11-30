# 2026-09-14 world-map improvement evidence

Start with [FINAL_REPORT.md](FINAL_REPORT.md). This is a new, agent-executed
improvement campaign, not a retrospective claim of a September 9 human choice.

## Contents

- `FINAL_REPORT.md`: Korean results, recommendation, tradeoffs, limits, ownership.
- `verified-comparisons.json`: derived paired comparisons, ablations, low-load control and four exact rerun matches.
- `final-trace-accounting.json`: independent analysis of 35 run traces (34 main run rows plus one smoke row; repeated inputs/reruns are included).
- `root-confirm-v1/`: separately compiled baseline/parallel ERP confirmation, full logs, TSVs, generated TBs and actual commands.
- `candidates/`: browsable candidate RTL copies; original project RTL is untouched.
- `notes/`: worker reports and independent final review, including diagnosed TB failures/corrections.
- `campaign-evidence.tar.gz`: frozen baseline, all candidate sources, native/common tests, inputs, results, tool binaries/packages and manifests.
- `archive-verification.json`: SHA-256 for every archived regular file, checked against the final campaign (1,488 files).
- `preservation-check.json`: unchanged historical evidence (120 files) and original/frozen worldmap sources (46 files).

Archive SHA-256:

```text
0e75c84702b25fca5126cf3d432939ca49fd9189a0df4478a20241630d4e2551
```

The archive excludes Python caches and compiled `.vvp` simulation images;
their inputs and compilation commands are retained. Tool binaries/packages are
included. Historical receipts intentionally retain actual execution paths as
provenance; relocation does not rewrite those receipts.

## Reproduce the ERP confirmation

Run from this directory in a compatible Linux/WSL x86-64 environment with Python 3.
Use a new empty extraction directory and new output names; do not extract over
an existing campaign. No network access or system package installation is required.
The bundled tools were executed under the recorded host environment; other
distributions may still require compatible system runtime libraries.

```bash
mkdir replay-work-01
tar -xzf campaign-evidence.tar.gz -C replay-work-01
python3 replay_pipeline.py --campaign replay-work-01/worldmap-improve-20260914 --output replay-confirm-01
python3 analyze_traces.py replay-confirm-01/baseline/receipt.json replay-confirm-01/erp_parallel/receipt.json --output replay-confirm-01/accounting.json
```

`replay_pipeline.py` relocates the tool manifest into the new output directory,
checks the compiler/runtime hashes, then compiles and runs the same baseline and
variant with the frozen 8,192-record confirmation fixture under both sinks.
It refuses to reuse an output directory. It does not modify baseline/candidate RTL.
For the separate low-load control use `--fixture dev_scheduled32`; for the
4,096-record development comparison use `--fixture dev`.

The principal fixed-sink service cycles should be **162352** for baseline and
**106757** for ERP parallel. Expected fixed trace SHA-256:

```text
baseline:     bd2edd58edf655f8a54ffd2aad6293b568ac49c679dcd539f0367a0a024f8199
ERP parallel: efd6468950b7725d06ea6b674dad9545236682ccec4fb862f7b6365924e471f9
```

The frozen literal fixed-stall table is computationally expensive for the host
simulator; host runtime is not DUT latency. If a slower machine reaches the
runner's host timeout, preserve the failed log and rerun into a new directory
with the common runner's `--run-timeout` raised. Do not alter inputs, stall
schedule or RTL to obtain the expected numbers.

Other native/component and cube/memory pipeline commands are in the archived
receipts and worker notes. `a7/continuous_pipeline_harness.py --help` exposes
candidate substitutions. Q2 requires the explicit alternate module
`wm_cube_mapper_unrolled` and `QUOTIENT_BITS_PER_CYCLE=2`; the module default is
Q1. Q2+A additionally uses the a4 memory source, `--logical-depth exact` and
`--memory-refill-on-retire 0`. The correct external TB is
`a5/harness_tb.sv`, explicitly passed using `--tb-template` after relocation.

## Claim boundary

These are cycle-level RTL and generic-synthesis results for supplied calibrated
ray/pose to count-memory. There is no new raw-camera/AER full-system performance,
physical SRAM area, 45nm timing closure, P&R, power or energy measurement here.
The 0.5-degree historical sampled screen is not an externally imposed requirement.
User goals/authorization, agent criteria/code/verification, and pending human
adoption are separate in the report.
