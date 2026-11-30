# DELTA to world integration campaign — 2026-09-25

User authorized implementation and verification of the six-step Q&A/SDK plan.
Do not alter archived audit sources or team original repositories. New work is
isolated; user attribution is authorization/goal, not agent-written algorithms.

Sources: ../project-audit-20260925/PROJECT_STATUS_KO.md and QNA3_REVIEW_KO.md;
stage2 ce9ccc31; main ecb6c256; original official DVS archives and SDK.

Gates before implementation selection:
1. Preserve raw packet, group/frame timestamps and decoded event semantics.
2. No fabricated per-event times, pose truth, calibration, or lossless claims.
3. Supplied/reference-pose geometry and estimated-pose quality are separate.
4. Same events/settings baseline versus candidate; preserve loss and metadata.
5. Synthetic/crop/full sensor, functional RTL/generic synthesis/physical PPA
   remain separately labelled. Record failures and unavailable inputs.

Work allocation (separate worker worktrees):
- a2 SDK decode/export practical path and official data ingestion.
- a3 Independent packet/time semantics auditor, synthetic parser fixtures.
- a4 Geometry/calibration/orbital limits and reference mapping experiments.
- a5 16x16 shared-affine to map writer RTL integration and native tests.
- a6 Independent integration scoreboard/backpressure/reset/epoch testbench.
- a7 Traffic/bandwidth comparison harness; use real decoded input when available.
- a8 World map scale/memory and visualization/quality comparison harness.
- a9 Tools/physical feasibility, repeatable regression and independent claims audit.

Root owns input contract, dependency coordination, integration and final report.
Initial safe scope: existing architectures, no remote writes or publication,
no installs or permission circumvention. Escalate real environment restrictions.
Stop each hypothesis when disproven; do not tune toward a desired winner.
