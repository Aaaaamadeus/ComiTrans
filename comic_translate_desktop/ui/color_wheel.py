"""Circular hue and saturation control for the retouch palette."""

from math import atan2, cos, hypot, sin, tau

from PySide6.QtCore import QPointF, Qt, QSignalBlocker, Signal
from PySide6.QtGui import QColor, QConicalGradient, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QFormLayout, QLineEdit, QSlider, QVBoxLayout, QWidget,
)

from ..i18n import tr
from .theme import color
from .window_chrome import apply_window_chrome


class _ColorWheel(QWidget):
    color_changed = Signal(QColor)

    def __init__(self, initial: QColor):
        super().__init__()
        self._hue = 0.0
        self.setFixedSize(192, 192)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName(tr('色盘'))
        self.set_color(initial)

    @property
    def color(self):
        return QColor.fromHsvF(self._hue, self._saturation, self._value)

    def set_color(self, selected):
        hue, self._saturation, self._value, _ = selected.getHsvF()
        if hue >= 0:
            self._hue = hue
        self.update()

    def set_value(self, value):
        self._value = value
        self.update()
        self.color_changed.emit(self.color)

    def _circle(self):
        return QPointF(self.width() / 2, self.height() / 2), self.width() / 2 - 6

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        center, radius = self._circle()
        hue = QConicalGradient(center, 0)
        for sector in range(7):
            hue.setColorAt(sector / 6, QColor.fromHsvF(sector % 6 / 6, 1, self._value))
        painter.setBrush(hue)
        painter.drawEllipse(center, radius, radius)
        neutral = QRadialGradient(center, radius)
        neutral.setColorAt(0, QColor.fromRgbF(self._value, self._value, self._value))
        neutral.setColorAt(1, QColor(0, 0, 0, 0))
        painter.setBrush(neutral)
        painter.drawEllipse(center, radius, radius)

        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QColor(color('focusRing' if self.hasFocus() else 'ruleStrong')), 1))
        painter.drawEllipse(center, radius, radius)
        angle = self._hue * tau
        distance = self._saturation * radius
        marker = center + QPointF(cos(angle) * distance, -sin(angle) * distance)
        painter.setPen(QPen(Qt.black, 3))
        painter.drawEllipse(marker, 4.5, 4.5)
        painter.setPen(QPen(Qt.white, 1.5))
        painter.drawEllipse(marker, 4.5, 4.5)

    def _pick(self, point):
        center, radius = self._circle()
        delta = point - center
        self._hue = atan2(-delta.y(), delta.x()) / tau % 1
        self._saturation = min(1, hypot(delta.x(), delta.y()) / radius)
        self.update()
        self.color_changed.emit(self.color)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._pick(event.position())
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.LeftButton:
            self._pick(event.position())
            event.accept()
            return
        super().mouseMoveEvent(event)

    def keyPressEvent(self, event):
        key = event.key()
        if key in (Qt.Key_Left, Qt.Key_Right):
            self._hue = (self._hue + (-1 if key == Qt.Key_Left else 1) / 180) % 1
        elif key in (Qt.Key_Down, Qt.Key_Up):
            self._saturation = max(0, min(1, self._saturation + (-0.02 if key == Qt.Key_Down else 0.02)))
        else:
            super().keyPressEvent(event)
            return
        self.update()
        self.color_changed.emit(self.color)
        event.accept()


def choose_wheel_color(initial: QColor, parent, title: str) -> QColor:
    """Choose opaque RGB with a wheel, brightness slider and editable hex value."""
    dialog = QDialog(parent)
    dialog.setWindowTitle(title)
    dialog.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
    layout = QVBoxLayout(dialog)
    wheel = _ColorWheel(initial)
    layout.addWidget(wheel, 0, Qt.AlignHCenter)
    fields = QFormLayout()
    brightness = QSlider(Qt.Horizontal)
    brightness.setRange(0, 255)
    fields.addRow(tr('亮度'), brightness)
    code = QLineEdit()
    code.setMaxLength(7)
    fields.addRow(tr('十六进制色值'), code)
    layout.addLayout(fields)

    def sync_fields(selected):
        with QSignalBlocker(brightness):
            brightness.setValue(selected.value())
        code.setText(selected.name().upper())

    def commit_code():
        value = code.text().strip().removeprefix('#')
        selected = QColor('#' + value)
        if len(value) == 6 and selected.isValid():
            wheel.set_color(selected)
        sync_fields(wheel.color)

    def accept_color():
        commit_code()
        dialog.accept()

    wheel.color_changed.connect(sync_fields)
    brightness.valueChanged.connect(lambda value: wheel.set_value(value / 255))
    code.editingFinished.connect(commit_code)
    sync_fields(wheel.color)
    actions = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    actions.accepted.connect(accept_color)
    actions.rejected.connect(dialog.reject)
    layout.addWidget(actions)
    apply_window_chrome(dialog)
    return wheel.color if dialog.exec() == QDialog.Accepted else QColor()
