# a3 continuous-v1 prefix diagnosis — read-only, complete

**Direct cause:** DSPB requires at least two valid supplied-pose forecast residual
samples for **every** expert before selecting any winner. At pose 10 the recorded
counts were **E0=4, E1=5, E2=1, E3=0**. E2 and E3 therefore blocked acquisition;
all eleven states explicitly report `bank_untrained` and no selected expert.

Evidence read only:
`/home/chickgoose/projects/a1/results/predictor-restart-20260914/continuous-v1/replay/{poses.jsonl,predictions.bin.seal.json}`.
The 11-line pose ledger SHA-256 matches the seal:
`74e509f7e5ef24a74565beaa7c3a98267ff5efe82b3399939c120ab30e166e70`.
Inspected integrated dspb.py matches the seal's bound implementation hash.

## Actual expert behavior

| Expert | Final credits | Newly built functions over poses 0–10 | Recorded credit obstruction |
|---|---:|---|---|
| E0 current CAV | 4 | 10 valid, 1 insufficient history | Four >5 ms target horizons; one target longer than preceding interval; startup |
| E1 EWMA rate | 5 | 10 valid, 1 insufficient history | Four >5 ms target horizons; startup |
| E2 bounded RG3 | 1 | Valid only at poses 7, 8, 10 | Direction gate at poses 2–6; horizon at pose 9; past-pose residual gate at pose 10; startup |
| E3 signed speed | 0 | **Never valid** | Two insufficient-history states, seven dominant-axis failures, two axis-coherence failures |

E3 is a proven independent blocker, not merely a hypothesis from the screen's
`bank_untrained` reason. Its newly built states at poses 2,3,6,7,8,9,10 fail
dominant-axis consistency; poses 4,5 fail the 0.9 axis-coherence requirement.
These are ordinary frozen model validity gates. Invalid functions do not earn
credit, even if other experts are already trained or have small residuals.

E2 first becomes valid at pose 7 and earns its sole credit at pose 8. Its valid
pose-8 function cannot score pose 9 because the target is **5,000,006 ns** away,
six ns beyond the 5,000,000 ns bound. That same horizon rejection removes the
E0 supplied-pose score needed by E2's newly built residual gate, so the pose-9
E2 function is invalid. At pose 10 that invalid old function still cannot earn
credit, although the newly built pose-10 E2 function is valid. This is the
required delayed-credit order, not evidence of a missing same-edge update.

## Cadence: directly measured from those eleven serialized poses

Successive intervals in ns:
`4999476, 5001219, 5000682, 4999256, 4999915, 5000395, 4999465, 4999349, 5000006, 4999434`.
Four exceed the exact 5 ms forecast bound; six are below. Separately, at pose 5
the 4,999,915 ns target exceeds E0's preceding 4,999,256 ns interval by 659 ns,
and the receipt explicitly records `e0_horizon_exceeds_previous_interval`.
Thus cadence jitter demonstrably reduces credit opportunities in this prefix.

## Meaning and counterfactual limits

The seal records **FAIL_PREFIX, 1,379 events, 11 valid poses**, zero acquisitions,
and ten subsequent valid commits without lock after pose 0. Pose timestamps
span 21,819,287 to 71,818,484 ns. The failure is the frozen **engineering
promotion/acquisition policy**, not an organizer requirement, numerical error,
overflow, divergence, or scored accuracy failure.

No first lock occurred, so the post-lock 10% fallback gate was **not evaluated**
(`events_after_first_lock=0`, fallback fraction null). Source EOF was not reached;
full-stream score is unavailable. This result must not be described as full-stream
accuracy loss or a measured 100% post-lock fallback rate.

Counterfactual inference only: a wider forecast horizon could admit some currently
rejected targets, but does not by itself make the recorded invalid E3 functions
valid. More poses might eventually produce credit; this prefix cannot establish
when or whether that happens. Removing E3, changing the all-expert training rule,
widening bounds, or extending the acquisition deadline would change the frozen
candidate or promotion policy; none was tried or is justified as a passing result.

Commands: bounded standard-library Python parsed only the 11 existing pose records
and seal, counted score/function reasons, subtracted recorded timestamps, and
checked SHA-256; source inspection used `rg` against existing integrated code.
No predictor execution, additional real-data access, tuning, score, or code edit.
