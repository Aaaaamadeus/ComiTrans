from __future__ import annotations

import os
from pathlib import Path
import re
import time
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QEvent, QPoint, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QFontMetricsF, QImage, QPainter, QRegion
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from comic_translate_desktop.i18n import set_ui_language, tr
from comic_translate_desktop.ui.festive import (
    BrandOrnament,
    CelebrationOverlay,
    GarlandStrip,
    SnowfallOverlay,
    attach_brand_ornament,
    festive_bulb_colors,
    festive_seed,
    is_festive_frozen,
    set_festive_freeze,
)
from comic_translate_desktop.ui.halftone import (
    DOT_COLOR,
    draw_corner_tones,
    draw_tone,
    halftone_svg,
)
from comic_translate_desktop.ui.motion import (
    MonochromeShimmerBar,
    SlidingNavUnderline,
    install_list_motion,
    install_material_motion,
    install_tab_motion,
    pulse_color,
    set_pulse,
    set_reduced_motion,
)
from comic_translate_desktop.ui.seasonal import SeasonalNoticeCard
from comic_translate_desktop.ui.theme import (
    apply_theme,
    brand_font,
    theme,
)
from tests.qt_utils import destroy_widget


def _render_transparent(widget: QWidget) -> QImage:
    size = widget.size()
    img = QImage(max(1, size.width()), max(1, size.height()), QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    painter = QPainter(img)
    widget.render(painter, QPoint(0, 0), QRegion(), QWidget.RenderFlag.DrawChildren)
    painter.end()
    return img


def _count_opaque_pixels(img: QImage, rect: QRect | None = None) -> int:
    bounds = img.rect() if rect is None else img.rect().intersected(rect)
    count = 0
    for y in range(bounds.top(), bounds.bottom() + 1):
        for x in range(bounds.left(), bounds.right() + 1):
            if img.pixelColor(x, y).alpha() > 0:
                count += 1
    return count


def _has_color_near(img: QImage, target: QColor, *, tolerance: int = 36, rect: QRect | None = None) -> bool:
    bounds = img.rect() if rect is None else img.rect().intersected(rect)
    tr_, tg_, tb_ = target.red(), target.green(), target.blue()
    for y in range(bounds.top(), bounds.bottom() + 1):
        for x in range(bounds.left(), bounds.right() + 1):
            c = img.pixelColor(x, y)
            if c.alpha() < 20:
                continue
            if (
                abs(c.red() - tr_) <= tolerance
                and abs(c.green() - tg_) <= tolerance
                and abs(c.blue() - tb_) <= tolerance
            ):
                return True
    return False


class FestiveFxTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        set_festive_freeze(False)
        set_reduced_motion(False)
        set_ui_language('zh-CN')
        apply_theme(self.app, 'light', skin='')
        self.addCleanup(self._reset_env)

    def _reset_env(self):
        set_festive_freeze(False)
        set_reduced_motion(False)
        set_ui_language('zh-CN')
        apply_theme(self.app, 'light', skin='')

    def test_zero_hardcoded_hex_colors_in_owned_modules(self):
        ui_dir = Path(__file__).resolve().parents[1] / 'comic_translate_desktop' / 'ui'
        hex_re = re.compile(r'#[0-9a-fA-F]{3,8}\b')
        rgb_re = re.compile(r'QColor\(\s*\d+\s*,\s*\d+\s*,\s*\d+')
        for filename in ('festive.py', 'halftone.py', 'motion.py', 'seasonal.py'):
            src = (ui_dir / filename).read_text(encoding='utf-8')
            self.assertEqual(hex_re.findall(src), [], f'Hardcoded hex color found in {filename}')
            self.assertEqual(rgb_re.findall(src), [], f'Hardcoded RGB tuple found in {filename}')

    def test_all_festive_overlays_are_mouse_transparent_nofocus_and_idle_in_base_theme(self):
        for mode in ('light', 'dark'):
            with self.subTest(mode=mode):
                apply_theme(self.app, mode, skin='')
                host = QWidget()
                host.resize(1024, 600)
                layout = QVBoxLayout(host)
                wordmark = QLabel('ComiTrans', host)
                wordmark.setFont(brand_font(40))
                garland = GarlandStrip(host)
                layout.addWidget(wordmark)
                layout.addWidget(garland)
                ornament = attach_brand_ornament(wordmark)
                snow = SnowfallOverlay(host)
                celebration = CelebrationOverlay(host)
                self.addCleanup(destroy_widget, host)
                host.show()
                QApplication.processEvents()

                # Trigger actions that would start timers in Christmas mode.
                QApplication.sendEvent(host, QEvent(QEvent.WindowDeactivate))
                snow.pause_briefly(120)
                self.assertFalse(celebration.trigger())
                self.assertFalse(celebration.isVisible())
                QApplication.processEvents()

                for overlay in (garland, ornament, snow, celebration):
                    self.assertTrue(overlay.testAttribute(Qt.WA_TransparentForMouseEvents), type(overlay).__name__)
                    self.assertEqual(overlay.focusPolicy(), Qt.NoFocus, type(overlay).__name__)
                    self.assertEqual(overlay.active_timer_count(), 0, type(overlay).__name__)
                    rendered = _render_transparent(overlay)
                    self.assertEqual(_count_opaque_pixels(rendered), 0, type(overlay).__name__)

    def test_garland_strip_geometry_colors_breathing_and_window_pause(self):
        apply_theme(self.app, 'dark', skin='christmas')
        host = QWidget()
        host.resize(1280, 120)
        garland = GarlandStrip(host)
        garland.setGeometry(0, 0, 1280, GarlandStrip.WIDE_HEIGHT)
        self.addCleanup(destroy_widget, host)
        host.show()
        QApplication.processEvents()

        self.assertEqual(GarlandStrip.WIDE_HEIGHT, 22)
        self.assertEqual(GarlandStrip.NARROW_HEIGHT, 14)
        self.assertEqual(garland.height(), GarlandStrip.WIDE_HEIGHT)
        self.assertIn(garland.swag_count(), range(3, 6))
        self.assertIn(garland.bulb_count(), range(14, 25))
        self.assertTrue(garland.uses_sag())
        self.assertIn(len(garland.breathing_indices()), (2, 3))
        self.assertEqual(len(festive_bulb_colors()), 4)
        self.assertTrue(garland._timer.isActive())

        # Wide renders lush evergreen pine boughs, bright bulbs, bows & gold ornaments in both light and dark.
        for mode in ('dark', 'light'):
            apply_theme(self.app, mode, skin='christmas')
            QApplication.processEvents()
            img = _render_transparent(garland)
            self.assertGreater(_count_opaque_pixels(img), 400)
            self.assertTrue(_has_color_near(img, QColor(theme()['pine']), tolerance=42))
            self.assertTrue(_has_color_near(img, QColor(theme()['accent']), tolerance=42))
            self.assertTrue(_has_color_near(img, QColor(theme()['candle']), tolerance=45))

        # Narrow widths (<960px) auto-switch to 14px height, reduce bulb count, and draw straight pine trim.
        wide_count = garland.bulb_count()
        garland.resize(820, GarlandStrip.WIDE_HEIGHT)
        QApplication.processEvents()
        self.assertEqual(garland.height(), GarlandStrip.NARROW_HEIGHT)
        self.assertFalse(garland.uses_sag())
        self.assertEqual(garland.swag_count(), 0)
        self.assertLess(garland.bulb_count(), wide_count)
        self.assertLess(garland.bulb_count(), 14)
        narrow_img = _render_transparent(garland)
        self.assertGreater(_count_opaque_pixels(narrow_img), 150)
        self.assertTrue(_has_color_near(narrow_img, QColor(theme()['pine']), tolerance=42))

        # Reduced-motion and freeze stop the breathing loop (static lit).
        set_reduced_motion(True)
        self.assertEqual(garland.active_timer_count(), 0)
        self.assertEqual(garland._bulb_brightness(garland.breathing_indices()[0], 1234.0), 1.0)
        set_reduced_motion(False)
        self.assertTrue(garland._timer.isActive())

        set_festive_freeze(True, seed=20261225)
        self.assertEqual(garland.active_timer_count(), 0)
        set_festive_freeze(False)
        self.assertTrue(garland._timer.isActive())

        # Window minimize pauses immediately; restore resumes.
        host.setWindowState(host.windowState() | Qt.WindowMinimized)
        QApplication.sendEvent(host, QEvent(QEvent.WindowStateChange))
        self.assertFalse(garland._timer.isActive())
        host.setWindowState(host.windowState() & ~Qt.WindowMinimized)
        QApplication.sendEvent(host, QEvent(QEvent.WindowStateChange))
        QApplication.processEvents()
        self.assertTrue(garland._timer.isActive())

        # Window unfocused timeout pauses looping timer; WindowActivate resumes.
        garland.set_unfocused_pause_ms(30)
        QApplication.sendEvent(host, QEvent(QEvent.WindowDeactivate))
        self.assertTrue(garland._unfocus_timer.isActive())
        QTest.qWait(80)
        self.assertFalse(garland._timer.isActive())
        QApplication.sendEvent(host, QEvent(QEvent.WindowActivate))
        self.assertTrue(garland._timer.isActive())

        # Turning Christmas skin off stops all timers.
        apply_theme(self.app, 'light', skin='')
        self.assertEqual(garland.active_timer_count(), 0)

    def test_brand_ornament_locates_i_dot_and_respects_reduced_motion_and_freeze(self):
        apply_theme(self.app, 'light', skin='christmas')
        host = QWidget()
        host.resize(400, 120)
        # Attach before reparenting into host layout (matches MainWindow._build_ui order).
        label = QLabel('ComiTrans')
        label.setFont(brand_font(40))
        label.setContentsMargins(0, 0, 12, 0)
        ornament = attach_brand_ornament(label)
        self.assertIs(attach_brand_ornament(label), ornament)
        label.setParent(host)
        label.adjustSize()
        label.move(20, 14)
        self.addCleanup(destroy_widget, host)
        host.show()
        QApplication.processEvents()

        # Reparented to host so tilted Santa hat can expand cleanly without clipping off the window.
        self.assertIs(ornament.parentWidget(), host)
        self.assertTrue(host.rect().contains(ornament.geometry()))
        self.assertLess(ornament.y(), label.y())

        offset = ornament.target_offset()
        center = ornament.star_center()
        self.assertIsNotNone(center)
        center_in_label = center - offset
        fm = QFontMetricsF(label.font())
        self.assertGreater(center_in_label.x(), fm.horizontalAdvance('Com'))
        self.assertLess(center_in_label.x(), fm.horizontalAdvance('Comi') + 4.0)
        self.assertGreater(center_in_label.y(), 0.0)
        self.assertLess(center_in_label.y(), label.height())

        # Tilted Santa hat rect perched neatly on the top-left crown of 'C' within overlay bounds.
        hat = ornament.hat_rect()
        self.assertIsNotNone(hat)
        self.assertTrue(QRectF(ornament.rect()).contains(hat))
        self.assertGreaterEqual(hat.width(), 18.0)
        self.assertLess(hat.center().x() - offset.x(), fm.horizontalAdvance('Co'))

        # Sparkle cooldown timer active in normal Christmas mode, stops in reduced_motion/freeze.
        self.assertGreater(ornament.active_timer_count(), 0)
        set_reduced_motion(True)
        self.assertEqual(ornament.active_timer_count(), 0)
        set_reduced_motion(False)
        self.assertGreater(ornament.active_timer_count(), 0)
        set_festive_freeze(True, seed=20261225)
        self.assertEqual(ornament.active_timer_count(), 0)

        # Renders BOTH crimson Santa hat on 'C' and candle-gold star on 'i' in light & dark Christmas.
        for mode in ('light', 'dark'):
            apply_theme(self.app, mode, skin='christmas')
            QApplication.processEvents()
            img = _render_transparent(ornament)
            self.assertTrue(_has_color_near(img, QColor(theme()['candle']), tolerance=42))
            self.assertTrue(_has_color_near(img, QColor(theme()['accent']), tolerance=42, rect=hat.toAlignedRect()))

        apply_theme(self.app, 'light', skin='')
        self.assertEqual(ornament.active_timer_count(), 0)

    def test_snowfall_exclusion_zones_freeze_determinism_and_controls(self):
        apply_theme(self.app, 'dark', skin='christmas')
        host = QWidget()
        host.resize(800, 520)

        canvas_box = QWidget(host)
        canvas_box.setGeometry(20, 20, 260, 220)
        line_edit = QLineEdit(host)
        line_edit.setGeometry(320, 30, 180, 34)
        plain_edit = QPlainTextEdit(host)
        plain_edit.setGeometry(320, 90, 180, 90)
        text_edit = QTextEdit(host)
        text_edit.setGeometry(320, 200, 180, 90)

        snow = SnowfallOverlay(host)
        snow.register_exclusion_widget(canvas_box)
        provider_rect = QRect(540, 30, 200, 160)
        snow.register_exclusion_rect_provider('manga_page', lambda: provider_rect)
        self.addCleanup(destroy_widget, host)
        host.show()
        QApplication.processEvents()

        self.assertEqual(SnowfallOverlay.MAX_PARTICLES, 84)
        self.assertEqual(len(snow._particles), SnowfallOverlay.MAX_PARTICLES)
        self.assertEqual({p.layer for p in snow._particles}, {0, 1, 2})
        near_flakes = [p for p in snow._particles if p.layer == 2]
        self.assertTrue(near_flakes)
        self.assertTrue(all(3.0 <= p.radius <= 4.5 for p in near_flakes))
        self.assertTrue(snow._timer.isActive())

        # Exclusion checks: registered widget, rect provider, QLineEdit, QPlainTextEdit, QTextEdit.
        self.assertTrue(snow.is_point_excluded(canvas_box.geometry().center()))
        self.assertTrue(snow.is_point_excluded(provider_rect.center().x(), provider_rect.center().y()))
        self.assertTrue(snow.is_point_excluded(line_edit.geometry().center()))
        self.assertTrue(snow.is_point_excluded(plain_edit.geometry().center()))
        self.assertTrue(snow.is_point_excluded(text_edit.geometry().center()))
        # Open empty area at bottom-left must NOT be excluded.
        self.assertFalse(snow.is_point_excluded(120, 420))

        # Visible popup QMenu is automatically excluded.
        menu = QMenu(host)
        menu.addAction('Item')
        menu.popup(host.mapToGlobal(QPoint(80, 360)))
        QApplication.processEvents()
        menu_center = host.mapFromGlobal(menu.mapToGlobal(menu.rect().center()))
        self.assertTrue(snow.is_point_excluded(menu_center))
        menu.close()
        QApplication.processEvents()

        # Frozen deterministic seed: zero active timers, reproducible positions, zero pixels in exclusions.
        set_festive_freeze(True, seed=20261225)
        self.assertTrue(is_festive_frozen())
        self.assertEqual(festive_seed(), 20261225)
        self.assertEqual(snow.active_timer_count(), 0)
        pos_first = snow.particle_positions()

        snow2 = SnowfallOverlay(host)
        snow2.setGeometry(host.rect())
        self.assertEqual(pos_first, snow2.particle_positions())

        rendered = _render_transparent(snow)
        for excluded in (
            canvas_box.geometry(),
            provider_rect,
            line_edit.geometry(),
            plain_edit.geometry(),
            text_edit.geometry(),
        ):
            self.assertEqual(_count_opaque_pixels(rendered, excluded), 0)
        # Snow renders visibly outside excluded regions.
        self.assertGreater(_count_opaque_pixels(rendered), 20)

        # Unregistering widget & provider lifts exclusions.
        snow.unregister_exclusion_widget(canvas_box)
        snow.unregister_exclusion_rect_provider('manga_page')
        self.assertFalse(snow.is_point_excluded(canvas_box.geometry().center()))
        self.assertFalse(snow.is_point_excluded(provider_rect.center()))

        # Controls: session pause, disable, brief pause, reduced motion.
        set_festive_freeze(False)
        self.assertTrue(snow._timer.isActive())

        snow.pause_briefly(50)
        self.assertFalse(snow._timer.isActive())
        QTest.qWait(95)
        self.assertTrue(snow._timer.isActive())

        snow.set_session_paused(True)
        self.assertTrue(snow.is_session_paused())
        self.assertEqual(snow.active_timer_count(), 0)
        self.assertEqual(_count_opaque_pixels(_render_transparent(snow)), 0)
        snow.set_session_paused(False)
        self.assertTrue(snow._timer.isActive())

        snow.set_enabled(False)
        self.assertEqual(snow.active_timer_count(), 0)
        snow.set_enabled(True)
        self.assertTrue(snow._timer.isActive())

        set_reduced_motion(True)
        self.assertEqual(snow.active_timer_count(), 0)
        self.assertEqual(_count_opaque_pixels(_render_transparent(snow)), 0)
        set_reduced_motion(False)
        self.assertTrue(snow._timer.isActive())

        # Window minimize and unfocused pause stop snowfall timer; restore/activate resumes.
        host.setWindowState(host.windowState() | Qt.WindowMinimized)
        QApplication.sendEvent(host, QEvent(QEvent.WindowStateChange))
        self.assertFalse(snow._timer.isActive())
        host.setWindowState(host.windowState() & ~Qt.WindowMinimized)
        QApplication.sendEvent(host, QEvent(QEvent.WindowStateChange))
        QApplication.processEvents()
        self.assertTrue(snow._timer.isActive())

        snow.set_unfocused_pause_ms(30)
        QApplication.sendEvent(host, QEvent(QEvent.WindowDeactivate))
        QTest.qWait(80)
        self.assertFalse(snow._timer.isActive())
        QApplication.sendEvent(host, QEvent(QEvent.WindowActivate))
        self.assertTrue(snow._timer.isActive())

        # Light Christmas snowfall blends ice + snow for clear visibility on warm paper/workspace.
        apply_theme(self.app, 'light', skin='christmas')
        set_festive_freeze(True, seed=20261225)
        light_snow_img = _render_transparent(snow)
        self.assertGreater(_count_opaque_pixels(light_snow_img), 120)
        self.assertTrue(_has_color_near(light_snow_img, QColor(theme()['snow']), tolerance=40))
        self.assertTrue(_has_color_near(light_snow_img, QColor(theme()['ice']), tolerance=45))

        # Single-frame paint performance check (average well below budget).
        target_img = QImage(host.size(), QImage.Format_ARGB32_Premultiplied)
        target_img.fill(Qt.transparent)
        t0 = time.perf_counter()
        for _ in range(10):
            painter = QPainter(target_img)
            snow.render(painter, QPoint(0, 0), QRegion(), QWidget.RenderFlag.DrawChildren)
            painter.end()
        avg_ms = (time.perf_counter() - t0) * 100.0
        self.assertLess(avg_ms, 25.0)

    def test_celebration_overlay_burst_bubble_non_overlap_and_reduced_motion(self):
        apply_theme(self.app, 'light', skin='christmas')
        host = QWidget()
        host.resize(1024, 680)
        celebration = CelebrationOverlay(host)
        self.addCleanup(destroy_widget, host)
        host.show()
        QApplication.processEvents()

        self.assertLessEqual(CelebrationOverlay.CONFETTI_DURATION_MS, 700)
        self.assertEqual(CelebrationOverlay.BUBBLE_HOLD_MS, 3000)
        self.assertEqual(CelebrationOverlay.BUBBLE_REDUCED_HOLD_MS, 2000)

        # Anchor near topbar start button; bubble must not obstruct it.
        start_btn_rect = QRect(760, 74, 140, 36)
        self.assertTrue(celebration.trigger(anchor_rect=start_btn_rect))
        self.assertTrue(celebration.isVisible())
        self.assertEqual(len(celebration.particles), 42)
        self.assertEqual({dot.shape for dot in celebration.particles}, {'dot', 'snowflake', 'star'})
        self.assertFalse(celebration.bubble_rect().toAlignedRect().intersects(start_btn_rect))
        self.assertTrue(celebration._frame_timer.isActive())

        # Verify trilingual texts resolve cleanly.
        for lang, expected_head in (
            ('zh-CN', '圣诞快乐！'),
            ('en', 'Merry Christmas!'),
            ('ja', 'メリークリスマス！'),
        ):
            set_ui_language(lang)
            self.assertEqual(celebration.headline_text(), expected_head)
            self.assertEqual(celebration.subtitle_text(), tr('每一页译稿，都是寄给另一种语言读者的礼物。'))
        set_ui_language('zh-CN')

        # Frozen snapshot renders deterministically with zero active timers, Santa hat & holly in light & dark.
        set_festive_freeze(True, seed=20261225)
        for mode in ('light', 'dark'):
            with self.subTest(celebration_mode=mode):
                apply_theme(self.app, mode, skin='christmas')
                self.assertTrue(celebration.trigger(anchor_rect=start_btn_rect))
                self.assertEqual(celebration.active_timer_count(), 0)
                snap = _render_transparent(celebration)
                self.assertGreater(_count_opaque_pixels(snap), 100)
                self.assertTrue(_has_color_near(snap, QColor(theme()['accentLine']), tolerance=36))
                bubble = celebration.bubble_rect()
                hat_zone = QRect(int(bubble.left() - 12), int(bubble.top() - 20), 38, 36)
                holly_zone = QRect(int(bubble.right() - 26), int(bubble.bottom() - 22), 36, 34)
                self.assertTrue(_has_color_near(snap, QColor(theme()['accent']), tolerance=42, rect=hat_zone))
                self.assertTrue(_has_color_near(snap, QColor(theme()['pine']), tolerance=45, rect=holly_zone))
        set_festive_freeze(False)
        apply_theme(self.app, 'light', skin='christmas')

        # Reduced-motion skips confetti, shows static bubble with zero frame timers.
        set_reduced_motion(True)
        self.assertTrue(celebration.trigger(anchor_rect=start_btn_rect))
        self.assertEqual(len(celebration.particles), 0)
        self.assertFalse(celebration._frame_timer.isActive())
        self.assertTrue(celebration._hold_timer.isActive())
        self.assertGreater(_count_opaque_pixels(_render_transparent(celebration)), 100)

        # Switching off Christmas skin dismisses cleanly with zero active timers.
        apply_theme(self.app, 'light', skin='')
        self.assertFalse(celebration.isVisible())
        self.assertEqual(celebration.active_timer_count(), 0)

    def test_halftone_snow_profile_tapers_downward_and_keeps_base_invariant(self):
        # Base theme invariance: default profile='section', dot_color=DOT_COLOR, multiply blend.
        apply_theme(self.app, 'light', skin='')
        base_default = halftone_svg(160, 48)
        base_explicit = halftone_svg(160, 48, profile='section', dot_color=DOT_COLOR)
        self.assertEqual(base_default, base_explicit)
        self.assertIn(f'fill="{DOT_COLOR}"'.encode('utf-8'), base_default)
        self.assertIn(b'mix-blend-mode: multiply', base_default)

        # Christmas skin: profile=None auto-selects snow eave using theme()['snow'].
        circle_re = re.compile(r'<circle cx="([\d.]+)" cy="([\d.]+)" r="([\d.]+)"/>')
        for mode in ('light', 'dark'):
            with self.subTest(mode=mode):
                apply_theme(self.app, mode, skin='christmas')
                snow_auto = halftone_svg(180, 56)
                snow_explicit = halftone_svg(180, 56, profile='snow')
                self.assertEqual(snow_auto, snow_explicit)
                expected_snow = theme()['snow']
                self.assertIn(f'fill="{expected_snow}"'.encode('utf-8'), snow_auto)

                circles = [
                    (float(cx), float(cy), float(r))
                    for cx, cy, r in circle_re.findall(snow_auto.decode('utf-8'))
                ]
                self.assertGreater(len(circles), 20)
                top_radii = [r for _, cy, r in circles if cy < 18.0]
                bottom_radii = [r for _, cy, r in circles if cy > 38.0]
                self.assertTrue(top_radii and bottom_radii)
                self.assertGreater(sum(top_radii) / len(top_radii), sum(bottom_radii) / len(bottom_radii))

        # draw_corner_tones uses theme()['snow'] in Christmas skin and keeps base unchanged.
        bounds = QRectF(0, 0, 520, 320)
        apply_theme(self.app, 'light', skin='')
        base_img = QImage(520, 320, QImage.Format_ARGB32_Premultiplied)
        base_img.fill(Qt.transparent)
        p = QPainter(base_img)
        draw_corner_tones(p, bounds)
        p.end()

        apply_theme(self.app, 'light', skin='christmas')
        xmas_img = QImage(520, 320, QImage.Format_ARGB32_Premultiplied)
        xmas_img.fill(Qt.transparent)
        p = QPainter(xmas_img)
        draw_corner_tones(p, bounds)
        p.end()
        self.assertGreater(_count_opaque_pixels(base_img), 0)
        self.assertGreater(_count_opaque_pixels(xmas_img), 0)
        self.assertTrue(_has_color_near(xmas_img, QColor(theme()['snow']), tolerance=24))
        self.assertFalse(_has_color_near(base_img, QColor(theme()['snow']), tolerance=24))

        # draw_tone renders cleanly for explicit profile='snow'.
        tone_img = QImage(160, 40, QImage.Format_ARGB32_Premultiplied)
        tone_img.fill(Qt.transparent)
        p = QPainter(tone_img)
        draw_tone(p, QRectF(0, 0, 160, 40), profile='snow')
        p.end()
        self.assertGreater(_count_opaque_pixels(tone_img), 0)

    def test_motion_christmas_ribbons_fold_candy_cane_and_candle_pulse(self):
        install_material_motion(self.app)
        apply_theme(self.app, 'light', skin='christmas')

        host = QWidget()
        layout = QVBoxLayout(host)

        nav_row = QWidget(host)
        nav_layout = QHBoxLayout(nav_row)
        b1 = QPushButton('01 Auto', nav_row)
        b2 = QPushButton('02 Editor', nav_row)
        grp = QButtonGroup(nav_row)
        for b in (b1, b2):
            b.setCheckable(True)
            b.setProperty('role', 'nav')
            grp.addButton(b)
            nav_layout.addWidget(b)
        b1.setChecked(True)
        nav_underline = SlidingNavUnderline(nav_row, [b1, b2])
        layout.addWidget(nav_row)

        tabs = QTabWidget(host)
        tabs.addTab(QWidget(), 'A')
        tabs.addTab(QWidget(), 'B')
        tab_ind = install_tab_motion(tabs)
        layout.addWidget(tabs)

        lst = QListWidget(host)
        lst.addItems(['page1', 'page2'])
        lst.setCurrentRow(0)
        rail = install_list_motion(lst)
        layout.addWidget(lst)

        primary_btn = QPushButton('Start', host)
        primary_btn.setProperty('role', 'primary')
        primary_btn.setFixedSize(120, 36)
        layout.addWidget(primary_btn)

        bar = MonochromeShimmerBar(host)
        bar.setRange(0, 0)
        bar.setFixedSize(180, 8)
        layout.addWidget(bar)

        dot = QLabel(host)
        dot.setFixedSize(10, 10)
        layout.addWidget(dot)

        self.addCleanup(destroy_widget, host)
        host.resize(480, 420)
        host.show()
        QApplication.processEvents()

        # Nav underline, tab indicator, list rail, fold, candy-cane, and candle pulse in BOTH light & dark Christmas.
        for mode in ('light', 'dark'):
            with self.subTest(motion_mode=mode):
                apply_theme(self.app, mode, skin='christmas')
                QApplication.processEvents()
                accent_line = QColor(theme()['accentLine'])
                self.assertTrue(_has_color_near(_render_transparent(nav_underline), accent_line, tolerance=30))
                self.assertTrue(_has_color_near(_render_transparent(tab_ind), accent_line, tolerance=30))
                self.assertTrue(_has_color_near(_render_transparent(rail), accent_line, tolerance=30))

                fold_ov = getattr(primary_btn, '_motion_ripple_overlay', None)
                self.assertIsNotNone(fold_ov)
                self.assertTrue(fold_ov.testAttribute(Qt.WA_TransparentForMouseEvents))
                self.assertEqual(fold_ov.focusPolicy(), Qt.NoFocus)
                hat_img = _render_transparent(fold_ov)
                self.assertGreater(_count_opaque_pixels(hat_img, QRect(0, 0, 22, 22)), 60)
                self.assertTrue(_has_color_near(hat_img, QColor(theme()['accent']), tolerance=42, rect=QRect(0, 0, 22, 22)))

                self.assertTrue(bar.is_stripe_mode())
                self.assertTrue(bar._timer.isActive())
                bar_img = _render_transparent(bar)
                self.assertTrue(_has_color_near(bar_img, QColor(theme()['accent']), tolerance=30))
                self.assertTrue(_has_color_near(bar_img, QColor(theme()['accentInk']), tolerance=30))

                self.assertEqual(pulse_color(), QColor(theme()['candle']))
                set_pulse(dot, True)
                candle_ov = getattr(dot, '_motion_candle_overlay', None)
                self.assertIsNotNone(candle_ov)
                self.assertTrue(candle_ov.testAttribute(Qt.WA_TransparentForMouseEvents))
                self.assertEqual(candle_ov.focusPolicy(), Qt.NoFocus)
                self.assertTrue(_has_color_near(_render_transparent(candle_ov), QColor(theme()['candle']), tolerance=42))

        # Freeze & reduced_motion stop candy-cane timer while keeping static stripes visible.
        set_festive_freeze(True, seed=20261225)
        self.assertFalse(bar._timer.isActive())
        self.assertTrue(_has_color_near(_render_transparent(bar), QColor(theme()['accent']), tolerance=30))
        set_festive_freeze(False)
        self.assertTrue(bar._timer.isActive())

        set_reduced_motion(True)
        self.assertFalse(bar._timer.isActive())
        set_reduced_motion(False)

        # Explicit stripe override works independently of skin.
        bar.set_stripe_mode(False)
        self.assertFalse(bar.is_stripe_mode())
        bar.set_stripe_mode(None)
        self.assertTrue(bar.is_stripe_mode())

        # Switching back to base theme disables stripe mode, primary fold, and candle pulse overlay.
        apply_theme(self.app, 'light', skin='')
        QApplication.processEvents()
        self.assertFalse(bar.is_stripe_mode())
        self.assertEqual(_count_opaque_pixels(_render_transparent(fold_ov)), 0)
        self.assertEqual(pulse_color(), QColor(theme()['ink']))
        self.assertIsNone(getattr(dot, '_motion_candle_overlay', None))
        set_pulse(dot, False)

    def test_seasonal_notice_card_renders_santa_hat_and_holly_without_blocking_clicks(self):
        host = QWidget()
        host.resize(520, 320)
        card = SeasonalNoticeCard(host)
        self.addCleanup(destroy_widget, host)
        host.show()

        for mode in ('light', 'dark'):
            with self.subTest(mode=mode):
                apply_theme(self.app, mode, skin='christmas')
                card.show_activation(timeout_ms=60_000)
                QApplication.processEvents()
                ov = card._decor_overlay
                self.assertTrue(ov.testAttribute(Qt.WA_TransparentForMouseEvents))
                self.assertEqual(ov.focusPolicy(), Qt.NoFocus)
                img = _render_transparent(ov)
                self.assertTrue(_has_color_near(img, QColor(theme()['accent']), tolerance=42, rect=QRect(0, 0, 32, 28)))
                self.assertTrue(
                    _has_color_near(
                        img,
                        QColor(theme()['pine']),
                        tolerance=45,
                        rect=QRect(max(0, card.width() - 28), 0, 28, 28),
                    )
                )
        accepted = []
        card.accepted.connect(lambda: accepted.append(True))
        card.ok_button.click()
        self.assertEqual(accepted, [True])


if __name__ == '__main__':
    unittest.main()
