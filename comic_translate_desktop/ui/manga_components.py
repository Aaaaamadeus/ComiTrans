"""Reusable manga composition in Qt logical coordinates, without overlay input."""
from __future__ import annotations
from functools import lru_cache
from ..i18n import tr

from PySide6.QtCore import QElapsedTimer, QPointF, QRectF, QTimer, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QLabel, QSizePolicy, QWidget

from . import halftone as _halftone
from .theme import decor_suppressed, skin_icon_path, theme, theme_name, ui_font
from .halftone import COMPACT_BREAKPOINT, draw_tone
from .motion import reduced_motion


@lru_cache(maxsize=16)
def _cached_svg_renderer(path_str: str) -> QSvgRenderer:
    return QSvgRenderer(path_str)


def _supports_snow_profile() -> bool:
    if 'snow' in getattr(_halftone, 'PROFILES', ()):
        return True
    try:
        _halftone.halftone_svg(16, 16, profile='snow')
        return True
    except (KeyError, ValueError, TypeError):
        return False


def draw_snow_halftone(
    painter: QPainter,
    bounds: QRectF,
    *,
    compact: bool = False,
    direction: str = 'right',
    opacity: float | None = None,
) -> None:
    """Render a snow halftone accent strip via halftone's snow profile or snow-token dot fallback."""
    if bounds.width() <= 0 or bounds.height() <= 0:
        return
    pal = theme()
    if _supports_snow_profile():
        painter.save()
        if opacity is not None:
            painter.setOpacity(opacity)
        draw_tone(painter, bounds, compact=compact, profile='snow', direction=direction)
        painter.restore()
        return

    w = float(bounds.width())
    h = float(bounds.height())
    step = 8.0 if compact else 6.0
    snow = QColor(pal['snow'])
    base_alpha = 0.36 if theme_name() == 'dark' else 0.72
    if opacity is not None:
        base_alpha *= max(0.0, min(1.0, float(opacity)))

    painter.save()
    painter.setPen(Qt.NoPen)
    row = 0
    y = 2.0
    while y < h - 1.0:
        y_frac = y / max(1.0, h)
        x_offset = (step * 0.5) if (row % 2) else 0.0
        x = x_offset + 2.0
        while x < w - 1.0:
            x_frac = x / max(1.0, w)
            edge_frac = x_frac if direction == 'right' else (1.0 - x_frac)
            weight = max(0.0, edge_frac * (1.0 - 0.65 * y_frac))
            if weight > 0.12:
                radius = 0.45 + 1.35 * weight
                dot = QColor(snow)
                dot.setAlphaF(min(1.0, base_alpha * (0.35 + 0.65 * weight)))
                painter.setBrush(dot)
                painter.drawEllipse(QPointF(bounds.left() + x, bounds.top() + y), radius, radius)
            x += step
        y += step * 0.75
        row += 1
    painter.restore()


def draw_holly_sprig(painter: QPainter, bounds: QRectF) -> None:
    """Paint a Christmas holly sprig via skin SVG icon or crisp token-colored QPainter fallback."""
    if bounds.width() <= 0 or bounds.height() <= 0:
        return
    pal = theme()
    svg_path = skin_icon_path('holly', mode=theme_name(), skin=pal.get('decor') or None, fallback=False)
    if svg_path is not None:
        renderer = _cached_svg_renderer(str(svg_path))
        if renderer.isValid():
            default_size = renderer.defaultSize()
            if default_size.isValid() and default_size.height() > 0:
                aspect = default_size.width() / default_size.height()
                target_h = bounds.height()
                target_w = min(bounds.width() * 1.35, target_h * aspect)
                target = QRectF(bounds.left(), bounds.center().y() - target_h * 0.5, target_w, target_h)
            else:
                target = bounds
            renderer.render(painter, target)
            return

    cx = bounds.center().x()
    cy = bounds.center().y()
    size = min(bounds.width(), bounds.height())
    pine = QColor(pal['pine'])
    accent = QColor(pal['accent'])
    highlight = QColor(pal['accentInk'])
    vein = QColor(pal['paper'])
    vein.setAlphaF(0.45)

    painter.save()
    painter.setRenderHint(QPainter.Antialiasing, True)

    # Left and right pointed holly leaves in pine green.
    for sign in (-1.0, 1.0):
        leaf = QPainterPath(QPointF(cx, cy + size * 0.08))
        leaf.cubicTo(
            QPointF(cx + sign * size * 0.12, cy - size * 0.34),
            QPointF(cx + sign * size * 0.36, cy - size * 0.36),
            QPointF(cx + sign * size * 0.46, cy - size * 0.16),
        )
        leaf.cubicTo(
            QPointF(cx + sign * size * 0.36, cy + size * 0.10),
            QPointF(cx + sign * size * 0.18, cy + size * 0.16),
            QPointF(cx, cy + size * 0.08),
        )
        leaf.closeSubpath()
        painter.setPen(QPen(pine, max(0.8, size * 0.06), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.setBrush(pine)
        painter.drawPath(leaf)

        painter.setPen(QPen(vein, max(0.7, size * 0.045), Qt.SolidLine, Qt.RoundCap))
        painter.drawLine(
            QPointF(cx + sign * size * 0.06, cy + size * 0.03),
            QPointF(cx + sign * size * 0.34, cy - size * 0.12),
        )

    # Three clustered cranberry berries at the center base.
    berry_r = max(1.4, size * 0.115)
    berries = (
        QPointF(cx, cy + size * 0.06),
        QPointF(cx - berry_r * 1.05, cy + size * 0.22),
        QPointF(cx + berry_r * 1.05, cy + size * 0.22),
    )
    painter.setPen(Qt.NoPen)
    for center in berries:
        painter.setBrush(accent)
        painter.drawEllipse(center, berry_r, berry_r)
        glint = QColor(highlight)
        glint.setAlphaF(0.6)
        painter.setBrush(glint)
        painter.drawEllipse(
            QPointF(center.x() - berry_r * 0.28, center.y() - berry_r * 0.28),
            berry_r * 0.32,
            berry_r * 0.32,
        )
    painter.restore()


def status_indicator_spec(state: str, palette: dict | None = None) -> dict[str, str | bool]:
    """Return token-derived indicator styling for status badges/dots.

    In Christmas skin:
    - running / warming / stopping -> solid candle dot
    - success / done / ready       -> solid pine dot/check
    - error / failed / warning     -> hollow accent ring paired with ink text (never red-only)
    """
    pal = theme() if palette is None else palette
    normalized = str(state or 'idle').strip().lower()
    if normalized in ('running', 'warming', 'stopping'):
        return {'fill': pal['candle'], 'stroke': pal['candle'], 'text': pal['ink'], 'hollow': False}
    if normalized in ('success', 'done', 'ready'):
        return {'fill': pal['pine'], 'stroke': pal['pine'], 'text': pal['ink'], 'hollow': False}
    if normalized in ('error', 'failed', 'warning'):
        return {'fill': '', 'stroke': pal['accent'], 'text': pal['ink'], 'hollow': True}
    return {'fill': pal['secondary'], 'stroke': pal['secondary'], 'text': pal['secondary'], 'hollow': False}


def draw_status_dot(
    painter: QPainter,
    center: QPointF,
    radius: float,
    state: str,
    *,
    palette: dict | None = None,
    check_on_success: bool = False,
) -> None:
    """Paint a status capsule dot honoring Christmas semantic tokens."""
    spec = status_indicator_spec(state, palette)
    pal = theme() if palette is None else palette
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing, True)
    if spec['hollow']:
        painter.setPen(QPen(QColor(spec['stroke']), max(1.5, radius * 0.42)))
        painter.setBrush(Qt.NoBrush)
        painter.drawEllipse(center, radius, radius)
    else:
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(spec['fill']))
        painter.drawEllipse(center, radius, radius)
        if check_on_success and str(state or '').strip().lower() in ('success', 'done', 'ready'):
            tick_pen = QPen(QColor(pal['paper']), max(1.2, radius * 0.32), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
            painter.setPen(tick_pen)
            tick = QPainterPath(QPointF(center.x() - radius * 0.42, center.y() + radius * 0.02))
            tick.lineTo(QPointF(center.x() - radius * 0.08, center.y() + radius * 0.34))
            tick.lineTo(QPointF(center.x() + radius * 0.44, center.y() - radius * 0.30))
            painter.drawPath(tick)
    painter.restore()


def _infer_stage_state(number: str, title: str) -> str:
    num = str(number or '').strip()
    text = str(title or '').strip().lower()
    if num == '×' or any(tok in text for tok in ('失败', '报错', '错误', 'error', 'fail', '失敗')):
        return 'error'
    if any(tok in text for tok in ('完成', '就绪', 'done', 'ready', 'success', '完了')):
        return 'success'
    if any(tok in text for tok in ('运行', '处理', '准备', '合成', '打包', '停止', 'running', 'processing', '実行', '処理')):
        return 'running'
    return 'idle'


def label(parent, text, size, *, weight=QFont.Bold):
    result = QLabel(tr(text), parent)
    result.setFont(ui_font(size, weight))
    result.setAttribute(Qt.WA_TransparentForMouseEvents)
    return result


class PanelHeading(QWidget):
    """Open editorial heading; hierarchy comes from type and breathing room."""
    def __init__(self, number, title, parent=None, *, sidebar=False):
        super().__init__(parent)
        self.sidebar = sidebar
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setFixedHeight(36 if sidebar else 32)
        self._number = label(self, number, 12, weight=QFont.Normal)
        self._number.setVisible(bool(number))
        self._number.setFont(ui_font(12, mono=True))
        self._number.setProperty('muted', True)
        self._number.setAlignment(Qt.AlignCenter)
        self._title = label(self, title, 18 if sidebar else 17, weight=QFont.Bold)
        self._title.setFont(ui_font(18 if sidebar else 17, QFont.Bold))
        self.setAccessibleName(f'{number} {title}'.strip())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        top = 2 if self.sidebar else 0
        self._number.setGeometry(0, top + 3, 24, 26)
        self._title.setGeometry(32 if self._number.text() else 0, top,
                                self._title.sizeHint().width() + 5, 30)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        pal = theme()
        compact = self.window().width() < COMPACT_BREAKPOINT
        if pal.get('decor') == 'christmas' and not decor_suppressed(self):
            holly_size = 18.0
            holly_x = float(self._title.x() + self._title.width() + 4)
            holly_y = (h - holly_size) / 2.0
            strip_start = holly_x
            if holly_x + holly_size <= w - 2:
                draw_holly_sprig(p, QRectF(holly_x, holly_y, holly_size, holly_size))
                strip_start = holly_x + holly_size + 6.0
            tone_width = min(72 if self.sidebar else 120, max(0, int(w - strip_start - 6)))
            if tone_width > 24:
                draw_snow_halftone(
                    p,
                    QRectF(w - tone_width, 0, tone_width, h - 2),
                    compact=compact,
                    direction='right',
                    opacity=0.85 if theme_name() == 'light' else 0.75,
                )
        else:
            end = min(w, self._title.x() + self._title.width() + 10)
            tone_width = min(72 if self.sidebar else 120, max(0, w - end - 12))
            if tone_width > 24:
                p.setOpacity(.28)
                draw_tone(p, QRectF(w - tone_width, 0, tone_width, h - 2),
                          compact=compact,
                          profile='section', direction='right')
        p.end()


class StageFocus(QWidget):
    """Current real stage in a small circular marker, without a heavy title block."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setFixedHeight(32)
        self._number = label(self, '—', 14, weight=QFont.Bold)
        self._number.setAlignment(Qt.AlignCenter)
        self._title = label(self, tr('等待任务'), 14, weight=QFont.Bold)
        self._detail = label(self, tr('添加漫画后，开始自动处理'), 12, weight=QFont.Normal)
        self._detail.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self._detail.setProperty('muted', True)
        self._last_key = ('—', tr('等待任务'))
        self._state = 'idle'
        self._pulse_until = 0
        self._clock = QElapsedTimer()
        self._clock.start()
        self._pulse_timer = QTimer(self)
        self._pulse_timer.setInterval(16)
        self._pulse_timer.timeout.connect(self._step_pulse)

    def _step_pulse(self):
        if int(self._clock.elapsed()) >= self._pulse_until:
            self._pulse_until = 0
            self._pulse_timer.stop()
        self.update()

    def set_stage(self, number, title, detail, *, state: str | None = None):
        key = (str(number), str(title))
        changed = key != self._last_key
        self._last_key = key
        self._state = state if state is not None else _infer_stage_state(number, title)
        self._number.setText(tr(number))
        self._title.setText(tr(title))
        self._detail.setText(tr(detail))
        self.setToolTip(tr(detail))
        self.setAccessibleName(f'{title}，{detail}')
        self._place()
        if changed and self.isVisible() and not reduced_motion():
            self._pulse_until = int(self._clock.elapsed()) + 340
            if not self._pulse_timer.isActive():
                self._pulse_timer.start()
        self.update()

    def _place(self):
        self._number.setGeometry(0, 3, 28, 26)
        title_width = min(194, self._title.fontMetrics().horizontalAdvance(self._title.text()) + 12)
        self._title.setGeometry(40, 0, title_width, 30)
        detail_x = 40 + title_width + 18
        self._detail.setGeometry(detail_x, 0, max(0, self.width() - detail_x), 30)
        self._detail.setVisible(self.width() >= 420)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._place()

    def hideEvent(self, event):
        self._pulse_timer.stop()
        self._pulse_until = 0
        super().hideEvent(event)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        pal = theme()
        p.fillRect(self.rect(), QColor(pal['paper']))
        is_christmas = pal.get('decor') == 'christmas'
        badge_rect = QRectF(1, 4, 26, 26)
        if is_christmas:
            spec = status_indicator_spec(self._state, pal)
            if spec['hollow']:
                p.setPen(QPen(QColor(spec['stroke']), 1.8))
                p.setBrush(QColor(pal['paper']))
                p.drawEllipse(badge_rect)
            else:
                p.setPen(QPen(QColor(spec['stroke']), 1.4) if self._state in ('running', 'success') else Qt.NoPen)
                p.setBrush(QColor(pal['muted']))
                p.drawEllipse(badge_rect)
                if self._state in ('running', 'success'):
                    draw_status_dot(p, QPointF(24.0, 26.0), 3.4, self._state, palette=pal)
        else:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(pal['muted']))
            p.drawEllipse(badge_rect)
        if self._pulse_until > 0 and not reduced_motion():
            rem = self._pulse_until - int(self._clock.elapsed())
            if rem > 0:
                t = 1.0 - max(0.0, min(1.0, rem / 340.0))
                if is_christmas:
                    spec = status_indicator_spec(self._state, pal)
                    ring = QColor(spec['stroke'])
                else:
                    ring = QColor(pal['ink'])
                ring.setAlpha(int(round(145 * ((1.0 - t) ** 2))))
                p.setPen(QPen(ring, 1.3))
                p.setBrush(Qt.NoBrush)
                r = 12.0 + 2.5 * t
                p.drawEllipse(QPointF(14.0, 17.0), r, r)
        p.end()
