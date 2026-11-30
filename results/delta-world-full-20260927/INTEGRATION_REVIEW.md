# Independent integration review — 2026-09-28

Reviewer integration_contract_review read current A3/A4/A5 code without changes.
Source review caught integer-vs-string reference ID, diagnostic Q14 coefficient
order/rounding differences, forward cache-pixel metrics vs required symmetric
sensor-pixel metrics, and possible self-qualification of partial graph results.
Head relayed precise findings through worker HEAD_REVIEW.md files. Existing
completed results remain immutable. No error was silently converted to a PASS.

Current safe path: A5 compiles floating3x3 matrices into actual RTL ABI and width;
raw A4 q14.jsonl is NOT a loadable hardware image. Any structural trajectory is
DIAGNOSTIC unless independently qualified. Reviewer confirmed half-pixel
sensor/cache conjugation itself is consistent.

A6's first independent final-map check reported mismatch. Root source inspection
found its oracle used row-major indices while the TB dumps bank-major indices
(b*BANK_SIZE+local_address). A6 was asked to preserve firstFAIL, derive mapping
from RTL, add a mapping test, and rerun. This is an unresolved verifier finding
until the corrected independent receipt is available, not evidence of RTL bug.
