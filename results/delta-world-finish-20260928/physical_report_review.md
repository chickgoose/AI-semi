# Final report factual review and sealed-physical scope correction

Date:2026-09-29. Read-only review of `FINAL_REPORT_KO.md`, final physical003 raw reports and `full_rtl_affine/FINAL_RECEIPT.json`/comparison code. No EDA, replay, fitting, feature scan, or sealed-file edit. This document is outside the sealed `physical/` directory and explicitly corrects the following prose-only error there.

## Required correction: final SI-aware analysis was ON

The initial Korean report section6 said `crosstalk OFF`. That statement inherited an incorrect owner summary based on an earlier timing stage. It is contradicted by the final003 evidence. The independent architecture reviewer identified the inconsistency; the physical owner rechecked and confirms it.

Authoritative evidence, relative to this campaign:

- `physical/pnr_wide_003/tool.log:9898`: `setDelayCalMode -SIAware true`.
- `physical/pnr_wide_003/reports/extraction_mode_final.txt:5`: `-coupled true`; line8 `-effortLevel medium`; line9 `-engine postRoute`.
- `physical/pnr_wide_003/tool.log:11645` onward: final postroute delay calculation starts SI iteration1; line11654 says `Signoff Settings: SI On`. Slow-view SI iteration2 and glitch analysis follow at11667–11674.
- `physical/pnr_wide_003/tool.log:11677` onward: final fast-view postroute calculation likewise starts SI iteration1; line11686 says `SI On`. Fast-view SI iteration2 follows at11699–11706.
- Later final-analysis headers at11791,11904 and12004 also say `SI On`.

Stage precedence matters: early `SI Off` headers, including the temporary setting around line7167, cannot override the later explicit SIAware=true readback and final slow/fast SI calculations. Coupled extraction alone would not prove SI-aware delay calculation; the final per-view analysis logs provide that additional evidence.

Use: **“The final design uses coupled RC with tool SI-aware postroute delay analysis enabled. This is not independent foundry crosstalk/noise signoff.”**

This correction supersedes only the final003 `crosstalk OFF` wording in:

- `physical/REPORT.md:15` and the broad scope wording at44;
- `physical/FINAL_RECEIPT.json:34` (`scope_limits`);
- `physical/pnr_wide_003_qualification.json:54` (`scope_limits`);
- any copied final003 summary using those words. The sealed `qualify_wide.py` also contains that stale descriptive string; do not regenerate/copy it as an authoritative SI-mode statement without this addendum.

Original files/hashes remain intact. This does not change the implementation, SDC, numerical timing, area, power, geometry/connectivity results, or the passing engineering checks. It adds no foundry signoff claim. No assertion about the final SI mode of every earlier diagnostic run is inferred here.

## RC temperature/effort and power rechecked at the actual final stage

`tool.log:11715–11730` records the slow view's active `rc_typical`,25°C, postroute medium-derived clock/coupling factors and the actual `gpdk045.tch`. Lines11732–11747 record the same25°C technology/RC corner for the fast view. This agrees with final extraction-mode readback; it is separate from the slow timing-library condition0.9V/125°C. No basis to replace RC25°C with125°C or describe the medium engine as foundry signoff.

`reports/power.rpt:121–139` confirms slow power view, no user activity/file, PI and sequential activity0.2, and1mW units. Lines152–155 report internal1.91580107, switching1.10013094, leakage0.00096955,total3.01690156mW. Line176 has0.9V; lines187–189 have5ns,400MHz edge-toggle rate and0.5clock probability (200MHz clock frequency, not400MHz frequency). Lines67–72 retain two missing internal-power tables,TIEHI/TIELO; no leakage-table gaps. This is vectorless modeled power, not measured full-record energy or SRAM/pad power.

## No other numeric mismatch found in the checked scope

- Physical003:5ns; setup+30ps/hold+13ps;2671checks eachMET;16937cells;43017.102µm²;3.01690156mW;0loggederrors; zero electrical/placement/routeDRC/antenna/connectivity violations. Separate unused-master and ideal-IO-boundary warnings are not zero warnings, and the report does not claim they are.
- Source totals75329889+86746507=162076396; invalid1718785+757699=2476484;515+516=1031epochs.
- Each displayed `write + stale + invalid + outside` exactly equals its source count. Equal merges are correctly included in writes, not added again. Cycles, host seconds and final-cell counts match the final-affine receipt.
-35bits×4096×2048=35MiB logical payload, exactly4×8.75MiB; external SRAM implementation remains excluded.
- Whole-world accuracy remains explicitly HOLD despite zero clipping and functional/physical passes. Offline coefficients, cold-reset-only full streams, one outstanding source event and behavioral SRAM are correctly bounded. No conversion of host runtime into hardware throughput is made.

One precision improvement is recommended, not a demonstrated numeric error: section1's “all cells and1031epochs match” and section4's “all epoch results” should say **all final valid SRAM cells and all1031epoch-level disposition/update counters match**. `full_rtl_affine/control.py:48–58` compares final address/timestamp/polarity arrays and per-epoch codes/write/equal/stale totals; it does not compare a complete intermediate SRAM snapshot at every epoch. This avoids implying a stronger independent full-history oracle than was run.

The geometry proxy table, Q&A interpretation and independent gate/SDF test outcome were not rederived in this narrow review. Gate/SDF success must still come from its separate final003 execution receipt, not from this physical report.
