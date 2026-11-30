# Candidate-blind source inspection — 2026-09-28

Head rendered fixed ordinal bins [0,1,16,32,64,96,128,160,192,224,256,288,
352,416,480,514] from a2 cached count arrays, without candidate warps/residuals.
source_contact.png/json retain the display and exact source cache hashes.

Observed: bins0/1/16/32 contain sparse scattered points without recognizable
scene structure at this display scale. Bin64 has faint partial edges. Bins96+
show repeated same static apparatus/boards with substantial image-plane roll;
bins256/288 are low-contrast/sparse. Later views repeat the recognizable objects.
This is visual evidence only: scattered events are NOT proven sensor noise,
and camera motion/metric pose is NOT measured by these thumbnails.

Consequence for protocol: raw-bin0 cannot simply be assumed a usable visual
anchor. A full-record candidate may need an explicitly selected first observable
anchor from image evidence BEFORE registration scores, while preserving all
initial/no-support frames as unlocalized or independently justified filtered
events. Do NOT connect weak/unobservable frames by identity just to obtain100%.
Do not label an anchor change/rejected startup events as fully registered raw
record. Report full accounting separately from observable-scene support.

Possible bounded next improvement if current candidate fails: establish an
input-observability criterion (distributed stable features/structure, not model
residual or final accuracy), then anchor first eligible view and test temporal
tracking plus reserved long-range revisits. Any noise filter must report every
removed event and its criterion; no after-the-fact favorable cropping.
