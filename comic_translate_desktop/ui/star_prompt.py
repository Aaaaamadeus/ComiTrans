"""A non-modal, idle-dismissed repository support prompt."""
from __future__ import annotations

from math import cos, pi, sin

from PySide6.QtCore import QEvent, QPointF, QRectF, QTimer, Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QPainter, QPainterPath, QPen, QPolygonF, QRadialGradient
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QToolButton, QVBoxLayout, QWidget
from shiboken6 import isValid

from ..i18n import tr
from . import theme as _theme_mod
from .halftone import draw_tone
from .manga_components import draw_snow_halftone
from .theme import apply_card_shadow, connect_theme_changed, set_themed_icon, set_themed_pixmap, theme, ui_font

from .motion import fade_in


REPOSITORY_URL = 'https://github.com/Aaaaamadeus/ComiTrans'
STAR_PROMPT_PROBABILITY = 0.15
STAR_PROMPT_IDLE_MS = 8000


def _five_point_star(center: QPointF, outer_r: float, inner_r: float) -> QPolygonF:
    points = []
    for idx in range(10):
        angle = -pi / 2.0 + idx * (pi / 5.0)
        radius = outer_r if idx % 2 == 0 else inner_r
        points.append(QPointF(center.x() + cos(angle) * radius, center.y() + sin(angle) * radius))
    return QPolygonF(points)


def _star_tree_bulb_colors(palette: dict | None = None) -> tuple[str, str, str]:
    pal = theme() if palette is None else palette
    helper = getattr(_theme_mod, 'festive_bulb_colors', None)
    if callable(helper):
        cycle = list(helper(pal))
        if len(cycle) >= 4:
            return (cycle[0], cycle[1], cycle[3])
    return (pal['accentLine'], pal['candle'], pal.get('ice', pal['snow']))


def draw_christmas_star_tree(painter: QPainter, bounds: QRectF, palette: dict | None = None) -> None:
    """Paint a candle-gold tree-top star above a line-art pine tree with 3 colored bulbs."""
    pal = theme() if palette is None else palette
    size = min(bounds.width(), bounds.height())
    if size <= 0:
        return
    left = bounds.center().x() - size * 0.5
    top = bounds.center().y() - size * 0.5
    cx = left + size * 0.5

    candle = QColor(pal['candle'])
    pine = QColor(pal['pine'])
    bulb_colors = _star_tree_bulb_colors(pal)

    painter.save()
    painter.setRenderHint(QPainter.Antialiasing, True)

    # Subtle radial glow behind the tree-top gold star.
    star_center = QPointF(cx, top + size * 0.19)
    glow_r = size * 0.28
    glow = QRadialGradient(star_center, glow_r)
    glow_inner = QColor(candle)
    glow_inner.setAlpha(64)
    glow_edge = QColor(candle)
    glow_edge.setAlpha(0)
    glow.setColorAt(0.0, glow_inner)
    glow.setColorAt(1.0, glow_edge)
    painter.setPen(Qt.NoPen)
    painter.setBrush(glow)
    painter.drawEllipse(star_center, glow_r, glow_r)

    # Tree-top 5-point candle-gold star.
    outer_r = size * 0.165
    painter.setBrush(candle)
    painter.drawPolygon(_five_point_star(star_center, outer_r, outer_r * 0.44))

    # Crisp two-tier line-art pine tree silhouette.
    stroke = max(1.35, size * 0.062)
    tree = QPainterPath(QPointF(cx, top + size * 0.30))
    tree.lineTo(QPointF(left + size * 0.27, top + size * 0.54))
    tree.lineTo(QPointF(left + size * 0.37, top + size * 0.54))
    tree.lineTo(QPointF(left + size * 0.19, top + size * 0.80))
    tree.lineTo(QPointF(left + size * 0.81, top + size * 0.80))
    tree.lineTo(QPointF(left + size * 0.63, top + size * 0.54))
    tree.lineTo(QPointF(left + size * 0.73, top + size * 0.54))
    tree.closeSubpath()
    painter.setPen(QPen(pine, stroke, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    painter.setBrush(Qt.NoBrush)
    painter.drawPath(tree)
    painter.drawLine(QPointF(cx, top + size * 0.80), QPointF(cx, top + size * 0.91))

    # Three tiny colored bulbs (accentLine, candle, ice/snow) on the pine branches.
    bulb_r = max(1.4, size * 0.065)
    bulb_positions = (
        QPointF(left + size * 0.45, top + size * 0.49),
        QPointF(left + size * 0.60, top + size * 0.66),
        QPointF(left + size * 0.37, top + size * 0.71),
    )
    painter.setPen(Qt.NoPen)
    for pos, token_color in zip(bulb_positions, bulb_colors):
        painter.setBrush(QColor(token_color))
        painter.drawEllipse(pos, bulb_r, bulb_r)

    painter.restore()


class _ChristmasStarTreeBadge(QWidget):
    """Christmas incarnation of the StarPrompt badge graphic."""

    def __init__(self, parent=None, *, size: int = 26):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setFocusPolicy(Qt.NoFocus)

    def paintEvent(self, event):
        painter = QPainter(self)
        draw_christmas_star_tree(painter, QRectF(self.rect()))
        painter.end()


class StarPrompt(QFrame):
    def __init__(self, parent, *, idle_timeout_ms=STAR_PROMPT_IDLE_MS):
        super().__init__(parent)
        self.setObjectName('starPrompt')
        self.setAccessibleName(tr('支持 ComiTrans 仓库'))
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setFocusPolicy(Qt.NoFocus)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 14, 14)
        layout.setSpacing(10)

        heading = QHBoxLayout()
        heading.setSpacing(10)
        badge = QFrame()
        badge.setObjectName('starBadge')
        badge.setFixedSize(30, 30)
        badge_layout = QHBoxLayout(badge)
        badge_layout.setContentsMargins(0, 0, 0, 0)
        badge_layout.setAlignment(Qt.AlignCenter)
        self._badge_icon = QLabel()
        self._badge_icon.setAlignment(Qt.AlignCenter)
        set_themed_pixmap(self._badge_icon, 'star', size=16)
        self._christmas_badge = _ChristmasStarTreeBadge(badge, size=26)
        badge_layout.addWidget(self._badge_icon)
        badge_layout.addWidget(self._christmas_badge)
        self._sync_badge_graphic()
        heading.addWidget(badge, 0, Qt.AlignTop)

        title_col = QVBoxLayout()
        title_col.setSpacing(3)
        title = QLabel(tr('喜欢这次翻译？'))
        title.setObjectName('starPromptTitle')
        title_col.addWidget(title)
        repo_tag = QLabel('GitHub · ComiTrans')
        repo_tag.setObjectName('starRepoTag')
        repo_tag.setFont(ui_font(11, mono=True))
        repo_tag.setFixedHeight(20)
        title_col.addWidget(repo_tag, 0, Qt.AlignLeft)
        heading.addLayout(title_col, 1)

        self.close_button = QToolButton()
        self.close_button.setObjectName('starCloseBtn')
        self.close_button.setAccessibleName(tr('关闭求 Star 提示'))
        self.close_button.setToolTip(tr('关闭'))
        self.close_button.setProperty('role', 'quiet')
        self.close_button.setFixedSize(26, 26)
        self.close_button.setCursor(Qt.PointingHandCursor)
        set_themed_icon(self.close_button, 'close', size=14)
        self.close_button.clicked.connect(self.dismiss)
        heading.addWidget(self.close_button, 0, Qt.AlignTop)
        layout.addLayout(heading)

        body = QLabel(tr('如果 ComiTrans 帮到了你，欢迎给仓库点个 Star，支持后续更新。'))
        body.setWordWrap(True)
        layout.addWidget(body)

        divider = QFrame()
        divider.setObjectName('hairlineRule')
        layout.addWidget(divider)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.star_button = QPushButton(tr('去 GitHub 点 Star ↗'))
        self.star_button.setProperty('role', 'primary')
        self.star_button.setCursor(Qt.PointingHandCursor)
        self.star_button.setAccessibleName(tr('打开 ComiTrans GitHub 仓库'))
        self.star_button.clicked.connect(self._open_repository)
        actions.addWidget(self.star_button)
        actions.addStretch(1)
        hint = QLabel(tr('8 秒无操作后自动收起'))
        hint.setProperty('muted', True)
        hint.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        actions.addWidget(hint)
        layout.addLayout(actions)

        apply_card_shadow(self, blur=20, y_offset=4)
        connect_theme_changed(self, self._on_theme_changed)

        self._idle_timer = QTimer(self)
        self._idle_timer.setSingleShot(True)
        self._idle_timer.setInterval(idle_timeout_ms)
        self._idle_timer.timeout.connect(self.dismiss)
        for widget in (self, *self.findChildren(QWidget)):
            widget.setMouseTracking(True)
            widget.installEventFilter(self)
        self.hide()

    def _sync_badge_graphic(self):
        is_christmas = theme().get('decor') == 'christmas'
        self._badge_icon.setVisible(not is_christmas)
        self._christmas_badge.setVisible(is_christmas)
        if is_christmas:
            self._christmas_badge.update()

    def _on_theme_changed(self, _mode):
        if not isValid(self):
            return
        self._sync_badge_graphic()
        apply_card_shadow(self, blur=20, y_offset=4)
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 13, 13)
        painter.setClipPath(clip)
        tone_width = min(116.0, self.width() * 0.34)
        tone_rect = QRectF(self.width() - tone_width, 0, tone_width, 54)
        if theme().get('decor') == 'christmas':
            draw_snow_halftone(painter, tone_rect, direction='right', opacity=0.65)
        else:
            painter.setOpacity(0.16)
            draw_tone(painter, tone_rect, profile='quiet', direction='right')
        painter.end()

    def show_prompt(self):
        self.reposition()
        self.show()
        fade_in(self, 180)
        self.raise_()
        self._idle_timer.start()

    def reposition(self):
        parent = self.parentWidget()
        margin = 16
        self.setFixedWidth(min(368, max(1, parent.width() - 2 * margin)))
        self.adjustSize()
        self.move(max(margin, parent.width() - self.width() - margin),
                  max(margin, parent.height() - self.height() - margin))

    def dismiss(self):
        self._idle_timer.stop()
        if self.graphicsEffect() is not None:
            self.setGraphicsEffect(None)
        self.hide()

    def _open_repository(self):
        QDesktopServices.openUrl(QUrl(REPOSITORY_URL))
        self.dismiss()

    def eventFilter(self, watched, event):
        if self.isVisible() and event.type() in (QEvent.MouseMove, QEvent.MouseButtonPress,
                                                QEvent.KeyPress, QEvent.Wheel, QEvent.FocusIn):
            self._idle_timer.start()
        return super().eventFilter(watched, event)

    def hideEvent(self, event):
        self._idle_timer.stop()
        super().hideEvent(event)
