"""Festive Christmas overlays ("雪夜特刊"): garland, brand star, snowfall, and celebration.

All overlays are strictly mouse-transparent (WA_TransparentForMouseEvents, NoFocus),
derive every color from active theme() tokens (zero hardcoded colors), draw and run
nothing (zero active timers) outside the Christmas skin, respect reduced_motion(),
and pause looping animations when minimized or unfocused for 30 seconds.
"""
from __future__ import annotations

from dataclasses import dataclass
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
    QPolygonF,
    QRadialGradient,
    QRegion,
)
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
from .theme import display_font, theme, theme_changed, theme_name, ui_font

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


def _star_polygon(cx: float, cy: float, outer_r: float, inner_r: float, points: int = 5) -> QPolygonF:
    verts: list[QPointF] = []
    step = math.pi / points
    start = -math.pi * 0.5
    for idx in range(points * 2):
        radius = outer_r if idx % 2 == 0 else inner_r
        angle = start + idx * step
        verts.append(QPointF(cx + math.cos(angle) * radius, cy + math.sin(angle) * radius))
    return QPolygonF(verts)


def _draw_snowflake_vector(
    painter: QPainter,
    cx: float,
    cy: float,
    radius: float,
    color: QColor,
    angle_rad: float = 0.0,
) -> None:
    """Draw a crisp 6-point vector snowflake crystal centered at (cx, cy)."""
    pen = QPen(color, max(0.85, radius * 0.30), Qt.SolidLine, Qt.RoundCap)
    painter.setPen(pen)
    painter.setBrush(Qt.NoBrush)
    branch_start = radius * 0.52
    branch_len = radius * 0.34
    for arm in range(3):
        theta = angle_rad + arm * (math.pi / 3.0)
        dx = math.cos(theta) * radius
        dy = math.sin(theta) * radius
        painter.drawLine(QPointF(cx - dx, cy - dy), QPointF(cx + dx, cy + dy))
        if radius >= 2.2:
            for sign in (-1.0, 1.0):
                bx = cx + math.cos(theta) * branch_start * sign
                by = cy + math.sin(theta) * branch_start * sign
                for delta in (-0.65, 0.65):
                    tip_theta = theta + delta
                    tx = bx + math.cos(tip_theta) * branch_len * sign
                    ty = by + math.sin(tip_theta) * branch_len * sign
                    painter.drawLine(QPointF(bx, by), QPointF(tx, ty))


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
    """Thin string-light garland across the topbar bottom edge (12px height)."""

    HEIGHT = 12
    NARROW_BREAKPOINT = 960
    FRAME_INTERVAL_MS = 33

    def __init__(self, parent: QWidget | None = None) -> None:
        self._bulb_count = 0
        self._breathing: dict[int, tuple[float, float]] = {}
        self._timer: QTimer | None = None
        super().__init__(parent)
        self._clock = QElapsedTimer()
        self._clock.start()
        self._timer = QTimer(self)
        self._timer.setInterval(self.FRAME_INTERVAL_MS)
        self._timer.timeout.connect(self._tick)

        self.setFixedHeight(self.HEIGHT)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self._rebuild_bulbs(max(1, self.width()))
        self._sync_animation_state()

    @classmethod
    def bulb_count_for_width(cls, width: int) -> int:
        if width < cls.NARROW_BREAKPOINT:
            return max(6, min(12, int(round(max(1, width) / 78.0))))
        return max(14, min(24, int(round(width / 62.0))))

    def uses_sag(self, width: int | None = None) -> bool:
        w = self.width() if width is None else int(width)
        return w >= self.NARROW_BREAKPOINT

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
        if reason == 'freeze':
            self._bulb_count = 0
            self._rebuild_bulbs(max(1, self.width()))
        super()._on_environment_changed(reason)

    def _tick(self) -> None:
        if not isValid(self) or not self._can_animate_loop():
            self._timer.stop()
            return
        self.update()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._rebuild_bulbs(max(1, self.width()))

    def _wire_y(self, t: float, *, sag: bool) -> float:
        if not sag:
            return 2.0
        # Gentle shallow parabolic sag peaking at +2.4px in the center.
        return 1.5 + 2.4 * 4.0 * t * (1.0 - t)

    def _bulb_brightness(self, idx: int, elapsed_ms: float) -> float:
        if idx not in self._breathing or not self._can_animate_loop():
            return 1.0
        period_ms, phase = self._breathing[idx]
        wave = math.sin(math.tau * (elapsed_ms / period_ms) + phase)
        return 0.8 + 0.2 * wave

    def paintEvent(self, event) -> None:
        if not is_christmas_decor():
            return
        w = float(self.width())
        h = float(self.height())
        if w <= 16.0 or h <= 4.0:
            return
        self._rebuild_bulbs(int(w))
        count = self._bulb_count
        if count <= 0:
            return

        pal = theme()
        dark = theme_name() == 'dark'
        bulbs = festive_bulb_colors(pal)
        wire_color = _with_alpha(QColor(pal['ruleStrong']), 185 if dark else 160)
        socket_color = QColor(pal['secondary'])
        glint_color = QColor(pal['accentInk'])
        sag = self.uses_sag(int(w))
        margin = min(22.0, w * 0.06)
        span = max(1.0, w - 2.0 * margin)

        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)

        # Draw thin slightly sagging (or straight on narrow widths) wire.
        wire = QPainterPath()
        wire.moveTo(0.0, self._wire_y(0.0, sag=sag))
        if sag:
            mid_y = self._wire_y(0.5, sag=True)
            # Quadratic Bezier control point so midpoint hits mid_y.
            ctrl_y = 2.0 * mid_y - self._wire_y(0.0, sag=True)
            wire.quadTo(w * 0.5, ctrl_y, w, self._wire_y(1.0, sag=True))
        else:
            wire.lineTo(w, self._wire_y(1.0, sag=False))
        p.setPen(QPen(wire_color, 1.1, Qt.SolidLine, Qt.RoundCap))
        p.setBrush(Qt.NoBrush)
        p.drawPath(wire)

        elapsed_ms = float(self._clock.elapsed()) if self._clock.isValid() else 0.0
        for idx in range(count):
            t = (idx + 0.5) / float(count)
            bx = margin + t * span
            wy = self._wire_y(t, sag=sag)
            brightness = self._bulb_brightness(idx, elapsed_ms)
            bulb_color = bulbs[idx % len(bulbs)]

            # Tiny bulb socket on the wire
            p.setPen(Qt.NoPen)
            p.setBrush(socket_color)
            p.drawRoundedRect(QRectF(bx - 1.2, wy - 0.3, 2.4, 1.5), 0.5, 0.5)

            # Soft radial halo around lit bulb
            cy = wy + 3.6
            halo_r = 4.8 + 1.1 * (brightness - 0.6) / 0.4
            halo_peak = int(round((115 if dark else 68) * brightness))
            halo = QRadialGradient(QPointF(bx, cy), halo_r)
            halo.setColorAt(0.0, _with_alpha(bulb_color, halo_peak))
            halo.setColorAt(0.55, _with_alpha(bulb_color, int(halo_peak * 0.38)))
            halo.setColorAt(1.0, _with_alpha(bulb_color, 0))
            p.setBrush(halo)
            p.drawEllipse(QPointF(bx, cy), halo_r, halo_r)

            # Crisp rounded bulb body
            body_alpha = int(round(255 * (0.65 + 0.35 * brightness)))
            body = _mix_color(bulb_color, glint_color, 0.18 * (brightness - 0.6) / 0.4)
            p.setBrush(_with_alpha(body, body_alpha))
            p.drawEllipse(QPointF(bx, cy), 2.1, 2.5)

            # Subtle specular highlight dot
            p.setBrush(_with_alpha(glint_color, int(round(160 * brightness))))
            p.drawEllipse(QPointF(bx - 0.65, cy - 0.75), 0.65, 0.65)
        p.end()


# ---------------------------------------------------------------------------
# 2. Brand Wordmark Gold Star Ornament
# ---------------------------------------------------------------------------

class BrandOrnament(_FestiveOverlayBase):
    """Paints a candle-gold 5-point star over the 'i' dot of the ComiTrans wordmark."""

    SPARKLE_INTERVAL_MS = 8_000
    SPARKLE_DURATION_MS = 300
    FRAME_INTERVAL_MS = 33

    def __init__(self, target_label: QLabel, parent: QWidget | None = None) -> None:
        self._target = target_label
        self._sparkling = False
        self._cooldown_timer: QTimer | None = None
        self._frame_timer: QTimer | None = None

        host = target_label if parent is None else parent
        super().__init__(host)
        self._sparkle_clock = QElapsedTimer()

        self._cooldown_timer = QTimer(self)
        self._cooldown_timer.setSingleShot(True)
        self._cooldown_timer.setInterval(self.SPARKLE_INTERVAL_MS)
        self._cooldown_timer.timeout.connect(self._begin_sparkle)

        self._frame_timer = QTimer(self)
        self._frame_timer.setInterval(self.FRAME_INTERVAL_MS)
        self._frame_timer.timeout.connect(self._step_sparkle)

        if isValid(target_label):
            target_label.installEventFilter(self)
        self._sync_geometry()
        self.show()
        self.raise_()
        self._sync_animation_state()

    def _all_timers(self) -> tuple[QTimer, ...]:
        return (self._cooldown_timer, self._frame_timer, self._unfocus_timer)

    def _sync_geometry(self) -> None:
        if not isValid(self) or not isValid(self._target):
            return
        parent = self.parentWidget()
        if parent is None or parent is self._target:
            rect = self._target.rect()
        else:
            win = parent.window()
            if win is not None and self._target.window() is win:
                top_left = parent.mapFrom(win, self._target.mapTo(win, QPoint(0, 0)))
            else:
                top_left = parent.mapFromGlobal(self._target.mapToGlobal(QPoint(0, 0)))
            rect = QRect(top_left, self._target.size())
        if self.geometry() != rect:
            self.setGeometry(rect)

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
            if etype in (QEvent.Resize, QEvent.Move, QEvent.FontChange, QEvent.LayoutRequest):
                self._sync_geometry()
                self.update()
            elif etype == QEvent.Show:
                self._sync_geometry()
                self.show()
                self.raise_()
                self._sync_animation_state()
            elif etype == QEvent.Hide:
                self._cooldown_timer.stop()
                self._frame_timer.stop()
                self._sparkling = False
        return super().eventFilter(watched, event)

    def _locate_i_dot(self) -> tuple[QPointF, QRectF] | None:
        """Locate the 'i' dot center and mask rect in overlay coordinates via QFontMetrics."""
        if not isValid(self._target):
            return None
        text = self._target.text()
        idx = text.find('i')
        if idx < 0:
            return None

        font = self._target.font()
        fm = QFontMetricsF(font)
        contents = self._target.contentsRect()
        align = self._target.alignment()

        total_w = fm.horizontalAdvance(text)
        if align & Qt.AlignHCenter:
            text_x = float(contents.left()) + (float(contents.width()) - total_w) * 0.5
        elif align & Qt.AlignRight:
            text_x = float(contents.right()) - total_w
        else:
            text_x = float(contents.left())

        if align & Qt.AlignTop:
            line_top = float(contents.top())
        elif align & Qt.AlignBottom:
            line_top = float(contents.bottom()) - fm.height()
        else:
            line_top = float(contents.top()) + (float(contents.height()) - fm.height()) * 0.5
        baseline_y = line_top + fm.ascent()

        prefix = text[:idx]
        prefix_w = fm.horizontalAdvance(prefix)
        glyph_w = max(4.0, fm.horizontalAdvance(prefix + 'i') - prefix_w)

        # Inspect glyph subpaths to find the exact dot of 'i' above the stem.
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
            return (dot_rect.center(), dot_rect)

        # Fallback using tightBoundingRect if outline subpaths are unavailable.
        tight = fm.tightBoundingRect('i')
        dot_size = max(4.0, min(glyph_w * 0.9, max(4.0, tight.height() * 0.25)))
        cx = text_x + prefix_w + glyph_w * 0.5
        cy = baseline_y + tight.top() + dot_size * 0.5
        dot_rect = QRectF(cx - dot_size * 0.5, cy - dot_size * 0.5, dot_size, dot_size)
        return (QPointF(cx, cy), dot_rect)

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
        if located is None:
            return
        center, dot_rect = located
        pal = theme()
        dark = theme_name() == 'dark'
        candle = QColor(pal['candle'])
        highlight = QColor(pal['accentInk'])
        mask_bg = QColor(pal['paper'])
        outer_r = max(5.0, min(8.5, max(dot_rect.width(), dot_rect.height()) * 0.62))
        inner_r = outer_r * 0.44

        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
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
                arm = (3.4 + 2.2 * strength)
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
    layer: int  # 0=far (1.5px), 1=mid (2.5px), 2=near (4px 6-pt snowflake)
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
    """Full-window mouse-transparent snowfall overlay with automatic exclusion zones."""

    MAX_PARTICLES = 60
    FRAME_INTERVAL_MS = 33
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

        super().__init__(parent)
        self._clock = QElapsedTimer()
        self._clock.start()
        self._timer = QTimer(self)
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
        # 28 far (1.5px) + 20 mid (2.5px) + 12 near (4px 6-point snowflake) = 60 max
        specs = (
            (0, 28, 16.0, 24.0, 5.0, 9.0, 0.75, 0.85),
            (1, 20, 25.0, 36.0, 9.0, 14.0, 1.15, 1.35),
            (2, 12, 33.0, 46.0, 13.0, 19.0, 2.0, 2.5),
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

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)
        if not self._enabled:
            self._brief_pause_timer.stop()
            self._briefly_paused = False
        self._sync_animation_state()
        self.update()

    def is_enabled(self) -> bool:
        return self._enabled

    def set_session_paused(self, paused: bool) -> None:
        self._session_paused = bool(paused)
        if self._session_paused:
            self._brief_pause_timer.stop()
            self._briefly_paused = False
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
        self._brief_pause_timer.start(max(16, int(ms)))

    def _on_brief_pause_end(self) -> None:
        if not isValid(self):
            return
        self._briefly_paused = False
        self._sync_animation_state()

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
        super()._on_environment_changed(reason)

    # -- Exclusion zone management ------------------------------------------

    def register_exclusion_widget(self, widget: QWidget | None) -> None:
        if widget is None or not isValid(widget):
            return
        for ref in self._exclusion_widgets:
            if ref() is widget:
                return
        self._exclusion_widgets.append(weakref(widget))

    def unregister_exclusion_widget(self, widget: QWidget | None) -> None:
        self._exclusion_widgets = [
            ref for ref in self._exclusion_widgets
            if ref() is not None and ref() is not widget
        ]

    def register_exclusion_rect_provider(
        self,
        key: Hashable,
        fn: Callable[[], QRect | QRectF | None],
    ) -> None:
        self._exclusion_providers[key] = fn

    def unregister_exclusion_rect_provider(self, key: Hashable) -> None:
        self._exclusion_providers.pop(key, None)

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

    def eventFilter(self, watched: QObject | None, event: QEvent) -> bool:
        if watched is self.parentWidget() and isValid(self):
            etype = event.type()
            if etype == QEvent.Resize and watched is not None and isValid(watched):
                self.setGeometry(watched.rect())
            elif etype == QEvent.Show and watched is not None and isValid(watched):
                self.setGeometry(watched.rect())
                self.raise_()
                self._sync_animation_state()
        return super().eventFilter(watched, event)

    def _step(self) -> None:
        if not isValid(self) or not self._can_animate_loop():
            self._timer.stop()
            return
        now_ms = float(self._clock.elapsed())
        dt = max(0.005, min(0.08, (now_ms - self._last_ms) / 1000.0))
        self._last_ms = now_ms
        self._elapsed_s += dt

        h = max(120.0, float(self.height()))
        for flake in self._particles:
            flake.ny = (flake.ny + (flake.speed_px * dt) / h) % 1.0
            if flake.layer == 2:
                flake.rotation = (flake.rotation + flake.spin_speed * dt) % math.tau
        self.update()

    def paintEvent(self, event) -> None:
        if not self._should_render_particles() or self._briefly_paused:
            return
        w = float(self.width())
        h = float(self.height())
        if w <= 8.0 or h <= 8.0:
            return

        exclusions = self.exclusion_rects()
        clip_region = QRegion(self.rect())
        for rect in exclusions:
            clip_region = clip_region.subtracted(QRegion(rect))
        if clip_region.isEmpty():
            return

        pal = theme()
        dark = theme_name() == 'dark'
        snow_color = QColor(pal['snow'])
        base_alpha = 230 if dark else 242  # 90% alpha white in dark, crisp ice-blue gray in light
        layer_alphas = (
            int(round(base_alpha * (0.55 if dark else 0.65))),
            int(round(base_alpha * (0.78 if dark else 0.85))),
            base_alpha,
        )

        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setClipRegion(clip_region)

        for flake in self._particles:
            sway = math.sin(self._elapsed_s * flake.sway_freq * math.tau + flake.sway_phase) * flake.sway_amp
            px = (flake.nx * w + sway) % w
            py = flake.ny * h
            pad = int(math.ceil(flake.radius + 1.5))
            flake_box = QRect(int(px) - pad, int(py) - pad, pad * 2, pad * 2)
            if any(rect.intersects(flake_box) for rect in exclusions):
                continue

            col = _with_alpha(snow_color, layer_alphas[flake.layer])
            if flake.layer == 2:
                _draw_snowflake_vector(p, px, py, flake.radius, col, flake.rotation)
            else:
                p.setPen(Qt.NoPen)
                p.setBrush(col)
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
    color_idx: int  # 0=accent, 1=candle, 2=pine, 3=snow snowflake
    rotation: float
    spin: float
    is_snowflake: bool
    ox: float = 0.0
    oy: float = 0.0


class CelebrationOverlay(_FestiveOverlayBase):
    """Non-blocking completion burst (<=700ms confetti + manga speech bubble)."""

    CONFETTI_COUNT = 36
    CONFETTI_DURATION_MS = 680
    BUBBLE_HOLD_MS = 3_000
    BUBBLE_REDUCED_HOLD_MS = 2_000
    BUBBLE_FADE_MS = 350
    FRAME_INTERVAL_MS = 33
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
                is_flake = idx >= 28  # 28 halftone confetti dots + 8 snowflakes = 36
                if idx < 22:
                    # Top perimeter fan bursting upward & outward above the speech bubble.
                    t_span = ((idx + rng.uniform(0.15, 0.85)) / 22.0) * 2.0 - 1.0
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
                    radius=rng.uniform(3.2, 4.4) if is_flake else rng.uniform(2.5, 4.8),
                    color_idx=3 if is_flake else (idx % 3),
                    rotation=rng.uniform(0.0, math.tau),
                    spin=rng.uniform(-4.0, 4.0),
                    is_snowflake=is_flake,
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
        candle = QColor(pal['candle'])
        pine = QColor(pal['pine'])
        snow = QColor(pal['snow'])
        elevated = QColor(pal['elevated'])
        ink = QColor(pal['ink'])
        secondary = QColor(pal['secondary'])
        confetti_palette = (accent, candle, pine, snow)

        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)

        # 1. Confetti burst (<= 680ms)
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
                    if dot.is_snowflake:
                        _draw_snowflake_vector(p, px, py, dot.radius, col, dot.rotation + dot.spin * t_sec)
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
