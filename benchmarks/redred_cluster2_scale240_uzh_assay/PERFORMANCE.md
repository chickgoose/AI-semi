# UZH assay hot-path profile and optimization evidence

## Scope and equivalence boundary

This evidence compares integrated baseline `493f0aca959a2c9b8bffd052dca3a36c2781e13f`
with the optimization worktree. It changes only Python reference-assay
execution. Production RTL, the UZH adapter's source authentication and parsing,
the leaf/merge cycle model, loss attribution, output fields, and canonical hash
contracts are unchanged.

The optimized implementation retains a private pre-optimization hot-path mode
for differential tests. Tests run both paths on the same authenticated source
and require byte-for-byte equality of canonical results and equality of every
reported hash. The tracked fixture also pins the baseline result hash and the
SHA-256 of its complete canonical result bytes.

## Workloads and method

Measurements used CPython 3.14.4 under Linux WSL2 on an AMD Ryzen AI 7 350.
They are local engineering evidence, not a cross-platform performance claim.
Synthetic-file construction was outside the timed region. Every timed assay
run reopened and SHA-256-authenticated the complete source before parsing it.

1. Tracked fixture:
   `tests/redred_cluster2_scale240/fixtures/uzh_events_tiny.txt`, SHA-256
   `37fa0af0cfc98f41b24fd281b5eddc9daa7eae7c9fde7a83d34567c354612015`,
   seven source occurrences.
2. Large deterministic synthetic stream: 32 logical leaves, all 16 sources per
   leaf, 250 consecutive 10 ns cycles, 128,000 full-coordinate occurrences.
   Both runs accepted 5,248 events with identical result content and hashes.

Five unprofiled large-stream rounds gave:

| revision | seconds, median | seconds, min | seconds, max |
| --- | ---: | ---: | ---: |
| baseline `493f0ac` | 3.646800 | 3.615885 | 3.663017 |
| optimized | 3.115342 | 3.076829 | 3.274301 |

The observed median reduction was 14.6%. The tracked fixture is dominated by
902-node hierarchy construction and timer noise: 200 rounds measured 3.233 ms
baseline versus 3.025 ms optimized. This tiny result is retained as a smoke
profile, not treated as meaningful speed evidence.

## cProfile evidence

One cProfile run on the 128,000-event stream gave:

| metric | baseline | optimized |
| --- | ---: | ---: |
| total profiler CPU seconds | 8.471 | 7.416 |
| function calls | 16,395,915 | 13,949,801 |
| `canonical_json_bytes` calls | 385,567 | 257,567 |
| `canonical_json_bytes` cumulative seconds | 2.532 | 1.866 |
| global leaf resident scan cumulative seconds | 0.349 | below 0.001 |
| row-selection cumulative seconds | 0.185 | 0.047 |

The cProfile total fell 12.5%. Exactly 128,000 canonical-JSON calls were
removed, one per representable synthetic occurrence. Remaining canonical calls
are principally the unchanged UZH adapter's classification/model hashes and
final artifacts.

The tracked-fixture profiles made 8,729 calls at baseline and 7,933 after the
change; their total profiler times rounded to 6 ms and 7 ms respectively,
confirming that this fixture is too small for a latency conclusion.

## Implemented hot-path changes

- Terminal disposition hashing now emits the exact pre-existing canonical JSON
  byte grammar from precomputed constant fragments, avoiding a dict plus a
  general JSON encoder invocation per representable event.
- Leaf resident ownership uses an incrementally maintained global count for the
  per-cycle conservation equation. Checks are not removed: every touched leaf
  is recomputed from its queues/overflow/holding lanes on every step, and both
  leaf arrays receive a full scan at finite drain.
- Row availability uses fixed boolean expressions instead of transient sets,
  lists, and generators. Small source-membership sets in admission were changed
  to 16-bit masks. Arbitration and source iteration order remain unchanged.

The general JSON encoder remains the reference implementation in differential
mode. No adapter event hash, source SHA pass, conservation equation, stall/order
check, loss bucket, or drain check was skipped.

## Reproduction

The tracked benchmark driver can time either workload and optionally write a
cProfile data file:

```sh
python3 -B -m benchmarks.redred_cluster2_scale240_uzh_assay.profile_hot_path \
  --tracked-fixture --rounds 200 --profile-out /tmp/uzh_fixture.prof

python3 -B -m benchmarks.redred_cluster2_scale240_uzh_assay.profile_hot_path \
  --synthetic --leaves 32 --cycles 250 --rounds 5 \
  --profile-out /tmp/uzh_large.prof
```

Add `--reference-hot-path` to exercise the retained canonical disposition and
global-scan path in the integrated optimized tree. The committed before/after
numbers above were measured in separate worktrees at the exact revisions, so
they also include the allocation changes shared by neither baseline nor
reference mode.
