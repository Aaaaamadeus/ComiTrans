from __future__ import annotations

from PySide6.QtCore import QThread, QUrl, Qt, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..ai_diagnosis import AiDiagnosis
from ..i18n import tr
from .manga_components import PanelHeading
from .motion import install_tab_motion
from .theme import ui_font


class DiagnosisWorker(QThread):
    finished = Signal(str)
    failed = Signal(str)

    def __init__(self, ai, user_text, parent=None):
        super().__init__(parent)
        self._ai = ai
        self._user_text = user_text

    def run(self) -> None:
        try:
            answer = self._ai.diagnose(self._user_text)
            self.finished.emit(answer)
        except Exception as exc:
            self.failed.emit(str(exc))


class ErrorLogPage(QWidget):
    def __init__(self, diagnostics, parent=None):
        super().__init__(parent)
        # Plan §4.3: Diagnosis page follows the palette only, with zero festive decorations or snow.
        self.setProperty('no_festive_decor', True)
        self._diagnostics = diagnostics
        self._ai = AiDiagnosis(diagnostics)
        self._worker = None

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        body = QFrame()
        body.setObjectName('settingsBody')
        content = QVBoxLayout(body)
        content.setContentsMargins(24, 14, 24, 14)
        content.setSpacing(10)

        self._file_label = QLabel(tr('日志文件: {_0}', _0=self._diagnostics.log_path))
        self._file_label.setObjectName('statusCallout')
        self._file_label.setFont(ui_font(12, mono=True))
        self._file_label.setWordWrap(True)
        self._file_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self._file_label.setMaximumHeight(54)

        self._sections = QTabWidget()
        self._sections.setDocumentMode(True)
        self._sections.setAccessibleName(tr('诊断工作区'))
        install_tab_motion(self._sections)
        self._sections.addTab(self._build_prompt_panel(), tr('01  诊断资料'))
        self._sections.addTab(self._build_ai_panel(), tr('02  AI 对话'))
        content.addWidget(self._sections, 1)
        content.addWidget(self._file_label)
        root.addWidget(body, 1)

        self.refresh()

    def _build_prompt_panel(self) -> QWidget:
        panel = QFrame()
        panel.setObjectName('settingsBody')
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(4, 16, 4, 4)
        layout.setSpacing(12)
        layout.addWidget(PanelHeading('01', tr('诊断资料')))
        hint = QLabel(tr('复制诊断资料用于分析问题，或切换到 AI 对话继续追问。'))
        hint.setProperty('muted', True)
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self.prompt_view = QPlainTextEdit()
        self.prompt_view.setObjectName('logSurface')
        self.prompt_view.setReadOnly(True)
        self.prompt_view.setPlaceholderText(tr('暂无报错日志'))
        self.prompt_view.setFont(ui_font(13, mono=True))
        layout.addWidget(self.prompt_view, 1)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self._copy_prompt_btn = QPushButton(tr('复制诊断提示词'))
        self._copy_prompt_btn.setProperty('role', 'primary')
        self._copy_raw_btn = QPushButton(tr('复制原始日志'))
        self._open_log_btn = QPushButton(tr('打开日志文件'))
        self._clear_btn = QPushButton(tr('清空日志'))
        self._clear_btn.setProperty('role', 'danger')
        for button in (self._copy_raw_btn, self._open_log_btn):
            button.setProperty('role', 'utility')
        for button in (self._copy_prompt_btn, self._copy_raw_btn, self._open_log_btn, self._clear_btn):
            button.setProperty('compact', True)
            button.setCursor(Qt.PointingHandCursor)

        self._status_label = QLabel('')
        self._status_label.setProperty('muted', True)

        buttons.addWidget(self._copy_prompt_btn)
        buttons.addWidget(self._copy_raw_btn)
        buttons.addWidget(self._open_log_btn)
        buttons.addStretch(1)
        buttons.addWidget(self._status_label)
        buttons.addWidget(self._clear_btn)
        layout.addLayout(buttons)

        self._copy_prompt_btn.clicked.connect(self.copy_prompt)
        self._copy_raw_btn.clicked.connect(self.copy_raw_logs)
        self._open_log_btn.clicked.connect(self.open_log_file)
        self._clear_btn.clicked.connect(self.clear_logs)
        return panel

    def _build_ai_panel(self) -> QWidget:
        group = QFrame()
        group.setObjectName('settingsBody')
        layout = QVBoxLayout(group)
        layout.setContentsMargins(4, 16, 4, 4)
        layout.setSpacing(12)
        layout.addWidget(PanelHeading('02', tr('AI 对话')))
        hint = QLabel(tr('描述遇到的问题，AI 将结合当前日志分析；后续追问会保留上下文。'))
        hint.setProperty('muted', True)
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self.history_view = QPlainTextEdit()
        self.history_view.setObjectName('logSurface')
        self.history_view.setReadOnly(True)
        self.history_view.setPlaceholderText(tr('在这里发起 AI 诊断，后续问题会保留上下文。'))
        self.history_view.setFont(ui_font(14))
        layout.addWidget(self.history_view, 1)

        self._input_view = QPlainTextEdit()
        self._input_view.setObjectName('logInput')
        self._input_view.setPlaceholderText(tr('描述报错现象，或直接问：帮我分析当前日志'))
        self._input_view.setMaximumHeight(82)
        self._input_view.setMinimumHeight(56)
        layout.addWidget(self._input_view)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self._send_btn = QPushButton(tr('发送诊断'))
        self._send_btn.setProperty('role', 'primary')
        self._send_btn.setCursor(Qt.PointingHandCursor)
        self._copy_result_btn = QPushButton(tr('复制诊断结果'))
        self._copy_result_btn.setProperty('role', 'utility')
        self._copy_result_btn.setProperty('compact', True)
        self._copy_result_btn.setCursor(Qt.PointingHandCursor)
        self._clear_context_btn = QPushButton(tr('清空上下文'))
        self._clear_context_btn.setProperty('role', 'utility')
        self._clear_context_btn.setProperty('compact', True)
        self._clear_context_btn.setCursor(Qt.PointingHandCursor)
        self._ai_status = QLabel('')
        self._ai_status.setProperty('muted', True)

        buttons.addWidget(self._copy_result_btn)
        buttons.addWidget(self._clear_context_btn)
        buttons.addWidget(self._ai_status, 1)
        buttons.addWidget(self._send_btn)
        layout.addLayout(buttons)

        self._send_btn.clicked.connect(self._send_diagnosis)
        self._copy_result_btn.clicked.connect(self.copy_diagnosis_result)
        self._clear_context_btn.clicked.connect(self.clear_context)
        return group

    def refresh(self) -> None:
        self._file_label.setText(tr('日志文件: {_0}', _0=self._diagnostics.log_path))
        if not self.prompt_view.textCursor().hasSelection():
            text = self._diagnostics.build_prompt()
            if self.prompt_view.toPlainText() != text:
                bar = self.prompt_view.verticalScrollBar()
                value = bar.value()
                self.prompt_view.setPlainText(text)
                bar.setValue(value)

    def copy_prompt(self) -> None:
        QApplication.clipboard().setText(self._diagnostics.build_prompt())
        self._status_label.setText(tr('诊断提示词已复制'))

    def copy_raw_logs(self) -> None:
        QApplication.clipboard().setText(self._diagnostics.raw_text())
        self._status_label.setText(tr('原始日志已复制'))

    def copy_diagnosis_result(self) -> None:
        QApplication.clipboard().setText(self.history_view.toPlainText())
        self._ai_status.setText(tr('诊断结果已复制'))

    def open_log_file(self) -> None:
        path = self._diagnostics.log_path
        if path.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def clear_logs(self) -> None:
        self._diagnostics.clear()
        self.refresh()
        self._status_label.setText(tr('日志已清空'))

    def clear_context(self) -> None:
        self._ai.clear_context()
        self.history_view.clear()
        self._ai_status.setText(tr('上下文已清空'))

    def _send_diagnosis(self) -> None:
        text = self._input_view.toPlainText().strip()
        if not text:
            return
        if self._worker is not None and self._worker.isRunning():
            return

        self._append_history(tr('你'), text)
        self._input_view.clear()
        self._send_btn.setEnabled(False)
        self._ai_status.setText(tr('AI 诊断中...'))

        self._worker = DiagnosisWorker(self._ai, text, parent=self)
        self._worker.finished.connect(self._on_diagnosis_finished)
        self._worker.failed.connect(self._on_diagnosis_failed)
        self._worker.start()

    def _on_diagnosis_finished(self, answer: str) -> None:
        self._append_history('AI', answer)
        self._send_btn.setEnabled(True)
        self._ai_status.setText(tr('诊断完成，上下文已保留'))

    def _on_diagnosis_failed(self, message: str) -> None:
        self._append_history(tr('系统'), tr('诊断失败: {_0}', _0=message))
        self._send_btn.setEnabled(True)
        self._ai_status.setText(tr('诊断失败'))

    def _append_history(self, role: str, content: str) -> None:
        self.history_view.appendPlainText(f'【{role}】\n{content}\n')

    def shutdown(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            self._worker.wait(5000)
