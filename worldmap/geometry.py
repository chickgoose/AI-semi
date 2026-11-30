"""Dependency-free reference and finite world-direction quantizers.

The public contract is frozen in
``/tmp/worldmap_geometry_schema_20260909.md``.  The floating reference answers
geometry questions; :func:`project_fixed` is the direct integer authority for
comparison with an RTL implementation.  Neither path models rotation, event
transport, memory updates, or map filtering.
"""

from __future__ import annotations

from functools import lru_cache
import math
from typing import Mapping, Sequence


_KINDS = frozenset(("erp", "cube", "oct"))
_RAY_BITS = 24
_RAY_MIN = -(1 << (_RAY_BITS - 1))
_RAY_MAX = (1 << (_RAY_BITS - 1)) - 1
_CONVENIENCE_SCALE = 1 << 22
_ERP_CONST_BITS = 30
_ERP_Q = 1 << _ERP_CONST_BITS
_ERP_MAX_WIDTH_LOG2 = 11
_ERP_MAX_HEIGHT_LOG2 = 10

# (normal, chart-u/right, chart-v/up), in flat-address face order.
_CUBE_BASES = (
    ((1.0, 0.0, 0.0), (0.0, 0.0, -1.0), (0.0, 1.0, 0.0)),
    ((-1.0, 0.0, 0.0), (0.0, 0.0, 1.0), (0.0, 1.0, 0.0)),
    ((0.0, 1.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, -1.0)),
    ((0.0, -1.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
    ((0.0, 0.0, 1.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
    ((0.0, 0.0, -1.0), (-1.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
)


def _grid_parts(grid: Mapping[str, object]) -> tuple[str, int, int]:
    if not isinstance(grid, Mapping):
        raise TypeError("grid must be a mapping")
    try:
        kind = grid["kind"]
        width = grid["width"]
        height = grid["height"]
    except KeyError as exc:
        raise ValueError(f"grid is missing {exc.args[0]!r}") from exc
    if kind not in _KINDS:
        raise ValueError("grid kind must be 'erp', 'cube', or 'oct'")
    if (
        isinstance(width, bool)
        or not isinstance(width, int)
        or width <= 0
        or isinstance(height, bool)
        or not isinstance(height, int)
        or height <= 0
    ):
        raise ValueError("grid width and height must be positive integers")
    return kind, width, height


def _float_ray(ray: Sequence[float]) -> tuple[float, float, float]:
    try:
        if len(ray) != 3:
            raise ValueError("ray must contain exactly three components")
        if any(isinstance(value, bool) for value in ray):
            raise TypeError("ray components must be real numbers, not booleans")
        x, y, z = (float(value) for value in ray)
    except TypeError as exc:
        raise TypeError("ray must be a three-component sequence") from exc
    if not all(math.isfinite(value) for value in (x, y, z)):
        raise ValueError("ray components must be finite")
    if x == 0.0 and y == 0.0 and z == 0.0:
        raise ValueError("zero ray has no direction")
    return x, y, z


def _fixed_ray(ray_int: Sequence[int]) -> tuple[int, int, int]:
    try:
        if len(ray_int) != 3:
            raise ValueError("ray_int must contain exactly three components")
        values = tuple(ray_int)
    except TypeError as exc:
        raise TypeError("ray_int must be a three-component sequence") from exc
    if any(isinstance(value, bool) or not isinstance(value, int) for value in values):
        raise TypeError("fixed ray components must be integers")
    if any(value < _RAY_MIN or value > _RAY_MAX for value in values):
        raise ValueError("fixed ray component is outside signed 24-bit range")
    x, y, z = values
    if x == 0 and y == 0 and z == 0:
        raise ValueError("zero ray has no direction")
    return x, y, z


def _scale_by_peak(ray: tuple[float, float, float]) -> tuple[float, float, float]:
    """Homogeneously bound a finite nonzero ray before sums or squares."""
    peak = max(abs(value) for value in ray)
    return tuple(value / peak for value in ray)  # type: ignore[return-value]


def _clamped_bin_from_unit(value: float, size: int, *, reverse: bool = False) -> int:
    scaled = size * ((1.0 - value) if reverse else (value + 1.0)) * 0.5
    return min(size - 1, max(0, math.floor(scaled)))


def _clamp_integer_bin(value: int, size: int) -> int:
    return min(size - 1, max(0, value))


def _sign0(value: float | int) -> int:
    return 1 if value >= 0 else -1


def _cube_face_numerators(
    x: float | int, y: float | int, z: float | int
) -> tuple[int, float | int, float | int, float | int]:
    """Return face, u numerator, v numerator, positive denominator."""
    ax, ay, az = abs(x), abs(y), abs(z)
    if ax >= ay and ax >= az:  # X wins all dominant-axis ties.
        return (0, -z, y, ax) if x > 0 else (1, z, y, ax)
    if ay >= az:  # Y wins a Y/Z tie.
        return (2, x, -z, ay) if y > 0 else (3, x, z, ay)
    return (4, x, y, az) if z > 0 else (5, -x, y, az)


def _project_cube_reference(ray: tuple[float, float, float], width: int, height: int) -> int:
    face, nu, nv, major = _cube_face_numerators(*ray)
    ix = _clamped_bin_from_unit(float(nu) / major, width)
    iy = _clamped_bin_from_unit(float(nv) / major, height, reverse=True)
    return face * width * height + iy * width + ix


def _project_oct_reference(ray: tuple[float, float, float], width: int, height: int) -> int:
    x, y, z = ray
    scale = abs(x) + abs(y) + abs(z)
    a, b = x / scale, y / scale
    if z < 0.0:
        qx = (1.0 - abs(b)) * _sign0(a)
        qy = (1.0 - abs(a)) * _sign0(b)
    else:
        qx, qy = a, b
    ix = _clamped_bin_from_unit(qx, width)
    iy = _clamped_bin_from_unit(qy, height, reverse=True)
    return iy * width + ix


def _project_erp_reference(ray: tuple[float, float, float], width: int, height: int) -> int:
    x, y, z = ray
    horizontal = math.hypot(x, z)
    if horizontal == 0.0 or (x == 0.0 and z < 0.0):
        ix = 0  # Frozen seam and pole owner.
    else:
        longitude = math.atan2(x, z)
        ix = _clamp_integer_bin(math.floor(width * (longitude + math.pi) / math.tau), width)
    elevation = math.atan2(y, horizontal)
    iy = _clamp_integer_bin(math.floor(height * (math.pi / 2.0 - elevation) / math.pi), height)
    return iy * width + ix


def project(
    ray: Sequence[float], grid: Mapping[str, object], method: str = "reference"
) -> int:
    """Project a nonzero ray to one legal flat world-map address.

    ``reference`` uses floating analytic geometry.  ``finite`` and ``direct``
    first quantize the ray to the signed-24 ABI and then use
    :func:`project_fixed`; the two names are intentional aliases.
    """
    kind, width, height = _grid_parts(grid)
    vector = _float_ray(ray)
    if method == "reference":
        vector = _scale_by_peak(vector)
        if kind == "erp":
            return _project_erp_reference(vector, width, height)
        if kind == "cube":
            return _project_cube_reference(vector, width, height)
        return _project_oct_reference(vector, width, height)
    if method in ("finite", "direct"):
        return project_fixed(_quantize_ray_to_abi(vector), grid)
    raise ValueError("method must be 'reference', 'finite', or 'direct'")


def _quantize_ray_to_abi(ray: tuple[float, float, float]) -> tuple[int, int, int]:
    peak = max(abs(value) for value in ray)
    result = tuple(
        round((value / peak) * _CONVENIENCE_SCALE) for value in ray
    )  # ties-to-even
    # The peak component guarantees nonzero, barring a Python arithmetic fault.
    return result  # type: ignore[return-value]


def _project_cube_fixed(ray: tuple[int, int, int], width: int, height: int) -> int:
    face, nu, nv, major = _cube_face_numerators(*ray)
    denominator = 2 * int(major)
    ix = _clamp_integer_bin((width * (int(nu) + int(major))) // denominator, width)
    iy = _clamp_integer_bin((height * (int(major) - int(nv))) // denominator, height)
    return face * width * height + iy * width + ix


def _project_oct_fixed(ray: tuple[int, int, int], width: int, height: int) -> int:
    x, y, z = ray
    scale = abs(x) + abs(y) + abs(z)
    if z < 0:
        nu = _sign0(x) * (scale - abs(y))
        nv = _sign0(y) * (scale - abs(x))
    else:
        nu, nv = x, y
    denominator = 2 * scale
    ix = _clamp_integer_bin((width * (nu + scale)) // denominator, width)
    iy = _clamp_integer_bin((height * (scale - nv)) // denominator, height)
    return iy * width + ix


@lru_cache(maxsize=None)
def _erp_local_quadrant_table() -> tuple[tuple[int, int], ...]:
    divisor = 1 << (_ERP_MAX_WIDTH_LOG2 - 1)  # 1024
    return tuple(
        (
            math.floor(math.sin(math.pi * index / divisor) * _ERP_Q + 0.5),
            math.floor(math.cos(math.pi * index / divisor) * _ERP_Q + 0.5),
        )
        for index in range((1 << (_ERP_MAX_WIDTH_LOG2 - 2)) + 1)
    )


@lru_cache(maxsize=None)
def _erp_longitude_boundaries(width: int) -> tuple[tuple[int, int, int], ...]:
    boundaries = []
    power_of_two = width >= 4 and width <= (1 << _ERP_MAX_WIDTH_LOG2) and not (width & (width - 1))
    width_log2 = width.bit_length() - 1 if power_of_two else None
    quadrant_span = width // 4 if power_of_two else None
    maximum_table = _erp_local_quadrant_table() if power_of_two else None
    for index in range(1, width):
        if power_of_two:
            quadrant, local_index = divmod(index, int(quadrant_span))
            table_index = local_index << (_ERP_MAX_WIDTH_LOG2 - int(width_log2))
            sine, cosine = maximum_table[table_index]  # type: ignore[index]
        else:
            quadrant, remainder = divmod(4 * index, width)
            alpha = (math.pi / 2.0) * remainder / width
            sine = math.floor(math.sin(alpha) * _ERP_Q + 0.5)
            cosine = math.floor(math.cos(alpha) * _ERP_Q + 0.5)
        if quadrant == 0:
            boundary_sine, boundary_cosine = sine, cosine
        elif quadrant == 1:
            boundary_sine, boundary_cosine = cosine, -sine
        elif quadrant == 2:
            boundary_sine, boundary_cosine = -sine, -cosine
        else:
            boundary_sine, boundary_cosine = -cosine, sine
        boundaries.append((quadrant, boundary_sine, boundary_cosine))
    return tuple(boundaries)


def _theta_quadrant(sine_component: int, cosine_component: int) -> int:
    if sine_component >= 0 and cosine_component > 0:
        return 0
    if sine_component > 0 and cosine_component <= 0:
        return 1
    if sine_component <= 0 and cosine_component < 0:
        return 2
    return 3


def _erp_fixed_column(x: int, z: int, width: int) -> int:
    if width == 1 or (x == 0 and z == 0):
        return 0
    power_of_two = width >= 4 and width <= (1 << _ERP_MAX_WIDTH_LOG2) and not (width & (width - 1))
    if power_of_two:
        if z < 0 and x <= 0:
            quadrant, axis_u, axis_v = 0, -z, -x
        elif x < 0 and z >= 0:
            quadrant, axis_u, axis_v = 1, -x, z
        elif z > 0 and x >= 0:
            quadrant, axis_u, axis_v = 2, z, x
        else:
            quadrant, axis_u, axis_v = 3, x, -z
        span = width // 4
        shift = _ERP_MAX_WIDTH_LOG2 - (width.bit_length() - 1)
        table = _erp_local_quadrant_table()

        def local_at_or_above(index: int) -> bool:
            sine, cosine = table[index << shift]
            return cosine * axis_v >= sine * axis_u

        low, high = 1, span
        while low < high:
            middle = (low + high) // 2
            if middle == span or not local_at_or_above(middle):
                high = middle
            else:
                low = middle + 1
        return quadrant * span + low - 1

    # theta=lambda+pi has (sin(theta),cos(theta))=(-x,-z).
    sine_component, cosine_component = -x, -z
    quadrant = _theta_quadrant(sine_component, cosine_component)
    boundaries = _erp_longitude_boundaries(width)

    def at_or_above(index: int) -> bool:
        boundary_quadrant, boundary_sine, boundary_cosine = boundaries[index - 1]
        if quadrant != boundary_quadrant:
            return quadrant > boundary_quadrant
        cross = sine_component * boundary_cosine - cosine_component * boundary_sine
        return cross >= 0  # Finite tie owns the larger column.

    low, high = 1, width
    while low < high:
        middle = (low + high) // 2
        if middle == width or not at_or_above(middle):
            high = middle
        else:
            low = middle + 1
    return low - 1


@lru_cache(maxsize=None)
def _erp_max_elevation_table() -> tuple[int, ...]:
    divisor = 1 << _ERP_MAX_HEIGHT_LOG2
    return tuple(
        math.floor(
            math.sin(math.pi / 2.0 - math.pi * row / divisor) ** 2 * _ERP_Q + 0.5
        )
        for row in range(divisor + 1)
    )


@lru_cache(maxsize=None)
def _erp_elevation_boundaries(height: int) -> tuple[tuple[int, int], ...]:
    power_of_two = height <= (1 << _ERP_MAX_HEIGHT_LOG2) and not (height & (height - 1))
    if power_of_two:
        shift = _ERP_MAX_HEIGHT_LOG2 - (height.bit_length() - 1)
        maximum_table = _erp_max_elevation_table()
        values = (maximum_table[row << shift] for row in range(1, height))
    else:
        values = (
            math.floor(
                math.sin(math.pi / 2.0 - math.pi * row / height) ** 2
                * _ERP_Q
                + 0.5
            )
            for row in range(1, height)
        )
    return tuple(
        (1 if 2 * row < height else (-1 if 2 * row > height else 0), value)
        for row, value in enumerate(values, start=1)
    )


def _elevation_on_or_south(
    y: int, norm_squared: int, beta_sign: int, sine_squared_q: int
) -> bool:
    if beta_sign == 0:
        return y <= 0
    left = y * y * _ERP_Q
    right = sine_squared_q * norm_squared
    if beta_sign > 0:
        return y <= 0 or left <= right
    return y < 0 and left >= right


def _erp_fixed_row(x: int, y: int, z: int, height: int) -> int:
    if height == 1:
        return 0
    norm_squared = x * x + y * y + z * z
    boundaries = _erp_elevation_boundaries(height)
    low, high = 1, height
    while low < high:
        middle = (low + high) // 2
        if middle == height or not _elevation_on_or_south(
            y, norm_squared, *boundaries[middle - 1]
        ):
            high = middle
        else:
            low = middle + 1
    return low - 1


def _project_erp_fixed(ray: tuple[int, int, int], width: int, height: int) -> int:
    x, y, z = ray
    ix = _erp_fixed_column(x, z, width)
    iy = _erp_fixed_row(x, y, z, height)
    return iy * width + ix


def project_fixed(ray_int: Sequence[int], grid: Mapping[str, object]) -> int:
    """Project one signed-24 integer direction with authoritative direct math."""
    kind, width, height = _grid_parts(grid)
    vector = _fixed_ray(ray_int)
    if kind == "erp":
        return _project_erp_fixed(vector, width, height)
    if kind == "cube":
        return _project_cube_fixed(vector, width, height)
    return _project_oct_fixed(vector, width, height)


def cell_count(grid: Mapping[str, object]) -> int:
    """Return the number of legal flat addresses in *grid*."""
    kind, width, height = _grid_parts(grid)
    return width * height * (6 if kind == "cube" else 1)


def _normalise(vector: tuple[float, float, float]) -> tuple[float, float, float]:
    norm = math.sqrt(sum(component * component for component in vector))
    return tuple(component / norm for component in vector)  # type: ignore[return-value]


def unproject(address: int, grid: Mapping[str, object]) -> tuple[float, float, float]:
    """Return the unit direction represented by the addressed cell center."""
    kind, width, height = _grid_parts(grid)
    count = width * height * (6 if kind == "cube" else 1)
    if isinstance(address, bool) or not isinstance(address, int):
        raise TypeError("address must be an integer")
    if address < 0 or address >= count:
        raise ValueError("address is outside the grid")

    if kind == "cube":
        face, local = divmod(address, width * height)
        iy, ix = divmod(local, width)
        qx = -1.0 + 2.0 * (ix + 0.5) / width
        qy = 1.0 - 2.0 * (iy + 0.5) / height
        normal, axis_u, axis_v = _CUBE_BASES[face]
        vector = tuple(
            normal[i] + qx * axis_u[i] + qy * axis_v[i] for i in range(3)
        )
        return _normalise(vector)  # type: ignore[arg-type]

    iy, ix = divmod(address, width)
    if kind == "erp":
        longitude = -math.pi + math.tau * (ix + 0.5) / width
        elevation = math.pi / 2.0 - math.pi * (iy + 0.5) / height
        cosine = math.cos(elevation)
        return (
            cosine * math.sin(longitude),
            math.sin(elevation),
            cosine * math.cos(longitude),
        )

    qx = -1.0 + 2.0 * (ix + 0.5) / width
    qy = 1.0 - 2.0 * (iy + 0.5) / height
    z = 1.0 - abs(qx) - abs(qy)
    x, y = qx, qy
    if z < 0.0:
        old_x = x
        x = (1.0 - abs(y)) * _sign0(old_x)
        y = (1.0 - abs(old_x)) * _sign0(y)
    return _normalise((x, y, z))


def angular_error(ray: Sequence[float], representative: Sequence[float]) -> float:
    """Return the scale-invariant great-circle angle between two nonzero rays."""
    first = _scale_by_peak(_float_ray(ray))
    second = _scale_by_peak(_float_ray(representative))
    cross = (
        first[1] * second[2] - first[2] * second[1],
        first[2] * second[0] - first[0] * second[2],
        first[0] * second[1] - first[1] * second[0],
    )
    cross_norm = math.sqrt(sum(value * value for value in cross))
    dot = sum(a * b for a, b in zip(first, second))
    return math.atan2(cross_norm, dot)


def projection_error(
    ray: Sequence[float], grid: Mapping[str, object], method: str = "reference"
) -> float:
    """Return angular error from *ray* to its selected cell representative."""
    return angular_error(ray, unproject(project(ray, grid, method=method), grid))


__all__ = (
    "angular_error",
    "cell_count",
    "project",
    "project_fixed",
    "projection_error",
    "unproject",
)
