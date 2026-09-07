#!/usr/bin/env python3
"""Deterministic structural and mapping checks for scale240_wrapper_8x8."""

from __future__ import annotations

from pathlib import Path
import re
from typing import Set, Tuple
import unittest


ROOT = Path(__file__).resolve().parents[2]
WRAPPER = ROOT / "rtl" / "scale240" / "scale240_wrapper_8x8.sv"
RTL_FILELIST = ROOT / "rtl" / "scale240" / "scale240_wrapper_8x8.f"
TEST_FILELIST = ROOT / "tests" / "scale240_wrapper_8x8" / "files.f"


def map_pixel(pixel: int) -> Tuple[int, int, int]:
    if not 0 <= pixel < 64:
        raise ValueError("pixel must be in [0, 63]")
    x_coord = pixel % 8
    y_coord = pixel // 8
    tile_x = x_coord // 4
    tile_y = y_coord // 4
    leaf = tile_y * 2 + tile_x
    local_source = (y_coord % 4) * 4 + (x_coord % 4)
    tile_id = tile_y * 60 + tile_x
    return leaf, local_source, tile_id


def inverse_map(leaf: int, local_source: int) -> int:
    tile_x = leaf % 2
    tile_y = leaf // 2
    local_x = local_source % 4
    local_y = local_source // 4
    return ((tile_y * 4 + local_y) * 8) + tile_x * 4 + local_x


def pack_packet(
    tag_width: int,
    tile_id: int,
    row: int,
    column_mask: int,
    polarity_mask: int,
    tags: Tuple[int, int, int, int],
) -> int:
    value = polarity_mask & 0xF
    value |= (column_mask & 0xF) << 4
    value |= (row & 0x3) << 8
    value |= tile_id << 10
    tag_mask = (1 << tag_width) - 1
    for column, tag in enumerate(tags):
        value |= (tag & tag_mask) << (22 + column * tag_width)
    return value


class WrapperMappingTest(unittest.TestCase):
    def test_all_64_pixels_are_a_bijection(self) -> None:
        seen_pairs: Set[Tuple[int, int]] = set()
        tile_population = {0: 0, 1: 0, 60: 0, 61: 0}
        for pixel in range(64):
            leaf, local_source, tile_id = map_pixel(pixel)
            self.assertIn(leaf, range(4))
            self.assertIn(local_source, range(16))
            self.assertEqual(inverse_map(leaf, local_source), pixel)
            self.assertNotIn((leaf, local_source), seen_pairs)
            seen_pairs.add((leaf, local_source))
            tile_population[tile_id] += 1
        self.assertEqual(len(seen_pairs), 64)
        self.assertEqual(tile_population, {0: 16, 1: 16, 60: 16, 61: 16})

    def test_boundary_pixels_and_linear_tile_ids(self) -> None:
        expected = {
            0: (0, 0, 0),
            3: (0, 3, 0),
            4: (1, 0, 1),
            31: (1, 15, 1),
            32: (2, 0, 60),
            35: (2, 3, 60),
            36: (3, 0, 61),
            59: (2, 15, 60),
            60: (3, 12, 61),
            63: (3, 15, 61),
        }
        self.assertEqual({pixel: map_pixel(pixel) for pixel in expected}, expected)

    def test_exact_payload_fields(self) -> None:
        for tag_width in (1, 7, 12, 32):
            with self.subTest(tag_width=tag_width):
                tag_mask = (1 << tag_width) - 1
                tags = tuple((column + 1) & tag_mask for column in range(4))
                value = pack_packet(tag_width, 61, 3, 0xD, 0x9, tags)
                packet_width = (tag_width * 4) + 10 + 12
                for column, tag in enumerate(tags):
                    self.assertEqual(
                        (value >> (22 + column * tag_width)) & tag_mask, tag
                    )
                self.assertEqual(value & 0xF, 0x9)
                self.assertEqual((value >> 4) & 0xF, 0xD)
                self.assertEqual((value >> 8) & 0x3, 3)
                self.assertEqual((value >> 10) & 0xFFF, 61)
                self.assertLess(value, 1 << packet_width)
        self.assertEqual((12 * 4) + 10 + 12, 70)
        self.assertEqual(12 + 4 * 32 + 10, 150)

    def test_wrapper_structure_and_filelists(self) -> None:
        source = WRAPPER.read_text(encoding="utf-8")
        compact = re.sub(r"\s+", " ", source)
        self.assertIn("module scale240_wrapper_8x8", source)
        self.assertEqual(source.count("scale240_hybrid_overflow_leaf_4x4 #("), 1)
        self.assertIn("leaf_index = 0; leaf_index < 4", compact)
        self.assertIn("LEAF_TILE_ID = (LEAF_TILE_Y * 60) + LEAF_TILE_X", compact)
        self.assertIn(".ENABLE_STATS(0)", source)
        self.assertIn(".INPUT_COUNT(8)", source)
        self.assertIn("GLOBAL_PIXEL = (((tile_y * 4) + local_y) * 8)", compact)
        self.assertIn("LOCAL_SOURCE = (local_y * 4) + local_x", compact)
        self.assertIn("accepted_o[GLOBAL_PIXEL]", source)
        self.assertIn("overrun_o[GLOBAL_PIXEL]", source)
        self.assertIn("assign idle_o = (&leaf_idle) && !(|out_valid_o)", compact)
        self.assertIn(
            "merge_in_valid[(2*leaf_index)+0] = leaf_lane_valid[leaf_index][0]",
            compact,
        )
        self.assertIn(
            "leaf_lane_ready[leaf_index][1] = merge_in_ready[(2*leaf_index)+1]",
            compact,
        )
        self.assertRegex(
            compact,
            r"merge_in_payload\[\(2\*leaf_index\)\+0\] = \{ "
            r"leaf_lane_tags\[leaf_index\]\[0\], "
            r"leaf_lane_tile_id\[leaf_index\]\[0\], "
            r"leaf_lane_row\[leaf_index\]\[0\], "
            r"leaf_lane_col_mask\[leaf_index\]\[0\], "
            r"leaf_lane_polarity_mask\[leaf_index\]\[0\] \}",
        )
        self.assertGreaterEqual(source.count(".rst_i(rst_i)"), 2)
        self.assertNotIn("rst_ni", source)

        rtl_files = RTL_FILELIST.read_text(encoding="utf-8").splitlines()
        self.assertEqual(
            rtl_files,
            [
                "rtl/scale240/scale240_hybrid_overflow_leaf_4x4.sv",
                "rtl/scale240/scale240_merge2.sv",
                "rtl/scale240/scale240_wrapper_8x8.sv",
            ],
        )
        test_files = TEST_FILELIST.read_text(encoding="utf-8").splitlines()
        self.assertEqual(
            test_files,
            rtl_files + ["tests/scale240_wrapper_8x8/scale240_wrapper_8x8_tb.sv"],
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
