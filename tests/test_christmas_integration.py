from __future__ import annotations

from datetime import datetime
import json
import os
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PIL import Image
from PySide6.QtCore import QPointF, QRect, QRectF, QSettings, Qt
from PySide6.QtGui import QColor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFrame, QGroupBox

from comic_translate_desktop import config
from comic_translate_desktop.i18n import set_ui_language, tr
from comic_translate_desktop.ui.festive import set_festive_freeze
from comic_translate_desktop.ui.main_window import MainWindow
from comic_translate_desktop.ui.manga_components import PanelHeading
from comic_translate_desktop.ui.motion import _RippleOverlay
from comic_translate_desktop.ui.preview import studio_illustration, studio_illustration_path
from comic_translate_desktop.ui.seasonal import CHRISTMAS_SKIN
from comic_translate_desktop.ui.theme import SKINS, active_skin, apply_theme, decor_suppressed, theme
from tests.qt_utils import destroy_widget


class ChristmasIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.prefs = tempfile.TemporaryDirectory()
        QSettings.setDefaultFormat(QSettings.IniFormat)
        QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, cls.prefs.name)

    @classmethod
    def tearDownClass(cls):
        cls.prefs.cleanup()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for key, value in (
            ('PROJECT_ROOT', self.root),
            ('CONFIG_PATH', self.root / 'config.yaml'),
            ('DEFAULT_OUTPUT_DIR', self.root / 'output'),
        ):
            patcher = patch.object(config, key, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        set_ui_language('zh-CN')
        set_festive_freeze(False)
        apply_theme(self.app, 'light', skin='')
        self.addCleanup(lambda: set_festive_freeze(False))
        self.addCleanup(lambda: apply_theme(self.app, 'light', skin=''))

    @staticmethod
    def _destroy_window(window: MainWindow) -> None:
        window.editor_page._dirty = False
        destroy_widget(window)

    def _make_window(self, *, ui_theme: str = 'light', seasonal_skin: str = 'off', snowfall: bool = True) -> MainWindow:
        config.save_ai_config({
            'ui_language': 'zh-CN',
            'ui_language_selected': True,
            'ui_theme': ui_theme,
            'ui_seasonal_skin': seasonal_skin,
            'ui_snowfall': snowfall,
        })
        with patch.object(MainWindow, '_start_warmup'):
            window = MainWindow()
        self.addCleanup(self._destroy_window, window)
        window.resize(1280, 820)
        window.show()
        QApplication.processEvents()
        return window

    def _create_editor_fixture(self, folder: Path, name: str = 'page01.png') -> Path:
        out_dir = folder / 'output'
        clean_dir = folder / 'output_cleaned'
        layout_dir = folder / 'output_layout'
        for d in (out_dir, clean_dir, layout_dir):
            d.mkdir(parents=True, exist_ok=True)
        out_path = out_dir / name
        clean_path = clean_dir / f'{out_path.stem}_cleaned.png'
        layout_path = layout_dir / f'{out_path.stem}_layout.json'
        img = Image.new('RGB', (480, 680), (245, 245, 245))
        img.save(out_path)
        img.save(clean_path)
        layout_path.write_text(
            json.dumps(
                [
                    dict(
                        text='雪夜特刊测试译文',
                        source_text='テスト台詞',
                        style='dialogue',
                        box=[60, 80, 260, 320],
                        mask_box=[60, 80, 260, 320],
                        direction=1,
                        font_size=24,
                    )
                ],
                ensure_ascii=False,
            ),
            encoding='utf-8',
        )
        return out_path

    def test_mainwindow_skin_toggle_overlays_transparency_icon_art_and_exact_revert(self):
        base_light = dict(theme())
        window = self._make_window(ui_theme='light', seasonal_skin='off')
        self.assertEqual(active_skin(), '')
        self.assertEqual(theme(), base_light)
        self.assertFalse(window._garland_strip.isVisible())
        self.assertEqual(window._active_window_icon_path, config.ICON_PATH)
        self.assertEqual(window._garland_strip.active_timer_count(), 0)
        self.assertEqual(window._snowfall.active_timer_count(), 0)
        self.assertEqual(window._celebration.active_timer_count(), 0)

        # Every decorative overlay is mouse-transparent and non-focusable.
        for overlay in (
            window._garland_strip,
            window._brand_ornament,
            window._snowfall,
            window._celebration,
        ):
            self.assertTrue(overlay.testAttribute(Qt.WA_TransparentForMouseEvents), type(overlay).__name__)
            self.assertEqual(overlay.focusPolicy(), Qt.NoFocus, type(overlay).__name__)

        # Enable Christmas skin via Settings dropdown -> live shell updates cleanly.
        idx_on = window.api_config_page._seasonal_skin.findData('on')
        window.api_config_page._seasonal_skin.setCurrentIndex(idx_on)
        QApplication.processEvents()

        self.assertEqual(active_skin(), CHRISTMAS_SKIN)
        self.assertEqual(theme()['decor'], CHRISTMAS_SKIN)
        self.assertTrue(window._garland_strip.isVisible())
        self.assertEqual(window._active_window_icon_path.name, 'comitrans-xmas.ico')
        self.assertTrue(window._active_window_icon_path.is_file())
        self.assertEqual(studio_illustration_path('studio-import-v1.png').name, 'xmas-import-v1.png')
        self.assertEqual(studio_illustration_path('studio-editor-v1.png').name, 'xmas-editor-v1.png')
        self.assertTrue(window.original_view._art._using_skin_art)
        self.assertTrue(window.editor_page.preview._art._using_skin_art)
        self.assertFalse(studio_illustration('studio-import-v1.png').isNull())
        self.assertTrue(studio_illustration('studio-import-v1.png').hasAlphaChannel())

        # ui_theme itself is never mutated by skin toggles.
        self.assertEqual(config.load_ai_config()['ui_theme'], 'light')

        # Switching skin back off leaves theme(), icon, and art strictly equal to base.
        idx_off = window.api_config_page._seasonal_skin.findData('off')
        window.api_config_page._seasonal_skin.setCurrentIndex(idx_off)
        QApplication.processEvents()

        self.assertEqual(active_skin(), '')
        self.assertEqual(theme(), base_light)
        self.assertFalse(window._garland_strip.isVisible())
        self.assertEqual(window._active_window_icon_path, config.ICON_PATH)
        self.assertFalse(window.original_view._art._using_skin_art)
        self.assertFalse(window.editor_page.preview._art._using_skin_art)
        self.assertEqual(window._garland_strip.active_timer_count(), 0)
        self.assertEqual(window._snowfall.active_timer_count(), 0)
        self.assertEqual(window._celebration.active_timer_count(), 0)

    def test_snowfall_excludes_log_body_diagnosis_page_and_editor_canvas_page_rect(self):
        set_festive_freeze(True, seed=20261225)
        window = self._make_window(ui_theme='dark', seasonal_skin='on', snowfall=True)

        # 1. Auto page: redesigned inspector, bottom status bar, and log body are excluded from snowfall.
        window.tabs.setCurrentWidget(window.translate_tab)
        window._pref_toggle.setChecked(True)
        window._log_toggle.setChecked(True)
        QApplication.processEvents()
        self.assertTrue(window._settings_panel.isVisible())
        insp_auto_center = window._settings_panel.mapTo(window._snowfall, window._settings_panel.rect().center())
        self.assertTrue(window._snowfall.is_point_excluded(insp_auto_center))
        self.assertTrue(window._bottom_bar.isVisible())
        bottom_center = window._bottom_bar.mapTo(window._snowfall, window._bottom_bar.rect().center())
        self.assertTrue(window._snowfall.is_point_excluded(bottom_center))
        self.assertTrue(window._log_panel.isVisible())
        log_center = window._log_panel.mapTo(window._snowfall, window._log_panel.rect().center())
        self.assertTrue(window._snowfall.is_point_excluded(log_center))

        # 2. Diagnosis page: entire diagnosis body is excluded from snowfall.
        window.tabs.setCurrentWidget(window.error_log_page)
        QApplication.processEvents()
        diag_center = window.error_log_page.mapTo(window._snowfall, window.error_log_page.rect().center())
        self.assertTrue(window._snowfall.is_point_excluded(diag_center))

        # 3. Editor page: manga page rect and right inspector are excluded; outer canvas margin is open.
        page_path = self._create_editor_fixture(self.root / 'ed')
        window.tabs.setCurrentWidget(window.editor_page)
        self.assertTrue(window.editor_page.load_page(page_path))
        QApplication.processEvents()

        page_rect = window.editor_page.preview.page_rect_in(window._snowfall)
        self.assertIsNotNone(page_rect)
        self.assertFalse(page_rect.isEmpty())
        self.assertTrue(window._snowfall.is_point_excluded(page_rect.center()))

        inspector_center = window.editor_page._properties_panel.mapTo(
            window._snowfall, window.editor_page._properties_panel.rect().center()
        )
        self.assertTrue(window._snowfall.is_point_excluded(inspector_center))

        # Outer canvas margin to the left of the centered manga page is NOT excluded.
        vp = window.editor_page.preview._scroll.viewport()
        vp_tl = vp.mapTo(window._snowfall, vp.rect().topLeft())
        if page_rect.left() - vp_tl.x() > 16:
            margin_pt = (vp_tl.x() + 6, page_rect.center().y())
            self.assertFalse(window._snowfall.is_point_excluded(*margin_pt))

        # Canvas right-click menu provides session-only "暂停飘雪" toggle.
        menu = window.editor_page.build_canvas_context_menu()
        self.assertIsNotNone(menu)
        pause_actions = [a for a in menu.actions() if a.text() == tr('暂停飘雪')]
        self.assertEqual(len(pause_actions), 1)
        self.assertFalse(window._snowfall.is_session_paused())
        pause_actions[0].trigger()
        self.assertTrue(window._snowfall.is_session_paused())
        # Session pause does not mutate persisted ui_snowfall config.
        self.assertTrue(config.load_ai_config()['ui_snowfall'])
        menu.deleteLater()

    def test_celebration_triggers_once_on_full_success_and_never_on_partial_failure(self):
        set_festive_freeze(True, seed=20261225)
        window = self._make_window(ui_theme='light', seasonal_skin='on')
        p1 = self.root / 'in1.png'
        p2 = self.root / 'in2.png'
        Image.new('RGB', (40, 40), 'white').save(p1)
        Image.new('RGB', (40, 40), 'white').save(p2)
        window._add_paths([p1, p2])
        QApplication.processEvents()

        # Partial failure: 1 success, 1 failed -> MUST NOT celebrate.
        with patch.object(window, '_show_issue_prompt'), patch.object(window, '_maybe_show_star_prompt'):
            window._active_task_id = 'batch-partial'
            window._celebrated_batch_id = None
            window._on_finished(1, 1)
        self.assertFalse(window._celebration.is_active())

        # Cancelled batch -> MUST NOT celebrate.
        with patch.object(window, '_maybe_show_star_prompt'):
            window._active_task_id = 'batch-cancel'
            window._celebrated_batch_id = None
            window._stop_requested = True
            window._on_finished(2, 0)
        self.assertFalse(window._celebration.is_active())

        # Full batch success (2/2, 0 failures) -> celebrates ONCE.
        with patch.object(window, '_maybe_show_star_prompt'):
            window._active_task_id = 'batch-full'
            window._celebrated_batch_id = None
            window._stop_requested = False
            window._on_finished(2, 0)
        self.assertTrue(window._celebration.is_active())

        # Re-invoking for same batch id does NOT re-trigger.
        window._celebration.dismiss()
        with patch.object(window, '_maybe_show_star_prompt'):
            window._on_finished(2, 0)
        self.assertFalse(window._celebration.is_active())

    def test_busy_worker_defers_midnight_skin_switch_until_idle(self):
        clock = [datetime(2026, 12, 19, 23, 59, 50)]
        window = self._make_window(ui_theme='light', seasonal_skin='auto')
        window._seasonal_controller._now_provider = lambda: clock[0]
        window._seasonal_controller.evaluate()
        self.assertEqual(active_skin(), '')

        window._set_running(True)
        clock[0] = datetime(2026, 12, 20, 0, 0, 1)
        window._seasonal_controller.on_midnight_timeout()
        self.assertEqual(active_skin(), '')

        window._set_running(False)
        self.assertEqual(active_skin(), CHRISTMAS_SKIN)
        self.assertTrue(window._seasonal_notice.isVisible())

    def test_editor_export_is_pixel_identical_with_christmas_skin_on_vs_off(self):
        page_off = self._create_editor_fixture(self.root / 'export_off')
        page_on = self._create_editor_fixture(self.root / 'export_on')

        window = self._make_window(ui_theme='dark', seasonal_skin='off')
        self.assertTrue(window.editor_page.load_page(page_off))
        self.assertTrue(window.editor_page.apply_changes())
        self.assertTrue(window.editor_page.save_image())
        with Image.open(page_off) as img_off:
            bytes_off = img_off.tobytes()
            size_off = img_off.size

        apply_theme(self.app, 'dark', skin=CHRISTMAS_SKIN)
        QApplication.processEvents()
        self.assertTrue(window.editor_page.load_page(page_on))
        self.assertTrue(window.editor_page.apply_changes())
        self.assertTrue(window.editor_page.save_image())
        with Image.open(page_on) as img_on:
            bytes_on = img_on.tobytes()
            size_on = img_on.size

        self.assertEqual(size_off, size_on)
        self.assertEqual(bytes_off, bytes_on)

    def test_snowfall_exclusion_zones_hold_when_window_is_offset_on_desktop(self):
        set_festive_freeze(True, seed=20261225)
        window = self._make_window(ui_theme='dark', seasonal_skin='on', snowfall=True)
        # Simulate real desktop window not anchored at (0, 0).
        window.move(240, 120)
        QApplication.processEvents()

        # 1. Auto page log panel excluded at non-zero window pos.
        window.tabs.setCurrentWidget(window.translate_tab)
        window._log_toggle.setChecked(True)
        QApplication.processEvents()
        win = window.window()
        log_pt = window._snowfall.mapFrom(win, window._log_panel.mapTo(win, window._log_panel.rect().center()))
        self.assertTrue(window._snowfall.is_point_excluded(log_pt))

        # 2. Settings form cards excluded across tabs at non-zero window pos.
        window.tabs.setCurrentWidget(window.api_config_page)
        window.api_config_page._sections.setCurrentIndex(2)
        QApplication.processEvents()
        visible_cards = [
            c for c in window.api_config_page.findChildren(QFrame, 'settingsCard') if c.isVisible()
        ]
        self.assertTrue(visible_cards)
        for card in visible_cards:
            card_pt = window._snowfall.mapFrom(win, card.mapTo(win, card.rect().center()))
            self.assertTrue(window._snowfall.is_point_excluded(card_pt))

        # 3. Diagnosis page excluded & festive decorations suppressed (§4.3).
        window.tabs.setCurrentWidget(window.error_log_page)
        QApplication.processEvents()
        diag_pt = window._snowfall.mapFrom(win, window.error_log_page.mapTo(win, window.error_log_page.rect().center()))
        self.assertTrue(window._snowfall.is_point_excluded(diag_pt))
        for heading in window.error_log_page.findChildren(PanelHeading):
            self.assertTrue(decor_suppressed(heading))
        self.assertTrue(decor_suppressed(window.error_log_page._sections.tabBar()))
        self.assertTrue(decor_suppressed(window.error_log_page._copy_prompt_btn))
        diag_ov = _RippleOverlay(window.error_log_page._copy_prompt_btn)
        self.assertFalse(diag_ov._shows_ribbon_fold())
        diag_ov.deleteLater()
        self.assertFalse(decor_suppressed(window._start_btn))

        # 4. Editor canvas page rect & right inspector excluded at non-zero window pos.
        page_path = self._create_editor_fixture(self.root / 'ed_offset')
        window.tabs.setCurrentWidget(window.editor_page)
        self.assertTrue(window.editor_page.load_page(page_path))
        QApplication.processEvents()
        page_rect = window.editor_page.preview.page_rect_in(window._snowfall)
        self.assertIsNotNone(page_rect)
        self.assertTrue(window._snowfall.rect().contains(page_rect.center()))
        self.assertTrue(window._snowfall.is_point_excluded(page_rect.center()))
        insp_pt = window._snowfall.mapFrom(
            win, window.editor_page._properties_panel.mapTo(win, window.editor_page._properties_panel.rect().center())
        )
        self.assertTrue(window._snowfall.is_point_excluded(insp_pt))

    def test_celebration_confetti_visibly_bursts_outside_speech_bubble(self):
        set_festive_freeze(True, seed=20261225)
        window = self._make_window(ui_theme='dark', seasonal_skin='on')
        self.assertTrue(window._celebration.trigger(window._celebration_anchor_rect()))
        bubble = window._celebration.bubble_rect()
        t_sec = window._celebration._elapsed_ms / 1000.0
        progress = window._celebration._elapsed_ms / float(window._celebration.CONFETTI_DURATION_MS)
        drag = 1.0 - 0.28 * progress
        outside = 0
        for dot in window._celebration.particles:
            px = window._celebration._origin.x() + dot.ox + dot.vx * t_sec * drag
            py = window._celebration._origin.y() + dot.oy + dot.vy * t_sec * drag + 0.5 * 380.0 * (t_sec ** 2)
            if not bubble.contains(QPointF(px, py)):
                outside += 1
        self.assertGreaterEqual(outside, 30)

    def test_close_disconnects_theme_changed_slot(self):
        window = self._make_window(ui_theme='light', seasonal_skin='off')
        calls = []
        with patch.object(window, '_sync_festive_shell', side_effect=lambda: calls.append(1)):
            window.close()
            QApplication.processEvents()
            calls.clear()
            apply_theme(self.app, 'dark', skin=CHRISTMAS_SKIN)
            self.assertEqual(calls, [])

    def test_mainwindow_garland_overlay_topbar_hat_dropzone_and_sidebar_vignettes(self):
        set_festive_freeze(True, seed=20261225)
        for mode in ('light', 'dark'):
            with self.subTest(mode=mode):
                window = self._make_window(ui_theme=mode, seasonal_skin='on')
                pal = theme()

                # Topbar ready-status Santa hat badge is visible, mouse-transparent, non-focusable.
                self.assertTrue(window._topbar_festive_badge.isVisible())
                self.assertTrue(window._topbar_festive_badge.testAttribute(Qt.WA_TransparentForMouseEvents))
                self.assertEqual(window._topbar_festive_badge.focusPolicy(), Qt.NoFocus)

                # GarlandStrip sits in root QVBoxLayout directly between topBar and tabs
                # so it never overlaps toolbar controls or tab bars at wide or narrow widths.
                root_layout = window.centralWidget().layout()
                top_idx = root_layout.indexOf(window._top_bar)
                garland_idx = root_layout.indexOf(window._garland_strip)
                tabs_idx = root_layout.indexOf(window.tabs)
                self.assertEqual(garland_idx, top_idx + 1)
                self.assertEqual(tabs_idx, garland_idx + 1)
                self.assertTrue(window._garland_strip.isVisible())
                self.assertTrue(window._garland_strip.testAttribute(Qt.WA_TransparentForMouseEvents))
                self.assertEqual(window._garland_strip.focusPolicy(), Qt.NoFocus)
                for width, height, expected_h in ((1440, 900, 22), (1024, 768, 22), (820, 640, 14)):
                    window.resize(width, height)
                    QApplication.processEvents()
                    self.assertEqual(window._garland_strip.width(), window.centralWidget().width())
                    self.assertEqual(window._garland_strip.height(), expected_h)
                    self.assertGreater(
                        window._garland_strip.geometry().top(),
                        window._top_bar.geometry().bottom(),
                    )
                    self.assertLess(
                        window._garland_strip.geometry().bottom(),
                        window.tabs.geometry().top(),
                    )
                window.resize(1280, 820)
                QApplication.processEvents()

                # Drop zone overlay & sidebar list overlays are mouse-transparent and non-focusable.
                for overlay in (
                    window._drop_zone_decor,
                    window._file_list_festive,
                    window.editor_page._page_list_festive,
                ):
                    self.assertTrue(overlay.testAttribute(Qt.WA_TransparentForMouseEvents))
                    self.assertEqual(overlay.focusPolicy(), Qt.NoFocus)

                # Queue sidebar renders drop-zone Santa hat & lower festive vignette.
                self.assertIsNotNone(window._file_list_festive.vignette_rect())
                queue_panel = window._drop_zone.parentWidget()
                queue_img = queue_panel.grab().toImage()
                hat_r = window._drop_zone_decor.hat_rect()
                holly_r = window._drop_zone_decor.holly_rect()
                accent = QColor(pal['accent'])
                pine = QColor(pal['pine'])
                hat_has_accent = any(
                    abs(queue_img.pixelColor(x, y).red() - accent.red()) <= 65
                    and abs(queue_img.pixelColor(x, y).green() - accent.green()) <= 65
                    and abs(queue_img.pixelColor(x, y).blue() - accent.blue()) <= 65
                    for y in range(max(0, int(hat_r.top())), min(queue_img.height(), int(hat_r.bottom()) + 1))
                    for x in range(max(0, int(hat_r.left())), min(queue_img.width(), int(hat_r.right()) + 1))
                )
                holly_has_pine = any(
                    abs(queue_img.pixelColor(x, y).red() - pine.red()) <= 65
                    and abs(queue_img.pixelColor(x, y).green() - pine.green()) <= 65
                    and abs(queue_img.pixelColor(x, y).blue() - pine.blue()) <= 65
                    for y in range(max(0, int(holly_r.top())), min(queue_img.height(), int(holly_r.bottom()) + 1))
                    for x in range(max(0, int(holly_r.left())), min(queue_img.width(), int(holly_r.right()) + 1))
                )
                self.assertTrue(hat_has_accent)
                self.assertTrue(holly_has_pine)

                # Editor sidebar shows lower vignette + selected page perched Santa hat.
                page_path = self._create_editor_fixture(self.root / f'ed_decor_{mode}')
                window.tabs.setCurrentWidget(window.editor_page)
                self.assertTrue(window.editor_page.load_page(page_path))
                QApplication.processEvents()
                self.assertTrue(window._garland_strip.isVisible())
                self.assertLess(window._garland_strip.geometry().bottom(), window.tabs.geometry().top())
                self.assertIsNotNone(window.editor_page._page_list_festive.selected_hat_rect())
                self.assertIsNotNone(window.editor_page._page_list_festive.vignette_rect())

                # Diagnosis page suppresses garland (plan §4.3) with zero active timers.
                window.tabs.setCurrentWidget(window.error_log_page)
                QApplication.processEvents()
                self.assertFalse(window._garland_strip.isVisible())
                self.assertEqual(window._garland_strip.active_timer_count(), 0)
                window.tabs.setCurrentWidget(window.translate_tab)
                QApplication.processEvents()
                self.assertTrue(window._garland_strip.isVisible())
                self.assertLess(window._garland_strip.geometry().bottom(), window.tabs.geometry().top())

                # Turning skin off cleanly hides topbar badge & garland with zero timers.
                apply_theme(self.app, mode, skin='')
                QApplication.processEvents()
                self.assertFalse(window._topbar_festive_badge.isVisible())
                self.assertFalse(window._garland_strip.isVisible())
                self.assertEqual(window._garland_strip.active_timer_count(), 0)

    def test_compact_820x480_preferences_fit_with_christmas_garland(self):
        window = self._make_window(ui_theme='light', seasonal_skin='on')
        page = self._create_editor_fixture(self.root / 'compact_820')
        window._add_paths([str(page)])
        window.resize(820, 480)
        QApplication.processEvents()
        window._pref_toggle.setChecked(True)
        QTest.qWait(50)

        self.assertTrue(window._garland_strip.isVisible())
        self.assertTrue(window._settings_panel.isVisible())
        self.assertTrue(window._pref_container.isVisible())
        panel = window._settings_panel
        pref_rect_on = QRect(
            window._pref_container.mapTo(panel, window._pref_container.rect().topLeft()),
            window._pref_container.size(),
        )
        self.assertTrue(
            panel.rect().contains(pref_rect_on),
            f'pref_container overflowed settingsInspector with garland: {pref_rect_on} vs {panel.rect()}',
        )
        bottom_rect = QRect(
            window._bottom_bar.mapTo(window, window._bottom_bar.rect().topLeft()),
            window._bottom_bar.size(),
        )
        self.assertTrue(
            window.rect().contains(bottom_rect),
            f'bottomActionBar overflowed window with garland: {bottom_rect} vs {window.rect()}',
        )

        # Toggling skin off and back on while inspector is visible keeps clean layout bounds.
        apply_theme(self.app, 'light', skin='')
        QApplication.processEvents()
        self.assertFalse(window._garland_strip.isVisible())
        pref_rect_off = QRect(
            window._pref_container.mapTo(panel, window._pref_container.rect().topLeft()),
            window._pref_container.size(),
        )
        self.assertGreater(pref_rect_off.height(), pref_rect_on.height())
        self.assertTrue(panel.rect().contains(pref_rect_off))

        apply_theme(self.app, 'light', skin=CHRISTMAS_SKIN)
        QApplication.processEvents()
        self.assertTrue(window._garland_strip.isVisible())
        pref_rect_back = QRect(
            window._pref_container.mapTo(panel, window._pref_container.rect().topLeft()),
            window._pref_container.size(),
        )
        self.assertTrue(
            panel.rect().contains(pref_rect_back),
            f'pref_container overflowed after re-enabling garland: {pref_rect_back} vs {panel.rect()}',
        )

    def test_no_hardcoded_christmas_hex_colors_outside_theme_module(self):
        ui_dir = Path(__file__).resolve().parents[1] / 'comic_translate_desktop' / 'ui'
        hex_re = re.compile(r'#[0-9a-fA-F]{3,8}\b')

        # Modules with strict zero-hex requirement.
        strict_zero_hex = (
            'seasonal.py',
            'festive.py',
            'api_config_page.py',
            'manga_components.py',
            'step_panel.py',
            'star_prompt.py',
            'language_dialog.py',
            'window_chrome.py',
            'main_window.py',
        )
        for filename in strict_zero_hex:
            text = (ui_dir / filename).read_text(encoding='utf-8')
            self.assertEqual(hex_re.findall(text), [], filename)

        # Across ALL non-theme UI modules, ZERO Christmas skin hex colors may appear.
        skin_hexes = set()
        for mode_dict in SKINS[CHRISTMAS_SKIN].values():
            for value in mode_dict.values():
                if isinstance(value, str):
                    for match in hex_re.findall(value):
                        # Ignore generic neutral black/white/guide tokens.
                        if match.upper() not in {'#FFFFFF', '#000000', '#2C6E96'}:
                            skin_hexes.add(match.upper())

        for path in ui_dir.glob('*.py'):
            if path.name == 'theme.py':
                continue
            found = {m.upper() for m in hex_re.findall(path.read_text(encoding='utf-8'))}
            leaked = found & skin_hexes
            self.assertEqual(leaked, set(), (path.name, leaked))


if __name__ == '__main__':
    unittest.main()
