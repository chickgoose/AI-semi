# Autonomous existing-candidate improvement campaign — 2026-09-14

## Provenance and active scope

The user explicitly superseded the first-checkpoint stop and authorized diagnosis,
implementation changes, comparison and verification of existing worldmap candidates.
They request truthful improvements over preserved baselines, not a predetermined
winner, and accurate separation of user goals from agent implementation/selection.
This is a current authorization, not evidence of any Sep9 human decision.

Head-agent decisions recorded before new candidate performance results:

- Keep original a1 worldmap models/RTL/test/results immutable; use an isolated
  campaign rooted at `/tmp/worldmap-improve-20260914` and per-worker directories.
  This execution locator is temporary; final evidence will use repository-relative paths.
- Compare all three frozen representations at ERP512x256, oct512x512, cube6x256x256.
  These are historical experimental configurations, not imposed application optima.
- Preserve signed24/Q30 mapper semantics, supplied Q16 rotation and two uint32
  ON/OFF counters. First seek exact-address/error/count equivalence, not quality loss.
- Existing sampled 0.5-degree gate remains only historical context. Preserving the
  exact mapping preserves its measured quantization results, not a global error bound.
- Primary measurement boundary: supplied ray/pose -> rotate -> map -> count memory,
  ready/valid backpressured traffic. No claim of full camera/AER no-loss closure.
- Development usefulness screen: at least 10% improved measured service capacity
  or allocated RAM payload over the corresponding preserved implementation, with
  all correctness gates passing and resource/latency costs disclosed separately.
  This is an agent-chosen screening goal for a bounded experiment, not an organizer
  requirement, a human numeric choice, or permission to tune evaluation after results.
- Keep all non-dominated tradeoffs visible. No fabricated conversion between generic
  cells, RAM bits and physical PPA. Prefer an exact-function improvement with no
  resource regression; otherwise explain the measured price and qualify recommendation.
- Dev/confirmation seeds and schedules will be sealed by the workload worker before
  variant evaluation; no candidate-specific input filtering. Old Sep9 input reuse is
  regression evidence, not unseen testing. No artificial UZH time compression.

## Prioritized hypotheses and bounded stopping rules

| Owner | Hypothesis | Expected benefit/cost | Verification and stop rule |
| --- | --- | --- | --- |
| a2 | Restore recorded tools from accessible packages/caches | Enables comparable execution; no candidate benefit | Versions/hashes; report unavailable environment, no silent version substitution |
| a3 | Run independent ERP azimuth/elevation searches concurrently using existing distinct arithmetic | Fewer cycles; changed FSM/register control, possibly different timing path | Exact signed24 boundary/address/error ABI; abandon or correct diagnosed mismatch, no altered quality oracle |
| a4 | Allocate six cube faces rather than padded eight; allow memory result-retire/input-refill separately | Lower allocated bits and possibly better memory acceptance; depth guard/control cost | A-only/B-only/AB ablation, same-address/polarity/stall/reset/saturation/invalid-depth tests |
| a5 | Produce two exact cube quotient bits each iteration | Fewer cycles; larger/deeper combinational divide logic | Unroll1 vs2, odd log dimensions, exact endpoint/tie/extreme behavior; report logic cost, no Fmax inference |
| a6 | Independent differential verification of baseline/variants | Detect algorithm/handshake bugs | Read-only DUT; common frozen and independent inputs, no oracle fitting |
| a7 | Continuous source exposes existing path capacity | Removes measurement serialization, not a hardware improvement | Same revised harness for baseline and variants; count/queue/order/stability and all RAM contents |
| a8 | Freeze common dev/confirmation workloads and semantics | Prevent cherry-picking; no algorithm performance claim | Separate correctness errors and valid-event service, shared candidates and seeds |
| a9 | Same-tool component cost and independent tradeoff audit | Quantify implementation cost without pretending full PPA | Mapper generic synthesis same flags, memory allocation/ports separately; no huge FF RAM proxy as SRAM |

Do not call the continuous-driver correction an architecture speedup. Do not call
cube padding removal a reduction in logical represented information. Actual memory
write and result handshake are distinct. Startup scrub and drain/probe are reported
separately from steady service. A scoreboard queue is verification storage only.

If the first changes yield a meaningful verified improvement, stop broad exploration
and complete independent rerun, source/config/input/command receipts and final report.
If a change fails, document a concrete cause and use its ablation/alternative rather
than changing the input selection or inventing success. No requirement to touch AER
or pose predictors if these bounded existing-candidate improvements succeed.
