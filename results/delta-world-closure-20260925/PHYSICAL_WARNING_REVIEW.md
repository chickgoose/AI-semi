# Final mapped-netlist review — 2026-09-26

Independent reviewer: integration_contract_review; head integrates this record.
Scope is a bounded static inspection of the mapped target, not a new synthesis,
formal equivalence check, gate-level simulation, or physical signoff waiver.

The321 undriven hierarchical pins in a9's final check_design have an exact
structural attribution in netlist SHA256
603865306469da5a376c99dccc9115e7f5726b41ca0efc97ccd54954b937a0f6:

| Pruned input group | Bits | Netlist evidence |
|---|---:|---|
| Loader six coefficient input ports |120| Module lines434–585 has no executable references to these ports; hierarchy connections start14863. Live coefficient FFs receive cfg data directly, e.g.15114/15342. |
| Disabled banked ingress lanes1–3 |201| Module starts16750, executable references use only lane0. Unused-lane connections start26028. Each lane contributes1valid+1mapped+16x+16y+1polarity+32timestamp=67bits. |
| Total |321| Exactly321 UNCONNECTED_HIER_Z* nets, each appearing twice: declaration and one hierarchical connection. |

The reviewer stripped declarations and checked remaining uses, finding no live
leaf fanout for these nets. These are unused optimized hierarchy inputs, not
evidence of floating live leaf logic. This refines a9's earlier report, which
correctly left their cause unresolved at its cutoff. Keep that original report.

The one-byte timing_coverage.rpt is NOT the evidence of constraint coverage.
The actual Genus message is `No unconstrained paths found` at run.log:4756.
The +94ps setup report is pre-layout with a narrow margin. SRAM timing,
clock-tree/routing, hold checks, implementation DRC and gate-level/formal
equivalence remain separate requirements. Do not label this full signoff.

Source locations are relative to
snapshot/final/a9/closure_global_physical/remote/full_global_low_nogate_1800/.
