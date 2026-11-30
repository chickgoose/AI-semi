# Server gate-simulation availability — root read-only probe

2026-09-28 ~20:18KST, liveSSH through properly escalated tool call.
After `source ~/control_digi.cshrc`:

- xrun `/tools/cadence/XCELIUMMAIN2309/tools/bin/64bit/xrun`
- irun/ncsim same directory
- iverilog not on serverPATH
- real library models present in
  `/home/aiasic26911/gsclib045_all_v4.7/gsclib045/verilog/`
  including `slow_vdd1v0_basicCells.v`, `fast_vdd1v0_basicCells.v`,
  corresponding `*_multibitsDFF.v`, and `compile_gsclib045_functional.csh`.

Executable/model presence is NOT license-checkout success or simulation pass.
Do not copy PDK source offserver. Keep separate simulation directory, bounded
runtime; no competing synthesis/P&R. Root can execute a reviewed prepared script
if noninteractive worker sandbox blocks SSH. Do not evade the sandbox.

## Target update20:24KST

Genuswide002 is a valid mapped diagnostic but NO LONGERfinal. Physicalwide001
still emits IMPSP9100 despite functionalSI-preserving settings. Rootapproved
clean wide003 remapping to ordinaryDFF+logic by excluding SDFF* plusBUFX2 in
synthesis/P&R, sameRTL/SDC. Final gateverification should targetgenus_wide_003
and eventualpnr_wide_002; retain002results separately ifalreadyexecuted. Scripts
should accept an explicit immutable runpath rather than silently reuse002.

## Routed target correction (root observed23:36KST)

P&Rwide002 emits missing-scan-chain error even for0.00%scan flops because
ignore_scan=false invokes that checker. Rootapproved sameGenus003netlist rerun
as pnr_wide_003 withignore_scan=true(default),reorder=false ONLYafteractualzero
SDFF proof. NofunctionalSIscanconnections exist now, unlikeearlier002mapping.
Finalroutedtest target ispnr_wide_003, not002. No RTL/SDCchange. Owner subsequently
confirmed002 hadalreadycompleted, so no processwasterminated inthisstep.
