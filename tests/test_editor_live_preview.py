from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PIL import Image, ImageChops
from PySide6.QtCore import QSettings, Qt, QPointF, QCoreApplication, QEvent
from PySide6.QtGui import QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from comic_translate_desktop import config
from comic_translate_desktop.font_library import font_reference, import_font
from comic_translate_desktop.ui.editor_page import EditorPage


class EditorLivePreviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.preferences = tempfile.TemporaryDirectory()
        QSettings.setDefaultFormat(QSettings.IniFormat)
        QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, cls.preferences.name)

    @classmethod
    def tearDownClass(cls):
        cls.preferences.cleanup()

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        setting = patch.object(config, 'CONFIG_PATH', self.root / 'config.yaml')
        setting.start()
        self.addCleanup(setting.stop)
        # These tests compare typeset glyph pixels independently of output branding.
        config.save_ai_config({'watermark_enabled': False})

    def page(self, name='page', *, legacy=False, two_blocks=False):
        output = self.root / 'output' / f'{name}.png'
        cleaned = self.root / 'output_cleaned' / f'{name}_cleaned.png'
        layout = self.root / 'output_layout' / f'{name}_layout.json'
        for path in (output, cleaned, layout):
            path.parent.mkdir(exist_ok=True)
        image = Image.new('RGB', (600, 700), '#ffeedd')
        image.save(output)
        image.save(cleaned)
        item = dict(text='故事从这里开始，继续向前。', source_text='物語の始まり。',
                    box=[100, 90, 290, 340], style='dialogue', direction=0,
                    font_size=24, rendered_font_size=24, offset_x=0, offset_y=0,
                    custom_metadata='keep')
        if not legacy:
            item['mask_box'] = [100, 90, 290, 340]
        items = [item]
        if two_blocks:
            items.append(dict(item, text='第二个文本块', box=[330, 390, 560, 620],
                              mask_box=[330, 390, 560, 620], font_size=20, rendered_font_size=20))
        layout.write_text(json.dumps(items, ensure_ascii=False), encoding='utf-8')
        return output, layout

    def editor(self, output):
        editor = EditorPage()
        editor.load_page(output)
        self.addCleanup(self.destroy_editor, editor)
        return editor

    @staticmethod
    def destroy_editor(editor):
        editor.close()
        editor.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def wait_preview(self, editor):
        QTest.qWait(100)
        self.assertFalse(editor._preview_timer.isActive())
        self.assertFalse(editor._preview_dirty, editor._status.text())
        self.assertIsNotNone(editor._rendered)

    @staticmethod
    def ink_box(image):
        return ImageChops.difference(image, Image.new('RGB', image.size, '#ffeedd')).getbbox()

    def test_enter_line_breaks_preview_save_and_reload_in_both_directions(self):
        for direction in (0, 1):
            with self.subTest(direction=direction):
                output, layout = self.page(f'break-{direction}')
                editor = self.editor(output)
                editor._direction_combo.setCurrentIndex(editor._direction_combo.findData(direction))
                editor._text_input.setPlainText('甲乙丙丁')
                self.wait_preview(editor)
                before = editor._rendered.copy()
                cursor = editor._text_input.textCursor()
                cursor.setPosition(2)
                editor._text_input.setTextCursor(cursor)
                QTest.keyClick(editor._text_input, Qt.Key_Return)
                self.wait_preview(editor)
                self.assertEqual(editor.items[0]['text'], '甲乙\n丙丁')
                self.assertIsNotNone(ImageChops.difference(before, editor._rendered).getbbox())
                expected = editor._rendered.tobytes()
                self.assertTrue(editor.save_image())
                self.assertEqual(json.loads(layout.read_text(encoding='utf-8'))[0]['text'], '甲乙\n丙丁')
                restored = self.editor(output)
                restored.apply_changes()
                self.assertEqual(restored._text_input.toPlainText(), '甲乙\n丙丁')
                self.assertEqual(restored._rendered.tobytes(), expected)

    def test_vertical_punctuation_runs_preview_save_and_reload_without_splitting(self):
        output, layout = self.page('punctuation-runs')
        editor = self.editor(output)
        editor._direction_combo.setCurrentIndex(editor._direction_combo.findData(1))
        editor._text_input.setPlainText('等等…………\n真的—―︱吗')
        editor._size_spin.setValue(28)
        self.wait_preview(editor)
        cells = editor.typesetter.last_layout_debug
        for run in ('…………', '—―︱'):
            run_cells = [cell for cell in cells if cell['char'] in run]
            self.assertEqual(len(run_cells), len(run))
            self.assertEqual(len({cell['column'] for cell in run_cells}), 1)
        expected = editor._rendered.tobytes()
        self.assertTrue(editor.save_image())
        with Image.open(output) as saved:
            self.assertEqual(saved.tobytes(), expected)
        self.assertEqual(json.loads(layout.read_text(encoding='utf-8'))[0]['text'], '等等…………\n真的—―︱吗')
        restored = self.editor(output)
        restored.apply_changes()
        self.assertEqual(restored._rendered.tobytes(), expected)

    def test_word_reflow_changes_preview_but_keeps_text_through_save_and_reload(self):
        for direction in (0, 1):
            with self.subTest(direction=direction):
                output, layout = self.page(f'word-reflow-{direction}')
                editor = self.editor(output)
                editor._direction_combo.setCurrentIndex(editor._direction_combo.findData(direction))
                editor._text_input.setPlainText('去图书馆看书')
                editor.apply_changes()
                original = editor._mask_box(editor.items[0])
                # At 24 px, a 78 px line/column fits 图书馆 but not 去图书馆.
                width, height = (78, 180) if direction == 0 else (180, 78)
                editor._resize_region_from_canvas((100, 90, 100 + width, 90 + height))
                editor.apply_changes()
                narrow = editor._rendered.tobytes()
                editor._resize_region_from_canvas(original)
                editor.apply_changes()
                self.assertNotEqual(editor._rendered.tobytes(), narrow)
                editor._resize_region_from_canvas((100, 90, 100 + width, 90 + height))
                editor.apply_changes()
                self.assertEqual(editor._rendered.tobytes(), narrow)
                self.assertTrue(editor.save_image())
                self.assertEqual(json.loads(layout.read_text(encoding='utf-8'))[0]['text'], '去图书馆看书')
                restored = self.editor(output)
                restored.apply_changes()
                self.assertEqual(restored._rendered.tobytes(), narrow)

    def test_insert_break_button_replaces_selection_and_preserves_blank_lines(self):
        output, _ = self.page()
        editor = self.editor(output)
        editor._text_input.setPlainText('甲乙丙')
        cursor = editor._text_input.textCursor()
        cursor.setPosition(1)
        cursor.setPosition(2, QTextCursor.MoveMode.KeepAnchor)
        editor._text_input.setTextCursor(cursor)
        editor._line_break_btn.click()
        editor._line_break_btn.click()
        self.wait_preview(editor)
        self.assertEqual(editor.items[0]['text'], '甲\n\n丙')

    def test_hollow_effect_changes_cached_layer_and_survives_save(self):
        output, layout = self.page()
        editor = self.editor(output)
        editor._text_input.setPlainText('新年\n快乐？！——')
        self.wait_preview(editor)
        original = editor._rendered.tobytes()
        for direction in (0, 1):
            editor._direction_combo.setCurrentIndex(editor._direction_combo.findData(direction))
            editor._effect_combo.setCurrentIndex(editor._effect_combo.findData('hollow'))
            self.wait_preview(editor)
            hollow = editor._rendered.tobytes()
            self.assertNotEqual(hollow, original)
            self.assertTrue(editor.save_image())
            self.assertEqual(json.loads(layout.read_text(encoding='utf-8'))[0]['text_effect'], 'hollow')
            restored = self.editor(output)
            restored.apply_changes()
            self.assertEqual(restored._rendered.tobytes(), hollow)
            editor._effect_combo.setCurrentIndex(editor._effect_combo.findData('auto'))
            self.wait_preview(editor)
            self.assertNotEqual(editor._rendered.tobytes(), hollow)

    def test_text_color_invalidates_cache_saves_immediately_and_is_per_block(self):
        output, layout = self.page('colored-text', two_blocks=True)
        editor = self.editor(output)
        self.assertIsNone(editor._text_color.color)
        for direction, color in ((0, '#e33457'), (1, '#206ac2')):
            editor._direction_combo.setCurrentIndex(editor._direction_combo.findData(direction))
            editor._text_color.set_color(color, emit=True)
            # Saving must flush a color change that is still waiting for the preview timer.
            self.assertTrue(editor.save_image())
            expected = editor._rendered.tobytes()
            with Image.open(output) as saved:
                self.assertEqual(saved.tobytes(), expected)
            saved_layout = json.loads(layout.read_text(encoding='utf-8'))
            self.assertEqual(saved_layout[0]['text_color'], color)
            self.assertNotIn('text_color', saved_layout[1])
            restored = self.editor(output)
            restored.apply_changes()
            self.assertEqual(restored._text_color.color, color)
            self.assertEqual(restored._rendered.tobytes(), expected)
        editor.block_list.setCurrentRow(1)
        self.assertIsNone(editor._text_color.color)
        editor.block_list.setCurrentRow(0)
        self.assertEqual(editor._text_color.color, '#206ac2')
        editor._text_color.reset_button.click()
        self.wait_preview(editor)
        self.assertIsNone(editor.items[0]['text_color'])
        self.assertNotEqual(editor._rendered.tobytes(), expected)

    def test_canceling_color_dialog_keeps_draft_and_legacy_colors_unchanged(self):
        from PySide6.QtGui import QColor
        output, layout = self.page('cancel-color')
        editor = self.editor(output)
        editor.apply_changes()
        before = (output.read_bytes(), layout.read_bytes(), editor._rendered.tobytes())
        with patch('comic_translate_desktop.ui.color_picker.QColorDialog.getColor', return_value=QColor()):
            editor._text_color.choose_button.click()
        self.assertFalse(editor._dirty)
        self.assertFalse(editor._preview_timer.isActive())
        self.assertEqual((output.read_bytes(), layout.read_bytes(), editor._rendered.tobytes()), before)

    def test_vertical_alignment_preview_cache_save_reload_and_per_block_choice(self):
        output, layout = self.page(two_blocks=True)
        editor = self.editor(output)
        editor._direction_combo.setCurrentIndex(editor._direction_combo.findData(1))
        editor._text_input.setPlainText('甲乙\n丙丁戊己')
        self.wait_preview(editor)
        self.assertEqual(editor._vertical_alignment_combo.currentData(), 'center')
        centered = editor._rendered.tobytes()
        images = []
        for alignment in ('top', 'bottom', 'center'):
            editor._vertical_alignment_combo.setCurrentIndex(editor._vertical_alignment_combo.findData(alignment))
            self.wait_preview(editor)
            images.append(editor._rendered.tobytes())
        self.assertNotEqual(images[0], centered)
        self.assertNotEqual(images[1], centered)
        self.assertNotEqual(images[0], images[1])
        self.assertEqual(images[2], centered)
        editor._vertical_alignment_combo.setCurrentIndex(editor._vertical_alignment_combo.findData('top'))
        # Saving must flush a still-pending preview and persist only this block.
        self.assertTrue(editor.save_image())
        saved = json.loads(layout.read_text(encoding='utf-8'))
        self.assertEqual(saved[0]['vertical_alignment'], 'top')
        self.assertNotIn('vertical_alignment', saved[1])
        expected = editor._rendered.tobytes()
        restored = self.editor(output)
        restored.apply_changes()
        self.assertEqual(restored._vertical_alignment_combo.currentData(), 'top')
        self.assertEqual(restored._rendered.tobytes(), expected)
        restored.block_list.setCurrentRow(1)
        self.assertEqual(restored._vertical_alignment_combo.currentData(), 'center')

    def test_vertical_alignment_disabled_for_horizontal_and_kept_when_switching_back(self):
        output, _ = self.page()
        editor = self.editor(output)
        self.assertFalse(editor._vertical_alignment_combo.isEnabled())
        editor._direction_combo.setCurrentIndex(editor._direction_combo.findData(1))
        self.assertTrue(editor._vertical_alignment_combo.isEnabled())
        editor._vertical_alignment_combo.setCurrentIndex(editor._vertical_alignment_combo.findData('bottom'))
        editor._direction_combo.setCurrentIndex(editor._direction_combo.findData(0))
        self.assertFalse(editor._vertical_alignment_combo.isEnabled())
        self.assertEqual(editor._vertical_alignment_combo.currentData(), 'bottom')
        editor._direction_combo.setCurrentIndex(editor._direction_combo.findData(-1))
        self.assertTrue(editor._vertical_alignment_combo.isEnabled())
        self.assertEqual(editor._vertical_alignment_combo.currentData(), 'bottom')

    def test_font_size_updates_pixels_automatically_and_honors_single_pixel_changes(self):
        output, layout = self.page()
        before_output, before_layout = output.read_bytes(), layout.read_bytes()
        editor = self.editor(output)
        editor._size_spin.setValue(31)
        self.wait_preview(editor)
        first = editor._rendered.copy()
        self.assertEqual(editor.items[0]['rendered_font_size'], 31)
        editor._size_spin.setValue(32)
        self.wait_preview(editor)
        self.assertEqual(editor.items[0]['rendered_font_size'], 32)
        self.assertIsNotNone(ImageChops.difference(first, editor._rendered).getbbox())
        self.assertEqual(output.read_bytes(), before_output)
        self.assertEqual(layout.read_bytes(), before_layout)

    def test_manual_font_style_overrides_translation_default_and_restores_after_save(self):
        default = config.AI_ROOT / config.FONT_DEFAULTS['bold_dialogue']
        config.save_ai_config({'translation_font': font_reference(default)})
        output, layout = self.page()
        editor = self.editor(output)
        editor.apply_changes()
        before = editor._rendered.copy()
        editor._style_combo.setCurrentIndex(editor._style_combo.findData('serious'))
        self.wait_preview(editor)
        self.assertIsNotNone(ImageChops.difference(before, editor._rendered).getbbox())
        self.assertTrue(editor.save_image())
        self.assertEqual(json.loads(layout.read_text(encoding='utf-8'))[0]['font_reference'],
                         font_reference(config.AI_ROOT / config.FONT_DEFAULTS['serious']))
        restored = self.editor(output)
        restored.apply_changes()
        self.assertEqual(restored._rendered.tobytes(), editor._rendered.tobytes())
        restored._style_combo.setCurrentIndex(restored._style_combo.findData(''))
        self.wait_preview(restored)
        self.assertNotIn('font_reference', restored.items[0])
        self.assertEqual(restored._rendered.tobytes(), before.tobytes())

    def test_manual_font_keeps_supported_characters_when_some_glyphs_need_fallback(self):
        latin = Path(__file__).resolve().parents[1] / 'assets/ui/fonts/Skribble.ttf'
        config.save_ai_config({'font_handwriting': str(latin)})
        output, _ = self.page()
        editor = self.editor(output)
        editor._text_input.setPlainText('漫画 ABC')
        editor._style_combo.setCurrentIndex(editor._style_combo.findData('handwriting'))
        self.wait_preview(editor)
        from vertical_typesetter import VerticalTypesetter
        expected = editor._cleaned_image.copy()
        explicit = VerticalTypesetter({style: str(latin) for style in config.FONT_KEYS}, 16,
                                      fallback_fonts=editor.config['font_fallbacks'])
        explicit.draw_text(expected, editor._mask_box(editor.items[0]), '漫画 ABC', 'handwriting',
                           direction=0, target_font_size=24, manual_layout=True)
        self.assertEqual(editor._rendered.tobytes(), expected.tobytes())
        chosen = editor._typesetter_for_item(editor.items[0])
        self.assertEqual(chosen._font_path_for_char('handwriting', 'A'), str(latin))
        chinese = chosen._font_path_for_char('handwriting', '漫')
        self.assertNotEqual(chinese, str(latin))
        self.assertTrue(chosen._font_supports(chinese, '漫'))
        with patch.object(chosen, '_get_font_for_char', wraps=chosen._get_font_for_char) as glyph_font:
            editor._layer_cache.clear()
            editor.render()
        self.assertIn('handwriting', [call.args[0] for call in glyph_font.call_args_list])
        self.assertNotIn('narration', [call.args[0] for call in glyph_font.call_args_list])

    def test_imported_font_is_local_to_block_and_survives_default_changes_and_reload(self):
        with patch.object(config, 'PROJECT_ROOT', self.root):
            source = self.root / 'original.ttf'
            shutil.copyfile(Path(__file__).resolve().parents[1] / 'assets/ui/fonts/Skribble.ttf', source)
            imported = import_font(source)
            reference = font_reference(imported.path)
            output, layout = self.page(two_blocks=True)
            editor = self.editor(output)
            editor._text_input.setPlainText('漫画 ABC')
            index = editor._style_combo.findData(reference)
            self.assertGreaterEqual(index, 0)
            editor._style_combo.setCurrentIndex(index)
            editor.block_list.setCurrentRow(1)
            self.wait_preview(editor)
            self.assertEqual(editor.items[0]['font_reference'], reference)
            self.assertNotIn('font_reference', editor.items[1])
            first_layer = editor._layer_cache[0][1].tobytes()
            second_layer = editor._layer_cache[1][1].tobytes()
            updated = config.save_ai_config({'translation_font': font_reference(config.AI_ROOT / config.FONT_DEFAULTS['bold_dialogue'])})
            editor.set_translation_fonts(updated)
            self.assertEqual(editor._layer_cache[0][1].tobytes(), first_layer)
            self.assertNotEqual(editor._layer_cache[1][1].tobytes(), second_layer)
            self.assertTrue(editor.save_image())
            self.assertEqual(json.loads(layout.read_text(encoding='utf-8'))[0]['font_reference'], reference)
            source.unlink()
            restored = self.editor(output)
            self.assertEqual(restored._style_combo.currentData(), reference)
            restored.apply_changes()
            self.assertEqual(restored._rendered.tobytes(), editor._rendered.tobytes())

    def test_missing_saved_font_is_visible_and_can_be_replaced_without_losing_text(self):
        output, layout = self.page()
        items = json.loads(layout.read_text(encoding='utf-8'))
        items[0]['font_reference'] = 'user_fonts/missing.ttf'
        layout.write_text(json.dumps(items, ensure_ascii=False), encoding='utf-8')
        editor = self.editor(output)
        self.assertIn('不可用', editor._style_combo.currentText())
        self.assertIn('回退', editor._style_combo.toolTip())
        self.assertFalse(editor._style_combo.model().item(editor._style_combo.currentIndex()).isEnabled())
        editor._style_combo.setCurrentIndex(editor._style_combo.findData('serious'))
        self.wait_preview(editor)
        self.assertEqual(editor.items[0]['text'], items[0]['text'])
        self.assertTrue(editor.save_image())
        self.assertNotEqual(editor.items[0]['font_reference'], 'user_fonts/missing.ttf')

    def test_font_search_text_does_not_change_the_page_before_a_real_selection(self):
        output, layout = self.page()
        editor = self.editor(output)
        original = output.read_bytes(), layout.read_bytes()
        editor._style_combo.lineEdit().setText('查找字体的关键词')
        QTest.qWait(100)
        self.assertFalse(editor._dirty)
        self.assertFalse(editor._preview_timer.isActive())
        self.assertNotIn('font_reference', editor.items[0])
        self.assertEqual((output.read_bytes(), layout.read_bytes()), original)

    def test_font_library_choice_applies_only_to_current_editor_block(self):
        output, _ = self.page(two_blocks=True)
        editor = self.editor(output)
        reference = font_reference(config.AI_ROOT / config.FONT_DEFAULTS['bold_dialogue'])
        with patch('comic_translate_desktop.ui.font_library_dialog.FontLibraryDialog') as library:
            library.return_value.exec.return_value = 1
            library.return_value.reference = reference
            editor._open_font_library()
        self.wait_preview(editor)
        self.assertEqual(editor.items[0]['font_reference'], reference)
        self.assertNotIn('font_reference', editor.items[1])

    def test_bundled_font_full_name_preview_and_reference_survive_save(self):
        output, layout = self.page()
        editor = self.editor(output)
        source = config.AI_ROOT / 'font_file/TC/10-SweiSugar/SweiSugarCJKtc-Black.ttf'
        reference = font_reference(source)
        index = editor._style_combo.findData(reference)
        self.assertGreaterEqual(index, 0)
        editor._style_combo.setCurrentIndex(index)
        self.wait_preview(editor)
        self.assertIn('狮尾加糖宋体（繁体） · 特黑', editor._font_name_label.text())
        self.assertTrue(editor._font_name_label.wordWrap())
        self.assertIn('SweiSugarCJKtc-Black.ttf', editor._font_name_label.toolTip())
        self.assertEqual(editor._typesetter_for_item(editor.items[0]).font_map['dialogue'], str(source))
        self.assertTrue(editor.save_image())
        self.assertEqual(json.loads(layout.read_text(encoding='utf-8'))[0]['font_reference'], reference)
        restored = self.editor(output)
        self.assertEqual(restored._style_combo.currentData(), reference)
        self.assertEqual(restored._font_name_label.text(), editor._font_name_label.text())

    def test_xy_offsets_move_preview_by_the_exact_number_of_pixels(self):
        output, _ = self.page()
        editor = self.editor(output)
        editor._size_spin.setValue(30)
        self.wait_preview(editor)
        initial = self.ink_box(editor._rendered)
        editor._offset_x.setValue(17)
        self.wait_preview(editor)
        horizontal = self.ink_box(editor._rendered)
        self.assertEqual(horizontal, tuple(value + (17 if i % 2 == 0 else 0) for i, value in enumerate(initial)))
        editor._offset_y.setValue(13)
        self.wait_preview(editor)
        self.assertEqual(self.ink_box(editor._rendered), tuple(value + (13 if i % 2 else 0) for i, value in enumerate(horizontal)))

    def test_mask_resizing_changes_wrapping_and_survives_save_and_reload(self):
        output, layout = self.page()
        editor = self.editor(output)
        editor._size_spin.setValue(27)
        self.wait_preview(editor)
        initial = editor._rendered.copy()
        editor._mask_width.setValue(100)
        editor._mask_height.setValue(300)
        self.wait_preview(editor)
        self.assertEqual(editor.preview._label.region, (145, 65, 245, 365))
        self.assertEqual(editor.typesetter.last_layout_box, [145.0, 65.0, 245.0, 365.0])
        self.assertIsNotNone(ImageChops.difference(initial, editor._rendered).getbbox())
        self.assertTrue(editor.save_image())
        saved = json.loads(layout.read_text(encoding='utf-8'))[0]
        self.assertEqual((saved['mask_width'], saved['mask_height']), (100, 300))
        self.assertEqual(saved['box'], [100, 90, 290, 340])
        self.assertEqual(saved['custom_metadata'], 'keep')
        restored = self.editor(output)
        self.assertEqual((restored._mask_width.value(), restored._mask_height.value()), (100, 300))
        self.assertEqual(restored._size_spin.value(), 27)
        restored.apply_changes()
        self.assertEqual(restored._rendered.tobytes(), editor._rendered.tobytes())

    def test_immediate_save_flushes_pending_inputs_and_exports_current_pixels_without_guide(self):
        output, layout = self.page()
        editor = self.editor(output)
        editor._size_spin.setKeyboardTracking(False)
        editor._size_spin.lineEdit().setText('43')
        editor._offset_x.setValue(29)
        editor._offset_y.setValue(-17)
        editor._mask_width.setValue(240)
        self.assertTrue(editor._preview_timer.isActive())
        self.assertTrue(editor.save_image())
        self.assertFalse(editor._preview_timer.isActive())
        with Image.open(output) as saved:
            self.assertEqual(saved.tobytes(), editor._rendered.tobytes())
        item = json.loads(layout.read_text(encoding='utf-8'))[0]
        self.assertEqual((item['font_size'], item['rendered_font_size'], item['offset_x'], item['offset_y']), (43, 43, 29, -17))
        rendered = editor._rendered.tobytes()
        editor._show_mask.setChecked(False)
        self.assertIsNone(editor.preview._label.region)
        self.assertFalse(editor._dirty)
        self.assertEqual(editor._rendered.tobytes(), rendered)
        self.assertEqual(editor.preview._original.toImage().pixelColor(0, 0).name(), '#ffeedd')

    def test_pending_preview_keeps_edits_attached_to_their_text_block(self):
        output, _ = self.page(two_blocks=True)
        editor = self.editor(output)
        editor._size_spin.setValue(35)
        editor._offset_x.setValue(-12)
        editor.block_list.setCurrentRow(1)
        self.wait_preview(editor)
        self.assertEqual(editor.items[0]['font_size'], 35)
        self.assertEqual(editor.items[0]['offset_x'], -12)
        self.assertEqual(editor.items[1]['font_size'], 20)
        self.assertEqual(editor.items[1]['offset_x'], 0)
        editor.block_list.setCurrentRow(0)
        self.assertEqual(editor._size_spin.value(), 35)

    def test_hot_preview_reuses_other_blocks_and_matches_a_full_render(self):
        output, _ = self.page(two_blocks=True)
        editor = self.editor(output)
        editor._size_spin.setValue(30)
        self.wait_preview(editor)
        with patch.object(editor.typesetter, 'draw_text', wraps=editor.typesetter.draw_text) as draw:
            editor._size_spin.setValue(31)
            self.wait_preview(editor)
        self.assertEqual(draw.call_count, 1)
        cached = editor._rendered.tobytes()
        editor._layer_cache.clear()
        editor.render()
        self.assertEqual(editor._rendered.tobytes(), cached)
        editor._text_input.setPlainText('')
        self.wait_preview(editor)
        erased = editor._rendered.tobytes()
        self.assertNotEqual(erased, cached)
        editor._layer_cache.clear()
        editor.render()
        self.assertEqual(editor._rendered.tobytes(), erased)

    def test_discarding_a_page_cancels_its_pending_preview(self):
        first, _ = self.page('first')
        second, _ = self.page('second')
        original = second.read_bytes()
        editor = self.editor(first)
        editor._offset_x.setValue(50)
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.Discard):
            self.assertTrue(editor.load_page(second))
        QTest.qWait(100)
        self.assertIsNone(editor._rendered)
        self.assertFalse(editor._dirty)
        self.assertEqual(editor._offset_x.value(), 0)
        self.assertEqual(second.read_bytes(), original)

    def test_failed_hot_preview_cannot_save_stale_pixels_and_can_be_retried(self):
        output, layout = self.page()
        editor = self.editor(output)
        editor._size_spin.setValue(28)
        self.wait_preview(editor)
        originals = output.read_bytes(), layout.read_bytes()
        with patch.object(editor.typesetter, 'draw_text', side_effect=RuntimeError('排版失败')):
            editor._size_spin.setValue(38)
            QTest.qWait(100)
            self.assertIn('预览失败', editor._status.text())
            self.assertTrue(editor._preview_dirty)
            self.assertFalse(editor.save_image())
        self.assertEqual((output.read_bytes(), layout.read_bytes()), originals)
        self.assertTrue(editor._dirty)
        self.assertTrue(editor.save_image())
        self.assertEqual(editor.items[0]['rendered_font_size'], 38)

    def test_legacy_layout_recovers_region_without_changing_files_on_open(self):
        output, layout = self.page(legacy=True)
        originals = output.read_bytes(), layout.read_bytes()
        editor = self.editor(output)
        self.assertTrue(editor.items[0]['mask_box'])
        self.assertTrue(editor.save_image())
        self.assertEqual((output.read_bytes(), layout.read_bytes()), originals)
        editor._mask_width.setValue(editor._mask_width.value() + 20)
        self.wait_preview(editor)
        self.assertTrue(editor.save_image())
        self.assertIn('mask_box', json.loads(layout.read_text(encoding='utf-8'))[0])

    def test_translation_default_alignment_is_drawn_and_restored_in_editor(self):
        import numpy as np
        from comic_translator_pipeline import ComicTranslatorPipeline
        for alignment in ('top', 'bottom'):
            output, layout = self.page(f'default-{alignment}')
            image = Image.new('RGB', (600, 700), '#ffeedd')
            pipeline = ComicTranslatorPipeline.__new__(ComicTranslatorPipeline)
            pipeline.source_language = 'ja'
            pipeline.multimodal = pipeline.watermark_enabled = False
            pipeline.progress_callback = pipeline.cancel_callback = None
            pipeline.vertical_alignment = alignment
            pipeline.current_mask_image = Image.new('L', image.size, 0)
            probe = self.editor(output)
            pipeline.typesetter = probe.typesetter
            pipeline.inpaint_bubbles = lambda *_: image.copy()
            prepared = dict(img_cv=np.asarray(image)[:, :, ::-1],
                bubbles_data=[(100, 90, 290, 340, 1, 'dialogue', 24, 0)],
                bubble_metadata=[dict(raw='Beginning', box=[100, 90, 290, 340],style='dialogue',
                    direction=1,target_font_size=24,non_bubble=False,source_language='ja')],ocr_texts=['Beginning'])
            pipeline.finish_comic_page(output, prepared, ['甲乙\n丙丁戊己'])
            item = json.loads(layout.read_text(encoding='utf-8'))[0]
            self.assertEqual(item['vertical_alignment'], alignment)
            cells = pipeline.typesetter.last_layout_debug
            columns = [[v for v in cells if v['column'] == col] for col in (0, 1)]
            ends = [column[0 if alignment == 'top' else -1]['center_y'] for column in columns]
            self.assertEqual(ends[0], ends[1])
            restored = self.editor(output)
            restored.apply_changes()
            self.assertEqual(restored._vertical_alignment_combo.currentData(), alignment)
            self.assertEqual(restored._rendered.tobytes(), Image.open(output).tobytes())

    def test_source_outline_survives_automatic_lettering_and_editor_round_trip(self):
        import cv2
        import numpy as np
        output, layout = self.page('outlined')
        typesetter = self.editor(output).typesetter
        from comic_translator_pipeline import ComicTranslatorPipeline
        seed = np.zeros((160, 240), np.uint8)
        cv2.putText(seed, 'Hi', (68, 99), cv2.FONT_HERSHEY_SIMPLEX, 1.4, 255, 4)
        outline = cv2.dilate(seed, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (15, 15)))
        image = np.full((*seed.shape, 3), 175, np.uint8)
        image[outline > 0] = 255
        image[seed > 0] = 20
        pipeline = ComicTranslatorPipeline.__new__(ComicTranslatorPipeline)
        pipeline.multimodal = pipeline.watermark_enabled = False
        pipeline.cancel_callback = pipeline.progress_callback = None
        pipeline.typesetter = typesetter
        box = [52, 40, 162, 116]
        prepared = dict(img_cv=image, mask=seed, ocr_texts=['Hi'],
            bubbles_data=[(*box, 0, 'dialogue', 40, 0)],
            bubble_metadata=[dict(raw='Hi', box=box, style='dialogue', direction=0,
                                  target_font_size=40, non_bubble=False)])
        pipeline.finish_comic_page(output, prepared, ['你好'])
        item = json.loads(layout.read_text(encoding='utf-8'))[0]
        self.assertEqual(item['text_effect'], 'outlined')
        self.assertAlmostEqual(item['source_outline_ratio'], 7 / 40, delta=.04)
        editor = self.editor(output)
        self.assertTrue(editor.apply_changes())
        with Image.open(output) as saved:
            self.assertEqual(editor._rendered.tobytes(), saved.tobytes())
            self.assertTrue(np.any(np.all(np.asarray(saved) == 255, axis=2)))
        editor._effect_combo.setCurrentIndex(editor._effect_combo.findData('auto'))
        self.assertTrue(editor.save_image())
        self.assertFalse(np.any(np.all(np.asarray(editor._rendered) == 255, axis=2)))
        self.assertEqual(self.editor(output)._effect_combo.currentData(), 'auto')

    def test_translation_color_is_snapshotted_and_restored_in_editor(self):
        import numpy as np
        from comic_translator_pipeline import ComicTranslatorPipeline
        output, layout = self.page('pipeline-color')
        image = Image.new('RGB', (600, 700), '#ffeedd')
        pipeline = ComicTranslatorPipeline.__new__(ComicTranslatorPipeline)
        pipeline.source_language = 'ja'
        pipeline.multimodal = pipeline.watermark_enabled = False
        pipeline.progress_callback = pipeline.cancel_callback = None
        pipeline.text_color = '#2B7ABC'
        pipeline.current_mask_image = Image.new('L', image.size, 0)
        pipeline.typesetter = self.editor(output).typesetter
        pipeline.inpaint_bubbles = lambda *_: image.copy()
        prepared = dict(img_cv=np.asarray(image)[:, :, ::-1],
            bubbles_data=[(100, 90, 290, 340, 1, 'dialogue', 28, 0)],
            bubble_metadata=[dict(raw='Beginning', box=[100, 90, 290, 340], style='dialogue',
                direction=1, target_font_size=28, non_bubble=False, source_language='ja')], ocr_texts=['Beginning'])
        pipeline.finish_comic_page(output, prepared, ['彩色漫畫'])
        self.assertEqual(json.loads(layout.read_text(encoding='utf-8'))[0]['text_color'], '#2b7abc')
        config.save_ai_config({'text_color': '#ee0000'})
        restored = self.editor(output)
        restored.apply_changes()
        self.assertEqual(restored._text_color.color, '#2b7abc')
        with Image.open(output) as saved:
            self.assertEqual(restored._rendered.tobytes(), saved.tobytes())

    def test_new_pipeline_region_reproduces_original_typesetting_in_editor(self):
        import numpy as np
        from comic_translator_pipeline import ComicTranslatorPipeline
        output, layout = self.page()
        image = Image.new('RGB', (600, 700), '#ffeedd')
        pipeline = ComicTranslatorPipeline.__new__(ComicTranslatorPipeline)
        pipeline.source_language = 'en'
        pipeline.multimodal = pipeline.watermark_enabled = False
        pipeline.progress_callback = pipeline.cancel_callback = None
        probe = EditorPage()
        self.addCleanup(self.destroy_editor, probe)
        pipeline.typesetter = probe.typesetter
        pipeline.inpaint_bubbles = lambda *_: image.copy()
        mask = Image.new('L', image.size, 0)
        from PIL import ImageDraw
        ImageDraw.Draw(mask).rectangle([150, 110, 250, 210], fill=255)
        pipeline.current_mask_image = mask
        prepared = dict(img_cv=np.asarray(image)[:, :, ::-1],
                        bubbles_data=[(100, 90, 290, 340, 0, 'dialogue', 24, 0)],
                        bubble_metadata=[dict(raw='Beginning', box=[100, 90, 290, 340],
                                              style='dialogue', direction=0, target_font_size=24,
                                              non_bubble=False, source_language='en')],
                        ocr_texts=['Beginning'])
        pipeline.finish_comic_page(output, prepared, ['故事从这里开始。'])
        item = json.loads(layout.read_text(encoding='utf-8'))[0]
        self.assertEqual(item['mask_box'], pipeline.typesetter.last_layout_box)
        self.assertEqual(item['rendered_font_size'], pipeline.typesetter.last_font_size)
        editor = self.editor(output)
        self.assertTrue(editor.apply_changes())
        with Image.open(output) as original:
            self.assertEqual(editor._rendered.tobytes(), original.tobytes())

    def test_manual_render_preserves_odd_sized_region_center_and_auto_size_option(self):
        output, _ = self.page()
        editor = self.editor(output)
        for direction in (0, 1):
            with self.subTest(direction=direction):
                editor._direction_combo.setCurrentIndex(editor._direction_combo.findData(direction))
                editor._mask_width.setValue(191)
                editor._mask_height.setValue(251)
                editor._size_spin.setValue(7)
                self.wait_preview(editor)
                self.assertEqual(editor.items[0]['rendered_font_size'], 7)
                box = editor.typesetter.last_layout_box
                self.assertEqual(((box[0] + box[2]) / 2, (box[1] + box[3]) / 2), (195, 215))
        editor._size_spin.setValue(0)
        self.wait_preview(editor)
        self.assertGreater(editor.items[0]['rendered_font_size'], 0)
        self.assertEqual(editor.items[0]['font_size'], 0)

    def canvas_editor(self, output, zoom=1):
        editor = self.editor(output)
        editor.resize(1400, 900)
        editor.show()
        editor.preview.set_zoom(zoom)
        self.app.processEvents()
        return editor

    def drag_mask(self, editor, handle, dx, dy, *, release=True):
        canvas = editor.preview._label
        start = canvas.region_rect().center() if handle == 'move' else canvas._region_handles()[handle]
        page = canvas.page_rect()
        end = start + QPointF(dx * page.width() / canvas.image_size.width(),
                              dy * page.height() / canvas.image_size.height())
        QTest.mouseMove(canvas, start.toPoint())
        QTest.mousePress(canvas, Qt.LeftButton, pos=start.toPoint())
        self.assertIsNotNone(canvas._region_drag)
        QTest.mouseMove(canvas, end.toPoint(), delay=10)
        if release:
            QTest.mouseRelease(canvas, Qt.LeftButton, pos=end.toPoint())
        return canvas, end.toPoint()

    def test_all_eight_handles_resize_freely_and_keep_the_opposite_edge_fixed(self):
        output, _ = self.page()
        editor = self.canvas_editor(output)
        cases = {
            'nw': (-20, -15, (80, 75, 290, 340)),
            'ne': (20, -15, (100, 75, 310, 340)),
            'sw': (-20, 15, (80, 90, 290, 355)),
            'se': (20, 15, (100, 90, 310, 355)),
            'n': (0, -15, (100, 75, 290, 340)),
            's': (0, 15, (100, 90, 290, 355)),
            'w': (-20, 0, (80, 90, 290, 340)),
            'e': (20, 0, (100, 90, 310, 340)),
        }
        for handle, (dx, dy, expected) in cases.items():
            with self.subTest(handle=handle):
                editor._resize_region_from_canvas((100, 90, 290, 340))
                canvas, _ = self.drag_mask(editor, handle, dx, dy)
                self.assertEqual(canvas.region, expected)
                self.assertEqual(editor._mask_width.value(), expected[2] - expected[0])
                self.assertEqual(editor._mask_height.value(), expected[3] - expected[1])
                self.assertFalse(editor._preview_dirty)

    def test_drag_updates_hot_preview_before_release_and_saves_exact_geometry(self):
        output, layout = self.page()
        original = output.read_bytes()
        editor = self.canvas_editor(output)
        canvas, end = self.drag_mask(editor, 'se', 61, 33, release=False)
        self.wait_preview(editor)
        self.assertEqual(canvas.region, (100, 90, 351, 373))
        self.assertIsNotNone(canvas._region_drag)
        self.assertEqual(output.read_bytes(), original)
        QTest.mouseRelease(canvas, Qt.LeftButton, pos=end)
        self.assertTrue(editor.save_image())
        with Image.open(output) as saved:
            self.assertEqual(saved.tobytes(), editor._rendered.tobytes())
        data = json.loads(layout.read_text(encoding='utf-8'))[0]
        self.assertEqual((data['mask_width'], data['mask_height']), (251, 283))
        self.assertEqual(data['box'], [100, 90, 290, 340])
        restored = self.editor(output)
        self.assertEqual(restored.preview._label.region, (100, 90, 351, 373))

    def test_drag_coordinate_mapping_works_at_half_normal_and_double_zoom(self):
        for zoom in (.5, 1, 2):
            with self.subTest(zoom=zoom):
                output, _ = self.page(f'zoom-{zoom}')
                editor = self.canvas_editor(output, zoom)
                canvas, _ = self.drag_mask(editor, 'se', 40, 30)
                self.assertEqual(canvas.region, (100, 90, 330, 370))

    def test_focus_canvas_drag_and_scrolling_keep_image_coordinates(self):
        output, _ = self.page()
        editor = self.canvas_editor(output, 2)
        editor._focus_btn.setChecked(True)
        self.app.processEvents()
        editor.preview._scroll.horizontalScrollBar().setValue(80)
        editor.preview._scroll.verticalScrollBar().setValue(120)
        self.app.processEvents()
        canvas, _ = self.drag_mask(editor, 'se', 35, 25)
        self.assertEqual(canvas.region, (100, 90, 325, 365))
        self.assertEqual(editor._mask_width.value(), 225)
        self.assertFalse(editor._properties_panel.isVisible())

    def test_region_body_drag_moves_without_resizing_and_escape_restores_shape(self):
        output, _ = self.page()
        editor = self.canvas_editor(output)
        canvas, _ = self.drag_mask(editor, 'move', 37, -21)
        self.assertEqual(canvas.region, (137, 69, 327, 319))
        self.assertEqual((editor._offset_x.value(), editor._offset_y.value()), (37, -21))
        self.assertEqual((editor._mask_width.value(), editor._mask_height.value()), (190, 250))
        self.drag_mask(editor, 'nw', -10, -10, release=False)
        QTest.keyClick(canvas, Qt.Key_Escape)
        self.assertEqual(canvas.region, (137, 69, 327, 319))
        self.assertIsNone(canvas._region_drag)

    def test_drag_handles_enforce_minimum_size_and_page_bounds(self):
        from PySide6.QtCore import QEvent
        from PySide6.QtGui import QMouseEvent
        output, _ = self.page()
        editor = self.canvas_editor(output)
        canvas = editor.preview._label
        for handle, delta, expected in (
            ('w', QPointF(1000, 0), (289, 90, 290, 340)),
            ('se', QPointF(1000, 1000), (100, 90, 600, 700)),
        ):
            editor._resize_region_from_canvas((100, 90, 290, 340))
            start = canvas._region_handles()[handle]
            QTest.mousePress(canvas, Qt.LeftButton, pos=start.toPoint())
            event = QMouseEvent(QEvent.MouseMove, start + delta, start + delta,
                                Qt.NoButton, Qt.LeftButton, Qt.NoModifier)
            self.app.sendEvent(canvas, event)
            self.assertEqual(canvas.region, expected)
            canvas.cancel_region_drag()

    def test_hiding_mask_or_switching_blocks_cancels_drag_without_editing_new_block(self):
        output, _ = self.page(two_blocks=True)
        editor = self.canvas_editor(output)
        canvas, end = self.drag_mask(editor, 'se', 20, 10, release=False)
        editor.block_list.setCurrentRow(1)
        self.assertIsNone(canvas._region_drag)
        QTest.mouseRelease(canvas, Qt.LeftButton, pos=end)
        self.assertEqual(editor.items[0]['mask_width'], 210)
        self.assertEqual(editor.items[1]['offset_x'], 0)
        self.assertNotIn('mask_width', editor.items[1])
        self.drag_mask(editor, 'nw', 10, 10, release=False)
        editor._show_mask.setChecked(False)
        self.assertIsNone(canvas._region_drag)
        self.assertIsNone(canvas.region)

    def test_read_only_preview_has_no_drag_handles_or_region_edits(self):
        output, _ = self.page()
        editor = self.canvas_editor(output)
        canvas = editor.preview._label
        editor.preview.set_region((100, 90, 290, 340))
        start = canvas.region_rect().bottomRight().toPoint()
        edits = []
        canvas.region_edited.connect(edits.append)
        QTest.mousePress(canvas, Qt.LeftButton, pos=start)
        QTest.mouseMove(canvas, start + QPointF(30, 20).toPoint())
        QTest.mouseRelease(canvas, Qt.LeftButton, pos=start)
        self.assertEqual(edits, [])
        self.assertEqual(canvas.region, (100, 90, 290, 340))

    def test_losing_mouse_capture_or_changing_zoom_ends_the_drag(self):
        from PySide6.QtCore import QEvent
        output, _ = self.page()
        editor = self.canvas_editor(output)
        canvas, _ = self.drag_mask(editor, 'se', 10, 10, release=False)
        self.app.sendEvent(canvas, QEvent(QEvent.UngrabMouse))
        self.assertIsNone(canvas._region_drag)
        canvas.cancel_region_drag()
        self.drag_mask(editor, 'se', 10, 10, release=False)
        editor.preview.set_zoom(.5)
        self.assertIsNone(canvas._region_drag)
        self.drag_mask(editor, 'se', 10, 10, release=False)
        canvas.hide()
        self.assertIsNone(canvas._region_drag)

    def test_drag_resize_avoids_fade_layout_thrash_ghost_box_and_pixmap_detach(self):
        from PySide6.QtCore import QObject
        from comic_translate_core.restoration import save_original

        class LayoutSpy(QObject):
            def __init__(self):
                super().__init__()
                self.layout_requests = 0

            def eventFilter(self, watched, event):
                if event.type() == QEvent.LayoutRequest:
                    self.layout_requests += 1
                return False

        for case in ('normal', 'restored_neighbor', 'empty_bubble'):
            with self.subTest(case=case):
                output, _ = self.page(f'flicker-{case}', two_blocks=(case == 'restored_neighbor'))
                if case == 'restored_neighbor':
                    save_original(output, Image.new('RGB', (600, 700), '#cccccc'))
                elif case == 'empty_bubble':
                    layout_path = self.root / 'output_layout' / f'flicker-{case}_layout.json'
                    items = json.loads(layout_path.read_text(encoding='utf-8'))
                    items[0]['text'] = ''
                    layout_path.write_text(json.dumps(items, ensure_ascii=False), encoding='utf-8')
                editor = self.canvas_editor(output)
                if case == 'restored_neighbor':
                    editor.items[1]['restore_original'] = True
                QTest.qWait(220)
                self.assertIsNone(editor.preview._scroll.graphicsEffect())

                canvas = editor.preview._label
                viewport = editor.preview._scroll.viewport()
                spy = LayoutSpy()
                viewport.installEventFilter(spy)
                self.addCleanup(viewport.removeEventFilter, spy)

                se = canvas._region_handles()['se']
                QTest.mousePress(canvas, Qt.LeftButton, pos=se.toPoint())
                self.assertIsNotNone(canvas._region_drag)
                initial_key = None
                for step in range(1, 5):
                    pt = se + QPointF(step * 10, step * 12)
                    QTest.mouseMove(canvas, pt.toPoint())
                    # Immediately after move: no stale ghost box in regions.
                    self.assertEqual(canvas.regions[0][1], canvas.region)
                    self.assertIsNone(editor.preview._scroll.graphicsEffect())
                    if step == 2:
                        # Reset after the first render (which may create _rendered).
                        spy.layout_requests = 0
                        initial_key = editor.preview._original.cacheKey()
                    self.wait_preview(editor)
                    self.assertIsNone(editor.preview._scroll.graphicsEffect())
                    self.assertEqual(canvas.regions[0][1], canvas.region)
                if case in ('normal', 'empty_bubble'):
                    self.assertEqual(spy.layout_requests, 0)
                    # QPixmap serial (upper 32 bits) stays constant when painted in-place without detaching.
                    self.assertEqual(editor.preview._original.cacheKey() >> 32, initial_key >> 32)
                    self.assertIs(canvas._view_pixmap, editor.preview._original)
                QTest.mouseRelease(canvas, Qt.LeftButton, pos=(se + QPointF(40, 48)).toPoint())

    def test_continuous_strip_drag_updates_in_place_without_reloading_strip(self):
        output, _ = self.page('strip-drag')
        editor = self.canvas_editor(output)
        editor._strip_toggle.setChecked(True)
        QTest.qWait(220)
        editor.apply_changes()
        QTest.qWait(40)
        canvas = editor.preview._label
        se = canvas._region_handles()['se']
        QTest.mousePress(canvas, Qt.LeftButton, pos=se.toPoint())
        with patch.object(editor.preview, '_load_visible', wraps=editor.preview._load_visible) as load_vis, \
             patch.object(editor.preview._thumbnail_loader, 'request', wraps=editor.preview._thumbnail_loader.request) as thumb_req:
            for step in range(1, 4):
                pt = se + QPointF(step * 10, step * 10)
                QTest.mouseMove(canvas, pt.toPoint())
                self.wait_preview(editor)
            self.assertEqual(load_vis.call_count, 0)
            self.assertEqual(thumb_req.call_count, 0)
        QTest.mouseRelease(canvas, Qt.LeftButton, pos=(se + QPointF(30, 30)).toPoint())
        self.assertIsNotNone(self.ink_box(editor._rendered))

    def test_spinbox_resize_skips_select_pulse_while_block_switch_pulses(self):
        from comic_translate_desktop.ui.motion import reduced_motion, set_reduced_motion
        previous_motion = reduced_motion()
        set_reduced_motion(False)
        self.addCleanup(set_reduced_motion, previous_motion)

        output, _ = self.page('spinbox-pulse', two_blocks=True)
        editor = self.canvas_editor(output)
        QTest.qWait(300)
        canvas = editor.preview._label
        canvas._select_pulse_until = 0

        editor._mask_width.setValue(editor._mask_width.value() + 20)
        editor._mask_height.setValue(editor._mask_height.value() + 15)
        editor._offset_x.setValue(editor._offset_x.value() + 5)
        editor._offset_y.setValue(editor._offset_y.value() - 5)
        self.wait_preview(editor)
        self.assertEqual(canvas.region, tuple(editor._mask_box(editor.items[0])))
        self.assertEqual(canvas._select_pulse_until, 0)

        editor.block_list.setCurrentRow(1)
        self.app.processEvents()
        self.assertGreater(canvas._select_pulse_until, 0)


if __name__ == '__main__':
    unittest.main()
