from __future__ import annotations
from ..i18n import tr

from pathlib import Path
from functools import lru_cache
import math
import time
from PySide6.QtCore import Qt, QElapsedTimer, QRect, QRectF, QPointF, QSize, QTimer, Signal, QEvent
from PySide6.QtGui import QColor, QKeySequence, QPainter, QPainterPath, QPen, QPixmap, QImageReader, QRadialGradient, QRegion, QPolygonF
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLabel, QScrollArea, QStackedLayout, QPushButton, QSizePolicy, QProgressBar
from shiboken6 import isValid
from ..pdf_utils import render_pdf_preview
from ..cbz import render_cbz_preview
from ..config import ICON_PATH
from .halftone import COMPACT_BREAKPOINT, draw_corner_tones, draw_tone
from .manga_components import (
    draw_christmas_tree_mini,
    draw_gift_box_mini,
    draw_holly_sprig,
    draw_santa_hat,
    draw_skin_svg,
    draw_snow_halftone,
    draw_snowflake_mark,
)
from .theme import (
    active_skin,
    color,
    connect_theme_changed,
    decor_suppressed,
    display_font,
    festive_bulb_colors,
    normalize_skin,
    skin_asset_path,
    theme,
    theme_name,
    ui_font,
)
from .motion import MonochromeShimmerBar, fade_in, reduced_motion


_SKIN_ILLUSTRATIONS = {
    'christmas': {
        'studio-import-v1.png': 'xmas-import-v1.png',
        'studio-editor-v1.png': 'xmas-editor-v1.png',
    },
}


@lru_cache(maxsize=12)
def _load_illustration_pixmap(path_str: str) -> QPixmap:
    return QPixmap(path_str)


def studio_illustration_path(asset_name: str, *, skin: str | None = None) -> Path:
    skin_key = active_skin() if skin is None else normalize_skin(skin)
    if skin_key:
        mapped = _SKIN_ILLUSTRATIONS.get(skin_key, {}).get(asset_name, asset_name)
        candidate = skin_asset_path('illustrations', mapped, skin=skin_key)
        if candidate is not None:
            return candidate
    return ICON_PATH.parent / 'ui' / 'illustrations' / asset_name


def studio_illustration(asset_name: str, *, skin: str | None = None) -> QPixmap:
    return _load_illustration_pixmap(str(studio_illustration_path(asset_name, skin=skin)))


class MangaIllustration(QWidget):
    """Original studio art in empty states; page art itself is never decorated."""
    def __init__(self, parent=None, *, asset_name='studio-import-v1.png'):
        super().__init__(parent)
        self.setFixedSize(240, 168)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self._asset_name = asset_name
        self._using_skin_art = False
        self._pixmap = QPixmap()
        self._reload_pixmap()
        connect_theme_changed(self, self._on_theme_changed)

    def _reload_pixmap(self):
        skin_key = active_skin()
        skin_file = None
        if skin_key:
            mapped = _SKIN_ILLUSTRATIONS.get(skin_key, {}).get(self._asset_name, self._asset_name)
            skin_file = skin_asset_path('illustrations', mapped, skin=skin_key)
        self._using_skin_art = skin_file is not None
        self._pixmap = studio_illustration(self._asset_name)

    def _on_theme_changed(self, _mode):
        if not isValid(self):
            return
        self._reload_pixmap()
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if not self._pixmap.isNull():
            if theme_name() == 'dark' and not self._using_skin_art:
                # The line art is ink on transparency; give it a paper card to sit on.
                p.setPen(Qt.NoPen)
                p.setBrush(QColor('#F2F1EC'))
                p.drawRoundedRect(QRectF(self.rect()), 12, 12)
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            source = QRectF(self._pixmap.rect())
            scale = min(self.width() / source.width(), self.height() / source.height())
            width, height = source.width() * scale, source.height() * scale
            target = QRectF((self.width() - width) / 2, (self.height() - height) / 2, width, height)
            p.drawPixmap(target, self._pixmap, source)
            p.end()
            return
        # Keep a small offline fallback if an installation omits the optional art.
        p.translate((self.width() - 180) / 2, (self.height() - 104) / 2)
        p.setPen(QPen(QColor(color('ink')), 2))
        p.setBrush(QColor(color('ink')))
        p.drawRect(54, 11, 82, 86)
        p.setBrush(QColor(color('paper')))
        p.drawRect(49, 6, 82, 86)
        p.drawRect(57, 14, 28, 29)
        p.drawRect(91, 14, 32, 29)
        p.drawRect(57, 49, 66, 35)
        p.drawEllipse(65, 55, 26, 17)
        p.drawLine(78, 72, 75, 78)
        p.drawLine(98, 59, 114, 59)
        p.drawLine(98, 66, 111, 66)
        p.drawLine(98, 73, 116, 73)
        p.drawLine(21, 38, 36, 38)
        p.drawLine(28, 31, 28, 45)
        draw_tone(p, QRectF(144, 65, 28, 27), compact=self.window().width() < COMPACT_BREAKPOINT, profile='quiet')
        p.end()


def _draw_pine_bough_arc(
    painter: QPainter,
    path: QPainterPath,
    pal: dict,
    *,
    needle_len: float = 7.5,
    step: float = 6.5,
    opacity: float = 1.0,
) -> None:
    """Paint a curved evergreen pine branch with layered needles and tiny frost tips."""
    total_len = path.length()
    if total_len < 6.0:
        return
    dark = theme_name() == 'dark'
    pine = QColor(pal['pine'])
    pine.setAlpha(int(round((225 if dark else 235) * opacity)))
    frost = QColor(pal['snow'])
    frost.setAlpha(int(round((140 if dark else 175) * opacity)))

    painter.save()
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setPen(QPen(pine, 2.0, Qt.SolidLine, Qt.RoundCap))
    painter.setBrush(Qt.NoBrush)
    painter.drawPath(path)

    dist = 3.0
    idx = 0
    while dist <= total_len - 2.0:
        pct = path.percentAtLength(dist)
        pt = path.pointAtPercent(pct)
        taper = 1.0 - 0.42 * (dist / total_len)
        nlen = max(3.0, needle_len * taper)
        tangent = -math.radians(path.angleAtPercent(pct))
        painter.setPen(QPen(pine, 1.35, Qt.SolidLine, Qt.RoundCap))
        for sign in (-1.0, 1.0):
            ang = tangent + sign * 0.72
            tip = QPointF(pt.x() + math.cos(ang) * nlen, pt.y() + math.sin(ang) * nlen)
            painter.drawLine(pt, tip)
            if idx % 3 == 0:
                painter.setPen(QPen(frost, 1.0, Qt.SolidLine, Qt.RoundCap))
                mid = QPointF(pt.x() + math.cos(ang) * (nlen * 0.55), pt.y() + math.sin(ang) * (nlen * 0.55))
                painter.drawLine(mid, tip)
                painter.setPen(QPen(pine, 1.35, Qt.SolidLine, Qt.RoundCap))
        dist += step
        idx += 1
    painter.restore()


def _draw_berry_cluster(painter: QPainter, center: QPointF, pal: dict, *, radius: float = 2.6) -> None:
    accent = QColor(pal['accent'])
    hi = QColor(pal['accentInk'])
    hi.setAlpha(185)
    offsets = (
        QPointF(0.0, 0.0),
        QPointF(-radius * 1.15, radius * 0.95),
        QPointF(radius * 1.15, radius * 0.95),
    )
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setPen(Qt.NoPen)
    for off in offsets:
        c = QPointF(center.x() + off.x(), center.y() + off.y())
        painter.setBrush(accent)
        painter.drawEllipse(c, radius, radius)
        painter.setBrush(hi)
        painter.drawEllipse(QPointF(c.x() - radius * 0.30, c.y() - radius * 0.30), radius * 0.32, radius * 0.32)
    painter.restore()


def _draw_empty_stage_christmas_decor(painter: QPainter, bounds: QRectF, *, compact: bool = False) -> None:
    """Paint festive top pine swags, hanging ornaments, and bottom snowdrift trees on empty stages."""
    w, h = float(bounds.width()), float(bounds.height())
    if w < 240.0 or h < 110.0:
        return
    pal = theme()
    dark = theme_name() == 'dark'
    candle = QColor(pal['candle'])
    snow = QColor(pal['snow'])
    ice = QColor(pal.get('ice', pal['snow']))
    muted = QColor(pal['muted'])
    paper = QColor(pal['paper'])
    bulbs = [QColor(c) for c in festive_bulb_colors(pal)]

    painter.save()
    painter.setRenderHint(QPainter.Antialiasing, True)

    # 1. Top-left & top-right pine-bough corner swags + hanging ornaments
    swag_w = min(156.0, max(72.0, w * 0.165))
    swag_h = min(68.0, max(34.0, h * 0.23))

    # Subtle snow halftone veils framing the top corners
    draw_snow_halftone(
        painter,
        QRectF(bounds.left() + 4.0, bounds.top() + 4.0, swag_w * 0.85, min(36.0, swag_h * 0.65)),
        compact=compact,
        direction='left',
        opacity=0.65 if dark else 0.78,
    )
    draw_snow_halftone(
        painter,
        QRectF(bounds.right() - swag_w * 0.85 - 4.0, bounds.top() + 4.0, swag_w * 0.85, min(36.0, swag_h * 0.65)),
        compact=compact,
        direction='right',
        opacity=0.65 if dark else 0.78,
    )

    for is_right in (False, True):
        sx = bounds.right() - 6.0 if is_right else bounds.left() + 6.0
        sy = bounds.top() + 6.0
        sign = -1.0 if is_right else 1.0

        # Upper sweeping pine branch
        bough_h = QPainterPath(QPointF(sx, sy + 2.0))
        bough_h.cubicTo(
            QPointF(sx + sign * swag_w * 0.34, sy + swag_h * 0.18),
            QPointF(sx + sign * swag_w * 0.70, sy + swag_h * 0.24),
            QPointF(sx + sign * swag_w, sy + swag_h * 0.08),
        )
        _draw_pine_bough_arc(painter, bough_h, pal, needle_len=7.2 if not compact else 5.8)

        # Downward draping side pine twig
        bough_v = QPainterPath(QPointF(sx + sign * 2.0, sy + 4.0))
        bough_v.cubicTo(
            QPointF(sx + sign * swag_w * 0.14, sy + swag_h * 0.42),
            QPointF(sx + sign * swag_w * 0.10, sy + swag_h * 0.78),
            QPointF(sx + sign * swag_w * 0.04, sy + swag_h * 1.08),
        )
        _draw_pine_bough_arc(painter, bough_v, pal, needle_len=6.2 if not compact else 5.0, step=6.8)

        # Berry cluster + crisp holly sprig tucked at the corner knot
        _draw_berry_cluster(painter, QPointF(sx + sign * (swag_w * 0.56), sy + swag_h * 0.19), pal, radius=2.5)
        holly_sz = 24.0 if not compact else 20.0
        hx = (sx - holly_sz - 2.0) if is_right else (sx + 2.0)
        draw_holly_sprig(painter, QRectF(hx, sy + 2.0, holly_sz, holly_sz))

        # Perched Santa hats nestled playfully along the top pine swags
        if w >= 340.0 and h >= 140.0:
            hat_sz = 23.0 if h >= 220.0 else 19.0
            hat_x = (sx - swag_w * 0.44 - hat_sz * 0.5) if is_right else (sx + swag_w * 0.44 - hat_sz * 0.5)
            hat_y = sy + 1.0
            draw_santa_hat(
                painter,
                QRectF(hat_x, hat_y, hat_sz, hat_sz),
                angle_deg=14.0 if is_right else -14.0,
                mirror_x=is_right,
            )

        # Dangling ornaments on thin gold cords (strictly in outer 16% margin)
        if h >= 160.0:
            cord_x = sx + sign * min(44.0, swag_w * 0.34)
            cord_top = sy + swag_h * 0.22
            drop_len = min(38.0, max(16.0, h * 0.095))
            cord_bot = cord_top + drop_len
            cord_c = QColor(candle)
            cord_c.setAlpha(205 if dark else 175)
            painter.setPen(QPen(cord_c, 1.15, Qt.SolidLine, Qt.RoundCap))
            painter.drawLine(QPointF(cord_x, cord_top), QPointF(cord_x, cord_bot))

            orn_sz = 26.0 if h >= 240.0 else 21.0
            orn_rect = QRectF(cord_x - orn_sz * 0.5, cord_bot - 2.0, orn_sz, orn_sz)

            # Warm candle glow behind the hanging ornament
            glow_r = orn_sz * 0.82
            glow = QRadialGradient(orn_rect.center(), glow_r)
            g0 = QColor(candle if is_right else bulbs[0])
            g0.setAlpha(72 if dark else 36)
            g1 = QColor(g0)
            g1.setAlpha(0)
            glow.setColorAt(0.0, g0)
            glow.setColorAt(1.0, g1)
            painter.setPen(Qt.NoPen)
            painter.setBrush(glow)
            painter.drawEllipse(orn_rect.center(), glow_r, glow_r)

            if is_right:
                if not draw_skin_svg(painter, 'star', orn_rect):
                    painter.setBrush(candle)
                    painter.drawEllipse(orn_rect.center(), orn_sz * 0.34, orn_sz * 0.34)
            else:
                if not draw_skin_svg(painter, 'bauble-bubble', orn_rect):
                    painter.setBrush(bulbs[0])
                    painter.drawEllipse(orn_rect.center(), orn_sz * 0.36, orn_sz * 0.36)

        # Crisp floating snowflakes near each top corner
        flake_c = QColor(snow if dark else ice)
        flake_c.setAlpha(185 if dark else 165)
        draw_snowflake_mark(
            painter,
            QPointF(sx + sign * (swag_w * 0.84), sy + swag_h * 0.42),
            4.2 if not compact else 3.4,
            flake_c,
        )
        if h >= 180.0:
            draw_snowflake_mark(
                painter,
                QPointF(sx + sign * (swag_w * 0.16), sy + swag_h * 1.24),
                3.4,
                flake_c,
                angle_rad=0.25,
            )

    # 2. Cozy bottom snowdrift hill + 4 miniature Christmas trees (strictly behind/below content)
    if w >= 300.0 and h >= 165.0:
        drift_h = min(46.0, max(22.0, h * 0.13))
        bottom = bounds.bottom()
        left = bounds.left()
        right = bounds.right()

        # Soft distant snow hill
        hill_back = QPainterPath(QPointF(left, bottom))
        hill_back.lineTo(QPointF(left, bottom - drift_h * 0.72))
        hill_back.cubicTo(
            QPointF(left + w * 0.22, bottom - drift_h * 1.08),
            QPointF(left + w * 0.48, bottom - drift_h * 0.46),
            QPointF(left + w * 0.72, bottom - drift_h * 0.86),
        )
        hill_back.cubicTo(
            QPointF(left + w * 0.86, bottom - drift_h * 1.06),
            QPointF(left + w * 0.94, bottom - drift_h * 0.82),
            QPointF(right, bottom - drift_h * 0.68),
        )
        hill_back.lineTo(QPointF(right, bottom))
        hill_back.closeSubpath()
        back_c = QColor(muted)
        back_c.setAlpha(155 if dark else 175)
        painter.setPen(Qt.NoPen)
        painter.setBrush(back_c)
        painter.drawPath(hill_back)

        # Foreground snowdrift curve with crisp snowy rim
        hill_front = QPainterPath(QPointF(left, bottom))
        hill_front.lineTo(QPointF(left, bottom - drift_h * 0.44))
        hill_front.cubicTo(
            QPointF(left + w * 0.26, bottom - drift_h * 0.24),
            QPointF(left + w * 0.56, bottom - drift_h * 0.66),
            QPointF(right, bottom - drift_h * 0.36),
        )
        hill_front.lineTo(QPointF(right, bottom))
        hill_front.closeSubpath()
        front_c = QColor(snow if dark else paper)
        front_c.setAlpha(28 if dark else 195)
        rim_c = QColor(ice if dark else snow)
        rim_c.setAlpha(95 if dark else 185)
        painter.setPen(QPen(rim_c, 1.2))
        painter.setBrush(front_c)
        painter.drawPath(hill_front)

        # 4 miniature Christmas trees framing the left & right flanks (center stays open)
        base_tree = min(38.0, max(22.0, drift_h * 0.88))
        tree_specs = (
            (0.055, base_tree * 1.04, 0.52),
            (0.118, base_tree * 0.76, 0.46),
            (0.845, base_tree * 0.80, 0.48),
            (0.910, base_tree * 1.02, 0.50),
        )
        for idx, (fx, sz, lift) in enumerate(tree_specs):
            tx = left + w * fx - sz * 0.5
            ty = bottom - drift_h * lift - sz * 0.86
            draw_christmas_tree_mini(painter, QRectF(tx, ty, sz, sz), palette=pal, opacity=0.92)
            # Tiny festive ornament glow beside each tree base
            dot_c = QColor(bulbs[idx % len(bulbs)])
            dot_c.setAlpha(185 if dark else 165)
            painter.setPen(Qt.NoPen)
            painter.setBrush(dot_c)
            painter.drawEllipse(QPointF(tx + sz * 0.26, ty + sz * 0.66), 1.6, 1.6)

        # Cute wrapped gift box tucked beside the right trees on wider stages
        if w >= 520.0:
            gift_w = min(20.0, base_tree * 0.56)
            gift_h = gift_w * 0.88
            gx = left + w * 0.80 - gift_w * 0.5
            gy = bottom - drift_h * 0.44 - gift_h * 0.82
            draw_gift_box_mini(painter, QRectF(gx, gy, gift_w, gift_h), palette=pal)

        # Crisp vector snowflakes in the lower side margins
        flake_c = QColor(snow if dark else ice)
        flake_c.setAlpha(165 if dark else 155)
        for fx, fy, fr in (
            (0.03, bottom - drift_h * 1.35, 3.6),
            (0.17, bottom - drift_h * 1.15, 3.0),
            (0.80, bottom - drift_h * 1.25, 3.2),
            (0.96, bottom - drift_h * 1.38, 3.8),
        ):
            draw_snowflake_mark(painter, QPointF(left + w * fx, fy), fr, flake_c)

    painter.restore()


def _draw_canvas_outer_corner_decor(
    painter: QPainter,
    bounds: QRectF,
    page: QRectF,
    *,
    compact: bool = False,
) -> None:
    """Paint subtle pine + holly clusters in the canvas outer margin when margin >= 48px."""
    pal = theme()
    if pal.get('decor') != 'christmas':
        return
    left_margin = page.left() - bounds.left()
    right_margin = bounds.right() - page.right()
    if left_margin < 48.0 and right_margin < 48.0:
        return

    dark = theme_name() == 'dark'
    flake_c = QColor(pal['snow'] if dark else pal.get('ice', pal['snow']))
    flake_c.setAlpha(175 if dark else 160)

    def _paint_corner(is_right: bool, is_bottom: bool, avail_margin: float) -> None:
        max_span = min(64.0, max(28.0, avail_margin - 18.0))
        if max_span < 28.0:
            return
        sx = bounds.right() - 6.0 if is_right else bounds.left() + 6.0
        sy = bounds.bottom() - 6.0 if is_bottom else bounds.top() + 6.0
        dx = -1.0 if is_right else 1.0
        dy = -1.0 if is_bottom else 1.0

        twig = QPainterPath(QPointF(sx, sy))
        twig.cubicTo(
            QPointF(sx + dx * max_span * 0.42, sy + dy * 10.0),
            QPointF(sx + dx * max_span * 0.78, sy + dy * 16.0),
            QPointF(sx + dx * max_span, sy + dy * 6.0),
        )
        _draw_pine_bough_arc(painter, twig, pal, needle_len=5.2, step=6.5, opacity=0.88)

        holly_sz = 18.0 if avail_margin >= 58.0 else 15.0
        hx = (sx - holly_sz - 2.0) if is_right else (sx + 2.0)
        hy = (sy - holly_sz - 2.0) if is_bottom else (sy + 2.0)
        draw_holly_sprig(painter, QRectF(hx, hy, holly_sz, holly_sz))

        # Tiny snow crystal tucked near the outer edge
        draw_snowflake_mark(
            painter,
            QPointF(sx + dx * min(max_span * 0.68, avail_margin - 22.0), sy + dy * 28.0),
            3.3,
            flake_c,
        )
        if not is_bottom and avail_margin >= 68.0 and bounds.height() >= 220.0:
            accent_sz = 17.0
            ax = (sx - accent_sz - 6.0) if is_right else (sx + 6.0)
            ay = sy + 24.0
            if is_right:
                draw_skin_svg(painter, 'star', QRectF(ax, ay, accent_sz, accent_sz), opacity=0.86)
            else:
                draw_skin_svg(painter, 'bauble-bubble', QRectF(ax, ay, accent_sz, accent_sz), opacity=0.86)

    painter.save()
    painter.setRenderHint(QPainter.Antialiasing, True)
    if left_margin >= 48.0:
        _paint_corner(False, False, left_margin)
        if bounds.height() >= 200.0:
            _paint_corner(False, True, left_margin)
    if right_margin >= 48.0:
        _paint_corner(True, False, right_margin)
        if bounds.height() >= 200.0:
            _paint_corner(True, True, right_margin)
    painter.restore()


class EmptyPreview(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._bg_cache_key = None
        self._bg_cache_pixmap = None

    def _ensure_bg_cache(self, w, h, dpr, compact, christmas):
        key = (w, h, max(10, round(dpr * 10)), theme_name(), theme().get('decor'), compact, christmas)
        if self._bg_cache_key == key and self._bg_cache_pixmap is not None and not self._bg_cache_pixmap.isNull():
            return self._bg_cache_pixmap
        pix = QPixmap(max(1, round(w * dpr)), max(1, round(h * dpr)))
        pix.fill(QColor(color('paper')))
        pix.setDevicePixelRatio(dpr)
        p = QPainter(pix)
        bounds = QRectF(0.0, 0.0, float(w), float(h))
        draw_corner_tones(p, bounds, compact=compact)
        if christmas:
            _draw_empty_stage_christmas_decor(p, bounds, compact=compact)
        p.end()
        self._bg_cache_key = key
        self._bg_cache_pixmap = pix
        return pix

    def paintEvent(self, event):
        super().paintEvent(event)
        w, h = self.width(), self.height()
        if w <= 0 or h <= 0:
            return
        painter = QPainter(self)
        dev = painter.device()
        dpr = max(1.0, float(dev.devicePixelRatioF())) if dev is not None and hasattr(dev, 'devicePixelRatioF') else 1.0
        compact = self.window().width() < COMPACT_BREAKPOINT
        christmas = theme().get('decor') == 'christmas' and not decor_suppressed(self)
        pix = self._ensure_bg_cache(w, h, dpr, compact, christmas)
        region = event.region()
        rects = list(region) if region.rectCount() > 1 else [event.rect()]
        for dirty in rects:
            src = QRectF(dirty.x() * dpr, dirty.y() * dpr, dirty.width() * dpr, dirty.height() * dpr)
            painter.drawPixmap(QRectF(dirty), pix, src)
        painter.end()


class PageCanvas(QLabel):
    """Screentone lives in the canvas margin, outside the displayed page."""
    region_edited = Signal(object)
    region_edit_finished = Signal()
    region_clicked = Signal(int)
    regions_selected = Signal(object, str)
    region_context_menu = Signal(int, object)
    canvas_context_menu = Signal(object)
    bubble_created = Signal(object)
    text_edit_requested = Signal(int)
    repair_stroke_finished = Signal(object, int, bool)
    rectangle_restore_requested = Signal(object)
    rectangle_selected = Signal()
    wand_clicked = Signal(object)
    lasso_finished = Signal(object)
    background_history_requested = Signal(bool)
    retouch_canceled = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.region = self.image_size = None
        self.region_editable = False
        self.region_creation = False
        self.rectangle_restore_allowed = True
        self.bubble_creation = False
        self.text_tool = False
        self.style_brush = False
        self.brush_diameter = 0
        self.brush_overlay = None
        self.paint_ink = None
        self.wand_tool = False
        self.lasso_tool = False
        self._lasso_points = []
        self.original_overlay = (None, 0)
        self._brush_button = Qt.NoButton
        self._brush_points = []
        self._brush_straight = False
        self._brush_hover = None
        self.stretch_pixmap = False
        self.space_pan = False
        self.regions = []
        self.regions_visible = True
        self._hover_index = -1
        self._hover_strength = 0.0
        self._select_pulse_until = 0
        self._fx_clock = QElapsedTimer()
        self._fx_clock.start()
        self._fx_last_ms = 0.0
        self._fx_timer = QTimer(self)
        self._fx_timer.setTimerType(Qt.PreciseTimer)
        self._fx_timer.setInterval(16)
        self._fx_timer.timeout.connect(self._step_fx)
        self._margin_decor_key = None
        self._margin_decor_pixmap = None
        self._region_drag = None
        self._view_pixmap = None
        self._view_scale = 1.0
        self.setMouseTracking(True)
        self.setAccessibleName(tr('漫画画布'))

    def _ensure_fx_timer(self):
        hovering = self._hover_index is not None and self._hover_index >= 0
        if reduced_motion() or not self.isVisible():
            self._hover_strength = 1.0 if hovering else 0.0
            self._select_pulse_until = 0
            self._fx_timer.stop()
            return
        self._fx_last_ms = float(self._fx_clock.elapsed())
        if not self._fx_timer.isActive():
            self._fx_timer.start()

    def trigger_select_pulse(self):
        if reduced_motion():
            self._select_pulse_until = 0
            self._fx_timer.stop()
            return
        if self.region is None or self._region_drag is not None or not self.isVisible():
            return
        self._select_pulse_until = int(self._fx_clock.elapsed()) + 240
        self._ensure_fx_timer()

    def _step_fx(self):
        now = float(self._fx_clock.elapsed())
        dt = max(1.0, min(48.0, now - self._fx_last_ms))
        self._fx_last_ms = now

        hovering = self._hover_index is not None and self._hover_index >= 0
        hover_target = 1.0 if hovering else 0.0
        rate = 1.0 - (2.718281828 ** (-dt / 36.0))
        self._hover_strength += (hover_target - self._hover_strength) * rate
        hover_done = abs(self._hover_strength - hover_target) <= 0.01
        if hover_done:
            self._hover_strength = hover_target

        pulse_done = now >= float(self._select_pulse_until)
        if pulse_done:
            self._select_pulse_until = 0

        if hover_done and pulse_done:
            self._fx_timer.stop()
        self.update()

    def set_regions(self, regions, visible=True):
        new_regions = list(regions or ())
        new_visible = bool(visible)
        if new_regions == self.regions and new_visible == self.regions_visible:
            return
        self.regions = new_regions
        self.regions_visible = new_visible
        if (self._region_drag is not None or not new_visible
                or self._hover_index not in {index for index, _ in new_regions}):
            self._hover_index = -1
            self._hover_strength = 0.0
        self.update()

    def set_view(self, pixmap, scale, viewport):
        """Draw the page from its source pixmap; only the exposed rect is sampled."""
        self._view_pixmap = pixmap
        self._view_scale = max(0.01, float(scale))
        self.image_size = pixmap.size()
        target = QSize(max(viewport.width(), round(pixmap.width() * self._view_scale)),
                       max(viewport.height(), round(pixmap.height() * self._view_scale)))
        if (self.size() != target or self.minimumSize() != target
                or self.maximumSize() != target):
            self.setFixedSize(target)
        self.update()

    def clear_view(self):
        self._view_pixmap = None
        self._view_scale = 1.0

    def page_rect(self):
        if self._view_pixmap is not None and not self._view_pixmap.isNull():
            bounds = self.contentsRect()
            width = self._view_pixmap.width() * self._view_scale
            height = self._view_pixmap.height() * self._view_scale
            return QRectF(bounds.center().x() + .5 - width / 2,
                          bounds.center().y() + .5 - height / 2, width, height)
        pixmap = self.pixmap()
        if pixmap is None or pixmap.isNull():
            return QRectF()
        bounds = self.contentsRect()
        if self.stretch_pixmap:
            return QRectF(bounds)
        size = pixmap.deviceIndependentSize()
        return QRectF(bounds.center().x() + .5 - size.width() / 2,
                      bounds.center().y() + .5 - size.height() / 2,
                      size.width(), size.height())

    def _box_rect(self, box):
        page = self.page_rect()
        if box is None or self.image_size is None or page.isEmpty():
            return QRectF()
        x1, y1, x2, y2 = box
        scale_x = page.width() / self.image_size.width()
        scale_y = page.height() / self.image_size.height()
        return QRectF(page.left() + x1 * scale_x, page.top() + y1 * scale_y,
                      (x2 - x1) * scale_x, (y2 - y1) * scale_y)

    def region_rect(self):
        return self._box_rect(self.region)

    def _region_at(self, point):
        """Topmost text box under the cursor; inner (smaller) boxes win."""
        if (not self.regions_visible and not self.text_tool) or not self.regions or self.image_size is None:
            return None
        page = self.page_rect()
        if page.isEmpty() or not page.adjusted(-4, -4, 4, 4).contains(point):
            return None
        hits = []
        for index, box in self.regions:
            rect = self._box_rect(box)
            if not rect.isEmpty() and rect.adjusted(-2, -2, 2, 2).contains(point):
                hits.append((rect.width() * rect.height(), index))
        return min(hits)[1] if hits else None

    def _region_handles(self):
        rect = self.region_rect()
        return {
            'nw': rect.topLeft(), 'ne': rect.topRight(),
            'sw': rect.bottomLeft(), 'se': rect.bottomRight(),
            'n': QPointF(rect.center().x(), rect.top()),
            's': QPointF(rect.center().x(), rect.bottom()),
            'w': QPointF(rect.left(), rect.center().y()),
            'e': QPointF(rect.right(), rect.center().y()),
        }

    def _region_hit(self, point):
        if not self.region_editable or not self.isEnabled():
            return None
        rect, page = self.region_rect(), self.page_rect()
        if rect.isEmpty() or not page.adjusted(-8, -8, 8, 8).contains(point):
            return None
        for name, handle in self._region_handles().items():
            if abs(point.x() - handle.x()) <= 8 and abs(point.y() - handle.y()) <= 8:
                return name
        if rect.top() <= point.y() <= rect.bottom():
            if abs(point.x() - rect.left()) <= 6:
                return 'w'
            if abs(point.x() - rect.right()) <= 6:
                return 'e'
        if rect.left() <= point.x() <= rect.right():
            if abs(point.y() - rect.top()) <= 6:
                return 'n'
            if abs(point.y() - rect.bottom()) <= 6:
                return 's'
        return 'move' if rect.contains(point) and page.contains(point) else None

    def _region_cursor(self, hit):
        if self.space_pan:
            self.setCursor(Qt.OpenHandCursor)
            return
        cursors = {'nw': Qt.SizeFDiagCursor, 'se': Qt.SizeFDiagCursor,
                   'ne': Qt.SizeBDiagCursor, 'sw': Qt.SizeBDiagCursor,
                   'n': Qt.SizeVerCursor, 's': Qt.SizeVerCursor,
                   'w': Qt.SizeHorCursor, 'e': Qt.SizeHorCursor, 'move': Qt.OpenHandCursor}
        if hit is None:
            if self.region_creation or self.bubble_creation or self.wand_tool or self.lasso_tool:
                self.setCursor(Qt.CrossCursor)
            else:
                self.unsetCursor()
        else:
            self.setCursor(cursors[hit])

    def cancel_region_drag(self):
        self._region_drag = None
        self._selection_start = self._selection_rect = None
        self._brush_button = Qt.NoButton
        self._brush_points.clear()
        self._brush_straight = False
        self._brush_hover = None
        self._lasso_points.clear()
        if self.mouseGrabber() is self:
            self.releaseMouse()
        self.unsetCursor()
        self.update()

    def set_retouch_tools(self, text, brush_diameter, wand=False, lasso=False, style_brush=False):
        if (text, brush_diameter, wand, lasso, style_brush) != (
                self.text_tool, self.brush_diameter, self.wand_tool, self.lasso_tool, self.style_brush):
            self.cancel_region_drag()
            self.text_tool, self.brush_diameter = text, brush_diameter
            self.wand_tool, self.lasso_tool, self.style_brush = wand, lasso, style_brush

    def _image_point(self, position, *, pixel=False):
        page = self.page_rect()
        width, height = self.image_size.width(), self.image_size.height()
        x = (position.x() - page.left()) * width / page.width()
        y = (position.y() - page.top()) * height / page.height()
        if pixel:
            return max(0, min(width - 1, int(x))), max(0, min(height - 1, int(y)))
        return max(0, min(width, round(x))), max(0, min(height, round(y)))

    def _drag_box(self, start, end):
        x, y = self._image_point(start)
        other_x, other_y = self._image_point(end)
        if x != other_x and y != other_y:
            return min(x, other_x), min(y, other_y), max(x, other_x), max(y, other_y)
        return None

    def _extend_brush(self, position):
        point = self._image_point(position, pixel=True)
        if self._brush_straight and self._brush_points:
            self._brush_points[1:] = [point]
            self.update()
            return
        if not self._brush_points or point != self._brush_points[-1]:
            self._brush_points.append(point)
        self.update()

    def _extend_lasso(self, position):
        point = self._image_point(position, pixel=True)
        if not self._lasso_points or point != self._lasso_points[-1]:
            self._lasso_points.append(point)
            self.update()

    def mousePressEvent(self, event):
        if self.lasso_tool:
            if (event.button() == Qt.LeftButton and not self._lasso_points
                    and self.page_rect().contains(event.position())):
                self._extend_lasso(event.position())
                self.setFocus(Qt.MouseFocusReason)
                self.grabMouse()
            event.accept()
            return
        if self.page_rect().contains(event.position()):
            if self.wand_tool and event.button() == Qt.LeftButton:
                self.setFocus(Qt.MouseFocusReason)
                self.wand_clicked.emit(self._image_point(event.position(), pixel=True))
                event.accept()
                return
            if self.brush_diameter and event.button() in (Qt.LeftButton, Qt.RightButton):
                if self._brush_button == Qt.NoButton:
                    self._brush_button = event.button()
                    self._brush_straight = bool(event.modifiers() & Qt.ShiftModifier)
                    self._extend_brush(event.position())
                    self.setFocus(Qt.MouseFocusReason)
                    self.grabMouse()
                event.accept()
                return
            if (self.region_creation and self.rectangle_restore_allowed
                    and event.button() == Qt.RightButton and self._region_drag is None):
                self._region_drag = ('restore', QPointF(event.position()), self.region)
                self.setFocus(Qt.MouseFocusReason)
                self.grabMouse()
                event.accept()
                return
        hit = self._region_hit(event.position())
        if (self.style_brush and event.button() == Qt.LeftButton
                and not self.region_creation and not self.bubble_creation
                and self.page_rect().contains(event.position())):
            if event.modifiers() & Qt.ShiftModifier:
                self._selection_start = QPointF(event.position())
                self._selection_rect = QRectF(self._selection_start, self._selection_start)
                self.setFocus(Qt.MouseFocusReason)
                self.grabMouse()
                event.accept()
                return
            if event.modifiers() & Qt.ControlModifier:
                index = self._region_at(event.position())
                if index is not None:
                    self.regions_selected.emit([index], 'toggle')
                    event.accept()
                    return
        if (self.bubble_creation and event.button() == Qt.LeftButton
                and self.page_rect().contains(event.position())):
            self._region_drag = ('bubble_create', QPointF(event.position()), self.region)
            self.setFocus(Qt.MouseFocusReason)
            self.grabMouse()
            event.accept()
            return
        if (self.region_creation and event.button() == Qt.LeftButton
                and self.page_rect().contains(event.position()) and hit is None):
            self._region_drag = ('create', QPointF(event.position()), self.region)
            self.setFocus(Qt.MouseFocusReason)
            self.grabMouse()
            event.accept()
            return
        if event.button() == Qt.LeftButton and hit is not None:
            self._region_drag = (hit, QPointF(event.position()), tuple(self.region))
            self.setFocus(Qt.MouseFocusReason)
            self.grabMouse()
            if hit == 'move':
                self.setCursor(Qt.ClosedHandCursor)
            else:
                self._region_cursor(hit)
            event.accept()
            return
        if event.button() == Qt.LeftButton and hit is None and not self.region_creation:
            index = self._region_at(event.position())
            if index is not None:
                self.setFocus(Qt.MouseFocusReason)
                self.region_clicked.emit(index)
                if (self.region_editable and not self.style_brush
                        and not self.bubble_creation and self.region is not None):
                    new_hit = self._region_hit(event.position())
                    if new_hit is not None:
                        self._region_drag = (new_hit, QPointF(event.position()), tuple(self.region))
                        self.grabMouse()
                        if new_hit == 'move':
                            self.setCursor(Qt.ClosedHandCursor)
                        else:
                            self._region_cursor(new_hit)
                event.accept()
                return
        super().mousePressEvent(event)

    def contextMenuEvent(self, event):
        if (self._region_drag is not None or self.region_creation or self.bubble_creation
                or self.brush_diameter or self.wand_tool or self.lasso_tool):
            event.accept()
            return
        index = self._region_at(QPointF(event.pos()))
        if index is not None:
            self.region_context_menu.emit(index, event.globalPos())
            event.accept()
            return
        self.canvas_context_menu.emit(event.globalPos())
        event.accept()

    def _drag_region_to(self, point):
        hit, start, original = self._region_drag
        if hit in ('create', 'bubble_create', 'restore'):
            box = self._drag_box(start, point)
            if hit == 'restore':
                self._selection_rect = self._box_rect(box) if box is not None else None
                self.update()
            elif box != self.region:
                self.region = box
                self.update()
                if hit == 'create':
                    self.region_edited.emit(box)
            return
        page = self.page_rect()
        dx = round((point.x() - start.x()) * self.image_size.width() / page.width())
        dy = round((point.y() - start.y()) * self.image_size.height() / page.height())
        x1, y1, x2, y2 = map(int, original)
        if hit == 'move':
            width, height = x2 - x1, y2 - y1
            x1 = max(0, min(max(0, self.image_size.width() - width), x1 + dx))
            y1 = max(0, min(max(0, self.image_size.height() - height), y1 + dy))
            box = (x1, y1, x1 + width, y1 + height)
        else:
            if 'w' in hit:
                x1 = min(x2 - 1, max(0, x1 + dx))
            if 'e' in hit:
                x2 = max(x1 + 1, min(self.image_size.width(), x2 + dx))
            if 'n' in hit:
                y1 = min(y2 - 1, max(0, y1 + dy))
            if 's' in hit:
                y2 = max(y1 + 1, min(self.image_size.height(), y2 + dy))
            box = (x1, y1, x2, y2)
        if box != self.region:
            self.region = box
            self.update()
            self.region_edited.emit(box)

    def mouseMoveEvent(self, event):
        if self.lasso_tool:
            inside = self.page_rect().contains(event.position())
            if self._lasso_points:
                self._extend_lasso(event.position())
            self.setCursor(Qt.CrossCursor if inside or self._lasso_points else Qt.ArrowCursor)
            event.accept()
            return
        if self.brush_diameter:
            inside = self.page_rect().contains(event.position())
            self._brush_hover = QPointF(event.position()) if inside else None
            self.setCursor(Qt.CrossCursor if inside else Qt.ArrowCursor)
            if self._brush_button != Qt.NoButton:
                self._extend_brush(event.position())
            self.update()
            event.accept()
            return
        if getattr(self, '_selection_start', None) is not None:
            self._selection_rect = QRectF(self._selection_start, event.position()).normalized().intersected(self.page_rect())
            self.update()
            event.accept()
            return
        if self._region_drag is not None:
            self._drag_region_to(event.position())
            event.accept()
            return
        hover = self._region_at(event.position())
        if hover != self._hover_index:
            self._hover_index = hover
            hovering = hover is not None and hover >= 0
            if hovering and not reduced_motion() and self.isVisible():
                self._hover_strength = 0.15
                self._ensure_fx_timer()
            else:
                self._hover_strength = 1.0 if hovering else 0.0
            self.update()
        hit = self._region_hit(event.position())
        self._region_cursor(hit)
        if hit is None and hover is not None:
            self.setCursor(Qt.PointingHandCursor)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self._lasso_points:
            if event.button() == Qt.LeftButton:
                self._extend_lasso(event.position())
                points = tuple(self._lasso_points)
                self.cancel_region_drag()
                self._region_cursor(None)
                if len(points) >= 3:
                    self.lasso_finished.emit(points)
            event.accept()
            return
        if self._brush_button != Qt.NoButton and event.button() == self._brush_button:
            self._extend_brush(event.position())
            points = tuple(self._brush_points)
            self.cancel_region_drag()
            self.repair_stroke_finished.emit(points, self.brush_diameter, event.button() == Qt.RightButton)
            event.accept()
            return
        if self._region_drag is not None and self._region_drag[0] == 'restore':
            if event.button() == Qt.RightButton:
                box = self._drag_box(self._region_drag[1], event.position())
                self.cancel_region_drag()
                if box is not None:
                    self.rectangle_restore_requested.emit(box)
            event.accept()
            return
        if event.button() == Qt.LeftButton and getattr(self, '_selection_start', None) is not None:
            rect = self._selection_rect
            indices = [index for index, box in self.regions if rect.intersects(self._box_rect(box))]
            self._selection_start = self._selection_rect = None
            if self.mouseGrabber() is self:
                self.releaseMouse()
            self.regions_selected.emit(indices, 'add' if event.modifiers() & Qt.ControlModifier else 'replace')
            self.update()
            event.accept()
            return
        if event.button() == Qt.LeftButton and self._region_drag is not None:
            self._drag_region_to(event.position())
            drag = self._region_drag
            if drag[0] == 'bubble_create' and self.region is not None:
                created = tuple(self.region)
                self.cancel_region_drag()
                self.region = None
                self.update()
                self.bubble_created.emit(created)
                event.accept()
                return
            changed = self.region != drag[2]
            self.cancel_region_drag()
            self._region_cursor(self._region_hit(event.position()))
            if self.region_creation:
                if self.region is not None and changed:
                    self.rectangle_selected.emit()
            elif changed:
                self.region_edit_finished.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if self.brush_diameter or self.region_creation or self.wand_tool or self.lasso_tool:
            redo = event.matches(QKeySequence.StandardKey.Redo)
            if redo or event.matches(QKeySequence.StandardKey.Undo):
                if self._brush_button == Qt.NoButton and self._region_drag is None and not self._lasso_points:
                    self.background_history_requested.emit(redo)
                event.accept()
                return
        if event.key() == Qt.Key_Escape and (
                self._brush_button != Qt.NoButton or self._lasso_points
                or (self._region_drag is not None and self._region_drag[0] == 'restore')):
            self.cancel_region_drag()
            event.accept()
            return
        if event.key() == Qt.Key_Escape and getattr(self, '_selection_start', None) is not None:
            self._selection_start = self._selection_rect = None
            if self.mouseGrabber() is self:
                self.releaseMouse()
            self.update()
            event.accept()
            return
        if event.key() == Qt.Key_Escape and self._region_drag is not None:
            if self._region_drag[0] == 'bubble_create':
                self.cancel_region_drag()
                self.region = None
                self.update()
                event.accept()
                return
            original = self._region_drag[2]
            self.cancel_region_drag()
            self.region = original
            self.region_edited.emit(original)
            self.region_edit_finished.emit()
            self.update()
            event.accept()
            return
        if event.key() == Qt.Key_Escape and (
                self.brush_diameter or self.text_tool or self.region_creation or self.wand_tool
                or self.bubble_creation or self.lasso_tool or self.style_brush):
            self.retouch_canceled.emit()
            event.accept()
            return
        super().keyPressEvent(event)

    def mouseDoubleClickEvent(self, event):
        if self.text_tool and event.button() == Qt.LeftButton:
            index = self._region_at(event.position())
            if index is not None:
                self.text_edit_requested.emit(index)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def leaveEvent(self, event):
        if self._brush_hover is not None:
            self._brush_hover = None
            self.update()
        if self._hover_index != -1:
            self._hover_index = -1
            self._hover_strength = 0.0
            self.update()
        if self._region_drag is None:
            self.unsetCursor()
        super().leaveEvent(event)

    def hideEvent(self, event):
        self._fx_timer.stop()
        self._select_pulse_until = 0
        self.cancel_region_drag()
        super().hideEvent(event)

    def event(self, event):
        if event.type() == QEvent.UngrabMouse and (
                getattr(self, '_region_drag', None) is not None
                or getattr(self, '_brush_button', Qt.NoButton) != Qt.NoButton
                or getattr(self, '_lasso_points', ())):
            self.cancel_region_drag()
        return super().event(event)

    def changeEvent(self, event):
        if event.type() == QEvent.EnabledChange and not self.isEnabled():
            self.cancel_region_drag()
        super().changeEvent(event)

    def paintEvent(self, event):
        dirty_region = event.region()
        if self._view_pixmap is not None and not self._view_pixmap.isNull():
            page = self.page_rect()
            page_aligned = page.toAlignedRect()
            if dirty_region.intersects(page_aligned):
                painter = QPainter(self)
                painter.setRenderHint(QPainter.SmoothPixmapTransform)
                rects = list(dirty_region) if dirty_region.rectCount() > 1 else [event.rect()]
                if self._view_scale > 0:
                    for sub in rects:
                        clip = QRectF(sub).intersected(page)
                        if not clip.isEmpty():
                            source = QRectF((clip.left() - page.left()) / self._view_scale,
                                            (clip.top() - page.top()) / self._view_scale,
                                            clip.width() / self._view_scale,
                                            clip.height() / self._view_scale)
                            painter.drawPixmap(clip, self._view_pixmap, source)
                painter.end()
        elif self.stretch_pixmap:
            pixmap = self.pixmap()
            if pixmap is not None and not pixmap.isNull():
                painter = QPainter(self)
                painter.setRenderHint(QPainter.SmoothPixmapTransform)
                # Paint only the exposed viewport; never allocate a full-page zoomed bitmap.
                painter.drawPixmap(QRectF(self.contentsRect()), pixmap, QRectF(pixmap.rect()))
                painter.end()
        else:
            super().paintEvent(event)
        self._paint_canvas_overlay(event.rect(), dirty_region)

    def _ensure_margin_decor_cache(self, bounds, page, dpr, compact):
        page_aligned = page.adjusted(-12, -12, 12, 12).toAlignedRect()
        key = (
            bounds.x(), bounds.y(), bounds.width(), bounds.height(),
            page_aligned.x(), page_aligned.y(), page_aligned.width(), page_aligned.height(),
            max(10, round(dpr * 10)), theme_name(), theme().get('decor'), compact,
        )
        if self._margin_decor_key == key and self._margin_decor_pixmap is not None and not self._margin_decor_pixmap.isNull():
            return self._margin_decor_pixmap
        pix = QPixmap(max(1, round(bounds.width() * dpr)), max(1, round(bounds.height() * dpr)))
        pix.fill(Qt.transparent)
        pix.setDevicePixelRatio(dpr)
        p = QPainter(pix)
        local_bounds = QRectF(0.0, 0.0, float(bounds.width()), float(bounds.height()))
        local_page = page.translated(-bounds.left(), -bounds.top())
        local_margin = QRegion(0, 0, bounds.width(), bounds.height()).subtracted(
            QRegion(local_page.adjusted(-12, -12, 12, 12).toAlignedRect())
        )
        p.setClipRegion(local_margin)
        draw_corner_tones(p, local_bounds, compact=compact)
        _draw_canvas_outer_corner_decor(p, local_bounds, local_page, compact=compact)
        p.end()
        self._margin_decor_key = key
        self._margin_decor_pixmap = pix
        return pix

    def _paint_canvas_overlay(self, dirty_rect=None, dirty_region=None):
        if self.image_size is None:
            return
        bounds = self.contentsRect()
        page = self.page_rect()
        if page.isEmpty():
            return
        page_aligned = page.toAlignedRect()
        touches_page = True if dirty_region is None else dirty_region.intersects(page_aligned.adjusted(-12, -12, 12, 12))
        painter = QPainter(self)
        original, opacity = self.original_overlay
        if touches_page and original is not None and opacity:
            painter.setRenderHint(QPainter.SmoothPixmapTransform)
            painter.setOpacity(opacity / 100)
            painter.drawPixmap(page, original, QRectF(original.rect()))
            painter.setOpacity(1)
        if theme().get('decor') == 'christmas' and not decor_suppressed(self):
            excluded_inner = page.adjusted(-12, -12, 12, 12).toAlignedRect()
            if dirty_rect is None or not excluded_inner.contains(dirty_rect):
                dev = painter.device()
                dpr = max(1.0, float(dev.devicePixelRatioF())) if dev is not None and hasattr(dev, 'devicePixelRatioF') else 1.0
                compact = self.window().width() < COMPACT_BREAKPOINT
                pix = self._ensure_margin_decor_cache(bounds, page, dpr, compact)
                sub_rects = (
                    list(dirty_region)
                    if (dirty_region is not None and dirty_region.rectCount() > 1)
                    else [bounds if dirty_rect is None else dirty_rect]
                )
                for sub in sub_rects:
                    blit = sub.intersected(bounds)
                    if not blit.isEmpty() and not excluded_inner.contains(blit):
                        src = QRectF(
                            (blit.x() - bounds.x()) * dpr,
                            (blit.y() - bounds.y()) * dpr,
                            blit.width() * dpr,
                            blit.height() * dpr,
                        )
                        painter.drawPixmap(QRectF(blit), pix, src)
        if not touches_page:
            painter.end()
            return
        shadow = QColor(color('black'))
        for spread, alpha in ((3, 18), (6, 10), (10, 5)):
            shadow.setAlpha(alpha)
            pen = QPen(shadow, 1)
            pen.setCosmetic(True)
            painter.setPen(pen)
            painter.setBrush(Qt.NoBrush)
            painter.drawRect(page.adjusted(-spread, -spread, spread, spread))
        edge = QPen(QColor(color('pageEdge')), 1)
        edge.setCosmetic(True)
        painter.setPen(edge)
        painter.setBrush(Qt.NoBrush)
        painter.drawRect(page.adjusted(.5, .5, -.5, -.5))
        if self.brush_diameter or self.wand_tool or self.lasso_tool:
            self._paint_brush_overlay(painter, page)
        rubber = getattr(self, '_selection_rect', None)
        if rubber is not None:
            painter.setPen(QPen(QColor(color('guide')), 1, Qt.DashLine))
            tint = QColor(color('guide'))
            tint.setAlpha(25)
            painter.setBrush(tint)
            painter.drawRect(rubber)
        selected_index = None
        if self.regions_visible and self.regions:
            painter.setClipping(False)
            painter.setClipRect(page)
            painter.setRenderHint(QPainter.Antialiasing)
            for index, box in self.regions:
                rect = self._box_rect(box)
                if rect.isEmpty():
                    continue
                if self.region is not None and tuple(box) == tuple(self.region):
                    selected_index = index
                    continue
                guide = QColor(color('guide'))
                if index in getattr(self, 'selected_indices', set()):
                    pen = QPen(QColor(color('guide')), 2, Qt.SolidLine)
                    pen.setCosmetic(True)
                    painter.setPen(pen)
                    painter.setBrush(Qt.NoBrush)
                elif index == self._hover_index:
                    hs = max(0.25, min(1.0, self._hover_strength if self._hover_strength > 0 else 1.0))
                    halo = QColor(color('guideHalo'))
                    halo.setAlpha(int(round(180 * hs)))
                    halo_pen = QPen(halo, 2.5, Qt.SolidLine)
                    halo_pen.setCosmetic(True)
                    painter.setPen(halo_pen)
                    painter.setBrush(Qt.NoBrush)
                    painter.drawRect(rect)
                    guide.setAlpha(int(round(235 * hs)))
                    pen = QPen(guide, 1.5, Qt.SolidLine)
                    pen.setCosmetic(True)
                    painter.setPen(pen)
                    painter.setBrush(QColor(guide.red(), guide.green(), guide.blue(), int(round(24 * hs))))
                else:
                    guide.setAlpha(85)
                    pen = QPen(guide, 1, Qt.DashLine)
                    pen.setCosmetic(True)
                    painter.setPen(pen)
                    painter.setBrush(Qt.NoBrush)
                painter.drawRect(rect)
            painter.setBrush(Qt.NoBrush)
        if self.region is not None:
            painter.setClipping(False)
            painter.setClipRect(page)
            rect = self.region_rect()
            painter.setRenderHint(QPainter.Antialiasing)
            halo = QColor(color('guideHalo'))
            halo.setAlpha(200)
            halo_pen = QPen(halo, 2.5, Qt.SolidLine)
            halo_pen.setCosmetic(True)
            painter.setPen(halo_pen)
            painter.setBrush(Qt.NoBrush)
            painter.drawRect(rect)
            pen = QPen(QColor(color('guide')), 1.5, Qt.DashLine)
            pen.setCosmetic(True)
            painter.setPen(pen)
            painter.drawRect(rect)
            if self._select_pulse_until > 0 and not reduced_motion():
                rem = self._select_pulse_until - int(self._fx_clock.elapsed())
                if rem > 0:
                    pt = 1.0 - max(0.0, min(1.0, rem / 240.0))
                    spread = 2.0 + 7.0 * pt
                    pulse_c = QColor(color('guide'))
                    pulse_c.setAlpha(int(round(165 * (1.0 - pt) ** 2)))
                    pulse_pen = QPen(pulse_c, 1.4, Qt.SolidLine)
                    pulse_pen.setCosmetic(True)
                    painter.setPen(pulse_pen)
                    painter.setBrush(Qt.NoBrush)
                    painter.drawRect(rect.adjusted(-spread, -spread, spread, spread))
            if selected_index is not None and rect.width() >= 24 and rect.height() >= 20:
                badge_text = f'{selected_index + 1:02d}'
                badge_font = ui_font(11, mono=True)
                badge_font.setBold(True)
                painter.setFont(badge_font)
                badge_w = max(22, painter.fontMetrics().horizontalAdvance(badge_text) + 10)
                badge_h = 18
                bx = max(page.left() + 2, min(page.right() - badge_w - 2, rect.left()))
                by = rect.top() - badge_h - 3 if rect.top() - badge_h - 3 >= page.top() + 2 else rect.top() + 3
                badge_rect = QRectF(bx, by, badge_w, badge_h)
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor(color('ink')))
                painter.drawRoundedRect(badge_rect, 4, 4)
                painter.setPen(QColor(color('paper')))
                painter.drawText(badge_rect, Qt.AlignCenter, badge_text)
            if self.region_editable and self.isEnabled():
                painter.setClipRect(page.adjusted(-5, -5, 5, 5))
                painter.setPen(QPen(QColor(color('guide')), 1.25))
                painter.setBrush(QColor(color('paper')))
                for handle in self._region_handles().values():
                    painter.drawRect(QRectF(handle.x() - 4, handle.y() - 4, 8, 8))
        painter.end()


    def _paint_brush_overlay(self, painter, page):
        painter.save()
        painter.setClipRect(page)
        painter.setRenderHint(QPainter.Antialiasing)
        if self.brush_overlay is not None:
            box, overlay = self.brush_overlay
            painter.drawImage(self._box_rect(box), overlay)
        sx = page.width() / self.image_size.width()
        sy = page.height() / self.image_size.height()
        if len(self._lasso_points) > 1:
            points = QPolygonF([QPointF(page.left() + (x + .5) * sx, page.top() + (y + .5) * sy)
                               for x, y in self._lasso_points])
            guide = QColor(color('guide'))
            painter.setPen(QPen(guide, 1, Qt.DashLine))
            if len(points) > 2:
                guide.setAlpha(25)
                painter.setBrush(guide)
                painter.drawPolygon(points)
            else:
                painter.drawPolyline(points)
        diameter = self.brush_diameter * min(sx, sy)
        picking_ink = self.paint_ink is not None and self._brush_button == Qt.RightButton
        if self._brush_points and not picking_ink:
            tone = self.paint_ink
            if tone is None:
                tone = QColor(color('guideHalo' if self._brush_button == Qt.RightButton else 'guide'))
                tone.setAlpha(112)
            points = QPolygonF([QPointF(page.left() + (x + .5) * sx, page.top() + (y + .5) * sy)
                               for x, y in self._brush_points])
            painter.setPen(QPen(tone, diameter, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            if len(points) == 1:
                painter.setPen(Qt.NoPen)
                painter.setBrush(tone)
                painter.drawEllipse(points[0], diameter / 2, diameter / 2)
            else:
                painter.drawPolyline(points)
        if self._brush_hover is not None:
            for name, width in (('guideHalo', 3), ('guide', 1)):
                painter.setPen(QPen(QColor(color(name)), width))
                painter.setBrush(Qt.NoBrush)
                painter.drawEllipse(self._brush_hover, diameter / 2, diameter / 2)
        painter.restore()


class ImagePreview(QWidget):
    import_requested = Signal()
    region_edited = Signal(object)
    region_edit_finished = Signal()
    region_clicked = Signal(int)
    regions_selected = Signal(object, str)
    region_context_menu = Signal(int, object)
    canvas_context_menu = Signal(object)
    canvas_interaction = Signal()
    bubble_created = Signal(object)
    zoom_changed = Signal(object)
    color_picked = Signal(object)
    color_pick_canceled = Signal()
    text_edit_requested = Signal(int)
    repair_stroke_finished = Signal(object, int, bool)
    rectangle_restore_requested = Signal(object)
    rectangle_selected = Signal()
    wand_clicked = Signal(object)
    lasso_finished = Signal(object)
    background_history_requested = Signal(bool)
    retouch_canceled = Signal()

    MIN_ZOOM, MAX_ZOOM = 0.05, 8.0

    def __init__(self, parent=None, *, import_action=False, illustration='studio-import-v1.png',
                 import_role='secondary'):
        super().__init__(parent)
        self._original = QPixmap()
        self._zoom = None
        self._fit_width = False
        self._scale = 1.0
        self._pan = None
        self._space_pan = False
        self._zoom_tool = False
        self._color_picking = False
        self._suppress_context_until = 0.0
        self._retouch_tools = (False, 0, False, False, False)
        self._selected_regions = set()
        self._brush_overlay = None
        self._paint_ink = None
        self._original_overlay = (None, 0)
        self.setMinimumSize(120, 100)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self._stack = QStackedLayout(self)
        self._stack.setContentsMargins(0, 0, 0, 0)
        self._empty = EmptyPreview()
        self._empty.setObjectName('emptyPreview')
        layout = QVBoxLayout(self._empty)
        layout.setContentsMargins(16, 8, 16, 8)
        layout.setSpacing(12)
        layout.addStretch()
        content = QHBoxLayout()
        content.setSpacing(32)
        content.addStretch()
        self._art = MangaIllustration(asset_name=illustration)
        content.addWidget(self._art, 0, Qt.AlignVCenter)
        message_layout = QVBoxLayout()
        message_layout.setSpacing(12)
        self._empty_title = QLabel(tr('拖入漫画或文件夹') if import_action else tr('等待翻译结果'))
        self._empty_title.setObjectName('emptyPreviewTitle')
        self._empty_title.setFont(display_font(28))
        self._empty_title.setWordWrap(True)
        self._empty_title.setAlignment(Qt.AlignCenter)
        message_layout.addWidget(self._empty_title)
        self._hint = QLabel(tr('选择文件或直接拖入窗口即可开始') if import_action else tr('选择页面后在这里检查图像'))
        self._hint.setProperty('muted', True)
        self._hint.setAlignment(Qt.AlignCenter)
        self._hint.setWordWrap(True)
        self._hint.setMaximumWidth(340)
        message_layout.addWidget(self._hint)
        self.import_button = QPushButton(tr('选择漫画'))
        self.import_button.setProperty('role', import_role)
        self.import_button.setVisible(import_action)
        self.import_button.clicked.connect(self.import_requested)
        message_layout.addWidget(self.import_button, 0, Qt.AlignHCenter)
        content.addLayout(message_layout)
        content.addStretch()
        layout.addLayout(content)
        layout.addStretch()
        self._stack.addWidget(self._empty)
        self._state_panel = QWidget()
        self._state_panel.setObjectName('canvasState')
        state_layout = QVBoxLayout(self._state_panel)
        state_layout.setContentsMargins(32, 32, 32, 32)
        state_layout.setSpacing(10)
        state_layout.addStretch()
        self._state_title = QLabel()
        self._state_title.setObjectName('canvasStateTitle')
        self._state_title.setAlignment(Qt.AlignCenter)
        self._state_title.setWordWrap(True)
        state_layout.addWidget(self._state_title)
        self._state_bar = MonochromeShimmerBar()
        self._state_bar.setRange(0, 0)
        self._state_bar.setFixedWidth(180)
        self._state_bar.setFixedHeight(5)
        self._state_bar.setTextVisible(False)
        self._state_bar.setObjectName('canvasStateBar')
        state_layout.addWidget(self._state_bar, 0, Qt.AlignHCenter)
        self._state_message = QLabel()
        self._state_message.setProperty('muted', True)
        self._state_message.setAlignment(Qt.AlignCenter)
        self._state_message.setWordWrap(True)
        self._state_message.setMaximumWidth(420)
        state_layout.addWidget(self._state_message, 0, Qt.AlignHCenter)
        self._retry_btn = QPushButton(tr('重试'))
        self._retry_btn.setProperty('role', 'retry')
        self._retry_btn.clicked.connect(self._retry_failed_page)
        state_layout.addWidget(self._retry_btn, 0, Qt.AlignHCenter)
        state_layout.addStretch()
        self._retry_slot = None
        self._stack.addWidget(self._state_panel)
        self._label = PageCanvas()
        self._label.region_edited.connect(self.region_edited)
        self._label.region_edit_finished.connect(self.region_edit_finished)
        self._label.region_clicked.connect(self.region_clicked)
        self._label.region_context_menu.connect(self.region_context_menu)
        self._label.bubble_created.connect(self.bubble_created)
        self._label.regions_selected.connect(self.regions_selected)
        self._connect_retouch_signals(self._label)
        self._label.installEventFilter(self)
        self._label.setObjectName('previewLabel')
        self._label.setAlignment(Qt.AlignCenter)
        self._label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self._scroll = QScrollArea()
        self._scroll.setObjectName('previewCanvas')
        self._scroll.setWidget(self._label)
        self._scroll.setWidgetResizable(False)
        self._scroll.setAlignment(Qt.AlignCenter)
        self._scroll.viewport().installEventFilter(self)
        self._stack.addWidget(self._scroll)

    def _connect_retouch_signals(self, label):
        label.canvas_context_menu.connect(self.canvas_context_menu)
        label.text_edit_requested.connect(self.text_edit_requested)
        label.repair_stroke_finished.connect(self.repair_stroke_finished)
        label.rectangle_restore_requested.connect(self.rectangle_restore_requested)
        label.rectangle_selected.connect(self.rectangle_selected)
        label.wand_clicked.connect(self.wand_clicked)
        label.lasso_finished.connect(self.lasso_finished)
        label.background_history_requested.connect(self.background_history_requested)
        label.retouch_canceled.connect(self.retouch_canceled)

    def set_retouch_tools(self, *, text=False, brush_diameter=0, wand=False, lasso=False, style_brush=False):
        state = (text, brush_diameter, wand, lasso, style_brush)
        if self._retouch_tools == state:
            return
        self._retouch_tools = state
        self._apply_retouch_tools()
        self._update_canvas_focus()

    def _apply_retouch_tools(self):
        self._label.set_retouch_tools(*self._retouch_tools)
        self._label.brush_overlay = self._brush_overlay
        self._label.paint_ink = self._paint_ink
        self._label.original_overlay = self._original_overlay
        self._label.update()

    def set_original_overlay(self, pixmap, opacity):
        self._original_overlay = (pixmap, opacity)
        self._label.original_overlay = self._original_overlay
        self._label.update()

    def set_brush_overlay(self, overlay):
        self._brush_overlay = overlay
        self._label.brush_overlay = overlay
        self._label.update()

    def set_paint_ink(self, ink):
        if self._paint_ink == ink:
            return
        self._paint_ink = ink
        self._label.paint_ink = ink
        self._label.update()

    def eventFilter(self, watched, event):
        viewport = self._scroll.viewport()
        if watched is viewport:
            if event.type() == QEvent.Resize:
                self.cancel_region_drag()
                self._update_scaled()
                return super().eventFilter(watched, event)
        elif watched is not self._label:
            return super().eventFilter(watched, event)
        if event.type() == QEvent.ContextMenu and (
                self._color_picking or time.monotonic() <= self._suppress_context_until):
            self._suppress_context_until = 0.0
            event.accept()
            return True
        if self._color_picking:
            if (event.type() == QEvent.KeyPress and event.key() == Qt.Key_Escape
                    or event.type() == QEvent.MouseButtonPress and event.button() == Qt.RightButton):
                if event.type() == QEvent.MouseButtonPress and event.button() == Qt.RightButton:
                    self._suppress_context_until = time.monotonic() + 0.25
                self.cancel_color_picking()
                return True
            if (event.type() == QEvent.MouseButtonPress and event.button() == Qt.LeftButton
                    and not self._space_pan):
                if watched is self._label:
                    page = self._label.page_rect()
                    point = event.position()
                    if not page.isEmpty() and page.contains(point):
                        x = int((point.x() - page.left()) * self._original.width() / page.width())
                        y = int((point.y() - page.top()) * self._original.height() / page.height())
                        if 0 <= x < self._original.width() and 0 <= y < self._original.height():
                            # Sample native page pixels, excluding guides and display interpolation.
                            picked = self._original.toImage().pixelColor(x, y)
                            self.set_color_picking(False)
                            self.color_picked.emit(picked)
                return True
            if event.type() == QEvent.MouseButtonDblClick:
                return True
            if event.type() == QEvent.MouseMove and not self._space_pan and self._pan is None:
                self._label.setCursor(Qt.CrossCursor)
                return True
        elif event.type() == QEvent.MouseButtonPress:
            self._suppress_context_until = 0.0
        if event.type() == QEvent.Wheel:
            if event.modifiers() & (Qt.ControlModifier | Qt.AltModifier):
                step = 1.12 if event.angleDelta().y() > 0 else 1 / 1.12
                self._zoom_at(self._scale * step, self._viewport_position(watched, event))
            else:
                self._wheel_scroll(event)
            return True
        if event.type() == QEvent.MouseButtonDblClick and event.button() == Qt.LeftButton:
            if (watched is self._label and (self._label.brush_diameter or self._label.lasso_tool)
                    and not self._space_pan):
                self._label.mousePressEvent(event)
                return True
            if watched is self._label and (self._label.region_creation or self._label.wand_tool or self._label.lasso_tool
                                           or self._label.style_brush
                                           or (self._label.text_tool and not self._space_pan)
                                           or self._label._region_hit(event.position()) is not None):
                return super().eventFilter(watched, event)
            self.set_zoom(None if self._zoom is not None or self._fit_width else 1.0)
            return True
        if (event.type() == QEvent.MouseButtonPress and self._zoom_tool
                and not self._space_pan and event.button() == Qt.LeftButton and watched is self._label):
            factor = self._scale / 1.6 if event.modifiers() & Qt.AltModifier else self._scale * 1.6
            self._zoom_at(factor, self._viewport_position(watched, event))
            return True
        if event.type() == QEvent.MouseButtonPress and (
                event.button() == Qt.MiddleButton
                or (event.button() == Qt.LeftButton and self._space_pan)):
            if self._label.lasso_tool:
                self.cancel_region_drag()
            self._pan = (QPointF(event.position()),
                         self._scroll.horizontalScrollBar().value(),
                         self._scroll.verticalScrollBar().value())
            viewport.setCursor(Qt.ClosedHandCursor)
            return True
        if event.type() == QEvent.MouseMove and self._pan is not None:
            start, left, top = self._pan
            self._scroll.horizontalScrollBar().setValue(
                round(left - (event.position().x() - start.x())))
            self._scroll.verticalScrollBar().setValue(
                round(top - (event.position().y() - start.y())))
            self.canvas_interaction.emit()
            return True
        if event.type() == QEvent.MouseButtonRelease and self._pan is not None:
            self._pan = None
            viewport.setCursor(Qt.OpenHandCursor if self._space_pan else Qt.ArrowCursor)
            if not self._space_pan:
                viewport.unsetCursor()
            return True
        return super().eventFilter(watched, event)

    def _viewport_position(self, watched, event):
        if watched is self._label:
            return QPointF(self._label.mapTo(self._scroll.viewport(), event.position().toPoint()))
        return event.position()

    def _wheel_scroll(self, event):
        delta = event.pixelDelta()
        if delta.isNull():
            angle = event.angleDelta()
            dx, dy = (angle.x() // 120) * 60, (angle.y() // 120) * 60
        else:
            dx, dy = delta.x(), delta.y()
        if event.modifiers() & Qt.ShiftModifier and dx == 0:
            dx, dy = dy, 0
        horizontal = self._scroll.horizontalScrollBar()
        vertical = self._scroll.verticalScrollBar()
        horizontal.setValue(horizontal.value() - dx)
        vertical.setValue(vertical.value() - dy)
        self.canvas_interaction.emit()

    def set_image(self, path):
        try:
            suffix = Path(path).suffix.lower()
            if suffix == '.pdf':
                self.set_pixmap(QPixmap.fromImage(render_pdf_preview(path, QSize(1600, 1600))))
            elif suffix == '.cbz':
                self.set_pixmap(QPixmap.fromImage(render_cbz_preview(path, QSize(1600, 1600))))
            else:
                reader = QImageReader(str(path))
                reader.setAutoTransform(True)
                self.set_pixmap(QPixmap.fromImage(reader.read()))
        except Exception as exc:
            self.clear(tr('无法预览：{_0}', _0=exc))

    def set_pixmap(self, pixmap, *, animate=True):
        was_scroll = self._stack.currentWidget() is self._scroll and not self._original.isNull()
        self._original = pixmap
        self._label.image_size = pixmap.size()
        if pixmap.isNull():
            self.clear(tr('无法读取图片'))
            return
        self._stack.setCurrentWidget(self._scroll)
        displayed = self._label.pixmap()
        if displayed is not None and not displayed.isNull():
            self._label.clear()
        self._update_scaled()
        if animate and not was_scroll:
            fade_in(self._scroll)
        elif not animate and self._scroll.graphicsEffect() is not None:
            fade_in(self._scroll, 0)

    def update_regions(self, image, regions):
        from PIL.ImageQt import ImageQt
        if not regions or self._original.isNull():
            return
        view_shared = (self._label._view_pixmap is not None
                       and self._label._view_pixmap.cacheKey() == self._original.cacheKey())
        displayed = self._label.pixmap()
        label_shared = (displayed is not None and not displayed.isNull()
                        and displayed.cacheKey() == self._original.cacheKey())
        del displayed
        if view_shared:
            self._label._view_pixmap = None
        if label_shared:
            prev_updates = self._label.updatesEnabled()
            self._label.setUpdatesEnabled(False)
            self._label.clear()
        try:
            painter = QPainter(self._original)
            try:
                for box in regions:
                    painter.drawImage(box[0], box[1], ImageQt(image.crop(box)))
            finally:
                painter.end()
        finally:
            if view_shared:
                self._label._view_pixmap = self._original
            if label_shared:
                self._label.setPixmap(self._original)
                self._label.setUpdatesEnabled(prev_updates)
        if getattr(self, '_continuous', False) and label_shared:
            self._label.update()
        else:
            self._update_scaled()

    def clear(self, text=tr('等待预览')):
        self.cancel_color_picking()
        self._original = QPixmap()
        self.set_region(None)
        self._label.set_regions([])
        self._label.clear()
        self._label.clear_view()
        self._empty_title.setText(tr(text))
        self._stack.setCurrentWidget(self._empty)

    def set_loading(self, message=''):
        """Decoding a page: keep the previous panel out of the way."""
        self.cancel_color_picking()
        self._state_title.setText(tr('正在加载页面…'))
        self._state_message.setText(message or tr('正在解码原图与排版数据'))
        self._state_bar.setVisible(True)
        self._retry_btn.setVisible(False)
        self._retry_slot = None
        if self._stack.currentWidget() is not self._state_panel:
            self._stack.setCurrentWidget(self._state_panel)
            fade_in(self._state_panel)

    def set_error(self, message, retry=None):
        self.cancel_color_picking()
        self._state_title.setText(tr('这一页没有打开'))
        self._state_message.setText(str(message))
        self._state_bar.setVisible(False)
        self._retry_slot = retry
        self._retry_btn.setVisible(retry is not None)
        self._stack.setCurrentWidget(self._state_panel)
        fade_in(self._state_panel)

    def _retry_failed_page(self):
        slot, self._retry_slot = self._retry_slot, None
        if slot is not None:
            slot()

    def set_zoom(self, factor=None):
        self.cancel_region_drag()
        self._zoom = None if factor is None else max(self.MIN_ZOOM, min(self.MAX_ZOOM, float(factor)))
        self._fit_width = False
        self._update_scaled()
        self.canvas_interaction.emit()
        self.zoom_changed.emit(None if self._zoom is None else self._scale)

    def set_space_pan(self, active):
        """Temporary Hand tool, the way Photoshop binds the Space bar."""
        if active and not self._space_pan and self._label.lasso_tool:
            self.cancel_region_drag()
        self._space_pan = bool(active)
        self._label.space_pan = self._space_pan
        self._update_canvas_cursor()

    def set_zoom_tool(self, active):
        """Photoshop-style Zoom tool: click to zoom in, Alt+click to zoom out."""
        self._zoom_tool = bool(active)
        self._update_canvas_cursor()

    def _update_canvas_cursor(self):
        if self._pan is not None:
            return
        if (self._color_picking or self._zoom_tool) and not self._space_pan:
            self._scroll.viewport().setCursor(Qt.CrossCursor)
            self._label.setCursor(Qt.CrossCursor)
        elif self._space_pan:
            self._scroll.viewport().setCursor(Qt.OpenHandCursor)
            self._label.setCursor(Qt.OpenHandCursor)
        else:
            self._scroll.viewport().unsetCursor()
            self._label.unsetCursor()

    def set_color_picking(self, active):
        self.cancel_region_drag()
        self._color_picking = bool(active) and not self._original.isNull()
        self.set_region(self._label.region, editable=self._label.region_editable)
        if self._color_picking:
            self._label.setFocus(Qt.OtherFocusReason)
        self._update_canvas_cursor()

    def cancel_color_picking(self):
        if self._color_picking:
            self.set_color_picking(False)
            self.color_pick_canceled.emit()

    def hideEvent(self, event):
        self.cancel_color_picking()
        super().hideEvent(event)

    def set_fit_width(self):
        self.cancel_region_drag()
        self._zoom = None
        self._fit_width = True
        self._update_scaled()
        self.canvas_interaction.emit()
        self.zoom_changed.emit('width')

    def zoom_by(self, factor):
        self._zoom_at(self._scale * factor, QPointF(self._scroll.viewport().rect().center()))

    def _zoom_at(self, factor, position):
        """Zoom around a viewport point so the page pixel under it stays put."""
        if self._original.isNull():
            return
        position = QPointF(position)
        page = self._label.page_rect()
        if page.isEmpty():
            return
        if self._label.brush_diameter or self._label.lasso_tool:
            self.cancel_region_drag()
        horizontal = self._scroll.horizontalScrollBar()
        vertical = self._scroll.verticalScrollBar()
        image_x = (position.x() + horizontal.value() - page.left()) / self._scale
        image_y = (position.y() + vertical.value() - page.top()) / self._scale
        self._zoom = max(self.MIN_ZOOM, min(self.MAX_ZOOM, float(factor)))
        self._fit_width = False
        self._update_scaled()
        page = self._label.page_rect()
        horizontal.setValue(round(page.left() + image_x * self._scale - position.x()))
        vertical.setValue(round(page.top() + image_y * self._scale - position.y()))
        self.canvas_interaction.emit()
        self.zoom_changed.emit(self._scale)

    def set_region_creation(self, enabled, *, restore=True):
        self.cancel_region_drag()
        self._label.region_creation = enabled
        self._label.rectangle_restore_allowed = restore
        self._label.bubble_creation = False
        self.set_region(None)

    def set_bubble_creation(self, enabled):
        self.cancel_region_drag()
        self._label.bubble_creation = bool(enabled)
        self._label.region_creation = False
        self.set_region(None)

    def set_regions(self, regions, visible=True):
        """All text boxes of the page, in image coordinates; click to select."""
        self._label.set_regions(regions, visible)

    def set_selected_regions(self, indices):
        new_selected = set(indices)
        if new_selected == getattr(self, '_selected_regions', None) and self._label.selected_indices == new_selected:
            return
        self._selected_regions = new_selected
        self._label.selected_indices = self._selected_regions
        self._label.update()

    def set_region(self, box=None, *, editable=False, pulse=True):
        """Canvas-only selection guide; never alter the rendered/exported pixels."""
        prev_box = self._label.region
        prev_editable = self._label.region_editable
        new_box = tuple(box) if box is not None else None
        self._label.region = new_box
        self._label.region_editable = editable and box is not None
        self._update_canvas_focus()
        tip = (tr('拖动边角调整蒙版大小，框内拖动位置；Esc 恢复本次拖动前的范围')
               if self._label.region_editable else '')
        if self._label.toolTip() != tip:
            self._label.setToolTip(tip)
        if (not self._label.region_editable and not self._label.region_creation
                and not self._label.bubble_creation and not self._label.brush_diameter
                and not self._label.lasso_tool):
            self.cancel_region_drag()
        if pulse and new_box is not None and new_box != prev_box and self._label._region_drag is None:
            self._label.trigger_select_pulse()
        if new_box != prev_box or self._label.region_editable != prev_editable:
            self._label.update()

    def _update_canvas_focus(self):
        policy = (Qt.StrongFocus if (
            self._label.region_editable or self._label.region_creation or self._label.bubble_creation
            or self._label.text_tool or self._label.brush_diameter or self._label.wand_tool
            or self._label.lasso_tool or self._label.style_brush or self._color_picking) else Qt.NoFocus)
        if self._label.focusPolicy() != policy:
            self._label.setFocusPolicy(policy)

    def cancel_region_drag(self):
        self._label.cancel_region_drag()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._art.setVisible(self.height() >= 230 and self.width() >= 620)
        self._hint.setVisible(self.height() >= 170)
        self._update_scaled()

    @staticmethod
    def _map_point_between(src: QWidget, dst: QWidget, pt):
        win = dst.window()
        if win is not None and src.window() is win:
            return dst.mapFrom(win, src.mapTo(win, pt))
        return dst.mapFromGlobal(src.mapToGlobal(pt))

    def page_rect_in(self, target_widget: QWidget) -> QRect | None:
        """Return the visible displayed manga page rect in target_widget coords, or None when empty."""
        if (not isValid(self) or not self.isVisible() or self._original.isNull()
                or target_widget is None or not isValid(target_widget)):
            return None
        current = self._stack.currentWidget()
        if current is self._empty or current is self._state_panel:
            return None
        if getattr(self, '_continuous', False) and hasattr(self, '_strip_scroll'):
            viewport = self._strip_scroll.viewport()
            if not viewport.isVisible():
                return None
            combined = QRect()
            for canvas in getattr(self, '_canvas_keys', {}):
                if not isValid(canvas) or not canvas.isVisible():
                    continue
                rect = canvas.rect()
                if rect.isEmpty():
                    continue
                tl = canvas.mapTo(viewport, rect.topLeft())
                clipped = QRect(tl, rect.size()).intersected(viewport.rect())
                if not clipped.isEmpty():
                    combined = clipped if combined.isEmpty() else combined.united(clipped)
            if combined.isEmpty():
                return None
            return QRect(self._map_point_between(viewport, target_widget, combined.topLeft()), combined.size())
        viewport = self._scroll.viewport()
        if not viewport.isVisible():
            return None
        page = self._label.page_rect()
        if page.isEmpty():
            return None
        aligned = page.toAlignedRect()
        tl_vp = self._label.mapTo(viewport, aligned.topLeft())
        clipped = QRect(tl_vp, aligned.size()).intersected(viewport.rect())
        if clipped.isEmpty():
            return None
        return QRect(self._map_point_between(viewport, target_widget, clipped.topLeft()), clipped.size())

    def _update_scaled(self):
        if self._original.isNull():
            return
        viewport = self._scroll.viewport().size()
        width = max(1, self._original.width())
        height = max(1, self._original.height())
        if self._zoom is not None:
            scale = max(self.MIN_ZOOM, min(self.MAX_ZOOM, float(self._zoom)))
        elif self._fit_width:
            scale = max(self.MIN_ZOOM, (viewport.width() - 24) / width)
        else:
            scale = min((viewport.width() - 24) / width, (viewport.height() - 24) / height)
            scale = max(self.MIN_ZOOM, scale)
        self._scale = scale
        self._label.set_view(self._original, scale, viewport)
