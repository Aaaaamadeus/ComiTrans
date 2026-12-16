from __future__ import annotations

import ctypes
import os
from pathlib import Path
import re
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QListWidget, QListWidgetItem, QWidget

from comic_translate_desktop.ui import halftone, manga_components, window_chrome
from comic_translate_desktop.ui.language_dialog import InterfaceLanguageDialog
from comic_translate_desktop.ui.manga_components import (
    FestiveListOverlay,
    PanelHeading,
    StageFocus,
    attach_festive_list_overlay,
    draw_holly_sprig,
    draw_status_dot,
    status_indicator_spec,
)
from comic_translate_desktop.ui.preview import EmptyPreview, PageCanvas
from comic_translate_desktop.ui.motion import set_reduced_motion
from comic_translate_desktop.ui.star_prompt import (
    REPOSITORY_URL,
    STAR_PROMPT_IDLE_MS,
    STAR_PROMPT_PROBABILITY,
    StarPrompt,
    draw_christmas_star_tree,
)
from comic_translate_desktop.ui.step_panel import (
    CANCELLED,
    DONE,
    FAILED,
    PENDING,
    READY,
    RUNNING,
    SKIPPED,
    STAGE_ORDER,
    STATUS_TEXT,
    StepPanel,
    _XMAS_BLOOM_MS,
    _festive_bulb_colors,
    _stage_bulb_color,
)
from comic_translate_desktop.ui.theme import apply_theme, theme, theme_name
from tests.qt_utils import destroy_widget


def _image_has_color(image: QImage, target_hex: str, *, rect: QRectF | None = None, tolerance: int = 42) -> bool:
    target = QColor(target_hex)
    x0 = 0 if rect is None else max(0, int(rect.left()))
    y0 = 0 if rect is None else max(0, int(rect.top()))
    x1 = image.width() if rect is None else min(image.width(), int(rect.right()) + 1)
    y1 = image.height() if rect is None else min(image.height(), int(rect.bottom()) + 1)
    for y in range(y0, y1):
        for x in range(x0, x1):
            px = image.pixelColor(x, y)
            if px.alpha() < 20:
                continue
            if (
                abs(px.red() - target.red()) <= tolerance
                and abs(px.green() - target.green()) <= tolerance
                and abs(px.blue() - target.blue()) <= tolerance
            ):
                return True
    return False


def _image_differs_from_color(image: QImage, bg_hex: str, *, rect: QRectF | None = None, min_pixels: int = 4) -> bool:
    bg = QColor(bg_hex)
    x0 = 0 if rect is None else max(0, int(rect.left()))
    y0 = 0 if rect is None else max(0, int(rect.top()))
    x1 = image.width() if rect is None else min(image.width(), int(rect.right()) + 1)
    y1 = image.height() if rect is None else min(image.height(), int(rect.bottom()) + 1)
    changed = 0
    for y in range(y0, y1):
        for x in range(x0, x1):
            px = image.pixelColor(x, y)
            if (
                abs(px.red() - bg.red()) > 4
                or abs(px.green() - bg.green()) > 4
                or abs(px.blue() - bg.blue()) > 4
            ):
                changed += 1
                if changed >= min_pixels:
                    return True
    return False


class ChristmasComponentsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        set_reduced_motion(False)
        apply_theme(self.app, 'light', skin='')
        self.addCleanup(lambda: set_reduced_motion(False))
        self.addCleanup(lambda: apply_theme(self.app, 'light', skin=''))

    # ------------------------------------------------------------------
    # 1. PanelHeading, StageFocus, and status indicator helpers
    # ------------------------------------------------------------------

    def test_panel_heading_renders_holly_and_snow_halftone_in_christmas_and_keeps_base_unchanged(self):
        for mode in ('light', 'dark'):
            with self.subTest(mode=mode):
                apply_theme(self.app, mode, skin='')
                heading = PanelHeading('01', '漫画队列')
                heading.resize(340, 32)
                heading.show()
                self.addCleanup(destroy_widget, heading)
                self.app.processEvents()

                with patch.object(manga_components, 'draw_holly_sprig') as holly_mock, \
                     patch.object(manga_components, 'draw_snow_halftone') as snow_mock:
                    heading.grab()
                    holly_mock.assert_not_called()
                    snow_mock.assert_not_called()

                # Switch to Christmas skin: holly fallback draws pine leaves + accent berries,
                # and snow halftone strip draws cleanly on the right flank.
                apply_theme(self.app, mode, skin='christmas')
                self.app.processEvents()
                pal = theme()
                img = heading.grab().toImage()

                holly_x = heading._title.x() + heading._title.width() + 4
                holly_rect = QRectF(holly_x, (heading.height() - 18) / 2.0, 18, 18)
                self.assertTrue(_image_has_color(img, pal['pine'], rect=holly_rect, tolerance=50))
                self.assertTrue(_image_has_color(img, pal['accent'], rect=holly_rect, tolerance=55))

                strip_rect = QRectF(heading.width() - 90, 0, 88, heading.height() - 2)
                self.assertTrue(_image_differs_from_color(img, pal['paper'], rect=strip_rect))

                # Title geometry is never squeezed or clipped in sidebar or regular heading.
                self.assertGreaterEqual(heading._title.width(), heading._title.sizeHint().width())

    def test_panel_heading_uses_svg_holly_and_snow_profile_when_available(self):
        apply_theme(self.app, 'dark', skin='christmas')
        heading = PanelHeading('02', '检查结果')
        heading.resize(360, 32)
        heading.show()
        self.addCleanup(destroy_widget, heading)
        self.app.processEvents()

        # Verify SVG asset path is loaded when assets/ui/skins/christmas/icons/dark/holly.svg exists.
        with tempfile.TemporaryDirectory() as tmp:
            fake_assets = Path(tmp) / 'assets'
            holly_svg = fake_assets / 'ui' / 'skins' / 'christmas' / 'icons' / 'dark' / 'holly.svg'
            holly_svg.parent.mkdir(parents=True, exist_ok=True)
            holly_svg.write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24">'
                '<rect x="2" y="2" width="20" height="20" fill="#4DB37A"/></svg>',
                encoding='utf-8',
            )
            fake_icon_path = fake_assets / 'ComiTrans.ico'
            with patch('comic_translate_desktop.ui.theme.ICON_PATH', fake_icon_path):
                img = QImage(24, 24, QImage.Format_ARGB32_Premultiplied)
                img.fill(Qt.transparent)
                p = QPainter(img)
                draw_holly_sprig(p, QRectF(0, 0, 24, 24))
                p.end()
                self.assertTrue(_image_has_color(img, '#4DB37A', tolerance=10))

        # Verify draw_snow_halftone delegates to draw_tone(..., profile='snow') once halftone adds 'snow'.
        patched_profiles = {**halftone.PROFILES, 'snow': ((2.6, 0.5), (6.0, 10.0))}
        with patch.object(halftone, 'PROFILES', patched_profiles), \
             patch.object(manga_components, 'draw_tone') as draw_tone_mock:
            heading.grab()
            self.assertTrue(draw_tone_mock.called)
            self.assertEqual(draw_tone_mock.call_args.kwargs.get('profile'), 'snow')

    def test_panel_heading_companion_icons_are_deterministic_and_suppressed_on_diagnosis(self):
        self.assertEqual(PanelHeading('01', '漫画队列', sidebar=True).festive_companion_icon(), 'santa-hat')
        self.assertEqual(PanelHeading('02', '检查结果').festive_companion_icon(), 'bauble-bubble')
        self.assertEqual(PanelHeading('03', '详细日志').festive_companion_icon(), 'snowflake')
        self.assertEqual(PanelHeading('01', '页面', sidebar=True).festive_companion_icon(), 'star')
        h_custom_a = PanelHeading('04', '章节列表')
        h_custom_b = PanelHeading('04', '章节列表')
        self.assertEqual(h_custom_a.festive_companion_icon(), h_custom_b.festive_companion_icon())
        self.assertIn(h_custom_a.festive_companion_icon(), manga_components._HEADING_COMPANION_ICONS)

        # Diagnosis opt-out (no_festive_decor) suppresses holly, companion icon, and snow halftone.
        apply_theme(self.app, 'dark', skin='christmas')
        host = QWidget()
        host.setProperty('no_festive_decor', True)
        heading = PanelHeading('01', '漫画队列', host, sidebar=True)
        heading.setGeometry(0, 0, 320, 36)
        host.resize(320, 40)
        host.show()
        self.addCleanup(destroy_widget, host)
        self.app.processEvents()
        with patch.object(manga_components, 'draw_holly_sprig') as holly_mock, \
             patch.object(manga_components, 'draw_santa_hat') as hat_mock, \
             patch.object(manga_components, 'draw_snow_halftone') as snow_mock:
            heading.grab()
            holly_mock.assert_not_called()
            hat_mock.assert_not_called()
            snow_mock.assert_not_called()

    def test_step_panel_christmas_pine_wire_brass_socket_sparkles_and_running_santa_crown(self):
        for mode in ('light', 'dark'):
            with self.subTest(mode=mode):
                apply_theme(self.app, mode, skin='christmas')
                pal = theme()
                panel = StepPanel()
                panel.resize(960, 112)
                panel.show()
                self.addCleanup(destroy_widget, panel)

                panel.consume_event(dict(page_id='1:1', page_label='p1', stage='start', state='done', message='ok'))
                panel.consume_event(dict(page_id='1:1', page_label='p1', stage='detect', state='running', message='run'))
                self.app.processEvents()
                img = panel.grab().toImage()

                # Pine needle accents along wire between start and detect
                r_start = panel._node_rects['start']
                r_detect = panel._node_rects['detect']
                wire_gap = QRectF(r_start.right(), r_start.top(), r_detect.left() - r_start.right(), r_start.height())
                self.assertTrue(_image_has_color(img, pal['pine'], rect=wire_gap, tolerance=70))

                # Running node crowned with a miniature Santa hat on top-left shoulder
                crown_rect = QRectF(r_detect.left() - 4, r_detect.top() - 10, 18, 16)
                self.assertTrue(_image_has_color(img, pal['accent'], rect=crown_rect, tolerance=70))

                # Completed bulb shows candle gold socket/sparkle alongside its cycle color
                done_bulb = QRectF(r_start.left(), r_start.top() - 4, 28, r_start.height() + 8)
                self.assertTrue(_image_has_color(img, pal['candle'], rect=done_bulb, tolerance=75))

    def test_empty_preview_stage_swags_and_snowdrift_trees_in_christmas_and_clean_in_base(self):
        for mode in ('light', 'dark'):
            with self.subTest(mode=mode):
                apply_theme(self.app, mode, skin='')
                stage = EmptyPreview()
                stage.resize(860, 400)
                stage.show()
                self.addCleanup(destroy_widget, stage)
                self.app.processEvents()
                base_img = stage.grab().toImage()
                # Base monochrome mode has no crimson accent pixels in top-right or bottom-left flanks
                apply_theme(self.app, mode, skin='christmas')
                pal = theme()
                self.app.processEvents()
                xmas_img = stage.grab().toImage()

                self.assertFalse(_image_has_color(base_img, pal['accent'], rect=QRectF(0, 0, 180, 120), tolerance=35))
                # Top-left & top-right pine swags + holly + hanging ornaments
                self.assertTrue(_image_has_color(xmas_img, pal['pine'], rect=QRectF(0, 0, 180, 120), tolerance=65))
                self.assertTrue(_image_has_color(xmas_img, pal['accent'], rect=QRectF(0, 0, 180, 120), tolerance=65))
                self.assertTrue(_image_has_color(xmas_img, pal['pine'], rect=QRectF(680, 0, 180, 120), tolerance=65))
                self.assertTrue(_image_has_color(xmas_img, pal['candle'], rect=QRectF(680, 0, 180, 140), tolerance=75))
                # Bottom snowdrift + miniature Christmas trees on flanks
                self.assertTrue(_image_has_color(xmas_img, pal['pine'], rect=QRectF(0, 320, 160, 80), tolerance=65))
                self.assertTrue(_image_has_color(xmas_img, pal['pine'], rect=QRectF(700, 320, 160, 80), tolerance=65))

    def test_page_canvas_outer_margin_decor_respects_48px_threshold_and_never_touches_page_pixels(self):
        for mode in ('light', 'dark'):
            with self.subTest(mode=mode):
                apply_theme(self.app, mode, skin='christmas')
                pal = theme()
                canvas = PageCanvas()
                page_pix = QPixmap(200, 280)
                page_pix.fill(QColor(Qt.white))
                canvas.set_view(page_pix, 1.0, QSize(600, 400))
                canvas.show()
                self.addCleanup(destroy_widget, canvas)
                self.app.processEvents()

                shot = canvas.grab().toImage()
                page_rect = canvas.page_rect()
                # Margin is 200px (>= 48px): outer top corners draw pine + holly accents
                self.assertTrue(_image_has_color(shot, pal['pine'], rect=QRectF(0, 0, 90, 90), tolerance=65))
                self.assertTrue(_image_has_color(shot, pal['accent'], rect=QRectF(0, 0, 90, 90), tolerance=65))
                self.assertTrue(_image_has_color(shot, pal['pine'], rect=QRectF(510, 0, 90, 90), tolerance=65))

                # Manga page interior remains 100% pure untouched white
                inner = page_rect.adjusted(2, 2, -2, -2)
                for pt in (
                    inner.topLeft(),
                    inner.topRight(),
                    inner.bottomLeft(),
                    inner.bottomRight(),
                    inner.center(),
                ):
                    self.assertEqual(shot.pixelColor(int(pt.x()), int(pt.y())), QColor(Qt.white))

                # Shrink viewport so margin < 48px -> outer festive clusters stay hidden
                canvas.set_view(page_pix, 1.0, QSize(240, 320))
                self.app.processEvents()
                tight_shot = canvas.grab().toImage()
                self.assertFalse(_image_has_color(tight_shot, pal['pine'], rect=QRectF(0, 0, 40, 40), tolerance=45))
                self.assertFalse(_image_has_color(tight_shot, pal['accent'], rect=QRectF(0, 0, 40, 40), tolerance=45))

    def test_festive_list_overlay_vignette_space_threshold_and_selected_santa_hat(self):
        apply_theme(self.app, 'light', skin='christmas')
        pal = theme()
        lst = QListWidget()
        lst.resize(220, 320)
        overlay = attach_festive_list_overlay(lst, hat_corner='top-left')
        self.assertIsInstance(overlay, FestiveListOverlay)
        self.assertTrue(overlay.testAttribute(Qt.WA_TransparentForMouseEvents))
        self.assertEqual(overlay.focusPolicy(), Qt.NoFocus)

        item = QListWidgetItem('page01.png')
        item.setSizeHint(QSize(180, 88))
        lst.addItem(item)
        lst.setCurrentItem(item)
        lst.show()
        self.addCleanup(destroy_widget, lst)
        self.app.processEvents()

        # Ample empty space (>= 72px) renders vignette + selected item Santa hat
        v_rect = overlay.vignette_rect()
        h_rect = overlay.selected_hat_rect()
        self.assertIsNotNone(v_rect)
        self.assertIsNotNone(h_rect)
        shot = lst.viewport().grab().toImage()
        self.assertTrue(_image_has_color(shot, pal['pine'], rect=v_rect, tolerance=65))
        self.assertTrue(_image_has_color(shot, pal['accent'], rect=v_rect, tolerance=65))
        self.assertTrue(_image_has_color(shot, pal['accent'], rect=h_rect, tolerance=65))

        # Tight compact height (< 72px empty space below card) suppresses vignette cleanly
        lst.resize(220, 130)
        self.app.processEvents()
        self.assertIsNone(overlay.vignette_rect())

        # Base mode paints nothing
        apply_theme(self.app, 'light', skin='')
        lst.resize(220, 320)
        self.app.processEvents()
        base_shot = lst.viewport().grab().toImage()
        self.assertFalse(_image_has_color(base_shot, pal['pine'], rect=QRectF(0, 220, 220, 100), tolerance=35))

    def test_status_indicator_semantics_and_stage_focus_in_christmas_mode(self):
        for mode in ('light', 'dark'):
            with self.subTest(mode=mode):
                apply_theme(self.app, mode, skin='christmas')
                pal = theme()

                run_spec = status_indicator_spec('running', pal)
                self.assertEqual(run_spec['fill'], pal['candle'])
                self.assertFalse(run_spec['hollow'])

                ok_spec = status_indicator_spec('success', pal)
                self.assertEqual(ok_spec['fill'], pal['pine'])
                self.assertFalse(ok_spec['hollow'])

                err_spec = status_indicator_spec('error', pal)
                self.assertTrue(err_spec['hollow'])
                self.assertEqual(err_spec['stroke'], pal['accent'])
                self.assertEqual(err_spec['text'], pal['ink'])
                self.assertNotEqual(err_spec['text'], pal['accent'])

                # Verify rendered error dot is hollow (transparent center, accent ring).
                img = QImage(24, 24, QImage.Format_ARGB32_Premultiplied)
                img.fill(QColor(pal['paper']))
                p = QPainter(img)
                draw_status_dot(p, QPointF(12, 12), 5.0, 'error', palette=pal)
                p.end()
                self.assertEqual(img.pixelColor(12, 12), QColor(pal['paper']))
                self.assertTrue(_image_has_color(img, pal['accent'], tolerance=45))

                # StageFocus paints cleanly for running / success / error without crashing.
                focus = StageFocus()
                focus.resize(520, 32)
                focus.show()
                self.addCleanup(destroy_widget, focus)
                for num, title, detail, expected_state in (
                    ('02', '气泡检测 · 运行中', 'p1.png', 'running'),
                    ('07', '保存输出 · 完成', 'p1.png', 'success'),
                    ('×', 'AI 翻译 · 失败', 'API error', 'error'),
                ):
                    focus.set_stage(num, title, detail)
                    self.assertEqual(focus._state, expected_state)
                    self.app.processEvents()
                    shot = focus.grab().toImage()
                    self.assertGreater(shot.width(), 0)

    # ------------------------------------------------------------------
    # 2. StepPanel: 7-node string-lights across all 5 states (light/dark/base)
    # ------------------------------------------------------------------

    def test_step_panel_bulb_cycle_follows_theme_tokens_and_helper(self):
        for mode in ('light', 'dark'):
            with self.subTest(mode=mode):
                apply_theme(self.app, mode, skin='christmas')
                pal = theme()
                expected = [pal['accentLine'], pal['candle'], pal['pine'], pal.get('ice', pal['snow'])]
                self.assertEqual(_festive_bulb_colors(pal), expected)
                for idx, stage in enumerate(STAGE_ORDER):
                    self.assertEqual(_stage_bulb_color(stage, pal), QColor(expected[idx % 4]))

        # When theme.festive_bulb_colors is provided, StepPanel uses it directly.
        pal = theme()
        custom = [pal['accentLine'], pal['candle'], pal['pine'], pal['snow']]
        with patch('comic_translate_desktop.ui.step_panel._theme_mod.festive_bulb_colors',
                   return_value=custom, create=True) as helper_mock:
            self.assertEqual(_festive_bulb_colors(pal), custom)
            helper_mock.assert_called_once_with(pal)

    def test_step_panel_all_five_states_in_light_dark_christmas_and_base_mode(self):
        for skin in ('', 'christmas'):
            for mode in ('light', 'dark'):
                with self.subTest(skin=skin or 'base', mode=mode):
                    apply_theme(self.app, mode, skin=skin)
                    pal = theme()
                    panel = StepPanel()
                    panel.resize(960, 112)
                    panel.show()
                    self.addCleanup(destroy_widget, panel)

                    def ev(stage, state, msg='step'):
                        panel.consume_event(dict(
                            page_id='1:1', page_label='第 1 页',
                            stage=stage, state=state, message=msg,
                        ))

                    # Construct a state mix covering DONE, RUNNING, FAILED, SKIPPED, and PENDING.
                    ev('start', 'done')
                    ev('detect', 'done')
                    ev('ocr', 'done')
                    ev('translate', 'failed', '402 quota')
                    ev('inpaint', 'running')
                    # Leave typeset as PENDING; set save as SKIPPED on direct stage state to cover all 5 states.
                    panel._pages['1:1']['save'] = SKIPPED
                    panel._refresh()
                    self.app.processEvents()

                    views = panel._compute_stage_views()
                    self.assertEqual(views['start'].state, DONE)
                    self.assertEqual(views['detect'].state, DONE)
                    self.assertEqual(views['ocr'].state, DONE)
                    self.assertEqual(views['translate'].state, FAILED)
                    self.assertEqual(views['inpaint'].state, RUNNING)
                    self.assertEqual(views['typeset'].state, PENDING)
                    self.assertEqual(views['save'].state, SKIPPED)

                    # Failure semantics remain explicit text, never color-only.
                    self.assertEqual(panel._labels['translate'][1].text(), STATUS_TEXT[FAILED])
                    self.assertIn('失败', views['translate'].tooltip)

                    img = panel.grab().toImage()
                    if skin == 'christmas':
                        # Completed nodes glow in their assigned cycle colors.
                        for stage in ('start', 'detect', 'ocr'):
                            rect = panel._node_rects[stage]
                            bulb_area = QRectF(rect.left(), rect.top() - 4, 28, rect.height() + 8)
                            expected_hex = _stage_bulb_color(stage, pal).name()
                            self.assertTrue(
                                _image_has_color(img, expected_hex, rect=bulb_area, tolerance=65),
                                f'{stage} ({mode}) missing cycle bulb color {expected_hex}',
                            )
                        # Running node uses candle gold bulb.
                        in_rect = panel._node_rects['inpaint']
                        in_bulb = QRectF(in_rect.left(), in_rect.top() - 4, 28, in_rect.height() + 8)
                        self.assertTrue(_image_has_color(img, pal['candle'], rect=in_bulb, tolerance=65))
                        # Failed node uses accent hollow ring (hollow interior = paper, accent ring present).
                        tr_rect = panel._node_rects['translate']
                        tr_bulb = QRectF(tr_rect.left(), tr_rect.top(), 26, tr_rect.height())
                        self.assertTrue(_image_has_color(img, pal['accent'], rect=tr_bulb, tolerance=65))
                        glyph_cx = int(round(tr_rect.left() + 9.0 + 5.5))
                        glyph_cy = int(round(tr_rect.center().y()))
                        self.assertEqual(img.pixelColor(glyph_cx, glyph_cy), QColor(pal['paper']))
                        # Pending node draws dim socket (muted / ruleStrong).
                        ty_rect = panel._node_rects['typeset']
                        ty_bulb = QRectF(ty_rect.left(), ty_rect.top(), 26, ty_rect.height())
                        self.assertTrue(_image_has_color(img, pal['muted'], rect=ty_bulb, tolerance=40))
                        # Skipped node draws muted bulb + secondary dash.
                        sv_rect = panel._node_rects['save']
                        sv_bulb = QRectF(sv_rect.left(), sv_rect.top(), 26, sv_rect.height())
                        self.assertTrue(_image_has_color(img, pal['secondary'], rect=sv_bulb, tolerance=65))
                    else:
                        # Base mode keeps dark-filled running pill in light mode (zero regression).
                        if mode == 'light':
                            in_rect = panel._node_rects['inpaint']
                            px = img.pixelColor(int(in_rect.center().x()), int(in_rect.top() + 2))
                            self.assertLess(px.lightness(), 50)

                    # Compact mode also paints cleanly with zero errors across all states.
                    panel.set_compact(True)
                    self.app.processEvents()
                    self.assertEqual(panel.grab().height(), 66)

    def test_step_panel_christmas_bloom_and_reduce_motion_static_degradation(self):
        apply_theme(self.app, 'dark', skin='christmas')
        panel = StepPanel()
        panel.resize(860, 112)
        panel.show()
        self.addCleanup(destroy_widget, panel)

        # Running starts breathing timer when motion is allowed.
        panel.consume_event(dict(page_id='1:1', page_label='p1', stage='start', state='running', message='start'))
        self.assertTrue(panel._pulse_timer.isActive())

        # Transitioning to DONE starts the 280ms light-up bloom.
        before_ms = int(panel._pulse_clock.elapsed())
        panel.consume_event(dict(page_id='1:1', page_label='p1', stage='start', state='done', message='done'))
        self.assertIn('start', panel._done_flash_until)
        delta = panel._done_flash_until['start'] - before_ms
        self.assertGreaterEqual(delta, _XMAS_BLOOM_MS - 30)
        self.assertLessEqual(delta, _XMAS_BLOOM_MS + 100)

        # Reduce-motion stops pulse timer and suppresses bloom transitions cleanly.
        set_reduced_motion(True)
        panel.consume_event(dict(page_id='1:1', page_label='p1', stage='detect', state='running', message='detect'))
        self.assertFalse(panel._pulse_timer.isActive())
        panel.consume_event(dict(page_id='1:1', page_label='p1', stage='detect', state='done', message='done'))
        self.assertNotIn('detect', panel._done_flash_until)
        self.assertFalse(panel._pulse_timer.isActive())

        # State machine progress_fraction & fork-join gate are untouched by skin.
        self.assertAlmostEqual(panel.progress_fraction, 2 / 7)
        panel.consume_event(dict(page_id='1:1', page_label='p1', stage='ocr', state='done', message='ocr'))
        panel.consume_event(dict(page_id='1:1', page_label='p1', stage='inpaint', state='done', message='inpaint'))
        panel.consume_event(dict(page_id='1:1', page_label='p1', stage='typeset', state='done', message='typeset'))
        self.assertAlmostEqual(panel.progress_fraction, 4 / 7)

    # ------------------------------------------------------------------
    # 3. StarPrompt: tree-top star rendering & unchanged logic
    # ------------------------------------------------------------------

    def test_star_prompt_christmas_graphic_and_unchanged_behavior(self):
        self.assertEqual(STAR_PROMPT_PROBABILITY, 0.15)
        self.assertEqual(STAR_PROMPT_IDLE_MS, 8000)

        parent = QWidget()
        parent.resize(820, 480)
        parent.show()
        self.addCleanup(destroy_widget, parent)

        prompt = StarPrompt(parent)
        self.assertFalse(prompt._christmas_badge.isVisibleTo(prompt))
        self.assertTrue(prompt._badge_icon.isVisibleTo(prompt))

        for mode in ('light', 'dark'):
            with self.subTest(mode=mode):
                apply_theme(self.app, mode, skin='christmas')
                self.app.processEvents()
                pal = theme()

                self.assertTrue(prompt._christmas_badge.isVisibleTo(prompt))
                self.assertFalse(prompt._badge_icon.isVisibleTo(prompt))

                # Render the Christmas tree-top star badge and check all semantic colors.
                img = QImage(32, 32, QImage.Format_ARGB32_Premultiplied)
                img.fill(QColor(pal['muted']))
                p = QPainter(img)
                draw_christmas_star_tree(p, QRectF(2, 2, 28, 28), pal)
                p.end()

                star_band = QRectF(0, 0, 32, 13)
                tree_band = QRectF(0, 10, 32, 22)
                self.assertTrue(_image_has_color(img, pal['candle'], rect=star_band, tolerance=50))
                self.assertTrue(_image_has_color(img, pal['pine'], rect=tree_band, tolerance=50))
                self.assertTrue(_image_has_color(img, pal['accentLine'], rect=tree_band, tolerance=55))
                self.assertTrue(_image_has_color(img, pal.get('ice', pal['snow']), rect=tree_band, tolerance=60))

                # Prompt show / click action / dismiss remain intact in Christmas skin.
                with patch('comic_translate_desktop.ui.star_prompt.QDesktopServices.openUrl', return_value=True) as opened:
                    prompt.show_prompt()
                    self.assertTrue(prompt.isVisible())
                    prompt.grab()
                    prompt.star_button.click()
                    opened.assert_called_once()
                    self.assertEqual(opened.call_args.args[0].toString(), REPOSITORY_URL)
                    self.assertFalse(prompt.isVisible())

        # Switching back to base mode restores the standard monochrome star badge.
        apply_theme(self.app, 'light', skin='')
        self.app.processEvents()
        self.assertTrue(prompt._badge_icon.isVisibleTo(prompt))
        self.assertFalse(prompt._christmas_badge.isVisibleTo(prompt))

    # ------------------------------------------------------------------
    # 4. InterfaceLanguageDialog: snow halftone & lazy GarlandStrip header
    # ------------------------------------------------------------------

    def test_language_dialog_header_christmas_without_and_with_garland(self):
        # Base mode creates no garland strip.
        base_dialog = InterfaceLanguageDialog('zh-CN')
        self.addCleanup(destroy_widget, base_dialog)
        self.assertIsNone(base_dialog._garland)
        self.assertEqual(base_dialog.selected_language, 'zh-CN')

        # Christmas mode works cleanly even if festive.GarlandStrip is unavailable (ImportError fallback).
        apply_theme(self.app, 'light', skin='christmas')
        with patch.dict(sys.modules, {'comic_translate_desktop.ui.festive': None}):
            dlg = InterfaceLanguageDialog('ja')
            dlg.show()
            self.addCleanup(destroy_widget, dlg)
            self.app.processEvents()
            self.assertIsNone(dlg._garland)
            self.assertEqual(dlg.selected_language, 'ja')
            img = dlg.grab().toImage()
            header_tone = QRectF(dlg.width() - 160, 8, 148, 84)
            self.assertTrue(_image_differs_from_color(img, theme()['paper'], rect=header_tone))

        # When festive.GarlandStrip is available, Christmas mode lazily mounts it in the brand header.
        class _FakeGarlandStrip(QWidget):
            def __init__(self, parent=None):
                super().__init__(parent)
                self.setFixedHeight(12)

        fake_festive = types.ModuleType('comic_translate_desktop.ui.festive')
        fake_festive.GarlandStrip = _FakeGarlandStrip

        with patch.dict(sys.modules, {'comic_translate_desktop.ui.festive': fake_festive}):
            dlg2 = InterfaceLanguageDialog('en')
            dlg2.show()
            self.addCleanup(destroy_widget, dlg2)
            self.app.processEvents()
            self.assertIsInstance(dlg2._garland, _FakeGarlandStrip)
            self.assertTrue(dlg2._garland.isVisible())
            self.assertTrue(dlg2._garland.testAttribute(Qt.WA_TransparentForMouseEvents))
            self.assertEqual(dlg2._garland.focusPolicy(), Qt.NoFocus)
            self.assertEqual(dlg2._layout.indexOf(dlg2._garland), 1)

            # Toggling skin off hides the garland; toggling back on shows it again.
            apply_theme(self.app, 'dark', skin='')
            self.app.processEvents()
            self.assertFalse(dlg2._garland.isVisible())
            apply_theme(self.app, 'dark', skin='christmas')
            self.app.processEvents()
            self.assertTrue(dlg2._garland.isVisible())

    # ------------------------------------------------------------------
    # 5. window_chrome: light/dark DWM detection on #FFFDF9 & #132036
    # ------------------------------------------------------------------

    def test_window_chrome_uses_theme_mode_for_christmas_light_and_dark(self):
        recorded: list[tuple[int, int]] = []

        class _FakeDwm:
            @staticmethod
            def DwmSetWindowAttribute(_hwnd, attribute, value_ptr, _size):
                val = ctypes.cast(value_ptr, ctypes.POINTER(ctypes.c_int)).contents.value
                recorded.append((int(attribute), int(val)))
                return 0

        fake_windll = types.SimpleNamespace(dwmapi=_FakeDwm())
        dummy_window = types.SimpleNamespace(winId=lambda: 123456)

        cases = (
            ('light', '', 0, '#FFFFFF', '#171717', '#868686'),
            ('dark', '', 1, '#17181B', '#EDEDEF', '#7C818B'),
            ('light', 'christmas', 0, '#FFFDF9', '#2A1F1A', '#9A8A7C'),
            ('dark', 'christmas', 1, '#132036', '#F5EFE3', '#7D8AA0'),
        )
        with patch.object(window_chrome.sys, 'platform', 'win32'), \
             patch.object(ctypes, 'windll', fake_windll, create=True):
            for mode, skin, expected_dark, paper_hex, ink_hex, border_hex in cases:
                with self.subTest(mode=mode, skin=skin or 'base'):
                    recorded.clear()
                    apply_theme(self.app, mode, skin=skin)
                    self.assertEqual(theme_name(), mode)
                    self.assertEqual(theme()['paper'].upper(), paper_hex)
                    self.assertTrue(window_chrome.apply_window_chrome(dummy_window))

                    attrs = dict(recorded)
                    self.assertEqual(attrs[window_chrome.DWMWA_USE_IMMERSIVE_DARK_MODE], expected_dark)
                    self.assertEqual(attrs[window_chrome.DWMWA_USE_IMMERSIVE_DARK_MODE_OLD], expected_dark)
                    self.assertEqual(attrs[window_chrome.DWMWA_CAPTION_COLOR], window_chrome._colorref(paper_hex))
                    self.assertEqual(attrs[window_chrome.DWMWA_TEXT_COLOR], window_chrome._colorref(ink_hex))
                    self.assertEqual(attrs[window_chrome.DWMWA_BORDER_COLOR], window_chrome._colorref(border_hex))

    # ------------------------------------------------------------------
    # 6. Zero hardcoded hex colors or hardcoded RGB tuples in modified files
    # ------------------------------------------------------------------

    def test_zero_hardcoded_hex_or_rgb_colors_in_wave2b_modules(self):
        ui_dir = Path(__file__).resolve().parents[1] / 'comic_translate_desktop' / 'ui'
        hex_re = re.compile(r'#[0-9a-fA-F]{3,8}\b')
        rgb_re = re.compile(r'QColor\(\s*\d+\s*,\s*\d+\s*,\s*\d+')
        for filename in (
            'manga_components.py',
            'step_panel.py',
            'star_prompt.py',
            'language_dialog.py',
            'window_chrome.py',
        ):
            source = (ui_dir / filename).read_text(encoding='utf-8')
            self.assertEqual(hex_re.findall(source), [], f'Found hardcoded hex in {filename}')
            self.assertEqual(rgb_re.findall(source), [], f'Found hardcoded RGB QColor in {filename}')


if __name__ == '__main__':
    unittest.main()
