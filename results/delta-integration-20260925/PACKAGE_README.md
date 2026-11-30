# DELTA integration evidence — 2026-09-25

This is a new, isolated campaign. Earlier project audit, Git repositories,
team files and user-owned changes are not overwritten. Team deliverables do
not contain private interview/application work.

## Reading order

1. FINAL_REPORT_KO.md — integrated findings, scope and next requirements.
2. ACCEPTANCE.md — development gates fixed before the results.
3. REVIEW_FINDINGS.md — issues found and corrected during integration.
4. snapshot/workers/ — frozen implementation, tests and evidence by owner.
5. physical/ — exact synthesis inputs and, if completed, original reports.
6. supervisor-checks/ — root's fresh bounded unit-test rerun.

## Frozen components

- snapshot/baseline: exact stage2 commit ce9ccc31187c2f1eb6b847871311c6d50530b5fa.
- a2/delta_ingest: SDK exporter, canonical HDF5 recordings, conversion checks.
- a3/delta_audit: raw/SDK interpretation audit; not physical occurrence truth.
- a4/delta_geometry: calibrated reference math and synthetic RTL bridge.
- a5/delta_rtl: new integrated wrapper, unchanged pinned vendor RTL and replay.
- a6/delta_verify: separately written scoreboards, adversarial tests.
- a7/delta_traffic: both full SDK streams, stored encoding and burst statistics.
- a8/delta_map_quality: map cost/quality harness and real source previews.
- a9/delta_tools: fresh baseline regression and bounded generic synthesis.

The first folder component under snapshot/workers is a2, a3, ... a9.
The published source PNGs are sensor views, not corrected world maps.

## Reproduction boundary

Historic receipts preserve their original execution paths and timestamps.
Do not edit receipts to make old commands appear newly portable or reexecuted.
To replay a worker, copy snapshot/baseline into a NEW work directory, overlay
only that worker's delta_* package, and read its README/report commands.
Some integration runners refer to the original isolated worker directories
and prior tool installation paths; restore those dependencies or explicitly
adjust runner arguments. Record the adjusted commands as a NEW run. A copied
receipt is evidence of the original run, not proof that a relocated run passed.

The pinned vendor RTL and runnable source lists are inside a5/delta_rtl;
the compile commands and simulator version are in its receipts. The SDK
uses matching manufacturer 1.2.2 headers/libraries, not the competition's
1.0.0 binary. tools/runtime-packages.json records isolated dependencies.
No system-wide SDK/EDA installation was performed.

Windows is case-insensitive: `libCharLS.so.2` and `libcharls.so.2` collide.
Do NOT execute the Windows-expanded tools/runtime-jammy tree. Its authoritative
copy is tools/runtime-jammy-linux.tar.gz; extract into a case-sensitive Linux
filesystem. The archive is compared against the original Linux tree and hashed.
The Windows manifest verification excludes the expanded runtime, not the
archive, source code, event data, or experimental results. The WSL runtime
remains intact. No original user file was deleted to work around this.

Canonical HDF5 is under a2/delta_ingest/artifacts. Its rows preserve SDK source
ordinal, generated-frame ID, raw SDK timestamp, x/y and both polarity meanings.
Neither the ordinal nor frame ID identifies a physical optical occurrence.
The large native sep22-full.bin is retained along with canonical HDF5 and the
full equality receipt. This duplicates some data intentionally for reproduction.

## Additional bounded registration work

additional/a8/delta_registration contains the image-plane estimation probe.
registration-audit contains the supervisor's no-refit score reproduction and
preserved match coordinates/train masks. additional/a4 contains the later
frozen-coefficient execution check when completed. These were added after
snapshot freezing and do not rewrite the earlier worker evidence.
Registration uses later target windows and is not online pose prediction;
read the report's acceptance-gate revision disclosure before quoting it.

## Accountability

The user authorized the direction and autonomous implementation/verification.
The agents wrote and ran these new tools/tests/wrapper and recommended next
actions. No new implementation or threshold is retroactively attributed to
the user or to a previous date. Existing stage2 modules remain team baseline.
