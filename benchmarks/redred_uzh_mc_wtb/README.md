# UZH MC-WTB geometry core

This package contains standard-library-only, I/O-free geometry primitives for
the UZH DAVIS path. UZH poses are interpreted as xyzw camera-to-world `T_WC`.
For reference camera `C0` and current camera `Ct`, it derives:

```text
R_Ct_C0 = R_WCt.T @ R_WC0       # reference-to-current / world-to-sensor
R_C0_Ct = R_WC0.T @ R_WCt       # current sensor-to-reference
```

Translation is interpolated and retained in `RelativeGeometry`, but is never
applied by `warp_raw_sensor_to_reference`. The warp is explicitly
orientation-only: raw OpenCV radial-tangential inverse, `R_C0_Ct`, forward
radial-tangential projection onto the same raw reference lattice, then
`floor(value+0.5)` for an in-range continuous coordinate.

Statuses are disjoint:

- `in_fov`
- `outside_reference_image` (valid geometry; raw escape required)
- `behind_reference` (valid geometry; raw escape required)
- `invalid_distortion` (invalid geometry; not an OOF count)

SLERP normalizes xyzw inputs, takes the shortest arc by flipping the second
quaternion when the dot product is negative, and uses a fixed normalized-linear
fallback above dot product `0.9995`. Radtan inversion uses at most 50 fixed-point
iterations with a `1e-15` step and forward-residual tolerance.

The canonical rich API names are `quaternion_xyzw_to_world_camera_matrix`,
`relative_geometry`, `deterministic_pixel_round`, and
`warp_raw_sensor_to_reference`. A small compatibility surface is also public:

- `quaternion_xyzw_to_matrix(q)` uses the identical normalized xyzw formula.
- `relative_world_to_sensor(reference, current)` accepts poses, xyzw
  quaternions, or `R_WC` matrices and returns `R_WCt.T @ R_WC0`.
- `continuous_in_fov(x, y, calibration)` (or `x, y, width, height`) checks the
  continuous closed lattice before rounding.
- `round_pixel(value)` aliases the deterministic scalar rounding rule.
- `warp_raw_pixel(x, y, calibration, relative_or_R_Ct_C0)` is the legacy
  result adapter. In-FOV results expose `u/v/u_float/v_float`; geometric OOF
  uses `status="coordinate_oof"` plus reason `outside_reference_image` or
  `behind_reference`. Invalid distortion raises because that legacy result
  shape has no invalid-geometry status.

`undistort_normalized` continues to return an `UndistortionResult`, preserving
explicit `invalid_distortion`. A valid result can also be pair-unpacked for
legacy callers. Pair access to an invalid result raises `GeometryError`; it
never turns invalid geometry into a coordinate. Callers requiring a strict
pair-returning function can use `undistort_normalized_pair`, which raises
immediately for non-finite input or failed inversion.

This package does not parse files, implement a raw packet or decoder, apply
translation/depth, or claim MC-WTB compression, wire, accuracy, RTL, or PPA
benefit.
