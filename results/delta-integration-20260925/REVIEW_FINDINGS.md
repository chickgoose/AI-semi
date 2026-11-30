# Independent findings during implementation

2026-09-25, integration_contract_review:
The initial a5 CONTRACT v1 incorrectly describes coefficient reference release
at world output handshake. Existing region_affine_shared_lane.v terminal_retire
occurs when coefficient lookup response is accepted into the transform stage.
The shared top decrements the matching pose count at that point. Coefficient
reuse is safe after required data have been latched, even if output stalls,
but pose_outstanding==0 does NOT indicate transform or memory drained.
Action: correct wrapper contract and verify drain independently; do not change
safe vendor lifetime logic merely to match an inaccurate comment.

Second mismatch: source affine consumes absolute held_sensor_x/y, not
region-local x/y. Region ID selects coefficients but does not subtract region
origin. Correct CONTRACT and coefficient generator expectations. Nonzero
origin/region tests must catch this (identity tx=0 at x=8 yields world x=8).
