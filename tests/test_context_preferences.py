import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QRect, QSettings, Qt
from PySide6.QtWidgets import QApplication, QHBoxLayout
from PySide6.QtTest import QTest

from comic_translate_desktop import config
from comic_translate_desktop.ui import main_window
from comic_translate_desktop.ui.main_window import MainWindow
from comic_translate_desktop.ui.motion import set_reduced_motion
from tests.qt_utils import destroy_widget


class ContextPreferencesTests(unittest.TestCase):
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
        self.addCleanup(set_reduced_motion, False)
        set_reduced_motion(False)
        QSettings().remove('ui/preferencesVisible')

    def test_retention_persists_locks_resume_and_never_clears_cache_on_toggle(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            cache = root / '.cache/translation-context.json'
            cache.parent.mkdir()
            cache.write_text('existing cache', encoding='utf-8')
            with patch.object(config, 'CONFIG_PATH', root / 'config.yaml'), \
                    patch.object(config, 'PROJECT_ROOT', root), patch.object(MainWindow, '_start_warmup'):
                window = MainWindow()
                try:
                    self.assertFalse(window._retain_translation_context.isChecked())
                    window._resume_enabled.setChecked(False)
                    window._retain_translation_context.setChecked(True)
                    self.assertTrue(window._resume_enabled.isChecked())
                    self.assertFalse(window._resume_enabled.isEnabled())
                    self.assertTrue(config.load_ai_config()['retain_translation_context'])
                    self.assertTrue(config.load_ai_config()['resume_enabled'])
                    reopened = MainWindow()
                    try:
                        self.assertTrue(reopened._retain_translation_context.isChecked())
                        self.assertTrue(reopened._resume_enabled.isChecked())
                        self.assertFalse(reopened._resume_enabled.isEnabled())
                        reopened._retain_translation_context.setChecked(False)
                        self.assertTrue(reopened._resume_enabled.isEnabled())
                        self.assertFalse(config.load_ai_config()['retain_translation_context'])
                        self.assertEqual(cache.read_text(encoding='utf-8'), 'existing cache')
                    finally:
                        destroy_widget(reopened)
                finally:
                    destroy_widget(window)

    def test_backend_worker_enforces_resume_for_hand_edited_preferences(self):
        with tempfile.TemporaryDirectory() as temporary:
            with patch.object(config, 'CONFIG_PATH', Path(temporary) / 'config.yaml'):
                loaded = config.save_ai_config({'resume_enabled': False, 'retain_translation_context': True})
                from comic_translate_desktop.worker import BatchWorker
                worker = BatchWorker([], temporary, loaded)
                self.assertTrue(worker._config['resume_enabled'])

    def test_context_controls_are_inside_every_clipping_parent_in_short_windows(self):
        with tempfile.TemporaryDirectory() as temporary:
            with patch.object(config, 'CONFIG_PATH', Path(temporary) / 'config.yaml'), \
                    patch.object(MainWindow, '_start_warmup'):
                window = MainWindow()
                try:
                    window.resize(820, 480)
                    window.show()
                    window._pref_toggle.setChecked(True)
                    window._section_advanced.set_expanded(True)
                    QTest.qWait(100)
                    for checkbox in (window._retain_translation_context, window._resume_enabled):
                        window._pref_container.ensureWidgetVisible(checkbox, 0, 4)
                        QTest.qWait(20)
                        for point in (checkbox.rect().topLeft(), checkbox.rect().bottomRight()):
                            parent = checkbox.parentWidget()
                            while parent is not None:
                                self.assertTrue(parent.rect().contains(checkbox.mapTo(parent, point)),
                                                (checkbox.text(), parent.objectName()))
                                parent = parent.parentWidget()
                finally:
                    destroy_widget(window)

    def test_inspector_opened_before_show_persists_across_restarts(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with patch.object(config, 'CONFIG_PATH', root / 'config.yaml'), \
                    patch.object(config, 'PROJECT_ROOT', root), \
                    patch.object(MainWindow, '_start_warmup'):
                first = MainWindow()
                try:
                    first.resize(820, 480)
                    first._pref_toggle.setChecked(False)
                    first._pref_toggle.setChecked(True)
                    self.assertTrue(first._pref_toggle.isChecked())
                    self.assertFalse(first._settings_panel.isHidden())
                    self.assertTrue(first._inspector_user_choice)
                    first._ui_settings.sync()
                finally:
                    destroy_widget(first)

                restored = MainWindow()
                try:
                    self.assertTrue(restored._pref_toggle.isChecked())
                    restored.resize(1440, 900)
                    restored.show()
                    self.app.processEvents()
                    self.assertTrue(restored._settings_panel.isVisible())
                    self.assertTrue(restored._pref_container.isVisible())
                finally:
                    destroy_widget(restored)

    def test_inspector_toggle_and_resize_keep_widgets_within_viewport(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with patch.object(config, 'CONFIG_PATH', root / 'config.yaml'), \
                    patch.object(config, 'PROJECT_ROOT', root), \
                    patch.object(MainWindow, '_start_warmup'):
                window = MainWindow()
                try:
                    window.resize(1280, 800)
                    window._pref_toggle.setChecked(False)
                    window.show()
                    self.app.processEvents()
                    self.assertFalse(window._settings_panel.isVisible())

                    window._pref_toggle.setChecked(True)
                    window._section_advanced.set_expanded(True)
                    self.app.processEvents()
                    self.assertTrue(window._settings_panel.isVisible())
                    self.assertTrue(window._pref_container.isVisible())

                    for width, height in ((1280, 800), (1024, 760), (820, 480)):
                        window.resize(width, height)
                        QTest.qWait(20)
                        self.app.processEvents()
                        for widget in (window._source_language, window._resume_enabled, window._names_input):
                            window._pref_container.ensureWidgetVisible(widget, 0, 8)
                            self.app.processEvents()
                            vp_rect = window._pref_container.viewport().rect()
                            box = QRect(
                                widget.mapTo(window._pref_container.viewport(), widget.rect().topLeft()),
                                widget.size(),
                            )
                            self.assertTrue(vp_rect.contains(box), (width, height, widget.objectName(), box, vp_rect))

                    window._pref_toggle.setChecked(False)
                    self.app.processEvents()
                    self.assertFalse(window._settings_panel.isVisible())
                    window._pref_toggle.setChecked(True)
                    self.app.processEvents()
                    self.assertTrue(window._settings_panel.isVisible())
                finally:
                    destroy_widget(window)
