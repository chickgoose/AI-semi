import unittest

from benchmarks.redred_cluster2_scale240.reference import (
    SENSOR_HEIGHT,
    SENSOR_WIDTH,
    TILE_HEIGHT,
    TILE_SIZE,
    TILE_WIDTH,
    PolarizedPixel,
    RowBitmapRecord,
    TileLocalCoordinate,
    expand_row_bitmap,
    pixel_to_tile_local,
    tile_local_to_pixel,
)


class CoordinateMappingTest(unittest.TestCase):
    def test_geometry_is_exactly_240x180_to_60x45_of_4x4_tiles(self) -> None:
        self.assertEqual((SENSOR_WIDTH, SENSOR_HEIGHT), (240, 180))
        self.assertEqual(TILE_SIZE, 4)
        self.assertEqual((TILE_WIDTH, TILE_HEIGHT), (60, 45))
        self.assertEqual(TILE_WIDTH * TILE_SIZE, SENSOR_WIDTH)
        self.assertEqual(TILE_HEIGHT * TILE_SIZE, SENSOR_HEIGHT)

    def test_origins_seams_and_last_pixel(self) -> None:
        cases = {
            (0, 0): TileLocalCoordinate(0, 0, 0, 0),
            (3, 3): TileLocalCoordinate(0, 0, 3, 3),
            (4, 4): TileLocalCoordinate(1, 1, 0, 0),
            (239, 0): TileLocalCoordinate(59, 0, 3, 0),
            (0, 179): TileLocalCoordinate(0, 44, 0, 3),
            (239, 179): TileLocalCoordinate(59, 44, 3, 3),
        }
        for pixel, expected in cases.items():
            with self.subTest(pixel=pixel):
                self.assertEqual(pixel_to_tile_local(*pixel), expected)
                self.assertEqual(
                    tile_local_to_pixel(
                        expected.tile_x,
                        expected.tile_y,
                        expected.local_x,
                        expected.local_y,
                    ),
                    pixel,
                )

    def test_mapping_and_inverse_are_bijective_for_every_pixel(self) -> None:
        seen = set()
        for y in range(SENSOR_HEIGHT):
            for x in range(SENSOR_WIDTH):
                coordinate = pixel_to_tile_local(x, y)
                self.assertNotIn(coordinate, seen)
                seen.add(coordinate)
                self.assertEqual(
                    tile_local_to_pixel(
                        coordinate.tile_x,
                        coordinate.tile_y,
                        coordinate.local_x,
                        coordinate.local_y,
                    ),
                    (x, y),
                )
        self.assertEqual(len(seen), SENSOR_WIDTH * SENSOR_HEIGHT)

    def test_inverse_covers_every_tile_local_coordinate(self) -> None:
        pixels = {
            tile_local_to_pixel(tile_x, tile_y, local_x, local_y)
            for tile_y in range(TILE_HEIGHT)
            for tile_x in range(TILE_WIDTH)
            for local_y in range(TILE_SIZE)
            for local_x in range(TILE_SIZE)
        }
        self.assertEqual(len(pixels), SENSOR_WIDTH * SENSOR_HEIGHT)
        self.assertIn((0, 0), pixels)
        self.assertIn((239, 179), pixels)

    def test_coordinate_inputs_reject_booleans_nonintegers_and_bounds(self) -> None:
        for x, y in ((-1, 0), (240, 0), (0, -1), (0, 180)):
            with self.subTest(pixel=(x, y)), self.assertRaises(ValueError):
                pixel_to_tile_local(x, y)
        for x, y in ((True, 0), (0, False), (1.0, 0), (0, "1")):
            with self.subTest(pixel=(x, y)), self.assertRaises(TypeError):
                pixel_to_tile_local(x, y)

        invalid_inverse = (
            (-1, 0, 0, 0),
            (60, 0, 0, 0),
            (0, -1, 0, 0),
            (0, 45, 0, 0),
            (0, 0, -1, 0),
            (0, 0, 4, 0),
            (0, 0, 0, -1),
            (0, 0, 0, 4),
        )
        for coordinate in invalid_inverse:
            with self.subTest(coordinate=coordinate), self.assertRaises(ValueError):
                tile_local_to_pixel(*coordinate)


class RowBitmapExpansionTest(unittest.TestCase):
    def test_expands_selected_columns_with_corresponding_polarity(self) -> None:
        record = RowBitmapRecord(
            tile_x=12,
            tile_y=7,
            local_row=2,
            column_mask=0b1101,
            polarity_mask=0b1001,
        )
        self.assertEqual(
            expand_row_bitmap(record),
            (
                PolarizedPixel(48, 30, 1),
                PolarizedPixel(50, 30, 0),
                PolarizedPixel(51, 30, 1),
            ),
        )

    def test_all_masks_and_polarities_expand_exactly(self) -> None:
        for column_mask in range(16):
            for polarity_mask in range(16):
                with self.subTest(
                    column_mask=column_mask, polarity_mask=polarity_mask
                ):
                    events = expand_row_bitmap(
                        RowBitmapRecord(59, 44, 3, column_mask, polarity_mask)
                    )
                    expected_columns = [
                        column for column in range(4) if column_mask & (1 << column)
                    ]
                    self.assertEqual(
                        [event.x for event in events],
                        [236 + column for column in expected_columns],
                    )
                    self.assertEqual([event.y for event in events], [179] * len(expected_columns))
                    self.assertEqual(
                        [event.polarity for event in events],
                        [(polarity_mask >> column) & 1 for column in expected_columns],
                    )

    def test_unselected_polarity_bits_do_not_create_or_change_events(self) -> None:
        low = expand_row_bitmap(RowBitmapRecord(0, 0, 1, 0b0100, 0b0100))
        high = expand_row_bitmap(RowBitmapRecord(0, 0, 1, 0b0100, 0b1111))
        self.assertEqual(low, high)
        self.assertEqual(low, (PolarizedPixel(2, 1, 1),))

    def test_empty_bitmap_expands_to_no_events(self) -> None:
        self.assertEqual(expand_row_bitmap(RowBitmapRecord(2, 3, 1, 0, 15)), ())

    def test_bitmap_records_validate_all_fields(self) -> None:
        valid = (0, 0, 0, 0, 0)
        bounds = (60, 45, 4, 16, 16)
        for index, upper_bound in enumerate(bounds):
            for bad_value in (-1, upper_bound):
                fields = list(valid)
                fields[index] = bad_value
                with self.subTest(index=index, value=bad_value), self.assertRaises(ValueError):
                    RowBitmapRecord(*fields)
            fields = list(valid)
            fields[index] = True
            with self.subTest(index=index, value=True), self.assertRaises(TypeError):
                RowBitmapRecord(*fields)

    def test_expansion_requires_a_typed_record(self) -> None:
        with self.assertRaises(TypeError):
            expand_row_bitmap((0, 0, 0, 1, 0))  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
