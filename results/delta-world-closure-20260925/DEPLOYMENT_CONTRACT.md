# Production integration addendum — 2026-09-26

This head-reviewed addendum supplements the immutable a5 READY/PROTOCOL receipts.
No RTL or previously measured result is changed. It applies to both regional and
global modes, including `closure_global_target`.

1. Reset must cancel or drain every pre-reset external memory response before a
   new transaction can receive responses. The bank writer does not carry a
   transaction ID that distinguishes reset generations. An old response must
   never be supplied to a post-reset request. Hold normal ingress closed while
   establishing this condition.
2. Reset does not clear external SRAM. Initialize valid bits before first use.
   To retain the map across reset, preserve the timestamp epoch and modular
   ordering contract (age below half of the 32-bit period). If timestamp origin
   restarts, invalidate the map explicitly before new ingress. Resetting logic
   is not evidence the map was cleared.
3. A write/update completion indicates an accepted write request, not a durable
   SRAM acknowledgment. The external memory implementation must preserve
   read-after-write ordering for a later read of that address, including a
   write accepted while the previous event completes. Buffering/reordering
   behind the port must not return stale data to the bank writer.
4. Before reusing a coefficient slot, stop old-epoch upstream traffic and drain
   all accepted events, writer completions and memory responses. Zero local pose
   reference count alone is not evidence of map completion. Only then release
   the external epoch-empty barrier for the relevant slot.
5. GLOBAL_AFFINE applies only to a spatially uniform six-coefficient matrix per
   epoch. Original region metadata is retained; invalid sensor coordinates
   remain unmapped. Keep GLOBAL_AFFINE=0 for nonuniform coefficients.
6. ready/valid requires the source to retain and retry an unaccepted record.
   This does not supply a finite physical queue, recover upstream sensor loss,
   or establish lossless capture under arbitrary continuous overload.

The independent final source review found these external assumptions missing
from the shortened READY text, not a new failing behavioral test. They are
explicit integration obligations, not waived by existing functional PASS.
The mapped +94ps setup report remains pre-layout; undriven hierarchical-pin
findings and SRAM macro/clock/route/hold work require a separate physical gate.
