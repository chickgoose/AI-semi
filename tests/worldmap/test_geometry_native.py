"""Native standard-library tests for the frozen worldmap geometry ABI."""

from __future__ import annotations

import math
import unittest

import worldmap.geometry as geometry
from worldmap.geometry import (
    angular_error,
    cell_count,
    project,
    project_fixed,
    projection_error,
    unproject,
)


def grid(kind: str, width: int = 8, height: int = 4) -> dict[str, object]:
    return {"kind": kind, "width": width, "height": height}


class GridContractTests(unittest.TestCase):
    def test_cell_counts(self) -> None:
        self.assertEqual(cell_count(grid("erp")), 32)
        self.assertEqual(cell_count(grid("oct")), 32)
        self.assertEqual(cell_count(grid("cube")), 192)

    def test_invalid_grids(self) -> None:
        bad = (
            {},
            {"kind": "bad", "width": 2, "height": 2},
            {"kind": "erp", "width": 0, "height": 2},
            {"kind": "erp", "width": 2, "height": -1},
            {"kind": "erp", "width": True, "height": 2},
        )
        for item in bad:
            with self.subTest(item=item), self.assertRaises((TypeError, ValueError)):
                cell_count(item)

    def test_invalid_rays_methods_and_addresses(self) -> None:
        for ray in ((0, 0, 0), (math.inf, 0, 1), (math.nan, 0, 1), (1, 2)):
            with self.subTest(ray=ray), self.assertRaises((TypeError, ValueError)):
                project(ray, grid("oct"))
        with self.assertRaises(ValueError):
            project((0, 0, 1), grid("erp"), method="unknown")
        for ray in ((0, 0, 0), (1 << 23, 0, 0), (1.0, 0, 0), (True, 0, 1)):
            with self.subTest(ray=ray), self.assertRaises((TypeError, ValueError)):
                project_fixed(ray, grid("cube"))
        for address in (-1, cell_count(grid("erp"))):
            with self.assertRaises(ValueError):
                unproject(address, grid("erp"))
        with self.assertRaises(TypeError):
            unproject(1.5, grid("oct"))


class ErpTests(unittest.TestCase):
    def test_a6_q30_table_definition_and_convenience_rounding(self) -> None:
        self.assertEqual(geometry._erp_elevation_boundaries(8)[0], (1, 916495974))
        self.assertEqual(geometry._erp_local_quadrant_table()[256], (759250125, 759250125))
        scale = 1 << 22
        self.assertEqual(geometry._quantize_ray_to_abi((1.0, 0.5 / scale, 0.0)), (scale, 0, 0))
        self.assertEqual(geometry._quantize_ray_to_abi((1.0, 1.5 / scale, 0.0)), (scale, 2, 0))

    def test_frozen_axes_reference_and_fixed(self) -> None:
        expected = {
            (0, 0, 1): 2 * 8 + 4,   # zero longitude
            (1, 0, 0): 2 * 8 + 6,   # +pi/2
            (-1, 0, 0): 2 * 8 + 2,  # -pi/2
            (0, 0, -1): 2 * 8,      # frozen negative-Z seam
            (0, 1, 0): 0,           # north pole, column zero
            (0, -1, 0): 3 * 8,      # south pole, column zero
        }
        for ray, address in expected.items():
            with self.subTest(ray=ray):
                self.assertEqual(project(ray, grid("erp")), address)
                self.assertEqual(project_fixed(ray, grid("erp")), address)

    def test_finite_boundary_ties_own_larger_bins(self) -> None:
        self.assertEqual(project_fixed((1, 0, 1), grid("erp")), 2 * 8 + 5)
        self.assertEqual(project_fixed((0, 1, 1), grid("erp")), 1 * 8 + 4)
        self.assertEqual(project_fixed((0, -1, 1), grid("erp")), 3 * 8 + 4)

    def test_direct_convenience_is_finite_alias(self) -> None:
        rays = ((0.1, 0.2, 1.0), (-3.0, 2.0, -1.0), (1.0, -4.0, 2.0))
        for ray in rays:
            self.assertEqual(
                project(ray, grid("erp", 17, 9), method="finite"),
                project(ray, grid("erp", 17, 9), method="direct"),
            )

    def test_extreme_float_scale_is_finite_and_homogeneous(self) -> None:
        for magnitude in (1e308, 1e-300, 1e-320):
            ray = (magnitude, -0.5 * magnitude, 0.25 * magnitude)
            for kind in ("erp", "cube", "oct"):
                item = grid(kind, 16, 8)
                self.assertEqual(project(ray, item), project((1, -0.5, 0.25), item))
                self.assertEqual(
                    project(ray, item, method="finite"),
                    project((1, -0.5, 0.25), item, method="finite"),
                )


class CubeTests(unittest.TestCase):
    def test_face_order_and_centers(self) -> None:
        rays = ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1))
        local_center = 2 * 4 + 2
        for face, ray in enumerate(rays):
            expected = face * 16 + local_center
            with self.subTest(face=face):
                self.assertEqual(project(ray, grid("cube", 4, 4)), expected)
                self.assertEqual(project_fixed(ray, grid("cube", 4, 4)), expected)

    def test_major_axis_priority_and_row_orientation(self) -> None:
        self.assertLess(project_fixed((1, 1, 1), grid("cube", 4, 4)), 16)
        plus_v = project_fixed((0, 1, 2), grid("cube", 4, 4)) % 16
        minus_v = project_fixed((0, -1, 2), grid("cube", 4, 4)) % 16
        self.assertLess(plus_v // 4, minus_v // 4)


class OctTests(unittest.TestCase):
    def test_axes_and_lower_fold_owner(self) -> None:
        expected = {
            (0, 0, 1): 2 * 4 + 2,
            (1, 0, 0): 2 * 4 + 3,
            (-1, 0, 0): 2 * 4,
            (0, 1, 0): 2,
            (0, -1, 0): 3 * 4 + 2,
            (0, 0, -1): 3,
        }
        for ray, address in expected.items():
            with self.subTest(ray=ray):
                self.assertEqual(project(ray, grid("oct", 4, 4)), address)
                self.assertEqual(project_fixed(ray, grid("oct", 4, 4)), address)

    def test_scale_invariance_for_integer_direct_maps(self) -> None:
        for kind in ("cube", "oct"):
            for ray in ((1, 2, 3), (-7, 2, -4), (0, -5, 2)):
                with self.subTest(kind=kind, ray=ray):
                    self.assertEqual(
                        project_fixed(ray, grid(kind, 13, 9)),
                        project_fixed(tuple(17 * value for value in ray), grid(kind, 13, 9)),
                    )


class InverseAndQualityTests(unittest.TestCase):
    def test_every_small_cell_center_roundtrips(self) -> None:
        grids = (grid("erp", 7, 5), grid("cube", 3, 2), grid("oct", 7, 5))
        for item in grids:
            for address in range(cell_count(item)):
                with self.subTest(grid=item, address=address):
                    ray = unproject(address, item)
                    self.assertAlmostEqual(sum(value * value for value in ray), 1.0, places=13)
                    self.assertEqual(project(ray, item), address)
                    self.assertEqual(project(ray, item, method="finite"), address)

    def test_angular_and_projection_error(self) -> None:
        self.assertAlmostEqual(angular_error((1, 0, 0), (2, 0, 0)), 0.0)
        self.assertAlmostEqual(angular_error((1, 0, 0), (-1, 0, 0)), math.pi)
        for kind in ("erp", "cube", "oct"):
            error = projection_error((1.2, -0.4, 2.3), grid(kind, 32, 16))
            self.assertGreaterEqual(error, 0.0)
            self.assertLessEqual(error, math.pi)

    def test_angular_error_extreme_scales(self) -> None:
        self.assertEqual(angular_error((1e308, 1e308, 0), (1e308, 1e308, 0)), 0.0)
        self.assertEqual(angular_error((1e-300, 0, 0), (2e-300, 0, 0)), 0.0)
        self.assertAlmostEqual(angular_error((1e-300, 0, 0), (-1e-300, 0, 0)), math.pi)

    def test_signed_24_bit_extremes_are_legal(self) -> None:
        rays = (
            (-(1 << 23), 0, 0),
            ((1 << 23) - 1, 0, 0),
            (-(1 << 23), (1 << 23) - 1, -(1 << 23)),
        )
        for kind in ("erp", "cube", "oct"):
            for ray in rays:
                address = project_fixed(ray, grid(kind, 8, 4))
                self.assertGreaterEqual(address, 0)
                self.assertLess(address, cell_count(grid(kind, 8, 4)))


if __name__ == "__main__":
    unittest.main()
