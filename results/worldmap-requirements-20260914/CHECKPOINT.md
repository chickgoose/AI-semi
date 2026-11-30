# Existing world-map candidates: first requirements decision checkpoint

Prepared 2026-09-14 (KST). Status: **AWAITING USER CRITERIA**.
Scope: requirements/evidence review and minimum test planning, steps 1–3.
No final selection, candidate redesign, new RTL run, synthesis, or physical claim.
All paths below are repository-relative unless explicitly described as Git objects.

**Subsequent scope change, Sep14:** After this checkpoint was prepared, the user
explicitly authorized autonomous improvements, reversible candidate changes and
comparison without waiting for criteria at each step. The checkpoint below is
retained as historical review, not the active stop instruction. New decisions,
implementation and evidence belong to the separate improvement campaign, not Sep9.

## Preserved evidence and work performed

- Sep9 source/config/results remain unchanged. Existing 120-file seal reused.
- Archive `results/worldmap/worldmap-source-evidence-20260909.tar.gz` SHA256:
  `88445c982b0c0c6d29baafae8378b2e0947dcebcef242bcad758b4db5371f28f`.
- Manifest `results/worldmap/evidence-manifest.json` SHA256:
  `f8a660da12f1b62c59c3d6211415decf0d473d642315d533af22093e3a225d1d`.
- This checkpoint does not overwrite or extend that historical seal.
- New input-only characterization: `results/worldmap-requirements-20260914/analyze_saved_load.py`;
  SHA256 `ffd4490f61c1bddf50fa1d890ff365d0c857d5171d491f6d5a498e43615f0ca9`.
  Run from repo root: `python3 results/worldmap-requirements-20260914/analyze_saved_load.py`.
- Saved stdout: `results/worldmap-requirements-20260914/saved-input-load.json`;
  SHA256 `2a13e0cdaefa64913aed499b69ade36952f6b9702afc90a1164b91ca6fc5eb30`.
  Only existing sealed 100 ms JSON inputs were read, not full raw UZH files.
- Eight tmux workers performed separate read-only reviews; the head integrated them
  and performed the input-only measurement. No user authorship of these analyses implied.
- Existing dirty/untracked user files preserved. No checkout, commit, push, installation,
  external transfer, or team-member RTL edits.

## Existing comparable candidate points

| Metric | ERP 512x256 | Oct 512x512 | Cube 6x256x256 |
| --- | ---: | ---: | ---: |
| Sample maximum angle, degrees | 0.4971829412 | 0.4541329699 | 0.3165142729 |
| Sample RMS angle, degrees | 0.27610 | 0.17275 | 0.15392 |
| Logical cells | 131072 | 262144 | 393216 |
| ON/OFF logical payload | 1 MiB | 2 MiB | 3 MiB |
| Payload under current power-of-two RTL array sizing | 1 MiB | 2 MiB | 4 MiB |
| Mapper-only Yosys generic cells | 33672 | 2947 | 2678 |
| Observed mapper latency, cycles, no sink stall | 2–18 | 1–10 | 1–9 |
| Observed mapper acceptance interval, cycles | 2–18 | 2–11 | 2–10 |

All have Python/fixed models and mapper RTL. Quality uses the same 36,350 supplied
world rays total (18,175 per seed), eight input families, three predeclared sizes
per representation. It is not a global angular bound. All old samples are now seen;
do not call their future reuse a new blind holdout. Zero/axis specials affect timing
minima; the 15-vector main mapper screen is not a sustained-throughput guarantee.
Generic cells exclude rotation and memory and are not technology area/power/Fmax.
Allocated payload is source-derived at these points, not measured SRAM macro area.

Existing full rotation->mapper->count-memory runs use DIFFERENT, larger profiles:
ERP1024x512, Oct1024x1024, Cube6x512x512. Allocated payloads are 4/8/16 MiB.
Each had 160 accepted, 158 successful results and 2 intentional errors, full array
comparison. Observed acceptance-to-result-retire latencies are respectively
5–25/3–16/4–15 cycles under that harness's output stalls. Do not transfer these to
the smaller comparison points. The source driver waits for each result before
sending the next input; those results do not establish continuous service capacity.
Existing mapper/oracle/reset/stall/memory proofs are reused, not rerun for counts.

ERP favors storage; cube favors sampled quality and mapper generic logic/cycle
behavior; oct is intermediate. None dominates on all these measured axes.
Keep all three available. Baseline preservation is not a new user adoption decision.

## Old ERP is not implementation-identical

Actual old functional receipt: Git commit
`a00b249af2c7cc713702a3a0be1cf89524534209`, path
`benchmarks/redred_cluster2_cav_bridge/results/official_uzh_cluster2_cav_result.json`.
Its per-source hashes are authoritative, not merely the branch name.
Old path: Shapes 4x4 patch, 8503 events, 8420 world-mapped CAV results and 83 excluded
sensor-fixed bypasses; floating unit rays, Z-up ERP `atan2(Y,X)`.
Sep9 primary comparison: already supplied world rays, signed24/Q30, Y-up ERP
`atan2(X,Z)`. Sep9 supporting UZH uses offline GT-bracket SLERP, NOT causal CAV.
Matching 512x256 dimensions is not matching pose, population, arithmetic or axes.
If testing equivalence, explicit OLD->NEW tuple basis is `(oldY, oldZ, oldX)`;
compare physical directions after documenting frame and boundary ownership.
Use Sep9 preserved ERP RTL as the hardware comparison baseline. Old CAV is a
separate software semantic reference unless a common upstream arm is selected.

## Requirement classes

- External, user-provided OT/QNA transcript: fixed camera center with changing
  direction; sensor n*m to larger N*M world memory (`n*m << N*M`, no numeric ratio);
  initially supplied motion; educational 45 nm PDK/library range; check timing;
  vectorless power baseline; whole-system objective, core first. Post-layout/PVT/
  activity power encouraged when feasible. No numerical clock, SRAM, rate, latency,
  loss or quality specification is established. Local QNA inquiry is not an answer.
- Dataset/project choices: 240x180 UZH; current map stores direction-cell ON/OFF
  event activity as two saturating uint32 counters. Not brightness, depth, occupancy
  or a 3D positional map. No application-required count width/lifetime established.
- Historical agent goals: 0.5-degree sampled maximum; minimize logical storage
  after passing. Not organizer requirements or recorded user choices.
- Pending: application quality domain/ceiling, map size requirement, operational
  load and queue/loss/startup/latency contract, physical clock/memory/logic budgets,
  and primary objective. No fabricated aggregate bits-plus-cells cost metric.

## Available load evidence

Native occurrence interval [0.1,0.2) seconds, not time-compressed:

| Dataset | Events | Mean events/s | Max same timestamp | Max events/1us | /10us | /100us | /1ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| shapes_rotation | 1018 | 10180 | 2 | 3 | 4 | 7 | 30 |
| boxes_rotation | 7731 | 77310 | 3 | 6 | 18 | 44 | 206 |

Sliding windows count `(t-span,t]`. Peaks divided by duration are local densities,
not sustained hardware rates. Historical source inventories report approximately
0.387 and 3.105 million events/s across the full recordings; the saved early segments
are much lighter. Full-source peaks were not recovered or newly measured here.
Historical C0 full-boxes reference counts/claims are not worldmap RTL evidence.

## Proposed gates and minimum tests — NOT YET ADOPTED OR RUN

First require candidate-neutral correctness and accepted-input accounting. Then
an agreed quality ceiling/domain and specified service envelope. Optimize a chosen
resource only among feasible candidates. If no physical budget is available, keep
memory, generic logic, cycles and accuracy separate and make a conditional choice.

| Uncertainty | Minimum proposed work | Why reuse alone is insufficient | Decision effect |
| --- | --- | --- | --- |
| Comparable boundary | Freeze common frame, ray/pose precision, profile, polarity, sink and input order; use existing Sep9 ERP RTL baseline | Old CAV uses different upstream/axes | Prevent false before/after claims |
| Quality-to-RTL linkage | Replay preserved 36,350 fixed rays through ALL THREE unchanged mappers at chosen existing sizes, compare per-candidate oracle/address and decoded angular error | Existing full cohort is Python; RTL checks cover subsets and other profiles | Reject implementation mismatch; qualify sampled quality |
| Continuous service | Add continuous-ready/valid source, expectation queue and passive timing/accounting to existing rotation->mapper->RAM harness | Existing driver serializes beyond actual RTL readiness | Compare real acceptance/result rates and stalls under common cycles |
| Natural-time demand | Reuse existing input summary; if natural-time service is required, characterize additional/full timestamps without running all events through candidates; select windows by input load before candidate scores | Current 100 ms excerpts are too light; averages hide bursts | Define honest load envelope and queue/latency feasibility |
| Rotation numerical error | If whole rotation path is required, score reference pose rotation, fixed rotation and final cell separately | Fixed bit-exact proof is not real-valued end-to-end angle bound | Distinguish pose/arithmetic/quantization errors |
| Physical total cost | First reuse allocated bits plus mapper generic cells separately; only later use same library/corner and actual SRAM models if available | No mapped SRAM-inclusive receipts | Physical winner stays pending otherwise |

Candidate-neutral source test proposal: always-valid saturation plus deterministic
cadences 1/4/8/16/32/64 cycles and 16/64-event bursts, same valid nonzero ray sequence,
always-ready sink then a fixed stall pattern relative to measurement start. These
are proposed characterization workloads, not adopted requirements or UZH speedups.
Keep zero/overflow/pole/seam/fold/face/same-cell/polarity/reset tests as correctness
cases, with errors separately accounted. Freeze sequence length, measurement interval,
drain and exact schedules before execution. Keep RAM scrub and final probe out of
steady throughput denominator but report startup cost explicitly.

Track external arrival, DUT acceptance, map acceptance, actual RAM update and result
retirement separately; report mean/tail/max latency, acceptance/result events/cycle,
blocked cycles and existing in-flight high-water marks. Do not infer throughput from
inverse maximum latency or simulator wall time. Physical events/s needs justified clock.
An expectation queue is verification-only, NOT free DUT storage. A backpressured source
can prove accepted-event preservation, not lossless capture of a real camera that cannot
wait. Natural-time claims require an explicit finite input-buffer/loss contract; an ideal
backlog analysis may estimate required buffering but cannot claim it was implemented.

Harness-only work: vector adapter, continuous driver, scoreboarding, passive counters,
receipts. Candidate edits (out of scope now): extra DUT FIFOs, banking/ports, changing
precision/constants, memory refill rules or rotation/map algorithms.
Existing C0 wire->pixel/calibration ray->pose supply full top is missing. Full integration
requires those adapters and causal time/queue contracts; it is not a mapper-TB-only task.
Existing historical Icarus/Yosys executable paths are gone and tools were not found on
current PATH; restore/locate the recorded toolchain before tests. No installation or
remote license check was performed. No bounded completion-time promise is made.

## Current decision record

- User, Sep14: requests existing three candidates first, unbiased comparison and
  human requirements decision before final selection; no new candidate development.
- Agent, Sep14: reviewed evidence and characterized saved inputs; recommends staged
  gates/measurement above. Recommendations are pending, not user decisions.
- Pending user choices (at most three grouped questions):
  1. Is the current activity-count map with provisional 0.5-degree sampled mapper
     error a suitable first decision scope, or is a different application/map-size/
     end-to-end quality requirement necessary?
  2. Must the first selection establish real-time native-input capture with finite
     buffering, or first establish backpressured rotation->map->memory service and
     leave camera-loss closure pending?
  3. Among feasible candidates, prioritize allocated memory, service capacity, or
     mapper logic; if no priority/budget is justified, retain Pareto alternatives
     rather than force a winner. Actual hardware limits supersede proxy objectives.
- No numeric gate, resource priority or final adoption has been assigned to the user.
  New decisions must receive their actual future date, not Sep9.

## Primary supporting files

- `docs/research/worldmap_implementation_results_20260909.md`
- `docs/research/worldmap_implementation_contract_20260909.md`
- `docs/research/worldmap_geometry_schema_20260909.md`
- `docs/research/world_coordinate_bio_candidates_20260908.md`
- `results/worldmap/geometry-final-v2/geometry.json`
- `results/worldmap/rtl-screen-final-v3.json`
- `results/worldmap/pipeline-large-final-v1/pipeline.json`
- `results/worldmap/protocol-final-v1.json`
- `results/worldmap/regression-final-v2.json`
- `results/worldmap/fresh-source-replay.json`
- `results/worldmap/real-geometry-final-v1.json`
- `worldmap/pipeline_assay.py`, `worldmap/geometry.py`, `worldmap/uzh_workload.py`
- `rtl/worldmap/wm_rotate_map.sv`, `rtl/worldmap/wm_world_count_memory.sv`
