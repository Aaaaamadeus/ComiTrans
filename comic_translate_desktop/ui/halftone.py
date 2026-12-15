"""Crisp magazine screentone, generated as cached inline SVG."""
from __future__ import annotations

from functools import lru_cache
from math import ceil, hypot, sqrt

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QPainter, QPainterPath, QPixmap
from PySide6.QtSvg import QSvgRenderer

from .theme import PALETTES, theme

DOT_COLOR = PALETTES['light']['tone']
COMPACT_SPACING = 4.0
COMPACT_BREAKPOINT = 960
PROFILES = {
    'hero': ((4.8, 0.6), (7.0, 11.0)),
    'section': ((3.2, 0.6), (6.0, 10.0)),
    'quiet': ((2.0, 0.6), (8.0, 14.0)),
    'snow': ((3.4, 0.6), (6.0, 10.5)),
}


def _mix(start, end, amount):
    return start + (end - start) * amount


def _resolve_profile(profile: str | None, palette: dict | None = None) -> str:
    if profile is not None:
        return profile
    pal = theme() if palette is None else palette
    return 'snow' if pal.get('decor') == 'christmas' else 'section'


@lru_cache(maxsize=96)
def _halftone_svg_cached(width, height, compact, mask, profile, direction, dot_color):
    if width <= 0 or height <= 0:
        raise ValueError('网点区域必须具有正宽度和高度')
    if mask not in ('linear', 'radial') or direction not in ('left', 'right'):
        raise ValueError('无效的网点方向或遮罩')
    diameter, spacing = PROFILES[profile]
    diagonal = sqrt(2.0)
    extra = COMPACT_SPACING if compact else 0.0
    blend = 'normal' if profile == 'snow' else 'multiply'
    elements = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" aria-hidden="true" '
        f'style="mix-blend-mode: {blend}; pointer-events: none;">',
        f'<g fill="{dot_color}">',
    ]
    if profile == 'snow':
        # 45° 菱形点阵，从顶边向下收尖成「积雪檐」。
        y = max(diameter[0] * 0.5, spacing[0] / (2.0 * diagonal))
        row = 0
        while y < height:
            progress = min(1.0, max(0.0, y / height))
            pitch = _mix(*spacing, progress) + extra
            step_x = pitch * diagonal
            step_y = pitch / diagonal
            x = (0.75 if (row % 2) else 0.25) * step_x
            while x < width:
                fade = (
                    min(1.0, hypot((2.0 * x / width - 1.0) * 0.65, y / height))
                    if mask == 'radial'
                    else min(1.0, y / height)
                )
                radius = _mix(*diameter, fade) / 2.0
                if radius <= x <= width - radius and radius <= y <= height - radius:
                    cx = width - x if direction == 'right' else x
                    elements.append(f'<circle cx="{cx:.3f}" cy="{y:.3f}" r="{radius:.3f}"/>')
                x += step_x
            y += step_y
            row += 1
        elements.extend(('</g>', '</svg>'))
        return '\n'.join(elements).encode('utf-8')

    extent = (width + height) / diagonal
    # u、v 为旋转 45° 后的网格坐标；沿 u 轴逐行增加间距。
    u = spacing[0] / 2
    while u < extent:
        progress = u / extent
        pitch = _mix(*spacing, progress) + extra
        # 仅遍历当前斜行与 SVG 视口相交的部分。
        first_v = max(u - diagonal * width, -u)
        last_v = min(u, diagonal * height - u)
        v = ceil(first_v / pitch) * pitch
        while v <= last_v:
            x, y = (u - v) / diagonal, (u + v) / diagonal
            # Dense full-height edge, tapering through dot size rather than gray ink.
            fade = (min(1.0, hypot(2 * x / width - 1, 2 * y / height - 1))
                    if mask == 'radial' else min(1.0, .85 * x / width + .15 * y / height))
            radius = _mix(*diameter, fade) / 2
            inside = radius <= x <= width - radius and radius <= y <= height - radius
            if inside:
                if direction == 'right':
                    x = width - x
                elements.append(f'<circle cx="{x:.3f}" cy="{y:.3f}" r="{radius:.3f}"/>')
            v += pitch
        u += pitch
    elements.extend(('</g>', '</svg>'))
    return '\n'.join(elements).encode('utf-8')


def halftone_svg(width, height, compact=False, mask='linear', profile: str | None = None,
                 direction='left', dot_color: str | None = None):
    """45° grid, black ink (or snowy eave when profile='snow' / Christmas decor).

    The latest visual reference supersedes the earlier 8–15% opacity rule.
    right mirrors the composition so the dense edge meets the page boundary.
    """
    pal = theme()
    resolved_profile = _resolve_profile(profile, pal)
    if dot_color is None:
        resolved_color = pal['snow'] if resolved_profile == 'snow' else DOT_COLOR
    else:
        resolved_color = dot_color
    return _halftone_svg_cached(width, height, compact, mask, resolved_profile, direction, resolved_color)


@lru_cache(maxsize=96)
def _renderer(width, height, compact, mask, profile, direction, dot_color):
    # 由 GUI 线程调用，按尺寸缓存；日志追加不会重新构建 SVG。
    return QSvgRenderer(QByteArray(_halftone_svg_cached(width, height, compact, mask, profile, direction, dot_color)))


@lru_cache(maxsize=96)
def _tone_pixmap(width, height, dpr_tenth, compact, mask, profile, direction, dot_color):
    dpr = max(1.0, dpr_tenth / 10.0)
    pix = QPixmap(max(1, round(width * dpr)), max(1, round(height * dpr)))
    pix.fill(Qt.transparent)
    pix.setDevicePixelRatio(dpr)
    p = QPainter(pix)
    _renderer(width, height, compact, mask, profile, direction, dot_color).render(
        p, QRectF(0, 0, width, height)
    )
    p.end()
    return pix


def draw_tone(painter, bounds, *, compact=False, mask='linear', profile: str | None = None,
              direction='left', dot_color: str | None = None):
    if bounds.width() <= 0 or bounds.height() <= 0:
        return
    palette = theme()
    is_christmas = palette.get('decor') == 'christmas'
    resolved_profile = _resolve_profile(profile, palette)
    if dot_color is None:
        resolved_color = palette['snow'] if (resolved_profile == 'snow' or is_christmas) else palette['tone']
    else:
        resolved_color = dot_color
    w = max(1, round(bounds.width()))
    h = max(1, round(bounds.height()))
    dev = painter.device()
    dpr = dev.devicePixelRatioF() if dev is not None and hasattr(dev, 'devicePixelRatioF') else 1.0
    dpr_tenth = max(10, round(dpr * 10))
    pix = _tone_pixmap(w, h, dpr_tenth, compact, mask, resolved_profile, direction, resolved_color)
    painter.save()
    if resolved_profile == 'snow' or (is_christmas and resolved_color == palette['snow']):
        if palette['toneBlend'] == 'multiply':
            painter.setCompositionMode(QPainter.CompositionMode_Multiply)
        else:
            painter.setOpacity(max(palette['toneAlpha'], 0.36) if resolved_profile == 'snow' else palette['toneAlpha'])
    elif palette['toneBlend'] == 'multiply':
        # QWidget 中用 Qt 的对应混合模式实现 SVG 的 mix-blend-mode: multiply。
        painter.setCompositionMode(QPainter.CompositionMode_Multiply)
    else:
        painter.setOpacity(palette['toneAlpha'])
    painter.drawPixmap(bounds, pix, QRectF(0, 0, pix.width(), pix.height()))
    painter.restore()


def draw_corner_tones(painter, bounds, *, compact=False):
    """Small page-edge accents; keep the central reading area open."""
    if bounds.width() < 320 or bounds.height() < 150:
        return
    width = max(16, round(min(192, bounds.width() * .24) / 8) * 8)
    height = max(16, round(min(112, bounds.height() * .28) / 8) * 8)
    palette = theme()
    is_christmas = palette.get('decor') == 'christmas'
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing)
    if is_christmas:
        painter.setOpacity(0.75 if palette['toneBlend'] == 'multiply' else 1.0)
    else:
        painter.setOpacity(.3 if palette['toneBlend'] == 'multiply' else 1.0)
    corners = (
        (QRectF(bounds.left() + 8, bounds.top() + 8, width, height), 'left'),
        (QRectF(bounds.right() - width - 8, bounds.bottom() - height - 8, width, height), 'right'),
    )
    for corner, direction in corners:
        wedge = QPainterPath()
        wedge.moveTo(corner.topLeft() if direction == 'left' else corner.bottomRight())
        wedge.lineTo(corner.topRight())
        wedge.lineTo(corner.bottomLeft())
        wedge.closeSubpath()
        painter.save()
        painter.setClipPath(wedge, Qt.IntersectClip)
        draw_tone(
            painter,
            corner,
            compact=compact,
            profile='section',
            direction=direction,
            dot_color=palette['snow'] if is_christmas else None,
        )
        painter.restore()
    painter.restore()
