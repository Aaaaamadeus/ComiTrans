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
    set_skin,
    skin_icon_path,
    theme,
    theme_changed,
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


@lru_cache(maxsize=8)
def _cached_svg_renderer(path_str: str) -> QSvgRenderer:
    return QSvgRenderer(path_str)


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

        apply_card_shadow(self, blur=20, y_offset=4)
        theme_changed.changed.connect(self._on_theme_changed)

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
        self.update()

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
