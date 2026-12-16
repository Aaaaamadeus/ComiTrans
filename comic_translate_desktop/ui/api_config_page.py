from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from comic_translate_core.languages import SOURCE_LANGUAGES
from comic_translate_core.model_options import (
    TEMPERATURE_DEFAULT_CUSTOM,
    TEMPERATURE_MAX,
    TEMPERATURE_MIN,
    THINKING_LEVELS,
    normalize_thinking_level,
)
from comic_translate_core.signature import format_signature_text
from ..config import mask_api_key, normalize_seasonal_skin
from ..i18n import UI_LANGUAGES, tr, ui_language
from .advanced_config import AdvancedConfigSection
from .manga_components import PanelHeading
from .motion import install_tab_motion, set_reduced_motion
from .seasonal import desired_skin_name
from .theme import apply_theme, set_skin, set_themed_icon, ui_font


class ApiConfigPage(QWidget):
    save_requested = Signal()
    seasonal_skin_changed = Signal(str)
    snowfall_toggled = Signal(bool)

    def __init__(self, config: dict, parent=None):
        super().__init__(parent)
        self._config = config
        self._loading_config = False
        self._skin_controlled_externally = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        body = QFrame()
        body.setObjectName('settingsBody')
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(24, 14, 24, 0)
        body_layout.setSpacing(0)
        self._sections = QTabWidget()
        self._sections.setDocumentMode(True)
        self._sections.setAccessibleName(tr('设置分类'))
        install_tab_motion(self._sections)
        body_layout.addWidget(self._sections)
        outer.addWidget(body, 1)
        root = self._add_section(tr('翻译服务'), tr('连接你的翻译服务'), tr('配置接口、翻译方式和输出水印，保存后将在下一次任务生效。'))
        ocr_root = self._add_section(tr('文字识别'), tr('选择语言与识别方式'), tr('本地识别和自定义 OCR 均在这里配置。'))
        runtime_root = self._add_section(tr('运行与输出'), tr('安排输出与运行选项'), tr('设置默认保存位置和硬件加速。'))
        advanced_root = self._add_section(tr('详细配置'), tr('微调运行与模型细节'), tr('原先需要手动编辑 config.yaml 的选项集中在这里，保存后下一次任务生效。'))

        api_card, api_layout = self._make_card('翻译服务')
        api_form = QFormLayout()
        self._style_form(api_form)

        self._key_input = QLineEdit()
        self._key_input.setEchoMode(QLineEdit.Password)
        self._key_input.setPlaceholderText(tr('请输入 API Key，不要填模型名'))
        self._key_input.setToolTip(tr('DeepSeek / OpenAI 等平台的密钥通常以 sk- 开头'))
        self._show_key_check = QCheckBox(tr('显示密钥'))
        self._show_key_check.toggled.connect(self._toggle_key_visibility)
        key_row = QHBoxLayout()
        key_row.setSpacing(10)
        key_row.addWidget(self._key_input, 1)
        key_row.addWidget(self._show_key_check)

        self._base_input = QLineEdit()
        self._base_input.setPlaceholderText('https://api.openai.com/v1')
        self._model_input = QLineEdit()
        self._model_input.setPlaceholderText('gemini-2.5-flash')

        temp_tooltip = tr(
            '未勾选时按模型默认处理（不传 temperature）；勾选后可设置 0.00–2.00。\n'
            '温度越低译文越稳定、越贴近原文；若部分推理模型不支持自定义温度，请求时会自动移除并重试。'
        )
        self._temperature_custom = QCheckBox(tr('自定义温度'))
        self._temperature_custom.setToolTip(temp_tooltip)
        self._temperature_spin = QDoubleSpinBox()
        self._temperature_spin.setRange(TEMPERATURE_MIN, TEMPERATURE_MAX)
        self._temperature_spin.setDecimals(2)
        self._temperature_spin.setSingleStep(0.1)
        self._temperature_spin.setValue(TEMPERATURE_DEFAULT_CUSTOM)
        self._temperature_spin.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self._temperature_spin.setMinimumWidth(104)
        self._temperature_spin.setMaximumWidth(140)
        self._temperature_spin.setAccessibleName(tr('温度'))
        self._temperature_spin.setToolTip(temp_tooltip)
        self._temperature_spin.setEnabled(False)
        self._temperature_custom.toggled.connect(self._temperature_spin.setEnabled)
        temp_row = QHBoxLayout()
        temp_row.setSpacing(12)
        temp_row.addWidget(self._temperature_custom)
        temp_row.addWidget(self._temperature_spin)
        temp_row.addStretch(1)

        self._thinking_level = QComboBox()
        self._thinking_level.setAccessibleName(tr('思考程度'))
        for code, label in THINKING_LEVELS:
            self._thinking_level.addItem(tr(label), code)
        self._thinking_level.setToolTip(tr(
            '控制翻译模型的推理思考程度：关闭可显著节省 token 与耗时；模型默认不额外传参；'
            '低/中/高会按接口兼容策略发送思考级别，不支持时自动回退。'
        ))

        self._multimodal_check = QCheckBox(tr('发送整页图片辅助翻译'))
        self._multimodal_check.setToolTip(
            tr('勾选后会把整页图片发给翻译服务，结合画面翻译；默认字体在翻译页选择。字号与排版方向由本地算法决定，AI 字体判别需另行启用。')
        )

        self._font_probe_check = QCheckBox(tr('AI 字体判别（实验，默认关闭）'))
        self._font_probe_check.setToolTip(
            tr('真实漫画页实测：同一页多次运行可能给出不同判定，且每块需数千 reasoning token。\n不勾选时多模态只做翻译，字体完全交给本地算法（更稳定）。详见 docs/FONT_STYLE_STRATEGY.md §4.14。\n仅在‘自动匹配漫画风格’时运行；翻译页指定的字体优先。')
        )

        api_form.addRow('API Key', key_row)
        api_form.addRow('API Base URL', self._base_input)
        api_form.addRow(tr('翻译模型'), self._model_input)
        api_form.addRow(tr('温度'), temp_row)
        api_form.addRow(tr('思考程度'), self._thinking_level)
        api_form.addRow(tr('多模态'), self._multimodal_check)
        api_form.addRow(tr('字体判别'), self._font_probe_check)
        api_layout.addLayout(api_form)
        root.addWidget(api_card)

        watermark_card, watermark_layout = self._make_card(
            '水印与署名',
            '在每次翻译任务最后一页右下角添加 @ComiTrans 字标，可选在水印左侧添加三行横排署名；嵌字精修页也可按页单独增删水印。',
        )
        self._watermark_check = QCheckBox(tr('添加 @ComiTrans 水印（默认开启）'))
        self._watermark_check.setToolTip(tr('在每次翻译任务最后一页右下角添加 @ComiTrans 字标，嵌字精修页也可按页单独添加或去除。取消勾选并保存可关闭。'))
        watermark_layout.addWidget(self._watermark_check)
        self._signature_check = QCheckBox(tr('添加署名（位于最后一页水印左侧）'))
        self._signature_check.setToolTip(tr('开启后在每次翻译任务最后一页的水印左侧添加三行横排、左对齐的署名气泡框，可在嵌字精修页继续修改。'))
        self._signature_check.toggled.connect(self._refresh_signature_state)
        watermark_layout.addWidget(self._signature_check)

        self._signature_fields = QWidget()
        sig_form = QFormLayout(self._signature_fields)
        sig_form.setContentsMargins(20, 4, 0, 0)
        self._style_form(sig_form)
        self._signature_translator_input = QLineEdit()
        self._signature_translator_input.setPlaceholderText(tr('留空默认使用当前翻译模型名'))
        self._signature_typesetter_input = QLineEdit()
        self._signature_typesetter_input.setPlaceholderText(tr('留空仅显示 ComiTrans；填写后显示 ComiTrans+署名'))
        typesetter_row = QHBoxLayout()
        typesetter_row.setSpacing(6)
        typesetter_prefix = QLabel('ComiTrans +')
        typesetter_prefix.setProperty('muted', True)
        typesetter_row.addWidget(typesetter_prefix)
        typesetter_row.addWidget(self._signature_typesetter_input, 1)
        self._signature_proofreader_input = QLineEdit()
        self._signature_proofreader_input.setPlaceholderText(tr('留空默认沿用嵌字署名'))
        self._signature_preview = QLabel()
        self._signature_preview.setWordWrap(True)
        self._signature_preview.setProperty('muted', True)
        self._signature_preview.setTextInteractionFlags(Qt.TextSelectableByMouse)
        sig_form.addRow(tr('翻译署名'), self._signature_translator_input)
        sig_form.addRow(tr('嵌字署名'), typesetter_row)
        sig_form.addRow(tr('校对署名'), self._signature_proofreader_input)
        sig_form.addRow(tr('署名预览'), self._signature_preview)
        for field in (self._model_input, self._signature_translator_input,
                      self._signature_typesetter_input, self._signature_proofreader_input):
            field.textChanged.connect(self._refresh_signature_preview)
        watermark_layout.addWidget(self._signature_fields)
        root.addWidget(watermark_card)

        interface_card, interface_layout = self._make_card('界面语言')
        interface_form = QFormLayout()
        self._style_form(interface_form)
        self._ui_language = QComboBox()
        self._ui_language.setAccessibleName(tr('界面语言'))
        for code, name in UI_LANGUAGES:
            self._ui_language.addItem(tr(name), code)
        interface_form.addRow(tr('显示语言'), self._ui_language)
        interface_note = QLabel(tr('保存后下次启动生效，不影响漫画译文语言。'))
        interface_note.setWordWrap(True)
        interface_note.setProperty('muted', True)
        interface_layout.addLayout(interface_form)
        interface_layout.addWidget(interface_note)
        root.addWidget(interface_card)
        root.addStretch(1)

        runtime_card, runtime_layout = self._make_card('运行设置')
        runtime_form = QFormLayout()
        self._style_form(runtime_form)

        self._gpu_check = QCheckBox(tr('使用 GPU（需要本机 CUDA 可用）'))
        self._gpu_help = QPushButton(tr('GPU 安装说明与下载'))
        self._gpu_help.setProperty('role', 'utility')
        self._gpu_help.setProperty('compact', True)
        self._gpu_help.setCursor(Qt.PointingHandCursor)
        set_themed_icon(self._gpu_help, 'external-link', size=13)
        self._gpu_help.clicked.connect(self._show_gpu_setup)
        gpu_col = QVBoxLayout()
        gpu_col.setContentsMargins(0, 0, 0, 0)
        gpu_col.setSpacing(8)
        gpu_col.addWidget(self._gpu_check)
        gpu_btn_row = QHBoxLayout()
        gpu_btn_row.setContentsMargins(0, 0, 0, 0)
        gpu_btn_row.addWidget(self._gpu_help)
        gpu_btn_row.addStretch(1)
        gpu_col.addLayout(gpu_btn_row)

        self._ocr_backend = QComboBox()
        self._source_language = QComboBox()
        for code, label in SOURCE_LANGUAGES:
            self._source_language.addItem(tr(label), code)
        self._source_language.currentIndexChanged.connect(self._refresh_ocr_choices)
        self._ocr_backend.currentIndexChanged.connect(self._refresh_custom_visibility)

        self._output_input = QLineEdit()
        browse_btn = QPushButton(tr('浏览...'))
        browse_btn.setProperty('role', 'utility')
        browse_btn.setProperty('compact', True)
        browse_btn.clicked.connect(self._browse_output)
        output_row = QHBoxLayout()
        output_row.setSpacing(8)
        output_row.addWidget(self._output_input, 1)
        output_row.addWidget(browse_btn)

        self._issue_input = QLineEdit()
        self._issue_input.setPlaceholderText(tr('https://github.com/你的用户名/ComiTrans/issues'))

        self._model_info = QLabel()
        self._model_info.setObjectName('statusCallout')
        self._model_info.setFont(ui_font(12, mono=True))
        self._model_info.setWordWrap(True)
        self._model_info.setTextInteractionFlags(Qt.TextSelectableByMouse)

        runtime_form.addRow(tr('硬件'), gpu_col)
        runtime_form.addRow(tr('输出目录'), output_row)
        runtime_form.addRow(tr('Issue 链接'), self._issue_input)
        runtime_layout.addLayout(runtime_form)
        runtime_root.addWidget(runtime_card)

        appearance_card, appearance_layout = self._make_card('外观')
        appearance_form = QFormLayout()
        self._style_form(appearance_form)
        self._theme = QComboBox()
        self._theme.setAccessibleName(tr('界面主题'))
        for label, value in ((tr('跟随系统'), 'auto'), (tr('纸白（浅色）'), 'light'), (tr('夜墨（深色）'), 'dark')):
            self._theme.addItem(tr(label), value)
        self._theme.setToolTip(tr('切换后立即生效；夜墨只改变界面与画布周围，不改漫画像素与导出结果。'))
        self._theme.currentIndexChanged.connect(
            lambda: apply_theme(QApplication.instance(), self._theme.currentData()))
        appearance_form.addRow(tr('主题'), self._theme)

        self._seasonal_skin = QComboBox()
        self._seasonal_skin.setAccessibleName(tr('节日皮肤'))
        off_label = '关闭' if ui_language() == 'zh-CN' else tr('seasonal_skin.off')
        for label, value in (
            (tr('自动（12 月 20 日 – 30 日）'), 'auto'),
            (tr('始终开启'), 'on'),
            (off_label, 'off'),
        ):
            self._seasonal_skin.addItem(label, value)
        self._seasonal_skin.setToolTip(tr('只改变界面装饰，不改漫画像素与导出结果。'))
        self._seasonal_skin.currentIndexChanged.connect(self._on_seasonal_skin_changed)
        skin_col = QVBoxLayout()
        skin_col.setContentsMargins(0, 0, 0, 0)
        skin_col.setSpacing(4)
        skin_col.addWidget(self._seasonal_skin)
        skin_hint = QLabel(tr('只改变界面装饰，不改漫画像素与导出结果。'))
        skin_hint.setWordWrap(True)
        skin_hint.setProperty('muted', True)
        skin_col.addWidget(skin_hint)
        appearance_form.addRow(tr('节日皮肤'), skin_col)

        self._snowfall = QCheckBox(tr('在空白处飘雪（减少动效开启时自动停止）'))
        self._snowfall.setToolTip(tr('在空白处飘雪（减少动效开启时自动停止）'))
        self._snowfall.toggled.connect(self._on_snowfall_toggled)
        appearance_form.addRow(tr('氛围飘雪'), self._snowfall)

        self._reduced_motion = QCheckBox(tr('减少动效（关闭淡入与呼吸动画）'))
        self._reduced_motion.setToolTip(tr('开启后不再播放页面淡入与运行中呼吸动画。'))
        self._reduced_motion.toggled.connect(set_reduced_motion)
        appearance_form.addRow(tr('动效'), self._reduced_motion)
        appearance_note = QLabel(tr('跟随系统会随 Windows 深浅色自动切换。'))
        appearance_note.setWordWrap(True)
        appearance_note.setProperty('muted', True)
        appearance_layout.addLayout(appearance_form)
        appearance_layout.addWidget(appearance_note)
        runtime_root.addWidget(appearance_card)
        runtime_root.addStretch(1)

        ocr_card, ocr_layout = self._make_card('语言与引擎')
        ocr_form = QFormLayout()
        self._style_form(ocr_form)
        ocr_form.addRow(tr('原文语言'), self._source_language)
        ocr_form.addRow(tr('OCR 引擎'), self._ocr_backend)
        ocr_form.addRow(tr('本地模型'), self._model_info)
        ocr_layout.addLayout(ocr_form)
        ocr_root.addWidget(ocr_card)

        self._ppocr_group, ppocr_layout = self._make_card('韩语 / 英语本地 OCR')
        ppocr_form = QFormLayout()
        self._style_form(ppocr_form)
        self._korean_model = QLineEdit()
        self._english_model = QLineEdit()
        for label, field in ((tr('韩语模型'), self._korean_model), (tr('英语模型'), self._english_model)):
            row = QHBoxLayout()
            row.setSpacing(8)
            button = QPushButton(tr('浏览...'))
            button.setProperty('role', 'utility')
            button.setProperty('compact', True)
            button.clicked.connect(lambda _checked=False, target=field: self._browse_model(target))
            row.addWidget(field, 1)
            row.addWidget(button)
            ppocr_form.addRow(tr(label), row)
        note = QLabel(tr('使用 PP-OCRv5 ONNX 模型。模型包缺失时，按 docs/MULTILINGUAL_OCR.md 下载后选择模型文件。'))
        note.setWordWrap(True)
        note.setProperty('muted', True)
        ppocr_layout.addLayout(ppocr_form)
        ppocr_layout.addWidget(note)
        ocr_root.addWidget(self._ppocr_group)

        self._custom_group, custom_layout = self._make_card('自定义 OCR')
        custom_form = QFormLayout()
        self._style_form(custom_form)
        self._custom_language = QLineEdit()
        self._custom_language.setPlaceholderText(tr('例如 fr、de、th；选择自定义 OCR 语言时必填'))
        self._custom_language_name = QLineEdit()
        self._custom_language_name.setPlaceholderText(tr('例如 法语（可选）'))
        self._custom_protocol = QComboBox()
        self._custom_protocol.addItem(tr('标准 HTTP OCR'), 'http')
        self._custom_protocol.addItem(tr('兼容 OpenAI 的视觉模型'), 'openai')
        self._custom_url = QLineEdit()
        self._custom_url.setPlaceholderText(tr('HTTP 完整识别地址；视觉模型填写 Base URL'))
        self._custom_key = QLineEdit()
        self._custom_key.setEchoMode(QLineEdit.Password)
        self._custom_key.setPlaceholderText(tr('独立 OCR 密钥，本地无鉴权服务可留空'))
        self._custom_model = QLineEdit()
        self._custom_model.setPlaceholderText(tr('视觉模型必填；标准 HTTP 可选'))
        self._custom_timeout = QSpinBox()
        self._custom_timeout.setRange(1, 300)
        self._custom_timeout.setSuffix(tr(' 秒'))
        custom_form.addRow(tr('源语言代码'), self._custom_language)
        custom_form.addRow(tr('语言名称'), self._custom_language_name)
        custom_form.addRow(tr('接入方式'), self._custom_protocol)
        custom_form.addRow(tr('OCR 地址'), self._custom_url)
        custom_form.addRow('OCR API Key', self._custom_key)
        custom_form.addRow(tr('OCR 模型'), self._custom_model)
        custom_form.addRow(tr('请求超时'), self._custom_timeout)
        custom_note = QLabel(tr('此模式会将文本区域图片发送到配置的 OCR 服务。标准 HTTP 返回 {"text": "原文"}；完整接入协议见 docs/MULTILINGUAL_OCR.md。译文简繁在翻译页选择。'))
        custom_note.setWordWrap(True)
        custom_note.setProperty('muted', True)
        custom_layout.addLayout(custom_form)
        custom_layout.addWidget(custom_note)
        ocr_root.addWidget(self._custom_group)
        ocr_root.addStretch(1)

        self._advanced = AdvancedConfigSection(config)
        advanced_root.addWidget(self._advanced)

        footer = QFrame()
        footer.setObjectName('pageActions')
        actions = QHBoxLayout(footer)
        actions.setContentsMargins(24, 12, 24, 12)
        actions.setSpacing(10)
        self._save_btn = QPushButton(tr('保存配置'))
        self._save_btn.setProperty('role', 'primary')
        self._save_btn.setCursor(Qt.PointingHandCursor)
        self._save_status = QLabel(tr('修改后点击保存，下次任务生效'))
        self._save_status.setProperty('muted', True)
        actions.addWidget(self._save_status)
        actions.addStretch(1)
        actions.addWidget(self._save_btn)
        outer.addWidget(footer)

        self._save_btn.clicked.connect(self.save_requested)
        self.load_config(config)
        for field in self.findChildren(QLineEdit):
            field.textChanged.connect(self._mark_unsaved)
        for combo in self.findChildren(QComboBox):
            combo.currentIndexChanged.connect(self._mark_unsaved)
        for check in self.findChildren(QCheckBox):
            if check is not self._show_key_check:
                check.toggled.connect(self._mark_unsaved)
        for spin in self.findChildren(QSpinBox):
            spin.valueChanged.connect(self._mark_unsaved)
        for spin in self.findChildren(QDoubleSpinBox):
            spin.valueChanged.connect(self._mark_unsaved)

    def _add_section(self, tab_title, title, description):
        scroll = QScrollArea()
        scroll.setObjectName('settingsScroll')
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        canvas = QFrame()
        canvas.setObjectName('settingsScrollContent')
        centered = QHBoxLayout(canvas)
        centered.setContentsMargins(0, 0, 0, 0)
        content = QFrame()
        content.setObjectName('settingsScrollContent')
        content.setMaximumWidth(920)
        root = QVBoxLayout(content)
        root.setContentsMargins(16, 22, 16, 24)
        root.setSpacing(14)
        heading = PanelHeading('', title)
        root.addWidget(heading)
        hint = QLabel(tr(description))
        hint.setProperty('muted', True)
        hint.setWordWrap(True)
        root.addWidget(hint)
        centered.addStretch(1)
        centered.addWidget(content, 10)
        centered.addStretch(1)
        scroll.setWidget(canvas)
        self._sections.addTab(scroll, tr(tab_title))
        return root

    @staticmethod
    def _make_card(title: str, description: str | None = None):
        card = QFrame()
        card.setObjectName('settingsCard')
        layout = QVBoxLayout(card)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)
        heading = QLabel(tr(title))
        heading.setObjectName('cardTitle')
        heading.setFont(ui_font(14, QFont.Bold))
        layout.addWidget(heading)
        if description:
            hint = QLabel(tr(description))
            hint.setProperty('muted', True)
            hint.setWordWrap(True)
            layout.addWidget(hint)
        return card, layout

    @staticmethod
    def _style_form(form):
        form.setLabelAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        form.setRowWrapPolicy(QFormLayout.WrapLongRows)
        form.setHorizontalSpacing(22)
        form.setVerticalSpacing(12)

    def _mark_unsaved(self, *args):
        if not self._loading_config:
            self._save_status.setText(tr('有未保存的修改'))

    def set_external_skin_control(self, enabled: bool) -> None:
        """Let MainWindow / SeasonalSkinController own live skin transitions when wired."""
        self._skin_controlled_externally = bool(enabled)

    def _on_seasonal_skin_changed(self) -> None:
        setting = normalize_seasonal_skin(self._seasonal_skin.currentData())
        if not self._skin_controlled_externally:
            dismissed = self._config.get('ui_skin_dismissed_season')
            set_skin(desired_skin_name(setting=setting, dismissed_season=dismissed))
        self.seasonal_skin_changed.emit(setting)

    def _on_snowfall_toggled(self, checked: bool) -> None:
        self.snowfall_toggled.emit(bool(checked))

    def _toggle_key_visibility(self, checked: bool) -> None:
        self._key_input.setEchoMode(QLineEdit.Normal if checked else QLineEdit.Password)

    def _show_gpu_setup(self) -> None:
        from .gpu_setup_dialog import GpuSetupDialog
        dialog = GpuSetupDialog(self)
        dialog.exec()
        dialog.deleteLater()

    def _browse_output(self) -> None:
        path = QFileDialog.getExistingDirectory(self, tr('选择输出目录'), self._output_input.text())
        if path:
            self._output_input.setText(path)

    def _browse_model(self, field) -> None:
        path, _ = QFileDialog.getOpenFileName(self, tr('选择 ONNX 模型'), field.text(), tr('ONNX 模型 (*.onnx)'))
        if path:
            field.setText(tr(path))

    def _refresh_ocr_choices(self) -> None:
        previous = self._ocr_backend.currentData()
        self._ocr_backend.blockSignals(True)
        self._ocr_backend.clear()
        language = self._source_language.currentData()
        if language == 'ja':
            choices = [(tr('自动（使用已安装的日语模型）'), 'auto')]
            selected = self._config.get('ocr_backend')
            for label, value, key in (('CharSpot Small', 'charspot', 'charspot_ocr_model'),
                                      ('Baberu OCR', 'baberu', 'baberu_ocr_model'),
                                      ('manga-ocr', 'manga-ocr', 'ocr_model')):
                directory = self._config.get(key)
                if (directory and Path(directory).is_dir()) or selected == value or (value == 'manga-ocr' and selected == 'manga'):
                    choices.append((label, value))
        elif language in ('ko', 'en'):
            choices = [(tr('自动（PP-OCRv5 本地识别）'), 'auto')]
        else:
            choices = []
        for label, value in choices + [(tr('自定义 OCR'), 'custom')]:
            self._ocr_backend.addItem(tr(label), value)
        index = self._ocr_backend.findData(previous)
        self._ocr_backend.setCurrentIndex(max(0, index))
        self._ocr_backend.blockSignals(False)
        self._refresh_custom_visibility()

    def _refresh_custom_visibility(self) -> None:
        if not hasattr(self, '_custom_group'):
            return
        self._custom_group.setVisible(self._ocr_backend.currentData() == 'custom')
        custom_language = self._source_language.currentData() == 'custom'
        self._custom_language.setEnabled(custom_language)
        self._custom_language_name.setEnabled(custom_language)
        self._ppocr_group.setVisible(self._source_language.currentData() in ('ko', 'en') and self._ocr_backend.currentData() != 'custom')

    def load_config(self, config: dict) -> None:
        self._loading_config = True
        self._config = config
        self._key_input.clear()
        self._ui_language.setCurrentIndex(max(0, self._ui_language.findData(config.get('ui_language', 'zh-CN'))))
        if config.get('api_key'):
            self._key_input.setPlaceholderText(tr('当前密钥: {_0}', _0=mask_api_key(config['api_key'])))
        self._base_input.setText(config.get('api_base_url', ''))
        self._model_input.setText(config.get('translation_model', ''))
        temperature = config.get('temperature')
        custom_temp = temperature is not None
        self._temperature_custom.setChecked(custom_temp)
        self._temperature_spin.setEnabled(custom_temp)
        self._temperature_spin.setValue(float(temperature) if custom_temp else TEMPERATURE_DEFAULT_CUSTOM)
        thinking_level = normalize_thinking_level(
            config.get('thinking_level'),
            disable_thinking=config.get('disable_thinking', True),
        )
        self._thinking_level.setCurrentIndex(max(0, self._thinking_level.findData(thinking_level)))
        self._multimodal_check.setChecked(bool(config.get('multimodal', False)))
        self._font_probe_check.setChecked(bool(config.get('multimodal_font_probe', False)))
        self._gpu_check.setChecked(bool(config.get('use_gpu', True)))
        self._source_language.setCurrentIndex(max(0, self._source_language.findData(config.get('source_language', 'ja'))))
        self._refresh_ocr_choices()
        backend = str(config.get('ocr_backend') or 'auto')
        backend = {'manga': 'manga-ocr', 'ppocr': 'auto'}.get(backend, backend)
        backend_index = self._ocr_backend.findData(backend)
        self._ocr_backend.setCurrentIndex(max(0, backend_index))
        self._korean_model.setText(config.get('korean_ocr_model', ''))
        self._english_model.setText(config.get('english_ocr_model', ''))
        self._custom_language.setText(config.get('custom_source_language') or '')
        self._custom_language_name.setText(config.get('custom_source_language_name') or '')
        self._custom_protocol.setCurrentIndex(max(0, self._custom_protocol.findData(config.get('custom_ocr_protocol', 'http'))))
        self._custom_url.setText(config.get('custom_ocr_url') or '')
        self._custom_key.setText(config.get('custom_ocr_api_key') or '')
        self._custom_model.setText(config.get('custom_ocr_model') or '')
        self._custom_timeout.setValue(int(config.get('custom_ocr_timeout') or 60))
        self._advanced.load_config(config)
        self._refresh_custom_visibility()
        self._output_input.setText(config.get('page_output_dir', ''))
        self._watermark_check.setChecked(bool(config.get('watermark_enabled', True)))
        self._signature_check.setChecked(bool(config.get('signature_enabled', False)))
        self._signature_translator_input.setText(config.get('signature_translator') or '')
        self._signature_typesetter_input.setText(config.get('signature_typesetter') or '')
        self._signature_proofreader_input.setText(config.get('signature_proofreader') or '')
        self._refresh_signature_state()
        self._output_input.setToolTip(self._output_input.text())
        self._output_input.setCursorPosition(len(self._output_input.text()))
        self._issue_input.setText(config.get('issue_url', ''))
        self._theme.blockSignals(True)
        self._theme.setCurrentIndex(max(0, self._theme.findData(config.get('ui_theme', 'auto'))))
        self._theme.blockSignals(False)
        self._seasonal_skin.blockSignals(True)
        self._seasonal_skin.setCurrentIndex(
            max(0, self._seasonal_skin.findData(normalize_seasonal_skin(config.get('ui_seasonal_skin', 'auto'))))
        )
        self._seasonal_skin.blockSignals(False)
        self._snowfall.blockSignals(True)
        self._snowfall.setChecked(bool(config.get('ui_snowfall', True)))
        self._snowfall.blockSignals(False)
        self._reduced_motion.blockSignals(True)
        self._reduced_motion.setChecked(bool(config.get('ui_reduced_motion', False)))
        self._reduced_motion.blockSignals(False)
        self._model_info.setText(
            tr('CharSpot Small: {_4}\n检测: {_0}\nBaberu OCR: {_1}\nmanga-ocr: {_2}\n修复: {_3}',
               _4=config.get('charspot_ocr_model', ''), _0=config.get('detector_model', ''),
               _1=config.get('baberu_ocr_model', ''), _2=config.get('ocr_model', ''),
               _3=config.get('lama_model', ''))
        )
        self._loading_config = False
        self._save_status.setText(tr('修改后点击保存，下次任务生效'))

    def _refresh_signature_state(self) -> None:
        self._signature_fields.setEnabled(self._signature_check.isChecked())
        self._refresh_signature_preview()

    def _refresh_signature_preview(self) -> None:
        text = format_signature_text({
            'signature_translator': self._signature_translator_input.text(),
            'signature_typesetter': self._signature_typesetter_input.text(),
            'signature_proofreader': self._signature_proofreader_input.text(),
            'translation_model': self._model_input.text(),
        })
        self._signature_preview.setText(text)

    def values(self) -> dict:
        thinking_level = self._thinking_level.currentData() or "off"
        data = {
            'ui_language': self._ui_language.currentData(),
            'ui_language_selected': True,
            'api_base_url': self._base_input.text().strip(),
            'translation_model': self._model_input.text().strip(),
            'temperature': round(self._temperature_spin.value(), 2) if self._temperature_custom.isChecked() else None,
            'thinking_level': thinking_level,
            'disable_thinking': thinking_level == 'off',
            'multimodal': self._multimodal_check.isChecked(),
            'multimodal_font_probe': self._font_probe_check.isChecked(),
            'watermark_enabled': self._watermark_check.isChecked(),
            'signature_enabled': self._signature_check.isChecked(),
            'signature_translator': self._signature_translator_input.text().strip(),
            'signature_typesetter': self._signature_typesetter_input.text().strip(),
            'signature_proofreader': self._signature_proofreader_input.text().strip(),
            'use_gpu': self._gpu_check.isChecked(),
            'ocr_backend': self._ocr_backend.currentData(),
            'source_language': self._source_language.currentData(),
            'korean_ocr_model': self._korean_model.text().strip(),
            'english_ocr_model': self._english_model.text().strip(),
            'custom_source_language': self._custom_language.text().strip(),
            'custom_source_language_name': self._custom_language_name.text().strip(),
            'custom_ocr_protocol': self._custom_protocol.currentData(),
            'custom_ocr_url': self._custom_url.text().strip(),
            'custom_ocr_api_key': self._custom_key.text().strip(),
            'custom_ocr_model': self._custom_model.text().strip(),
            'custom_ocr_timeout': self._custom_timeout.value(),
            'page_output_dir': self._output_input.text().strip(),
            'issue_url': self._issue_input.text().strip(),
            'ui_theme': self._theme.currentData(),
            'ui_seasonal_skin': normalize_seasonal_skin(self._seasonal_skin.currentData()),
            'ui_snowfall': self._snowfall.isChecked(),
            'ui_reduced_motion': self._reduced_motion.isChecked(),
        }
        data.update(self._advanced.values())
        key = self._key_input.text().strip()
        if key:
            data['api_key'] = key
        return data

    def mark_saved(self) -> None:
        self._save_status.setText(tr('配置已保存'))
