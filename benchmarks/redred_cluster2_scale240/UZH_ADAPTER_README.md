# UZH DAVIS240C streaming adapter

`uzh_adapter.py` maps an exact UZH DAVIS240C `events.txt` stream into the
scale240 model's 240x180 `Occurrence` geometry. It is a data/reference adapter,
not RTL or physical evidence.

Every invocation requires a caller-supplied path and lowercase SHA-256. The
module has no default dataset location or compiled-in source digest. Relative
and explicit absolute caller paths are accepted; the exact caller locator is
recorded without replacing it with a machine-local resolved path. The complete
file is SHA-256 verified in full-file and bounded-window modes.

The parser accepts only the official text shape:

```text
seconds.fffffffff x y polarity\n
```

Fields use one ASCII space, timestamps have exactly nine fractional digits,
coordinates are canonical unsigned decimals in `0..239` and `0..179`, polarity
is `0` or `1`, and source order must be nondecreasing in time. Time conversion
uses integer picoseconds; no binary floating-point timestamp conversion occurs.

## Clock, tag, and input-collision semantics

For a caller-selected `clock_period_ps`:

```text
timestamp_ps  = seconds * 10^12 + fractional_nanoseconds * 10^3
absolute_cycle = floor(timestamp_ps / clock_period_ps)
tag = absolute_cycle modulo 2^TAG_W
```

Full-file model cycles are relative to the first source event's absolute cycle.
Bounded-window model cycles are relative to the absolute cycle containing the
inclusive window start. This rebasing retains the absolute hardware clock-grid
phase. A bounded trace spanning at most 3,072 relative cycles can be passed to
the current frozen scale240 cycle model; full-file adaptation is a sparse
streaming assay and does not imply that the current model ran for the full
recording. The receipt reports the largest relative occurrence cycle and an
explicit `frozen_scale240_3072_cycle_compatible` boolean; compatibility does
not claim that model execution occurred.

Native `(x,y)` is unchanged. Tile and source fields are:

```text
tile_x = x // 4                 local_x = x % 4
tile_y = y // 4                 local_y = y % 4
tile_id = tile_y * 60 + tile_x  source = local_y * 4 + local_x
```

The physical input is one bit per source per cycle. The first occurrence of a
pixel in a hardware cycle is representable. Every later occurrence of the same
physical pixel in that cycle is separately counted as
`SAME_PIXEL_SAME_CYCLE_INPUT_COLLISION`, regardless of polarity. This happens
before buffering and is never classified as spill, drop, or overflow.
For a bounded window that starts partway through a hardware cycle, collision
state includes earlier source records from that same physical cycle. A selected
collision may therefore refer to an earlier source ID outside the selected
classification trace.

Source IDs are zero-based physical source-line indices and include collisions.
Representable events additionally receive dense model event IDs because the
cycle model requires contiguous IDs. Both namespaces and their crosswalk are
available to a streaming callback. The model trace hash covers the exact
canonical `Occurrence` payloads; a separate classification hash covers every
selected source occurrence, including collisions.

## CLI

The 10 ns / 100 MHz assay is selected explicitly:

```text
python3 -m benchmarks.redred_cluster2_scale240.run_uzh_adapter \
  --events path/to/events.txt \
  --source-sha256 REQUIRED_LOWERCASE_SHA256 \
  --clock-period-ps 10000 \
  --full-file \
  --manifest-out path/to/manifest.json \
  --receipt-out path/to/receipt.json
```

For a half-open exact-decimal time window, replace `--full-file` with:

```text
--window-start 41.321000000 --window-end 41.322000000
```

The canonical JSON receipt is always emitted on stdout. It reports
`source_count`, `representable_count`,
`same_pixel_same_cycle_collision_count`, sparse per-cycle population
statistics, model and classification trace hashes, and exact source identity.
It also states `rtl_status=NOT_EVALUATED` and
`physical_status=NOT_EVALUATED`.

Optional manifest and receipt files are created exclusively. Existing paths,
symlinks, aliases of the source, and a shared path for both outputs are rejected
without truncation. Each self-hash states that its scope is the canonical JSON
object without the self-hash field.
