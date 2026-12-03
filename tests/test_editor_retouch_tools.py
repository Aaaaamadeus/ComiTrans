import unittest
from unittest.mock import patch

from PIL import Image, ImageChops, ImageDraw
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QPushButton

from comic_translate_core.restoration import save_original
from comic_translate_desktop.background_repair import BackgroundRepair
from comic_translate_desktop.ui.halftone_dialog import HalftoneDialog
from tests import test_editor_live_preview as fixtures
from tests import test_background_repair as repair_fixtures


class EditorRetouchToolTests(unittest.TestCase):
    setUpClass = classmethod(fixtures.EditorLivePreviewTests.setUpClass.__func__)
    tearDownClass = classmethod(fixtures.EditorLivePreviewTests.tearDownClass.__func__)
    setUp = fixtures.EditorLivePreviewTests.setUp
    page = fixtures.EditorLivePreviewTests.page
    editor = fixtures.EditorLivePreviewTests.editor
    canvas_editor = fixtures.EditorLivePreviewTests.canvas_editor
    destroy_editor = staticmethod(fixtures.EditorLivePreviewTests.destroy_editor)
    wait_repair = repair_fixtures.BackgroundRepairTests.wait_repair

    @staticmethod
    def point(canvas, x, y):
        page = canvas.page_rect()
        return (page.topLeft() + QPointF(x * page.width() / canvas.image_size.width(),
                                        y * page.height() / canvas.image_size.height())).toPoint()

    def drag(self, canvas, button, start, end, modifiers=Qt.NoModifier):
        start, end = self.point(canvas, *start), self.point(canvas, *end)
        QTest.mousePress(canvas, button, modifiers, pos=start)
        QTest.mouseMove(canvas, end)
        QTest.mouseRelease(canvas, button, modifiers, pos=end)

    def lasso(self, canvas, points, *, cancel=False):
        points = [self.point(canvas, *xy) for xy in points]
        QTest.mousePress(canvas, Qt.LeftButton, pos=points[0])
        for point in points[1:]:
            QTest.mouseMove(canvas, point)
        if cancel:
            QTest.keyClick(canvas, Qt.Key_Escape)
        QTest.mouseRelease(canvas, Qt.LeftButton, pos=points[-1])

    def test_double_click_edits_non_selected_block_at_same_zoom(self):
        output, _ = self.page(two_blocks=True)
        editor = self.canvas_editor(output, .5)
        canvas = editor.preview._label
        editor._text_tool.trigger()
        QTest.mouseDClick(canvas, Qt.LeftButton, pos=self.point(canvas, 440, 500))
        self.assertEqual(editor.block_list.currentRow(), 1)
        self.assertTrue(editor._text_dialog.isVisible())
        self.assertEqual(editor.preview._scale, .5)
        editor._text_dialog.target.setPlainText('画布校对')
        editor._text_dialog.close()
        self.assertTrue(editor.save_image())
        self.assertEqual(editor.items[1]['text'], '画布校对')

    def test_brush_erase_and_commit_share_mask_and_undo(self):
        output, _ = self.page()
        editor = self.canvas_editor(output, .5)
        canvas = editor.preview._label
        before = editor._cleaned_image.copy()
        editor._brush_tool.trigger()
        self.drag(canvas, Qt.LeftButton, (15, 25), (95, 25))
        self.drag(canvas, Qt.RightButton, (55, 25), (55, 25))
        box, mask = editor._repair_box, editor._repair_mask.copy()
        self.assertEqual(mask.getpixel((55 - box[0], 25 - box[1])), 0)
        _, overlay = canvas.brush_overlay
        self.assertEqual(overlay.pixelColor(55 - box[0], 25 - box[1]).alpha(), 0)
        self.assertFalse(editor._fill_white_action.isEnabled())
        with patch.object(editor._repair_engine, 'repair_region',
                          side_effect=lambda image, bounds, *, selection_mask: Image.composite(
                              Image.new('RGB', selection_mask.size, 'black'), image.crop(bounds), selection_mask)):
            editor._repair_btn.click()
            self.wait_repair(editor)
        difference = ImageChops.difference(before, editor._cleaned_image)
        self.assertEqual(difference.getbbox(), box)
        self.assertEqual(editor._cleaned_image.getpixel((55, 25)), before.getpixel((55, 25)))
        self.assertIsNone(canvas.brush_overlay)
        self.assertTrue(editor.undo_background_repair())
        self.assertEqual(editor._cleaned_image.tobytes(), before.tobytes())

    def test_right_drag_restores_only_overlapping_background_in_legacy_page(self):
        output, _ = self.page()
        editor = self.canvas_editor(output)
        canvas = editor.preview._label
        before = editor._cleaned_image.copy()
        editor._rectangle_tool.trigger()
        editor._resize_region_from_canvas((10, 10, 70, 70))
        editor._fill_repair_region((0, 0, 0))
        filled = editor._cleaned_image.copy()
        self.drag(canvas, Qt.RightButton, (40, 5), (80, 80))
        self.assertEqual(ImageChops.difference(filled, editor._cleaned_image).getbbox(), (40, 10, 70, 70))
        self.assertEqual(editor._cleaned_image.getpixel((45, 20)), before.getpixel((45, 20)))
        self.assertTrue(editor.undo_background_repair())
        self.assertEqual(editor._cleaned_image.tobytes(), filled.tobytes())
        self.assertTrue(editor.undo_background_repair())

    def test_rectangle_auto_repairs_on_release_only(self):
        output, _ = self.page()
        editor = self.canvas_editor(output)
        canvas = editor.preview._label
        self.assertFalse(any(button.text() == '框选背景' for button in editor.findChildren(QPushButton)))
        editor._rectangle_tool.trigger()
        self.assertFalse(editor._auto_rectangle_action.isChecked())
        editor._auto_rectangle_action.trigger()
        with patch.object(editor._repair_engine, 'repair_region',
                          side_effect=lambda image, bounds: Image.new('RGB', image.crop(bounds).size, 'black')) as repair:
            start, end = self.point(canvas, 14, 18), self.point(canvas, 80, 62)
            QTest.mousePress(canvas, Qt.LeftButton, pos=start)
            QTest.mouseMove(canvas, end)
            QTest.keyClick(canvas, Qt.Key_Escape)
            QTest.mouseRelease(canvas, Qt.LeftButton, pos=end)
            repair.assert_not_called()
            self.drag(canvas, Qt.LeftButton, (14, 18), (80, 62))
            self.wait_repair(editor)
            repair.assert_called_once()
        self.assertEqual(editor._cleaned_image.getpixel((40, 40)), (0, 0, 0))

    def test_wand_fills_only_connected_pixels_and_retains_exact_redo(self):
        output, _ = self.page()
        cleaned = output.parent.with_name('output_cleaned') / 'page_cleaned.png'
        with Image.open(cleaned) as source:
            before = source.copy()
        draw = ImageDraw.Draw(before)
        draw.rectangle((18, 18, 58, 42), fill='#333333')
        draw.rectangle((18, 18, 30, 31), fill='#3b3b3b')
        draw.rectangle((28, 28, 46, 37), fill='white')
        draw.rectangle((70, 18, 83, 30), fill='#333333')
        before.save(cleaned)
        editor = self.canvas_editor(output)
        canvas = editor.preview._label
        editor._wand_tool.trigger()
        QTest.mouseClick(canvas, Qt.LeftButton, pos=self.point(canvas, 22, 22))
        self.assertEqual(editor._repair_box, (18, 18, 59, 43))
        self.assertEqual(editor._repair_mask.getpixel((20, 15)), 0)
        self.assertTrue(editor._fill_black_action.isEnabled())
        editor._fill_black_action.trigger()
        filled = editor._cleaned_image.copy()
        self.assertEqual(filled.getpixel((50, 28)), (0, 0, 0))
        self.assertEqual(filled.getpixel((34, 32)), (255, 255, 255))
        self.assertEqual(filled.getpixel((75, 25)), before.getpixel((75, 25)))
        self.assertTrue(editor._repair_undo.isEnabled())
        QTest.keyClick(canvas, Qt.Key_Z, Qt.ControlModifier)
        self.assertEqual(editor._cleaned_image.tobytes(), before.tobytes())
        self.assertTrue(editor._repair_redo_action.isEnabled())
        editor._repair_redo_action.trigger()
        self.assertEqual(editor._cleaned_image.tobytes(), filled.tobytes())
        self.assertTrue(editor.undo_background_repair())
        editor._fill_white_action.trigger()
        self.assertFalse(editor.redo_background_repair())
        self.assertFalse(editor._repair_redo_action.isEnabled())

    def test_lasso_fills_a_concave_shape_and_stays_in_edit_history(self):
        output, _ = self.page()
        editor = self.canvas_editor(output, .5)
        canvas = editor.preview._label
        before = editor._cleaned_image.copy()
        editor._brush_tool.trigger()
        editor._retouch_icon_buttons['lasso'].click()
        self.assertFalse(editor._brush_tool.isChecked())
        self.assertTrue(editor._lasso_tool.isChecked())
        self.lasso(canvas, [(20, 20), (84, 20), (84, 40), (40, 40), (40, 84), (20, 84)])

        box, mask = editor._repair_box, editor._repair_mask
        self.assertTrue(editor._fill_black_action.isEnabled())
        self.assertTrue(editor._clear_selection_action.isEnabled())
        self.assertIsNotNone(canvas.brush_overlay)
        self.assertEqual(mask.getpixel((28 - box[0], 64 - box[1])), 255)
        self.assertEqual(mask.getpixel((64 - box[0], 64 - box[1])), 0)
        editor._fill_black_action.trigger()
        self.assertEqual(editor._cleaned_image.getpixel((28, 64)), (0, 0, 0))
        self.assertEqual(editor._cleaned_image.getpixel((64, 64)), before.getpixel((64, 64)))
        self.assertTrue(editor.undo_edit())
        self.assertEqual(editor._cleaned_image.tobytes(), before.tobytes())
        editor._retouch_icon_buttons['clear-selection'].click()
        self.assertIsNone(editor._repair_box)
        self.assertIsNone(canvas.brush_overlay)

    def test_lasso_cancel_and_masked_repair_in_continuous_view(self):
        output, _ = self.page()
        editor = self.canvas_editor(output, .5)
        before = editor._cleaned_image.copy()
        editor._lasso_tool.trigger()
        editor.preview.set_continuous(True)
        canvas = editor.preview._label
        path = [(20, 20), (82, 20), (20, 82)]
        self.lasso(canvas, path, cancel=True)
        self.assertIsNone(editor._repair_box)
        self.assertFalse(editor._repair_btn.isEnabled())
        self.assertTrue(editor._lasso_tool.isChecked())

        self.lasso(canvas, path)
        box, mask = editor._repair_box, editor._repair_mask
        self.assertEqual(mask.getpixel((30 - box[0], 30 - box[1])), 255)
        self.assertEqual(mask.getpixel((70 - box[0], 70 - box[1])), 0)
        with patch.object(editor._repair_engine, 'repair_region',
                          side_effect=lambda image, bounds, *, selection_mask: Image.composite(
                              Image.new('RGB', selection_mask.size, 'black'),
                              image.crop(bounds), selection_mask)) as repair:
            editor._repair_btn.click()
            self.wait_repair(editor)
            repair.assert_called_once()
        self.assertEqual(editor._cleaned_image.getpixel((30, 30)), (0, 0, 0))
        self.assertEqual(editor._cleaned_image.getpixel((70, 70)), before.getpixel((70, 70)))
        self.assertIsNone(canvas.brush_overlay)
        self.assertTrue(editor.undo_edit())
        self.assertEqual(editor._cleaned_image.tobytes(), before.tobytes())

    def test_paint_pen_shift_stroke_and_ellipse_use_fill_color(self):
        output, _ = self.page()
        editor = self.canvas_editor(output)
        canvas = editor.preview._label
        editor._accept_fill_color(QColor('#ff0000'))
        editor._paint_tool.trigger()
        start, bend, end = (20, 30), (55, 84), (89, 30)
        QTest.mousePress(canvas, Qt.LeftButton, Qt.ShiftModifier, pos=self.point(canvas, *start))
        QTest.mouseMove(canvas, self.point(canvas, *bend))
        QTest.mouseRelease(canvas, Qt.LeftButton, Qt.ShiftModifier, pos=self.point(canvas, *end))
        self.assertEqual(editor._cleaned_image.getpixel((55, 30)), (255, 0, 0))
        self.assertEqual(editor._cleaned_image.getpixel(bend), (255, 238, 221))
        editor._accept_fill_color(QColor('blue'))
        QTest.mouseClick(canvas, Qt.RightButton, pos=self.point(canvas, 55, 30))
        self.assertEqual(editor._fill_color.name(), '#ff0000')
        editor._rectangle_tool.trigger()
        self.drag(canvas, Qt.LeftButton, (15, 95), (83, 141))
        editor._fill_ellipse_action.trigger()
        self.assertEqual(editor._cleaned_image.getpixel((49, 118)), (255, 0, 0))
        self.assertEqual(editor._cleaned_image.getpixel((15, 95)), (255, 238, 221))
        self.assertTrue(editor.save_image())
        with Image.open(editor.cleaned_path) as saved:
            self.assertEqual(saved.getpixel((49, 118)), (255, 0, 0))

    def test_freehand_opacity_uses_the_same_ink_in_preview_and_output(self):
        output, _ = self.page()
        editor = self.canvas_editor(output)
        canvas = editor.preview._label
        editor._paint_tool.trigger()
        with patch('comic_translate_desktop.ui.editor_page.QInputDialog.getInt', return_value=(50, True)):
            editor._choose_paint_opacity()
        editor._accept_fill_color(QColor('black'))
        self.assertEqual(canvas.paint_ink.getRgb(), (0, 0, 0, 128))
        self.drag(canvas, Qt.LeftButton, (20, 30), (60, 30))
        self.assertEqual(editor._cleaned_image.getpixel((40, 30)), (127, 119, 110))
        self.assertEqual(editor._cleaned_image.getpixel((40, 50)), (255, 238, 221))

    def test_halftone_tool_applies_and_undoes_dots_in_the_dragged_region(self):
        output, _ = self.page()
        editor = self.canvas_editor(output)
        canvas = editor.preview._label
        before = editor._cleaned_image.copy()
        editor._halftone_tool.trigger()
        with patch.object(HalftoneDialog, 'exec', return_value=1):
            self.drag(canvas, Qt.LeftButton, (10, 10), (90, 80))
        patch_box = (10, 10, 90, 80)
        changed = ImageChops.difference(before, editor._cleaned_image)
        self.assertIsNotNone(changed.crop(patch_box).getbbox())
        changed.paste((0, 0, 0), patch_box)
        self.assertIsNone(changed.getbbox())
        QTest.keyClick(canvas, Qt.Key_Z, Qt.ControlModifier)
        self.assertEqual(editor._cleaned_image.tobytes(), before.tobytes())

    def test_original_opacity_stays_in_view_and_resets_on_page_change(self):
        output, _ = self.page()
        save_original(output, Image.new('RGB', (600, 700), 'blue'))
        other, _ = self.page('other')
        editor = self.canvas_editor(output, .5)
        editor.preview.set_regions([], visible=False)
        editor.preview.set_region(None)
        canvas = editor.preview._label
        sample = self.point(canvas, 50, 35)
        editor._original_compare_action.trigger()
        self.assertTrue(editor._original_compare_row.isVisible())
        alpha_blend = canvas.grab().toImage().pixelColor(sample)
        self.assertTrue(110 < alpha_blend.red() < 145)
        editor._original_opacity.setValue(100)
        self.assertEqual(canvas.grab().toImage().pixelColor(sample), QColor('blue'))
        editor.preview.set_continuous(True)
        self.assertIsNone(canvas.original_overlay[0])
        self.assertEqual(editor.preview._label.original_overlay[1], 100)
        editor.preview.set_continuous(False)
        self.assertEqual(editor.preview._label.grab().toImage().pixelColor(sample), QColor('blue'))
        self.assertFalse(editor._dirty)
        self.assertTrue(editor.save_image())
        with Image.open(editor.output_path) as saved:
            self.assertEqual(saved.getpixel((50, 35)), (255, 238, 221))
        self.assertTrue(editor.load_page(other))
        self.assertFalse(editor._original_compare_action.isChecked())
        self.assertFalse(editor._original_compare_row.isVisible())
        self.assertIsNone(editor.preview._label.original_overlay[0])

    def test_masked_inference_keeps_unselected_pixels(self):
        engine = BackgroundRepair('unused')
        engine._inpainter = lambda image, mask: Image.new('RGB', image.size, 'black')
        source = Image.new('RGB', (60, 60), 'white')
        mask = Image.new('L', (20, 20))
        mask.paste(255, (0, 0, 10, 20))
        with patch('comic_translate_desktop.background_repair.reconstruct_background', return_value=None):
            repaired = engine.repair_region(source, (20, 20, 40, 40), selection_mask=mask)
        self.assertEqual(repaired.getpixel((2, 10)), (0, 0, 0))
        self.assertEqual(repaired.getpixel((17, 10)), (255, 255, 255))
