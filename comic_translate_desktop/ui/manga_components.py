"""Reusable manga composition in Qt logical coordinates, without overlay input."""
from __future__ import annotations
from functools import lru_cache
import math
from ..i18n import tr

from PySide6.QtCore import QElapsedTimer, QEvent, QPointF, QRect, QRectF, QTimer, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPixmap, QPolygonF, QRadialGradient
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QLabel, QListWidget, QSizePolicy, QWidget
from shiboken6 import isValid

from . import halftone as _halftone
from . import theme as _theme_mod
from .theme import connect_theme_changed, decor_suppressed, skin_icon_path, theme, theme_name, ui_font
from .halftone import COMPACT_BREAKPOINT, draw_tone
from .motion import reduced_motion


@lru_cache(maxsize=32)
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


def _painter_dpr(painter: QPainter) -> float:
    dev = painter.device()
    if dev is not None and hasattr(dev, 'devicePixelRatioF'):
        return max(1.0, float(dev.devicePixelRatioF()))
    return 1.0


def _skin_bulb_colors(palette: dict | None = None) -> list[QColor]:
    pal = theme() if palette is None else palette
    helper = getattr(_theme_mod, 'festive_bulb_colors', None)
    if callable(helper):
        return [c if isinstance(c, QColor) else QColor(c) for c in helper(pal)]
    return [
        QColor(pal['accentLine']),
        QColor(pal['candle']),
        QColor(pal['pine']),
        QColor(pal.get('ice', pal['snow'])),
    ]


def draw_skin_svg(
    painter: QPainter,
    name: str,
    target: QRectF,
    *,
    angle_deg: float = 0.0,
    mirror_x: bool = False,
    opacity: float = 1.0,
) -> bool:
    """Render a multi-color skin SVG preserving aspect ratio inside target, or return False."""
    if target.width() <= 0 or target.height() <= 0:
        return False
    pal = theme()
    svg_path = skin_icon_path(name, mode=theme_name(), skin=pal.get('decor') or None, fallback=False)
    if svg_path is None:
        return False
    renderer = _cached_svg_renderer(str(svg_path))
    if not renderer.isValid():
        return False

    default_size = renderer.defaultSize()
    if default_size.isValid() and default_size.width() > 0 and default_size.height() > 0:
        aspect = default_size.width() / float(default_size.height())
        if target.width() / target.height() > aspect:
            draw_h = target.height()
            draw_w = draw_h * aspect
        else:
            draw_w = target.width()
            draw_h = draw_w / aspect
    else:
        draw_w, draw_h = target.width(), target.height()

    cx, cy = target.center().x(), target.center().y()
    dpr = _painter_dpr(painter)
    pix = _cached_svg_pixmap(str(svg_path), max(1, int(round(draw_w * dpr))), max(1, int(round(draw_h * dpr))))
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
    if opacity < 0.999:
        painter.setOpacity(painter.opacity() * max(0.0, min(1.0, float(opacity))))
    painter.translate(cx, cy)
    if mirror_x:
        painter.scale(-1.0, 1.0)
    if abs(angle_deg) > 0.01:
        painter.rotate(float(angle_deg))
    painter.drawPixmap(
        QRectF(-draw_w * 0.5, -draw_h * 0.5, draw_w, draw_h),
        pix,
        QRectF(0.0, 0.0, float(pix.width()), float(pix.height())),
    )
    painter.restore()
    return True


def draw_santa_hat(
    painter: QPainter,
    target: QRectF,
    *,
    angle_deg: float = 0.0,
    mirror_x: bool = False,
    opacity: float = 1.0,
) -> None:
    """Draw a festive Santa hat via skin SVG or token-colored QPainter fallback."""
    if target.width() <= 0 or target.height() <= 0:
        return
    if draw_skin_svg(painter, 'santa-hat', target, angle_deg=angle_deg, mirror_x=mirror_x, opacity=opacity):
        return

    pal = theme()
    size = min(target.width(), target.height())
    cx, cy = target.center().x(), target.center().y()
    accent = QColor(pal['accent'])
    fur = QColor(pal['accentInk'])
    outline = QColor(pal['ink'])

    painter.save()
    painter.setRenderHint(QPainter.Antialiasing, True)
    if opacity < 0.999:
        painter.setOpacity(painter.opacity() * max(0.0, min(1.0, float(opacity))))
    painter.translate(cx, cy)
    if mirror_x:
        painter.scale(-1.0, 1.0)
    if abs(angle_deg) > 0.01:
        painter.rotate(float(angle_deg))

    stroke_w = max(0.9, size * 0.07)
    hat = QPainterPath(QPointF(-size * 0.34, size * 0.16))
    hat.cubicTo(
        QPointF(-size * 0.28, -size * 0.24),
        QPointF(size * 0.02, -size * 0.36),
        QPointF(size * 0.34, -size * 0.04),
    )
    hat.lineTo(QPointF(size * 0.20, size * 0.02))
    hat.cubicTo(
        QPointF(size * 0.14, -size * 0.10),
        QPointF(size * 0.06, -size * 0.08),
        QPointF(size * 0.18, size * 0.16),
    )
    hat.closeSubpath()
    painter.setPen(QPen(outline, stroke_w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    painter.setBrush(accent)
    painter.drawPath(hat)

    # White fluffy brim and pom-pom
    painter.setBrush(fur)
    painter.drawRoundedRect(
        QRectF(-size * 0.38, size * 0.12, size * 0.62, size * 0.20),
        size * 0.10,
        size * 0.10,
    )
    painter.drawEllipse(QPointF(size * 0.34, size * 0.04), size * 0.11, size * 0.11)
    painter.restore()


def draw_snowflake_mark(
    painter: QPainter,
    center: QPointF,
    radius: float,
    color: QColor,
    *,
    angle_rad: float = 0.0,
) -> None:
    """Paint a crisp 6-point vector snowflake crystal centered at center."""
    if radius <= 0.5:
        return
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing, True)
    pen = QPen(color, max(0.9, radius * 0.24), Qt.SolidLine, Qt.RoundCap)
    painter.setPen(pen)
    painter.setBrush(Qt.NoBrush)
    cx, cy = center.x(), center.y()
    branch_start = radius * 0.54
    branch_len = radius * 0.34
    for arm in range(3):
        theta = angle_rad + arm * (math.pi / 3.0)
        dx = math.cos(theta) * radius
        dy = math.sin(theta) * radius
        painter.drawLine(QPointF(cx - dx, cy - dy), QPointF(cx + dx, cy + dy))
        if radius >= 2.8:
            for sign in (-1.0, 1.0):
                bx = cx + math.cos(theta) * branch_start * sign
                by = cy + math.sin(theta) * branch_start * sign
                for delta in (-0.65, 0.65):
                    tip = theta + delta
                    painter.drawLine(
                        QPointF(bx, by),
                        QPointF(bx + math.cos(tip) * branch_len * sign, by + math.sin(tip) * branch_len * sign),
                    )
    painter.restore()


def draw_christmas_tree_mini(
    painter: QPainter,
    target: QRectF,
    *,
    palette: dict | None = None,
    opacity: float = 1.0,
) -> None:
    """Paint a miniature Christmas tree via tree.svg or crisp token-colored fallback."""
    if target.width() <= 0 or target.height() <= 0:
        return
    if draw_skin_svg(painter, 'tree', target, opacity=opacity):
        return
    pal = theme() if palette is None else palette
    pine = QColor(pal['pine'])
    candle = QColor(pal['candle'])
    outline = QColor(pal['ink'])
    bulbs = _skin_bulb_colors(pal)

    cx = target.center().x()
    top = target.top()
    w = target.width()
    h = target.height()

    painter.save()
    painter.setRenderHint(QPainter.Antialiasing, True)
    if opacity < 0.999:
        painter.setOpacity(painter.opacity() * max(0.0, min(1.0, float(opacity))))
    painter.setPen(Qt.NoPen)
    painter.setBrush(candle)
    painter.drawRoundedRect(QRectF(cx - w * 0.08, top + h * 0.80, w * 0.16, h * 0.18), 1.0, 1.0)

    tree = QPolygonF([
        QPointF(cx, top + h * 0.16),
        QPointF(cx + w * 0.24, top + h * 0.44),
        QPointF(cx + w * 0.13, top + h * 0.44),
        QPointF(cx + w * 0.34, top + h * 0.64),
        QPointF(cx + w * 0.20, top + h * 0.64),
        QPointF(cx + w * 0.42, top + h * 0.84),
        QPointF(cx - w * 0.42, top + h * 0.84),
        QPointF(cx - w * 0.20, top + h * 0.64),
        QPointF(cx - w * 0.34, top + h * 0.64),
        QPointF(cx - w * 0.13, top + h * 0.44),
        QPointF(cx - w * 0.24, top + h * 0.44),
    ])
    painter.setPen(QPen(outline, max(0.85, w * 0.04), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    painter.setBrush(pine)
    painter.drawPolygon(tree)

    painter.setPen(Qt.NoPen)
    dot_r = max(1.1, w * 0.05)
    for idx, (ox, oy) in enumerate(((-0.08, 0.48), (0.12, 0.62), (-0.14, 0.74), (0.06, 0.75))):
        painter.setBrush(bulbs[idx % len(bulbs)])
        painter.drawEllipse(QPointF(cx + w * ox, top + h * oy), dot_r, dot_r)
    painter.setBrush(candle)
    painter.drawEllipse(QPointF(cx, top + h * 0.12), max(1.4, w * 0.07), max(1.4, w * 0.07))
    painter.restore()


def draw_gift_box_mini(
    painter: QPainter,
    target: QRectF,
    *,
    palette: dict | None = None,
) -> None:
    """Paint a wrapped crimson gift box with candle-gold ribbon and bow."""
    if target.width() <= 4 or target.height() <= 4:
        return
    pal = theme() if palette is None else palette
    accent = QColor(pal['accent'])
    candle = QColor(pal['candle'])
    outline = QColor(pal['ink'])
    highlight = QColor(pal['accentInk'])

    x, y, w, h = target.x(), target.y(), target.width(), target.height()
    lid_h = max(3.0, h * 0.26)
    body_rect = QRectF(x + w * 0.08, y + h * 0.30, w * 0.84, h * 0.68)
    lid_rect = QRectF(x + w * 0.03, y + h * 0.20, w * 0.94, lid_h)
    ribbon_w = max(2.2, w * 0.18)

    painter.save()
    painter.setRenderHint(QPainter.Antialiasing, True)
    stroke = QPen(outline, max(0.9, min(w, h) * 0.06), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)

    painter.setPen(stroke)
    painter.setBrush(accent)
    painter.drawRoundedRect(body_rect, 2.0, 2.0)

    # Vertical & horizontal gold satin ribbon bands
    painter.setPen(Qt.NoPen)
    painter.setBrush(candle)
    painter.drawRect(QRectF(body_rect.center().x() - ribbon_w * 0.5, body_rect.top(), ribbon_w, body_rect.height()))
    painter.drawRect(QRectF(body_rect.left(), body_rect.center().y() - ribbon_w * 0.38, body_rect.width(), ribbon_w * 0.76))

    # Box lid
    painter.setPen(stroke)
    painter.setBrush(accent)
    painter.drawRoundedRect(lid_rect, 1.8, 1.8)
    painter.setPen(Qt.NoPen)
    painter.setBrush(candle)
    painter.drawRect(QRectF(lid_rect.center().x() - ribbon_w * 0.5, lid_rect.top(), ribbon_w, lid_rect.height()))

    # Gold ribbon bow loops atop lid
    cx = lid_rect.center().x()
    by = lid_rect.top()
    painter.setPen(QPen(candle, max(1.3, w * 0.08), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    painter.setBrush(Qt.NoBrush)
    for sign in (-1.0, 1.0):
        loop = QPainterPath(QPointF(cx, by))
        loop.cubicTo(
            QPointF(cx + sign * w * 0.14, by - h * 0.24),
            QPointF(cx + sign * w * 0.34, by - h * 0.14),
            QPointF(cx + sign * w * 0.05, by),
        )
        painter.drawPath(loop)
    glint = QColor(highlight)
    glint.setAlpha(155)
    painter.setPen(Qt.NoPen)
    painter.setBrush(glint)
    painter.drawEllipse(QPointF(cx, by - 0.5), max(1.0, w * 0.06), max(1.0, w * 0.06))
    painter.restore()


def draw_sidebar_festive_vignette(
    painter: QPainter,
    rect: QRectF,
    *,
    palette: dict | None = None,
) -> None:
    """Paint a cozy miniature Christmas snowdrift scene inside empty sidebar footer space."""
    if rect.width() < 120 or rect.height() < 70:
        return
    pal = theme() if palette is None else palette
    dark = theme_name() == 'dark'
    snow = QColor(pal['snow'])
    ice = QColor(pal.get('ice', pal['snow']))
    paper = QColor(pal['paper'])
    candle = QColor(pal['candle'])

    x0 = rect.left() + 4.0
    w = rect.width() - 8.0
    bottom = rect.bottom() - 2.0
    scene_h = min(78.0, rect.height() - 4.0)
    top = bottom - scene_h

    painter.save()
    painter.setRenderHint(QPainter.Antialiasing, True)
    clip = QPainterPath()
    clip.addRoundedRect(QRectF(x0, top, w, scene_h + 2.0), 10.0, 10.0)
    painter.setClipPath(clip)

    # Soft ambient candle moon glow behind the trees (fades out cleanly before clip edge)
    glow_center = QPointF(x0 + w * 0.34, top + scene_h * 0.48)
    glow_rx = min(w * 0.34, scene_h * 0.62)
    glow_ry = scene_h * 0.42
    glow = QRadialGradient(glow_center, glow_ry)
    g0 = QColor(candle)
    g0.setAlpha(44 if dark else 26)
    g_mid = QColor(candle)
    g_mid.setAlpha(12 if dark else 7)
    g1 = QColor(candle)
    g1.setAlpha(0)
    glow.setColorAt(0.0, g0)
    glow.setColorAt(0.65, g_mid)
    glow.setColorAt(1.0, g1)
    painter.setPen(Qt.NoPen)
    painter.setBrush(glow)
    painter.drawEllipse(glow_center, glow_rx, glow_ry)

    # Back undulating snowdrift hill
    back_hill = QPainterPath(QPointF(x0 - 2.0, bottom + 2.0))
    back_hill.lineTo(QPointF(x0 - 2.0, bottom - scene_h * 0.30))
    back_hill.cubicTo(
        QPointF(x0 + w * 0.28, bottom - scene_h * 0.50),
        QPointF(x0 + w * 0.62, bottom - scene_h * 0.22),
        QPointF(x0 + w + 2.0, bottom - scene_h * 0.38),
    )
    back_hill.lineTo(QPointF(x0 + w + 2.0, bottom + 2.0))
    back_hill.closeSubpath()
    back_c = QColor(ice if dark else snow)
    back_c.setAlpha(42 if dark else 95)
    painter.setBrush(back_c)
    painter.drawPath(back_hill)

    # Front foreground snowdrift hill
    front_hill = QPainterPath(QPointF(x0 - 2.0, bottom + 2.0))
    front_hill.lineTo(QPointF(x0 - 2.0, bottom - scene_h * 0.20))
    front_hill.cubicTo(
        QPointF(x0 + w * 0.34, bottom - scene_h * 0.10),
        QPointF(x0 + w * 0.66, bottom - scene_h * 0.34),
        QPointF(x0 + w + 2.0, bottom - scene_h * 0.18),
    )
    front_hill.lineTo(QPointF(x0 + w + 2.0, bottom + 2.0))
    front_hill.closeSubpath()
    front_c = QColor(snow if dark else paper)
    front_c.setAlpha(34 if dark else 225)
    ridge_c = QColor(ice if dark else snow)
    ridge_c.setAlpha(115 if dark else 175)
    painter.setPen(QPen(ridge_c, 1.15))
    painter.setBrush(front_c)
    painter.drawPath(front_hill)

    # Two cozy Christmas trees nestled on the left-center hill
    big_tree_size = min(38.0, scene_h * 0.56)
    small_tree_size = big_tree_size * 0.72
    draw_christmas_tree_mini(
        painter,
        QRectF(x0 + w * 0.10, bottom - scene_h * 0.18 - big_tree_size, big_tree_size, big_tree_size),
        palette=pal,
    )
    draw_christmas_tree_mini(
        painter,
        QRectF(x0 + w * 0.10 + big_tree_size * 0.72, bottom - scene_h * 0.16 - small_tree_size, small_tree_size, small_tree_size),
        palette=pal,
    )

    # Wrapped crimson gift box with gold ribbon on the right drift
    gift_w = min(20.0, scene_h * 0.28)
    gift_h = gift_w * 0.90
    gift_x = x0 + w * 0.64
    gift_y = bottom - scene_h * 0.16 - gift_h
    draw_gift_box_mini(painter, QRectF(gift_x, gift_y, gift_w, gift_h), palette=pal)

    # Perched mini Santa hat resting jauntily beside the gift box / hill
    hat_size = min(19.0, scene_h * 0.27)
    draw_santa_hat(
        painter,
        QRectF(gift_x + gift_w * 0.56, gift_y - hat_size * 0.42, hat_size, hat_size),
        angle_deg=14.0,
    )

    # 3 crisp floating vector snowflakes in the winter sky
    flake_c = QColor(snow if dark else ice)
    flake_c.setAlpha(190 if dark else 175)
    for fx, fy, fr in (
        (0.08, 0.22, 3.6),
        (0.54, 0.18, 4.2),
        (0.88, 0.28, 3.2),
    ):
        draw_snowflake_mark(painter, QPointF(x0 + w * fx, top + scene_h * fy), fr, flake_c)

    # Tiny warm candle sparkle dot
    spark_c = QColor(candle)
    spark_c.setAlpha(190 if dark else 155)
    painter.setPen(QPen(spark_c, 1.0, Qt.SolidLine, Qt.RoundCap))
    sx, sy = x0 + w * 0.72, top + scene_h * 0.22
    painter.drawLine(QPointF(sx - 2.4, sy), QPointF(sx + 2.4, sy))
    painter.drawLine(QPointF(sx, sy - 2.4), QPointF(sx, sy + 2.4))
    painter.restore()


class FestiveBadgeIcon(QWidget):
    """Mouse-transparent SVG festive badge icon (e.g. Santa hat beside topbar status)."""

    def __init__(
        self,
        icon_name: str = 'santa-hat',
        *,
        size: int = 18,
        angle_deg: float = -10.0,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._icon_name = icon_name
        self._angle_deg = float(angle_deg)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setFocusPolicy(Qt.NoFocus)
        self.setFixedSize(size, size)

    def paintEvent(self, event) -> None:
        if theme().get('decor') != 'christmas' or decor_suppressed(self):
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        target = QRectF(1.0, 1.0, max(1.0, self.width() - 2.0), max(1.0, self.height() - 2.0))
        if self._icon_name == 'santa-hat':
            draw_santa_hat(p, target, angle_deg=self._angle_deg)
        else:
            draw_skin_svg(p, self._icon_name, target, angle_deg=self._angle_deg)
        p.end()


class FestiveListOverlay(QWidget):
    """Mouse-transparent Christmas overlay for sidebar QListWidgets.

    Paints a perched Santa hat on the selected item card and a cozy miniature
    holiday vignette in the lower empty space whenever >= 72px vertical room exists.
    """

    MIN_VIGNETTE_SPACE = 72

    def __init__(self, lst: QListWidget, *, hat_corner: str = 'top-left') -> None:
        vp = lst.viewport()
        super().__init__(vp)
        self._list = lst
        self._vp = vp
        self._hat_corner = hat_corner
        self._vignette_cache_key: tuple | None = None
        self._vignette_cache_pix: QPixmap | None = None
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setFocusPolicy(Qt.NoFocus)
        self.setGeometry(vp.rect())
        vp.installEventFilter(self)

        lst.currentRowChanged.connect(self._schedule_refresh)
        lst.itemSelectionChanged.connect(self._schedule_refresh)
        if lst.verticalScrollBar() is not None:
            lst.verticalScrollBar().valueChanged.connect(self._schedule_refresh)
        model = lst.model()
        if model is not None:
            model.rowsInserted.connect(self._schedule_refresh)
            model.rowsRemoved.connect(self._schedule_refresh)
            model.modelReset.connect(self._schedule_refresh)
            model.layoutChanged.connect(self._schedule_refresh)
        connect_theme_changed(self, self._schedule_refresh)
        self.show()
        self.raise_()

    def _schedule_refresh(self, *_args) -> None:
        if not isValid(self) or not isValid(self._vp):
            return
        if self.geometry() != self._vp.rect():
            self.setGeometry(self._vp.rect())
        self.raise_()
        self.update()

    def eventFilter(self, watched, event) -> bool:
        if watched is self._vp and isValid(self) and isValid(self._vp):
            if event.type() in (QEvent.Resize, QEvent.Show, QEvent.LayoutRequest):
                self.setGeometry(self._vp.rect())
                self.raise_()
                self.update()
        return super().eventFilter(watched, event)

    def vignette_rect(self) -> QRectF | None:
        """Return the footer vignette rect when >= MIN_VIGNETTE_SPACE vertical empty space exists."""
        if not isValid(self._list) or self.width() < 120:
            return None
        content_bottom = 0
        for idx in range(self._list.count()):
            item = self._list.item(idx)
            if item is None or item.isHidden():
                continue
            r = self._list.visualItemRect(item)
            if r.isValid() and not r.isEmpty():
                content_bottom = max(content_bottom, r.bottom() + 1)
        empty_top = content_bottom + 6 if content_bottom > 0 else 0
        empty_h = self.height() - empty_top
        if empty_h < self.MIN_VIGNETTE_SPACE:
            return None
        vignette_h = min(84.0, float(empty_h))
        return QRectF(0.0, float(self.height()) - vignette_h, float(self.width()), vignette_h)

    def selected_hat_rect(self) -> QRectF | None:
        """Return the perched Santa hat rect on the active selected item, or None."""
        if not isValid(self._list):
            return None
        item = self._list.currentItem()
        if item is None or not item.isSelected():
            selected = self._list.selectedItems()
            item = selected[-1] if selected else None
        if item is None:
            return None
        r = QRectF(self._list.visualItemRect(item))
        if not r.isValid() or r.isEmpty() or not r.intersects(QRectF(self.rect())):
            return None
        hat_size = 15.0 if self._hat_corner == 'top-left' else 16.0
        if self._hat_corner == 'top-right':
            return QRectF(r.right() - hat_size - 4.0, r.top() + 2.0, hat_size, hat_size)
        return QRectF(r.left() + 6.0, r.top() + 2.0, hat_size, hat_size)

    def _ensure_vignette_cache(self, w_int: int, h_int: int, dpr: float, pal: dict) -> QPixmap:
        key = (w_int, h_int, max(10, int(round(dpr * 10.0))), theme_name(), pal.get('decor'))
        if self._vignette_cache_key == key and self._vignette_cache_pix is not None and not self._vignette_cache_pix.isNull():
            return self._vignette_cache_pix
        pix = QPixmap(max(1, int(round(w_int * dpr))), max(1, int(round(h_int * dpr))))
        pix.fill(Qt.transparent)
        pix.setDevicePixelRatio(dpr)
        p = QPainter(pix)
        p.setRenderHint(QPainter.Antialiasing, True)
        draw_sidebar_festive_vignette(p, QRectF(0.0, 0.0, float(w_int), float(h_int)), palette=pal)
        p.end()
        self._vignette_cache_key = key
        self._vignette_cache_pix = pix
        return pix

    def paintEvent(self, event) -> None:
        if theme().get('decor') != 'christmas' or decor_suppressed(self):
            return
        if not isValid(self._list):
            return
        dirty = event.rect()
        pal = theme()
        v_rect = self.vignette_rect()
        hat_rect = self.selected_hat_rect()
        draw_v = v_rect is not None and dirty.intersects(v_rect.toAlignedRect())
        draw_h = hat_rect is not None and dirty.intersects(hat_rect.toAlignedRect().adjusted(-2, -2, 2, 2))
        if not draw_v and not draw_h:
            return

        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)

        # 1. Cozy lower holiday vignette when ample empty space exists (cached!)
        if draw_v and v_rect is not None:
            dpr = _painter_dpr(p)
            w_int = max(1, int(round(v_rect.width())))
            h_int = max(1, int(round(v_rect.height())))
            pix = self._ensure_vignette_cache(w_int, h_int, dpr, pal)
            p.drawPixmap(v_rect.topLeft(), pix)

        # 2. Perched Santa hat on the selected item card
        if draw_h and hat_rect is not None:
            angle = 12.0 if self._hat_corner == 'top-right' else -12.0
            draw_santa_hat(p, hat_rect, angle_deg=angle)
        p.end()


def attach_festive_list_overlay(lst: QListWidget, *, hat_corner: str = 'top-left') -> FestiveListOverlay:
    """Attach (or return existing) FestiveListOverlay on a sidebar QListWidget."""
    existing = getattr(lst, '_festive_list_overlay', None)
    if existing is not None and isValid(existing):
        return existing
    overlay = FestiveListOverlay(lst, hat_corner=hat_corner)
    lst._festive_list_overlay = overlay
    return overlay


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
            dpr = _painter_dpr(painter)
            pix = _cached_svg_pixmap(
                str(svg_path),
                max(1, int(round(target.width() * dpr))),
                max(1, int(round(target.height() * dpr))),
            )
            painter.save()
            painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
            painter.drawPixmap(target, pix, QRectF(0.0, 0.0, float(pix.width()), float(pix.height())))
            painter.restore()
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


_HEADING_COMPANION_ICONS = ('santa-hat', 'bauble-bubble', 'star', 'snowflake')


def _heading_companion_icon(title: str) -> str:
    """Deterministically pick a playful Christmas mini-icon for a PanelHeading title."""
    text = str(title or '').strip()
    lower = text.lower()
    if any(tok in lower for tok in ('队列', 'queue', 'キュー')):
        return 'santa-hat'
    if any(tok in lower for tok in ('结果', '预览', 'preview', 'result', '結果', 'プレビュー')):
        return 'bauble-bubble'
    if any(tok in lower for tok in ('日志', 'log', 'ログ')):
        return 'snowflake'
    if any(tok in lower for tok in ('页面', '文本', '气泡', '文字', 'page', 'text', 'ページ')):
        return 'star'
    checksum = sum((idx + 1) * ord(ch) for idx, ch in enumerate(text))
    return _HEADING_COMPANION_ICONS[checksum % len(_HEADING_COMPANION_ICONS)]


class PanelHeading(QWidget):
    """Open editorial heading; hierarchy comes from type and breathing room."""
    def __init__(self, number, title, parent=None, *, sidebar=False):
        super().__init__(parent)
        self.sidebar = sidebar
        self._raw_title = str(title or '')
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

    def festive_companion_icon(self) -> str:
        """Return the deterministic Christmas companion icon name for this section."""
        return _heading_companion_icon(self._raw_title or self._title.text())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        top = 2 if self.sidebar else 0
        has_num = bool(self._number.text())
        start_x = 32 if has_num else 0
        self._number.setGeometry(0, top + 3, 24 if has_num else 0, 26)
        avail = max(0, self.width() - start_x)
        title_w = min(avail, self._title.sizeHint().width() + 5)
        self._title.setGeometry(start_x, top, title_w, 30)

    def paintEvent(self, event):
        pal = theme()
        if pal.get('decor') != 'christmas' or decor_suppressed(self):
            # Headings stay clean and legible without background screentone clutter.
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        compact = self.window().width() < COMPACT_BREAKPOINT
        holly_size = 20.0 if self.sidebar else 19.0
        holly_x = float(self._title.x() + self._title.width() + 4)
        holly_y = (h - holly_size) / 2.0
        strip_start = holly_x
        if holly_x + holly_size <= w - 2:
            draw_holly_sprig(p, QRectF(holly_x, holly_y, holly_size, holly_size))
            strip_start = holly_x + holly_size + 4.0

            comp_name = self.festive_companion_icon()
            comp_size = 16.0
            comp_x = strip_start
            comp_y = (h - comp_size) / 2.0
            if comp_x + comp_size <= w - 4:
                comp_rect = QRectF(comp_x, comp_y, comp_size, comp_size)
                if comp_name == 'santa-hat':
                    draw_santa_hat(p, comp_rect, angle_deg=-10.0)
                elif not draw_skin_svg(p, comp_name, comp_rect):
                    if comp_name == 'snowflake':
                        draw_snowflake_mark(
                            p,
                            comp_rect.center(),
                            comp_size * 0.36,
                            QColor(pal.get('ice', pal['snow'])),
                        )
                    else:
                        p.setPen(Qt.NoPen)
                        p.setBrush(QColor(pal['candle']))
                        p.drawEllipse(comp_rect.center(), comp_size * 0.28, comp_size * 0.28)
                strip_start = comp_x + comp_size + 6.0
            else:
                strip_start = holly_x + holly_size + 6.0

        tone_width = min(72 if self.sidebar else 120, max(0, int(w - strip_start - 6)))
        if tone_width > 20:
            draw_snow_halftone(
                p,
                QRectF(w - tone_width, 0, tone_width, h - 2),
                compact=compact,
                direction='right',
                opacity=0.90 if theme_name() == 'light' else 0.80,
            )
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
