# Worldmap geometry schema v1 — A2 publication 2026-09-09

Status: frozen for the bounded native Python implementation and RTL comparison.
Authoritative implementation paths are `worldmap/geometry.py` and
`tests/worldmap/test_geometry_native.py` in A2's worktree.

## Common ABI and axes

- Grid: `{'kind':'erp'|'cube'|'oct','width':W,'height':H}`, positive integers.
- ERP/oct total cells: `W*H`; cube total cells: `6*W*H` (`W,H` are per face).
- Input is nonzero world direction `(x,y,z)`. No normalization is required.
- Address is row-major; row 0 is positive chart-v, column 0 is chart-u=-1.
- Positive endpoints clamp to the last bin; interior boundaries own the larger
  column/row produced by floor. Zero input and illegal grids/addresses reject.
- Float reference and fixed/direct quantization are separate claims.

## Cube faces, orientation, and ties

Face address order and decode bases `direction = normalize(N + u*U + v*V)`:

| id | face | N | U (column right) | V (row up) | projected `(u,v)` |
|---:|---|---|---|---|---|
| 0 | +X | (+1,0,0) | (0,0,-1) | (0,+1,0) | `(-z/|x|,+y/|x|)` |
| 1 | -X | (-1,0,0) | (0,0,+1) | (0,+1,0) | `(+z/|x|,+y/|x|)` |
| 2 | +Y | (0,+1,0) | (+1,0,0) | (0,0,-1) | `(+x/|y|,-z/|y|)` |
| 3 | -Y | (0,-1,0) | (+1,0,0) | (0,0,+1) | `(+x/|y|,+z/|y|)` |
| 4 | +Z | (0,0,+1) | (+1,0,0) | (0,+1,0) | `(+x/|z|,+y/|z|)` |
| 5 | -Z | (0,0,-1) | (-1,0,0) | (0,+1,0) | `(-x/|z|,+y/|z|)` |

Dominant-axis priority on equal magnitudes is X, then Y, then Z. Sign selects
the positive face for component `>0`, otherwise negative; a dominant component
cannot be zero for a legal ray. Face-local address is `iy*W+ix`; flat address
is `face*W*H + local`.

## Octahedral mapping

Let `s=|x|+|y|+|z|`, `sgn0(a)=+1 if a>=0 else -1`:

```text
z>=0: nu=x;                    nv=y
z< 0: nu=sgn0(x)*(s-|y|);      nv=sgn0(y)*(s-|x|)
ix=floor(W*(nu+s)/(2*s)); iy=floor(H*(s-nv)/(2*s)); clamp endpoints
```

`z==0` uses the upper owner. Hence exact `-Z` owns the `(+1,+1)` chart corner.

## ERP mapping and seam

`lambda=atan2(x,z)`, elevation `phi=atan2(y,hypot(x,z))`;
`ix=floor(W*(lambda+pi)/(2*pi))`, `iy=floor(H*(pi/2-phi)/pi)`.
The negative-Z seam `(x=0,z<0)` owns column 0. Exact +/-Y poles also own column
0 because longitude is undefined. Inverse cell centers use
`d=(cos(phi)*sin(lambda), sin(phi), cos(phi)*cos(lambda))`.

## Fixed/direct arithmetic authority

- ABI input is signed 24-bit integer per component: `[-2^23,2^23-1]`.
- Python uses widened exact integers. RTL must widen magnitude to 24 unsigned
  bits, `s` to 26 bits, `2*s`/scaled numerators before multiply/divide as needed;
  no signed-24 absolute-value wrap is permitted at `-2^23`.
- Cube and oct bins use the displayed homogeneous integer numerators and exact
  nonnegative floor division. This direct quotient is authoritative for RTL.
- ERP runtime classification is nontrigonometric and uses A6's table definition.
  With `Q=2^30`, nonnegative longitude `SIN/COS` entries are
  `floor(real*Q+0.5)`. Elevation boundary beta uses the directly generated
  `T= floor(sin(beta)^2*Q+0.5)`, never `round(sin(beta)*Q)^2`. The A6 horizontal
  classifier is permuted to `(Z,X)` and vertical coordinate to `Y`, implementing
  `atan2(X,Z)` and poles `+/-Y`. Products are widened before comparison. Finite
  ties own the larger bin; the `(X=0,Z<0)` seam and poles own column 0.
- Power-of-two ERP grids consume A6's maximum tables exactly: longitude local
  indices `0..512` at `j*pi/1024`; elevation rows `0..1024` at
  `pi/2-r*pi/1024`. Smaller grids select entries by left-shifted indices.
- `project(ray, method='finite'|'direct')` is only a benchmark convenience:
  compute `(component/maxabs)*2^22`, round with ties-to-even, then call
  `project_fixed`. Integer `project_fixed` itself is unchanged and authoritative.
- Float reference and angular-error paths first divide each ray by its own
  max-abs value before sums, squares, or norms. This is homogeneous and prevents
  overflow/underflow for finite nonzero IEEE-754 inputs; it does not change bins.

Cube/ERP face or seam neighbors require explicit chart remap; oct outer-edge
neighbors require fold-aware remap. This schema freezes point ownership only,
not filtering, memory behavior, latency, throughput, or winner selection.
