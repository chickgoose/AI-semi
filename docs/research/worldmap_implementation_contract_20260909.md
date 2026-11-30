# Worldmap implementation and selection contract v1

Frozen before candidate measurements, 2026-09-09. User now authorizes implementation and winner selection. Prior design-only restriction is superseded for these worldmap candidates, not for unrelated C1/C2 or team RTL.

## Scope and ownership

Implement a standalone reproducible package `worldmap/`, tests `tests/worldmap/`, RTL `rtl/worldmap/`, reports `results/worldmap/`. Preserve existing baselines and user files. Head integrates worker files; workers edit their own a2-a9 worktrees only, disjoint paths. No external pushes or team-repository edits. Standard library Python preferred so fresh execution has no hidden dependency. If numerical dependencies are necessary document exact environment, do not silently replace algorithms.

Geometry and perception are DIFFERENT cohorts, not one misleading score. Fixed center, arbitrary SO(3), sensor 240x180, persistent world-direction memory larger than source. Same event occurrence pose for every geometry candidate. CAV/predictor is held fixed, not redesigned in this campaign.

## Geometry Python API (a2 owns worldmap/geometry.py)

Grid is a dict `{'kind': 'erp'|'cube'|'oct', 'width': int, 'height': int}`. For cube dimensions are PER FACE and total cells = 6*width*height. Cube face ownership and basis documented by a2 before RTL consumer use.

- `project(ray, grid, method='reference') -> int`: nonzero 3-tuple, flat address.
- `unproject(address, grid) -> tuple[float,float,float]`: unit representative direction.
- `project_fixed(ray_int, grid) -> int`: signed integer direction, direct quantizer authoritative for RTL comparison; ERP constants finite and documented.
- `cell_count(grid) -> int`.
- `angular_error(ray, representative) -> float` radians.

Reject zero ray and invalid grid. Clamp positive endpoint consistently; deterministic face/axis/fold ties. Separate finite-arithmetic exactness from angular error versus real-valued geometry. Direct ratio coding is division-like, not cost-free. No falsely expensive ERP-only baseline: include nontrig ERP classifier.

## RTL ABI (a3 oct/cube; a6 ERP)

Modules `wm_octa_mapper`, `wm_cube_mapper`, `wm_erp_mapper`. Ports: `clk,rst_n,in_valid,in_ready,in_x,in_y,in_z,out_valid,out_ready,out_addr,out_error`. xyz signed [23:0], address [31:0]. Synchronous active-low reset. Invalid zero ray produces one result with out_error=1. Output held stable while valid and not ready. One in-flight event is acceptable: document actual latency and initiation interval; never claim 1/cycle just from a clock frequency. Oct/cube parameters WIDTH_LOG2, HEIGHT_LOG2; ERP same. Default dimensions selected by measured angular quality but small dimensions supported for exhaustive tests. a6 may generate finite ERP constant include files and provide independent reference of those exact constants. Head owns rotation and commit integration. Do not add uncharged hidden queues or IDs used for arbitration.

## Candidate-neutral geometry workloads (a4)

`worldmap/workloads.py`: `geometry_cases(seed=20260909) -> list[dict]`, each with `name`, `rays` (list of 3-tuples), `family`, `metadata`. Include uniform sphere, all signed axes, folds/seams/poles and near boundaries, arbitrary pan/tilt/roll rotated 240x180 calibrated rays, reversal and low/mid/high angular motion. Tiny default <=30k rays, standard expanded <=200k, no post-outcome parameter tuning. Freeze dev seed 20260909, held-out seed 20260910. Explicit synthetic source; real UZH is separate supporting workload with file SHA, calibration and occurrence-time alignment. Do not claim hypothetical/synthetic events were transported through C0 RTL.

## Perception implementation (a5) and independent assay (a7)

Use actual causal contrast-link/gradient estimators, not a toy count blur presented as adaptive contrast mapping. API in `worldmap/perception.py`: `evaluate_stream(observations, mode, config=None) -> dict`. Modes `fixed`, `adaptive`, `dual`; a5 and a7 agree detailed per-observation schema immediately via /tmp/worldmap_perception_schema_20260909.json. Schema must separate truth from consumer inputs. Prediction error is scored BEFORE each update; no truth leaks, no tuning on held-out seed. Return serializable metrics plus config/state cost/update counts. Fixed supports sufficiently fine basis to be a real control; adaptive needs coarse/fine directional observability and future-in-sequence evidence; dual needs genuine change delay scored. If an essential mechanism cannot be honestly implemented, report NOT_IMPLEMENTED rather than substitute a cosmetically similar method.

Synthetic fixed-center geometry/contrast scenarios have known ground truth; keep ideal contrast-link estimator assay distinct from full threshold-generated sensor and UZH raw-event pipeline. Independent assay compares at identical observations, noise, state/update budgets where possible; genuine change, rank-one motion, pose bias, reversals, stationary scene and temporary distractor. Existing reconstruction algorithms are controls, not claimed reimplementations of whole EPBA.

## Measurements and selection (head + a9)

Freeze map sizing sweep before observed results: ERP (512x256,1024x512,2048x1024); oct (256²,512²,1024²); cube per-face (128²,256²,512²). Report both error versus total cells and resource cost at common sampled maximum angular target 0.5 degrees. This finite sample gate is NOT a proven global worst-case bound. Dense directions and adversarial boundaries are co-primary, not only data-weighted mean. If a quality-matched pair is unavailable, NO_QUALIFIED_WINNER rather than relaxing tolerance.

Geometry correctness requires all addresses legal, fixed/reference quantizer relationship explained, independent oracle agreement on declared finite quantizer, RTL ready/valid/reset/zero/extreme tests, no missing/duplicate accepted outputs. Report throughput and latency separately, Python runtime is software only, generic synthesis area is not 45nm PPA. Geometry model-frontier winner may be separate from RTL-screening winner and overall hardware winner remains HOLD without comparable mapped evidence.

Perception promotion requires >=5% held-out improvement in declared primary spatial/predictive error and <=2% worst-family regression, no truth leakage, and explicit memory/compute tradeoff. This is an engineering screening gate, not an organizer rule. Otherwise retain fixed baseline. For dual map also score true-change delay; no victory by freezing the old map. Declare candidate coverage and missing end-to-end features.

Archive config, seeds, inputs/source SHA, command, environment, output SHA and independent audit. No tests result-dependent rewriting. Fix correctness bugs with reproducer and rerun affected shared cohort; do not optimize specifically for held-out outcomes.

## Pre-measurement clarification v1.1

Geometry model winner = smallest tested total cell count passing the 0.5-degree sampled maximum in EVERY shared synthetic family at both frozen seeds; ties choose smaller overall RMS, then stable kind order. This is a sampled representation/storage winner, not a PPA winner. Fixed arithmetic ray input: scale each finite nonzero ray by `(2**22)/max(abs(component))`, Python round-to-nearest ties-to-even; full signed24 extremes are additional protocol tests. Score original ray versus decoded fixed result as well as float projection to isolate arithmetic effects. Runtime and analytical operation counts do not establish hardware power.

Perception primary = equal-family mean of causal PRE-UPDATE contrast prediction MSE on the held-out seed, not fitting error or raster contrast. Every family uses the same observations and valid scoring masks across modes. Candidate promotion requires >=5% mean reduction and each family's MSE <=1.02*baseline MSE +1e-12. A baseline MSE <=1e-12 uses absolute allowance1e-12 instead of percentage division. Report spatial gradient truth error separately; a primary predictive win alone is not proof of full reconstructed panorama fidelity. All configurations frozen before held-out scoring, no sweep on that seed.

Pre-score integration clarification v1.2: perception uses common Y-up longitude=atan2(X,Z), latitude=asin(Y), east/north tangent gradient. Gradient truth uses `(dL/dlongitude/cos(latitude), dL/dlatitude)`, with explicit pole policy. All modes use maximum local link0.25rad to include the already frozen HIGH0.160rad observations; input amplitude/noise are unchanged. Zero-displacement stationary observations remain accounted and predict zero contrast without claiming spatial information. Invalid eligibility must be reported, never silently remove a difficult family. Actual local gradient/readout change, not an unrelated promotion marker, is authority for true-change delay. These corrections are due to independently found API/domain incompatibility before any head perception scoring, not fitting thresholds to outcomes.
