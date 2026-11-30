"""Independent black-box checks for the frozen worldmap geometry API.

The exact oct/cube expectations below are test-local rational derivations from the
published schema.  They do not call candidate helpers or duplicate production code.
ERP finite constants remain owned by the shared generated-table definition; this file
checks only analytic/cardinal ownership that cannot diverge from that authority.
"""

from __future__ import annotations

import importlib
import itertools
import math
import random
import unittest


MIN24 = -(1 << 23)
MAX24 = (1 << 23) - 1


def _quantize(numerator: int, denominator: int, bins: int) -> int:
    value = bins * (numerator + denominator) // (2 * denominator)
    return min(bins - 1, value)


def oct_rational_oracle(ray: tuple[int, int, int], width: int, height: int) -> int:
    x, y, z = ray
    s = abs(x) + abs(y) + abs(z)
    if s == 0:
        raise ValueError("zero ray")
    if z >= 0:
        nu, nv = x, y
    else:
        nu = (1 if x >= 0 else -1) * (s - abs(y))
        nv = (1 if y >= 0 else -1) * (s - abs(x))
    ix = _quantize(nu, s, width)
    iy = _quantize(-nv, s, height)
    return iy * width + ix


def cube_rational_oracle(ray: tuple[int, int, int], width: int, height: int) -> int:
    x, y, z = ray
    ax, ay, az = abs(x), abs(y), abs(z)
    if max(ax, ay, az) == 0:
        raise ValueError("zero ray")
    # Frozen tie priority X, then Y, then Z.  Local v points toward decreasing row.
    if ax >= ay and ax >= az:
        denominator = ax
        if x > 0:
            face, un, vn = 0, -z, y
        else:
            face, un, vn = 1, z, y
    elif ay >= az:
        denominator = ay
        if y > 0:
            face, un, vn = 2, x, -z
        else:
            face, un, vn = 3, x, z
    else:
        denominator = az
        if z > 0:
            face, un, vn = 4, x, y
        else:
            face, un, vn = 5, -x, y
    ix = _quantize(un, denominator, width)
    iy = _quantize(-vn, denominator, height)
    return face * width * height + iy * width + ix


def _load_geometry():
    try:
        return importlib.import_module("worldmap.geometry")
    except ModuleNotFoundError:
        return None


GEOMETRY = _load_geometry()


@unittest.skipIf(GEOMETRY is None, "worldmap.geometry not integrated")
class IndependentGeometryTests(unittest.TestCase):
    def test_cell_counts_and_invalid_grids(self) -> None:
        self.assertEqual(35, GEOMETRY.cell_count({"kind": "oct", "width": 7, "height": 5}))
        self.assertEqual(210, GEOMETRY.cell_count({"kind": "cube", "width": 7, "height": 5}))
        self.assertEqual(35, GEOMETRY.cell_count({"kind": "erp", "width": 7, "height": 5}))
        for grid in (
            {"kind": "bad", "width": 4, "height": 4},
            {"kind": "oct", "width": 0, "height": 4},
            {"kind": "cube", "width": 4, "height": -1},
            {"kind": "erp", "width": 4},
        ):
            with self.assertRaises((TypeError, ValueError, KeyError)):
                GEOMETRY.cell_count(grid)

    def test_zero_ray_rejected_by_all_python_entry_points(self) -> None:
        for kind in ("oct", "cube", "erp"):
            grid = {"kind": kind, "width": 8, "height": 4}
            with self.assertRaises(ValueError):
                GEOMETRY.project((0.0, 0.0, 0.0), grid)
            with self.assertRaises(ValueError):
                GEOMETRY.project_fixed((0, 0, 0), grid)

    def test_oct_fixed_matches_independent_unbounded_integer_oracle(self) -> None:
        grids = ((4, 4), (8, 4), (7, 5))
        edge = (MIN24, -MAX24, -1, 0, 1, MAX24)
        rays = [ray for ray in itertools.product(edge, repeat=3) if ray != (0, 0, 0)]
        rng = random.Random(20260909)
        rays.extend(tuple(rng.randint(MIN24, MAX24) for _ in range(3)) for _ in range(2000))
        for width, height in grids:
            grid = {"kind": "oct", "width": width, "height": height}
            for ray in rays:
                with self.subTest(grid=(width, height), ray=ray):
                    self.assertEqual(oct_rational_oracle(ray, width, height), GEOMETRY.project_fixed(ray, grid))

    def test_cube_fixed_matches_independent_unbounded_integer_oracle(self) -> None:
        grids = ((4, 4), (8, 4), (7, 5))
        edge = (MIN24, -MAX24, -1, 0, 1, MAX24)
        rays = [ray for ray in itertools.product(edge, repeat=3) if ray != (0, 0, 0)]
        rng = random.Random(20260910)
        rays.extend(tuple(rng.randint(MIN24, MAX24) for _ in range(3)) for _ in range(2000))
        for width, height in grids:
            grid = {"kind": "cube", "width": width, "height": height}
            for ray in rays:
                with self.subTest(grid=(width, height), ray=ray):
                    self.assertEqual(cube_rational_oracle(ray, width, height), GEOMETRY.project_fixed(ray, grid))

    def test_cube_equal_magnitude_ties_have_single_frozen_owner(self) -> None:
        grid = {"kind": "cube", "width": 8, "height": 8}
        ties = [
            (5, sy * 5, sz * 5) for sy in (-1, 1) for sz in (-1, 1)
        ] + [
            (-5, sy * 5, sz * 5) for sy in (-1, 1) for sz in (-1, 1)
        ] + [
            (0, 5, sz * 5) for sz in (-1, 1)
        ] + [
            (0, -5, sz * 5) for sz in (-1, 1)
        ]
        for ray in ties:
            address = GEOMETRY.project_fixed(ray, grid)
            self.assertEqual(cube_rational_oracle(ray, 8, 8), address)
            expected_face = 0 if ray[0] > 0 else 1 if ray[0] < 0 else 2 if ray[1] > 0 else 3
            self.assertEqual(expected_face, address // 64)

    def test_oct_fold_axes_and_near_fold_are_exact(self) -> None:
        grid = {"kind": "oct", "width": 8, "height": 8}
        rays = [
            (0, 0, -1), (0, 0, MIN24), (1, 0, -1), (-1, 0, -1),
            (0, 1, -1), (0, -1, -1), (MAX24, 0, 0), (MIN24, 0, 0),
            (3, 5, 0), (3, 5, -1), (3, 5, 1),
        ]
        for ray in rays:
            self.assertEqual(oct_rational_oracle(ray, 8, 8), GEOMETRY.project_fixed(ray, grid))
        # -Z owns chart (+1,+1): last column, row zero because row 0 is +v.
        self.assertEqual(7, GEOMETRY.project_fixed((0, 0, -1), grid))

    def test_positive_homogeneous_scaling_preserves_oct_and_cube_address(self) -> None:
        rays = ((1, 2, 3), (-3, 5, -7), (11, -13, 17), (-19, -23, 29))
        for kind in ("oct", "cube"):
            grid = {"kind": kind, "width": 16, "height": 8}
            for ray in rays:
                baseline = GEOMETRY.project_fixed(ray, grid)
                for scale in (2, 17, 997):
                    self.assertEqual(baseline, GEOMETRY.project_fixed(tuple(scale * value for value in ray), grid))

    def test_erp_resolved_axes_seam_and_signed_minimum(self) -> None:
        grid = {"kind": "erp", "width": 8, "height": 4}
        expected = {
            (0, 0, 1): 2 * 8 + 4,
            (1, 0, 0): 2 * 8 + 6,
            (-1, 0, 0): 2 * 8 + 2,
            (0, 0, -1): 2 * 8,
            (0, 1, 0): 0,
            (0, -1, 0): 3 * 8,
            (0, MIN24, 0): 3 * 8,
            (MIN24, 0, 0): 2 * 8 + 2,
        }
        for ray, address in expected.items():
            with self.subTest(ray=ray):
                self.assertEqual(address, GEOMETRY.project_fixed(ray, grid))
                self.assertEqual(address, GEOMETRY.project(tuple(float(v) for v in ray), grid, method="reference"))

    def test_erp_python_matches_shared_generated_finite_authority(self) -> None:
        authority = importlib.import_module("worldmap.erp_constants")
        edge = (MIN24, -MAX24, -1, 0, 1, MAX24)
        rays = [ray for ray in itertools.product(edge, repeat=3) if ray != (0, 0, 0)]
        rng = random.Random(20260911)
        rays.extend(tuple(rng.randint(MIN24, MAX24) for _ in range(3)) for _ in range(512))
        for width_log2, height_log2 in ((2, 1), (3, 2), (5, 4)):
            grid = {"kind": "erp", "width": 1 << width_log2, "height": 1 << height_log2}
            for ray in rays:
                expected, error = authority.project_fixed(ray, width_log2, height_log2)
                self.assertFalse(error)
                self.assertEqual(expected, GEOMETRY.project_fixed(ray, grid))

    def test_unproject_representatives_are_unit_legal_and_round_trip(self) -> None:
        for kind in ("oct", "cube", "erp"):
            grid = {"kind": kind, "width": 4, "height": 3}
            for address in range(GEOMETRY.cell_count(grid)):
                representative = GEOMETRY.unproject(address, grid)
                self.assertAlmostEqual(1.0, math.sqrt(sum(v * v for v in representative)), places=12)
                self.assertEqual(address, GEOMETRY.project(representative, grid, method="reference"))
            for address in (-1, GEOMETRY.cell_count(grid)):
                with self.assertRaises((IndexError, ValueError)):
                    GEOMETRY.unproject(address, grid)

    def test_angular_error_is_scale_independent_and_bounded(self) -> None:
        self.assertAlmostEqual(0.0, GEOMETRY.angular_error((1, 2, 3), (2, 4, 6)), places=14)
        self.assertAlmostEqual(math.pi, GEOMETRY.angular_error((1, 0, 0), (-7, 0, 0)), places=14)
        with self.assertRaises(ValueError):
            GEOMETRY.angular_error((0, 0, 0), (1, 0, 0))


if __name__ == "__main__":
    unittest.main()
