"""Reusable right-inspector widgets: collapsible sections and middle-elided path inputs."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPalette
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QStyle,
    QStyleOptionFrame,
    QVBoxLayout,
    QWidget,
)

from .theme import color, set_themed_icon, theme_name, themed_icon


class CollapsibleSection(QWidget):
    """Inspector section with chevron header, 8px spacing grid, and 1px divider."""

    toggled = Signal(bool)

    def __init__(self, title: str, *, expanded: bool = True, parent: QWidget | None = None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(6)

        self._header = QPushButton(title)
        self._header.setObjectName('sectionHeader')
        self._header.setCheckable(True)
        self._header.setChecked(expanded)
        set_themed_icon(self._header, 'chevron-down' if expanded else 'chevron-right', size=14)
        self._header.toggled.connect(self._on_toggled)
        root.addWidget(self._header)

        self._body = QWidget()
        self._body.setVisible(expanded)
        self._body_layout = QVBoxLayout(self._body)
        self._body_layout.setContentsMargins(4, 2, 4, 8)
        self._body_layout.setSpacing(8)
        root.addWidget(self._body)

        divider = QFrame()
        divider.setObjectName('sectionDivider')
        divider.setFrameShape(QFrame.HLine)
        root.addWidget(divider)

    def _on_toggled(self, checked: bool) -> None:
        self._body.setVisible(checked)
        icon_name = 'chevron-down' if checked else 'chevron-right'
        self._header.setProperty('themedIcon', icon_name)
        self._header.setIcon(themed_icon(icon_name, theme_name()))
        self.toggled.emit(checked)

    def is_expanded(self) -> bool:
        return self._header.isChecked()

    def set_expanded(self, expanded: bool) -> None:
        self._header.setChecked(bool(expanded))

    def body_layout(self) -> QVBoxLayout:
        return self._body_layout

    def add_row(self, label_text: str, widget: QWidget, *, label_width: int = 84) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        caption = QLabel(label_text)
        caption.setFixedWidth(label_width)
        caption.setWordWrap(True)
        row.addWidget(caption, 0, Qt.AlignVCenter)
        row.addWidget(widget, 1)
        self._body_layout.addLayout(row)
        return row

    def add_widget(self, widget: QWidget) -> None:
        self._body_layout.addWidget(widget)

    def add_layout(self, layout) -> None:
        self._body_layout.addLayout(layout)


class ElidedPathLineEdit(QLineEdit):
    """Displays middle-elided filesystem paths when unfocused while keeping full .text()."""

    def __init__(self, text: str = '', parent: QWidget | None = None):
        super().__init__(text, parent)
        self.textChanged.connect(self._sync_tooltip)
        self._sync_tooltip(text)

    def _sync_tooltip(self, value: str) -> None:
        self.setToolTip(value)

    def setText(self, text: str) -> None:
        super().setText(text)
        self._sync_tooltip(text)

    def elided_text(self, width: int | None = None) -> str:
        text = self.text()
        if not text:
            return ''
        option = QStyleOptionFrame()
        self.initStyleOption(option)
        content_rect = self.style().subElementRect(QStyle.SE_LineEditContents, option, self)
        available = max(24, (width if width is not None else content_rect.width()) - 4)
        return self.fontMetrics().elidedText(text, Qt.ElideMiddle, available)

    def paintEvent(self, event) -> None:
        if self.hasFocus() or not self.text():
            super().paintEvent(event)
            return
        painter = QPainter(self)
        option = QStyleOptionFrame()
        self.initStyleOption(option)
        self.style().drawPrimitive(QStyle.PE_PanelLineEdit, option, painter, self)
        content_rect = self.style().subElementRect(QStyle.SE_LineEditContents, option, self)
        content_rect.adjust(2, 0, -2, 0)
        elided = self.fontMetrics().elidedText(self.text(), Qt.ElideMiddle, max(16, content_rect.width()))
        text_color = self.palette().color(
            QPalette.Active if self.isEnabled() else QPalette.Disabled,
            QPalette.Text,
        )
        if not self.isEnabled():
            text_color = QColor(color('disabled'))
        painter.setPen(text_color)
        painter.setFont(self.font())
        painter.drawText(content_rect, Qt.AlignLeft | Qt.AlignVCenter, elided)
        painter.end()
