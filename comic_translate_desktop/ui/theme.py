"""Shared monochrome tokens and optional festive skins; UI fonts never enter the typesetter config."""
from __future__ import annotations
from functools import lru_cache
from pathlib import Path
from weakref import WeakMethod, ref as weakref
from PySide6.QtCore import QObject, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontDatabase, QFontInfo, QIcon, QPalette
from PySide6.QtWidgets import QApplication, QGraphicsDropShadowEffect
from shiboken6 import isValid
from ..config import AI_ROOT, ICON_PATH
from ..i18n import ui_language

SPACING = (4, 8, 12, 16, 24, 32)
MONO_FAMILIES = ['JetBrains Mono', 'Cascadia Mono', 'Sarasa Mono SC', 'Consolas']
UI_FAMILIES = ['Source Han Sans SC', '思源黑体 CN', 'Noto Sans CJK SC', 'Microsoft YaHei UI', 'Microsoft YaHei']
JP_FAMILIES = ['Source Han Sans JP', 'Noto Sans CJK JP', 'Yu Gothic', 'Meiryo']
# Shipped with the app; registered only when the OS has no usable CJK UI face.
UI_FALLBACK_FONT = 'CN/SourceHanSansSC-Medium-2.otf'
# A UI label may only resolve to these; screenshot review scripts assert it.
UI_FONT_ALLOWLIST = frozenset(UI_FAMILIES + JP_FAMILIES)

PALETTES = {
    'light': dict(
        paper='#FFFFFF', workspace='#F8F8F8', muted='#EFEFEF', elevated='#FFFFFF',
        ink='#171717', black='#000000', secondary='#595959', disabled='#777777',
        placeholder='#767676', logInfo='#595959', logWarn='#B45309', logError='#C81E1E',
        rule='#DEDEDE', ruleStrong='#868686', canvas='#F3F3F3', pageEdge='#DEDEDE',
        guide='#2C6E96', guideHalo='#FFFFFF', tone='#111111', toneAlpha=0.12, toneBlend='multiply',
        scrollHandle='#B8B8B8', focusRing='#171717', iconDir='icons'),
    'dark': dict(
        paper='#17181B', workspace='#111214', muted='#24262B', elevated='#1E2024',
        ink='#EDEDEF', black='#FFFFFF', secondary='#A3A5AC', disabled='#6C6F76',
        placeholder='#8A8D96', logInfo='#9A9DA6', logWarn='#F59E0B', logError='#F87171',
        rule='#34373D', ruleStrong='#7C818B', canvas='#0B0C0E', pageEdge='#3A3E45',
        guide='#2C6E96', guideHalo='#0B0C0E', tone='#FFFFFF', toneAlpha=0.10, toneBlend='source',
        scrollHandle='#4A4E57', focusRing='#EDEDEF', iconDir='icons/dark'),
}
# Base extra tokens match monochrome defaults so base stylesheets have zero visual regression.
BASE_EXTRA = {
    'light': dict(
        accent='#171717', accentInk='#FFFFFF', accentHover='#000000', accentLine='#171717',
        pine='#171717', candle='#171717', ice='#171717', snow='#111111', decor='',
        topBarBg='#FFFFFF', primaryBg='#171717', checkIconDir='icons',
    ),
    'dark': dict(
        accent='#EDEDEF', accentInk='#17181B', accentHover='#FFFFFF', accentLine='#EDEDEF',
        pine='#EDEDEF', candle='#EDEDEF', ice='#EDEDEF', snow='#FFFFFF', decor='',
        topBarBg='#17181B', primaryBg='#EDEDEF', checkIconDir='icons/dark',
    ),
}
SKINS = {
    'christmas': {
        'light': dict(
            paper='#FFFDF9', workspace='#F6F1E8', muted='#EFE7DA', elevated='#FFFFFF',
            ink='#2A1F1A', black='#2A1F1A', secondary='#6A5B50', disabled='#8C7F75',
            rule='#E8DFD1', ruleStrong='#9A8A7C', canvas='#EDEDED', pageEdge='#E8DFD1',
            guide='#2C6E96', guideHalo='#FFFFFF', scrollHandle='#C4B8AA', focusRing='#2A1F1A',
            accent='#C21F32', accentInk='#FFFFFF', accentHover='#9B1626', accentLine='#C21F32',
            pine='#1E6B47', candle='#9A6B12', ice='#5B9BC0', snow='#C9D6E2', decor='christmas',
            topBarBg='#FFFDF9',
            primaryBg='qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #C92337, stop:1 #B81C2E)',
            checkIconDir='icons',
        ),
        'dark': dict(
            paper='#132036', workspace='#0B1528', muted='#1C2C47', elevated='#18284A',
            ink='#F5EFE3', black='#F5EFE3', secondary='#B3BCCB', disabled='#717D91',
            rule='#25365A', ruleStrong='#7D8AA0', canvas='#0E0F12', pageEdge='#25365A',
            guide='#2C6E96', guideHalo='#0E0F12', scrollHandle='#3A4F73', focusRing='#F5EFE3',
            accent='#D62F3D', accentInk='#FFFFFF', accentHover='#B82533', accentLine='#F0525C',
            pine='#4DB37A', candle='#F4C35A', ice='#7EC8E3', snow='#FFFFFF', decor='christmas',
            topBarBg='qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #15243D, stop:1 #0E192E)',
            primaryBg='qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #DC3543, stop:1 #CC2A37)',
            checkIconDir='icons',
        ),
    },
}
COLORS = PALETTES['light']

_UNSET = object()
_theme_mode = 'light'
_theme_request = 'light'
_skin = ''
_theme_watched = False


class _ThemeHub(QObject):
    changed = Signal(str)
    skin_changed = Signal(str)


theme_changed = _ThemeHub()


def normalize_skin(skin) -> str:
    if skin is None:
        return ''
    key = str(skin).strip().lower()
    if not key or key in ('none', 'default', 'off'):
        return ''
    return key if key in SKINS else ''


def active_skin() -> str:
    return _skin


def set_skin(skin, app=None) -> str:
    """Activate or clear a skin overlay; refreshes the live app when running."""
    global _skin
    normalized = normalize_skin(skin)
    target_app = app if app is not None else QApplication.instance()
    if target_app is not None:
        apply_theme(target_app, _theme_request, skin=normalized)
        return _skin
    _skin = normalized
    return _skin


def connect_theme_changed(owner, callback):
    """Connect a theme-change callback without keeping a destroyed QObject alive."""
    owner_ref = weakref(owner)
    slot_ref = (
        WeakMethod(callback)
        if getattr(callback, '__self__', None) is owner
        else None
    )

    def _disconnect(*_args):
        try:
            theme_changed.changed.disconnect(_dispatch)
        except (RuntimeError, TypeError):
            pass

    def _dispatch(mode):
        target = owner_ref()
        if target is None or not isValid(target):
            _disconnect()
            return
        fn = slot_ref() if slot_ref is not None else callback
        if fn is None:
            _disconnect()
            return
        fn(mode)

    theme_changed.changed.connect(_dispatch)
    owner.destroyed.connect(_disconnect)
    return _disconnect


def theme_name():
    return _theme_mode


def theme():
    base = {**PALETTES[_theme_mode], **BASE_EXTRA[_theme_mode]}
    if _skin and _skin in SKINS and _theme_mode in SKINS[_skin]:
        return {**base, **SKINS[_skin][_theme_mode]}
    return base


def color(name):
    return theme()[name]


def festive_bulb_colors(palette=None) -> list[str]:
    """Return the 4 festive string-light bulb colors from tokens: red, gold, pine, ice."""
    p = palette or theme()
    fallback = p.get('ink', '#171717')
    return [
        p.get('accentLine', fallback),
        p.get('candle', fallback),
        p.get('pine', fallback),
        p.get('ice', p.get('snow', fallback)),
    ]


def decor_suppressed(widget) -> bool:
    """Return True when widget or any ancestor opts out of festive decorations (e.g. Diagnosis page)."""
    cur = widget
    while cur is not None and isValid(cur):
        if bool(cur.property('no_festive_decor')):
            return True
        cur = cur.parentWidget()
    return False


def _ui_families(available):
    # A bundled display-only Heavy face must not become the body-text fallback.
    return [name for name in UI_FAMILIES if name in available and
            QFontDatabase.styles(name) != ['Heavy']]


def _register_ui_fallback():
    """Never let the handwritten log face become the interface font.

    Without an OS CJK sans (headless screenshots, stripped Windows installs),
    Qt picks any registered font that has the glyphs - in this app that is the
    bundled handwriting face, which is only meant for log lines.
    """
    return _bundled_font_families(UI_FALLBACK_FONT)


def resolved_ui_font_family(size=14):
    return QFontInfo(ui_font(size)).family()


def ui_font(size=14, weight=QFont.Normal, *, mono=False, japanese=False):
    available = set(QFontDatabase.families())
    preferred_ui = _ui_families(available)
    if not preferred_ui:
        _register_ui_fallback()
        available = set(QFontDatabase.families())
        preferred_ui = _ui_families(available)
    preferred = ((MONO_FAMILIES if mono else [])
                 + (JP_FAMILIES if japanese or ui_language() == 'ja' else [])
                 + (preferred_ui or UI_FAMILIES))
    families = [name for name in preferred if name in available and
                QFontDatabase.styles(name) != ['Heavy']]
    font = QFont()
    if families:
        font.setFamilies(families)
    font.setPixelSize(size)
    font.setWeight(weight)
    return font


@lru_cache(maxsize=8)
def _bundled_font_families(relative_path, *, ui_asset=False):
    # Register on the GUI thread once; use Qt's actual family names, not filenames.
    root = ICON_PATH.parent / 'ui' / 'fonts' if ui_asset else AI_ROOT / 'font_file'
    path = root / relative_path
    font_id = QFontDatabase.addApplicationFont(str(path))
    return tuple(QFontDatabase.applicationFontFamilies(font_id)) if font_id >= 0 else ()


def log_font(size=13):
    """Explicit monospace + clean CJK sans stack for logs; never falls back to brand or handwriting faces."""
    return ui_font(size, mono=True)


def brand_font(size=48):
    """Use the supplied Skribble face without synthetic bold or italic styling."""
    font = ui_font(size)
    families = list(_bundled_font_families('Skribble.ttf', ui_asset=True))
    if families:
        font.setFamilies(families + font.families())
    return font


def display_font(size, *, italic=False):
    font = ui_font(size, QFont.Black)
    families = list(_bundled_font_families('CN/SourceHanSansSC-Heavy-2.otf'))
    if families:
        font.setFamilies(families + font.families())
        font.setStyleName('Heavy')
    font.setItalic(italic)
    return font


def resolve_theme(mode, app=None):
    if mode in PALETTES:
        return mode
    if mode == 'auto' and app is not None:
        try:
            scheme = app.styleHints().colorScheme()
            return 'dark' if scheme == Qt.ColorScheme.Dark else 'light'
        except Exception:
            return 'light'
    return 'light'


def build_stylesheet(palette=None):
    if palette is None:
        resolved = theme()
    else:
        inferred = 'dark' if palette.get('iconDir') == 'icons/dark' else 'light'
        resolved = {**PALETTES[inferred], **BASE_EXTRA[inferred], **palette}
    sheet = APP_STYLESHEET_TEMPLATE
    # Longest first: "@ruleStrong" must not be eaten by "@rule".
    for token in sorted(resolved, key=len, reverse=True):
        sheet = sheet.replace(f'@{token}', str(resolved[token]))
    ui_root = ICON_PATH.parent / 'ui'
    check_icons = (ui_root / resolved.get('checkIconDir', resolved['iconDir'])).as_posix()
    sheet = sheet.replace('@checkIcons', check_icons)
    icons = (ui_root / resolved['iconDir']).as_posix()
    return sheet.replace('@icons', icons)


def apply_palette(app, palette=None):
    palette = palette or theme()
    qt_palette = QPalette()
    roles = {
        QPalette.Window: 'workspace', QPalette.WindowText: 'ink', QPalette.Base: 'paper',
        QPalette.AlternateBase: 'workspace', QPalette.Text: 'ink', QPalette.Button: 'paper',
        QPalette.ButtonText: 'ink', QPalette.Highlight: 'ink', QPalette.HighlightedText: 'paper',
        QPalette.ToolTipBase: 'elevated', QPalette.ToolTipText: 'ink', QPalette.Link: 'ink',
        QPalette.LinkVisited: 'secondary', QPalette.Light: 'paper', QPalette.Midlight: 'muted',
        QPalette.Mid: 'rule', QPalette.Dark: 'secondary', QPalette.Shadow: 'black',
        QPalette.PlaceholderText: 'placeholder',
    }
    for role, token in roles.items():
        qt_palette.setColor(role, QColor(palette[token]))
    for role in (QPalette.Text, QPalette.WindowText, QPalette.ButtonText):
        qt_palette.setColor(QPalette.Disabled, role, QColor(palette['disabled']))
    app.setPalette(qt_palette)


def apply_theme(app, mode='light', skin=_UNSET):
    """Switch the whole app between the paper and night palettes (and optional skin) at runtime."""
    global _theme_mode, _theme_request, _skin, _theme_watched
    if app is None:
        return _theme_mode
    _theme_request = mode if mode in ('auto', 'light', 'dark') else 'light'
    resolved = resolve_theme(mode, app)
    next_skin = _skin if skin is _UNSET else normalize_skin(skin)
    mode_changed = resolved != _theme_mode
    skin_changed = next_skin != _skin
    changed = mode_changed or skin_changed
    _theme_mode = resolved
    _skin = next_skin
    sheet = build_stylesheet()
    if changed or app.styleSheet() != sheet:
        apply_palette(app)
        app.setStyleSheet(sheet)
    from .motion import install_material_motion
    install_material_motion(app)
    if not _theme_watched:
        _theme_watched = True
        try:
            app.styleHints().colorSchemeChanged.connect(
                lambda *_: apply_theme(app, 'auto') if _theme_request == 'auto' else None)
        except Exception:
            pass
    if changed:
        for widget in app.allWidgets():
            widget.update()
        theme_changed.changed.emit(resolved)
        if skin_changed:
            theme_changed.skin_changed.emit(next_skin)
    return resolved


def install_ui_font(app):
    font = ui_font()
    app.setFont(font)
    apply_palette(app)
    app.setStyleSheet(build_stylesheet())
    from .motion import install_material_motion
    install_material_motion(app)
    return font.family()


def refresh_style(widget):
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()


_icon_buttons = []


def skin_asset_root(skin=None) -> Path | None:
    """Return the root directory for an active or explicitly named skin."""
    skin_key = _skin if skin is None else normalize_skin(skin)
    if not skin_key:
        return None
    return ICON_PATH.parent / 'ui' / 'skins' / skin_key


def skin_asset_path(*parts, skin=None) -> Path | None:
    """Resolve an existing file under assets/ui/skins/<skin>/..., or None if absent."""
    root = skin_asset_root(skin)
    if root is None:
        return None
    candidate = root.joinpath(*parts)
    return candidate if candidate.is_file() else None


def skin_icon_path(name: str, *, mode: str | None = None, skin=None, fallback: bool = True) -> Path | None:
    """Resolve a multi-color skin SVG under assets/ui/skins/<skin>/icons/<light|dark>/."""
    theme_key = 'dark' if (mode or _theme_mode) == 'dark' else 'light'
    skin_key = _skin if skin is None else normalize_skin(skin)
    if skin_key:
        skin_icons = ICON_PATH.parent / 'ui' / 'skins' / skin_key / 'icons'
        for candidate in (skin_icons / theme_key / f'{name}.svg', skin_icons / f'{name}.svg'):
            if candidate.is_file():
                return candidate
    if not fallback:
        return None
    base_candidate = ICON_PATH.parent / 'ui' / PALETTES[theme_key]['iconDir'] / f'{name}.svg'
    return base_candidate if base_candidate.is_file() else None


@lru_cache(maxsize=96)
def _icon_from_path(path_str: str) -> QIcon:
    return QIcon(path_str)


def skin_icon(name: str, *, mode: str | None = None, skin=None, fallback: bool = True) -> QIcon:
    """Load a multi-color skin SVG directly without monochrome recoloring."""
    path = skin_icon_path(name, mode=mode, skin=skin, fallback=fallback)
    return _icon_from_path(str(path)) if path is not None else QIcon()


def themed_icon(name, theme_key, skin=None):
    skin_key = _skin if skin is None else normalize_skin(skin)
    path = skin_icon_path(name, mode=theme_key, skin=skin_key, fallback=True)
    if path is not None:
        return _icon_from_path(str(path))
    fallback = ICON_PATH.parent / 'ui' / PALETTES[theme_key]['iconDir'] / f'{name}.svg'
    return _icon_from_path(str(fallback))


def set_themed_icon(button, name, size=14):
    button.setProperty('themedIcon', name)
    button.setIconSize(QSize(size, size))
    button.setIcon(themed_icon(name, theme_name(), active_skin()))
    _icon_buttons.append(weakref(button))


def set_themed_pixmap(label, name, size=16):
    label.setProperty('themedPixmap', name)
    label.setProperty('themedPixmapSize', size)
    label.setPixmap(themed_icon(name, theme_name(), active_skin()).pixmap(size, size))
    _icon_buttons.append(weakref(label))


def set_skin_pixmap(label, name, size=16, *, skin=None):
    label.setProperty('skinPixmap', name)
    label.setProperty('skinPixmapSize', size)
    label.setProperty('skinPixmapSkin', normalize_skin(skin) if skin is not None else '')
    icon = skin_icon(name, mode=theme_name(), skin=skin)
    if not icon.isNull():
        label.setPixmap(icon.pixmap(size, size))
    _icon_buttons.append(weakref(label))


def refresh_themed_icons():
    alive = []
    mode = theme_name()
    skin = active_skin()
    for reference in _icon_buttons:
        widget = reference()
        if widget is None or not isValid(widget):
            continue
        name = widget.property('themedIcon')
        pixmap_name = widget.property('themedPixmap')
        skin_pixmap_name = widget.property('skinPixmap')
        if name:
            widget.setIcon(themed_icon(name, mode, skin))
        elif pixmap_name:
            size = int(widget.property('themedPixmapSize') or 16)
            widget.setPixmap(themed_icon(pixmap_name, mode, skin).pixmap(size, size))
        elif skin_pixmap_name:
            size = int(widget.property('skinPixmapSize') or 16)
            explicit_skin = widget.property('skinPixmapSkin')
            icon = skin_icon(skin_pixmap_name, mode=mode, skin=explicit_skin or None)
            if not icon.isNull():
                widget.setPixmap(icon.pixmap(size, size))
        alive.append(reference)
    _icon_buttons[:] = alive


theme_changed.changed.connect(lambda *_: refresh_themed_icons())


def apply_card_shadow(widget, *, blur=22, y_offset=4):
    """Apply subtle elevation to floating overlays without altering geometry."""
    effect = widget.graphicsEffect()
    if not isinstance(effect, QGraphicsDropShadowEffect):
        effect = QGraphicsDropShadowEffect(widget)
        widget.setGraphicsEffect(effect)
    effect.setBlurRadius(blur)
    effect.setOffset(0, y_offset)
    alpha = 120 if theme_name() == 'dark' else 32
    effect.setColor(QColor(0, 0, 0, alpha))
    return effect


APP_STYLESHEET_TEMPLATE = '''
QMainWindow, QWidget#appRoot { background: @workspace; color: @ink; }
QDialog { background: @workspace; color: @ink; }
QDialog#paperDialog { background: @paper; color: @ink; }
QWidget { color: @ink; }
QFrame#topBar { background: @topBarBg; border: none; border-bottom: 1px solid @rule; }
QLabel#brandTitle { color: @black; }
QLabel#pageTitle { font-size: 24px; font-weight: 800; }
QLabel#sectionTitle { font-size: 17px; font-weight: 700; }
QLabel#emptyPreviewTitle { font-size: 28px; font-weight: 800; }
QLabel[muted="true"], QLabel#brandSubtitle, QLabel#dropHint { color: @secondary; font-size: 12px; }
QLabel#fieldCaption { font-size: 13px; font-weight: 700; padding-top: 4px; }
QLabel#barCaption { font-size: 12px; font-weight: 700; color: @secondary; }
QLabel#cardTitle { font-size: 13px; font-weight: 700; color: @ink; }
QLabel#fontChoiceName { color: @secondary; font-size: 12px; padding: 2px 0 2px 0; }
QFrame#statusPill { background: transparent; border: none; }
QPushButton#updateIndicator { font-size: 12px; font-weight: 700; min-height: 18px; padding: 2px 9px; border-radius: 8px; }
QFrame#statusPill[active="true"] { background: @muted; border-radius: 10px; }
QLabel#statusText { font-size: 12px; color: @secondary; background: transparent; }
QLabel#statusText[state="running"], QLabel#statusText[state="warming"],
QLabel#statusText[state="error"], QLabel#statusText[state="warning"] { color: @ink; font-weight: 700; }
QLabel#statusDot { background: @secondary; border: none; border-radius: 4px; }
QLabel#statusDot[state="running"], QLabel#statusDot[state="warming"],
QLabel#statusDot[state="stopping"] { background: @candle; }
QLabel#statusDot[state="ready"], QLabel#statusDot[state="success"] { background: @pine; }
QLabel#statusDot[state="warning"], QLabel#statusDot[state="error"] {
    background: transparent; border: 2px solid @accentLine; }
QPushButton, QToolButton { min-height: 26px; padding: 6px 14px; border: 1px solid transparent; border-radius: 8px; background: transparent; }
QPushButton:hover, QToolButton:hover { background: @muted; }
QPushButton:pressed, QToolButton:pressed { background: @rule; }
QPushButton:focus, QToolButton:focus { border: 1px solid @ruleStrong; }
QPushButton[role="primary"] { background: @primaryBg; color: @accentInk; border: 1px solid @accent; border-radius: 8px; padding: 6px 16px; min-height: 28px; font-weight: 700; }
QPushButton[role="primary"]:focus { border: 1.5px solid @focusRing; }
QPushButton[role="primary"]:hover { background: @accentHover; border-color: @accentHover; }
QPushButton[role="secondary"], QToolButton[role="secondary"] { border: 1px solid @ruleStrong; background: @paper; color: @ink; border-radius: 8px; padding: 5px 12px; font-weight: 600; }
QPushButton[role="secondary"]:hover:!checked, QToolButton[role="secondary"]:hover:!checked { background: @muted; border-color: @ink; }
QPushButton[role="secondary"]:checked, QToolButton[role="secondary"]:checked { background: @muted; color: @ink; border: 1.5px solid @ink; }
QPushButton[role="secondary"]:focus, QToolButton[role="secondary"]:focus { border: 1.5px solid @focusRing; }
QPushButton[role="secondary"]:disabled, QToolButton[role="secondary"]:disabled { background: transparent; color: @disabled; border-color: @rule; }
QPushButton[role="quiet"], QToolButton[role="quiet"] { border-color: transparent; background: transparent; color: @secondary; }
QPushButton[role="nav"] { border: none; border-bottom: 2px solid transparent; border-radius: 0; padding: 8px 12px; font-size: 15px; color: @secondary; }
QPushButton[role="nav"]:checked { border-bottom: 2px solid @accentLine; color: @ink; background: transparent; }
QPushButton[role="nav"]:hover { background: transparent; color: @ink; border-bottom-color: @rule; }
QPushButton[role="nav"]:checked:hover { border-bottom-color: @accentLine; }
QPushButton[role="nav"][animatedIndicator="true"]:checked,
QPushButton[role="nav"][animatedIndicator="true"]:checked:hover { border-bottom-color: transparent; }
QPushButton[role="utility"], QToolButton[role="utility"] { border: 1px solid @rule; background: @paper; color: @ink; padding: 5px 10px; border-radius: 8px; }
QPushButton[role="utility"]:checked, QToolButton[role="utility"]:checked { background: @muted; color: @ink; border: 1.5px solid @ink; }
QPushButton[role="utility"]:hover:!checked, QToolButton[role="utility"]:hover:!checked { background: @muted; border-color: @ruleStrong; }
QPushButton[role="utility"]:focus, QToolButton[role="utility"]:focus { border: 1.5px solid @focusRing; }
QPushButton[role="utility"]:disabled, QToolButton[role="utility"]:disabled { background: transparent; color: @disabled; border-color: @rule; }
QPushButton[role="chip"], QToolButton[role="chip"] { border: 1px solid @rule; background: @paper; color: @ink; border-radius: 7px; padding: 3px 9px; }
QPushButton[role="chip"]:hover:!checked, QToolButton[role="chip"]:hover:!checked { background: @muted; border-color: @ruleStrong; }
QPushButton[role="chip"]:checked, QToolButton[role="chip"]:checked { background: @muted; color: @ink; border: 1.5px solid @ink; }
QPushButton[role="chip"]:focus, QToolButton[role="chip"]:focus { border: 1.5px solid @focusRing; }
QPushButton[role="chip"]:disabled, QToolButton[role="chip"]:disabled { background: transparent; color: @disabled; border-color: transparent; }
QToolButton#blockNavBtn, QPushButton#zoomStepBtn { padding: 0px; }
QPushButton#retouchIconButton, QToolButton#retouchIconButton { min-height: 0; padding: 0; }
QToolButton#retouchIconButton::menu-indicator { image: none; width: 0; }
QToolButton#blockNavBtn:disabled, QPushButton#zoomStepBtn:disabled { border: 1px solid @rule; background: transparent; }
QPushButton[role="retry"] { border: 1px solid @ruleStrong; border-radius: 10px; padding: 6px 16px; background: @paper; }
QPushButton[role="retry"]:hover { background: @muted; }
QPushButton[role="danger"] { border: 1px solid @rule; background: @paper; color: @ink; padding: 5px 12px; border-radius: 8px; }
QPushButton[role="danger"]:hover { background: @muted; border-color: @ink; }
QPushButton[role="danger"]:focus { border: 1.5px solid @focusRing; }
QPushButton[role="quiet"]:hover, QToolButton[role="quiet"]:hover { background: @muted; color: @ink; }
QPushButton[role="quiet"]:checked, QToolButton[role="quiet"]:checked { background: @muted; color: @ink; font-weight: 600; }
QPushButton[role="quiet"]:focus, QToolButton[role="quiet"]:focus { border-color: @ruleStrong; }
QPushButton[role="nav"]:focus { border-bottom-color: @accentLine; }
QPushButton[compact="true"], QToolButton[compact="true"] { min-height: 22px; padding: 3px 9px; }
QToolButton[menuButton="true"] { padding-right: 22px; }
QToolButton[menuButton="true"]::menu-indicator { subcontrol-origin: padding; subcontrol-position: center right; right: 6px; width: 12px; height: 12px; image: url("@icons/chevron-down.svg"); }
QPushButton:disabled, QToolButton:disabled { background: transparent; color: @disabled; border-color: transparent; }
QPushButton[role="primary"]:disabled { background: @muted; color: @disabled; border-color: @rule; }
QGroupBox { margin-top: 24px; padding: 16px 0 0 0; border: none; background: transparent; font-weight: 700; }
QGroupBox::title { subcontrol-origin: margin; subcontrol-position: top left; padding: 0 12px 0 0; background: transparent; }
QGroupBox[card="true"] { background: @paper; border: 1px solid @rule; border-radius: 12px; margin-top: 0px; padding: 44px 20px 18px 20px; font-size: 14px; font-weight: 700; }
QGroupBox[card="true"]::title { subcontrol-origin: padding; subcontrol-position: top left; left: 20px; top: 15px; padding: 0px; background: transparent; color: @ink; }
QFrame#queuePanel, QFrame#workPanel, QFrame#editorPanel { background: @paper; }
QFrame#pageBody, QFrame#editorToolbar, QFrame#canvasPanel { background: @paper; }
QFrame#settingsBody, QWidget#settingsScrollContent, QWidget#dialogScrollContent { background: @workspace; }
QScrollArea#settingsScroll, QScrollArea#dialogScroll { background: @workspace; border: none; }
QFrame#settingsHeader, QFrame#dialogHeader { background: @paper; border: none; border-bottom: 1px solid @rule; }
QFrame#settingsCard, QFrame#dialogCard { background: @paper; border: 1px solid @rule; border-radius: 12px; }
QFrame#langCard { background: @paper; border: 1px solid @rule; border-radius: 10px; }
QFrame#langCard:hover { background: @muted; border-color: @ruleStrong; }
QFrame#langCard[selected="true"] { background: @muted; border: 1.5px solid @ink; }
QRadioButton#langRadio { background: transparent; border: none; spacing: 10px; font-weight: 700; padding: 0px; }
QRadioButton#langRadio::indicator { width: 15px; height: 15px; border-radius: 9px; border: 1.5px solid @ruleStrong; background: @paper; }
QRadioButton#langRadio::indicator:hover { border-color: @ink; }
QRadioButton#langRadio::indicator:checked { width: 8px; height: 8px; border-radius: 9px; border: 5px solid @accent; background: @paper; }
QLabel#badgePill { background: @muted; border: 1px solid @rule; border-radius: 6px; padding: 2px 8px; color: @secondary; font-size: 11px; font-weight: 600; }
QLabel#stepBadge { background: @muted; border: 1px solid @rule; border-radius: 6px; color: @ink; font-size: 11px; font-weight: 700; }
QLabel#statusCallout { background: @workspace; border: 1px solid @rule; border-radius: 8px; padding: 8px 12px; color: @secondary; font-size: 12px; }
QFrame#hairlineRule { background: @rule; border: none; max-height: 1px; min-height: 1px; }
QFrame#fontPreviewFrame { background: @paper; border: 1px solid @rule; border-radius: 10px; }
QListWidget#catalogList { background: @paper; border: 1px solid @rule; border-radius: 10px; padding: 4px; }
QListWidget#catalogList::item { border-radius: 6px; padding: 8px 10px; border: none; border-left: 3px solid transparent; }
QListWidget#catalogList::item:selected { background: @muted; color: @ink; border-left: 3px solid @accentLine; }
QListWidget#catalogList::item:hover:!selected { background: @workspace; }
QFrame#editorToolbar { border-bottom: 1px solid @rule; }
QFrame#favoriteFontsBar, QFrame#canvasToolBar, QFrame#formatPainterPanel { background: @workspace; border: 1px solid @rule; border-radius: 10px; }
QFrame#toolbarDivider { background: @rule; border: none; }
QFrame#editorSidebar, QFrame#editorInspector { background: @workspace; border: 1px solid @rule; border-radius: 12px; }
QFrame#editorSidebar QFrame#editorPanel, QFrame#editorInspector QFrame#editorPanel { background: @workspace; }
QFrame#inspectorHeader { background: transparent; border-bottom: 1px solid @rule; }
QFrame#inspectorCard { background: @paper; border: 1px solid @rule; border-radius: 10px; }
QFrame#inspectorScrollContent { background: transparent; }
QScrollArea#inspectorScroll { background: transparent; border: none; }
QFrame#pageActions { background: @paper; border: none; border-top: 1px solid @rule; }
QFrame#sidebarFooter { background: transparent; border: none; border-top: 1px solid @rule; }
QFrame#inspectorActions { background: transparent; border: none; border-top: 1px solid @rule; }
QLabel#editorStatus { background: @workspace; border: 1px solid @rule; border-radius: 8px; padding: 5px 12px; color: @secondary; font-size: 12px; }
QFrame#queuePanel { background: @workspace; border: none; border-right: 1px solid @rule; }
QFrame#previewHeader { background: transparent; border: none; border-bottom: 1px solid @rule; }
QFrame#previewHeader QPushButton[role="nav"] { padding: 7px 12px; font-size: 13px; }
QFrame#settingsInspector { background: @workspace; border: none; border-left: 1px solid @rule; }
QFrame#inspectorFooter { background: @workspace; border: none; border-top: 1px solid @rule; }
QFrame#bottomActionBar { background: @paper; border: none; border-top: 1px solid @rule; }
QPushButton#bottomStatusBtn { background: transparent; border: none; border-radius: 6px; padding: 4px 8px; color: @ink; text-align: left; }
QPushButton#bottomStatusBtn:hover { background: @muted; }
QProgressBar#bottomProgressBar { background: @muted; border: none; border-radius: 2px; min-height: 4px; max-height: 4px; }
QProgressBar#bottomProgressBar::chunk { background: @accent; border-radius: 2px; }
QPushButton#sectionHeader { border: none; border-radius: 6px; padding: 6px 4px; text-align: left; font-size: 13px; font-weight: 700; color: @ink; background: transparent; }
QPushButton#sectionHeader:hover { background: @muted; }
QFrame#sectionDivider { background: @rule; border: none; max-height: 1px; min-height: 1px; }
QLabel#deviceSummary { color: @secondary; font-size: 12px; }
QLabel#deviceWarning { color: @logWarn; font-size: 12px; }
QLabel#fontPreviewBox { background: #FFFFFF; border: 1px solid @rule; border-radius: 8px; padding: 1px; }
QToolButton#moreBtn::menu-indicator { image: none; width: 0px; }
QFrame#controlCard { background: @paper; border: none; }
QScrollArea#prefContainer { background: @paper; border: none; border-top: 1px solid @rule; }
QWidget#prefContent { background: @paper; }
QFrame#starPrompt, QFrame#seasonalNotice { background: @elevated; border: 1.5px solid @ruleStrong; border-radius: 14px; }
QFrame#starPrompt QLabel, QFrame#seasonalNotice QLabel { background: transparent; border: none; }
QFrame#starBadge, QFrame#seasonalBadge { background: @muted; border: 1px solid @rule; border-radius: 8px; }
QLabel#starPromptTitle, QLabel#seasonalNoticeTitle { font-weight: 700; font-size: 14px; color: @ink; }
QLabel#starRepoTag { background: @muted; border: 1px solid @rule; border-radius: 5px; padding: 1px 6px; font-size: 11px; color: @secondary; }
QFrame#starPrompt QToolButton#starCloseBtn { padding: 0; min-width: 24px; min-height: 24px; border-radius: 6px; border: 1px solid transparent; }
QFrame#starPrompt QToolButton#starCloseBtn:hover { background: @muted; border-color: @rule; }
QFrame#starPrompt QPushButton[role="primary"], QFrame#seasonalNotice QPushButton[role="primary"] { border-radius: 10px; padding: 6px 14px; min-height: 28px; }
QFrame#seasonalNotice QPushButton[role="utility"] { border-radius: 10px; padding: 5px 12px; min-height: 28px; }
QFrame#logPanel { background: @paper; border-top: 1px solid @rule; }
QTabWidget::pane { border: none; background: transparent; }
QTabBar::tab { padding: 7px 14px; min-height: 24px; border: none; border-bottom: 2px solid transparent; background: transparent; color: @secondary; font-weight: 500; }
QTabBar::tab:selected { background: transparent; color: @ink; border-bottom: 2px solid @accentLine; font-weight: 700; }
QTabBar[animatedIndicator="true"]::tab:selected { border-bottom-color: transparent; }
QTabBar::tab:hover:!selected { background: transparent; color: @ink; border-bottom: 2px solid @rule; }
QFrame#editorInspector QTabBar::tab { padding: 5px 12px; min-height: 20px; }
QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox { padding: 6px 9px; border: 1px solid transparent; border-bottom: 1px solid @ruleStrong; border-radius: 8px; background: @workspace; selection-background-color: @ink; selection-color: @paper; }
QLineEdit, QSpinBox, QDoubleSpinBox { min-height: 26px; }
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus { border-color: transparent; border-bottom: 1px solid @focusRing; background: @paper; }
QComboBox { combobox-popup: 0; min-height: 26px; padding: 5px 6px 5px 10px; border: 1px solid @rule; border-radius: 8px; background: @workspace; color: @ink; selection-background-color: @ink; selection-color: @paper; }
QComboBox:hover { border-color: @ruleStrong; background: @paper; }
QComboBox:focus, QComboBox:on { border: 1.5px solid @ink; background: @paper; }
QComboBox:disabled { background: @workspace; color: @disabled; border-color: @rule; }
QComboBox::drop-down { subcontrol-origin: padding; subcontrol-position: top right; width: 26px; border: none; background: transparent; border-top-right-radius: 8px; border-bottom-right-radius: 8px; }
QComboBox::down-arrow { image: url("@icons/chevron-down.svg"); width: 14px; height: 14px; }
QComboBox::down-arrow:on { image: url("@icons/chevron-up.svg"); width: 14px; height: 14px; }
QComboBox QLineEdit, QComboBox QLineEdit:focus { padding: 0; min-height: 0; border: none; border-radius: 0; background: transparent; }
QComboBox QAbstractItemView, QCompleter QAbstractItemView { background: @elevated; color: @ink; border: 1px solid @ruleStrong; border-radius: 10px; padding: 4px; outline: none; selection-background-color: @ink; selection-color: @paper; }
QComboBox QAbstractItemView::item, QCompleter QAbstractItemView::item { min-height: 28px; padding: 4px 10px; border-radius: 6px; color: @ink; background: transparent; }
QComboBox QAbstractItemView::item:hover, QCompleter QAbstractItemView::item:hover { background: @muted; color: @ink; }
QComboBox QAbstractItemView::item:selected, QCompleter QAbstractItemView::item:selected { background: @ink; color: @paper; }
QFrame#inspectorCard QSpinBox, QFrame#inspectorCard QDoubleSpinBox,
QFrame#settingsCard QLineEdit, QFrame#settingsCard QSpinBox, QFrame#settingsCard QDoubleSpinBox,
QFrame#dialogCard QLineEdit, QFrame#dialogCard QSpinBox, QFrame#dialogCard QDoubleSpinBox,
QGroupBox[card="true"] QLineEdit, QGroupBox[card="true"] QSpinBox, QGroupBox[card="true"] QDoubleSpinBox { min-height: 22px; padding: 4px 9px; border: 1px solid @rule; border-bottom: 1px solid @ruleStrong; background: @workspace; }
QFrame#settingsCard QComboBox, QFrame#dialogCard QComboBox, QGroupBox[card="true"] QComboBox { min-height: 22px; padding: 4px 6px 4px 9px; border: 1px solid @rule; border-radius: 8px; background: @workspace; }
QFrame#settingsCard QComboBox:hover, QFrame#dialogCard QComboBox:hover, QGroupBox[card="true"] QComboBox:hover { border-color: @ruleStrong; background: @paper; }
QFrame#settingsCard QComboBox:focus, QFrame#settingsCard QComboBox:on,
QFrame#dialogCard QComboBox:focus, QFrame#dialogCard QComboBox:on,
QGroupBox[card="true"] QComboBox:focus, QGroupBox[card="true"] QComboBox:on { border: 1.5px solid @ink; background: @paper; }
QFrame#inspectorCard QSpinBox, QFrame#inspectorCard QDoubleSpinBox { min-height: 18px; padding: 2px 7px; }
QFrame#inspectorCard QSpinBox:focus, QFrame#inspectorCard QDoubleSpinBox:focus,
QFrame#settingsCard QLineEdit:focus, QFrame#settingsCard QSpinBox:focus, QFrame#settingsCard QDoubleSpinBox:focus,
QFrame#dialogCard QLineEdit:focus, QFrame#dialogCard QSpinBox:focus, QFrame#dialogCard QDoubleSpinBox:focus,
QGroupBox[card="true"] QLineEdit:focus, QGroupBox[card="true"] QSpinBox:focus, QGroupBox[card="true"] QDoubleSpinBox:focus { border: 1px solid @focusRing; background: @paper; }
QFrame#editorInspector QSpinBox#quickSizeSpin { min-height: 20px; padding: 1px 6px; border: 1px solid @rule; border-bottom: 1px solid @ruleStrong; background: @workspace; }
QFrame#editorInspector QSpinBox#quickSizeSpin:focus { border: 1px solid @focusRing; background: @paper; }
QFrame#inspectorCard QComboBox { min-height: 22px; padding: 3px 4px 3px 8px; border: 1px solid @rule; border-radius: 7px; background: @workspace; }
QFrame#inspectorCard QComboBox:hover { border-color: @ruleStrong; background: @paper; }
QFrame#inspectorCard QComboBox:focus, QFrame#inspectorCard QComboBox:on { border: 1.5px solid @ink; background: @paper; }
QPlainTextEdit[readOnly="true"] { border: none; background: transparent; }
QPlainTextEdit[readOnly="true"]:focus { border: none; background: transparent; }
QPlainTextEdit#logSurface, QPlainTextEdit#logSurface:focus { background: @paper; border: 1px solid @rule; border-radius: 10px; padding: 10px 12px; }
QTextBrowser#updateNotesView, QTextBrowser#updateNotesView:focus { background: @workspace; color: @ink; border: 1px solid @rule; border-radius: 8px; padding: 8px 10px; }
QPlainTextEdit#logInput { background: @paper; border: 1px solid @rule; border-radius: 10px; padding: 8px 10px; }
QPlainTextEdit#logInput:focus { border: 1.5px solid @focusRing; background: @paper; }
QPlainTextEdit#logContent, QPlainTextEdit#logContent:focus { border: none; background: @paper; padding: 8px 10px; }
QPlainTextEdit#prefInput { background: @workspace; border: 1px solid @rule; border-radius: 8px; padding: 6px 8px; }
QPlainTextEdit#prefInput:focus { border-color: @ruleStrong; background: @paper; }
QPlainTextEdit#textInput { background: @paper; border: 1px solid @rule; border-radius: 8px; padding: 8px 10px; font-size: 15px; }
QPlainTextEdit#textInput:focus { border: 1.5px solid @focusRing; background: @paper; }
QPlainTextEdit#textSource { background: @paper; border: 1px solid @rule; border-radius: 8px; padding: 7px 10px; font-size: 14px; }
QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled, QPlainTextEdit:disabled { background: @workspace; color: @disabled; border-color: transparent; }
QFrame#inspectorCard QComboBox:disabled, QFrame#inspectorCard QSpinBox:disabled, QFrame#inspectorCard QDoubleSpinBox:disabled,
QFrame#settingsCard QLineEdit:disabled, QFrame#settingsCard QComboBox:disabled, QFrame#settingsCard QSpinBox:disabled,
QFrame#dialogCard QLineEdit:disabled, QFrame#dialogCard QComboBox:disabled, QFrame#dialogCard QSpinBox:disabled,
QGroupBox[card="true"] QLineEdit:disabled, QGroupBox[card="true"] QComboBox:disabled, QGroupBox[card="true"] QSpinBox:disabled { background: @workspace; color: @disabled; border-color: @rule; }
QFrame#editorInspector QSpinBox#quickSizeSpin:disabled { background: @workspace; color: @disabled; border-color: @rule; }
QFrame#controlCard QLineEdit { min-height: 28px; padding: 4px 10px; border-color: transparent; font-size: 13px; }
QFrame#controlCard QLineEdit:focus { border-color: @ruleStrong; }
QFrame#controlCard QComboBox { min-height: 28px; padding: 4px 6px 4px 10px; border: 1px solid @rule; border-radius: 8px; background: @workspace; font-size: 13px; }
QFrame#controlCard QComboBox:hover { border-color: @ruleStrong; background: @paper; }
QFrame#controlCard QComboBox:focus, QFrame#controlCard QComboBox:on { border: 1.5px solid @ink; background: @paper; }
QFrame#controlCard QPushButton, QFrame#controlCard QToolButton { min-height: 28px; padding: 4px 12px; border-color: transparent; font-size: 13px; }
QFrame#controlCard QPushButton[role="primary"] { border-radius: 10px; min-height: 32px; }
QFrame#optionDivider { background: @rule; border: none; margin: 6px 0; }
QLabel#optionArrow { color: @secondary; padding: 0 2px; }
QLabel#cudaHelp { background: @muted; color: @secondary; border: 1px solid @rule;
    border-radius: 9px; font-size: 11px; font-weight: 700; }
QLabel#cudaHelp:hover { color: @ink; border-color: @ruleStrong; }
QComboBox QLineEdit#fontSearchEditor, QComboBox QLineEdit#fontSearchEditor:focus { padding: 0; min-height: 0; border: none; border-radius: 0; background: transparent; }
QLineEdit#fontSearchEditor QToolButton { padding: 0; min-height: 0; min-width: 0; border: none; border-radius: 0; background: transparent; }
QSpinBox::up-button, QDoubleSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::down-button { width: 20px; border: none; background: transparent; }
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow { image: url("@icons/chevron-up.svg"); width: 12px; height: 12px; }
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow { image: url("@icons/chevron-down.svg"); width: 12px; height: 12px; }
QListWidget, QTreeView { padding: 0; border: none; background: transparent; }
QTableView#transcriptTable { border: 1px solid @rule; border-radius: 8px; background: @paper; color: @ink; gridline-color: @rule; selection-background-color: @muted; selection-color: @ink; }
QTableView#transcriptTable::item { padding: 6px; }
QTableView#transcriptTable QHeaderView::section { padding: 6px; border: none; border-bottom: 1px solid @rule; background: @workspace; color: @ink; }
QListWidget::item { padding: 8px 6px; border: none; border-left: 2px solid transparent; }
QListWidget::item:selected { background: @muted; color: @ink; border-left: 2px solid @accentLine; }
QListWidget::item:hover:!selected { background: @workspace; }
QListWidget#blockList { background: @paper; border: 1px solid @rule; border-radius: 8px; padding: 3px; }
QListWidget#blockList::item { padding: 2px 4px; border: none; }
QListWidget#pageList::item { border-radius: 6px; padding: 6px 6px; margin: 1px 0; border: 1px solid transparent; border-left: 2px solid transparent; }
QListWidget#pageList::item:selected { background: @paper; color: @ink; border: 1px solid @rule; border-left: 3px solid @accentLine; border-top-left-radius: 2px; border-bottom-left-radius: 2px; border-top-right-radius: 8px; border-bottom-right-radius: 8px; }
QListWidget#pageList::item:hover:!selected { background: @muted; }
QFrame#dropZone { background: transparent; border: 1px dashed @ruleStrong; border-radius: 12px; }
QFrame#dropZone[dragActive="true"] { border: 1.5px solid @ink; background: @muted; }
QLabel#dropTitle { font-weight: 600; }
QScrollArea { border: none; }
QScrollArea#previewCanvas, QLabel#previewLabel { background: @canvas; color: @paper; }
QWidget#emptyPreview { background: @paper; }
QWidget#canvasState { background: @paper; }
QLabel#zoomHud { background: @ink; color: @paper; border-radius: 10px; padding: 4px 10px; font-size: 12px; font-weight: 600; }
QLabel#canvasStateTitle { font-size: 20px; font-weight: 700; color: @ink; }
QProgressBar#canvasStateBar { background: @muted; border: none; border-radius: 2px; min-height: 4px; max-height: 4px; }
QProgressBar#canvasStateBar::chunk { background: @accent; border-radius: 2px; }
QSplitter::handle { background: @paper; }
QSplitter::handle:hover { background: @muted; }
QSplitter#inspectorSplitter::handle { background: @rule; margin: 3px 36px; border-radius: 2px; }
QSplitter#inspectorSplitter::handle:hover { background: @ruleStrong; }
QScrollBar:vertical { width: 8px; background: transparent; margin: 0; }
QScrollBar:horizontal { height: 8px; background: transparent; margin: 0; }
QScrollBar::handle { background: @scrollHandle; border-radius: 4px; min-height: 24px; min-width: 24px; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: none; }
QCheckBox { spacing: 8px; }
QCheckBox::indicator { width: 16px; height: 16px; border: 1px solid @ruleStrong; border-radius: 4px; background: @paper; }
QCheckBox::indicator:checked { background: @accent; image: url("@checkIcons/check.svg"); }
QCheckBox:focus { color: @black; }
QToolTip { padding: 6px 8px; border: 1px solid @rule; border-radius: 6px; background: @elevated; color: @ink; }
QMenu { background: @elevated; border: 1px solid @ruleStrong; border-radius: 10px; padding: 4px; }
QMenu::item { padding: 6px 26px 6px 14px; border-radius: 6px; color: @ink; }
QMenu::item:selected { background: @ink; color: @paper; }
QMessageBox, QProgressDialog { background: @paper; color: @ink; }
QMessageBox QLabel, QProgressDialog QLabel { color: @ink; background: transparent; }
QMessageBox QPushButton, QProgressDialog QPushButton, QDialogButtonBox QPushButton { min-height: 26px; padding: 5px 14px; border: 1px solid @rule; border-radius: 8px; background: @paper; color: @ink; }
QMessageBox QPushButton:hover, QProgressDialog QPushButton:hover, QDialogButtonBox QPushButton:hover { background: @muted; border-color: @ruleStrong; }
QMessageBox QPushButton:default, QDialogButtonBox QPushButton:default { background: @primaryBg; color: @accentInk; border: 1px solid @accent; border-radius: 10px; font-weight: 700; }
QMessageBox QPushButton:default:hover, QDialogButtonBox QPushButton:default:hover { background: @accentHover; }
QProgressBar { background: @muted; border: 1px solid @rule; border-radius: 4px; min-height: 8px; max-height: 8px; text-align: center; color: transparent; }
QProgressBar::chunk { background: @accent; border-radius: 3px; }
QMenu::item:disabled { color: @disabled; background: transparent; }
QMenu::separator { height: 1px; background: @rule; margin: 4px 8px; }
QMenu::indicator { width: 14px; height: 14px; margin-left: 6px; }
QMenu::indicator:checked { background: @accent; border-radius: 3px; image: url("@checkIcons/check.svg"); }
QMenu::indicator:unchecked { border: 1px solid @ruleStrong; border-radius: 3px; background: @paper; }
'''

APP_STYLESHEET = build_stylesheet(PALETTES['light'])
