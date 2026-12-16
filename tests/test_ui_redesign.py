from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PIL import Image
from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QFontInfo, QTextCursor
from PySide6.QtWidgets import QApplication

from comic_translate_desktop import config
from comic_translate_desktop.ui.inspector_widgets import ElidedPathLineEdit
from comic_translate_desktop.ui.log_panel import LogPanel
from comic_translate_desktop.ui.main_window import MainWindow, _sanitize_warmup_message
from comic_translate_desktop.ui.theme import PALETTES, apply_theme, log_font
from comic_translate_desktop.worker import BatchWorker
from tests.qt_utils import destroy_widget


class UiRedesignTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.settings_dir = tempfile.TemporaryDirectory()
        QSettings.setDefaultFormat(QSettings.IniFormat)
        QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, cls.settings_dir.name)

    @classmethod
    def tearDownClass(cls):
        cls.settings_dir.cleanup()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        QSettings().clear()
        for key, value in (('PROJECT_ROOT', self.root), ('CONFIG_PATH', self.root / 'config.yaml')):
            setting = patch.object(config, key, value)
            setting.start()
            self.addCleanup(setting.stop)
        apply_theme(self.app, 'light')

    def _window(self) -> MainWindow:
        with patch.object(MainWindow, '_start_warmup'):
            window = MainWindow()
        self.addCleanup(self._destroy, window)
        return window

    @staticmethod
    def _destroy(window: MainWindow) -> None:
        window.editor_page._dirty = False
        destroy_widget(window)

    def _make_image(self, name: str) -> Path:
        path = self.root / f'{name}.png'
        Image.new('RGB', (100, 140), 'white').save(path)
        return path

    def test_log_font_never_uses_handwriting_or_brand_face_and_colors_levels(self):
        family = QFontInfo(log_font(13)).family()
        self.assertNotIn('Aa', family)
        self.assertNotIn('Skribble', family)

        panel = LogPanel(self.root / 'app.log')
        self.addCleanup(destroy_widget, panel)
        panel.append('源语言: 日语')
        panel.append('[WARNING] GPU 回退到 CPU')
        panel.append('[失败] page_01.png: timeout')
        panel.flush_all()

        for mode in ('light', 'dark'):
            apply_theme(self.app, mode)
            self.app.processEvents()
            block = panel.view.document().firstBlock()
            found = {}
            while block.isValid():
                cursor = QTextCursor(block)
                cursor.movePosition(QTextCursor.StartOfBlock)
                cursor.movePosition(QTextCursor.NextWord)
                cursor.movePosition(QTextCursor.NextWord)
                text = block.text()
                parts = text.split('\t', 2)
                if len(parts) == 3:
                    # Inspect character format at the start of the level token.
                    pos = block.position() + len(parts[0]) + 1
                    c = QTextCursor(panel.view.document())
                    c.setPosition(pos + 1)
                    found[parts[1]] = c.charFormat().foreground().color().name().lower()
                block = block.next()
            self.assertEqual(found.get('INFO'), PALETTES[mode]['logInfo'].lower())
            self.assertEqual(found.get('WARN'), PALETTES[mode]['logWarn'].lower())
            self.assertEqual(found.get('ERROR'), PALETTES[mode]['logError'].lower())
        apply_theme(self.app, 'light')

    def test_main_button_state_machine_and_trial_translate(self):
        window = self._window()
        window.resize(1440, 900)
        window.show()
        self.app.processEvents()

        # Empty state
        self.assertFalse(window._start_btn.isEnabled())
        self.assertEqual(window._start_btn.text(), '开始翻译')
        self.assertIn('请先添加漫画', window._start_btn.toolTip())
        self.assertFalse(window._trial_btn.isEnabled())
        self.assertFalse(window._edit_result_btn.isVisible())
        self.assertFalse(window._edit_all_btn.isVisible())
        self.assertFalse(window._log_panel.isVisible())

        # Warming state
        window.warmup_worker = SimpleNamespace(isRunning=lambda: True)
        window._update_actions()
        self.assertFalse(window._start_btn.isEnabled())
        self.assertEqual(window._start_btn.text(), '模型准备中…')
        window.warmup_worker = None

        # Ready state with 2 pages
        p1 = self._make_image('p1')
        p2 = self._make_image('p2')
        window._add_paths([p1, p2])
        self.assertTrue(window._start_btn.isEnabled())
        self.assertEqual(window._start_btn.text(), '开始翻译（2 页）')
        self.assertTrue(window._trial_btn.isEnabled())

        # Running + pause/resume state
        worker = BatchWorker([p1, p2], self.root / 'out', window.config, parent=window)
        window.worker = worker
        window._worker_file_keys = [str(p1.resolve()), str(p2.resolve())]
        with patch.object(worker, 'isRunning', return_value=True):
            window._update_actions()
            self.assertEqual(window._start_btn.text(), '暂停')
            self.assertTrue(window._stop_btn.isVisible())
            window._on_start_btn_clicked()
            self.assertTrue(worker.is_paused())
            self.assertEqual(window._start_btn.text(), '继续')
            window._on_start_btn_clicked()
            self.assertFalse(worker.is_paused())
            self.assertEqual(window._start_btn.text(), '暂停')
        window.worker = None

        # Trial translate launches worker only for selected item (p2)
        window.file_list.setCurrentRow(1)
        out2 = self.root / 'out' / 'p2_translated.png'
        out2.parent.mkdir(exist_ok=True)
        Image.new('RGB', (100, 140), 'white').save(out2)
        with patch.object(BatchWorker, 'start') as mock_start, \
                patch.object(window, '_save_translation_preferences', return_value=True), \
                patch('comic_translate_desktop.ui.main_window.missing_models', return_value=[]):
            window.config.update({'api_key': 'sk-test', 'api_base_url': 'https://example.invalid/v1', 'translation_model': 'gpt'})
            window._trial_btn.click()
            mock_start.assert_called_once()
            self.assertTrue(window._trial_mode)
            self.assertEqual(window.worker._files, [p2])
            window._on_image_done(str(p2), str(out2))
            with patch.object(window.worker, 'wait'), patch.object(window.worker, 'deleteLater'):
                window._on_finished(1, 0)
        self.assertEqual(window._start_btn.text(), '已完成 ✓')
        self.assertIs(window.preview_tabs.currentWidget(), window.result_view)
        self.assertTrue(window._edit_result_btn.isVisible())
        self.assertTrue(window._edit_all_btn.isVisible())
        # Non-trial item p1 stays pending, never marked cancelled.
        self.assertEqual(window.file_list.item(0).data(Qt.UserRole + 3), 'pending')

    def test_elided_path_line_edit_and_warmup_sanitization(self):
        full_path = r'E:\ComiTrans\very\deep\manga\project\output_page_output'
        edit = ElidedPathLineEdit(full_path)
        edit.resize(160, 28)
        self.addCleanup(destroy_widget, edit)
        self.assertEqual(edit.text(), full_path)
        self.assertEqual(edit.toolTip(), full_path)
        elided = edit.elided_text(140)
        self.assertTrue('...' in elided or '…' in elided, elided)
        self.assertLess(len(elided), len(full_path))

        raw = r'正在加载漫画专用 LaMa 模型: E:\ComiTrans\_internal\models\lama-manga.onnx'
        sanitized = _sanitize_warmup_message(raw)
        self.assertNotIn('_internal', sanitized)
        self.assertNotIn('E:\\', sanitized)
        self.assertIn('背景修复', sanitized)

        window = self._window()
        window.warmup_worker = SimpleNamespace(isRunning=lambda: True)
        window._on_warmup_log(raw)
        self.assertNotIn('_internal', window._bottom_status_btn.text())
        self.assertNotIn('_internal', window.status_label.text())
        window.warmup_worker = None

    def test_device_summary_and_no_numbered_headings(self):
        window = self._window()
        # Simulate GPU enabled, detector on CUDA, inpainter fell back to CPU
        fake_pipeline = SimpleNamespace(
            detector=SimpleNamespace(session=SimpleNamespace(get_providers=lambda: ['CUDAExecutionProvider'])),
            ocr_engine=SimpleNamespace(recognizer=SimpleNamespace(enc=SimpleNamespace(get_providers=lambda: ['CUDAExecutionProvider']))),
            ocr_backend_active='manga-ocr',
            inpainter=SimpleNamespace(onnx_session=SimpleNamespace(get_providers=lambda: ['CPUExecutionProvider'])),
        )
        window.config['use_gpu'] = True
        window._on_pipeline_ready(fake_pipeline)
        self.assertIn('检测: CUDA', window._device_status_label.text())
        self.assertIn('修复: CPU', window._device_status_label.text())
        self.assertFalse(window._device_warning_label.isHidden())
        self.assertIn('回退到 CPU', window._device_warning_label.text())

        # No 01 / 02 / 03 / 04 numbering on navigation or tabs
        self.assertEqual(window._nav_auto.text(), '自动处理')
        self.assertEqual(window._nav_editor.text(), '嵌字精修')
        for idx in range(window.api_config_page._sections.count()):
            tab = window.api_config_page._sections.tabText(idx)
            self.assertFalse(tab.startswith(('01', '02', '03', '04')), tab)
        for idx in range(window.error_log_page._sections.count()):
            tab = window.error_log_page._sections.tabText(idx)
            self.assertFalse(tab.startswith(('01', '02', '03', '04')), tab)


if __name__ == '__main__':
    unittest.main()
