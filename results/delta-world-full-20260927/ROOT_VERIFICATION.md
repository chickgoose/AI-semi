# Head verification and decision boundaries — 2026-09-28

Head reran A5 `test_adapter.py` (6tests PASS,1.694s) and A4 `test_graph.py`
(10tests PASS,0.560s) using PYTHONDONTWRITEBYTECODE=1 and OPENBLAS_NUM_THREADS=2.
Unit pass does not imply full-world registration. Commands:

```text
python -m unittest discover -s /tmp/ai-semi-worldfull-a5/worldfull_a5 -p test_adapter.py -v
python -m unittest discover -s /tmp/ai-semi-worldfull-a4/worldfull_a4 -p test_graph.py -v
```

The rigid candidate is an image-plane SE2 constrained estimator feeding the SAME
Q14 affine arithmetic family, not a calibrated SO3/ERP mapper, new sensor IP or
an on-chip pose estimator. Coefficients are derived OFFLINE from whole recording.
No real-time/causal end-to-end statement follows from hardware arithmetic tests.
Sep22 and Sep15 use DIFFERENT fixed references72 and62 respectively; two passing
within-recording diagnostics would not establish a common inter-recording map.

Metric rules for final report:
- Input conservation includes explicitly unregistered events, not all mapped.
- Connected-event fraction is not correct-location fraction or recallGT.
- Feature proxies can support numerical consistency but not physical identityGT.
- Raw-vs-rigid uses matched common observations and also all unresolved counts.
- Old unconverged affine is failure evidence, not fair final comparison baseline.
- Corrected-affine/rigid comparison changes model and accepted topology; the
  rigid same-edge initialization/optimization ablation isolates optimization.
- More map cells trade memory for reduced boundary rejection, not improved pose.
- Q14 subpixel error does not imply identical rounded cell addresses to float.
- Sampled real RTL replay and all-input software replay are different evidence.
- SRAM bit payload, postroute logic costs and totalchip PPA remain separate.

The supported engineering recommendation is the rigid fixed-reference software
front end plus confidence/invalid accounting and parameterized Q14 map writer,
only within measured scene/2D-model scope. FULL all-nonempty-bin registration
cannot be approved while unobserved/disconnected intervals remain. No identity
fill or fabricated interpolated pose is allowed to manufacture that approval.

Task stop rule: complete bounded fresh-record confirmation, independent common
verification, widened-canvas arithmetic, visualization, and one physical-flow
repair. Preserve unresolved limits and deliver the strongest supported result;
do not chase a100% number with new permissive gates or unlimited model sweeps.

Final persistence check: root reran the same adapter and graph unittest suites
from `snapshot/final/a5` and `snapshot/final/a4`:6/6 and10/10 PASS respectively
(0.645s/0.644s). This verifies these unit suites survive snapshot relocation;
it does not assert every experiment runner is path-independent.

Final visual challenge produced a read-only lag audit. Sep22 lag>=50 median8.86px
and0/17 pair passes contradict any claim that the good pooled/local error closes
global world registration. This evidence takes precedence over optimistic labels
in candidate-produced reports. Sep15 lag>=50 is better (2.69px,13/15) but sparse.
Both graphs still contain explicitly unregistered spans. Head recommendation is
therefore developmental rigid baseline, with FULL and deployment acceptance HOLD.

Independent Sep15 integration review reproduces six saved RTL cases and source
coefficient conversion without functional discrepancy. Its full-source audit is
receipt/map conservation plus30 source payload checks, not a second86M replay.
