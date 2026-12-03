"""Controls and sample for applying halftone dots to a manga page."""

from PIL import Image
from PIL.ImageQt import ImageQt
from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QSpinBox, QVBoxLayout,
)

from ..i18n import tr
from .retouch_tools import screentone_mask


class HalftoneDialog(QDialog):
    def __init__(self, pitch, diameter, use_current_color, ink, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr('添加网点'))
        self._ink = ink

        layout = QVBoxLayout(self)
        self.sample = QLabel()
        self.sample.setAlignment(Qt.AlignCenter)
        self.sample.setAccessibleName(tr('网点预览'))
        layout.addWidget(self.sample)

        fields = QFormLayout()
        self.pitch = QSpinBox()
        self.pitch.setRange(4, 64)
        self.pitch.setValue(pitch)
        self.diameter = QSpinBox()
        self.diameter.setRange(1, self._maximum_diameter())
        self.diameter.setValue(diameter)
        fields.addRow(tr('点距（px）'), self.pitch)
        fields.addRow(tr('点径（px）'), self.diameter)
        layout.addLayout(fields)

        self.color_option = QCheckBox(tr('使用当前颜色'))
        self.color_option.setChecked(use_current_color)
        layout.addWidget(self.color_option)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText(tr('应用'))
        buttons.button(QDialogButtonBox.Cancel).setText(tr('取消'))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self.pitch.valueChanged.connect(self._update_sample)
        self.diameter.valueChanged.connect(self._update_sample)
        self.color_option.toggled.connect(self._update_sample)
        self._update_sample()

    @property
    def ink(self):
        return self._ink if self.color_option.isChecked() else (0, 0, 0)

    def _maximum_diameter(self):
        return max(1, int(self.pitch.value() * 2 ** -.5))

    def _update_sample(self):
        self.diameter.setMaximum(self._maximum_diameter())
        size = (216, 92)
        box = (0, 0, *size)
        sample = Image.new('RGB', size, (246, 246, 246))
        sample.paste(self.ink, box, screentone_mask(box, self.pitch.value(), self.diameter.value()))
        self.sample.setPixmap(QPixmap.fromImage(ImageQt(sample)))
