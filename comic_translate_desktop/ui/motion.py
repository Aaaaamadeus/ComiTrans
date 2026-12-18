"""60fps monochrome motion primitives inspired by Google AI Studio & Gemini.

Strictly preserves ComiTrans's Paper White / Night Ink manga palette while
adding responsive Material-style tactile ripples, center-out focus underlines,
gliding navigation/tab indicators, list selection rails, non-blocking overlay
transitions, and monochrome shimmer bars.
"""

from __future__ import annotations

from functools import lru_cache
import math
from weakref import ref as weakref

from PySide6.QtCore import (
    QAbstractAnimation,
    QBasicTimer,
    QElapsedTimer,
    QEasingCurve,
    QEvent,
    QObject,
    QPoint,
    QPointF,
    QPropertyAnimation,
    QRect,
    QRectF,
    QSize,
    QTimer,
    QVariantAnimation,
    Qt,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QFontMetricsF,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPalette,
    QPen,
    QPixmap,
    QPolygonF,
    QRadialGradient,
)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractItemView,
    QApplication,
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QGraphicsOpacityEffect,
    QLineEdit,
    QListWidget,
    QPlainTextEdit,
    QProgressBar,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QStyle,
    QStyledItemDelegate,
    QTabBar,
    QTabWidget,
    QTextEdit,
    QWidget,
)
from shiboken6 import isValid

DURATION_FAST = 140
DURATION_MEDIUM = 210
DURATION_SLOW = 280


EMPHASIZED_DECELERATE = QEasingCurve(QEasingCurve.OutCubic)
STANDARD = QEasingCurve(QEasingCurve.InOutCubic)

_REDUCED_MOTION = False
_MOTION_FROZEN = False
_MOTION_CONTROLLER = None
_MOTION_LISTENERS: list[tuple[weakref, str]] = []
_ACTIVE_PULSE_WIDGETS: list[weakref] = []
_UNFOCUSED_PAUSE_MS = 30_000


def _notify_motion_listeners() -> None:
    alive: list[tuple[weakref, str]] = []
    for ref, method_name in _MOTION_LISTENERS:
        obj = ref()
        if obj is None:
            continue
        if isinstance(obj, QObject) and not isValid(obj):
            continue
        alive.append((ref, method_name))
        cb = getattr(obj, method_name, None)
        if callable(cb):
            cb()
    _MOTION_LISTENERS[:] = alive
    _sync_active_pulses()


def watch_motion_state(obj, method_name: str) -> None:
    """Register a weakref-backed callback invoked when reduced-motion or freeze changes."""
    for ref, name in _MOTION_LISTENERS:
        if ref() is obj and name == method_name:
            return
    _MOTION_LISTENERS.append((weakref(obj), method_name))


def set_reduced_motion(enabled: bool) -> None:
    global _REDUCED_MOTION
    next_val = bool(enabled)
    changed = next_val != _REDUCED_MOTION
    _REDUCED_MOTION = next_val
    if changed:
        _notify_motion_listeners()


def reduced_motion() -> bool:
    return _REDUCED_MOTION


def _set_motion_frozen(frozen: bool) -> None:
    global _MOTION_FROZEN
    next_val = bool(frozen)
    changed = next_val != _MOTION_FROZEN
    _MOTION_FROZEN = next_val
    if changed:
        _notify_motion_listeners()


def _motion_frozen() -> bool:
    return _MOTION_FROZEN


def _is_christmas() -> bool:
    from .theme import theme

    return theme().get('decor') == 'christmas'


def _decor_allowed(widget: QWidget | None) -> bool:
    from .theme import decor_suppressed

    return _is_christmas() and not decor_suppressed(widget)


def _theme_color(name: str) -> QColor:
    from .theme import color

    return QColor(color(name))


def _mix_color(c1: QColor, c2: QColor, t: float) -> QColor:
    a = max(0.0, min(1.0, float(t)))
    return QColor(
        int(round(c1.red() + (c2.red() - c1.red()) * a)),
        int(round(c1.green() + (c2.green() - c1.green()) * a)),
        int(round(c1.blue() + (c2.blue() - c1.blue()) * a)),
        int(round(c1.alpha() + (c2.alpha() - c1.alpha()) * a)),
    )


def _with_alpha(c: QColor, alpha: int) -> QColor:
    out = QColor(c)
    out.setAlpha(max(0, min(255, int(alpha))))
    return out


def pulse_color() -> QColor:
    """Return the active status pulse token color (candle gold in Christmas skin)."""
    return _theme_color('candle' if _is_christmas() else 'ink')


@lru_cache(maxsize=24)
def _cached_svg_renderer(path_str: str) -> QSvgRenderer:
    return QSvgRenderer(path_str)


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
    from .theme import skin_icon_path, theme_name

    path = skin_icon_path(name, mode=theme_name(), skin=skin, fallback=False)
    if path is None:
        return False
    dev = painter.device()
    dpr = max(1.0, float(dev.devicePixelRatioF())) if dev is not None and hasattr(dev, 'devicePixelRatioF') else 1.0
    pix = _cached_svg_pixmap(str(path), max(1, int(round(rect.width() * dpr))), max(1, int(round(rect.height() * dpr))))
    if pix.isNull():
        return False
    painter.drawPixmap(rect, pix, QRectF(0.0, 0.0, float(pix.width()), float(pix.height())))
    return True


def _skin_svg_renderer(name: str, *, skin: str = 'christmas') -> QSvgRenderer | None:
    from .theme import skin_icon_path, theme_name

    path = skin_icon_path(name, mode=theme_name(), skin=skin, fallback=False)
    if path is None:
        return None
    renderer = _cached_svg_renderer(str(path))
    return renderer if renderer.isValid() else None


def _paint_ribbon_bow(painter: QPainter, cx: float, cy: float, color: QColor, size: float = 12.0) -> None:
    """Paint a crisp, legible two-loop ribbon bow with tails at the trailing end of a festive bar."""
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setRenderHint(QPainter.SmoothPixmapTransform, True)

    half = size * 0.5
    if _render_skin_svg_cached(painter, 'bow', QRectF(cx - half, cy - half, size, size)):
        painter.restore()
        return

    from .theme import theme_name

    dark = theme_name() == 'dark'
    outline = _theme_color('paper' if dark else 'ink')
    accent_ink = _theme_color('accentInk')
    half = size * 0.5
    loop_w = half * 0.96
    loop_h = half * 0.68

    # Swallowtail ribbon tails hanging slightly below the knot
    painter.setPen(QPen(outline, max(0.85, size * 0.08), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    painter.setBrush(color)
    for sign in (-1.0, 1.0):
        tail = QPolygonF([
            QPointF(cx, cy + half * 0.08),
            QPointF(cx + sign * loop_w * 0.72, cy + half * 0.96),
            QPointF(cx + sign * loop_w * 0.34, cy + half * 0.84),
            QPointF(cx + sign * loop_w * 0.16, cy + half * 1.02),
        ])
        painter.drawPolygon(tail)

    # Plump double ribbon loops with crisp outline
    for sign in (-1.0, 1.0):
        loop = QPainterPath()
        loop.moveTo(cx, cy)
        loop.cubicTo(
            cx + sign * loop_w * 0.34, cy - loop_h * 1.18,
            cx + sign * loop_w * 1.14, cy - loop_h * 0.72,
            cx + sign * loop_w, cy,
        )
        loop.cubicTo(
            cx + sign * loop_w * 1.12, cy + loop_h * 0.74,
            cx + sign * loop_w * 0.34, cy + loop_h * 0.92,
            cx, cy,
        )
        painter.drawPath(loop)

    # Tiny highlight creases inside loops
    painter.setPen(QPen(_with_alpha(accent_ink, 170), max(0.75, size * 0.065), Qt.SolidLine, Qt.RoundCap))
    painter.drawLine(QPointF(cx - loop_w * 0.58, cy - loop_h * 0.12), QPointF(cx - loop_w * 0.25, cy + loop_h * 0.05))
    painter.drawLine(QPointF(cx + loop_w * 0.58, cy - loop_h * 0.12), QPointF(cx + loop_w * 0.25, cy + loop_h * 0.05))

    # Crisp knot at center
    knot_r = max(1.6, size * 0.14)
    painter.setPen(QPen(outline, max(0.8, size * 0.075), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    painter.setBrush(color)
    painter.drawRoundedRect(QRectF(cx - knot_r, cy - knot_r, knot_r * 2.0, knot_r * 2.0), 1.0, 1.0)
    painter.restore()


def _paint_primary_ribbon_fold(painter: QPainter, r: QRectF, btn: QAbstractButton | None = None) -> None:
    """Paint a crisp miniature tilted Santa hat in the top-left inside corner of primary buttons."""
    if r.width() < 34.0 or r.height() < 18.0:
        return
    from .theme import theme_name

    dark = theme_name() == 'dark'
    candle = _theme_color('candle')
    accent = _theme_color('accent')
    accent_line = _theme_color('accentLine')
    accent_ink = _theme_color('accentInk')
    accent_hover = _theme_color('accentHover')
    paper = _theme_color('paper')
    ink = _theme_color('ink')

    # Keep the hat cleanly tucked in the top-left corner so it never covers button text.
    hat_sz = min(18.0, max(13.5, r.height() * 0.48))
    if btn is not None and isValid(btn):
        label_text = btn.text().strip()
        if label_text:
            text_w = QFontMetricsF(btn.font()).horizontalAdvance(label_text)
            if not btn.icon().isNull():
                text_w += float(btn.iconSize().width()) + 4.0
            left_gutter = max(0.0, (r.width() - text_w) * 0.5)
            # Visible hat fills ~77% of its SVG box (with ~22% top padding); stay clear of glyphs.
            max_clear = max(13.0, left_gutter + 2.5)
            hat_sz = min(hat_sz, max_clear)

    x0 = r.left() + 1.0
    y0 = r.top() - min(1.8, hat_sz * 0.11)
    hat_rect = QRectF(x0, y0, hat_sz, hat_sz)
    sparkle_tone = candle if dark else _mix_color(candle, accent_ink, 0.58)

    painter.save()
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setRenderHint(QPainter.SmoothPixmapTransform, True)

    # Subtle contrast halo behind the miniature hat so it pops cleanly against the crimson button fill.
    cushion_col = _with_alpha(paper if dark else accent_hover, 145 if dark else 155)
    cushion = QRadialGradient(hat_rect.center() + QPointF(0.4, 0.8), hat_sz * 0.56)
    cushion.setColorAt(0.0, cushion_col)
    cushion.setColorAt(0.7, _with_alpha(cushion_col, int(cushion_col.alpha() * 0.45)))
    cushion.setColorAt(1.0, _with_alpha(cushion_col, 0))
    painter.setPen(Qt.NoPen)
    painter.setBrush(cushion)
    painter.drawEllipse(hat_rect.center() + QPointF(0.4, 0.8), hat_sz * 0.56, hat_sz * 0.48)

    # Render crisp tilted Santa hat from skin SVG (or palette-token fallback).
    painter.save()
    painter.translate(hat_rect.center())
    painter.rotate(-16.0)
    local = QRectF(-hat_sz * 0.5, -hat_sz * 0.5, hat_sz, hat_sz)
    if not _render_skin_svg_cached(painter, 'santa-hat', local):
        sx = hat_sz / 24.0
        outline = accent_line if dark else ink
        fur = accent_ink if dark else paper
        brim_stroke = paper if dark else ink

        def pt(x: float, y: float) -> QPointF:
            return QPointF(-hat_sz * 0.5 + x * sx, -hat_sz * 0.5 + y * sx)

        cone = QPainterPath()
        cone.moveTo(pt(4.6, 15.4))
        cone.cubicTo(pt(5.4, 9.6), pt(8.8, 5.2), pt(13.0, 5.4))
        cone.cubicTo(pt(16.0, 5.5), pt(18.2, 7.8), pt(19.4, 11.4))
        cone.lineTo(pt(16.3, 12.4))
        cone.cubicTo(pt(15.5, 10.5), pt(14.3, 9.7), pt(13.1, 10.1))
        cone.cubicTo(pt(14.7, 11.8), pt(15.8, 13.6), pt(16.2, 15.4))
        cone.closeSubpath()
        painter.setBrush(accent)
        painter.setPen(QPen(outline, max(0.9, 1.4 * sx), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.drawPath(cone)
        painter.setBrush(fur)
        painter.setPen(QPen(brim_stroke, max(0.8, 1.2 * sx), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.drawEllipse(pt(19.3, 13.2), 2.5 * sx, 2.5 * sx)
        painter.drawRoundedRect(QRectF(pt(3.2, 15.0), pt(17.4, 19.4)), 2.2 * sx, 2.2 * sx)
    painter.restore()

    # Tiny candle-gold sparkle dot near the pom-pom tip.
    sp_x = min(r.right() - 3.0, hat_rect.right() - 0.5)
    sp_y = max(r.top() + 3.0, hat_rect.top() + hat_sz * 0.30)
    painter.setPen(QPen(_with_alpha(sparkle_tone, 210), 0.9, Qt.SolidLine, Qt.RoundCap))
    painter.drawLine(QPointF(sp_x - 2.0, sp_y), QPointF(sp_x + 2.0, sp_y))
    painter.drawLine(QPointF(sp_x, sp_y - 2.0), QPointF(sp_x, sp_y + 2.0))
    painter.setPen(Qt.NoPen)
    painter.setBrush(_with_alpha(accent_ink, 230))
    painter.drawEllipse(QPointF(sp_x, sp_y), 0.9, 0.9)
    painter.restore()


def _button_is_dark_filled(btn: QAbstractButton) -> bool:
    role = str(btn.property('role') or '')
    if role == 'primary':
        return True
    if btn.isCheckable() and btn.isChecked() and role in ('toggle', 'pill', 'mode', 'segment'):
        return True
    pal_l = btn.palette().color(QPalette.Button).lightness()
    ink_l = _theme_color('ink').lightness()
    paper_l = _theme_color('paper').lightness()
    # Dark button in light mode or bright button in dark mode
    return abs(pal_l - ink_l) < abs(pal_l - paper_l) and abs(ink_l - paper_l) > 60


def _stop_existing_fade(widget: QWidget) -> None:
    anim = getattr(widget, '_motion_fade_anim', None)
    if anim is not None and isValid(anim):
        anim.stop()
    widget._motion_fade_anim = None


def fade_in(widget: QWidget | None, duration: int = 180) -> QPropertyAnimation | None:
    """Fade widget cleanly to full opacity and strip the temporary effect afterward."""
    if widget is None or not isValid(widget):
        return None
    gen = getattr(widget, '_motion_fade_gen', 0) + 1
    widget._motion_fade_gen = gen
    _stop_existing_fade(widget)

    if _REDUCED_MOTION or duration <= 0:
        if widget.graphicsEffect() is not None:
            widget.setGraphicsEffect(None)
        return None

    effect = QGraphicsOpacityEffect(widget)
    effect.setOpacity(0.0)
    widget.setGraphicsEffect(effect)

    anim = QPropertyAnimation(effect, b'opacity', widget)
    anim.setDuration(max(50, int(duration)))
    anim.setStartValue(0.0)
    anim.setEndValue(1.0)
    anim.setEasingCurve(EMPHASIZED_DECELERATE)

    def _finish() -> None:
        if not isValid(widget):
            return
        if getattr(widget, '_motion_fade_gen', 0) != gen:
            return
        if isValid(effect) and widget.graphicsEffect() is effect:
            widget.setGraphicsEffect(None)
        widget._motion_fade_anim = None

    anim.finished.connect(_finish)
    widget._motion_fade_anim = anim
    anim.start(QAbstractAnimation.DeleteWhenStopped)
    return anim


def fade_out(
    widget: QWidget | None,
    duration: int = 130,
    *,
    hide_on_finish: bool = True,
    on_finished=None,
) -> QPropertyAnimation | None:
    """Fade a widget out smoothly without blocking subsequent immediate shows."""
    if widget is None or not isValid(widget):
        return None
    gen = getattr(widget, '_motion_fade_gen', 0) + 1
    widget._motion_fade_gen = gen
    _stop_existing_fade(widget)

    if _REDUCED_MOTION or duration <= 0 or not widget.isVisible():
        if widget.graphicsEffect() is not None:
            widget.setGraphicsEffect(None)
        if hide_on_finish:
            widget.hide()
        if callable(on_finished):
            on_finished()
        return None

    effect = QGraphicsOpacityEffect(widget)
    effect.setOpacity(1.0)
    widget.setGraphicsEffect(effect)

    anim = QPropertyAnimation(effect, b'opacity', widget)
    anim.setDuration(max(50, int(duration)))
    anim.setStartValue(1.0)
    anim.setEndValue(0.0)
    anim.setEasingCurve(STANDARD)

    def _finish() -> None:
        if not isValid(widget):
            return
        if getattr(widget, '_motion_fade_gen', 0) != gen:
            return
        if isValid(effect) and widget.graphicsEffect() is effect:
            widget.setGraphicsEffect(None)
        if hide_on_finish:
            widget.hide()
        widget._motion_fade_anim = None
        if callable(on_finished):
            on_finished()

    anim.finished.connect(_finish)
    widget._motion_fade_anim = anim
    anim.start(QAbstractAnimation.DeleteWhenStopped)
    return anim


class _CandlePulseOverlay(QWidget):
    """Mouse-transparent candle-gold dot accent drawn over active status dots in Christmas skin."""

    def __init__(self, target: QWidget) -> None:
        self._target = target
        super().__init__(target)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setFocusPolicy(Qt.NoFocus)
        self.setGeometry(target.rect())
        self.show()

    def paintEvent(self, event) -> None:
        if not _is_christmas() or not isValid(self._target):
            return
        r = QRectF(self.rect())
        if r.width() <= 1.0 or r.height() <= 1.0:
            return
        candle = _theme_color('candle')
        highlight = _theme_color('accentInk')
        cx, cy = r.center().x(), r.center().y()
        rad = min(r.width(), r.height()) * 0.5
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setPen(Qt.NoPen)
        grad = QRadialGradient(QPointF(cx - rad * 0.2, cy - rad * 0.2), max(1.0, rad))
        grad.setColorAt(0.0, _mix_color(candle, highlight, 0.45))
        grad.setColorAt(0.65, candle)
        grad.setColorAt(1.0, _with_alpha(candle, 235))
        p.setBrush(grad)
        p.drawEllipse(QPointF(cx, cy), rad, rad)
        p.end()


def _sync_active_pulses() -> None:
    alive: list[weakref] = []
    for ref in _ACTIVE_PULSE_WIDGETS:
        widget = ref()
        if widget is None or not isValid(widget):
            continue
        if not getattr(widget, '_motion_pulse_active', False):
            continue
        alive.append(ref)
        duration = int(getattr(widget, '_motion_pulse_duration', 1200))
        set_pulse(widget, True, duration=duration)
    _ACTIVE_PULSE_WIDGETS[:] = alive


def set_pulse(widget: QWidget | None, active: bool, duration: int = 1200) -> None:
    """Gentle breathing pulse on a small indicator widget (candle gold in Christmas skin)."""
    if widget is None or not isValid(widget):
        return
    existing = getattr(widget, '_motion_pulse_anim', None)
    if existing is not None and isValid(existing):
        existing.stop()
    widget._motion_pulse_anim = None
    widget._motion_pulse_active = bool(active)
    widget._motion_pulse_duration = max(400, int(duration))

    candle_ov = getattr(widget, '_motion_candle_overlay', None)
    if not active:
        if candle_ov is not None and isValid(candle_ov):
            candle_ov.hide()
            candle_ov.deleteLater()
        widget._motion_candle_overlay = None
        if widget.graphicsEffect() is not None:
            widget.setGraphicsEffect(None)
        return

    if not any(ref() is widget for ref in _ACTIVE_PULSE_WIDGETS):
        _ACTIVE_PULSE_WIDGETS.append(weakref(widget))

    if _is_christmas():
        if candle_ov is None or not isValid(candle_ov):
            candle_ov = _CandlePulseOverlay(widget)
            widget._motion_candle_overlay = candle_ov
        else:
            candle_ov.setGeometry(widget.rect())
            candle_ov.show()
            candle_ov.update()
    elif candle_ov is not None and isValid(candle_ov):
        candle_ov.hide()
        candle_ov.deleteLater()
        widget._motion_candle_overlay = None

    if _REDUCED_MOTION or _MOTION_FROZEN:
        if widget.graphicsEffect() is not None:
            widget.setGraphicsEffect(None)
        return

    effect = QGraphicsOpacityEffect(widget)
    effect.setOpacity(1.0)
    widget.setGraphicsEffect(effect)

    anim = QPropertyAnimation(effect, b'opacity', widget)
    anim.setDuration(max(400, int(duration)))
    anim.setStartValue(1.0)
    anim.setKeyValueAt(0.5, 0.42)
    anim.setEndValue(1.0)
    anim.setEasingCurve(STANDARD)
    anim.setLoopCount(-1)
    widget._motion_pulse_anim = anim
    anim.start(QAbstractAnimation.DeleteWhenStopped)


# ---------------------------------------------------------------------------
# 1. Button Hover State Layer + Ink-Wash Radial Ripple
# ---------------------------------------------------------------------------

class _RippleOverlay(QWidget):
    """Translucent 60fps monochrome hover veil & cursor-centered ink ripple."""

    _MAX_RIPPLES = 4
    _EXPAND_MS = 280.0
    _FADE_MS = 240.0

    def __init__(self, target: QAbstractButton) -> None:
        # Qt may dispatch paint while the native widget is being constructed.
        # Establish the idle paint state before any QWidget calls can re-enter us.
        self._target = target
        self._hover_alpha = 0.0
        self._hover_target = 0.0
        self._last_ms = 0.0
        self._ripples: list[dict] = []

        super().__init__(target)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setFocusPolicy(Qt.NoFocus)
        self.setGeometry(target.rect())

        self._clock = QElapsedTimer()
        self._clock.start()

        # Deliver frames to the widget itself, including inside modal dialogs.
        self._timer = QBasicTimer()
        self.show()

    def set_hovered(self, hovered: bool) -> None:
        if _REDUCED_MOTION:
            self._hover_target = 1.0 if hovered else 0.0
            self._hover_alpha = self._hover_target
            self.update()
            return
        self._hover_target = 1.0 if hovered else 0.0
        self._ensure_running()

    def trigger_ripple(self, pos: QPointF) -> None:
        if _REDUCED_MOTION or not isValid(self._target):
            return
        w = max(1, self._target.width())
        h = max(1, self._target.height())
        max_r = max(
            math.hypot(pos.x(), pos.y()),
            math.hypot(w - pos.x(), pos.y()),
            math.hypot(pos.x(), h - pos.y()),
            math.hypot(w - pos.x(), h - pos.y()),
        )
        now = float(self._clock.elapsed())
        self._ripples.append(
            {
                'pos': QPointF(pos),
                'max_r': max_r * 1.08,
                'start_ms': now,
                'release_ms': None,
            }
        )
        if len(self._ripples) > self._MAX_RIPPLES:
            self._ripples = self._ripples[-self._MAX_RIPPLES :]
        self._ensure_running()

    def release_ripples(self) -> None:
        if not self._ripples:
            return
        now = float(self._clock.elapsed())
        for rp in self._ripples:
            if rp['release_ms'] is None:
                rp['release_ms'] = now
        self._ensure_running()

    def _ensure_running(self) -> None:
        self._last_ms = float(self._clock.elapsed())
        if not self._timer.isActive():
            self._timer.start(16, Qt.PreciseTimer, self)

    def hideEvent(self, event) -> None:
        timer = getattr(self, '_timer', None)
        if timer is not None:
            timer.stop()
            self._ripples.clear()
            self._hover_alpha = self._hover_target = 0.0
        super().hideEvent(event)

    def timerEvent(self, event) -> None:
        timer = getattr(self, '_timer', None)
        if timer is None or event.timerId() != timer.timerId():
            super().timerEvent(event)
            return
        if not isValid(self._target):
            self._timer.stop()
            return
        now = float(self._clock.elapsed())
        dt = max(1.0, min(48.0, now - self._last_ms))
        self._last_ms = now

        # Hover spring settle (~110ms)
        if abs(self._hover_alpha - self._hover_target) > 0.005:
            rate = 1.0 - math.exp(-dt / 42.0)
            self._hover_alpha += (self._hover_target - self._hover_alpha) * rate
        else:
            self._hover_alpha = self._hover_target

        alive: list[dict] = []
        for rp in self._ripples:
            age = now - rp['start_ms']
            rel = rp['release_ms']
            if rel is not None and (now - rel) >= self._FADE_MS and age >= self._EXPAND_MS * 0.65:
                continue
            if age > 2400.0:
                continue
            alive.append(rp)
        self._ripples = alive

        if not self._ripples and abs(self._hover_alpha - self._hover_target) <= 0.005:
            self._timer.stop()
        self.update()

    def _shows_ribbon_fold(self) -> bool:
        if not isValid(self._target) or not _decor_allowed(self._target):
            return False
        return str(self._target.property('role') or '') == 'primary' and self._target.isEnabled()

    def paintEvent(self, event) -> None:
        # Qt can request paint before the Python animation state is available.
        if getattr(self, '_timer', None) is None:
            return
        if not isValid(self._target):
            return
        show_fold = self._shows_ribbon_fold()
        if not show_fold and self._hover_alpha <= 0.004 and not self._ripples:
            return
        r = QRectF(self.rect())
        if r.width() <= 2 or r.height() <= 2:
            return

        dark_fill = _button_is_dark_filled(self._target)
        base = _theme_color('paper' if dark_fill else 'ink')
        role = str(self._target.property('role') or '')

        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)

        radius = 8.0
        if role == 'primary':
            radius = min(r.height() * 0.45, 14.0)
        elif role in ('pill', 'toggle'):
            radius = min(r.height() / 2.0, 14.0)
        elif role == 'nav':
            radius = 4.0

        clip = QPainterPath()
        clip.addRoundedRect(r, radius, radius)
        p.setClipPath(clip)

        if show_fold:
            _paint_primary_ribbon_fold(p, r, self._target)

        # Hover state veil (Material 3 surface tint, strictly monochrome)
        if self._hover_alpha > 0.004:
            max_veil = 24 if dark_fill else (10 if role == 'nav' else 14)
            p.fillRect(r, _with_alpha(base, int(round(max_veil * self._hover_alpha))))

        # Ink-wash ripples
        now = float(self._clock.elapsed())
        for rp in self._ripples:
            age = max(0.0, now - rp['start_ms'])
            t = min(1.0, age / self._EXPAND_MS)
            eased_r = 1.0 - (1.0 - t) ** 3
            rad = max(2.0, rp['max_r'] * eased_r)

            fade = 1.0
            if rp['release_ms'] is not None:
                fade_t = min(1.0, max(0.0, (now - rp['release_ms']) / self._FADE_MS))
                fade = 1.0 - fade_t * fade_t
            peak_alpha = 46 if dark_fill else 28
            alpha = int(round(peak_alpha * fade * (0.65 + 0.35 * (1.0 - t))))
            if alpha <= 0:
                continue

            pt = rp['pos']
            grad = QRadialGradient(pt, rad)
            grad.setColorAt(0.0, _with_alpha(base, alpha))
            grad.setColorAt(0.72, _with_alpha(base, int(alpha * 0.55)))
            grad.setColorAt(1.0, _with_alpha(base, 0))
            p.setPen(Qt.NoPen)
            p.setBrush(grad)
            p.drawEllipse(pt, rad, rad)
        p.end()


# ---------------------------------------------------------------------------
# 2. Text / Combo / Spin Center-Out Focus Underline
# ---------------------------------------------------------------------------

class _FocusLineOverlay(QWidget):
    """Draws Google AI Studio center-out expanding monochrome focus underline."""

    def __init__(self, target: QWidget) -> None:
        # Keep early native paint callbacks safe, as with the ripple overlay.
        self._target = target
        self._progress = 0.0
        self._target_progress = 0.0
        self._last_ms = 0.0

        super().__init__(target)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setFocusPolicy(Qt.NoFocus)
        self.setGeometry(target.rect())

        self._clock = QElapsedTimer()
        self._clock.start()
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._step)
        self.show()

    def set_focused(self, focused: bool) -> None:
        self._target_progress = 1.0 if focused else 0.0
        if _REDUCED_MOTION:
            self._progress = self._target_progress
            self._timer.stop()
            self.update()
            return
        self._last_ms = float(self._clock.elapsed())
        if not self._timer.isActive():
            self._timer.start()

    def _step(self) -> None:
        if not isValid(self) or not isValid(self._target):
            self._timer.stop()
            return
        now = float(self._clock.elapsed())
        dt = max(1.0, min(48.0, now - self._last_ms))
        self._last_ms = now

        duration = 175.0 if self._target_progress > self._progress else 130.0
        step = dt / duration
        if self._target_progress > self._progress:
            self._progress = min(1.0, self._progress + step)
        else:
            self._progress = max(0.0, self._progress - step)

        if abs(self._progress - self._target_progress) <= 0.004:
            self._progress = self._target_progress
            self._timer.stop()
        self.update()

    def paintEvent(self, event) -> None:
        if getattr(self, '_timer', None) is None:
            return
        if self._progress <= 0.004 or not isValid(self._target):
            return
        r = QRectF(self.rect())
        if r.width() <= 6 or r.height() <= 6:
            return
        # OutCubic curve for snappy AI Studio expand
        t = self._progress
        eased = 1.0 - (1.0 - t) ** 3

        usable_w = max(0.0, r.width() - 6.0)
        span = usable_w * eased
        if span <= 1.0:
            return
        cx = r.center().x()
        x0 = cx - span * 0.5
        y = r.bottom() - 2.0

        ink = _theme_color('ink')
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setPen(Qt.NoPen)
        p.setBrush(_with_alpha(ink, int(round(235 * min(1.0, eased * 1.15)))))
        p.drawRoundedRect(QRectF(x0, y, span, 2.0), 1.0, 1.0)
        p.end()


# ---------------------------------------------------------------------------
# 3. Application-Wide Material Motion Event Filter
# ---------------------------------------------------------------------------

class _MangaComboItemDelegate(QStyledItemDelegate):
    """Monochrome Paper White / Night Ink pill item renderer for combo popups."""

    def sizeHint(self, option, index) -> QSize:
        base = super().sizeHint(option, index)
        return QSize(max(base.width() + 24, 72), max(30, base.height() + 10))

    def paint(self, painter: QPainter, option, index) -> None:
        rect = QRectF(option.rect)
        if rect.width() <= 4 or rect.height() <= 4:
            return
        pill = rect.adjusted(2.0, 1.0, -2.0, -1.0)
        selected = bool(option.state & QStyle.State_Selected)
        hovered = bool(option.state & QStyle.State_MouseOver)
        enabled = bool(option.state & QStyle.State_Enabled)

        ink = _theme_color('ink')
        paper = _theme_color('paper')
        muted = _theme_color('muted')
        disabled = _theme_color('disabled')

        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        if selected:
            painter.setPen(Qt.NoPen)
            painter.setBrush(ink)
            painter.drawRoundedRect(pill, 6.0, 6.0)
            bar_h = min(12.0, max(6.0, pill.height() * 0.44))
            painter.setBrush(paper)
            painter.drawRoundedRect(
                QRectF(pill.left() + 5.0, pill.center().y() - bar_h * 0.5, 2.5, bar_h),
                1.25,
                1.25,
            )
            fg = paper
        elif hovered and enabled:
            painter.setPen(Qt.NoPen)
            painter.setBrush(muted)
            painter.drawRoundedRect(pill, 6.0, 6.0)
            fg = ink
        else:
            fg = ink if enabled else disabled

        text = str(index.data(Qt.DisplayRole) or '')
        font = QFont(option.font)
        if selected:
            font.setWeight(QFont.DemiBold)
        painter.setFont(font)
        painter.setPen(fg)
        text_rect = pill.adjusted(12.0, 0.0, -10.0, 0.0)
        view = getattr(option, 'widget', None)
        wrap = bool(hasattr(view, 'wordWrap') and view.wordWrap())
        if wrap:
            painter.drawText(text_rect, Qt.AlignVCenter | Qt.AlignLeft | Qt.TextWordWrap, text)
        else:
            elided = QFontMetrics(font).elidedText(text, Qt.ElideRight, int(max(12.0, text_rect.width())))
            painter.drawText(text_rect, Qt.AlignVCenter | Qt.AlignLeft | Qt.TextSingleLine, elided)
        painter.restore()


class _MaterialMotionController(QObject):
    """Hooks buttons, inputs & combo popups lazily with zero form boilerplate."""

    _INPUT_TYPES = (QLineEdit, QSpinBox, QDoubleSpinBox, QPlainTextEdit, QTextEdit)
    _HANDLED_EVENTS = frozenset((
        QEvent.Show,
        QEvent.Hide,
        QEvent.Enter,
        QEvent.Leave,
        QEvent.MouseButtonPress,
        QEvent.MouseButtonRelease,
        QEvent.Resize,
        QEvent.FocusIn,
        QEvent.FocusOut,
        QEvent.EnabledChange,
    ))

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        from .theme import theme_changed

        theme_changed.changed.connect(self._on_theme_changed)

    def _on_theme_changed(self, _mode: str) -> None:
        _sync_active_pulses()
        if not _is_christmas():
            return
        app = QApplication.instance()
        if app is None:
            return
        for widget in app.allWidgets():
            if (
                isinstance(widget, QAbstractButton)
                and isValid(widget)
                and widget.isVisible()
                and widget.isEnabled()
                and str(widget.property('role') or '') == 'primary'
                and _decor_allowed(widget)
            ):
                ov = self._overlay_for_button(widget, create=True)
                if ov is not None:
                    ov.update()

    def _polish_combo(self, combo: QComboBox) -> None:
        if not isValid(combo) or getattr(combo, '_motion_combo_polished', False):
            return
        combo._motion_combo_polished = True
        views: list[QAbstractItemView] = []
        view = combo.view()
        if view is not None and isValid(view):
            views.append(view)
        if combo.isEditable() and combo.completer() is not None:
            comp_popup = combo.completer().popup()
            if isinstance(comp_popup, QAbstractItemView) and isValid(comp_popup) and comp_popup not in views:
                views.append(comp_popup)

        for v in views:
            if not isinstance(v.itemDelegate(), _MangaComboItemDelegate):
                v.setItemDelegate(_MangaComboItemDelegate(v))
            v.setMouseTracking(True)
            popup = v.window()
            if popup is not None and isValid(popup) and popup is not combo.window():
                if not popup.isVisible():
                    popup.setWindowFlags(popup.windowFlags() | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
                    popup.setAttribute(Qt.WA_TranslucentBackground, True)
                    if isinstance(popup, QFrame):
                        popup.setFrameShape(QFrame.NoFrame)
                    popup.setStyleSheet('QComboBoxPrivateContainer { background: transparent; border: none; }')
                popup._motion_combo_popup = True
                popup._motion_combo_owner = combo

    def _stop_popup_anims(self, popup: QWidget) -> None:
        for attr in ('_motion_popup_op_anim', '_motion_popup_pos_anim'):
            anim = getattr(popup, attr, None)
            if anim is not None and isValid(anim):
                anim.stop()
            setattr(popup, attr, None)

    def _animate_combo_popup(self, popup: QWidget) -> None:
        if not isValid(popup):
            return
        self._stop_popup_anims(popup)
        target_pos = popup.pos()
        owner = getattr(popup, '_motion_combo_owner', None)
        opening_above = bool(
            owner is not None and isValid(owner) and target_pos.y() < owner.mapToGlobal(QPoint(0, 0)).y()
        )
        gap = -4 if opening_above else 4
        final_pos = QPoint(target_pos.x(), max(0, target_pos.y() + gap))
        if _REDUCED_MOTION:
            popup.move(final_pos)
            popup.setWindowOpacity(1.0)
            return
        dy = 6 if opening_above else -6
        start_pos = QPoint(final_pos.x(), max(0, final_pos.y() + dy))
        popup.move(start_pos)
        popup.setWindowOpacity(0.0)

        op_anim = QPropertyAnimation(popup, b'windowOpacity', popup)
        op_anim.setDuration(130)
        op_anim.setStartValue(0.0)
        op_anim.setEndValue(1.0)
        op_anim.setEasingCurve(QEasingCurve.OutCubic)

        pos_anim = QPropertyAnimation(popup, b'pos', popup)
        pos_anim.setDuration(145)
        pos_anim.setStartValue(start_pos)
        pos_anim.setEndValue(final_pos)
        pos_anim.setEasingCurve(EMPHASIZED_DECELERATE)

        popup._motion_popup_op_anim = op_anim
        popup._motion_popup_pos_anim = pos_anim
        op_anim.start(QAbstractAnimation.DeleteWhenStopped)
        pos_anim.start(QAbstractAnimation.DeleteWhenStopped)

    def _overlay_for_button(self, btn: QAbstractButton, create: bool = True) -> _RippleOverlay | None:
        if not isValid(btn) or btn.property('noRipple') is True:
            return None
        # Skip internal QScrollBar/QTabBar tiny sub-buttons
        if btn.objectName().startswith('qt_') or btn.width() < 12 or btn.height() < 12:
            return None
        ov = getattr(btn, '_motion_ripple_overlay', None)
        if ov is not None and isValid(ov):
            if ov.geometry() != btn.rect():
                ov.setGeometry(btn.rect())
            return ov
        if not create:
            return None
        ov = _RippleOverlay(btn)
        btn._motion_ripple_overlay = ov
        return ov

    def _overlay_for_input(self, inp: QWidget, create: bool = True) -> _FocusLineOverlay | None:
        if not isValid(inp) or inp.property('noFocusLine') is True:
            return None
        if isinstance(inp, (QPlainTextEdit, QTextEdit)) and inp.isReadOnly():
            return None
        # Avoid duplicate underline on embedded QComboBox/SpinBox inner QLineEdit
        if isinstance(inp, QLineEdit) and isinstance(inp.parentWidget(), (QComboBox, QSpinBox, QDoubleSpinBox)):
            return None
        ov = getattr(inp, '_motion_focus_overlay', None)
        if ov is not None and isValid(ov):
            if ov.geometry() != inp.rect():
                ov.setGeometry(inp.rect())
            return ov
        if not create:
            return None
        ov = _FocusLineOverlay(inp)
        inp._motion_focus_overlay = ov
        return ov

    def eventFilter(self, watched: QObject | None, event: QEvent) -> bool:
        etype = event.type()
        if etype not in self._HANDLED_EVENTS:
            return False
        if watched is None or not isValid(watched):
            return False

        if isinstance(watched, QComboBox):
            if not getattr(watched, '_motion_combo_polished', False) and etype in (
                QEvent.Show,
                QEvent.Enter,
                QEvent.MouseButtonPress,
                QEvent.FocusIn,
            ):
                self._polish_combo(watched)
        elif etype in (QEvent.Show, QEvent.Hide) and isinstance(watched, QWidget) and (
            getattr(watched, '_motion_combo_popup', False)
            or watched.metaObject().className() == 'QComboBoxPrivateContainer'
        ):
            if etype == QEvent.Show:
                self._animate_combo_popup(watched)
            else:
                self._stop_popup_anims(watched)
                watched.setWindowOpacity(1.0)
        elif isinstance(watched, QAbstractButton):
            if etype == QEvent.Enter:
                if watched.isEnabled():
                    ov = self._overlay_for_button(watched, create=True)
                    if ov is not None:
                        ov.set_hovered(True)
            elif etype == QEvent.Leave:
                ov = self._overlay_for_button(watched, create=False)
                if ov is not None:
                    ov.set_hovered(False)
                    ov.release_ripples()
            elif etype == QEvent.MouseButtonPress:
                if watched.isEnabled():
                    ov = self._overlay_for_button(watched, create=True)
                    if ov is not None:
                        ov.trigger_ripple(QPointF(event.position()))
            elif etype == QEvent.MouseButtonRelease:
                ov = self._overlay_for_button(watched, create=False)
                if ov is not None:
                    ov.release_ripples()
            elif etype == QEvent.Resize:
                ov = self._overlay_for_button(watched, create=False)
                if ov is not None:
                    ov.setGeometry(watched.rect())
            elif etype in (QEvent.Show, QEvent.EnabledChange):
                if _decor_allowed(watched) and str(watched.property('role') or '') == 'primary' and watched.isEnabled():
                    ov = self._overlay_for_button(watched, create=True)
                    if ov is not None:
                        ov.update()
                else:
                    ov = self._overlay_for_button(watched, create=False)
                    if ov is not None:
                        ov.update()

        elif isinstance(watched, self._INPUT_TYPES):
            if etype == QEvent.FocusIn:
                if watched.isEnabled():
                    ov = self._overlay_for_input(watched, create=True)
                    if ov is not None:
                        ov.set_focused(True)
            elif etype == QEvent.FocusOut:
                ov = self._overlay_for_input(watched, create=False)
                if ov is not None:
                    ov.set_focused(False)
            elif etype == QEvent.Resize:
                ov = self._overlay_for_input(watched, create=False)
                if ov is not None:
                    ov.setGeometry(watched.rect())

        return False


def install_material_motion(app: QApplication | None) -> _MaterialMotionController | None:
    """Install application-wide monochrome ripple & focus-line controller once."""
    global _MOTION_CONTROLLER
    if app is None or not isValid(app):
        return None
    if _MOTION_CONTROLLER is not None and isValid(_MOTION_CONTROLLER) and _MOTION_CONTROLLER.parent() is app:
        return _MOTION_CONTROLLER
    _MOTION_CONTROLLER = _MaterialMotionController(app)
    app.installEventFilter(_MOTION_CONTROLLER)
    return _MOTION_CONTROLLER


# ---------------------------------------------------------------------------
# 4. Gliding Ink Underlines for Top Nav & Tab Bars
# ---------------------------------------------------------------------------

class SlidingNavUnderline(QWidget):
    """Gliding 2px monochrome ink underline beneath checkable navigation buttons."""

    def __init__(self, parent: QWidget, buttons: list[QAbstractButton]) -> None:
        super().__init__(parent)
        self._buttons = [b for b in buttons if b is not None]
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setFocusPolicy(Qt.NoFocus)
        self.setGeometry(parent.rect())

        self._cur_x = 0.0
        self._cur_w = 0.0
        self._start_x = 0.0
        self._start_w = 0.0
        self._target_x = 0.0
        self._target_w = 0.0
        self._t = 1.0
        self._initialized = False
        self._last_paint_rect: QRect | None = None
        self._active_btn: QAbstractButton | None = next((b for b in self._buttons if b.isChecked()), None)

        self._clock = QElapsedTimer()
        self._clock.start()
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._step)

        parent.installEventFilter(self)
        for btn in self._buttons:
            btn.setProperty('animatedIndicator', 'true')
            btn.style().unpolish(btn)
            btn.style().polish(btn)
            btn.toggled.connect(lambda checked, b=btn: self._on_button_toggled(b, checked))
            btn.installEventFilter(self)

        self.show()
        self.raise_()
        self.sync_immediately()

    def _active_rect(self) -> QRect | None:
        parent = self.parentWidget()
        if parent is None or not isValid(parent):
            return None
        btn = self._active_btn
        if btn is not None and isValid(btn) and btn.isChecked():
            tl = btn.mapTo(parent, btn.rect().topLeft())
            return QRect(tl, btn.size())
        for b in self._buttons:
            if isValid(b) and b.isChecked():
                self._active_btn = b
                tl = b.mapTo(parent, b.rect().topLeft())
                return QRect(tl, b.size())
        self._active_btn = None
        return None

    def sync_immediately(self) -> None:
        parent = self.parentWidget()
        if parent is not None and isValid(parent):
            self.setGeometry(parent.rect())
        r = self._active_rect()
        if r is None or r.width() <= 0:
            self.update()
            return
        self._cur_x = float(r.x())
        self._cur_w = float(r.width())
        self._start_x = self._cur_x
        self._start_w = self._cur_w
        self._target_x = self._cur_x
        self._target_w = self._cur_w
        self._t = 1.0
        self._initialized = True
        self._timer.stop()
        self.update()

    def _on_button_toggled(self, btn: QAbstractButton, checked: bool) -> None:
        if checked:
            self._active_btn = btn
            self._animate_to_active()
            return
        if self._active_btn is btn:
            self._active_btn = next((b for b in self._buttons if isValid(b) and b.isChecked()), None)
            if self._active_btn is None:
                self._timer.stop()
                self.update()
            else:
                self._animate_to_active()

    def _animate_to_active(self) -> None:
        r = self._active_rect()
        if r is None or r.width() <= 0:
            return
        if _REDUCED_MOTION or not self._initialized or not self.isVisible():
            self.sync_immediately()
            return
        self._start_x = self._cur_x
        self._start_w = self._cur_w
        self._target_x = float(r.x())
        self._target_w = float(r.width())
        if abs(self._target_x - self._cur_x) < 0.5 and abs(self._target_w - self._cur_w) < 0.5:
            return
        self._t = 0.0
        self._clock.restart()
        if not self._timer.isActive():
            self._timer.start()

    def eventFilter(self, watched: QObject | None, event: QEvent) -> bool:
        if watched is None or not isValid(watched):
            return False
        etype = event.type()
        if etype in (QEvent.Resize, QEvent.Move, QEvent.LayoutRequest):
            parent = self.parentWidget()
            if parent is not None and isValid(parent) and self.geometry() != parent.rect():
                self.setGeometry(parent.rect())
            if not self._timer.isActive():
                self.sync_immediately()
        elif etype == QEvent.Show and watched is self.parentWidget():
            self.sync_immediately()
        return False

    def _indicator_bounds(self) -> QRect:
        h = self.height()
        band_h = min(h, 24)
        top = max(0, h - band_h)
        return QRect(int(self._cur_x) - 6, top, int(self._cur_w) + 28, band_h).intersected(self.rect())

    def _step(self) -> None:
        if not isValid(self):
            self._timer.stop()
            return
        prev = self._last_paint_rect
        elapsed = float(self._clock.elapsed())
        raw = min(1.0, elapsed / 165.0)
        # Smooth cubic decelerate
        eased = 1.0 - (1.0 - raw) ** 3
        self._t = raw
        self._cur_x = self._start_x + (self._target_x - self._start_x) * eased
        self._cur_w = self._start_w + (self._target_w - self._start_w) * eased
        if raw >= 1.0:
            self._cur_x = self._target_x
            self._cur_w = self._target_w
            self._timer.stop()
        curr = self._indicator_bounds()
        self._last_paint_rect = curr
        dirty = curr.united(prev) if (prev is not None and not prev.isEmpty()) else curr
        if not dirty.isEmpty():
            self.update(dirty)
        else:
            self.update()

    def paintEvent(self, event) -> None:
        r = self._active_rect()
        if r is None or self._cur_w <= 1.0:
            return
        christmas = _is_christmas()
        accent_line = _theme_color('accentLine')
        thickness = 3.0 if christmas else 2.0
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setPen(Qt.NoPen)
        p.setBrush(accent_line)
        y = min(float(self.height()) - thickness, float(r.bottom()) - (thickness - 0.5))
        rx = self._cur_x + 2.0
        rw = max(4.0, self._cur_w - (15.0 if christmas else 4.0))
        p.drawRoundedRect(QRectF(rx, y, rw, thickness), thickness * 0.5, thickness * 0.5)
        if christmas:
            accent_ink = _theme_color('accentInk')
            p.setPen(QPen(_with_alpha(accent_ink, 72), 0.75, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(rx + 2.0, y + 0.6), QPointF(rx + rw - 2.0, y + 0.6))
            bow_size = 12.0
            bow_x = min(float(self.width()) - bow_size * 0.5 - 0.5, rx + rw + 4.5)
            bow_y = min(float(self.height()) - bow_size * 0.5 - 0.5, max(bow_size * 0.5, y + thickness * 0.5 - 1.0))
            _paint_ribbon_bow(p, bow_x, bow_y, accent_line, size=bow_size)
        p.end()


class _SlidingTabIndicator(QWidget):
    """Gliding 2px monochrome ink underline inside a QTabBar."""

    def __init__(self, tab_bar: QTabBar) -> None:
        super().__init__(tab_bar)
        self._bar = tab_bar
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setFocusPolicy(Qt.NoFocus)
        self.setGeometry(tab_bar.rect())

        self._cur_x = 0.0
        self._cur_w = 0.0
        self._start_x = 0.0
        self._start_w = 0.0
        self._target_x = 0.0
        self._target_w = 0.0
        self._initialized = False

        self._clock = QElapsedTimer()
        self._clock.start()
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._step)

        tab_bar.setProperty('animatedIndicator', 'true')
        tab_bar.style().unpolish(tab_bar)
        tab_bar.style().polish(tab_bar)
        tab_bar.currentChanged.connect(self._on_current_changed)
        tab_bar.tabMoved.connect(lambda *_: self.sync_immediately())
        tab_bar.installEventFilter(self)

        self.show()
        self.raise_()
        self.sync_immediately()

    def sync_immediately(self) -> None:
        if not isValid(self._bar):
            return
        self.setGeometry(self._bar.rect())
        idx = self._bar.currentIndex()
        if idx < 0:
            return
        rect = self._bar.tabRect(idx)
        if rect.width() <= 0:
            return
        self._cur_x = float(rect.x())
        self._cur_w = float(rect.width())
        self._start_x = self._cur_x
        self._start_w = self._cur_w
        self._target_x = self._cur_x
        self._target_w = self._cur_w
        self._initialized = True
        self._timer.stop()
        self.update()

    def _on_current_changed(self, idx: int) -> None:
        if not isValid(self._bar) or idx < 0:
            return
        rect = self._bar.tabRect(idx)
        if rect.width() <= 0:
            return
        if _REDUCED_MOTION or not self._initialized or not self._bar.isVisible():
            self.sync_immediately()
            return
        self._start_x = self._cur_x
        self._start_w = self._cur_w
        self._target_x = float(rect.x())
        self._target_w = float(rect.width())
        if abs(self._target_x - self._cur_x) < 0.5 and abs(self._target_w - self._cur_w) < 0.5:
            return
        self._clock.restart()
        if not self._timer.isActive():
            self._timer.start()

    def eventFilter(self, watched: QObject | None, event: QEvent) -> bool:
        if watched is None or not isValid(watched) or not isValid(self._bar):
            return False
        etype = event.type()
        if etype in (QEvent.Resize, QEvent.LayoutRequest, QEvent.Show):
            self.setGeometry(self._bar.rect())
            if not self._timer.isActive():
                self.sync_immediately()
        return False

    def _step(self) -> None:
        if not isValid(self) or not isValid(self._bar):
            self._timer.stop()
            return
        raw = min(1.0, float(self._clock.elapsed()) / 165.0)
        eased = 1.0 - (1.0 - raw) ** 3
        self._cur_x = self._start_x + (self._target_x - self._start_x) * eased
        self._cur_w = self._start_w + (self._target_w - self._start_w) * eased
        if raw >= 1.0:
            self._cur_x = self._target_x
            self._cur_w = self._target_w
            self._timer.stop()
        self.update()

    def paintEvent(self, event) -> None:
        if not isValid(self._bar) or self._bar.currentIndex() < 0 or self._cur_w <= 1.0:
            return
        rect = self._bar.tabRect(self._bar.currentIndex())
        christmas = _decor_allowed(self._bar)
        accent_line = _theme_color('accentLine')
        thickness = 3.0 if christmas else 2.0
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setPen(Qt.NoPen)
        p.setBrush(accent_line)
        y = min(float(self.height()) - thickness, float(rect.bottom()) - (thickness - 0.5))
        rx = self._cur_x + 2.0
        rw = max(4.0, self._cur_w - (14.0 if christmas else 4.0))
        p.drawRoundedRect(QRectF(rx, y, rw, thickness), thickness * 0.5, thickness * 0.5)
        if christmas:
            accent_ink = _theme_color('accentInk')
            p.setPen(QPen(_with_alpha(accent_ink, 72), 0.75, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(rx + 2.0, y + 0.6), QPointF(rx + rw - 2.0, y + 0.6))
            bow_size = 11.0
            bow_x = min(float(self.width()) - bow_size * 0.5 - 0.5, rx + rw + 4.0)
            bow_y = min(float(self.height()) - bow_size * 0.5 - 0.8, max(bow_size * 0.5, y + thickness * 0.5 - 2.0))
            _paint_ribbon_bow(p, bow_x, bow_y, accent_line, size=bow_size)
        p.end()


def install_tab_motion(
    tab_target: QTabWidget | QTabBar | None,
    *,
    animate_pages: bool = True,
) -> _SlidingTabIndicator | None:
    """Attach a smooth 60fps gliding ink indicator to a QTabWidget or QTabBar."""
    if tab_target is None or not isValid(tab_target):
        return None
    if animate_pages and isinstance(tab_target, QTabWidget):
        stack = tab_target.findChild(QStackedWidget)
        if stack is not None:
            install_stack_motion(stack)
    bar = tab_target.tabBar() if isinstance(tab_target, QTabWidget) else tab_target
    if bar is None or not isValid(bar):
        return None
    existing = getattr(bar, '_motion_tab_indicator', None)
    if existing is not None and isValid(existing):
        return existing
    indicator = _SlidingTabIndicator(bar)
    bar._motion_tab_indicator = indicator
    return indicator


# ---------------------------------------------------------------------------
# 5. Non-Blocking Drawer & Page Transition Overlays
# ---------------------------------------------------------------------------

def _cancel_widget_transition_overlay(widget: QWidget) -> None:
    ov = getattr(widget, '_motion_transition_overlay', None)
    if ov is not None and isValid(ov):
        timer = getattr(ov, '_timer', None)
        if timer is not None and isValid(timer):
            timer.stop()
        ov.hide()
        ov.deleteLater()
    widget._motion_transition_overlay = None


def _overlay_host(widget: QWidget) -> QWidget | None:
    """Return nearest ancestor that is safe to parent overlays onto (never QSplitter)."""
    host = widget.parentWidget()
    while host is not None and isValid(host) and isinstance(host, (QSplitter, QStackedWidget)):
        host = host.parentWidget()
    if host is None or not isValid(host):
        return None
    return host


def _sync_splitter_layout(widget: QWidget) -> None:
    """Force QSplitter/layout settlement so a newly-shown drawer has final size immediately."""
    parent = widget.parentWidget()
    if parent is not None and isValid(parent):
        QApplication.sendPostedEvents(parent, QEvent.LayoutRequest)
        if parent.layout() is not None:
            parent.layout().activate()
    if widget.layout() is not None:
        widget.layout().activate()


def _infer_edge(edge: str | None, dx: float, dy: float) -> str:
    if edge in ('left', 'right', 'top', 'bottom'):
        return edge
    if abs(dx) >= abs(dy):
        return 'right' if dx > 0 else 'left'
    return 'bottom' if dy > 0 else 'top'


class _DrawerSlideOverlay(QWidget):
    """Clipped physical edge-slide transition rendered safely above QSplitter/layouts."""

    def __init__(
        self,
        host: QWidget,
        rect: QRect,
        pixmap: QPixmap,
        *,
        edge: str,
        reveal: bool,
        duration: int,
        target_widget: QWidget | None = None,
    ) -> None:
        super().__init__(host)
        self._host = host
        self._widget = target_widget
        self._pixmap = pixmap
        self._edge = edge
        self._reveal = reveal
        self._duration = float(max(60, duration))
        self._progress = 0.0

        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setGeometry(rect)

        self._clock = QElapsedTimer()
        self._clock.start()
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._step)

        host.installEventFilter(self)
        if target_widget is not None and isValid(target_widget):
            target_widget.installEventFilter(self)

        self.show()
        self.raise_()
        self._timer.start()

    def _finish(self) -> None:
        self._timer.stop()
        if self._widget is not None and isValid(self._widget):
            if getattr(self._widget, '_motion_transition_overlay', None) is self:
                self._widget._motion_transition_overlay = None
        if isValid(self):
            self.hide()
            self.deleteLater()

    def eventFilter(self, watched: QObject | None, event: QEvent) -> bool:
        if watched is None or not isValid(watched) or not isValid(self):
            return False
        etype = event.type()
        if watched is self._host and etype in (QEvent.Resize, QEvent.Hide):
            self._finish()
        elif self._widget is not None and watched is self._widget:
            if etype in (QEvent.Hide, QEvent.Destroy):
                self._finish()
            elif etype in (QEvent.Resize, QEvent.Move) and isValid(self._host):
                self.setGeometry(QRect(self._widget.mapTo(self._host, QPoint(0, 0)), self._widget.size()))
        return False

    def _step(self) -> None:
        if not isValid(self) or not isValid(self._host) or not self._host.isVisible():
            self._finish()
            return
        if self._reveal and (self._widget is None or not isValid(self._widget) or not self._widget.isVisible()):
            self._finish()
            return
        raw = min(1.0, float(self._clock.elapsed()) / self._duration)
        self._progress = raw
        if raw >= 1.0:
            self._finish()
            return
        self.update()

    def paintEvent(self, event) -> None:
        if self._pixmap.isNull():
            return
        eased = 1.0 - (1.0 - self._progress) ** 3
        factor = (1.0 - eased) if self._reveal else eased
        w = float(self.width())
        h = float(self.height())
        if self._edge == 'left':
            ox, oy = -w * factor, 0.0
        elif self._edge == 'right':
            ox, oy = w * factor, 0.0
        elif self._edge == 'top':
            ox, oy = 0.0, -h * factor
        else:
            ox, oy = 0.0, h * factor

        p = QPainter(self)
        p.setClipRect(self.rect())
        if self._reveal:
            # Cover static widget beneath cleanly while sliding new panel into its clipped slot
            p.fillRect(self.rect(), _theme_color('paper'))
            p.setOpacity(1.0)
        else:
            alpha = 1.0 if eased <= 0.65 else max(0.0, (1.0 - eased) / 0.35)
            p.setOpacity(alpha)
        p.drawPixmap(QPointF(ox, oy), self._pixmap)
        p.end()


def play_slide_overlay(
    widget: QWidget | None,
    dx: float = 0.0,
    dy: float = 0.0,
    duration: int = 165,
    *,
    edge: str | None = None,
) -> None:
    """Capture widget BEFORE synchronously hiding it, then slide cleanly into its bezel."""
    if widget is None or not isValid(widget):
        return
    _cancel_widget_transition_overlay(widget)
    if _REDUCED_MOTION:
        return
    host = _overlay_host(widget)
    if host is None or not isValid(host) or not widget.isVisible():
        return
    if widget.width() <= 2 or widget.height() <= 2:
        return
    rect = QRect(widget.mapTo(host, QPoint(0, 0)), widget.size())
    pix = widget.grab()
    if pix.isNull():
        return
    ov = _DrawerSlideOverlay(
        host,
        rect,
        pix,
        edge=_infer_edge(edge, dx, dy),
        reveal=False,
        duration=duration,
        target_widget=None,
    )
    widget._motion_transition_overlay = ov


def play_reveal_overlay(
    widget: QWidget | None,
    dx: float = 0.0,
    dy: float = 0.0,
    duration: int = 190,
    *,
    edge: str | None = None,
) -> None:
    """Slide a newly-shown widget cleanly out from its clipped edge without delaying visibility."""
    if widget is None or not isValid(widget):
        return
    _cancel_widget_transition_overlay(widget)
    if _REDUCED_MOTION:
        return
    host = _overlay_host(widget)
    if host is None or not isValid(host) or not widget.isVisible():
        return
    _sync_splitter_layout(widget)
    if widget.width() <= 2 or widget.height() <= 2:
        return
    rect = QRect(widget.mapTo(host, QPoint(0, 0)), widget.size())
    pix = widget.grab()
    if pix.isNull():
        return
    ov = _DrawerSlideOverlay(
        host,
        rect,
        pix,
        edge=_infer_edge(edge, dx, dy),
        reveal=True,
        duration=duration,
        target_widget=widget,
    )
    widget._motion_transition_overlay = ov


class _StackSlideOverlay(QWidget):
    """Cross-slide transition overlay for QStackedWidget with opaque paper backing."""

    def __init__(self, stack: QStackedWidget) -> None:
        super().__init__(stack)
        self._stack = stack
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setGeometry(stack.rect())
        self._progress = 1.0
        self._direction = 1
        self._pixmap = QPixmap()

        self._clock = QElapsedTimer()
        self._clock.start()
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._step)
        stack.installEventFilter(self)
        self.hide()

    def trigger(self, direction: int, idx: int) -> None:
        if _REDUCED_MOTION or not isValid(self._stack) or not self._stack.isVisible():
            return
        if self._stack.width() <= 20 or self._stack.height() <= 20:
            return
        self._timer.stop()
        self.hide()
        new_widget = self._stack.widget(idx)
        if new_widget is None or not isValid(new_widget):
            return
        if new_widget.size() != self._stack.size():
            new_widget.resize(self._stack.size())
        if new_widget.layout() is not None:
            new_widget.layout().activate()
        self._pixmap = new_widget.grab()
        if self._pixmap.isNull():
            return
        self._direction = 1 if direction >= 0 else -1
        self._progress = 0.0
        self.setGeometry(self._stack.rect())
        self.show()
        self.raise_()
        self._clock.restart()
        self._timer.start()
        self.update()

    def eventFilter(self, watched: QObject | None, event: QEvent) -> bool:
        if watched is self._stack and isValid(self) and event.type() in (QEvent.Resize, QEvent.Hide):
            self._timer.stop()
            self._progress = 1.0
            self.hide()
        return False

    def _step(self) -> None:
        if not isValid(self) or not isValid(self._stack):
            self._timer.stop()
            return
        raw = min(1.0, float(self._clock.elapsed()) / 150.0)
        self._progress = raw
        if raw >= 1.0:
            self._timer.stop()
            self._pixmap = QPixmap()
            self.hide()
            return
        self.update()

    def paintEvent(self, event) -> None:
        if self._progress >= 1.0 or self._pixmap.isNull():
            return
        eased = 1.0 - (1.0 - self._progress) ** 3
        inv = 1.0 - eased
        p = QPainter(self)
        p.fillRect(self.rect(), _theme_color('paper'))
        p.setOpacity(0.35 + 0.65 * eased)
        p.drawPixmap(QPointF(float(self._direction) * 14.0 * inv, 0.0), self._pixmap)
        p.end()


def install_stack_motion(stack: QStackedWidget | None) -> None:
    """Attach a non-blocking fast page cross-slide transition to a QStackedWidget."""
    if stack is None or not isValid(stack):
        return
    if getattr(stack, '_motion_stack_installed', False):
        return
    stack._motion_stack_installed = True
    stack._motion_prev_index = stack.currentIndex()
    overlay = _StackSlideOverlay(stack)
    stack._motion_stack_overlay = overlay

    def _on_changed(idx: int) -> None:
        if not isValid(stack) or not isValid(overlay):
            return
        prev = getattr(stack, '_motion_prev_index', idx)
        stack._motion_prev_index = idx
        if idx != prev:
            overlay.trigger(1 if idx > prev else -1, idx)

    stack.currentChanged.connect(_on_changed)


# ---------------------------------------------------------------------------
# 6. List Gliding Selection Rail & Hover Wash
# ---------------------------------------------------------------------------

class _ListSelectionRail(QWidget):
    """Gliding 3px monochrome ink pill rail + hover wash on QListWidget viewport."""

    def __init__(self, lst: QListWidget) -> None:
        vp = lst.viewport()
        super().__init__(vp)
        self._list = lst
        self._vp = vp
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setFocusPolicy(Qt.NoFocus)
        self.setGeometry(vp.rect())

        self._cur_top = 0.0
        self._cur_h = 0.0
        self._start_top = 0.0
        self._start_h = 0.0
        self._target_top = 0.0
        self._target_h = 0.0
        self._has_rail = False

        self._hover_row = -1
        self._hover_alpha = 0.0
        self._last_paint_rect: QRect | None = None

        self._clock = QElapsedTimer()
        self._clock.start()
        self._last_ms = 0.0
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._step)

        lst.setMouseTracking(True)
        vp.setMouseTracking(True)
        vp.installEventFilter(self)
        lst.currentRowChanged.connect(self._on_row_changed)
        lst.itemSelectionChanged.connect(lambda: self._on_row_changed(lst.currentRow()))
        if lst.verticalScrollBar() is not None:
            lst.verticalScrollBar().valueChanged.connect(lambda *_: self._sync_instant())
        model = lst.model()
        if model is not None:
            model.modelReset.connect(self._sync_instant)
            model.rowsRemoved.connect(lambda *_: self._sync_instant())

        self.show()
        self.raise_()
        self._sync_instant()

    def _selected_rect(self) -> QRect | None:
        if not isValid(self._list):
            return None
        item = self._list.currentItem()
        if item is None:
            return None
        r = self._list.visualItemRect(item)
        if not r.isValid() or r.height() <= 0:
            return None
        return r

    def _sync_instant(self) -> None:
        if not isValid(self._vp):
            return
        self.setGeometry(self._vp.rect())
        r = self._selected_rect()
        if r is None:
            self._has_rail = False
            self.update()
            return
        self._cur_top = float(r.top())
        self._cur_h = float(r.height())
        self._start_top = self._cur_top
        self._start_h = self._cur_h
        self._target_top = self._cur_top
        self._target_h = self._cur_h
        self._has_rail = True
        self.update()

    def _on_row_changed(self, row: int) -> None:
        if not isValid(self._list):
            return
        r = self._selected_rect()
        if r is None:
            self._has_rail = False
            self.update()
            return
        if _REDUCED_MOTION or not self._has_rail or not self._list.isVisible():
            self._sync_instant()
            return
        self._start_top = self._cur_top
        self._start_h = self._cur_h
        self._target_top = float(r.top())
        self._target_h = float(r.height())
        self._has_rail = True
        self._last_ms = float(self._clock.elapsed())
        self._clock.restart()
        self._last_ms = 0.0
        if not self._timer.isActive():
            self._timer.start()

    def eventFilter(self, watched: QObject | None, event: QEvent) -> bool:
        if watched is None or not isValid(watched) or not isValid(self._list) or not isValid(self._vp):
            return False
        etype = event.type()
        if etype == QEvent.Resize:
            self.setGeometry(self._vp.rect())
            self._sync_instant()
        elif etype == QEvent.MouseMove:
            item = self._list.itemAt(event.position().toPoint())
            new_row = self._list.row(item) if item is not None else -1
            if new_row != self._hover_row:
                self._hover_row = new_row
                if _REDUCED_MOTION:
                    self._hover_alpha = 1.0 if new_row >= 0 else 0.0
                    self.update()
                else:
                    self._last_ms = float(self._clock.elapsed())
                    if not self._timer.isActive():
                        self._timer.start()
        elif etype == QEvent.Leave:
            if self._hover_row != -1:
                self._hover_row = -1
                if _REDUCED_MOTION:
                    self._hover_alpha = 0.0
                    self.update()
                elif not self._timer.isActive():
                    self._last_ms = float(self._clock.elapsed())
                    self._timer.start()
        return False

    def _active_paint_rect(self) -> QRect:
        rect = QRect()
        if self._has_rail and self._cur_h > 6.0:
            rail_r = QRect(0, int(self._cur_top) - 2, 12, int(self._cur_h) + 4)
            rect = rail_r
        if self._hover_row >= 0 and isValid(self._list):
            item = self._list.item(self._hover_row)
            if item is not None:
                hr = self._list.visualItemRect(item)
                if hr.isValid() and not hr.isEmpty():
                    hr_pad = hr.adjusted(-2, -2, 2, 2)
                    rect = hr_pad if rect.isEmpty() else rect.united(hr_pad)
        return rect.intersected(self.rect())

    def _step(self) -> None:
        if not isValid(self) or not isValid(self._list):
            self._timer.stop()
            return
        prev = self._last_paint_rect
        now = float(self._clock.elapsed())
        dt = max(1.0, min(48.0, now - self._last_ms))
        self._last_ms = now

        rail_done = True
        if self._has_rail:
            raw = min(1.0, now / 170.0)
            eased = 1.0 - (1.0 - raw) ** 3
            self._cur_top = self._start_top + (self._target_top - self._start_top) * eased
            self._cur_h = self._start_h + (self._target_h - self._start_h) * eased
            rail_done = raw >= 1.0

        hover_target = 1.0 if self._hover_row >= 0 else 0.0
        rate = 1.0 - math.exp(-dt / 45.0)
        self._hover_alpha += (hover_target - self._hover_alpha) * rate
        hover_done = abs(self._hover_alpha - hover_target) <= 0.01
        if hover_done:
            self._hover_alpha = hover_target

        if rail_done and hover_done:
            self._timer.stop()
        curr = self._active_paint_rect()
        self._last_paint_rect = curr
        dirty = curr.united(prev) if (prev is not None and not prev.isEmpty()) else curr
        if not dirty.isEmpty():
            self.update(dirty)
        else:
            self.update()

    def paintEvent(self, event) -> None:
        if not isValid(self._list):
            return
        ink = _theme_color('ink')
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setPen(Qt.NoPen)

        # Hover wash
        if self._hover_row >= 0 and self._hover_alpha > 0.01:
            item = self._list.item(self._hover_row)
            if item is not None:
                hr = QRectF(self._list.visualItemRect(item))
                if hr.isValid() and not hr.isEmpty() and self._hover_row != self._list.currentRow():
                    p.setBrush(_with_alpha(ink, int(round(12 * self._hover_alpha))))
                    p.drawRoundedRect(hr.adjusted(2, 1, -2, -1), 6.0, 6.0)

        # Gliding left selection rail
        if self._has_rail and self._cur_h > 6.0:
            inset = min(7.0, self._cur_h * 0.24)
            rail = QRectF(3.0, self._cur_top + inset, 3.0, max(6.0, self._cur_h - 2.0 * inset))
            p.setBrush(_theme_color('accentLine'))
            p.drawRoundedRect(rail, 1.5, 1.5)
        p.end()


def install_list_motion(list_widget: QListWidget | None) -> _ListSelectionRail | None:
    """Attach gliding selection rail and subtle monochrome hover wash to QListWidget."""
    if list_widget is None or not isValid(list_widget):
        return None
    existing = getattr(list_widget, '_motion_list_rail', None)
    if existing is not None and isValid(existing):
        return existing
    rail = _ListSelectionRail(list_widget)
    list_widget._motion_list_rail = rail
    return rail


# ---------------------------------------------------------------------------
# 7. Gemini Status Pill Shimmer & Monochrome Dual-Segment Progress Bar
# ---------------------------------------------------------------------------

class StatusShimmerOverlay(QWidget):
    """Subtle 60fps monochrome sheen sweeping across statusPill when active."""

    def __init__(self, pill: QWidget) -> None:
        super().__init__(pill)
        self._pill = pill
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setFocusPolicy(Qt.NoFocus)
        self.setGeometry(pill.rect())
        self._active = False

        self._clock = QElapsedTimer()
        self._clock.start()
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._tick)
        pill.installEventFilter(self)
        watch_motion_state(self, '_on_motion_state_changed')
        self.hide()

    def _on_motion_state_changed(self) -> None:
        if not isValid(self):
            return
        self.set_active(self._active)

    def set_active(self, active: bool) -> None:
        self._active = bool(active)
        if not self._active or _REDUCED_MOTION or _MOTION_FROZEN:
            self._timer.stop()
            self.hide()
            return
        self.setGeometry(self._pill.rect())
        self.show()
        self.raise_()
        if self._pill.isVisible() and not self._timer.isActive():
            self._clock.restart()
            self._timer.start()

    def eventFilter(self, watched: QObject | None, event: QEvent) -> bool:
        if watched is None or not isValid(watched) or not isValid(self._pill):
            return False
        etype = event.type()
        if etype == QEvent.Resize:
            self.setGeometry(self._pill.rect())
        elif etype == QEvent.Show and self._active and not _REDUCED_MOTION and not _MOTION_FROZEN:
            if not self._timer.isActive():
                self._clock.restart()
                self._timer.start()
        elif etype == QEvent.Hide:
            self._timer.stop()
        return False

    def _tick(self) -> None:
        if not isValid(self) or not isValid(self._pill) or not self._active or not self._pill.isVisible():
            self._timer.stop()
            return
        self.update()

    def paintEvent(self, event) -> None:
        if not self._active or _REDUCED_MOTION or _MOTION_FROZEN:
            return
        r = QRectF(self.rect())
        if r.width() <= 8 or r.height() <= 4:
            return
        phase = (self._clock.elapsed() % 1500) / 1500.0
        # Sweep smoothly left -> right during first 72% of cycle, rest slightly between sweeps
        sweep_t = min(1.0, phase / 0.72)
        alpha_fade = 1.0 if phase <= 0.72 else max(0.0, 1.0 - (phase - 0.72) / 0.14)
        band_w = max(24.0, r.width() * 0.42)
        cx = -band_w * 0.6 + (r.width() + band_w * 1.2) * sweep_t

        sheen = _theme_color('candle' if _is_christmas() else 'ink')
        peak = 24 if sheen.lightness() < 128 else 32
        peak = int(round(peak * alpha_fade))
        if peak <= 1:
            return

        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        clip = QPainterPath()
        clip.addRoundedRect(r, min(r.height() * 0.5, 10.0), min(r.height() * 0.5, 10.0))
        p.setClipPath(clip)

        grad = QLinearGradient(cx - band_w * 0.5, 0.0, cx + band_w * 0.5, r.height())
        grad.setColorAt(0.0, _with_alpha(sheen, 0))
        grad.setColorAt(0.5, _with_alpha(sheen, peak))
        grad.setColorAt(1.0, _with_alpha(sheen, 0))
        p.fillRect(r, grad)
        p.end()


class MonochromeShimmerBar(QProgressBar):
    """Gemini-style dual-segment shimmer bar, with candy-cane 45° stripe mode for Christmas skin."""

    _STRIPE_PERIOD_MS = 1600.0

    def __init__(self, parent: QWidget | None = None, *, stripe: bool | None = None) -> None:
        super().__init__(parent)
        self.setTextVisible(False)
        self._stripe_mode: bool | None = None if stripe is None else bool(stripe)
        self._display_frac = 0.0
        self._window_minimized = False
        self._unfocused_paused = False
        self._watched_window: QWidget | None = None
        self._clock = QElapsedTimer()
        self._clock.start()
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._tick)
        self._unfocus_timer = QTimer(self)
        self._unfocus_timer.setSingleShot(True)
        self._unfocus_timer.timeout.connect(self._on_unfocus_timeout)
        watch_motion_state(self, '_on_motion_state_changed')

    def set_stripe_mode(self, enabled: bool | None) -> None:
        self._stripe_mode = None if enabled is None else bool(enabled)
        self._sync_timer()
        self.update()

    def is_stripe_mode(self) -> bool:
        if self._stripe_mode is not None:
            return self._stripe_mode
        return _is_christmas()

    def _on_motion_state_changed(self) -> None:
        if not isValid(self):
            return
        self._sync_timer()
        self.update()

    def _attach_window_filter(self) -> None:
        win = self.window()
        if win is self._watched_window:
            return
        if self._watched_window is not None and isValid(self._watched_window):
            self._watched_window.removeEventFilter(self)
        self._watched_window = win if (win is not None and isValid(win)) else None
        if self._watched_window is not None:
            self._watched_window.installEventFilter(self)
            self._window_minimized = bool(self._watched_window.windowState() & Qt.WindowMinimized)

    def _on_unfocus_timeout(self) -> None:
        if not isValid(self):
            return
        self._unfocused_paused = True
        self._sync_timer()

    def eventFilter(self, watched: QObject | None, event: QEvent) -> bool:
        if watched is not None and watched is self._watched_window and isValid(self):
            etype = event.type()
            if etype == QEvent.WindowStateChange:
                self._window_minimized = bool(watched.windowState() & Qt.WindowMinimized)
                if self._window_minimized:
                    self._unfocus_timer.stop()
                self._sync_timer()
            elif etype == QEvent.WindowDeactivate:
                if (
                    self.isVisible()
                    and self._is_indeterminate()
                    and not _REDUCED_MOTION
                    and not _MOTION_FROZEN
                    and not self._window_minimized
                ):
                    self._unfocus_timer.start(_UNFOCUSED_PAUSE_MS)
            elif etype == QEvent.WindowActivate:
                self._unfocus_timer.stop()
                if self._unfocused_paused:
                    self._unfocused_paused = False
                    self._sync_timer()
        return super().eventFilter(watched, event)

    def _is_indeterminate(self) -> bool:
        return self.minimum() == 0 and self.maximum() == 0

    def _is_static_indeterminate(self) -> bool:
        return _REDUCED_MOTION or _MOTION_FROZEN or self._window_minimized or self._unfocused_paused

    def _sync_timer(self) -> None:
        if not self.isVisible() or self._is_static_indeterminate():
            self._timer.stop()
            if _REDUCED_MOTION or _MOTION_FROZEN or not self.isVisible():
                self._unfocus_timer.stop()
            return
        if self._is_indeterminate():
            if not self._timer.isActive():
                self._clock.restart()
                self._timer.start()
        else:
            span = max(1, self.maximum() - self.minimum())
            target = (self.value() - self.minimum()) / float(span)
            if abs(target - self._display_frac) > 0.005:
                if not self._timer.isActive():
                    self._timer.start()
            else:
                self._display_frac = target
                self._timer.stop()

    def setRange(self, minimum: int, maximum: int) -> None:
        super().setRange(minimum, maximum)
        self._sync_timer()
        self.update()

    def setValue(self, value: int) -> None:
        super().setValue(value)
        if _REDUCED_MOTION or _MOTION_FROZEN:
            span = max(1, self.maximum() - self.minimum())
            self._display_frac = max(0.0, min(1.0, (value - self.minimum()) / float(span)))
        self._sync_timer()
        self.update()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._attach_window_filter()
        self._sync_timer()

    def hideEvent(self, event) -> None:
        self._timer.stop()
        self._unfocus_timer.stop()
        super().hideEvent(event)

    def _tick(self) -> None:
        if not isValid(self) or not self.isVisible() or self._is_static_indeterminate():
            self._timer.stop()
            return
        if not self._is_indeterminate():
            span = max(1, self.maximum() - self.minimum())
            target = max(0.0, min(1.0, (self.value() - self.minimum()) / float(span)))
            self._display_frac += (target - self._display_frac) * 0.25
            if abs(target - self._display_frac) <= 0.004:
                self._display_frac = target
                self._timer.stop()
        self.update()

    def _paint_candy_cane(self, p: QPainter, track: QRectF, rad: float) -> None:
        accent = _theme_color('accent')
        accent_ink = _theme_color('accentInk')
        clip = QPainterPath()
        clip.addRoundedRect(track, rad, rad)
        p.save()
        p.setClipPath(clip)
        p.setPen(Qt.NoPen)
        p.setBrush(_with_alpha(accent_ink, 235))
        p.drawRect(track)

        h = track.height()
        cycle = max(12.0, h * 3.0)
        stripe_w = cycle * 0.5
        if self._is_static_indeterminate():
            phase = 0.0
        else:
            phase = (float(self._clock.elapsed()) % self._STRIPE_PERIOD_MS) / self._STRIPE_PERIOD_MS
        offset = phase * cycle

        p.setBrush(accent)
        x = track.left() - h - cycle + offset
        end_x = track.right() + cycle
        y0 = track.top()
        y1 = track.bottom()
        while x < end_x:
            poly = QPolygonF([
                QPointF(x, y1),
                QPointF(x + h, y0),
                QPointF(x + h + stripe_w, y0),
                QPointF(x + stripe_w, y1),
            ])
            p.drawPolygon(poly)
            x += cycle
        p.restore()
        p.setPen(QPen(_with_alpha(accent, 95), 0.75))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(track.adjusted(0.35, 0.35, -0.35, -0.35), rad, rad)

    def paintEvent(self, event) -> None:
        r = QRectF(self.rect())
        if r.width() <= 2 or r.height() <= 1:
            return
        stripe = self.is_stripe_mode()
        h = min(r.height(), 6.0 if stripe else 4.0)
        y = r.center().y() - h * 0.5
        track = QRectF(r.left(), y, r.width(), h)
        rad = h * 0.5

        ink = _theme_color('accent' if stripe else 'ink')
        rule = _theme_color('rule')

        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setPen(Qt.NoPen)
        p.setBrush(_with_alpha(rule, 160))
        p.drawRoundedRect(track, rad, rad)

        if not self._is_indeterminate():
            fill_w = track.width() * max(0.0, min(1.0, self._display_frac))
            if fill_w > 1.0:
                p.setBrush(ink)
                p.drawRoundedRect(QRectF(track.left(), y, fill_w, h), rad, rad)
            p.end()
            return

        if stripe:
            self._paint_candy_cane(p, track, rad)
            p.end()
            return

        if self._is_static_indeterminate():
            p.setBrush(_with_alpha(ink, 190))
            seg_w = track.width() * 0.35
            p.drawRoundedRect(QRectF(track.left() + (track.width() - seg_w) * 0.5, y, seg_w, h), rad, rad)
            p.end()
            return

        # Dual-segment Material 3 indeterminate wave, strictly monochrome
        cycle = (self._clock.elapsed() % 1400) / 1400.0
        clip = QPainterPath()
        clip.addRoundedRect(track, rad, rad)
        p.setClipPath(clip)

        # Primary bar: sweeps from -0.25 -> 1.15
        p1_head = -0.05 + 1.35 * (cycle ** 0.85)
        p1_tail = -0.35 + 1.45 * (cycle ** 1.35)
        # Secondary bar: delayed chase
        c2 = max(0.0, (cycle - 0.35) / 0.65) if cycle >= 0.35 else 0.0
        p2_head = -0.02 + 1.18 * (c2 ** 0.78) if c2 > 0 else -1.0
        p2_tail = -0.22 + 1.25 * (c2 ** 1.25) if c2 > 0 else -1.0

        for tail, head, alpha in ((p1_tail, p1_head, 235), (p2_tail, p2_head, 165)):
            if head <= tail:
                continue
            x0 = track.left() + tail * track.width()
            x1 = track.left() + head * track.width()
            seg = QRectF(x0, y, max(4.0, x1 - x0), h)
            grad = QLinearGradient(seg.left(), 0.0, seg.right(), 0.0)
            grad.setColorAt(0.0, _with_alpha(ink, int(alpha * 0.35)))
            grad.setColorAt(0.45, _with_alpha(ink, alpha))
            grad.setColorAt(1.0, _with_alpha(ink, alpha))
            p.setBrush(grad)
            p.drawRoundedRect(seg, rad, rad)
        p.end()
