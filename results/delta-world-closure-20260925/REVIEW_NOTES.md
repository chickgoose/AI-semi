# Live head-agent review

2026-09-25 new work, not retroactive user decisions.

- Fixed-anchor direct affine fails all four confirmation image gates in a4
  run002_full. Preserve failures; near-window hardware execution does not prove
  far-window scene accuracy. The projective candidate also does not pass all.
- Chain score is currently diagnostic because per-pair heldout endpoints may
  participate in adjacent fitting. Do not rank as independent confirmation.
- +512 Q14 alone minimally requires25 signed bits, not26; the chosen28-bit
  uniform offset is safe. Every table/loader/wrapper/TB port must agree.
- 2048x1024 bank addressing requires19 address bits. With32-bit time the cell
  uses35bits (8.75MiB); with35-bit time38bits (9.5MiB). Do not mix estimates.
- Multiwindow fixed-reference claim requires each window's own transform, not
  a repeated earliest-development transform. Failed image gates remain visible
  even if their matrices execute bit-exactly in RTL.
- Root opt-in GLOBAL_AFFINE optimization uses one uniform transform per epoch.
  It does not support regional variation; no general architecture replacement.
  First differential PASS1536events, payload2592000->240bits and config
  commands10802->3/epoch; NOT total-chip/throughput/energy savings.
- Independent memory expected state must originate from accepted events and
  expected arithmetic/actions, not merely replay actual DUT write payloads.
