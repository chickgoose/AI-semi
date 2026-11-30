# New-session entry: DELTA global-affine closure, 2026-09-26

Read `../results/delta-world-closure-20260925/FINAL_TECHNICAL_REPORT_KO.md` first.
Do not resume the old CAV/ERP candidate campaign as current state.

Implemented: post-SDK 960×720 serialized input → epoch-protected Q14 affine →
2048×1024 four-bank external time-surface SRAM interface. A separate native
16×16 pulse-aperture AER remains a different boundary.

Recommended restricted mode GLOBAL_AFFINE stores one uniform matrix per epoch;
regional default mode is retained. Production sources are under
`../results/delta-world-closure-20260925/snapshot/final/a5/closure_deployment/`.
Read the root `DEPLOYMENT_CONTRACT.md` alongside a5 READY.md.

Validated same fixture: 28,672 events, 28,530 mapped plus142 unmapped, identical
27,340 final cells. Publication-normalized comparison: 277,057→125,871 total
cycles (54.57%); configuration151,235→49; service125,822 unchanged.
Coefficient payload2,592,000→240bits; world payload8.75MiB unchanged.
This is setup amortization, not steady-state event throughput improvement.

Genus fixed global target: 8,157 cells,22,052.912 library area units,
worst reported5ns setup+94ps, vectorless1.0268mW. External map SRAM excluded.
321 undriven hierarchical pins were independently attributed to120 unused
loader bits+201 disabled ingress bits, with no live leaf fanout. See root
PHYSICAL_WARNING_REVIEW.md. This is not formal/routed/hold signoff; do not
compare area to the different native top.

World image quality HOLD: original20ms affine failed all4 confirmation windows.
Component-separated direct/chain models still fail aggregate confirmation.
Exploratory4ms probe passes k1..5, failsk6 and has rank-split/coverage caveats.
Do not claim calibrated world coordinates or all-window success.

User authorized goals/autonomy; concrete code/criteria/measurements/recommendation
are agent work. User adoption is not yet recorded. Preserve previous failures,
user dirty changes and immutable baseline. No push/submission was performed.

Existing eight-worker tmux pool is `ai-semi-audit-20260925:agents`; workers were
dispatched in isolated `/tmp` worktrees. Final persistent snapshots, not `/tmp`,
are recovery sources. Original SDK artifacts remain in the previous campaign
`../results/delta-integration-20260925/`; do not redo its75M-event export.

Windows distribution: AI-semi/2026-09-26_DELTA_계수공유_검증.
23files matched hashes; evidence.tar.gz contains2169 verified files, licensed
Liberty/cache excluded. Root WINDOWS_COPY_RECEIPT.json records the copy.
Git changes are saved on disk, not committed/pushed; no existing user data was removed.
