"""Festive Christmas overlays ("雪夜特刊"): garland, brand star, snowfall, and celebration.

All overlays are strictly mouse-transparent (WA_TransparentForMouseEvents, NoFocus),
derive every color from active theme() tokens (zero hardcoded colors), draw and run
nothing (zero active timers) outside the Christmas skin, respect reduced_motion(),
and pause looping animations when minimized or unfocused for 30 seconds.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import math
import random
from typing import Callable, Hashable
from weakref import ref as weakref

from PySide6.QtCore import (
    QElapsedTimer,
    QEvent,
    QObject,
    QPoint,
    QPointF,
    QRect,
    QRectF,
    QTimer,
    Qt,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetricsF,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
    QRadialGradient,
    QRegion,
)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QApplication,
    QLabel,
    QLineEdit,
    QMenu,
    QPlainTextEdit,
    QSizePolicy,
    QTextEdit,
    QWidget,
)
from shiboken6 import isValid

from ..i18n import tr
from . import theme as theme_module
from .motion import _set_motion_frozen, reduced_motion, watch_motion_state
from .theme import display_font, skin_icon_path, theme, theme_changed, theme_name, ui_font

DEFAULT_FESTIVE_SEED = 20261225
UNFOCUSED_PAUSE_MS = 30_000

_FESTIVE_FROZEN = False
_FESTIVE_SEED = DEFAULT_FESTIVE_SEED
_FESTIVE_OVERLAYS: list[weakref] = []


def is_christmas_decor() -> bool:
    """Return True only when the active theme enables Christmas decorations."""
    return theme().get('decor') == 'christmas'


def festive_bulb_colors(palette: dict | None = None) -> tuple[QColor, QColor, QColor, QColor]:
    """Return the 4-color festive bulb cycle [accentLine, candle, pine, ice] from theme tokens."""
    theme_fn = getattr(theme_module, 'festive_bulb_colors', None)
    if callable(theme_fn):
        raw = theme_fn(palette) if palette is not None else theme_fn()
        return tuple(c if isinstance(c, QColor) else QColor(c) for c in raw)
    pal = theme() if palette is None else palette
    ice = pal.get('ice', pal['snow'])
    return (
        QColor(pal['accentLine']),
        QColor(pal['candle']),
        QColor(pal['pine']),
        QColor(ice),
    )


def set_festive_freeze(frozen: bool, seed: int = DEFAULT_FESTIVE_SEED) -> None:
    """Freeze or unfreeze festive animations & snowfall with a deterministic random seed."""
    global _FESTIVE_FROZEN, _FESTIVE_SEED
    _FESTIVE_FROZEN = bool(frozen)
    _FESTIVE_SEED = int(seed)
    _set_motion_frozen(_FESTIVE_FROZEN)
    _notify_festive_overlays(reason='freeze')


def is_festive_frozen() -> bool:
    return _FESTIVE_FROZEN


def festive_seed() -> int:
    return _FESTIVE_SEED


def _register_festive_overlay(widget: _FestiveOverlayBase) -> None:
    for ref in _FESTIVE_OVERLAYS:
        if ref() is widget:
            return
    _FESTIVE_OVERLAYS.append(weakref(widget))


def _notify_festive_overlays(*, reason: str = 'theme') -> None:
    alive: list[weakref] = []
    for ref in _FESTIVE_OVERLAYS:
        widget = ref()
        if widget is None or not isValid(widget):
            continue
        alive.append(ref)
        widget._on_environment_changed(reason)
    _FESTIVE_OVERLAYS[:] = alive


theme_changed.changed.connect(lambda *_: _notify_festive_overlays(reason='theme'))


def _with_alpha(c: QColor, alpha: int) -> QColor:
    out = QColor(c)
    out.setAlpha(max(0, min(255, int(alpha))))
    return out


def _mix_color(c1: QColor, c2: QColor, t: float) -> QColor:
    a = max(0.0, min(1.0, float(t)))
    return QColor(
        int(round(c1.red() + (c2.red() - c1.red()) * a)),
        int(round(c1.green() + (c2.green() - c1.green()) * a)),
        int(round(c1.blue() + (c2.blue() - c1.blue()) * a)),
        int(round(c1.alpha() + (c2.alpha() - c1.alpha()) * a)),
    )


def _star_polygon(
    cx: float,
    cy: float,
    outer_r: float,
    inner_r: float,
    points: int = 5,
    start_angle: float = -math.pi * 0.5,
) -> QPolygonF:
    verts: list[QPointF] = []
    step = math.pi / points
    for idx in range(points * 2):
        radius = outer_r if idx % 2 == 0 else inner_r
        angle = start_angle + idx * step
        verts.append(QPointF(cx + math.cos(angle) * radius, cy + math.sin(angle) * radius))
    return QPolygonF(verts)


@lru_cache(maxsize=32)
def _cached_svg_renderer(path_str: str) -> QSvgRenderer:
    return QSvgRenderer(path_str)


def _painter_dpr(painter: QPainter) -> float:
    dev = painter.device()
    if dev is not None and hasattr(dev, 'devicePixelRatioF'):
        return max(1.0, float(dev.devicePixelRatioF()))
    return 1.0


@lru_cache(maxsize=128)
def _cached_svg_pixmap(path_str: str, w_px: int, h_px: int) -> QPixmap:
    renderer = _cached_svg_renderer(path_str)
    pix = QPixmap(max(1, w_px), max(1, h_px))
    pix.fill(Qt.transparent)
    if renderer.isValid():
        p = QPainter(pix)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        renderer.render(p, QRectF(0.0, 0.0, float(pix.width()), float(pix.height())))
        p.end()
    return pix


def _render_skin_svg_cached(painter: QPainter, name: str, rect: QRectF, *, skin: str = 'christmas') -> bool:
    path = skin_icon_path(name, mode=theme_name(), skin=skin, fallback=False)
    if path is None:
        return False
    dpr = _painter_dpr(painter)
    w_px = max(1, int(round(rect.width() * dpr)))
    h_px = max(1, int(round(rect.height() * dpr)))
    pix = _cached_svg_pixmap(str(path), w_px, h_px)
    if pix.isNull():
        return False
    painter.drawPixmap(rect, pix, QRectF(0.0, 0.0, float(pix.width()), float(pix.height())))
    return True


def _skin_svg_renderer(name: str, *, skin: str = 'christmas') -> QSvgRenderer | None:
    path = skin_icon_path(name, mode=theme_name(), skin=skin, fallback=False)
    if path is None:
        return None
    renderer = _cached_svg_renderer(str(path))
    return renderer if renderer.isValid() else None


def _draw_santa_hat(
    painter: QPainter,
    rect: QRectF,
    *,
    angle_deg: float = -18.0,
    shadow: bool = False,
) -> None:
    """Render a crisp tilted Santa hat from skin SVG with palette-token vector fallback."""
    if rect.width() <= 2.0 or rect.height() <= 2.0:
        return
    pal = theme()
    dark = theme_name() == 'dark'
    w, h = rect.width(), rect.height()
    local = QRectF(-w * 0.5, -h * 0.5, w, h)

    painter.save()
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
    painter.translate(rect.center())
    painter.rotate(angle_deg)

    if shadow:
        sh_col = QColor(pal['workspace'] if dark else pal['ink'])
        painter.setPen(Qt.NoPen)
        painter.setBrush(_with_alpha(sh_col, 72 if dark else 34))
        painter.drawEllipse(QPointF(0.0, h * 0.16), w * 0.42, h * 0.24)

    if _render_skin_svg_cached(painter, 'santa-hat', local):
        painter.restore()
        return

    # Crisp palette-token vector fallback (zero hardcoded colors).
    accent = QColor(pal['accent'])
    outline = QColor(pal['accentLine'] if dark else pal['ink'])
    fur = QColor(pal['accentInk'] if dark else pal['paper'])
    brim_stroke = QColor(pal['paper'] if dark else pal['ink'])
    sx, sy = w / 24.0, h / 24.0

    def pt(x: float, y: float) -> QPointF:
        return QPointF(-w * 0.5 + x * sx, -h * 0.5 + y * sy)

    cone = QPainterPath()
    cone.moveTo(pt(4.6, 15.4))
    cone.cubicTo(pt(5.4, 9.6), pt(8.8, 5.2), pt(13.0, 5.4))
    cone.cubicTo(pt(16.0, 5.5), pt(18.2, 7.8), pt(19.4, 11.4))
    cone.lineTo(pt(16.3, 12.4))
    cone.cubicTo(pt(15.5, 10.5), pt(14.3, 9.7), pt(13.1, 10.1))
    cone.cubicTo(pt(14.7, 11.8), pt(15.8, 13.6), pt(16.2, 15.4))
    cone.closeSubpath()
    painter.setBrush(accent)
    painter.setPen(QPen(outline, max(1.0, 1.5 * sx), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    painter.drawPath(cone)

    painter.setBrush(fur)
    painter.setPen(QPen(brim_stroke, max(0.9, 1.35 * sx), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    painter.drawEllipse(pt(19.3, 13.2), 2.5 * sx, 2.5 * sy)
    painter.drawRoundedRect(
        QRectF(pt(3.2, 15.0), pt(17.4, 19.4)),
        2.2 * sx,
        2.2 * sy,
    )
    painter.restore()


def _draw_holly_sprig(painter: QPainter, rect: QRectF, *, angle_deg: float = 0.0) -> None:
    """Render a crisp holly sprig from skin SVG with palette-token vector fallback."""
    if rect.width() <= 2.0 or rect.height() <= 2.0:
        return
    w, h = rect.width(), rect.height()
    local = QRectF(-w * 0.5, -h * 0.5, w, h)
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
    painter.translate(rect.center())
    if angle_deg:
        painter.rotate(angle_deg)

    if _render_skin_svg_cached(painter, 'holly', local):
        painter.restore()
        return

    pal = theme()
    dark = theme_name() == 'dark'
    pine = QColor(pal['pine'])
    berry = QColor(pal['accentLine'] if dark else pal['accent'])
    stroke = QColor(pal['paper'] if dark else pal['ink'])
    painter.setBrush(pine)
    painter.setPen(QPen(stroke, max(0.85, w * 0.06), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    for sign in (-1.0, 1.0):
        leaf = QPainterPath()
        leaf.moveTo(0.0, 0.0)
        leaf.cubicTo(sign * w * 0.20, -h * 0.24, sign * w * 0.44, -h * 0.14, sign * w * 0.46, h * 0.12)
        leaf.cubicTo(sign * w * 0.30, h * 0.26, sign * w * 0.12, h * 0.22, 0.0, 0.0)
        painter.drawPath(leaf)
    painter.setBrush(berry)
    for bx, by, br in ((-0.10, 0.02, 0.10), (0.10, 0.02, 0.10), (0.0, -0.11, 0.11)):
        painter.drawEllipse(QPointF(bx * w, by * h), br * w, br * h)
    painter.restore()


def _draw_mini_bow(painter: QPainter, rect: QRectF) -> None:
    """Render a crisp cranberry red ribbon bow from skin SVG with vector fallback."""
    if rect.width() <= 2.0 or rect.height() <= 2.0:
        return
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
    if _render_skin_svg_cached(painter, 'bow', rect):
        painter.restore()
        return

    pal = theme()
    dark = theme_name() == 'dark'
    accent = QColor(pal['accent'])
    outline = QColor(pal['accentLine'] if dark else pal['ink'])
    knot_fill = QColor(pal['accentLine'] if dark else pal['accent'])
    cx, cy = rect.center().x(), rect.center().y()
    hw, hh = rect.width() * 0.42, rect.height() * 0.34
    painter.setBrush(accent)
    painter.setPen(QPen(outline, max(0.9, rect.width() * 0.08), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    # Ribbon tails
    for sign in (-1.0, 1.0):
        tail = QPolygonF([
            QPointF(cx, cy + hh * 0.1),
            QPointF(cx + sign * hw * 0.78, cy + hh * 1.12),
            QPointF(cx + sign * hw * 0.36, cy + hh * 1.02),
            QPointF(cx + sign * hw * 0.18, cy + hh * 1.24),
        ])
        painter.drawPolygon(tail)
    # Left & right loops
    for sign in (-1.0, 1.0):
        loop = QPainterPath()
        loop.moveTo(cx, cy)
        loop.cubicTo(cx + sign * hw * 0.32, cy - hh * 1.05, cx + sign * hw * 1.12, cy - hh * 0.72, cx + sign * hw, cy)
        loop.cubicTo(cx + sign * hw * 1.08, cy + hh * 0.68, cx + sign * hw * 0.32, cy + hh * 0.85, cx, cy)
        painter.drawPath(loop)
    painter.setBrush(knot_fill)
    knot_r = max(1.6, rect.width() * 0.14)
    painter.drawRoundedRect(QRectF(cx - knot_r, cy - knot_r, knot_r * 2.0, knot_r * 2.0), 1.0, 1.0)
    painter.restore()


def _draw_hanging_bauble_bubble(painter: QPainter, rect: QRectF) -> None:
    """Render a tiny manga speech-bubble bauble ornament for wide garland dips."""
    if rect.width() <= 2.0 or rect.height() <= 2.0:
        return
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
    if _render_skin_svg_cached(painter, 'bauble-bubble', rect):
        painter.restore()
        return

    pal = theme()
    candle = QColor(pal['candle'])
    fill = QColor(pal['elevated'])
    stroke = QColor(pal['ink'])
    cx = rect.center().x()
    painter.setPen(Qt.NoPen)
    painter.setBrush(candle)
    painter.drawRoundedRect(QRectF(cx - rect.width() * 0.18, rect.top(), rect.width() * 0.36, rect.height() * 0.24), 0.8, 0.8)
    painter.setBrush(fill)
    painter.setPen(QPen(stroke, 1.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    body = QRectF(rect.left() + 1.0, rect.top() + rect.height() * 0.22, rect.width() - 2.0, rect.height() * 0.68)
    painter.drawEllipse(body)
    painter.restore()


def _draw_snowflake_vector(
    painter: QPainter,
    cx: float,
    cy: float,
    radius: float,
    color: QColor,
    angle_rad: float = 0.0,
    core_color: QColor | None = None,
) -> None:
    """Draw a crisp 6-point branched vector snowflake crystal with subtle diamond center."""
    pen = QPen(color, max(0.85, radius * 0.25), Qt.SolidLine, Qt.RoundCap)
    painter.setPen(pen)
    painter.setBrush(Qt.NoBrush)
    branch_start = radius * 0.54
    branch_len = radius * 0.36
    for arm in range(3):
        theta = angle_rad + arm * (math.pi / 3.0)
        dx = math.cos(theta) * radius
        dy = math.sin(theta) * radius
        painter.drawLine(QPointF(cx - dx, cy - dy), QPointF(cx + dx, cy + dy))
        if radius >= 2.2:
            for sign in (-1.0, 1.0):
                bx = cx + math.cos(theta) * branch_start * sign
                by = cy + math.sin(theta) * branch_start * sign
                for delta in (-0.64, 0.64):
                    tip_theta = theta + delta
                    tx = bx + math.cos(tip_theta) * branch_len * sign
                    ty = by + math.sin(tip_theta) * branch_len * sign
                    painter.drawLine(QPointF(bx, by), QPointF(tx, ty))
    if radius >= 2.4:
        diamond_r = radius * 0.32
        diamond = QPolygonF([
            QPointF(cx + math.cos(angle_rad + idx * (math.pi * 0.5)) * diamond_r,
                    cy + math.sin(angle_rad + idx * (math.pi * 0.5)) * diamond_r)
            for idx in range(4)
        ])
        painter.setPen(QPen(color, max(0.7, radius * 0.16), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.setBrush(core_color if core_color is not None else _with_alpha(color, 130))
        painter.drawPolygon(diamond)


_SNOWFLAKE_ANGLE_STEPS = 12
_SNOWFLAKE_SECTOR = math.pi / 3.0


@lru_cache(maxsize=256)
def _cached_snowflake_sprite(
    rad_q: int,
    ang_idx: int,
    dpr_tenth: int,
    rgba: int,
    core_rgba: int,
) -> tuple[QPixmap, float]:
    radius = rad_q / 4.0
    dpr = max(1.0, dpr_tenth / 10.0)
    half_logical = float(math.ceil(radius + 2.0))
    size_logical = half_logical * 2.0
    px_size = max(2, int(round(size_logical * dpr)))
    pix = QPixmap(px_size, px_size)
    pix.fill(Qt.transparent)
    pix.setDevicePixelRatio(dpr)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing, True)
    angle_rad = (ang_idx / float(_SNOWFLAKE_ANGLE_STEPS)) * _SNOWFLAKE_SECTOR
    _draw_snowflake_vector(
        p,
        half_logical,
        half_logical,
        radius,
        QColor.fromRgba(rgba),
        angle_rad,
        core_color=QColor.fromRgba(core_rgba),
    )
    p.end()
    return pix, half_logical


def _draw_snowflake_sprite(
    painter: QPainter,
    cx: float,
    cy: float,
    radius: float,
    color: QColor,
    angle_rad: float = 0.0,
    core_color: QColor | None = None,
) -> None:
    """Blit a DPR-aware pre-rendered 6-fold symmetric snowflake sprite."""
    rad_q = max(4, int(round(radius * 4.0)))
    ang_idx = int(round(((angle_rad % _SNOWFLAKE_SECTOR) / _SNOWFLAKE_SECTOR) * _SNOWFLAKE_ANGLE_STEPS)) % _SNOWFLAKE_ANGLE_STEPS
    dpr_tenth = max(10, int(round(_painter_dpr(painter) * 10.0)))
    core = core_color if core_color is not None else _with_alpha(color, 130)
    pix, half = _cached_snowflake_sprite(rad_q, ang_idx, dpr_tenth, color.rgba(), core.rgba())
    painter.drawPixmap(QPointF(cx - half, cy - half), pix)


class _FestiveOverlayBase(QWidget):
    """Shared lifecycle, mouse-transparency, reduced-motion, freeze, and window-pause base."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setFocusPolicy(Qt.NoFocus)

        self._unfocused_pause_ms = UNFOCUSED_PAUSE_MS
        self._window_minimized = False
        self._unfocused_paused = False
        self._watched_window: QWidget | None = None

        self._unfocus_timer = QTimer(self)
        self._unfocus_timer.setSingleShot(True)
        self._unfocus_timer.timeout.connect(self._on_unfocus_timeout)

        _register_festive_overlay(self)
        watch_motion_state(self, '_on_motion_state_changed')
        self._attach_window_watcher()

    def set_unfocused_pause_ms(self, ms: int) -> None:
        """Configure the unfocused auto-pause delay (default 30,000 ms)."""
        self._unfocused_pause_ms = max(0, int(ms))

    def is_window_paused(self) -> bool:
        return self._window_minimized or self._unfocused_paused

    def _can_animate_loop(self) -> bool:
        return (
            is_christmas_decor()
            and not reduced_motion()
            and not is_festive_frozen()
            and self.isVisible()
            and not self._window_minimized
            and not self._unfocused_paused
        )

    def _should_arm_unfocus_timer(self) -> bool:
        return (
            is_christmas_decor()
            and not reduced_motion()
            and not is_festive_frozen()
            and self.isVisible()
            and not self._window_minimized
        )

    def _attach_window_watcher(self) -> None:
        win = self.window()
        if win is self._watched_window:
            return
        if self._watched_window is not None and isValid(self._watched_window):
            self._watched_window.removeEventFilter(self)
        self._watched_window = win if (win is not None and isValid(win) and win is not self) else None
        if self._watched_window is not None:
            self._watched_window.installEventFilter(self)
            self._window_minimized = bool(self._watched_window.windowState() & Qt.WindowMinimized)
        else:
            self._window_minimized = False

    def _on_unfocus_timeout(self) -> None:
        if not isValid(self):
            return
        self._unfocused_paused = True
        self._sync_animation_state()

    def _on_motion_state_changed(self) -> None:
        if not isValid(self):
            return
        self._on_environment_changed('motion')

    def _on_environment_changed(self, reason: str) -> None:
        if not is_christmas_decor() or reduced_motion() or is_festive_frozen():
            self._unfocus_timer.stop()
        self._sync_animation_state()
        self.update()

    def _sync_animation_state(self) -> None:
        raise NotImplementedError

    def _all_timers(self) -> tuple[QTimer, ...]:
        return (self._unfocus_timer,)

    def active_timer_count(self) -> int:
        return sum(1 for t in self._all_timers() if t is not None and isValid(t) and t.isActive())

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._attach_window_watcher()
        self._sync_animation_state()

    def hideEvent(self, event) -> None:
        self._unfocus_timer.stop()
        super().hideEvent(event)
        self._sync_animation_state()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.ParentChange:
            self._attach_window_watcher()
            self._sync_animation_state()

    def eventFilter(self, watched: QObject | None, event: QEvent) -> bool:
        if watched is not None and watched is self._watched_window and isValid(self):
            etype = event.type()
            if etype == QEvent.WindowStateChange:
                self._window_minimized = bool(watched.windowState() & Qt.WindowMinimized)
                if self._window_minimized:
                    self._unfocus_timer.stop()
                self._sync_animation_state()
            elif etype == QEvent.WindowDeactivate:
                if self._should_arm_unfocus_timer():
                    if self._unfocused_pause_ms == 0:
                        self._on_unfocus_timeout()
                    else:
                        self._unfocus_timer.start(self._unfocused_pause_ms)
            elif etype == QEvent.WindowActivate:
                self._unfocus_timer.stop()
                if self._unfocused_paused:
                    self._unfocused_paused = False
                    self._sync_animation_state()
            elif etype == QEvent.Hide:
                self._unfocus_timer.stop()
                self._window_minimized = True
                self._sync_animation_state()
            elif etype == QEvent.Show:
                self._window_minimized = bool(watched.windowState() & Qt.WindowMinimized)
                self._sync_animation_state()
        return super().eventFilter(watched, event)


# ---------------------------------------------------------------------------
# 1. Topbar Garland Strip
# ---------------------------------------------------------------------------

class GarlandStrip(_FestiveOverlayBase):
    """Lush evergreen pine-bough garland across the topbar bottom edge (22px wide / 14px narrow)."""

    WIDE_HEIGHT = 22
    NARROW_HEIGHT = 14
    HEIGHT = WIDE_HEIGHT
    NARROW_BREAKPOINT = 960
    FRAME_INTERVAL_MS = 33

    def __init__(self, parent: QWidget | None = None) -> None:
        self._bulb_count = 0
        self._breathing: dict[int, tuple[float, float]] = {}
        self._timer: QTimer | None = None
        self._static_cache_key: tuple | None = None
        self._static_pixmap: QPixmap | None = None
        self._breathing_specs: list[tuple[int, float, float, QRect]] = []
        super().__init__(parent)
        self._clock = QElapsedTimer()
        self._clock.start()
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.setInterval(self.FRAME_INTERVAL_MS)
        self._timer.timeout.connect(self._tick)

        init_w = parent.width() if (parent is not None and isValid(parent) and parent.width() > 0) else self.NARROW_BREAKPOINT
        self.setFixedHeight(self.height_for_width(init_w))
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self._rebuild_bulbs(max(1, init_w))
        self._sync_animation_state()

    @classmethod
    def height_for_width(cls, width: int) -> int:
        return cls.WIDE_HEIGHT if width >= cls.NARROW_BREAKPOINT else cls.NARROW_HEIGHT

    @classmethod
    def swag_count_for_width(cls, width: int) -> int:
        if width < cls.NARROW_BREAKPOINT:
            return 0
        if width < 1120:
            return 3
        if width < 1340:
            return 4
        return 5

    @classmethod
    def bulb_count_for_width(cls, width: int) -> int:
        if width < cls.NARROW_BREAKPOINT:
            return max(6, min(12, int(round(max(1, width) / 78.0))))
        swags = cls.swag_count_for_width(width)
        # 4 symmetric bulbs per swag (6 for 3 swags at 960-1119px) -> always 16..20 bulbs in wide mode.
        per_swag = 6 if swags == 3 else 4
        return swags * per_swag

    def uses_sag(self, width: int | None = None) -> bool:
        w = self.width() if width is None else int(width)
        return w >= self.NARROW_BREAKPOINT

    def swag_count(self, width: int | None = None) -> int:
        w = self.width() if width is None else int(width)
        return self.swag_count_for_width(w)

    def bulb_count(self) -> int:
        return self._bulb_count

    def breathing_indices(self) -> tuple[int, ...]:
        return tuple(sorted(self._breathing))

    def _rebuild_bulbs(self, width: int) -> None:
        count = self.bulb_count_for_width(width)
        if count == self._bulb_count and self._breathing:
            return
        self._bulb_count = count
        rng = random.Random(festive_seed() + count * 31) if is_festive_frozen() else random.Random()
        n_breathe = 3 if count >= 10 else 2
        chosen = rng.sample(range(count), min(n_breathe, count))
        self._breathing = {
            idx: (rng.uniform(2400.0, 4000.0), rng.uniform(0.0, math.tau))
            for idx in chosen
        }
        self._static_cache_key = None

    def _all_timers(self) -> tuple[QTimer, ...]:
        return (self._timer, self._unfocus_timer)

    def _sync_animation_state(self) -> None:
        if not isValid(self) or self._timer is None:
            return
        if self._can_animate_loop():
            if not self._timer.isActive():
                self._clock.restart()
                self._timer.start()
        else:
            self._timer.stop()

    def _on_environment_changed(self, reason: str) -> None:
        self._static_cache_key = None
        if reason == 'freeze':
            self._bulb_count = 0
            self._rebuild_bulbs(max(1, self.width()))
        super()._on_environment_changed(reason)

    def _tick(self) -> None:
        if not isValid(self) or not self._can_animate_loop():
            self._timer.stop()
            return
        if self._static_pixmap is not None and self._breathing_specs:
            dirty = QRegion()
            for _idx, _bx, _wy, rect in self._breathing_specs:
                dirty = dirty.united(rect)
            if not dirty.isEmpty():
                self.update(dirty)
                return
        self.update()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        w = max(1, self.width())
        target_h = self.height_for_width(w)
        if self.minimumHeight() != target_h or self.maximumHeight() != target_h:
            self.setFixedHeight(target_h)
        self._rebuild_bulbs(w)

    def _swag_y(self, u: float, *, y_peak: float, y_dip: float) -> float:
        return y_peak + (y_dip - y_peak) * 4.0 * u * (1.0 - u)

    def _wire_y(self, t: float, *, sag: bool) -> float:
        if not sag:
            return 3.4
        n_swags = max(3, self.swag_count())
        u = (t * n_swags) % 1.0
        return self._swag_y(u, y_peak=3.2, y_dip=10.6)

    def _bulb_brightness(self, idx: int, elapsed_ms: float) -> float:
        if idx not in self._breathing or not self._can_animate_loop():
            return 1.0
        period_ms, phase = self._breathing[idx]
        wave = math.sin(math.tau * (elapsed_ms / period_ms) + phase)
        return 0.8 + 0.2 * wave

    def _paint_pine_bough_segment(
        self,
        p: QPainter,
        x0: float,
        x1: float,
        h: float,
        *,
        y_peak: float,
        y_dip: float,
        pine_dark: QColor,
        pine_mid: QColor,
        pine_light: QColor,
        frost_tip: QColor,
        shadow_col: QColor,
        needle_len: float,
        spine_w: float,
    ) -> None:
        span = max(1.0, x1 - x0)
        sag_delta = y_dip - y_peak

        # Soft drop shadow + lush dark pine spine along the curve.
        spine = QPainterPath()
        spine.moveTo(x0, y_peak)
        if abs(sag_delta) > 0.1:
            ctrl_y = 2.0 * y_dip - y_peak
            spine.quadTo((x0 + x1) * 0.5, ctrl_y, x1, y_peak)
        else:
            spine.lineTo(x1, y_peak)

        p.save()
        p.translate(0.0, 1.1)
        p.setPen(QPen(shadow_col, spine_w + 1.2, Qt.SolidLine, Qt.RoundCap))
        p.setBrush(Qt.NoBrush)
        p.drawPath(spine)
        p.restore()

        p.setPen(QPen(pine_dark, spine_w, Qt.SolidLine, Qt.RoundCap))
        p.setBrush(Qt.NoBrush)
        p.drawPath(spine)

        # Layered evergreen pine needles splayed forward along the swag curve.
        steps = max(10, int(span / 4.2))
        pen_dark = QPen(pine_dark, max(1.15, spine_w * 0.42), Qt.SolidLine, Qt.RoundCap)
        pen_mid = QPen(pine_mid, max(1.0, spine_w * 0.36), Qt.SolidLine, Qt.RoundCap)
        pen_light = QPen(pine_light, max(0.85, spine_w * 0.28), Qt.SolidLine, Qt.RoundCap)
        pen_frost = QPen(frost_tip, 0.85, Qt.SolidLine, Qt.RoundCap)

        for i in range(steps + 1):
            u = i / float(steps)
            px = x0 + u * span
            py = self._swag_y(u, y_peak=y_peak, y_dip=y_dip)
            dy_du = sag_delta * 4.0 * (1.0 - 2.0 * u)
            tangent = math.atan2(dy_du, span)
            # Deterministic subtle natural variation without frame jitter.
            jitter = ((i * 37) % 7 - 3) * 0.045
            scale = 0.86 + ((i * 19) % 5) * 0.07

            # Pass 1: deeper dark back needles
            p.setPen(pen_dark)
            for side in (-1.0, 1.0):
                ang = tangent + side * (0.82 + jitter)
                ln = needle_len * 1.12 * scale
                ex = px + math.cos(ang) * ln
                ey = max(0.7, min(h - 1.2, py + math.sin(ang) * ln))
                p.drawLine(QPointF(px, py), QPointF(ex, ey))

            # Pass 2: rich mid-green needles
            p.setPen(pen_mid)
            for side in (-1.0, 1.0):
                ang = tangent + side * (0.56 - jitter * 0.8)
                ln = needle_len * 0.95 * scale
                ex = px + math.cos(ang) * ln
                ey = max(0.7, min(h - 1.2, py + math.sin(ang) * ln))
                p.drawLine(QPointF(px, py), QPointF(ex, ey))

            # Pass 3: sunlit/frosted highlight needle tips
            if i % 2 == 0:
                p.setPen(pen_light)
                side = -1.0 if (i % 4 == 0) else 1.0
                ang = tangent + side * (0.44 + jitter * 0.5)
                ln = needle_len * 0.78 * scale
                ex = px + math.cos(ang) * ln
                ey = max(0.7, min(h - 1.2, py + math.sin(ang) * ln))
                p.drawLine(QPointF(px, py), QPointF(ex, ey))

            if i % 5 == 2:
                p.setPen(pen_frost)
                ang = tangent - 0.68
                ln = needle_len * 0.56
                ex = px + math.cos(ang) * ln
                ey = max(0.8, min(h - 1.4, py + math.sin(ang) * ln))
                p.drawLine(QPointF(px, py), QPointF(ex, ey))

        # Subtle woven cord over spine so bulbs visibly hang from the garland.
        p.setPen(QPen(_with_alpha(pine_dark, 200), 1.0, Qt.SolidLine, Qt.RoundCap))
        p.setBrush(Qt.NoBrush)
        p.drawPath(spine)

    def _paint_bulb(
        self,
        p: QPainter,
        bx: float,
        wy: float,
        *,
        bulb_color: QColor,
        socket_color: QColor,
        glint_color: QColor,
        outline_color: QColor,
        brightness: float,
        dark: bool,
        wide: bool,
        max_y: float,
    ) -> None:
        rx = 3.5 if wide else 2.8
        ry = 4.2 if wide else 3.4
        sock_w = 3.2 if wide else 2.6
        sock_h = 2.0 if wide else 1.6
        sock_y = min(wy + 0.2, max_y - ry * 2.0 - sock_h - 0.8)
        cy = min(sock_y + sock_h + ry - 0.4, max_y - ry - 0.7)

        # Warm glowing radial halo around lit bulb
        halo_r = (8.4 if wide else 6.0) + 1.6 * max(0.0, (brightness - 0.6) / 0.4)
        halo_peak = int(round((145 if dark else 88) * brightness))
        halo = QRadialGradient(QPointF(bx, cy), halo_r)
        halo.setColorAt(0.0, _with_alpha(bulb_color, halo_peak))
        halo.setColorAt(0.52, _with_alpha(bulb_color, int(halo_peak * 0.42)))
        halo.setColorAt(1.0, _with_alpha(bulb_color, 0))
        p.setPen(Qt.NoPen)
        p.setBrush(halo)
        p.drawEllipse(QPointF(bx, cy), halo_r, halo_r)

        # Mini dark-gold bulb socket
        p.setBrush(socket_color)
        p.setPen(QPen(_with_alpha(outline_color, 130), 0.6))
        p.drawRoundedRect(QRectF(bx - sock_w * 0.5, sock_y, sock_w, sock_h), 0.7, 0.7)

        # Luminous rounded Christmas bulb body with subtle radial highlight
        body_alpha = int(round(255 * (0.72 + 0.28 * brightness)))
        bright_core = _mix_color(bulb_color, glint_color, 0.36 + 0.14 * max(0.0, (brightness - 0.6) / 0.4))
        body_grad = QRadialGradient(QPointF(bx - rx * 0.25, cy - ry * 0.25), max(rx, ry) * 1.15)
        body_grad.setColorAt(0.0, _with_alpha(bright_core, body_alpha))
        body_grad.setColorAt(0.75, _with_alpha(bulb_color, body_alpha))
        body_grad.setColorAt(1.0, _with_alpha(_mix_color(bulb_color, outline_color, 0.22), body_alpha))
        p.setBrush(body_grad)
        p.setPen(QPen(_with_alpha(outline_color, 115 if not dark else 90), 0.75))
        p.drawEllipse(QPointF(bx, cy), rx, ry)

        # Crisp specular highlight dot
        p.setPen(Qt.NoPen)
        p.setBrush(_with_alpha(glint_color, int(round(210 * brightness))))
        p.drawEllipse(QPointF(bx - rx * 0.32, cy - ry * 0.30), max(0.85, rx * 0.26), max(0.85, ry * 0.24))

    def _bulb_dirty_rect(self, bx: float, wy: float, *, wide: bool, max_y: float) -> QRect:
        ry = 4.2 if wide else 3.4
        sock_h = 2.0 if wide else 1.6
        sock_y = min(wy + 0.2, max_y - ry * 2.0 - sock_h - 0.8)
        cy = min(sock_y + sock_h + ry - 0.4, max_y - ry - 0.7)
        pad = int(math.ceil((8.4 if wide else 6.0) + 2.6))
        top = min(int(math.floor(sock_y)) - 2, int(math.floor(cy)) - pad)
        bottom = int(math.ceil(cy)) + pad
        return QRect(int(math.floor(bx)) - pad, top, pad * 2 + 1, bottom - top + 1).intersected(self.rect())

    def _ensure_static_cache(self, w_int: int, h_int: int, dpr: float) -> None:
        pal = theme()
        key = (
            w_int,
            h_int,
            max(10, int(round(dpr * 10.0))),
            theme_name(),
            pal.get('decor'),
            self._bulb_count,
            tuple(sorted(self._breathing)),
        )
        if self._static_cache_key == key and self._static_pixmap is not None and not self._static_pixmap.isNull():
            return

        w = float(w_int)
        h = float(h_int)
        dark = theme_name() == 'dark'
        bulbs = festive_bulb_colors(pal)
        pine = QColor(pal['pine'])
        paper = QColor(pal['paper'])
        workspace = QColor(pal['workspace'])
        ink = QColor(pal['ink'])
        candle = QColor(pal['candle'])
        snow = QColor(pal['snow'])
        secondary = QColor(pal['secondary'])
        glint_color = QColor(pal['accentInk'])

        pine_dark = _mix_color(pine, workspace if dark else ink, 0.46 if dark else 0.38)
        pine_mid = pine
        pine_light = _mix_color(pine, snow if dark else candle, 0.28 if dark else 0.20)
        frost_tip = _with_alpha(snow, 150 if dark else 135)
        shadow_col = _with_alpha(workspace if dark else ink, 64 if dark else 34)
        socket_color = _mix_color(candle, secondary, 0.38)
        outline_color = paper if dark else ink

        pix = QPixmap(max(1, int(round(w_int * dpr))), max(1, int(round(h_int * dpr))))
        pix.fill(Qt.transparent)
        pix.setDevicePixelRatio(dpr)

        p = QPainter(pix)
        p.setRenderHint(QPainter.Antialiasing, True)

        wide = self.uses_sag(w_int)
        breathing_specs: list[tuple[int, float, float, QRect]] = []
        count = self._bulb_count

        if wide:
            n_swags = max(3, self.swag_count(w_int))
            swag_w = w / float(n_swags)
            y_peak = 3.2
            y_dip = min(10.8, h * 0.49)

            # 1. Draw 3-5 lush evergreen pine-bough festoon swags (cached!).
            for s in range(n_swags):
                self._paint_pine_bough_segment(
                    p,
                    s * swag_w,
                    (s + 1) * swag_w,
                    h,
                    y_peak=y_peak,
                    y_dip=y_dip,
                    pine_dark=pine_dark,
                    pine_mid=pine_mid,
                    pine_light=pine_light,
                    frost_tip=frost_tip,
                    shadow_col=shadow_col,
                    needle_len=4.6,
                    spine_w=3.4,
                )

            # 2. Paint static bulbs into cache; defer breathing bulbs to per-frame dynamic pass.
            u_slots = (0.14, 0.26, 0.38, 0.62, 0.74, 0.86) if n_swags == 3 else (0.17, 0.34, 0.66, 0.83)
            bulb_idx = 0
            for s in range(n_swags):
                x0 = s * swag_w
                for u in u_slots:
                    bx = x0 + u * swag_w
                    wy = self._swag_y(u, y_peak=y_peak, y_dip=y_dip)
                    if bulb_idx in self._breathing:
                        breathing_specs.append((bulb_idx, bx, wy, self._bulb_dirty_rect(bx, wy, wide=True, max_y=h)))
                    else:
                        self._paint_bulb(
                            p,
                            bx,
                            wy,
                            bulb_color=bulbs[bulb_idx % len(bulbs)],
                            socket_color=socket_color,
                            glint_color=glint_color,
                            outline_color=outline_color,
                            brightness=1.0,
                            dark=dark,
                            wide=True,
                            max_y=h,
                        )
                    bulb_idx += 1

            # 3. Tuck tiny hanging golden stars & mini speech-bubble ornaments into each swag dip.
            for s in range(n_swags):
                dip_x = (s + 0.5) * swag_w
                if s % 2 == 0:
                    star_cy = min(h - 4.8, y_dip + 5.8)
                    p.setPen(QPen(_with_alpha(candle, 210), 1.0, Qt.SolidLine, Qt.RoundCap))
                    p.drawLine(QPointF(dip_x, y_dip - 0.5), QPointF(dip_x, star_cy - 3.4))
                    star_halo = QRadialGradient(QPointF(dip_x, star_cy), 6.4)
                    star_halo.setColorAt(0.0, _with_alpha(candle, 115 if dark else 68))
                    star_halo.setColorAt(1.0, _with_alpha(candle, 0))
                    p.setPen(Qt.NoPen)
                    p.setBrush(star_halo)
                    p.drawEllipse(QPointF(dip_x, star_cy), 6.4, 6.4)
                    p.setBrush(candle)
                    p.setPen(QPen(_with_alpha(outline_color, 90), 0.55))
                    p.drawPolygon(_star_polygon(dip_x, star_cy, 4.1, 1.85, points=5))
                    p.setPen(Qt.NoPen)
                    p.setBrush(_with_alpha(glint_color, 185))
                    p.drawEllipse(QPointF(dip_x, star_cy), 1.0, 1.0)
                else:
                    orn_sz = min(12.0, h - y_dip + 1.0)
                    orn_y = min(h - orn_sz - 0.3, y_dip - 0.6)
                    orn_rect = QRectF(dip_x - orn_sz * 0.5, orn_y, orn_sz, orn_sz)
                    _draw_hanging_bauble_bubble(p, orn_rect)

            # 4. Crisp miniature cranberry red bows perched at every swag peak (plus neat end bows).
            bow_sz = min(14.0, h - 2.0)
            for k in range(1, n_swags):
                peak_x = k * swag_w
                _draw_mini_bow(p, QRectF(peak_x - bow_sz * 0.5, 0.4, bow_sz, bow_sz))
            edge_bow = min(12.0, h - 3.0)
            _draw_mini_bow(p, QRectF(2.0, 0.6, edge_bow, edge_bow))
            _draw_mini_bow(p, QRectF(w - edge_bow - 2.0, 0.6, edge_bow, edge_bow))
        else:
            y_trim = 3.2
            self._paint_pine_bough_segment(
                p,
                0.0,
                w,
                h,
                y_peak=y_trim,
                y_dip=y_trim,
                pine_dark=pine_dark,
                pine_mid=pine_mid,
                pine_light=pine_light,
                frost_tip=frost_tip,
                shadow_col=shadow_col,
                needle_len=3.1,
                spine_w=2.4,
            )
            margin = min(18.0, w * 0.05)
            span = max(1.0, w - 2.0 * margin)
            for idx in range(count):
                t = (idx + 0.5) / float(count)
                bx = margin + t * span
                if idx in self._breathing:
                    breathing_specs.append((idx, bx, y_trim, self._bulb_dirty_rect(bx, y_trim, wide=False, max_y=h)))
                else:
                    self._paint_bulb(
                        p,
                        bx,
                        y_trim,
                        bulb_color=bulbs[idx % len(bulbs)],
                        socket_color=socket_color,
                        glint_color=glint_color,
                        outline_color=outline_color,
                        brightness=1.0,
                        dark=dark,
                        wide=False,
                        max_y=h,
                    )
            bow_sz = min(10.5, h - 1.5)
            bow_xs: list[float] = [max(bow_sz * 0.5 + 1.0, margin * 0.45), min(w - bow_sz * 0.5 - 1.0, w - margin * 0.45)]
            if count >= 8:
                g_left = max(1, count // 3)
                g_right = min(count - 1, count - g_left)
                bow_xs.append(margin + (g_left / float(count)) * span)
                if g_right != g_left:
                    bow_xs.append(margin + (g_right / float(count)) * span)
            elif count >= 4:
                bow_xs.append(margin + ((count // 2) / float(count)) * span)
            for bx in bow_xs:
                _draw_mini_bow(p, QRectF(bx - bow_sz * 0.5, 0.3, bow_sz, bow_sz))

        p.end()
        self._static_pixmap = pix
        self._static_cache_key = key
        self._breathing_specs = breathing_specs

    def paintEvent(self, event) -> None:
        if not is_christmas_decor():
            return
        w_int = self.width()
        h_int = self.height()
        if w_int <= 16 or h_int <= 4:
            return
        self._rebuild_bulbs(w_int)
        if self._bulb_count <= 0:
            return

        p = QPainter(self)
        dpr = _painter_dpr(p)
        self._ensure_static_cache(w_int, h_int, dpr)

        dirty_rect = event.rect()
        if self._static_pixmap is not None and not self._static_pixmap.isNull():
            src = QRectF(
                dirty_rect.x() * dpr,
                dirty_rect.y() * dpr,
                dirty_rect.width() * dpr,
                dirty_rect.height() * dpr,
            )
            p.drawPixmap(QRectF(dirty_rect), self._static_pixmap, src)

        if self._breathing_specs:
            pal = theme()
            dark = theme_name() == 'dark'
            bulbs = festive_bulb_colors(pal)
            socket_color = _mix_color(QColor(pal['candle']), QColor(pal['secondary']), 0.38)
            glint_color = QColor(pal['accentInk'])
            outline_color = QColor(pal['paper'] if dark else pal['ink'])
            wide = self.uses_sag(w_int)
            elapsed_ms = float(self._clock.elapsed()) if self._clock.isValid() else 0.0
            h = float(h_int)

            p.setRenderHint(QPainter.Antialiasing, True)
            for bulb_idx, bx, wy, b_rect in self._breathing_specs:
                if not dirty_rect.intersects(b_rect):
                    continue
                self._paint_bulb(
                    p,
                    bx,
                    wy,
                    bulb_color=bulbs[bulb_idx % len(bulbs)],
                    socket_color=socket_color,
                    glint_color=glint_color,
                    outline_color=outline_color,
                    brightness=self._bulb_brightness(bulb_idx, elapsed_ms),
                    dark=dark,
                    wide=wide,
                    max_y=h,
                )
        p.end()


# ---------------------------------------------------------------------------
# 2. Brand Wordmark Santa Hat ('C') + Gold Star ('i') Ornament
# ---------------------------------------------------------------------------

class BrandOrnament(_FestiveOverlayBase):
    """Paints a tilted Santa hat on 'C' and candle-gold 5-point star on 'i' of ComiTrans."""

    SPARKLE_INTERVAL_MS = 8_000
    SPARKLE_DURATION_MS = 300
    FRAME_INTERVAL_MS = 16
    HAT_ANGLE_DEG = -18.0

    def __init__(self, target_label: QLabel, parent: QWidget | None = None) -> None:
        self._target = target_label
        self._explicit_parent = parent is not None
        self._watched_host: QWidget | None = None
        self._sparkling = False
        self._cooldown_timer: QTimer | None = None
        self._frame_timer: QTimer | None = None
        self._glyph_cache_key: tuple | None = None
        self._cached_c_rect: QRectF | None = None
        self._cached_i_dot: tuple[QPointF, QRectF] | None = None

        if parent is not None:
            host = parent
        elif isValid(target_label) and target_label.parentWidget() is not None:
            host = target_label.parentWidget()
        else:
            host = target_label
        super().__init__(host)
        self._sparkle_clock = QElapsedTimer()

        self._cooldown_timer = QTimer(self)
        self._cooldown_timer.setSingleShot(True)
        self._cooldown_timer.setInterval(self.SPARKLE_INTERVAL_MS)
        self._cooldown_timer.timeout.connect(self._begin_sparkle)

        self._frame_timer = QTimer(self)
        self._frame_timer.setTimerType(Qt.PreciseTimer)
        self._frame_timer.setInterval(self.FRAME_INTERVAL_MS)
        self._frame_timer.timeout.connect(self._step_sparkle)

        if host is not target_label and isValid(host):
            self._watched_host = host
            host.installEventFilter(self)
        if isValid(target_label):
            target_label.installEventFilter(self)
            target_label.destroyed.connect(self._on_target_destroyed)
        self._sync_geometry()
        self.show()
        self.raise_()
        self._sync_animation_state()

    def _on_target_destroyed(self) -> None:
        if isValid(self):
            self.deleteLater()

    def _all_timers(self) -> tuple[QTimer, ...]:
        return (self._cooldown_timer, self._frame_timer, self._unfocus_timer)

    def _reparent_to_target_host(self) -> None:
        if self._explicit_parent or not isValid(self) or not isValid(self._target):
            return
        new_host = self._target.parentWidget()
        if new_host is None or not isValid(new_host) or new_host is self.parentWidget():
            return
        if self._watched_host is not None and isValid(self._watched_host):
            self._watched_host.removeEventFilter(self)
        was_visible = self._target.isVisible() or self.isVisible()
        self.setParent(new_host)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setFocusPolicy(Qt.NoFocus)
        self._watched_host = new_host
        new_host.installEventFilter(self)
        self._attach_window_watcher()
        self._sync_geometry()
        if was_visible:
            self.show()
            self.raise_()
        self._sync_animation_state()

    def _target_top_left_in_parent(self) -> QPoint:
        parent = self.parentWidget()
        if parent is None or parent is self._target or not isValid(self._target):
            return QPoint(0, 0)
        if self._target.parentWidget() is parent:
            return self._target.pos()
        win = parent.window()
        if win is not None and self._target.window() is win:
            return parent.mapFrom(win, self._target.mapTo(win, QPoint(0, 0)))
        return parent.mapFromGlobal(self._target.mapToGlobal(QPoint(0, 0)))

    def target_offset(self) -> QPointF:
        """Return target_label's (0, 0) in BrandOrnament local coordinates."""
        parent = self.parentWidget()
        if parent is None or parent is self._target or not isValid(self._target):
            return QPointF(0.0, 0.0)
        tl = self._target_top_left_in_parent()
        return QPointF(float(tl.x() - self.x()), float(tl.y() - self.y()))

    def _sync_geometry(self) -> None:
        if not isValid(self) or not isValid(self._target):
            return
        parent = self.parentWidget()
        if parent is None or parent is self._target:
            rect = self._target.rect()
        else:
            top_left = self._target_top_left_in_parent()
            target_rect = QRect(top_left, self._target.size())
            # Expand slightly upward & leftward for the tilted Santa hat perched on 'C',
            # strictly clamped to the host container so it never clips off the window.
            expanded = target_rect.adjusted(-10, -10, 4, 2)
            parent_rect = parent.rect()
            if not parent_rect.isEmpty():
                rect = expanded.intersected(parent_rect)
                if rect.isEmpty():
                    rect = target_rect
            else:
                rect = expanded
        if self.geometry() != rect:
            self.setGeometry(rect)
        if parent is not None and parent is not self._target:
            self.raise_()

    def _sync_animation_state(self) -> None:
        if not isValid(self) or self._cooldown_timer is None or self._frame_timer is None:
            return
        if not self._can_animate_loop():
            self._cooldown_timer.stop()
            self._frame_timer.stop()
            self._sparkling = False
            return
        if not self._sparkling and not self._cooldown_timer.isActive():
            self._cooldown_timer.start(self.SPARKLE_INTERVAL_MS)

    def _begin_sparkle(self) -> None:
        if not isValid(self) or not self._can_animate_loop():
            self._sparkling = False
            self._frame_timer.stop()
            return
        self._sparkling = True
        self._sparkle_clock.restart()
        if not self._frame_timer.isActive():
            self._frame_timer.start()
        self.update()

    def _step_sparkle(self) -> None:
        if not isValid(self) or not self._can_animate_loop():
            self._sparkling = False
            self._frame_timer.stop()
            return
        if float(self._sparkle_clock.elapsed()) >= self.SPARKLE_DURATION_MS:
            self._sparkling = False
            self._frame_timer.stop()
            self._cooldown_timer.start(self.SPARKLE_INTERVAL_MS)
        self.update()

    def eventFilter(self, watched: QObject | None, event: QEvent) -> bool:
        if watched is self._target and isValid(self):
            etype = event.type()
            if etype == QEvent.ParentChange:
                self._reparent_to_target_host()
            elif etype in (QEvent.Resize, QEvent.Move, QEvent.FontChange, QEvent.LayoutRequest):
                self._sync_geometry()
                self.update()
            elif etype == QEvent.Show:
                self._reparent_to_target_host()
                self._sync_geometry()
                self.show()
                self.raise_()
                self._sync_animation_state()
            elif etype == QEvent.Hide:
                self._cooldown_timer.stop()
                self._frame_timer.stop()
                self._sparkling = False
                if self.parentWidget() is not self._target:
                    self.hide()
        elif watched is self._watched_host and isValid(self):
            if event.type() in (QEvent.Resize, QEvent.LayoutRequest):
                self._sync_geometry()
                self.update()
        return super().eventFilter(watched, event)

    def _text_origin_in_overlay(self) -> tuple[float, float, QFont, QFontMetricsF, str] | None:
        if not isValid(self._target):
            return None
        text = self._target.text()
        if not text:
            return None
        font = self._target.font()
        fm = QFontMetricsF(font)
        contents = self._target.contentsRect()
        align = self._target.alignment()
        offset = self.target_offset()

        total_w = fm.horizontalAdvance(text)
        if align & Qt.AlignHCenter:
            text_x = offset.x() + float(contents.left()) + (float(contents.width()) - total_w) * 0.5
        elif align & Qt.AlignRight:
            text_x = offset.x() + float(contents.right()) - total_w
        else:
            text_x = offset.x() + float(contents.left())

        if align & Qt.AlignTop:
            line_top = offset.y() + float(contents.top())
        elif align & Qt.AlignBottom:
            line_top = offset.y() + float(contents.bottom()) - fm.height()
        else:
            line_top = offset.y() + float(contents.top()) + (float(contents.height()) - fm.height()) * 0.5
        baseline_y = line_top + fm.ascent()
        return (text_x, baseline_y, font, fm, text)

    def _ensure_glyph_cache(self) -> None:
        if not isValid(self._target):
            self._glyph_cache_key = None
            self._cached_c_rect = None
            self._cached_i_dot = None
            return
        text = self._target.text()
        if not text:
            self._glyph_cache_key = None
            self._cached_c_rect = None
            self._cached_i_dot = None
            return
        font = self._target.font()
        contents = self._target.contentsRect()
        align = int(self._target.alignment())
        offset = self.target_offset()
        key = (
            text,
            font.key(),
            contents.x(),
            contents.y(),
            contents.width(),
            contents.height(),
            align,
            round(offset.x(), 2),
            round(offset.y(), 2),
        )
        if self._glyph_cache_key == key:
            return
        self._glyph_cache_key = key
        origin = self._text_origin_in_overlay()
        if origin is None:
            self._cached_c_rect = None
            self._cached_i_dot = None
            return
        text_x, baseline_y, font, fm, text = origin

        # Locate leading 'C'
        c_rect: QRectF | None = None
        idx = text.find('C')
        if idx < 0:
            idx = next((i for i, ch in enumerate(text) if not ch.isspace()), -1)
        if idx >= 0:
            ch = text[idx]
            prefix_w = fm.horizontalAdvance(text[:idx])
            glyph_path = QPainterPath()
            glyph_path.addText(0.0, 0.0, font, ch)
            br = glyph_path.boundingRect()
            if br.isEmpty():
                br = fm.tightBoundingRect(ch)
            if not br.isEmpty():
                c_rect = QRectF(text_x + prefix_w + br.left(), baseline_y + br.top(), br.width(), br.height())
        self._cached_c_rect = c_rect

        # Locate 'i' dot
        i_dot: tuple[QPointF, QRectF] | None = None
        i_idx = text.find('i')
        if i_idx >= 0:
            prefix = text[:i_idx]
            prefix_w = fm.horizontalAdvance(prefix)
            glyph_w = max(4.0, fm.horizontalAdvance(prefix + 'i') - prefix_w)
            glyph_path = QPainterPath()
            glyph_path.addText(0.0, 0.0, font, 'i')
            sub_rects = [
                poly.boundingRect()
                for poly in glyph_path.toSubpathPolygons()
                if not poly.boundingRect().isEmpty()
            ]
            if sub_rects:
                min_top = min(r.top() for r in sub_rects)
                dot_rects = [r for r in sub_rects if r.top() <= min_top + max(2.0, glyph_w * 0.35)]
                dot_local = dot_rects[0]
                for extra in dot_rects[1:]:
                    dot_local = dot_local.united(extra)
                dot_rect = QRectF(
                    text_x + prefix_w + dot_local.left(),
                    baseline_y + dot_local.top(),
                    dot_local.width(),
                    dot_local.height(),
                )
                i_dot = (dot_rect.center(), dot_rect)
            else:
                tight = fm.tightBoundingRect('i')
                dot_size = max(4.0, min(glyph_w * 0.9, max(4.0, tight.height() * 0.25)))
                cx = text_x + prefix_w + glyph_w * 0.5
                cy = baseline_y + tight.top() + dot_size * 0.5
                dot_rect = QRectF(cx - dot_size * 0.5, cy - dot_size * 0.5, dot_size, dot_size)
                i_dot = (QPointF(cx, cy), dot_rect)
        self._cached_i_dot = i_dot

    def _locate_c_glyph(self) -> QRectF | None:
        """Locate the leading 'C' glyph bounds in overlay coordinates via cached QFontMetrics."""
        self._ensure_glyph_cache()
        return self._cached_c_rect

    def hat_rect(self) -> QRectF | None:
        """Return the tilted Santa hat bounding rect perched on the top-left crown of 'C'."""
        c_rect = self._locate_c_glyph()
        if c_rect is None:
            return None
        hat_size = max(18.0, min(26.0, c_rect.height() * 0.50))
        # Position the brim center (43%, 72% of SVG viewBox) snugly on the upper-left curve of 'C'.
        anchor_x = c_rect.left() + c_rect.width() * 0.34
        anchor_y = c_rect.top() + c_rect.height() * 0.05
        left = anchor_x - hat_size * 0.43
        top = anchor_y - hat_size * 0.72
        max_left = max(1.0, float(self.width()) - hat_size - 1.0)
        max_top = max(0.5, float(self.height()) - hat_size - 0.5)
        left = max(1.0, min(max_left, left))
        top = max(0.5, min(max_top, top))
        return QRectF(left, top, hat_size, hat_size)

    def _locate_i_dot(self) -> tuple[QPointF, QRectF] | None:
        """Locate the 'i' dot center and mask rect in overlay coordinates via cached QFontMetrics."""
        self._ensure_glyph_cache()
        return self._cached_i_dot

    def star_center(self) -> QPointF | None:
        located = self._locate_i_dot()
        return located[0] if located is not None else None

    def star_radius(self) -> float:
        located = self._locate_i_dot()
        if located is None:
            return 5.5
        _, dot_rect = located
        return max(5.0, min(8.5, max(dot_rect.width(), dot_rect.height()) * 0.62))

    def paintEvent(self, event) -> None:
        if not is_christmas_decor():
            return
        located = self._locate_i_dot()
        hat = self.hat_rect()
        if located is None and hat is None:
            return
        pal = theme()
        dark = theme_name() == 'dark'
        candle = QColor(pal['candle'])
        highlight = QColor(pal['accentInk'])
        mask_bg = QColor(pal['paper'])

        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)

        # 1. Crisp tilted Santa hat perched right on the top-left crown of 'C'.
        if hat is not None:
            _draw_santa_hat(p, hat, angle_deg=self.HAT_ANGLE_DEG, shadow=True)

        # 2. Candle-gold 5-point star + 8s cross-sparkle on the 'i' dot.
        if located is not None:
            center, dot_rect = located
            outer_r = max(5.0, min(8.5, max(dot_rect.width(), dot_rect.height()) * 0.62))
            inner_r = outer_r * 0.44

            p.setPen(Qt.NoPen)

            # Cleanly mask the original dark dot of 'i' without altering font glyphs.
            mask_rect = dot_rect.adjusted(-1.2, -1.0, 1.2, 1.0)
            p.setBrush(mask_bg)
            p.drawEllipse(mask_rect)

            # Soft warm candle halo behind the star
            halo_r = outer_r * 1.85
            halo = QRadialGradient(center, halo_r)
            halo.setColorAt(0.0, _with_alpha(candle, 120 if dark else 65))
            halo.setColorAt(0.55, _with_alpha(candle, 40 if dark else 22))
            halo.setColorAt(1.0, _with_alpha(candle, 0))
            p.setBrush(halo)
            p.drawEllipse(center, halo_r, halo_r)

            # Crisp candle-gold 5-point star
            star = _star_polygon(center.x(), center.y(), outer_r, inner_r, points=5)
            p.setBrush(candle)
            p.drawPolygon(star)

            # Tiny bright star core glint
            p.setBrush(_with_alpha(highlight, 175 if dark else 135))
            p.drawEllipse(center, max(1.0, outer_r * 0.22), max(1.0, outer_r * 0.22))

            # Occasional 300ms 4-point cross-sparkle beside the star
            if self._sparkling and self._can_animate_loop():
                t = min(1.0, max(0.0, float(self._sparkle_clock.elapsed()) / self.SPARKLE_DURATION_MS))
                strength = math.sin(math.pi * t)
                if strength > 0.02:
                    sx = center.x() + outer_r * 0.95
                    sy = center.y() - outer_r * 0.85
                    arm = 3.4 + 2.2 * strength
                    sp_color = _mix_color(candle, highlight, 0.55)
                    p.setPen(QPen(_with_alpha(sp_color, int(round(230 * strength))), 1.15, Qt.SolidLine, Qt.RoundCap))
                    p.drawLine(QPointF(sx - arm, sy), QPointF(sx + arm, sy))
                    p.drawLine(QPointF(sx, sy - arm), QPointF(sx, sy + arm))
                    p.setPen(Qt.NoPen)
                    p.setBrush(_with_alpha(highlight, int(round(215 * strength))))
                    p.drawEllipse(QPointF(sx, sy), 1.0, 1.0)
        p.end()


def attach_brand_ornament(label: QLabel) -> BrandOrnament:
    """Attach (or return existing) BrandOrnament onto a wordmark QLabel."""
    existing = getattr(label, '_festive_brand_ornament', None)
    if existing is not None and isValid(existing):
        return existing
    ornament = BrandOrnament(label)
    label._festive_brand_ornament = ornament
    return ornament


# ---------------------------------------------------------------------------
# 3. Ambient Snowfall Overlay with Strict Exclusion Zones
# ---------------------------------------------------------------------------

@dataclass(slots=True)
class _SnowParticle:
    layer: int  # 0=far (2px dot), 1=mid (3.5px crystal/dot), 2=near (6-9px 6-pt snowflake)
    nx: float  # normalized horizontal position in [0, 1]
    ny: float  # normalized vertical position in [0, 1]
    speed_px: float
    sway_amp: float
    sway_freq: float
    sway_phase: float
    radius: float
    rotation: float
    spin_speed: float


class SnowfallOverlay(_FestiveOverlayBase):
    """Full-window mouse-transparent crystalline snowfall overlay with strict exclusion zones."""

    MAX_PARTICLES = 84
    FRAME_INTERVAL_MS = 16
    _EXCLUSION_CACHE_TTL_MS = 180.0
    _AUTO_EXCLUDE_TYPES = (QTextEdit, QPlainTextEdit, QLineEdit, QMenu)

    def __init__(self, parent: QWidget) -> None:
        self._enabled = True
        self._session_paused = False
        self._briefly_paused = False
        self._particles: list[_SnowParticle] = []
        self._exclusion_widgets: list[weakref] = []
        self._exclusion_providers: dict[Hashable, Callable[[], QRect | QRectF | None]] = {}
        self._elapsed_s = 0.0
        self._last_ms = 0.0
        self._timer: QTimer | None = None
        self._brief_pause_timer: QTimer | None = None
        self._prev_flake_rects: list[QRect | None] = []
        self._force_full_repaint = True
        self._excl_cache_rects: list[QRect] | None = None
        self._excl_cache_ms = -1e9
        self._last_popup_id = 0

        super().__init__(parent)
        self._clock = QElapsedTimer()
        self._clock.start()
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.setInterval(self.FRAME_INTERVAL_MS)
        self._timer.timeout.connect(self._step)

        self._brief_pause_timer = QTimer(self)
        self._brief_pause_timer.setSingleShot(True)
        self._brief_pause_timer.timeout.connect(self._on_brief_pause_end)

        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WA_TranslucentBackground, True)

        if parent is not None and isValid(parent):
            self.setGeometry(parent.rect())
            parent.installEventFilter(self)

        self._init_particles(seed=festive_seed() if is_festive_frozen() else None)
        self.show()
        self.raise_()
        self._sync_animation_state()

    def _init_particles(self, seed: int | None = None) -> None:
        rng = random.Random(seed) if seed is not None else random.Random()
        particles: list[_SnowParticle] = []
        # 36 far (2px dot) + 28 mid (3.5px crystal/dot) + 20 near (6-9px 6-point snowflake) = 84 max
        specs = (
            (0, 36, 15.0, 23.0, 4.5, 9.0, 0.95, 1.2),
            (1, 28, 24.0, 35.0, 8.5, 14.0, 1.65, 2.05),
            (2, 20, 32.0, 46.0, 13.0, 19.0, 3.0, 4.5),
        )
        for layer, count, min_spd, max_spd, min_amp, max_amp, min_r, max_r in specs:
            for _ in range(count):
                particles.append(_SnowParticle(
                    layer=layer,
                    nx=rng.random(),
                    ny=rng.random(),
                    speed_px=rng.uniform(min_spd, max_spd),
                    sway_amp=rng.uniform(min_amp, max_amp),
                    sway_freq=rng.uniform(0.45, 0.95),
                    sway_phase=rng.uniform(0.0, math.tau),
                    radius=rng.uniform(min_r, max_r),
                    rotation=rng.uniform(0.0, math.tau),
                    spin_speed=rng.uniform(-0.55, 0.55) if layer == 2 else 0.0,
                ))
        self._particles = particles[:self.MAX_PARTICLES]
        self._elapsed_s = 0.0

    def _all_timers(self) -> tuple[QTimer, ...]:
        return (self._timer, self._brief_pause_timer, self._unfocus_timer)

    def _invalidate_snow_cache(self, *, clear_exclusions: bool = True) -> None:
        self._force_full_repaint = True
        self._prev_flake_rects = []
        if clear_exclusions:
            self._excl_cache_rects = None
            self._excl_cache_ms = -1e9

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)
        if not self._enabled:
            self._brief_pause_timer.stop()
            self._briefly_paused = False
        self._invalidate_snow_cache()
        self._sync_animation_state()
        self.update()

    def is_enabled(self) -> bool:
        return self._enabled

    def set_session_paused(self, paused: bool) -> None:
        self._session_paused = bool(paused)
        if self._session_paused:
            self._brief_pause_timer.stop()
            self._briefly_paused = False
        self._invalidate_snow_cache()
        self._sync_animation_state()
        self.update()

    def is_session_paused(self) -> bool:
        return self._session_paused

    def pause_briefly(self, ms: int = 180) -> None:
        """Briefly pause snowfall during canvas pan/zoom so canvas redraws stay <16ms."""
        if not self._should_render_particles() or is_festive_frozen():
            return
        self._briefly_paused = True
        self._timer.stop()
        self._invalidate_snow_cache(clear_exclusions=False)
        self.update()
        self._brief_pause_timer.start(max(16, int(ms)))

    def _on_brief_pause_end(self) -> None:
        if not isValid(self):
            return
        self._briefly_paused = False
        self._invalidate_snow_cache()
        self._sync_animation_state()
        self.update()

    def _should_render_particles(self) -> bool:
        return (
            is_christmas_decor()
            and self._enabled
            and not self._session_paused
            and not reduced_motion()
        )

    def _can_animate_loop(self) -> bool:
        return (
            self._should_render_particles()
            and not self._briefly_paused
            and not is_festive_frozen()
            and self.isVisible()
            and not self._window_minimized
            and not self._unfocused_paused
        )

    def _should_arm_unfocus_timer(self) -> bool:
        return (
            self._should_render_particles()
            and not is_festive_frozen()
            and self.isVisible()
            and not self._window_minimized
        )

    def _sync_animation_state(self) -> None:
        if not isValid(self) or self._timer is None or self._brief_pause_timer is None:
            return
        if not self._should_render_particles() or is_festive_frozen():
            self._brief_pause_timer.stop()
            self._briefly_paused = False
            self._unfocus_timer.stop()
        if self._can_animate_loop():
            if not self._timer.isActive():
                self._clock.restart()
                self._last_ms = 0.0
                self._timer.start()
        else:
            self._timer.stop()

    def _on_environment_changed(self, reason: str) -> None:
        if reason == 'freeze' and is_festive_frozen():
            self._init_particles(seed=festive_seed())
        self._invalidate_snow_cache()
        super()._on_environment_changed(reason)

    # -- Exclusion zone management ------------------------------------------

    def register_exclusion_widget(self, widget: QWidget | None) -> None:
        if widget is None or not isValid(widget):
            return
        for ref in self._exclusion_widgets:
            if ref() is widget:
                return
        self._exclusion_widgets.append(weakref(widget))
        self._invalidate_snow_cache()

    def unregister_exclusion_widget(self, widget: QWidget | None) -> None:
        self._exclusion_widgets = [
            ref for ref in self._exclusion_widgets
            if ref() is not None and ref() is not widget
        ]
        self._invalidate_snow_cache()

    def register_exclusion_rect_provider(
        self,
        key: Hashable,
        fn: Callable[[], QRect | QRectF | None],
    ) -> None:
        self._exclusion_providers[key] = fn
        self._invalidate_snow_cache()

    def unregister_exclusion_rect_provider(self, key: Hashable) -> None:
        self._exclusion_providers.pop(key, None)
        self._invalidate_snow_cache()

    def _widget_rect_in_overlay(self, widget: QWidget) -> QRect | None:
        if widget is None or not isValid(widget) or not widget.isVisible():
            return None
        w_rect = widget.rect()
        if w_rect.isEmpty():
            return None
        win = self.window()
        if win is not None and widget.window() is win:
            top_left = self.mapFrom(win, widget.mapTo(win, w_rect.topLeft()))
            mapped = QRect(top_left, w_rect.size())
            # Clip against ancestor containers (e.g. QScrollArea viewports) so scrolled-off
            # cards/inputs never project exclusion zones onto unrelated regions.
            ancestor = widget.parentWidget()
            while ancestor is not None and ancestor is not win and isValid(ancestor):
                anc_tl = self.mapFrom(win, ancestor.mapTo(win, QPoint(0, 0)))
                mapped = mapped.intersected(QRect(anc_tl, ancestor.size()))
                if mapped.isEmpty():
                    return None
                ancestor = ancestor.parentWidget()
        else:
            top_left = self.mapFromGlobal(widget.mapToGlobal(w_rect.topLeft()))
            mapped = QRect(top_left, w_rect.size())
        clipped = mapped.intersected(self.rect())
        return clipped if not clipped.isEmpty() else None

    def exclusion_rects(self) -> list[QRect]:
        """Collect all active exclusion rects in overlay coordinates."""
        rects: list[QRect] = []
        seen_widgets: set[int] = set()

        alive_refs: list[weakref] = []
        for ref in self._exclusion_widgets:
            widget = ref()
            if widget is None or not isValid(widget):
                continue
            alive_refs.append(ref)
            seen_widgets.add(id(widget))
            mapped = self._widget_rect_in_overlay(widget)
            if mapped is not None:
                rects.append(mapped)
        self._exclusion_widgets[:] = alive_refs

        for fn in list(self._exclusion_providers.values()):
            try:
                provided = fn()
            except Exception:
                continue
            if provided is None:
                continue
            qrect = provided.toAlignedRect() if isinstance(provided, QRectF) else QRect(provided)
            if qrect.isValid() and not qrect.isEmpty():
                clipped = qrect.intersected(self.rect())
                if not clipped.isEmpty():
                    rects.append(clipped)

        root = self.parentWidget() or self.window()
        if root is not None and isValid(root):
            for widget_type in self._AUTO_EXCLUDE_TYPES:
                for auto_w in root.findChildren(widget_type):
                    if id(auto_w) in seen_widgets:
                        continue
                    seen_widgets.add(id(auto_w))
                    mapped = self._widget_rect_in_overlay(auto_w)
                    if mapped is not None:
                        rects.append(mapped)

        # Exclude visible popup QMenus (they are top-level windows).
        app = QApplication.instance()
        if app is not None:
            for top in app.topLevelWidgets():
                if isinstance(top, QMenu) and isValid(top) and top.isVisible():
                    mapped = self._widget_rect_in_overlay(top)
                    if mapped is not None:
                        rects.append(mapped)

        return rects

    def is_point_excluded(self, pos_or_x, y=None) -> bool:
        if y is not None:
            pt = QPoint(int(round(pos_or_x)), int(round(y)))
        elif isinstance(pos_or_x, QPointF):
            pt = QPoint(int(round(pos_or_x.x())), int(round(pos_or_x.y())))
        elif isinstance(pos_or_x, QPoint):
            pt = pos_or_x
        else:
            pt = QPoint(int(round(pos_or_x[0])), int(round(pos_or_x[1])))
        return any(rect.contains(pt) for rect in self.exclusion_rects())

    def particle_positions(self) -> list[tuple[float, float, int]]:
        """Return current (x, y, layer) screen coordinates for deterministic inspection/testing."""
        w = max(1.0, float(self.width()))
        h = max(1.0, float(self.height()))
        coords: list[tuple[float, float, int]] = []
        for flake in self._particles:
            sway = math.sin(self._elapsed_s * flake.sway_freq * math.tau + flake.sway_phase) * flake.sway_amp
            px = (flake.nx * w + sway) % w
            py = flake.ny * h
            coords.append((px, py, flake.layer))
        return coords

    def _current_exclusions(self, *, force: bool = False) -> tuple[list[QRect], bool]:
        """Return (exclusion_rects, changed) using a short-TTL cache plus instant popup detection."""
        app = QApplication.instance()
        popup = app.activePopupWidget() if app is not None else None
        popup_id = id(popup) if popup is not None else 0
        now_ms = float(self._clock.elapsed()) if self._clock.isValid() else 0.0
        stale = (
            force
            or is_festive_frozen()
            or self._excl_cache_rects is None
            or popup_id != self._last_popup_id
            or (now_ms - self._excl_cache_ms) >= self._EXCLUSION_CACHE_TTL_MS
        )
        if not stale:
            return self._excl_cache_rects, False
        fresh = self.exclusion_rects()
        changed = self._excl_cache_rects is not None and fresh != self._excl_cache_rects
        self._excl_cache_rects = fresh
        self._excl_cache_ms = now_ms
        self._last_popup_id = popup_id
        return fresh, changed

    def _compute_flake_boxes(self, w: float, h: float, exclusions: list[QRect]) -> list[QRect | None]:
        bounds = self.rect()
        boxes: list[QRect | None] = []
        elapsed_tau = self._elapsed_s * math.tau
        for flake in self._particles:
            sway = math.sin(elapsed_tau * flake.sway_freq + flake.sway_phase) * flake.sway_amp
            px = (flake.nx * w + sway) % w
            py = flake.ny * h
            pad = int(math.ceil(flake.radius + 2.5))
            flake_box = QRect(int(px) - pad, int(py) - pad, pad * 2 + 1, pad * 2 + 1)
            if any(rect.intersects(flake_box) for rect in exclusions):
                boxes.append(None)
            else:
                clipped = flake_box.intersected(bounds)
                boxes.append(clipped if not clipped.isEmpty() else None)
        return boxes

    def eventFilter(self, watched: QObject | None, event: QEvent) -> bool:
        if watched is self.parentWidget() and isValid(self):
            etype = event.type()
            if etype == QEvent.Resize and watched is not None and isValid(watched):
                self.setGeometry(watched.rect())
                self._invalidate_snow_cache()
            elif etype == QEvent.Show and watched is not None and isValid(watched):
                self.setGeometry(watched.rect())
                self.raise_()
                self._invalidate_snow_cache()
                self._sync_animation_state()
        return super().eventFilter(watched, event)

    def _step(self) -> None:
        if not isValid(self) or not self._can_animate_loop():
            self._timer.stop()
            return
        now_ms = float(self._clock.elapsed())
        dt = max(0.004, min(0.08, (now_ms - self._last_ms) / 1000.0))
        self._last_ms = now_ms
        self._elapsed_s += dt

        w = float(self.width())
        h = max(120.0, float(self.height()))
        for flake in self._particles:
            flake.ny = (flake.ny + (flake.speed_px * dt) / h) % 1.0
            if flake.layer == 2:
                flake.rotation = (flake.rotation + flake.spin_speed * dt) % math.tau

        if w <= 8.0:
            return

        exclusions, excl_changed = self._current_exclusions()
        curr_boxes = self._compute_flake_boxes(w, float(self.height()), exclusions)

        if self._force_full_repaint or excl_changed or len(self._prev_flake_rects) != len(curr_boxes):
            self._force_full_repaint = False
            self._prev_flake_rects = curr_boxes
            self.update()
            return

        dirty = QRegion()
        for prev_box, curr_box in zip(self._prev_flake_rects, curr_boxes):
            if prev_box is None and curr_box is None:
                continue
            if prev_box is not None and curr_box is not None:
                if abs(curr_box.y() - prev_box.y()) <= 48 and abs(curr_box.x() - prev_box.x()) <= 48:
                    dirty = dirty.united(prev_box.united(curr_box))
                else:
                    dirty = dirty.united(prev_box)
                    dirty = dirty.united(curr_box)
            elif prev_box is not None:
                dirty = dirty.united(prev_box)
            else:
                dirty = dirty.united(curr_box)

        self._prev_flake_rects = curr_boxes
        if not dirty.isEmpty():
            self.update(dirty)

    def paintEvent(self, event) -> None:
        if not self._should_render_particles() or self._briefly_paused:
            return
        w = float(self.width())
        h = float(self.height())
        if w <= 8.0 or h <= 8.0:
            return

        paint_rect = event.rect()
        paint_region = event.region()
        multi_rect = paint_region.rectCount() > 1

        exclusions, _ = self._current_exclusions(force=is_festive_frozen())
        relevant_exclusions = [rect for rect in exclusions if rect.intersects(paint_rect)]
        clip_region = QRegion(paint_rect)
        for rect in relevant_exclusions:
            clip_region = clip_region.subtracted(QRegion(rect))
        if clip_region.isEmpty():
            return

        pal = theme()
        dark = theme_name() == 'dark'
        snow_color = QColor(pal['snow'])
        ice_color = QColor(pal.get('ice', pal['snow']))

        if dark:
            far_col = _with_alpha(snow_color, 175)
            mid_col = _with_alpha(snow_color, 218)
            mid_core = _with_alpha(ice_color, 170)
            near_col = _with_alpha(snow_color, 242)
            near_core = _with_alpha(ice_color, 165)
        else:
            # Blend ice with snow so blue-white snowflakes read unmistakably on warm paper/workspace.
            far_col = _with_alpha(_mix_color(ice_color, snow_color, 0.42), 148)
            mid_col = _with_alpha(_mix_color(ice_color, snow_color, 0.28), 184)
            mid_core = _with_alpha(snow_color, 224)
            near_col = _with_alpha(_mix_color(ice_color, snow_color, 0.20), 216)
            near_core = _with_alpha(snow_color, 232)

        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setClipRegion(clip_region)

        elapsed_tau = self._elapsed_s * math.tau
        for flake in self._particles:
            sway = math.sin(elapsed_tau * flake.sway_freq + flake.sway_phase) * flake.sway_amp
            px = (flake.nx * w + sway) % w
            py = flake.ny * h
            pad = int(math.ceil(flake.radius + 2.5))
            flake_box = QRect(int(px) - pad, int(py) - pad, pad * 2 + 1, pad * 2 + 1)
            if not paint_rect.intersects(flake_box):
                continue
            if multi_rect and not paint_region.intersects(flake_box):
                continue
            if relevant_exclusions and any(rect.intersects(flake_box) for rect in relevant_exclusions):
                continue

            if flake.layer == 2:
                _draw_snowflake_sprite(p, px, py, flake.radius, near_col, flake.rotation, core_color=near_core)
            elif flake.layer == 1:
                p.setPen(Qt.NoPen)
                p.setBrush(mid_col)
                p.drawEllipse(QPointF(px, py), flake.radius, flake.radius)
                # Subtle crystalline sparkle center
                p.setBrush(mid_core)
                p.drawEllipse(QPointF(px, py), flake.radius * 0.48, flake.radius * 0.48)
            else:
                p.setPen(Qt.NoPen)
                p.setBrush(far_col)
                p.drawEllipse(QPointF(px, py), flake.radius, flake.radius)
        p.end()


# ---------------------------------------------------------------------------
# 4. Batch Completion "Unwrap the Gift" Celebration Overlay
# ---------------------------------------------------------------------------

@dataclass(slots=True)
class _ConfettiDot:
    vx: float
    vy: float
    radius: float
    color_idx: int  # 0=accent, 1=candle, 2=pine, 3=snow/ice snowflake
    rotation: float
    spin: float
    is_snowflake: bool
    shape: str = 'dot'  # 'dot' | 'snowflake' | 'star'
    ox: float = 0.0
    oy: float = 0.0


class CelebrationOverlay(_FestiveOverlayBase):
    """Non-blocking completion burst (<=700ms confetti + manga speech bubble)."""

    CONFETTI_COUNT = 42
    CONFETTI_DURATION_MS = 680
    BUBBLE_HOLD_MS = 3_000
    BUBBLE_REDUCED_HOLD_MS = 2_000
    BUBBLE_FADE_MS = 350
    FRAME_INTERVAL_MS = 16
    FROZEN_SNAPSHOT_MS = 180.0

    def __init__(self, parent: QWidget) -> None:
        self._active = False
        self._reduced_snapshot = False
        self._elapsed_ms = 0.0
        self._origin = QPointF(0.0, 0.0)
        self._anchor_rect: QRect | None = None
        self._particles: list[_ConfettiDot] = []
        self._frame_timer: QTimer | None = None
        self._hold_timer: QTimer | None = None

        super().__init__(parent)
        self._clock = QElapsedTimer()
        self._frame_timer = QTimer(self)
        self._frame_timer.setTimerType(Qt.PreciseTimer)
        self._frame_timer.setInterval(self.FRAME_INTERVAL_MS)
        self._frame_timer.timeout.connect(self._step)

        self._hold_timer = QTimer(self)
        self._hold_timer.setSingleShot(True)
        self._hold_timer.timeout.connect(self._on_hold_finished)

        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WA_TranslucentBackground, True)

        if parent is not None and isValid(parent):
            self.setGeometry(parent.rect())
            parent.installEventFilter(self)
        self.hide()

    def _all_timers(self) -> tuple[QTimer, ...]:
        return (self._frame_timer, self._hold_timer, self._unfocus_timer)

    def is_active(self) -> bool:
        return self._active

    @property
    def particles(self) -> tuple[_ConfettiDot, ...]:
        return tuple(self._particles)

    def headline_text(self) -> str:
        return tr('圣诞快乐！')

    def subtitle_text(self) -> str:
        return tr('每一页译稿，都是寄给另一种语言读者的礼物。')

    def dismiss(self) -> None:
        self._active = False
        self._particles.clear()
        self._frame_timer.stop()
        self._hold_timer.stop()
        self._unfocus_timer.stop()
        if isValid(self) and self.isVisible():
            self.hide()

    def _sync_animation_state(self) -> None:
        if not isValid(self) or self._frame_timer is None or self._hold_timer is None:
            return
        if not is_christmas_decor():
            self.dismiss()
            return
        if not self._active:
            self._frame_timer.stop()
            self._hold_timer.stop()
            return
        if is_festive_frozen() or self._window_minimized:
            self._frame_timer.stop()
            self._hold_timer.stop()

    def _compute_bubble_rect(self) -> QRectF:
        w = max(240.0, float(self.width()))
        h = max(180.0, float(self.height()))
        margin = 20.0
        max_bubble_w = min(420.0, max(220.0, w - 2.0 * margin))

        head_font = display_font(18)
        sub_font = ui_font(12)
        head_fm = QFontMetricsF(head_font)
        sub_fm = QFontMetricsF(sub_font)

        head_w = head_fm.horizontalAdvance(self.headline_text()) + 28.0
        sub_bounds = sub_fm.boundingRect(
            QRectF(0.0, 0.0, max_bubble_w - 36.0, 200.0),
            Qt.TextWordWrap,
            self.subtitle_text(),
        )
        bubble_w = min(max_bubble_w, max(240.0, max(head_w, sub_bounds.width()) + 36.0))
        bubble_h = max(68.0, head_fm.height() + sub_bounds.height() + 28.0)

        if self._anchor_rect is not None and not self._anchor_rect.isEmpty():
            anchor = QRectF(self._anchor_rect)
            cx = anchor.center().x()
            # Keep clear of the anchor control (e.g. start/stop buttons or topbar).
            if anchor.height() <= 96.0:
                below_y = anchor.bottom() + 18.0
                above_y = anchor.top() - bubble_h - 22.0
                if below_y + bubble_h + margin <= h:
                    top_y = below_y
                elif above_y >= margin:
                    top_y = above_y
                else:
                    top_y = max(margin, min(h - bubble_h - margin, anchor.bottom() + 10.0))
            else:
                top_y = max(margin + 16.0, min(anchor.top() + 56.0, h - bubble_h - margin))
        else:
            cx = w * (0.56 if w >= 960.0 else 0.5)
            top_y = max(124.0, min(h * 0.24, h - bubble_h - margin))

        left_x = max(margin, min(w - bubble_w - margin, cx - bubble_w * 0.5))
        top_y = max(margin, min(h - bubble_h - margin, top_y))
        return QRectF(left_x, top_y, bubble_w, bubble_h)

    def bubble_rect(self) -> QRectF:
        return self._compute_bubble_rect()

    def trigger(self, anchor_rect: QRect | QRectF | None = None) -> bool:
        """Start the completion celebration (returns False when Christmas decor is inactive)."""
        if not is_christmas_decor():
            self.dismiss()
            return False

        parent = self.parentWidget()
        if parent is not None and isValid(parent):
            self.setGeometry(parent.rect())

        if anchor_rect is None:
            self._anchor_rect = None
        elif isinstance(anchor_rect, QRectF):
            self._anchor_rect = anchor_rect.toAlignedRect()
        else:
            self._anchor_rect = QRect(anchor_rect)

        bubble = self._compute_bubble_rect()
        self._origin = bubble.center()

        self._frame_timer.stop()
        self._hold_timer.stop()
        self._active = True
        self._reduced_snapshot = reduced_motion()
        self._particles.clear()

        if not self._reduced_snapshot:
            rng = random.Random(festive_seed() + 77) if is_festive_frozen() else random.Random()
            half_w = bubble.width() * 0.5
            half_h = bubble.height() * 0.5
            for idx in range(self.CONFETTI_COUNT):
                # 22 halftone dots + 10 6-point snowflakes + 10 tiny candle-gold 4-point stars = 42 pieces
                if idx >= 32:
                    shape = 'star'
                    is_flake = False
                    color_idx = 1
                    radius = rng.uniform(3.4, 5.0)
                elif idx >= 22:
                    shape = 'snowflake'
                    is_flake = True
                    color_idx = 3
                    radius = rng.uniform(3.4, 4.8)
                else:
                    shape = 'dot'
                    is_flake = False
                    color_idx = idx % 3
                    radius = rng.uniform(2.6, 4.8)

                if idx < 26:
                    # Top perimeter fan bursting upward & outward above the speech bubble.
                    t_span = ((idx + rng.uniform(0.15, 0.85)) / 26.0) * 2.0 - 1.0
                    ox = t_span * half_w * 0.96
                    oy = -half_h - rng.uniform(3.0, 9.0)
                    angle = math.atan2(-1.05, t_span * 1.15) + rng.uniform(-0.28, 0.28)
                    speed = rng.uniform(195.0, 365.0)
                    vx = math.cos(angle) * speed
                    vy = math.sin(angle) * speed
                else:
                    # Flanking left/right perimeter bursts clearly framing both sides of the bubble.
                    side = -1.0 if (idx % 2 == 0) else 1.0
                    ox = side * (half_w + rng.uniform(4.0, 10.0))
                    oy = rng.uniform(-half_h * 0.85, half_h * 0.45)
                    vx = side * rng.uniform(175.0, 340.0)
                    vy = rng.uniform(-220.0, -30.0)
                self._particles.append(_ConfettiDot(
                    vx=vx,
                    vy=vy,
                    radius=radius,
                    color_idx=color_idx,
                    rotation=rng.uniform(0.0, math.tau),
                    spin=rng.uniform(-4.0, 4.0),
                    is_snowflake=is_flake,
                    shape=shape,
                    ox=ox,
                    oy=oy,
                ))

        self.show()
        self.raise_()

        if is_festive_frozen():
            self._elapsed_ms = 0.0 if self._reduced_snapshot else self.FROZEN_SNAPSHOT_MS
            self.update()
            return True

        self._elapsed_ms = 0.0
        self._clock.restart()
        if self._reduced_snapshot:
            # Reduced-motion: static speech bubble for 2s with zero frame timers, then fade/hide.
            self._hold_timer.start(self.BUBBLE_REDUCED_HOLD_MS)
        else:
            self._frame_timer.start()
        self.update()
        return True

    def _on_hold_finished(self) -> None:
        if not isValid(self) or not self._active:
            return
        if self._reduced_snapshot:
            self.dismiss()
            return
        self._elapsed_ms = float(self.BUBBLE_HOLD_MS)
        if not self._frame_timer.isActive():
            self._frame_timer.start()
        self.update()

    def _step(self) -> None:
        if not isValid(self) or not self._active or not is_christmas_decor():
            self.dismiss()
            return
        elapsed = float(self._clock.elapsed())
        self._elapsed_ms = elapsed

        total_ms = float(self.BUBBLE_HOLD_MS + self.BUBBLE_FADE_MS)
        if elapsed >= total_ms:
            self.dismiss()
            return

        # After confetti finishes (<= 680ms), stop the 30fps loop during static hold until 3000ms.
        if self.CONFETTI_DURATION_MS <= elapsed < self.BUBBLE_HOLD_MS:
            self._frame_timer.stop()
            remaining = max(16, int(round(self.BUBBLE_HOLD_MS - elapsed)))
            self._hold_timer.start(remaining)
        self.update()

    def _bubble_opacity(self) -> float:
        if not self._active:
            return 0.0
        if self._reduced_snapshot or is_festive_frozen():
            return 1.0
        if self._elapsed_ms < 140.0:
            t = max(0.0, self._elapsed_ms / 140.0)
            return 1.0 - (1.0 - t) ** 3
        if self._elapsed_ms <= self.BUBBLE_HOLD_MS:
            return 1.0
        fade_t = min(1.0, (self._elapsed_ms - self.BUBBLE_HOLD_MS) / float(self.BUBBLE_FADE_MS))
        return max(0.0, 1.0 - fade_t)

    def eventFilter(self, watched: QObject | None, event: QEvent) -> bool:
        if watched is self.parentWidget() and isValid(self) and event.type() == QEvent.Resize:
            if watched is not None and isValid(watched):
                self.setGeometry(watched.rect())
                if self._active:
                    self.update()
        return super().eventFilter(watched, event)

    def paintEvent(self, event) -> None:
        if not self._active or not is_christmas_decor():
            return
        w = float(self.width())
        h = float(self.height())
        if w <= 20.0 or h <= 20.0:
            return

        pal = theme()
        dark = theme_name() == 'dark'
        accent = QColor(pal['accent'])
        accent_line = QColor(pal['accentLine'])
        accent_ink = QColor(pal['accentInk'])
        candle = QColor(pal['candle'])
        pine = QColor(pal['pine'])
        snow = QColor(pal['snow'])
        ice = QColor(pal.get('ice', pal['snow']))
        elevated = QColor(pal['elevated'])
        ink = QColor(pal['ink'])
        secondary = QColor(pal['secondary'])
        flake_tint = snow if dark else _mix_color(ice, snow, 0.22)
        confetti_palette = (accent, candle, pine, flake_tint)

        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)

        # 1. Confetti burst (<= 680ms): halftone dots, 6-pt snowflakes, and tiny gold 4-pt stars.
        if self._particles and self._elapsed_ms < self.CONFETTI_DURATION_MS:
            progress = max(0.0, min(1.0, self._elapsed_ms / float(self.CONFETTI_DURATION_MS)))
            t_sec = self._elapsed_ms / 1000.0
            drag = 1.0 - 0.28 * progress
            fade = 1.0 if progress <= 0.55 else max(0.0, 1.0 - (progress - 0.55) / 0.45)
            alpha = int(round(240 * fade))
            if alpha > 2:
                gravity = 380.0
                for dot in self._particles:
                    px = self._origin.x() + dot.ox + dot.vx * t_sec * drag
                    py = self._origin.y() + dot.oy + dot.vy * t_sec * drag + 0.5 * gravity * (t_sec ** 2)
                    col = _with_alpha(confetti_palette[dot.color_idx], alpha)
                    if dot.shape == 'snowflake' or dot.is_snowflake:
                        core = _with_alpha(ice if dark else snow, int(alpha * 0.85))
                        _draw_snowflake_sprite(p, px, py, dot.radius, col, dot.rotation + dot.spin * t_sec, core_color=core)
                    elif dot.shape == 'star':
                        p.setPen(Qt.NoPen)
                        p.setBrush(col)
                        p.drawPolygon(_star_polygon(px, py, dot.radius, dot.radius * 0.36, points=4, start_angle=dot.rotation + dot.spin * t_sec))
                        p.setBrush(_with_alpha(accent_ink, int(alpha * 0.72)))
                        p.drawEllipse(QPointF(px, py), max(0.8, dot.radius * 0.2), max(0.8, dot.radius * 0.2))
                    else:
                        p.setPen(Qt.NoPen)
                        p.setBrush(col)
                        p.drawEllipse(QPointF(px, py), dot.radius, dot.radius)

        # 2. Crisp manga speech bubble
        bubble_alpha = self._bubble_opacity()
        if bubble_alpha > 0.01:
            bubble = self._compute_bubble_rect()
            p.save()
            p.setOpacity(bubble_alpha)

            # Build speech bubble path with small bottom manga tail
            rad = 14.0
            tail_w = 12.0
            tail_h = 9.0
            tail_cx = bubble.center().x()
            path = QPainterPath()
            path.addRoundedRect(bubble, rad, rad)
            tail = QPainterPath()
            tail.moveTo(tail_cx - tail_w * 0.5, bubble.bottom() - 1.0)
            tail.lineTo(tail_cx, bubble.bottom() + tail_h)
            tail.lineTo(tail_cx + tail_w * 0.5, bubble.bottom() - 1.0)
            tail.closeSubpath()
            bubble_shape = path.united(tail)

            # Soft drop shadow
            p.save()
            p.translate(0.0, 4.0)
            p.setPen(Qt.NoPen)
            p.setBrush(_with_alpha(ink, 46 if dark else 24))
            p.drawPath(bubble_shape)
            p.restore()

            # Bubble fill & crisp festive accent border
            p.setBrush(elevated)
            p.setPen(QPen(accent_line, 2.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawPath(bubble_shape)

            # Headline with small candle-gold star accent
            head_font = display_font(18)
            sub_font = ui_font(12)
            head_fm = QFontMetricsF(head_font)
            head_text = self.headline_text()
            sub_text = self.subtitle_text()

            inner = bubble.adjusted(18.0, 12.0, -18.0, -12.0)
            head_h = head_fm.height()
            head_w = head_fm.horizontalAdvance(head_text)
            star_r = 5.5
            star_gap = 6.0
            total_head_w = star_r * 2.0 + star_gap + head_w
            start_x = inner.center().x() - total_head_w * 0.5
            star_cy = inner.top() + head_h * 0.5

            p.setPen(Qt.NoPen)
            p.setBrush(candle)
            p.drawPolygon(_star_polygon(start_x + star_r, star_cy, star_r, star_r * 0.44))

            p.setFont(head_font)
            p.setPen(ink)
            head_rect = QRectF(start_x + star_r * 2.0 + star_gap, inner.top(), head_w + 4.0, head_h)
            p.drawText(head_rect, Qt.AlignVCenter | Qt.AlignLeft, head_text)

            p.setFont(sub_font)
            p.setPen(secondary)
            sub_rect = QRectF(inner.left(), inner.top() + head_h + 4.0, inner.width(), inner.height() - head_h - 4.0)
            p.drawText(sub_rect, Qt.AlignHCenter | Qt.AlignTop | Qt.TextWordWrap, sub_text)

            # Tilted Santa hat perched on top-left corner of speech bubble + holly sprig on bottom-right corner.
            hat_sz = 28.0
            hat_x = max(2.0, bubble.left() - hat_sz * 0.24)
            hat_y = max(2.0, bubble.top() - hat_sz * 0.54)
            _draw_santa_hat(p, QRectF(hat_x, hat_y, hat_sz, hat_sz), angle_deg=-22.0, shadow=True)

            holly_sz = 22.0
            holly_x = min(w - holly_sz - 2.0, bubble.right() - holly_sz * 0.68)
            holly_y = min(h - holly_sz - 2.0, bubble.bottom() - holly_sz * 0.58)
            _draw_holly_sprig(p, QRectF(holly_x, holly_y, holly_sz, holly_sz), angle_deg=12.0)
            p.restore()

        p.end()


__all__ = [
    'BrandOrnament',
    'CelebrationOverlay',
    'DEFAULT_FESTIVE_SEED',
    'GarlandStrip',
    'SnowfallOverlay',
    'UNFOCUSED_PAUSE_MS',
    'attach_brand_ornament',
    'festive_bulb_colors',
    'festive_seed',
    'is_christmas_decor',
    'is_festive_frozen',
    'set_festive_freeze',
]
