# Pre-result development acceptance criteria

2026-09-25. Chosen by supervising agent under user delegation, not external
competition limits and not a retrospective user decision.

## Input
- Original bytes and source hashes preserved. Distinct raw files counted once.
- Decoder must be backed by official implementation/specification or checked
  against official output. Structural parsing alone is not sensor semantics.
- Report all unsupported/malformed words and any tail truncation.
- Report timestamp precision, group/frame association, source ordering and
  missing precision. No interpolation masquerading as occurrence truth.

## Geometry
- Ideal fixed-centre camera: independently computed reference ray rotation
  establishes coordinate correctness; timestamp/pose controls are explicit.
- Official capture: unknown intrinsic calibration, optical axis offset/depth,
  or absent ground truth are marked. No synthetic result sold as official-data
  reconstruction. No radius/window tuning on final evaluation segment.
- Keep development and confirmation sequences/poses separated when tuning.
- Full world-map dimensions are provisional until coverage/angular sampling
  and input aperture are explicit. No 512x256 > 960x720 claim.

## Transport and integrated RTL
- Baseline source pinned ce9ccc31, archived sources remain unchanged.
- Count generated = blocked + AER drops + FIFO drops + mapped/output records
  + explicit reset aborts + in-flight; drain makes in-flight zero.
- Event identities/coordinates/time/polarity match oracle for accepted path.
- Ready/valid stability, bounded stall, old/equal/new timestamps, coefficient
  publication and retention, reset and documented wrap must be tested.
- A map ignores older observations intentionally; do not call such ignores
  transport loss. Time surface is not occurrence count memory.
- Data loss under overload is a capacity result, not hidden as a PASS.

## Comparing changes
- Same original event stream, test horizon and output stalls; mapping range,
  memory contents and initial state held equal.
- Throughput, latency distribution, storage and logic cost separately reported.
- Clock frequency is a simulation assumption unless actual STA is measured.
- Generic synthesis excludes SRAM macros unless explicitly modeled; no
  inferred power or physical area saving from bits/cycles alone.

## Decision gates
Reuse correctness-preserving existing implementation first. Add prediction,
feedback, replication or larger buffering only after observing a matching
bottleneck in verified measurements. Stop when a required datum or tool is
unavailable after safe alternatives, preserve completed parts and report the
exact remaining work. No requirement to declare a winner or positive gain.
