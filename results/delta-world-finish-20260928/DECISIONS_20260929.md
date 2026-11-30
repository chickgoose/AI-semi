# Continuation decisions — actual date 2026-09-29

User requested continued completion of world registration and physical verification.
This authorizes agent implementation/experiments, not attribution of detailed
criteria, Tcl, diagnosis or results to user authorship. No retrospective Sep9 claims.

## Fixed conditions

- Preserve original003 netlist, database, reports and failed005 SDF evidence.
- Same 5ns top-pin clock; source latency zero; IO delay .25ns, uncertainty .1ns.
- Both slow/fast setup and hold, including external outputs; all timing checks on.
- No false-path, reset-phase or notifier changes to manufacture a pass.
- External35MiB map SRAM/pads/online pose estimation remain outside physical top.

## Evidence → hypothesis → decision

1. Actual MAX gate simulation failed reset-enable setup (149ps required vs129ps
   observed). Diagnosing effective views found original automatic negative clock
   source compensation. The clean pin views expose1008slow/37fasthold violations,
   plus cfg_ready outputsetup−273ps. Historical +30/+13ps are not final closure.
2. New repair004 ordinary setup/hold/DRV pass improved counts to323/6 and output
   setup−35ps, but worstslowhold−512ps remains. Original reset-enable path improved.
   Tool logs report388hold-net buffer failures due no legal location. Cells
   16937→18168, area43017.102→47263.032um², vectorless3.01690156→3.22233288mW.
   Agent decision: do not promote004 or reinterpret command exit0 as PASS.
3. Read-only residual005 diagnosis covers all323failed endpoint checks. Of those,
   only57 originate at cold_reset;266 are other inputs. Sharedresetdelay alone is
   insufficient. Proposed005 changes the placement feasibility mechanism using
   the installed tool's explicit hold-overlap plus legalization and a local
   cfg_ready critical-cone sizing change. This is a testable hypothesis, not yet
   a successful repair; no assumption all failures share reset is retained.

4. Actual005 completed: setup+17ps, fast hold+14ps; slowhold66violations,
   worst−391ps. Cells18481/48202.164um²/vectorless3.27131262mW.
   Explicitoverlap+legalization resolved257/323slowchecks but60holdnets still
   report nolegalbufferlocation. Do not promote. Next hypothesis targets these
   remaining endpoints with real setup-margin and physical-legality checks.

5.006 selects20large short external cfg-span branches,6other setup-tight
   external branches, and40 FF-D pins with measured setup margin. The reason for
   branch placement is that blanket D delay would hurt longer convergent setup
   paths. All132preflight setup reports passed. Attempt001 stopped at target22
   because the single-term tool API treated Tcl list braces around a bus pin as
   literal name characters. Partial in-memory edits were not promoted/exported.
   Attempt002 restores005 and changes only that one argument to a scalar string;
   local Tcl stub confirmed no recursive bracket evaluation. Runtime warning
   says noPlace is ignored in batch mode, so final legal placement—not the option
   name—is decisive. Attempt002 inserted66 logical cells but refinePlace moved
   zero; router NRIG-155 rejected unplaced new cells. No final export or physical
   pass exists. Installed ecoPlace help was retrieved in a separate help-only
   session: it explicitly places newly added cells. Attempt003 will add that
   step plus exact66-instance/placed-status assertions before routing. All earlier
   failed evidence remains unchanged; attempt003 again restores the clean005 DB.

6. A separate public-interface warm-reset fixture009 actually passes local RTL
   (4accepted=3terminal+1abort,128cycles). It stalls a banked read, requests warm
   reset, drains read/response/write, retains abort identity under backpressure,
   blocks new admissions, rejects pre-reset pose and checks cold-reset recovery.
   Abort is not rollback: a memory write may complete before abort disposition.
   One address/bank/cutpoint is bounded evidence, not exhaustive reset coverage.
   Gate009 must use fresh mapped proof and the exact newly selected routed export.

## Further actual physical outcome and next bounded repair

006attempt003 completed after explicit ecoPlace. All216export hashes verified;
all66delay cells physically placed, route/DRC/antenna/connectivity clean.
Slowhold66→2 (reportednegative−0.000 remainsviolated); fastallMET+17ps.
However oneFF setup−32ps and cfg_ready−41ps plus146slow/36fast transition-pin
violations prevent promotion. A weakNOR2XL driving a newly inserted delay has
1.245ns slew against.280ns limit; its2.009ns gate delay plus.862nsdelay-cell arc
invalidates the earlier single-flop-load estimate for this placement.

007 restores006v3, retains allconstraints, strengthens two observed critical
drivers and adds two preflighted selectivebranch delays. One electrical repair
and one setup repair address allaffectednets, not justthe worst printedpath.
No optimization loop or threshold relaxation. Root executes repair_slew_setup.tcl
with explicit setup mode before preflight; actualreceipt hash is authoritative,
not the unused preparation alias repair_electrical_setup.tcl.

###007/008 observations and bounded placement correction

007 closes setup+23ps and reduces electrical violations to3nets/6slowpins,
but its optimizer replaced three required inputdelay cells with CLKBUFX2,
reopening hold3paths (worst−200ps). It also resized a clockbuffer under DRV;
sameclock/zero-source contract is preserved, but physical clockcells were not
immutable.008 puts DLY2 before those strong buffers and sizes3remainingNORs.
Hold then passesALL(+6ps slow/+17ps fast), but newsetup2FF+1output fails.
Placement evidence explains why:35existingcells moved; resized NORs moved
126–141µm from original positions, and two other pathcells moved22–30µm.
The resulting extra wire load/slew invalidates isolated cell-sizing intuition.
009 therefore restores007, repeats the same logicalchanges but constrains
placement movement and audits actual displacement before routing. This is a
placement ablation, notnewupstreamsizing or relaxedtiming. Any inability to place
legally within the bound remains a failed experiment.

## 009 failure and selected010 physical result

009 stopped before routing: six edited cells could not be legalized and
checkPlace reported16 overlapping instances. All46 returned hashes match;
18,586 existing cells moved0. New delay cells were seeded near x=1.1um,
outside the x=10um core boundary, consuming the10um allowance before reaching
useful local sites. Fixing existing cells also prevented needed local compaction.
This failed experiment remains preserved; no routed candidate or timing pass
is attributed to009.

010 restores007 and retains the same three delay-before-buffer chains and
three NOR sizings. It explicitly seeds new cells in verified in-core gaps,
allows bounded neighbor compaction, and preserves the10um displacement and
legality gates. No further global optimization pass erases intended delays.
Actual010 independently passes the engineering physical checks: both corners'
2,671FF setup and hold checks allmet; slowsetup+23ps/hold+6ps and fastsetup
+3.379ns/hold+17ps. All1,081nonconstant external late/early assertions percorner,
5,340pulse-width checks percorner, and allreported electrical checks pass.
Placement/DRC/antenna/connectivity/PG checks are clean. This is not foundry signoff.

All101artifact hashes match. Actual95ports/1,896bits and1,093outputdrivers remain,
including12correct physical ties. All66FIX006 and2FIX007 cells retain their007
masters; exactly3DLY2 cells were added, all at the exact requested seed locations.
24existingcells moved, maximum7.73um; fixed/CTS coordinates unchanged. Only the
three intended NOR master changes occurred. SharedSDC commands match007 and
both active pin-view latency files are empty. Bothcorners run bothsetup/hold;
no old compensated view is used to manufacture this pass.

Selected currentphysical candidate is010:18,589cells,48,627.270um²,
3.31052949mW vectorlessdefault-activity power, externalSRAM/pads excluded.
The netlist SHA is
`b2a0a62201e2f6031d62a705ceda322dd0c4bd39d006a584563d7a3d43be29ea`;
compressedSDF SHA is
`48f02500ddf9c4403ccbc215a580c9d380d27e30d1ff530fe4408f872f611f58`.
`root_gate/repair004_008/REPAIR_FREEZE.json` now binds this candidate.
This was the pre-012 checkpoint. New MIN/MAX runs are recorded below; their
independent qualification remains **pending**. No earlier candidate's GLS result
is transferred. Overall requested completion remains false and world
registration remains HOLD.

## Actual012 boundary14 and coefficient19 execution — function markers, not qualified timed PASS

`root_gate/repaired_gate_012` binds the selected010 netlist/SDF and unchanged
boundary14/coefficient19 fixtures. All six routed-zero, MAX SDF and MIN SDF
actual receipts record xrun exit0 and their 14-event/410-cycle or
19-event/547-cycle functional marker. All four timed runs retain real specify
timing checks and notifiers; no SDF/timing-check suppression was used. Actual
SDF statistics report39,961/39,961 path delays,10,682/10,682 timing checks
and disabled0 in each run. The fresh model-path probe001 matched the39,961
count and selected model/export metadata. Independent
`GATE012_ACTUAL_TIMED_REVIEW.md` then checked exact18,577 named cells,
37,235 IOPATH endpoints,39,805 interconnect destinations and all66
source-bound SDFNCAP aliases per timed run. No actual timing violation/error
was found; the review supports a separately documented bounded observation,
not strict PASS or root adjudication.

The routed-zero raw receipt is `FUNCTIONAL_PASS_DIAGNOSTICS_HOLD`. Root's exact
source-bound review of the165 DLCPTH installation-config warnings and one
CUVWSP unused child `reset_busy` formal permitted a timed attempt on this
same fixture/candidate only. It did not grant clean PASS or waive later
diagnostics. All four MAX/MIN raw receipts likewise remain
`FUNCTIONAL_PASS_DIAGNOSTICS_HOLD`, each with180DLCPTH,1CUVWSP and66SDFNCAP.
The independent review is complete, but root has not yet recorded an explicit
`REVIEWED_BOUNDED_WITH_DIAGNOSTICS` adjudication; no strict or final timed PASS
is recorded here. At the last root notification, warm013 was staging; its
four gate tests and adjudication remained pending. Preserve
the original003 MAX failure and the unfixed008/010 environment HOLD separately.

## World registration scope boundary (unchanged)

Independent A4/A6 reviews agree: Sep22 nine of17planned far pairs lack the required
12reserved rows; seven empty and two with1/8rows. More solver iterations cannot
satisfy the fixed support clause on these frozen rows, so 17/17 is impossible
under the original evaluation membership. Eight supported pairs also fail residual gates.
Sep15 passes13/15. Missing support is an evidence limit, not proof real registration
is impossible. Re-mining or independently labelling landmarks would create a new
evaluation version; cannot be presented as passing the original untouched holdout.
Calibration/pose/static-landmark truth is not supplied by inspected archives.
The three previously generated Sep22 composites in `WORLD_VISUAL_DIAGNOSTIC.md`
show coarse overlap and ambiguous repeated structure, not independently known
landmark identities or a newly passed validation. A blinded identity/visibility
audit and prospective confirmation protocol need a separate user decision before
a changed completion claim; neither is silently adopted here.

The appropriate report remains full RTL arithmetic/storage verification PASS,
actual complete world accuracy HOLD. No invented poses, deleted difficult pairs,
or lowered thresholds are authorized as a completion shortcut.

## Ownership

User: project goal, earlier scope/problem decisions, authorization to continue.
Agents: detailed hypotheses, source changes, EDA execution, independent checks.
User final adoption: not recorded. New work is dated now, not prior completed work.
