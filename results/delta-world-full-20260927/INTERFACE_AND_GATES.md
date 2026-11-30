# Root integration contract and independent cautions — 2026-09-28

Producer may retain native schemas; export a documented adapter to this meaning.
Frame index is original consecutive SDK/cache order, not optical frame time.
Source ordinal intervals are half-open [start,stop), preserve order, and cover
all75,329,889 records exactly once including no-signal/invalid-transform bins.
For each frame: reference ID, source ranges, estimated3x3 transform, validity,
fit status/failure reason. Coordinates are ORIGINAL960×720 sensor pixels,
x right/y down, column [x,y,1], transform source→fixed anchor. If downsampled
tracking, explicitly lift units before export. Canvas offset is separate and
applied once, not hidden in the fit or automatically recentered per frame.

Do not require independent point identity by asserting it: save identities/split
provenance, detect multiscale duplicates and disclose ambiguity. One root/global
anchor-connected component is required for a full fixed-world claim; discarded
or disconnected segments are retained with frame/event fractions.

Reserve validation observations/track identities outside all fitting, loop
optimization and model selection where possible. Evaluate nonadjacent revisits
held out from graph optimization. If the recording lacks observable reoverlap,
state that drift cannot be directly verified; closing a tree to itself is not
independent drift evidence. A chart atlas with unverified interchart relations
is not a global map. Invalid→identity must remain invalid.

Prevent trivial low error from accumulated scale collapse: pin anchor gauge and
report composed Jacobian/area/condition, not merely each adjacent edge. Score
symmetric transfer error in ORIGINAL SENSOR pixels for two observed frames,
via inverse(H_j) H_i, in addition to anchor residuals. Do not rescale canvas
after seeing scores to pass a pixel threshold. Optimized loop residual is a
training diagnostic, not independent validation.

These are root/reviewer proposed safeguards, not external competition numeric
requirements or the user's own past decisions. A6 owns the executable gate
protocol; preserve its declared values and any justified revisions/versioning.

Pre-result review of worker protocols: a4's95% event coverage/90% eligible-edge
criterion is at most HIGH_COVERAGE_PARTIAL, not FULL. Root full registration
requires every nonempty frame supported in one anchor-connected chart; coverage
accounting can independently pass even when registration fails. A4's3/4 cache-px
gates at half resolution mean6/8 SENSOR pixels, not a6's4 SENSOR-pixel target.
Report both honestly; root common evaluation remains in sensor units. A4 raw
int32 Q14 export is not proof of matrix16/offset28 hardware representability.
A5 must check actual width and canvas range per adopted transform.
For2x2 pooling, declare pixel-center origin as well as scale and test the full
coordinate conjugation. No silent half-pixel convention changes across workers.
