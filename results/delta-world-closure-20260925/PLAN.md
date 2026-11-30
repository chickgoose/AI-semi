 # DELTA fixed-reference closure — new work, 2026-09-25

Previous results/delta-integration-20260925 is frozen. Goal: connect real estimated transforms to one fixed image-plane reference and actual RTL memory writes, complete feasible mapped synthesis, and record unresolved physical calibration honestly.

External OT requirement: fixed-position rotating sensor, pixel-to-larger-world-memory mapping. Supplied DELTA includes optical offset/parallax and lacks verified calibration/pose; a reference-image planar chart is a bounded integration demonstration, not proof of calibrated full-world accuracy.

Development targets chosen by head agent now, not by user retrospectively: preserve source ordering and metadata; no phantom/duplicate accepted events; exact fixedpoint/integer RTL oracle; memory modulo timestamp/equal-time polarity semantics; fixed predefined seven Sep22 windows with earliest anchor; report all windows and failures; primary current-to-anchor direct affine plus projective/chain diagnostic. Canvas2048x1024 offset512,128 development only; 28bitQ14 offsets if needed. Hardware accuracy and registration residual separate.

No winner predetermined. First2 nonanchor windows development, last4 confirmation. Previous inspected data reuse explicitly labeled. Offline image aggregation/fitting has data-availability latency; do not claim onlineprediction. Input backpressure simulation is not physicalsensor capacity.

Eight tmux workers: a2 inputs, a3 independent audit, a4 fixed-reference estimator, a5 integratedRTL/serializedadapter, a6 independentverification, a7 service/load, a8 independentevaluation, a9 physicalsynthesis. All work in separate existing /tmp worktrees under NEW closure_* directories; original code remains intact. Root freezes artifacts, reviews, reruns compact independentchecks and reports.

Criteria changes and failedruns remain retained. Actual measured same-boundary tradeoffs only; no memory-byte plus tech-independent-cell sum. User delegated implementation/criteria research; agent makes current engineering choices pending user adoption.
