import unittest
from unittest.mock import patch

from PIL import Image

from comic_translate_desktop.background_repair import BackgroundRepair
from comic_translate_desktop.ui.retouch_tools import (
    BrushStroke,
    apply_brush_stroke,
    clamp_point,
    lasso_selection,
    mask_box,
    screentone_mask,
    stroke_bounds,
)


class RetouchToolGeometryTests(unittest.TestCase):
    def test_points_are_clamped_and_bounds_are_half_open(self):
        self.assertEqual(clamp_point((-5, 99), (20, 30)), (0, 29))
        self.assertEqual(stroke_bounds(((2, 3), (18, 25)), 2, (20, 30)), (0, 1, 20, 28))

    def test_round_caps_fill_gaps_and_right_strokes_erase(self):
        mask = Image.new('L', (40, 30), 0)
        stroke = BrushStroke(((3, 4), (36, 4)), 3)
        apply_brush_stroke(mask, stroke)
        self.assertEqual(mask_box(mask), (0, 1, 40, 8))
        self.assertEqual(mask.getpixel((20, 4)), 255)
        apply_brush_stroke(mask, BrushStroke(((3, 4), (36, 4)), 3, erase=True))
        self.assertIsNone(mask_box(mask))

    def test_empty_strokes_are_rejected(self):
        with self.assertRaises(ValueError):
            BrushStroke((), 4)
        with self.assertRaises(ValueError):
            BrushStroke(((1, 1),), 0)

    def test_screentone_stays_aligned_across_page_selections(self):
        full = screentone_mask((0, 0, 60, 42), 12, 4)
        region = (7, 11, 38, 32)
        self.assertEqual(screentone_mask(region, 12, 4).tobytes(), full.crop(region).tobytes())
        self.assertEqual(full.getpixel((3, 3)), 255)
        self.assertEqual(full.getpixel((9, 9)), 255)
        self.assertEqual(full.getpixel((0, 0)), 0)

    def test_lasso_closes_and_keeps_concave_selection(self):
        points = [(5, 4), (10, 4), (10, 6), (7, 6), (7, 10), (5, 10)]
        box, mask = lasso_selection(points, (20, 20))
        self.assertEqual(box, (5, 4, 11, 11))
        self.assertEqual(mask.mode, 'L')
        self.assertEqual(mask.getbbox(), (0, 0, 6, 7))
        self.assertEqual(mask.getpixel((1, 5)), 255)
        self.assertEqual(mask.getpixel((4, 5)), 0)

    def test_lasso_clamps_and_ignores_duplicate_points(self):
        points = [(-5, -5), (0, 0), (15, 0), (15, 5), (0, 5), (-5, -5), (-5, -5)]
        box, mask = lasso_selection(points, (10, 6))
        self.assertEqual(box, (0, 0, 10, 6))
        self.assertEqual(mask.getextrema(), (255, 255))

    def test_lasso_ignores_short_and_collinear_gestures(self):
        for points in ([], [(1, 1)], [(1, 1), (5, 4), (1, 1)],
                       [(1, 1), (5, 5), (9, 9)], [(1, -2), (5, -3), (8, -1)]):
            with self.subTest(points=points):
                self.assertEqual(lasso_selection(points, (20, 20)), (None, None))

    def test_lasso_leaves_a_hole_where_the_path_encloses_an_area_twice(self):
        points = [(1, 1), (9, 1), (9, 9), (1, 9), (1, 1),
                  (3, 3), (7, 3), (7, 7), (3, 7), (3, 3)]
        box, mask = lasso_selection(points, (11, 11))
        self.assertEqual(box, (1, 1, 10, 10))
        self.assertEqual(mask.getpixel((4, 4)), 0)
        self.assertEqual(mask.getpixel((1, 4)), 255)
        self.assertEqual(mask.getpixel((2, 4)), 255)

    def test_background_repair_mask_preserves_pixels_inside_bounding_box(self):
        engine = BackgroundRepair('unused')
        engine._inpainter = lambda image, mask: Image.new('RGB', image.size, 'black')
        source = Image.new('RGB', (80, 80), 'white')
        mask = Image.new('L', (20, 20), 0)
        mask.paste(255, (0, 0, 10, 20))
        with patch('comic_translate_desktop.background_repair.reconstruct_background', return_value=None):
            repaired = engine.repair_region(source, (20, 20, 40, 40), mask)
        self.assertEqual(repaired.getpixel((2, 10)), (0, 0, 0))
        self.assertEqual(repaired.getpixel((17, 10)), (255, 255, 255))


if __name__ == '__main__':
    unittest.main()
