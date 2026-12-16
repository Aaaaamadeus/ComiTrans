from __future__ import annotations

from datetime import date, datetime
import os
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit, QVBoxLayout, QWidget

from comic_translate_desktop import config
from comic_translate_desktop.i18n import load_ui_catalog, set_ui_language, tr
from comic_translate_desktop.ui.api_config_page import ApiConfigPage
from comic_translate_desktop.ui.seasonal import (
    CHRISTMAS_SKIN,
    SeasonalNoticeCard,
    SeasonalSkinController,
    is_packaway_notice_day,
    ms_until_next_midnight,
    seasonal_skin_active,
    should_show_activation_notice,
)
from comic_translate_desktop.ui.theme import (
    BASE_EXTRA,
    PALETTES,
    SKINS,
    active_skin,
    apply_theme,
    build_stylesheet,
    festive_bulb_colors,
    set_skin,
    skin_icon,
    skin_icon_path,
    theme,
    theme_changed,
    theme_name,
)
from tests.qt_utils import destroy_widget


def _luminance(hex_color: str) -> float:
    value = hex_color.lstrip('#')
    channels = [int(value[i:i + 2], 16) / 255 for i in (0, 2, 4)]

    def linear(channel: float) -> float:
        return channel / 12.92 if channel <= 0.03928 else ((channel + 0.055) / 1.055) ** 2.4

    red, green, blue = (linear(channel) for channel in channels)
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def _contrast(first: str, second: str) -> float:
    high, low = sorted((_luminance(first), _luminance(second)), reverse=True)
    return (high + 0.05) / (low + 0.05)


class ChristmasSkinThemeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        apply_theme(self.app, 'light', skin='')
        self.addCleanup(lambda: apply_theme(self.app, 'light', skin=''))

    def test_base_theme_zero_regression_in_light_and_dark(self):
        skin_only_colors = {
            '#C21F32', '#D62F3D', '#9B1626', '#B82533', '#F0525C',
            '#FFFDF9', '#132036', '#F6F1E8', '#0B1528',
            '#1E6B47', '#4DB37A', '#9A6B12', '#F4C35A', '#5B9BC0', '#7EC8E3', '#C9D6E2',
        }
        for mode in ('light', 'dark'):
            with self.subTest(mode=mode):
                apply_theme(self.app, mode, skin='')
                pal = theme()
                for key, expected in PALETTES[mode].items():
                    self.assertEqual(pal[key], expected)
                for key, expected in BASE_EXTRA[mode].items():
                    self.assertEqual(pal[key], expected)
                self.assertEqual(pal['decor'], '')
                self.assertEqual(festive_bulb_colors(), [PALETTES[mode]['ink']] * 4)
                sheet = build_stylesheet()
                self.assertNotIn('@', sheet)
                self.assertEqual(sheet, build_stylesheet(PALETTES[mode]))
                for forbidden in skin_only_colors:
                    self.assertNotIn(forbidden, sheet)
                expected_primary = (
                    f'QPushButton[role="primary"] {{ background: {PALETTES[mode]["ink"]}; '
                    f'color: {PALETTES[mode]["paper"]}; border: 1px solid {PALETTES[mode]["ink"]};'
                )
                self.assertIn(expected_primary, sheet)
                expected_check = 'icons/dark/check.svg' if mode == 'dark' else 'icons/check.svg'
                self.assertIn(expected_check, sheet)

    def test_christmas_skin_wcag_contrast_matrix(self):
        for mode in ('light', 'dark'):
            with self.subTest(mode=mode):
                apply_theme(self.app, mode, skin=CHRISTMAS_SKIN)
                pal = theme()
                self.assertEqual(pal['decor'], CHRISTMAS_SKIN)
                self.assertEqual(pal['guide'], '#2C6E96')
                self.assertEqual(pal['canvas'], '#EDEDED' if mode == 'light' else '#0E0F12')

                # Body & secondary text >= 4.5:1 on paper and workspace.
                for surface in ('paper', 'workspace', 'elevated', 'muted'):
                    self.assertGreaterEqual(_contrast(pal['ink'], pal[surface]), 4.5, surface)
                self.assertGreaterEqual(_contrast(pal['secondary'], pal['paper']), 4.5)

                # Interactive boundaries >= 3.0:1 on paper.
                self.assertGreaterEqual(_contrast(pal['ruleStrong'], pal['paper']), 3.0)

                # Red accent + hover + gradient stops with white ink >= 4.5:1.
                self.assertEqual(pal['accentInk'], '#FFFFFF')
                self.assertGreaterEqual(_contrast(pal['accentInk'], pal['accent']), 4.5)
                self.assertGreaterEqual(_contrast(pal['accentInk'], pal['accentHover']), 4.5)
                for stop_hex in re.findall(r'#[0-9A-Fa-f]{6}', pal['primaryBg']):
                    self.assertGreaterEqual(_contrast(pal['accentInk'], stop_hex), 4.5, stop_hex)

                # Accent line, pine green, candle gold on paper >= 4.5:1.
                self.assertGreaterEqual(_contrast(pal['accentLine'], pal['paper']), 4.5)
                self.assertGreaterEqual(_contrast(pal['pine'], pal['paper']), 4.5)
                self.assertGreaterEqual(_contrast(pal['candle'], pal['paper']), 4.5)
                self.assertEqual(pal['ice'], '#5B9BC0' if mode == 'light' else '#7EC8E3')
                self.assertEqual(
                    festive_bulb_colors(),
                    [pal['accentLine'], pal['candle'], pal['pine'], pal['ice']],
                )

                # Stylesheet resolves cleanly; dark Christmas checkboxes use white checkmark.
                sheet = build_stylesheet()
                self.assertNotIn('@', sheet)
                self.assertIn(pal['accent'], sheet)
                self.assertIn(pal['accentLine'], sheet)
                self.assertIn('icons/check.svg', sheet)
                if mode == 'dark':
                    self.assertIn('icons/dark/chevron-down.svg', sheet)
                    self.assertIn('qlineargradient', pal['topBarBg'])

    def test_skin_toggle_idempotence_and_backward_compatible_apply_theme(self):
        for mode in ('light', 'dark'):
            with self.subTest(mode=mode):
                apply_theme(self.app, mode, skin='')
                base = theme()
                events = []
                skin_events = []
                theme_changed.changed.connect(events.append)
                theme_changed.skin_changed.connect(skin_events.append)
                try:
                    apply_theme(self.app, mode, skin=CHRISTMAS_SKIN)
                    self.assertEqual(active_skin(), CHRISTMAS_SKIN)
                    self.assertEqual(theme()['decor'], CHRISTMAS_SKIN)
                    self.assertEqual(events, [mode])
                    self.assertEqual(skin_events, [CHRISTMAS_SKIN])

                    # Calling apply_theme without skin preserves the active skin.
                    other = 'dark' if mode == 'light' else 'light'
                    apply_theme(self.app, other)
                    self.assertEqual(theme_name(), other)
                    self.assertEqual(active_skin(), CHRISTMAS_SKIN)
                    self.assertEqual(theme()['paper'], SKINS[CHRISTMAS_SKIN][other]['paper'])

                    # Clearing skin with '' or None restores exact base theme.
                    apply_theme(self.app, mode, skin='')
                    self.assertEqual(active_skin(), '')
                    self.assertEqual(theme(), base)
                    set_skin(CHRISTMAS_SKIN)
                    self.assertEqual(active_skin(), CHRISTMAS_SKIN)
                    apply_theme(self.app, mode, skin=None)
                    self.assertEqual(active_skin(), '')
                    self.assertEqual(theme(), base)
                finally:
                    theme_changed.changed.disconnect(events.append)
                    theme_changed.skin_changed.disconnect(skin_events.append)

    def test_skin_icon_resolver_prefers_skin_dir_and_falls_back_gracefully(self):
        self.assertIsNone(skin_icon_path('nonexistent-icon-xyz', skin=CHRISTMAS_SKIN))
        self.assertTrue(skin_icon('nonexistent-icon-xyz', skin=CHRISTMAS_SKIN).isNull())

        base_star = skin_icon_path('star', mode='light', skin='')
        self.assertIsNotNone(base_star)
        self.assertTrue(base_star.is_file())

        with tempfile.TemporaryDirectory() as tmp:
            fake_assets = Path(tmp) / 'assets'
            skin_svg = fake_assets / 'ui' / 'skins' / 'christmas' / 'icons' / 'dark' / 'holly.svg'
            skin_svg.parent.mkdir(parents=True, exist_ok=True)
            skin_svg.write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
                '<circle cx="12" cy="12" r="6" fill="#D62F3D"/></svg>',
                encoding='utf-8',
            )
            fake_icon_path = fake_assets / 'ComiTrans.ico'
            with patch('comic_translate_desktop.ui.theme.ICON_PATH', fake_icon_path):
                resolved = skin_icon_path('holly', mode='dark', skin=CHRISTMAS_SKIN, fallback=False)
                self.assertEqual(resolved, skin_svg)
                icon = skin_icon('holly', mode='dark', skin=CHRISTMAS_SKIN, fallback=False)
                self.assertFalse(icon.isNull())
                self.assertIsNone(skin_icon_path('holly', mode='light', skin=CHRISTMAS_SKIN, fallback=False))


class SeasonalLogicTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_seasonal_skin_active_boundary_matrix(self):
        moments = [
            (datetime(2026, 12, 19, 23, 59, 59), False),
            (date(2026, 12, 19), False),
            (datetime(2026, 12, 20, 0, 0, 0), True),
            (date(2026, 12, 20), True),
            (datetime(2026, 12, 25, 12, 0, 0), True),
            (datetime(2026, 12, 30, 23, 59, 59), True),
            (date(2026, 12, 30), True),
            (datetime(2026, 12, 31, 0, 0, 0), False),
            (date(2026, 12, 31), False),
            (date(2027, 1, 1), False),
        ]
        for when, in_window in moments:
            year = when.year
            for setting in ('auto', 'on', 'off'):
                for dismissed in (None, year, year - 1):
                    with self.subTest(when=when, setting=setting, dismissed=dismissed):
                        if setting == 'on':
                            expected = True
                        elif setting == 'off':
                            expected = False
                        else:
                            expected = in_window and dismissed != year
                        self.assertEqual(seasonal_skin_active(when, setting, dismissed), expected)

    def test_packaway_and_activation_notice_rules(self):
        self.assertTrue(should_show_activation_notice(date(2026, 12, 20), 'auto', None, None))
        self.assertFalse(should_show_activation_notice(date(2026, 12, 20), 'auto', None, 2026))
        self.assertFalse(should_show_activation_notice(date(2026, 12, 20), 'auto', 2026, None))
        self.assertFalse(should_show_activation_notice(date(2026, 12, 20), 'on', None, None))
        self.assertTrue(should_show_activation_notice(date(2026, 12, 20), 'auto', 2025, 2025))

        self.assertTrue(is_packaway_notice_day(date(2026, 12, 31), 'auto', None, 2026))
        self.assertTrue(is_packaway_notice_day(datetime(2027, 1, 3, 9, 0), 'auto', None, 2026))
        self.assertFalse(is_packaway_notice_day(date(2026, 12, 30), 'auto', None, 2026))
        self.assertFalse(is_packaway_notice_day(date(2026, 12, 31), 'auto', 2026, 2026))
        self.assertFalse(is_packaway_notice_day(date(2026, 12, 31), 'auto', None, None))
        self.assertFalse(is_packaway_notice_day(date(2026, 12, 31), 'on', None, 2026))
        self.assertFalse(is_packaway_notice_day(date(2026, 12, 31), 'off', None, 2026))

    def test_ms_until_next_midnight(self):
        self.assertEqual(ms_until_next_midnight(datetime(2026, 12, 19, 23, 59, 59)), 2_000)
        self.assertEqual(ms_until_next_midnight(datetime(2026, 12, 20, 0, 0, 0)), 86_401_000)

    def test_controller_defers_skin_switch_while_busy_and_applies_when_idle(self):
        clock = [datetime(2026, 12, 19, 23, 59, 50)]
        applied = []
        persisted = []
        notices = []
        controller = SeasonalSkinController(
            setting='auto',
            now_provider=lambda: clock[0],
            apply_callback=applied.append,
            persist_callback=persisted.append,
        )
        controller.notice_requested.connect(notices.append)
        try:
            self.assertEqual(controller.start(), '')
            self.assertEqual(applied, [''])
            self.assertTrue(controller.midnight_timer.isActive())

            # Job starts; midnight crosses into Dec 20 while busy.
            controller.set_busy(True)
            clock[0] = datetime(2026, 12, 20, 0, 0, 1)
            self.assertEqual(controller.on_midnight_timeout(), '')
            self.assertEqual(controller.current_skin, '')
            self.assertEqual(controller.pending_skin, CHRISTMAS_SKIN)
            self.assertEqual(applied, [''])
            self.assertEqual(notices, [])
            self.assertEqual(persisted, [])

            # Job finishes -> deferred activation applies immediately.
            self.assertTrue(controller.set_busy(False))
            self.assertEqual(controller.current_skin, CHRISTMAS_SKIN)
            self.assertIsNone(controller.pending_skin)
            self.assertEqual(applied, ['', CHRISTMAS_SKIN])
            self.assertEqual(notices, ['activated'])
            self.assertEqual(persisted, [{'ui_skin_notice_season': 2026}])

            # Job starts again; midnight crosses into Dec 31 while busy.
            controller.set_busy(True)
            clock[0] = datetime(2026, 12, 31, 0, 0, 1)
            self.assertEqual(controller.on_midnight_timeout(), CHRISTMAS_SKIN)
            self.assertEqual(controller.pending_skin, '')
            self.assertEqual(applied, ['', CHRISTMAS_SKIN])

            # Job finishes -> pack-away applies once and clears notice_season.
            self.assertTrue(controller.set_busy(False))
            self.assertEqual(controller.current_skin, '')
            self.assertEqual(applied, ['', CHRISTMAS_SKIN, ''])
            self.assertEqual(notices, ['activated', 'packed_away'])
            self.assertEqual(persisted[-1], {'ui_skin_notice_season': None})

            # Subsequent evaluation on Dec 31 does not repeat pack-away notice.
            controller.evaluate()
            self.assertEqual(notices, ['activated', 'packed_away'])
        finally:
            controller.stop()

    def test_controller_dismiss_remembers_current_season_only(self):
        clock = [datetime(2026, 12, 21, 10, 0, 0)]
        applied = []
        persisted = []
        controller = SeasonalSkinController(
            setting='auto',
            now_provider=lambda: clock[0],
            apply_callback=applied.append,
            persist_callback=persisted.append,
        )
        try:
            self.assertEqual(controller.start(), CHRISTMAS_SKIN)
            self.assertEqual(controller.dismiss_current_season(), '')
            self.assertEqual(controller.dismissed_season, 2026)
            self.assertEqual(persisted[-1], {'ui_skin_dismissed_season': 2026, 'ui_skin_notice_season': 2026})

            # Still dismissed later in Dec 2026.
            clock[0] = datetime(2026, 12, 25, 10, 0, 0)
            self.assertEqual(controller.evaluate(), '')

            # Next year Dec 2027 activates normally again.
            clock[0] = datetime(2027, 12, 20, 9, 0, 0)
            self.assertEqual(controller.evaluate(), CHRISTMAS_SKIN)
        finally:
            controller.stop()

    def test_notice_card_variants_non_focus_stealing_and_no_hardcoded_hex(self):
        host = QWidget()
        layout = QVBoxLayout(host)
        editor = QLineEdit(host)
        layout.addWidget(editor)
        host.resize(640, 400)
        card = SeasonalNoticeCard(host)
        self.addCleanup(destroy_widget, host)
        host.show()
        editor.setFocus()
        QApplication.processEvents()

        self.assertTrue(card.testAttribute(Qt.WA_ShowWithoutActivating))
        self.assertEqual(card.focusPolicy(), Qt.NoFocus)

        accepted = []
        switched = []
        card.accepted.connect(lambda: accepted.append(True))
        card.switch_back_requested.connect(lambda: switched.append(True))

        card.show_activation(timeout_ms=60_000)
        QApplication.processEvents()
        self.assertTrue(card.isVisible())
        self.assertEqual(card.variant, 'activated')
        self.assertIn('雪夜特刊已换上', card.message_label.text())
        self.assertNotIn('🎄', card.message_label.text())
        self.assertTrue(card._actions_container.isVisible())
        self.assertTrue(card.ok_button.isVisible())
        self.assertTrue(card.switch_back_button.isVisible())

        card.switch_back_button.click()
        self.assertEqual(switched, [True])
        self.assertFalse(card.isVisible())

        # Activation auto-dismiss acts like clicking "Got it".
        card.show_activation(timeout_ms=40)
        QTest.qWait(90)
        self.assertEqual(accepted, [True])
        self.assertFalse(card.isVisible())

        # Pack-away variant has no buttons and auto-dismisses cleanly.
        card.show_packaway(timeout_ms=40)
        QApplication.processEvents()
        self.assertEqual(card.variant, 'packed_away')
        self.assertEqual(card.message_label.text(), '雪夜特刊已收起，明年见')
        self.assertFalse(card._actions_container.isVisible())
        QTest.qWait(90)
        self.assertFalse(card.isVisible())
        self.assertEqual(accepted, [True])

        # Verify zero hardcoded hex colors in seasonal.py.
        ui_dir = Path(__file__).resolve().parents[1] / 'comic_translate_desktop' / 'ui'
        hex_re = re.compile(r'#[0-9a-fA-F]{3,8}\b')
        self.assertEqual(hex_re.findall((ui_dir / 'seasonal.py').read_text(encoding='utf-8')), [])


class SeasonalConfigAndSettingsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        for key, value in (('PROJECT_ROOT', self.root), ('CONFIG_PATH', self.root / 'config.yaml')):
            patcher = patch.object(config, key, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        apply_theme(self.app, 'light', skin='')
        self.addCleanup(lambda: apply_theme(self.app, 'light', skin=''))
        self.addCleanup(lambda: set_ui_language('zh-CN'))

    def test_config_defaults_normalization_and_round_trip(self):
        defaults = config.load_ai_config()
        self.assertEqual(defaults['ui_seasonal_skin'], 'auto')
        self.assertTrue(defaults['ui_snowfall'])
        self.assertIsNone(defaults['ui_skin_dismissed_season'])
        self.assertIsNone(defaults['ui_skin_notice_season'])

        # YAML 1.1 parses bare on/off as booleans; normalize handles both strings and bools.
        self.assertEqual(config.normalize_seasonal_skin(True), 'on')
        self.assertEqual(config.normalize_seasonal_skin(False), 'off')
        self.assertEqual(config.normalize_seasonal_skin('invalid'), 'auto')

        saved = config.save_ai_config({
            'ui_seasonal_skin': 'on',
            'ui_snowfall': False,
            'ui_skin_dismissed_season': 2026,
            'ui_skin_notice_season': 2026,
        })
        self.assertEqual(saved['ui_seasonal_skin'], 'on')
        self.assertFalse(saved['ui_snowfall'])
        self.assertEqual(saved['ui_skin_dismissed_season'], 2026)
        self.assertEqual(saved['ui_skin_notice_season'], 2026)

        cleared = config.save_ai_config({
            'ui_seasonal_skin': 'off',
            'ui_skin_dismissed_season': None,
            'ui_skin_notice_season': None,
        })
        self.assertEqual(cleared['ui_seasonal_skin'], 'off')
        self.assertIsNone(cleared['ui_skin_dismissed_season'])
        self.assertIsNone(cleared['ui_skin_notice_season'])

    def test_settings_page_seasonal_controls_round_trip_and_signals(self):
        cfg = config.load_ai_config()
        page = ApiConfigPage(cfg)
        self.addCleanup(destroy_widget, page)

        self.assertEqual(page._seasonal_skin.currentData(), 'auto')
        self.assertTrue(page._snowfall.isChecked())
        self.assertEqual(page.values()['ui_seasonal_skin'], 'auto')
        self.assertTrue(page.values()['ui_snowfall'])

        skin_signals = []
        snow_signals = []
        page.seasonal_skin_changed.connect(skin_signals.append)
        page.snowfall_toggled.connect(snow_signals.append)

        page._seasonal_skin.setCurrentIndex(page._seasonal_skin.findData('on'))
        self.assertEqual(skin_signals, ['on'])
        self.assertEqual(active_skin(), CHRISTMAS_SKIN)
        self.assertEqual(page.values()['ui_seasonal_skin'], 'on')

        page._snowfall.setChecked(False)
        self.assertEqual(snow_signals, [False])
        self.assertFalse(page.values()['ui_snowfall'])

        saved = config.save_ai_config(page.values())
        reloaded = ApiConfigPage(saved)
        self.addCleanup(destroy_widget, reloaded)
        self.assertEqual(reloaded._seasonal_skin.currentData(), 'on')
        self.assertFalse(reloaded._snowfall.isChecked())

        # External control mode suppresses direct set_skin while still emitting the signal.
        apply_theme(self.app, 'light', skin='')
        reloaded.set_external_skin_control(True)
        external_signals = []
        reloaded.seasonal_skin_changed.connect(external_signals.append)
        reloaded._seasonal_skin.setCurrentIndex(reloaded._seasonal_skin.findData('off'))
        self.assertEqual(external_signals, ['off'])
        self.assertEqual(active_skin(), '')

    def test_trilingual_christmas_strings_exist_without_clobbering_dialog_close(self):
        en = load_ui_catalog('en')
        ja = load_ui_catalog('ja')
        self.assertEqual(en['关闭'], 'Close')
        self.assertEqual(ja['关闭'], '閉じる')
        self.assertEqual(en['seasonal_skin.off'], 'Off')
        self.assertEqual(ja['seasonal_skin.off'], 'オフ')

        expected_keys = (
            '节日皮肤',
            '自动（12 月 20 日 – 30 日）',
            '始终开启',
            '雪夜特刊',
            '只改变界面装饰，不改漫画像素与导出结果。',
            '氛围飘雪',
            '在空白处飘雪（减少动效开启时自动停止）',
            '暂停飘雪',
            '雪夜特刊已换上 · 12 月 20 日 – 30 日限定',
            '好的',
            '换回原样',
            '雪夜特刊已收起，明年见',
            '圣诞快乐！',
            '每一页译稿，都是寄给另一种语言读者的礼物。',
        )
        for key in expected_keys:
            self.assertIn(key, en)
            self.assertIn(key, ja)

        for lang, expected_off in (('zh-CN', '关闭'), ('en', 'Off'), ('ja', 'オフ')):
            set_ui_language(lang)
            page = ApiConfigPage(config.load_ai_config())
            self.addCleanup(destroy_widget, page)
            off_idx = page._seasonal_skin.findData('off')
            self.assertEqual(page._seasonal_skin.itemText(off_idx), expected_off)
            self.assertEqual(tr('雪夜特刊'), {'zh-CN': '雪夜特刊', 'en': 'Snowy Night Special', 'ja': '聖夜特別号'}[lang])


if __name__ == '__main__':
    unittest.main()
