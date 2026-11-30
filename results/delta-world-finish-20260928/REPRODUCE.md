# Evidence and reproduction boundaries

This campaign is a continuation, not a new benchmark using a selected input
subset. Previous campaigns remain immutable. Final reports and final manifests
must identify the exact narrow/wide/rigid/affine/physical variant; their results
are not interchangeable.

Current checkpoint (2026-09-29): physical repair010 passes the independently
reviewed engineering timing/electrical/physical checks. Actual012 boundary14
and coefficient19 routed-zero/MAX/MIN all reached their410/547-cycle functional
markers, while raw diagnostics remain HOLD. Independent SDF identity/numeric
review is complete; root's explicit bounded adjudication is pending. warm013
was staging at the last root notification. Full-world
geometry remains HOLD. No earlier gate/STA
receipt transfers to a new netlist.

## Inputs and tools

- Native SDK sensor960×720, Sep22 full binary75,329,889records and Sep15 full
  HDF5 86,746,507records. Input hashes are in each FINAL_RECEIPT.
- Raw recordings and previous frozen fit membership/correspondences are not
  duplicated in this delivery. They remain in the prior campaign folders.
- Python dependencies and absolute owning-worktree provenance are in worker
  receipts. Some scripts refer to these frozen workspace paths; the evidence
  archive is **not a standalone portable installation**. Do not claim that
  moving it alone to another machine reproduces the experiment.
- Actual compiledRTL: Verilator5.032, Icarus12 differential checks, exactwide
 16-file manifest. No substitute behavioral transform is called RTL.
- Physical tools are server Genus/Innovus23.14 with gsclib045. PDK source and
  license are external, not bundled. No FPGA or fabricated silicon result.

## Existing executable records

1. `full_rtl_replay/README.md` and `FINAL_RECEIPT.json`: narrow original rigid
   full-stream protocol correction, original failed attempts preserved.
2. `full_rtl_wide/README.md` and `FINAL_RECEIPT.json`: exact fixedwideRTL,
   representative + boundary + full original rigid records, all finalcells and
   epoch counters checked. Reuse input hashes; do not overwrite sealed outputs.
3. `full_rtl_affine/PLAN.md` and `FINAL_RECEIPT.json`: finalA4extended affine
   native-to-canvas placement and independent fullsoftware oracle. Both final
   full-record RTL comparisons PASS; do not substitute older rigid receipts.
4. `physical/`: historical initial implementation runs record commands, source hashes, constraints,
   reports and errors. CorrectedRC medium/tQuantus cannot be replaced by the
   older low-effort results. Narrow physical evidence is not wide qualification;
   original pnr_wide_003 was later disproved under uncompensated pin-reference
   checks. Current selected physical evidence is repair010, listed below.
5. WorkerA4 `extended/`, A6 `final_delta/`: objective/sample/precision and
   original geometry evaluation. A7 `publication_slots/`: separate6unit tests.
   A5 independentreplay audits and A8 fixedROI visuals retain their own scopes.
6. `root_gate/final_005/`: historical original003 hardware,14 boundary cases. RTL/mapped/routed
   zero-delay PASS, MAX SDF actual timing failure, MIN functional marker with
   diagnostic warnings; neither SDF is qualified PASS. final003/004 preserve
   earlier harness failures and supported-option investigation.
7. `root_gate/coefficient_006/`: 19 signed/fractional coefficient and bank-retention
   cases, RTL/mapped/routed zero-delay PASS547cycles. No timed-gate qualification.
8. `root_gate/annotation_review/`: actual numeric SDF tables and named record
   reconciliation. Complete annotation does not imply functional timing success.
   `root_architecture/sdf_failure_review/` preserves diagnosed clock/reference
   discrepancy and subsequent separate read-only STA attempts. Server cell models
   remain licensed/external; they are not distributed in this archive.
9. `root_architecture/physical_repair_004/` and `physical_repair_005/`:
   actual corrected pin-reference attempts, preserved timing failures and costs.
   `physical_repair_006/` has immutable script versions and distinct attempt
   directories; never reuse a failed partial in-memory candidate. Launcher/receipt
   binds the source DB, exact script, new remote directory and collected hashes.
   `summarize_pin_timing.py <attempt-directory>` rehashes and reads reports only;
   its metrics are not an automatic qualification. Installed ECO command help
   and failed placement/API attempts are retained, not replaced with successful logs.
   Repair007 passed setup but retained3 hold/3 slew nets;008 passed hold but large
   displacement regressed setup/slew;009 stopped with16 overlapping instances.
   These are historical failures, not current010 results.
10. `root_gate/repair004_008/README.md`: explicit candidate freeze, unchanged
    14/19-event fixtures, routed/MAX/MIN commands and exact-source diagnostic review.
    The package name does not select004: actual REPAIR_FREEZE selects physical010.
    Returned routed-zero14/19 markers passed410/547cycles but each xrun.log has
    165DLCPTH+1CUVWSP+1NTCNTX; receipts remain FUNCTIONAL_PASS_DIAGNOSTICS_HOLD.
    Frozen package/logs are preserved, not patched in place.
    `root_gate/warm_reset_009/README.md`:
    separate4-event/128cycle local RTL PASS and fresh mapped/routed/timed procedure.
    Consult actual bindings/receipts for executed scope; preparation is not a run.
    `root_gate/annotation_review/repair004/REVIEWED_TIMED_PROCEDURE.md` distinguishes
    retained raw diagnostic-HOLD from any separately justified reviewed observation.
11. `root_architecture/physical_repair_010/REVIEW.md`, `audit_structure.py` and
    `attempt_001/receipt.json`: actual selected engineering-checks-passing candidate.
    All101 collected artifact hashes match the receipt. Executed script SHA256
    `af14a8e8225cc8157f390a4291bd673ead3925f5694519b19088939260a6fbec`,
    restored007 DB, new server output `world_pin_repair010.D81E8c7X`; no original
    source/database overwritten. Same5ns/.25ns IO/.1ns uncertainty and source-zero
    propagatedCTS. Each corner has2,671 FF setup and2,671 hold MET; worst slow/fast
    setup+.023/+3.379ns, hold+.006/+.017ns. Each external early/late table has1,081
    met functional outputs and12 constants;5,340 pulse-width checks met per corner.
    Transition/capacitance/fanout, placement, DRC, antenna, connectivity and PG
    checks pass. No absent recovery/removal/gating coverage is invented.
    Cost:18,589cells,48,627.270µm²,3.31052949mW vectorless, not workload power.
    These are conditional engineering results, not formal equivalence, GLS or
    foundry signoff. Fresh source-bound gate tests remain mandatory.
12. `root_gate/repaired_gate_010/README.md`: new environment-correction package
    preserving exact008 fixtures/model/physical010 freeze. Uses documented-nocsf
    with explicit absolute cds.lib/hdl.var; declared-zero only replaces
    -notimingchecks with-ntcnotchks while retaining-delay_mode zero. SDF retains
    real timing checks/notifiers; no warnings are suppressed. The old tiny007
    environment probe did not reproduce full-SystemVerilog DLCPTH and is not
    evidence this correction succeeded. Root stages/runs the full boundary
    fixture first, reads actual logs, then decides further stages.
13. `root_gate/warm_gate_011/README.md`: separate warm4 companion with the same
    environment corrections and immutable009 fixture/local proof. It requires
    fresh actual warm4 mapped-zero before routed-zero/MAX/MIN. Preparation is
    not gate execution. Bound009 is preserved; no old14/19 marker is reused.
14. `root_gate/repaired_gate_012/`: selected010 source-bound boundary14 and
    coefficient19 routed-zero/MAX/MIN actual receipts and raw logs. All six
    are xrun0 with14-event/410-cycle or19-event/547-cycle functional marker;
    each receipt is
    `FUNCTIONAL_PASS_DIAGNOSTICS_HOLD`. A hash-bound review of the165 DLCPTH
    installation-library warnings and exact unused child `reset_busy` CUVWSP
    permits same-fixture/candidate timed attempts only. It does not suppress
    diagnostics or qualify timing. All four MAX/MIN runs retain real timing
    checks/notifiers; actual reported annotation is39,961/39,961 path delays
    and10,682/10,682 timing checks with disabled0 per run. Fresh model-path
    probe001 matches the count and model/export metadata. Independent
    `root_gate/annotation_review/repair004/GATE012_ACTUAL_TIMED_REVIEW.md`
    correlates exact18,577 named cells,37,235 IOPATH endpoints,39,805
    interconnect destinations and66 source-bound SDFNCAP aliases per run;
    actual timed diagnostics are180DLCPTH,1CUVWSP,66SDFNCAP each, with no
    timing violation/error found. This supports a separate bounded observation,
    not root adjudication or strict warning-free PASS.
    Do not infer clean PASS from functional markers or complete count ratios.
    The original003 MAX failure and unfixed008/010 diagnostic HOLD remain.

Selected010 gate-source hashes (verify before staging; no PDK/SDF copy in a
source-only harness): netlist
`b2a0a62201e2f6031d62a705ceda322dd0c4bd39d006a584563d7a3d43be29ea`,
gzip SDF `48f02500ddf9c4403ccbc215a580c9d380d27e30d1ff530fe4408f872f611f58`.
Root alone runs bounded remote commands from each package README after required
SSH authorization. The gate collector returns only allowed reports/logs/hashes;
it does not retrieve vendor models, SDF or compiled simulation. Existing physical
export evidence has its own separate collection scope. Do not
rerun immutable launch scripts against an existing destination. New executions
need separate output directories and new receipts; receipt status, functional
marker, diagnostics and actual annotation review are separate acceptance gates.

Full event simulation allows coldreset and modeledmemorybackpressure. Runtime
warmreset/abort cases are separate boundedtests. The SRAM model obeys the
declared interface; actual SRAMmacro/controller/pads are not implemented by
these tests. Offline coefficients are not a real-time causal pose estimator.

The fixed world-evaluation rows yield Sep22 0/17 and Sep15 13/15 far-pair
passes. Nine of Sep22's17 cannot satisfy the original >=12-root support clause
on frozen rows (seven empty, two with1/8 unresolved rows). Re-running a solver
cannot make this fixed17/17 gate pass; new labels/rows require a separately
versioned confirmation contract and user decision. The three existing Sep22
composites in `root_architecture/WORLD_VISUAL_DIAGNOSTIC.md` are diagnostic,
not blinded static-landmark ground truth or new scoring.

## Archive integrity

After all relevant workers complete, run `freeze_evidence.py <new-label>`.
It refuses existing destinations, symlinks, unexpected PDKsources and evidence
growth beyond2GiB; it rehashes sources after copying. A failed copy remains as
an explicitly incomplete artifact, never a qualified snapshot.

Run `python -B verify_snapshot.py snapshot/<label>` for a read-only check.
This verifies every recorded file and manifest size/count; it does not rerun
RTL or EDA and is not an independent accuracy evaluation.

User authorized the task and autonomous fixes; detailed algorithms, thresholds,
code, executions and provisional engineering selections are agent work. None
is backdated or attributed to the user's direct implementation.
