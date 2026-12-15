"""Small monochrome icons for the canvas tool rail."""

from functools import lru_cache

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer


_PATHS = {
    'text': 'M5 6h14M12 6v13m-4 0h8M5 6v3m14-3v3',
    'repair-brush': 'M15 4l5 5-7 7-5-5 7-7ZM8 11c-3 0-4 2-4 5 0 1-1 3-2 3 4 2 9 1 11-3M19 3v2m1-1h2',
    'paint': 'M16 3l5 5-8 8-5-5 8-8ZM8 11c-3 0-4 2-4 5 0 2-1 3-2 4 4 1 9 0 11-4',
    'rectangle': 'M4 9V4h5m6 0h5v5m0 6v5h-5m-6 0H4v-5M11 4h2m7 7v2m-9 7h2m-9-9v2',
    'wand': 'M5 19l-2-2L15 5l2 2L5 19Zm7-11 2 2M19 2v4m-2-2h4M20 12v4m-2-2h4M7 3v4M5 5h4',
    'lasso': 'M7 15c-3-1-4-4-3-7 2-4 7-5 12-3 4 1 6 4 4 7-2 3-5 3-9 3M7 15c1-2 4-3 5-1 1 2-2 5-5 5-2 0-3-2 0-4Zm0 4c1 2 4 3 6 2',
    'clear-selection': 'M4 8V4h4m8 0h4v4m0 8v4h-4m-8 0H4v-4m4-8 8 8m0-8-8 8',
    'halftone': 'M5 5h.1M12 5h.1M19 5h.1M5 12h.1M12 12h.1M19 12h.1M5 19h.1M12 19h.1M19 19h.1',
    'bubble': 'M20 12a8 8 0 0 1-11 7l-5 2 1-5a8 8 0 1 1 15-4ZM8 11h8m-8 4h4',
    'repair': 'M4 14l10-10a3 3 0 0 1 4 0l2 2a3 3 0 0 1 0 4L10 20a3 3 0 0 1-4 0l-2-2a3 3 0 0 1 0-4ZM8 10l6 6m-4-8 6 6',
    'undo': 'M9 6l-5 5 5 5m-5-5h9a5 5 0 0 1 0 10',
    'redo': 'M15 6l5 5-5 5m5-5h-9a5 5 0 0 0 0 10',
    'more': 'M5 12h.1M12 12h.1M19 12h.1',
    'zoom': 'M16 10a6 6 0 1 1-12 0 6 6 0 0 1 12 0Zm-2 4 6 6M7 10h6m-3-3v6',
    'fonts': 'M4 17l5-11 5 11m-8-3h6m4-2h5m-5 4h5m-5-8h5',
    'format-painter': 'M4 5h13v5H4zM17 7.5h3v4l-7 2V16m-2 0h4v5h-4z',
    'format-options': 'M4 7h16M4 12h16M4 17h16M9 5v4M15 10v4M10 15v4',
}


@lru_cache(maxsize=64)
def retouch_icon(name, ink, disabled):
    icon = QIcon()
    stroke = 3 if name in {'halftone', 'more'} else 1.65
    for mode, color in ((QIcon.Normal, ink), (QIcon.Disabled, disabled)):
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
               f'<path d="{_PATHS[name]}" fill="none" stroke="{color}" '
               f'stroke-width="{stroke}" stroke-linecap="round" stroke-linejoin="round"/>'
               '</svg>')
        renderer = QSvgRenderer(QByteArray(svg.encode('ascii')))
        for density in (1, 2):
            size = 20 * density
            pixmap = QPixmap(size, size)
            pixmap.fill(Qt.transparent)
            painter = QPainter(pixmap)
            renderer.render(painter, QRectF(0, 0, size, size))
            painter.end()
            pixmap.setDevicePixelRatio(density)
            icon.addPixmap(pixmap, mode)
    return icon
