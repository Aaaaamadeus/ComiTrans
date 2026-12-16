"""Seasonal Christmas skin scheduling, busy-job deferral, and non-blocking notice card."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from functools import lru_cache
from typing import Callable

from PySide6.QtCore import QPointF, QRectF, QTimer, Qt, Signal, QObject
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget
from shiboken6 import isValid

from ..config import normalize_season_year, normalize_seasonal_skin
from ..i18n import tr
from .halftone import draw_tone
from .motion import fade_in
from .theme import (
    active_skin,
    apply_card_shadow,
    connect_theme_changed,
    set_skin,
    skin_icon_path,
    theme,
    theme_name,
)

CHRISTMAS_SKIN = 'christmas'
SEASON_START = (12, 20)
SEASON_END = (12, 30)
ACTIVATION_NOTICE_MS = 10_000
PACKAWAY_NOTICE_MS = 5_000

_UNSET = object()


def _coerce_date(today: date | datetime | None) -> date:
    if today is None:
        return datetime.now().date()
    if isinstance(today, datetime):
        return today.date()
    if isinstance(today, date):
        return today
    raise TypeError(f'Expected date, datetime, or None, got {type(today).__name__}')


def in_christmas_window(today: date | datetime | None = None) -> bool:
    """Return True during the inclusive Dec 20 – Dec 30 local date window."""
    day = _coerce_date(today)
    return (day.month, day.day) >= SEASON_START and (day.month, day.day) <= SEASON_END


def seasonal_skin_active(
    today: date | datetime | None,
    setting: str = 'auto',
    dismissed_season: int | None = None,
) -> bool:
    """Pure decision function for whether the Christmas skin should be active."""
    mode = normalize_seasonal_skin(setting)
    if mode == 'on':
        return True
    if mode == 'off':
        return False
    day = _coerce_date(today)
    if not in_christmas_window(day):
        return False
    dismissed = normalize_season_year(dismissed_season)
    if dismissed is not None and dismissed == day.year:
        return False
    return True


def desired_skin_name(
    today: date | datetime | None = None,
    setting: str = 'auto',
    dismissed_season: int | None = None,
) -> str:
    """Return 'christmas' when the seasonal skin should be active, else ''."""
    return CHRISTMAS_SKIN if seasonal_skin_active(today, setting, dismissed_season) else ''


def should_show_activation_notice(
    today: date | datetime | None,
    setting: str = 'auto',
    dismissed_season: int | None = None,
    notice_season: int | None = None,
) -> bool:
    """Show the one-time seasonal activation notice in auto mode once per season."""
    if normalize_seasonal_skin(setting) != 'auto':
        return False
    day = _coerce_date(today)
    if not seasonal_skin_active(day, setting, dismissed_season):
        return False
    noticed = normalize_season_year(notice_season)
    return noticed != day.year


def is_packaway_notice_day(
    today: date | datetime | None,
    setting: str = 'auto',
    dismissed_season: int | None = None,
    notice_season: int | None = None,
) -> bool:
    """Return True on the first Dec 31+ launch/tick after an active auto season."""
    if normalize_seasonal_skin(setting) != 'auto':
        return False
    noticed = normalize_season_year(notice_season)
    if noticed is None:
        return False
    dismissed = normalize_season_year(dismissed_season)
    if dismissed is not None and dismissed == noticed:
        return False
    day = _coerce_date(today)
    window_start = date(noticed, 12, 31)
    window_end = date(noticed + 1, 1, 31)
    return window_start <= day <= window_end


def ms_until_next_midnight(now: datetime | None = None) -> int:
    """Milliseconds from now until 00:00:01 local time on the next calendar day."""
    current = now if now is not None else datetime.now()
    next_day = current.date() + timedelta(days=1)
    target = datetime(next_day.year, next_day.month, next_day.day, 0, 0, 1)
    delta_ms = int((target - current).total_seconds() * 1000)
    return max(1_000, min(delta_ms, 86_405_000))


class SeasonalSkinController(QObject):
    """Coordinates startup checks, local midnight transitions, and busy-job deferral."""

    skin_changed = Signal(str)
    notice_requested = Signal(str)
    config_updates_requested = Signal(dict)

    def __init__(
        self,
        *,
        setting: str = 'auto',
        dismissed_season: int | None = None,
        notice_season: int | None = None,
        now_provider: Callable[[], datetime] | None = None,
        apply_callback: Callable[[str], None] | None = None,
        persist_callback: Callable[[dict], None] | None = None,
        parent: QObject | None = None,
    ):
        super().__init__(parent)
        self._setting = normalize_seasonal_skin(setting)
        self._dismissed_season = normalize_season_year(dismissed_season)
        self._notice_season = normalize_season_year(notice_season)
        self._now_provider = now_provider or datetime.now
        self._apply_callback = apply_callback
        self._persist_callback = persist_callback
        self._busy = False
        self._current_skin = '' if apply_callback is not None else active_skin()
        self._pending_skin: str | None = None
        self._pending_notice: str | None = None

        self._midnight_timer = QTimer(self)
        self._midnight_timer.setSingleShot(True)
        self._midnight_timer.setTimerType(Qt.CoarseTimer)
        self._midnight_timer.timeout.connect(self.on_midnight_timeout)

    @property
    def setting(self) -> str:
        return self._setting

    @property
    def dismissed_season(self) -> int | None:
        return self._dismissed_season

    @property
    def notice_season(self) -> int | None:
        return self._notice_season

    @property
    def is_busy(self) -> bool:
        return self._busy

    @property
    def current_skin(self) -> str:
        return self._current_skin

    @property
    def pending_skin(self) -> str | None:
        return self._pending_skin

    @property
    def midnight_timer(self) -> QTimer:
        return self._midnight_timer

    def _schedule_midnight(self) -> None:
        self._midnight_timer.start(ms_until_next_midnight(self._now_provider()))

    def _persist(self, updates: dict) -> None:
        payload = dict(updates)
        if self._persist_callback is not None:
            self._persist_callback(payload)
        self.config_updates_requested.emit(payload)

    def _apply(self, skin_name: str, *, force: bool = False) -> bool:
        changed = skin_name != self._current_skin
        if changed or force:
            self._current_skin = skin_name
            if self._apply_callback is not None:
                self._apply_callback(skin_name)
            else:
                set_skin(skin_name)
        if changed:
            self.skin_changed.emit(skin_name)
        return changed

    def start(self) -> str:
        """Run startup check and arm the local-midnight timer."""
        skin_name = self.evaluate(force_apply=True)
        self._schedule_midnight()
        return skin_name

    def stop(self) -> None:
        self._midnight_timer.stop()

    def update_config(
        self,
        *,
        setting=_UNSET,
        dismissed_season=_UNSET,
        notice_season=_UNSET,
    ) -> str:
        if setting is not _UNSET:
            self._setting = normalize_seasonal_skin(setting)
        if dismissed_season is not _UNSET:
            self._dismissed_season = normalize_season_year(dismissed_season)
        if notice_season is not _UNSET:
            self._notice_season = normalize_season_year(notice_season)
        return self.evaluate()

    def set_busy(self, busy: bool) -> bool:
        """Track running work; flush any deferred skin transition when work finishes."""
        next_busy = bool(busy)
        self._busy = next_busy
        if not next_busy and (self._pending_skin is not None or self._pending_notice is not None):
            before = self._current_skin
            had_notice = self._pending_notice is not None
            self.evaluate()
            return (self._current_skin != before) or had_notice
        return False

    def evaluate(self, *, force_apply: bool = False) -> str:
        """Compute desired skin for the current date and apply now or defer if busy."""
        now = self._now_provider()
        day = _coerce_date(now)
        desired = desired_skin_name(day, self._setting, self._dismissed_season)
        notice: str | None = None
        if desired == CHRISTMAS_SKIN and should_show_activation_notice(
            day, self._setting, self._dismissed_season, self._notice_season
        ):
            notice = 'activated'
        elif desired == '' and is_packaway_notice_day(
            day, self._setting, self._dismissed_season, self._notice_season
        ):
            notice = 'packed_away'

        if self._busy:
            if desired != self._current_skin:
                self._pending_skin = desired
            if notice is not None:
                self._pending_notice = notice
            return self._current_skin

        self._pending_skin = None
        self._pending_notice = None
        self._apply(desired, force=force_apply)

        if notice == 'activated':
            self._notice_season = day.year
            self._persist({'ui_skin_notice_season': day.year})
            self.notice_requested.emit('activated')
        elif notice == 'packed_away':
            self._notice_season = None
            self._persist({'ui_skin_notice_season': None})
            self.notice_requested.emit('packed_away')

        return self._current_skin

    def dismiss_current_season(self) -> str:
        """Remember user opt-out for the current season and switch back to base theme."""
        year = _coerce_date(self._now_provider()).year
        self._dismissed_season = year
        self._notice_season = year
        self._persist({
            'ui_skin_dismissed_season': year,
            'ui_skin_notice_season': year,
        })
        return self.evaluate()

    def on_midnight_timeout(self) -> str:
        """Re-evaluate seasonal skin after crossing local midnight and re-arm timer."""
        result = self.evaluate()
        self._schedule_midnight()
        return result


@lru_cache(maxsize=16)
def _cached_svg_renderer(path_str: str) -> QSvgRenderer:
    return QSvgRenderer(path_str)


def _christmas_svg(name: str) -> QSvgRenderer | None:
    svg_path = skin_icon_path(name, mode=theme_name(), skin=CHRISTMAS_SKIN, fallback=False)
    if svg_path is None:
        return None
    renderer = _cached_svg_renderer(str(svg_path))
    return renderer if renderer.isValid() else None


def _draw_card_santa_hat(painter: QPainter, rect: QRectF, *, angle_deg: float = -20.0) -> None:
    """Paint a crisp tilted Santa hat from skin SVG with palette-token fallback."""
    if rect.width() <= 2.0 or rect.height() <= 2.0:
        return
    w, h = rect.width(), rect.height()
    local = QRectF(-w * 0.5, -h * 0.5, w, h)
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
    painter.translate(rect.center())
    painter.rotate(angle_deg)

    renderer = _christmas_svg('santa-hat')
    if renderer is not None:
        renderer.render(painter, local)
        painter.restore()
        return

    pal = theme()
    dark = theme_name() == 'dark'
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
    painter.setPen(QPen(outline, max(0.9, 1.45 * sx), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    painter.drawPath(cone)
    painter.setBrush(fur)
    painter.setPen(QPen(brim_stroke, max(0.85, 1.3 * sx), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    painter.drawEllipse(pt(19.3, 13.2), 2.45 * sx, 2.45 * sy)
    painter.drawRoundedRect(QRectF(pt(3.2, 15.0), pt(17.4, 19.4)), 2.2 * sx, 2.2 * sy)
    painter.restore()


def _draw_card_holly(painter: QPainter, rect: QRectF, *, angle_deg: float = 12.0) -> None:
    """Paint a crisp corner holly sprig from skin SVG with palette-token fallback."""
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

    renderer = _christmas_svg('holly')
    if renderer is not None:
        renderer.render(painter, local)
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


class _SeasonalCardDecorOverlay(QWidget):
    """Mouse-transparent top overlay painting Santa hat & holly corner accents on SeasonalNoticeCard."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setFocusPolicy(Qt.NoFocus)
        self.setGeometry(parent.rect())

    def paintEvent(self, event) -> None:
        w = float(self.width())
        h = float(self.height())
        if w <= 36.0 or h <= 24.0:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        # Tilted Santa hat perched on top-left corner right alongside the pine tree badge.
        hat_sz = 22.0
        _draw_card_santa_hat(painter, QRectF(4.0, 0.5, hat_sz, hat_sz), angle_deg=-20.0)
        # Tiny holly sprig accent in the top-right corner clear of card copy.
        holly_sz = 18.0
        _draw_card_holly(painter, QRectF(w - holly_sz - 4.0, 3.5, holly_sz, holly_sz), angle_deg=12.0)
        painter.end()


class _SeasonalTreeIcon(QWidget):
    """Crisp vector pine tree badge (SVG asset when present, QPainter fallback; never emoji)."""

    def __init__(self, parent=None, *, size: int = 18):
        super().__init__(parent)
        self._icon_size = size
        self.setFixedSize(size, size)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setFocusPolicy(Qt.NoFocus)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        svg_path = skin_icon_path('tree', mode=theme_name(), skin=CHRISTMAS_SKIN, fallback=False)
        if svg_path is not None:
            renderer = _cached_svg_renderer(str(svg_path))
            if renderer.isValid():
                renderer.render(painter, QRectF(0, 0, self.width(), self.height()))
                painter.end()
                return
        # Clean vector fallback using active palette tokens (zero hardcoded colors, zero emoji).
        pal = theme()
        w, h = float(self.width()), float(self.height())
        pine = QColor(pal['pine'])
        candle = QColor(pal['candle'])
        trunk = QColor(pal['secondary'])

        painter.setPen(Qt.NoPen)
        painter.setBrush(candle)
        painter.drawEllipse(QPointF(w * 0.5, h * 0.14), w * 0.1, w * 0.1)

        painter.setBrush(pine)
        top_tier = QPolygonF([
            QPointF(w * 0.5, h * 0.22),
            QPointF(w * 0.24, h * 0.54),
            QPointF(w * 0.76, h * 0.54),
        ])
        bottom_tier = QPolygonF([
            QPointF(w * 0.5, h * 0.42),
            QPointF(w * 0.16, h * 0.80),
            QPointF(w * 0.84, h * 0.80),
        ])
        painter.drawPolygon(top_tier)
        painter.drawPolygon(bottom_tier)

        pen = QPen(trunk, max(1.5, w * 0.12), Qt.SolidLine, Qt.RoundCap)
        painter.setPen(pen)
        painter.drawLine(QPointF(w * 0.5, h * 0.80), QPointF(w * 0.5, h * 0.92))
        painter.end()


class SeasonalNoticeCard(QFrame):
    """Non-blocking bottom-right card announcing automatic seasonal activation or pack-away."""

    accepted = Signal()
    switch_back_requested = Signal()
    dismissed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('seasonalNotice')
        self.setAccessibleName(tr('雪夜特刊'))
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setFocusPolicy(Qt.NoFocus)
        self._variant = ''

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(10)

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 14, 0)
        header.setSpacing(10)
        badge = QFrame(self)
        badge.setObjectName('seasonalBadge')
        badge.setFixedSize(30, 30)
        badge.setFocusPolicy(Qt.NoFocus)
        badge_layout = QHBoxLayout(badge)
        badge_layout.setContentsMargins(0, 0, 0, 0)
        badge_layout.setAlignment(Qt.AlignCenter)
        self._tree_icon = _SeasonalTreeIcon(badge, size=18)
        badge_layout.addWidget(self._tree_icon)
        header.addWidget(badge, 0, Qt.AlignVCenter)

        self.message_label = QLabel(self)
        self.message_label.setObjectName('seasonalNoticeTitle')
        self.message_label.setWordWrap(True)
        self.message_label.setFocusPolicy(Qt.NoFocus)
        header.addWidget(self.message_label, 1, Qt.AlignVCenter)
        layout.addLayout(header)

        self._actions_container = QWidget(self)
        self._actions_container.setFocusPolicy(Qt.NoFocus)
        actions = QHBoxLayout(self._actions_container)
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(8)
        actions.addStretch(1)

        self.ok_button = QPushButton(tr('好的'), self._actions_container)
        self.ok_button.setProperty('role', 'primary')
        self.ok_button.setProperty('compact', True)
        self.ok_button.setFocusPolicy(Qt.NoFocus)
        self.ok_button.setCursor(Qt.PointingHandCursor)
        self.ok_button.clicked.connect(self._on_ok_clicked)
        actions.addWidget(self.ok_button)

        self.switch_back_button = QPushButton(tr('换回原样'), self._actions_container)
        self.switch_back_button.setProperty('role', 'utility')
        self.switch_back_button.setProperty('compact', True)
        self.switch_back_button.setFocusPolicy(Qt.NoFocus)
        self.switch_back_button.setCursor(Qt.PointingHandCursor)
        self.switch_back_button.clicked.connect(self._on_switch_back_clicked)
        actions.addWidget(self.switch_back_button)

        layout.addWidget(self._actions_container)

        self._decor_overlay = _SeasonalCardDecorOverlay(self)
        self._decor_overlay.raise_()

        apply_card_shadow(self, blur=20, y_offset=4)
        connect_theme_changed(self, self._on_theme_changed)

        self._auto_timer = QTimer(self)
        self._auto_timer.setSingleShot(True)
        self._auto_timer.timeout.connect(self._on_auto_timeout)
        self.hide()

    @property
    def variant(self) -> str:
        return self._variant

    def _on_theme_changed(self, _mode):
        if not isValid(self):
            return
        apply_card_shadow(self, blur=20, y_offset=4)
        self._tree_icon.update()
        if hasattr(self, '_decor_overlay') and isValid(self._decor_overlay):
            self._decor_overlay.update()
        self.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, '_decor_overlay') and isValid(self._decor_overlay):
            self._decor_overlay.setGeometry(self.rect())
            self._decor_overlay.raise_()

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 13, 13)
        painter.setClipPath(clip)
        tone_width = min(104.0, self.width() * 0.30)
        painter.setOpacity(0.14)
        draw_tone(painter, QRectF(self.width() - tone_width, 0, tone_width, 46),
                  profile='quiet', direction='right')
        painter.end()

    def show_activation(self, *, timeout_ms: int = ACTIVATION_NOTICE_MS) -> None:
        self._variant = 'activated'
        self.message_label.setText(tr('雪夜特刊已换上 · 12 月 20 日 – 30 日限定'))
        self._actions_container.setVisible(True)
        self._present(timeout_ms)

    def show_packaway(self, *, timeout_ms: int = PACKAWAY_NOTICE_MS) -> None:
        self._variant = 'packed_away'
        self.message_label.setText(tr('雪夜特刊已收起，明年见'))
        self._actions_container.setVisible(False)
        self._present(timeout_ms)

    def show_notice(self, variant: str, *, timeout_ms: int | None = None) -> None:
        if variant == 'activated':
            self.show_activation(timeout_ms=ACTIVATION_NOTICE_MS if timeout_ms is None else timeout_ms)
        elif variant == 'packed_away':
            self.show_packaway(timeout_ms=PACKAWAY_NOTICE_MS if timeout_ms is None else timeout_ms)

    def _present(self, timeout_ms: int) -> None:
        self.reposition()
        self.show()
        fade_in(self, 180)
        self.raise_()
        self._auto_timer.stop()
        if timeout_ms > 0:
            self._auto_timer.start(timeout_ms)

    def reposition(self) -> None:
        parent = self.parentWidget()
        if parent is None:
            self.adjustSize()
            return
        margin = 16
        max_w = 384 if self._variant == 'activated' else 320
        self.setFixedWidth(min(max_w, max(1, parent.width() - 2 * margin)))
        self.adjustSize()
        self.move(
            max(margin, parent.width() - self.width() - margin),
            max(margin, parent.height() - self.height() - margin),
        )

    def _on_ok_clicked(self) -> None:
        self.accepted.emit()
        self.dismiss()

    def _on_switch_back_clicked(self) -> None:
        self.switch_back_requested.emit()
        self.dismiss()

    def _on_auto_timeout(self) -> None:
        if self._variant == 'activated':
            self.accepted.emit()
        self.dismiss()

    def dismiss(self) -> None:
        self._auto_timer.stop()
        if self.graphicsEffect() is not None:
            self.setGraphicsEffect(None)
        if self.isVisible():
            self.hide()
        self.dismissed.emit()

    def hideEvent(self, event):
        self._auto_timer.stop()
        super().hideEvent(event)
