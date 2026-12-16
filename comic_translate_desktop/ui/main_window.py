from __future__ import annotations
from ..i18n import tr, ui_language

from html import escape
from pathlib import Path
import json
import random
import hashlib
import uuid

from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QPropertyAnimation,
    QRect,
    QRectF,
    QSize,
    Qt,
    QSettings,
    QSignalBlocker,
    QElapsedTimer,
    QTimer,
    QThread,
    QUrl,
    QVariantAnimation,
)
from PySide6.QtGui import (
    QDesktopServices,
    QDragEnterEvent,
    QDropEvent,
    QIcon,
    QImageReader,
    QPainter,
    QPixmap,
    QFontMetrics,
)
from PySide6.QtWidgets import (
    QApplication,
    QSizePolicy,
    QStackedWidget,
    QAbstractItemView,
    QComboBox,
    QCheckBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QGridLayout,
    QLabel,
    QLineEdit,
    QLayout,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QScrollArea,
    QPushButton,
    QSplitter,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import isValid

from comic_translate_core.pipeline_settings import apply_runtime_settings
from .. import config as app_config
from ..config import config_fingerprint, missing_models, save_ai_config
from ..productivity import nonnegative_number, terminology_projects
from .workflow_dialogs import TerminologyDialog, TrialDialog, UsageDialog
from comic_translate_core.languages import SOURCE_LANGUAGES, validate_ocr_config
from comic_translate_core.chinese import TARGET_LANGUAGES, target_language_name
from comic_translate_core.layout_options import VERTICAL_ALIGNMENTS
from ..diagnostics import Diagnostics
from ..pdf_utils import render_pdf_preview
from ..cbz import PROJECT_EXTS, render_cbz_preview
from ..pdf_project import project_link_path
from ..worker import BatchWorker
from .api_config_page import ApiConfigPage
from .editor_page import EditorPage
from .error_log_page import ErrorLogPage
from .step_panel import StepPanel
from .theme import (
    apply_theme,
    brand_font,
    refresh_style,
    set_skin,
    set_themed_icon,
    skin_asset_path,
    theme_changed,
)
from .halftone import COMPACT_BREAKPOINT, draw_tone
from .festive import (
    CelebrationOverlay,
    GarlandStrip,
    SnowfallOverlay,
    attach_brand_ornament,
    is_christmas_decor,
)
from .seasonal import SeasonalNoticeCard, SeasonalSkinController, desired_skin_name
from .motion import (
    STANDARD,
    SlidingNavUnderline,
    StatusShimmerOverlay,
    fade_in,
    install_list_motion,
    install_stack_motion,
    install_tab_motion,
    play_reveal_overlay,
    play_slide_overlay,
    reduced_motion,
    set_pulse,
    set_reduced_motion,
)
from .window_chrome import apply_window_chrome, watch_window_chrome
from .preview import ImagePreview
from .log_panel import LogPanel
from .font_picker import TranslationFontPicker
from .color_picker import TextColorPicker
from .manga_components import (
    FestiveBadgeIcon,
    PanelHeading,
    StageFocus,
    attach_festive_list_overlay,
    draw_holly_sprig,
    draw_santa_hat,
)
from .step_panel import STAGE_LABELS, STAGE_ORDER
from .star_prompt import StarPrompt, STAR_PROMPT_PROBABILITY


IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
DOCUMENT_EXTS = IMAGE_EXTS | PROJECT_EXTS


class _DropZoneDecorOverlay(QWidget):
    """Mouse-transparent Christmas Santa hat & holly corner overlay for the queue drop zone."""

    def __init__(self, drop_zone: QWidget, host: QWidget) -> None:
        super().__init__(host)
        self._drop_zone = drop_zone
        self._host = host
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setFocusPolicy(Qt.NoFocus)
        self.setGeometry(host.rect())
        host.installEventFilter(self)
        drop_zone.installEventFilter(self)
        theme_changed.changed.connect(self._refresh)
        self.show()
        self.raise_()

    def _refresh(self, *_args) -> None:
        if not isValid(self) or not isValid(self._host):
            return
        if self.geometry() != self._host.rect():
            self.setGeometry(self._host.rect())
        self.raise_()
        self.update()

    def eventFilter(self, watched, event) -> bool:
        if watched in (self._host, self._drop_zone) and isValid(self) and isValid(self._host):
            if event.type() in (QEvent.Resize, QEvent.Move, QEvent.Show, QEvent.Hide, QEvent.LayoutRequest):
                self._refresh()
        return super().eventFilter(watched, event)

    def hat_rect(self) -> QRectF:
        """Return the perched top-right Santa hat rect relative to host."""
        r = QRectF(self._drop_zone.geometry())
        hat_size = 24.0
        x = min(float(self.width()) - hat_size - 1.0, r.right() - 17.0)
        y = max(1.0, r.top() - 11.0)
        return QRectF(x, y, hat_size, hat_size)

    def holly_rect(self) -> QRectF:
        """Return the bottom-left holly corner rect relative to host."""
        r = QRectF(self._drop_zone.geometry())
        holly_size = 18.0
        x = max(1.0, r.left() - 4.0)
        y = min(float(self.height()) - holly_size - 1.0, r.bottom() - 14.0)
        return QRectF(x, y, holly_size, holly_size)

    def paintEvent(self, event) -> None:
        if not is_christmas_decor() or not isValid(self._drop_zone) or not self._drop_zone.isVisible():
            return
        r = self._drop_zone.geometry()
        if r.width() < 40 or r.height() < 40:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        draw_santa_hat(p, self.hat_rect(), angle_deg=16.0)
        draw_holly_sprig(p, self.holly_rect())
        p.end()


class _TopBarFrame(QFrame):
    """Top navigation bar that adds a subtle snow-eave halftone edge in Christmas mode."""

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if not is_christmas_decor():
            return
        w, h = self.width(), self.height()
        if w <= 24 or h <= 16:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setOpacity(0.24)
        draw_tone(
            painter,
            QRectF(0, 0, w, min(14.0, h * 0.24)),
            compact=w < COMPACT_BREAKPOINT,
            profile='snow',
            direction='left',
        )
        painter.end()


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(tr('ComiTrans 本地漫画翻译'))
        self.setWindowIcon(QIcon(str(app_config.ICON_PATH)))
        self._ui_settings = QSettings()
        self._last_outputs = self._load_last_outputs()
        self._opening_all_results = False
        self._pref_animating = False
        self._pref_animation = None
        self._stop_requested = False
        self._active_task_id = None
        self._warmup_task_id = None
        self._task_clock = QElapsedTimer()
        self._elapsed_timer = QTimer(self)
        self._elapsed_timer.setInterval(1000)
        self._elapsed_timer.timeout.connect(self._update_elapsed)
        self._warmup_timer = QTimer(self)
        self._warmup_timer.setSingleShot(True)
        self._warmup_timer.setTimerType(Qt.CoarseTimer)
        self._warmup_timer.setInterval(1800)
        self._warmup_timer.timeout.connect(self._start_warmup)
        self._warmup_scheduled = False
        self.resize(1440, 900)
        screen = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1440, int(screen.width() * .94)), min(900, int(screen.height() * .94)))
        self.setAcceptDrops(True)

        self.config = app_config.load_ai_config()
        set_reduced_motion(self.config.get('ui_reduced_motion', False))
        self.pipeline = None
        self.pipeline_fingerprint = None
        self.worker = None
        self.warmup_worker = None
        self.results = {}
        self.diagnostics = Diagnostics()
        self._prompt_refresh_timer = QTimer(self)
        self._prompt_refresh_timer.setSingleShot(True)
        self._prompt_refresh_timer.setInterval(300)
        self._prompt_refresh_timer.timeout.connect(self._refresh_error_page)

        self._build_ui()
        watch_window_chrome(self)
        self._pending_seasonal_notice: str | None = None
        self._celebrated_batch_id = None
        self._active_window_icon_path = app_config.ICON_PATH
        central = self.centralWidget()
        self._snowfall = SnowfallOverlay(central)
        self._snowfall.set_enabled(bool(self.config.get('ui_snowfall', True)))
        self._register_snowfall_exclusions()
        self._celebration = CelebrationOverlay(central)
        self._star_prompt = StarPrompt(central)
        self._seasonal_notice = SeasonalNoticeCard(central)
        self._snowfall.register_exclusion_widget(self._star_prompt)
        self._snowfall.register_exclusion_widget(self._seasonal_notice)
        self._seasonal_controller = SeasonalSkinController(
            setting=self.config.get('ui_seasonal_skin', 'auto'),
            dismissed_season=self.config.get('ui_skin_dismissed_season'),
            notice_season=self.config.get('ui_skin_notice_season'),
            apply_callback=self._apply_seasonal_skin,
            persist_callback=self._persist_seasonal_updates,
            parent=self,
        )
        self._seasonal_controller.notice_requested.connect(self._on_seasonal_notice_requested)
        self._seasonal_notice.switch_back_requested.connect(self._on_seasonal_switch_back)
        theme_changed.changed.connect(self._on_festive_theme_changed)
        self._festive_theme_connected = True
        self._seasonal_controller.start()
        self._sync_festive_shell()
        self._append_log(tr('本地客户端已就绪。'))
        if self.config["api_key"] and self.config["api_key"] == self.config["translation_model"]:
            self._append_log(tr('警告：API Key 与模型名相同，看起来把模型名填到了密钥栏。'))
        self._update_actions()

    def _build_ui(self) -> None:
        initial_skin = desired_skin_name(
            setting=self.config.get('ui_seasonal_skin', 'auto'),
            dismissed_season=self.config.get('ui_skin_dismissed_season'),
        )
        apply_theme(QApplication.instance(), self.config.get('ui_theme', 'auto'), skin=initial_skin)
        central = QWidget()
        central.setObjectName("appRoot")
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setSizeConstraint(QLayout.SetNoConstraint)
        self.layout().setSizeConstraint(QLayout.SetNoConstraint)
        self.setMinimumSize(820, 480)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        top_bar = _TopBarFrame()
        top_bar.setObjectName("topBar")
        self._top_bar = top_bar
        header = QHBoxLayout(top_bar)
        self._header_layout = header
        header.setContentsMargins(20, 10, 20, 10)
        header.setSpacing(8)
        title = QLabel('ComiTrans')
        title.setObjectName("brandTitle")
        self._brand_title = title
        title.setFont(brand_font(40))
        title.setContentsMargins(0, 0, 12, 0)
        self._brand_ornament = attach_brand_ornament(title)
        header.addWidget(title)
        header.addSpacing(8)
        self._nav_auto = QPushButton(tr('01  自动处理'))
        self._nav_editor = QPushButton(tr('02  嵌字精修'))
        for button in (self._nav_auto, self._nav_editor):
            button.setCheckable(True)
            button.setProperty("role", "nav")
            header.addWidget(button)
        header.addStretch()
        self.update_button = QPushButton(tr('有更新'))
        self.update_button.setObjectName('updateIndicator')
        self.update_button.setProperty('role', 'primary')
        self.update_button.setCursor(Qt.PointingHandCursor)
        self.update_button.hide()
        header.addWidget(self.update_button, 0, Qt.AlignVCenter)
        self._topbar_festive_badge = FestiveBadgeIcon('santa-hat', size=18, angle_deg=-10.0, parent=top_bar)
        self._topbar_festive_badge.setObjectName('topbarFestiveBadge')
        self._topbar_festive_badge.setVisible(is_christmas_decor())
        header.addWidget(self._topbar_festive_badge, 0, Qt.AlignVCenter)
        self.status_pill = QFrame()
        self.status_pill.setObjectName('statusPill')
        self.status_pill.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        self.status_pill.setMinimumWidth(96)
        self.status_pill.setMaximumWidth(190)
        self._status_shimmer = StatusShimmerOverlay(self.status_pill)
        pill_layout = QHBoxLayout(self.status_pill)
        pill_layout.setContentsMargins(8, 4, 10, 4)
        pill_layout.setSpacing(6)
        self._status_dot = QLabel()
        self._status_dot.setObjectName('statusDot')
        self._status_dot.setFixedSize(8, 8)
        self._status_dot.setProperty('state', 'idle')
        pill_layout.addWidget(self._status_dot)
        self.status_label = QLabel(tr('就绪'))
        self.status_label.setObjectName('statusText')
        self.status_label.setProperty('state', 'idle')
        self.status_label.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        pill_layout.addWidget(self.status_label)
        header.addWidget(self.status_pill)
        self._stop_btn = QPushButton(tr('□ 停止任务'))
        self._stop_btn.setToolTip(tr('请求停止，等待后台安全收尾'))
        header.addWidget(self._stop_btn)
        self._settings_btn = QPushButton(tr('设置'))
        self._logs_btn = QPushButton(tr('诊断'))
        self._output_btn = QPushButton(tr('输出目录'))
        self._issue_btn = QPushButton(tr('反馈'))
        for button, tooltip in ((self._settings_btn, tr('翻译服务、OCR、模型与默认输出')), (self._logs_btn, tr('日志文件与 AI 诊断')), (self._output_btn, tr('打开输出目录')), (self._issue_btn, tr('打开反馈页面'))):
            button.setProperty("role", "utility" if button in (self._settings_btn, self._logs_btn) else "quiet")
            button.setProperty("compact", True)
            button.setToolTip(tr(tooltip))
            button.setAccessibleName(tr(tooltip))
            header.addWidget(button)
        self._settings_btn.setCheckable(True)
        self._logs_btn.setCheckable(True)
        self._more_btn = QToolButton()
        self._more_btn.setText(tr('更多'))
        self._more_btn.setProperty("role", "quiet")
        self._more_btn.setPopupMode(QToolButton.InstantPopup)
        more_menu = QMenu(self._more_btn)
        more_menu.addAction(tr('设置'), self._show_api_config)
        more_menu.addAction(tr('诊断'), self._show_error_log)
        more_menu.addAction(tr('打开输出目录'), self._open_output_dir)
        more_menu.addAction(tr('反馈问题'), self._open_issue)
        self._more_btn.setMenu(more_menu)
        header.addWidget(self._more_btn)
        root.addWidget(top_bar)
        top_bar.installEventFilter(self)
        central.installEventFilter(self)
        # Position GarlandStrip as a mouse-transparent floating overlay along top_bar's bottom edge
        # so it drapes cleanly without clipping nav labels or stealing vertical space at 820x480.
        self._garland_strip = GarlandStrip(central)
        self._garland_strip.setVisible(is_christmas_decor())
        self.tabs = QStackedWidget()
        self.translate_tab = QWidget()
        auto_layout = QVBoxLayout(self.translate_tab)
        auto_layout.setContentsMargins(0, 0, 0, 0)
        auto_layout.setSpacing(0)
        self.queue_splitter = QSplitter(Qt.Horizontal)
        self.queue_splitter.setHandleWidth(8)
        self.queue_splitter.setChildrenCollapsible(False)
        self.queue_splitter.addWidget(self._build_file_panel())
        self.queue_splitter.addWidget(self._build_work_panel())
        self.queue_splitter.setStretchFactor(0, 0)
        self.queue_splitter.setStretchFactor(1, 1)
        self.queue_splitter.setSizes([256, 1136])
        auto_layout.addWidget(self.queue_splitter, 1)
        self.tabs.addWidget(self.translate_tab)
        self.api_config_page = ApiConfigPage(self.config)
        self.api_config_page.set_external_skin_control(True)
        self.api_config_page.save_requested.connect(self._save_api_config)
        self.api_config_page.seasonal_skin_changed.connect(self._on_seasonal_skin_setting_changed)
        self.api_config_page.snowfall_toggled.connect(self._on_snowfall_setting_toggled)
        self.tabs.addWidget(self.api_config_page)
        self.error_log_page = ErrorLogPage(self.diagnostics)
        self.tabs.addWidget(self.error_log_page)
        self.editor_page = EditorPage()
        self.tabs.addWidget(self.editor_page)
        root.addWidget(self.tabs, 1)
        install_stack_motion(self.tabs)
        self._apply_compact_layout()
        self._nav_auto.clicked.connect(lambda: self.tabs.setCurrentWidget(self.translate_tab))
        self._nav_editor.clicked.connect(lambda: self.tabs.setCurrentWidget(self.editor_page))
        self._nav_auto.setChecked(True)
        self._nav_underline = SlidingNavUnderline(top_bar, [self._nav_auto, self._nav_editor])
        self.tabs.currentChanged.connect(self._on_tab_changed)
        self._add_btn.clicked.connect(self._choose_files)
        self._folder_btn.clicked.connect(self._choose_folder)
        self._settings_btn.clicked.connect(self._show_api_config)
        self._logs_btn.clicked.connect(self._show_error_log)
        self._output_btn.clicked.connect(self._open_output_dir)
        self._issue_btn.clicked.connect(self._open_issue)
        self._start_btn.clicked.connect(self._start_translation)
        self._stop_btn.clicked.connect(self._stop_translation)
        for key, splitter in (("queue", self.queue_splitter), ("previewLog", self.work_splitter)):
            state = self._ui_settings.value(f"ui/{key}")
            if state is not None:
                splitter.restoreState(state)
        self._log_toggle.setChecked(self._ui_settings.value("ui/logVisible", True, type=bool))
        preferences_visible = self._ui_settings.value("ui/preferencesVisible", False, type=bool)
        self._pref_toggle.blockSignals(True)
        self._pref_toggle.setChecked(preferences_visible)
        self._pref_toggle.blockSignals(False)
        self._pref_toggle.setArrowType(Qt.DownArrow if preferences_visible else Qt.RightArrow)
        self._pref_container.setVisible(preferences_visible)
        self._apply_compact_layout()

    def _build_file_panel(self) -> QWidget:
        group = QFrame()
        group.setObjectName("queuePanel")
        group.setMinimumWidth(200)
        group.setMaximumWidth(320)
        layout = QVBoxLayout(group)
        layout.setContentsMargins(16, 8, 16, 16)
        layout.setSpacing(10)
        self._queue_layout = layout
        heading = PanelHeading("01", tr('漫画队列'), sidebar=True)
        layout.addWidget(heading)
        self._file_count_label = QLabel(tr('0 个文件'))
        self._file_selection_label = QLabel(tr('支持图片、PDF 与 CBZ'))
        self._file_selection_label.setProperty("muted", True)
        layout.addWidget(self._file_count_label)
        layout.addWidget(self._file_selection_label)
        self._drop_zone = QFrame()
        self._drop_zone.setObjectName("dropZone")
        self._drop_zone.setProperty("dragActive", False)
        drop = QVBoxLayout(self._drop_zone)
        drop.setContentsMargins(8, 12, 8, 12)
        label = QLabel(tr('拖入漫画或文件夹'))
        self._drop_title = label
        label.setObjectName("dropTitle")
        label.setAlignment(Qt.AlignCenter)
        drop.addWidget(label)
        self._add_btn = QPushButton(tr('添加文件'))
        set_themed_icon(self._add_btn, 'plus')
        self._add_btn.setProperty('role', 'chip')
        self._folder_btn = QPushButton(tr('添加文件夹'))
        set_themed_icon(self._folder_btn, 'folder')
        self._folder_btn.setProperty("role", "chip")
        drop.addWidget(self._add_btn)
        drop.addWidget(self._folder_btn)
        hint = QLabel('PNG / JPG / WEBP / BMP / PDF / CBZ')
        hint.setObjectName("dropHint")
        hint.setWordWrap(True)
        self._drop_hint = hint
        drop.addWidget(hint)
        layout.addWidget(self._drop_zone)
        self._drop_zone_decor = _DropZoneDecorOverlay(self._drop_zone, group)
        self.file_list = QListWidget()
        self.file_list.setIconSize(QSize(48, 64))
        self.file_list.setWordWrap(True)
        self.file_list.setTextElideMode(Qt.ElideMiddle)
        self.file_list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.file_list.setAccessibleName(tr('漫画文件队列'))
        self.file_list.itemSelectionChanged.connect(self._on_file_selection)
        install_list_motion(self.file_list)
        self._file_list_festive = attach_festive_list_overlay(self.file_list, hat_corner='top-left')
        layout.addWidget(self.file_list, 1)
        buttons = QHBoxLayout()
        self._remove_btn = QPushButton(tr('移除选中'))
        self._clear_btn = QPushButton(tr('清空'))
        for button in (self._remove_btn, self._clear_btn):
            button.setProperty("compact", True)
            button.setProperty("role", "chip")
            buttons.addWidget(button)
        layout.addLayout(buttons)
        self._remove_btn.clicked.connect(self._remove_selected)
        self._clear_btn.clicked.connect(self._clear_files)
        return group

    def _build_work_panel(self) -> QWidget:
        group = QFrame()
        group.setObjectName("workPanel")
        group.setMinimumWidth(580)
        layout = QVBoxLayout(group)
        layout.setContentsMargins(24, 20, 24, 16)
        layout.setSpacing(10)
        self._work_layout = layout
        self._elapsed_label = QLabel(tr('批量翻译 · 输出{_0}', _0=tr(target_language_name(self.config.get('target_language')))))
        self._elapsed_label.setProperty("muted", True)
        control_card = QFrame()
        control_card.setObjectName("controlCard")
        control_card.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        self._control_card = control_card
        control_layout = QVBoxLayout(control_card)
        control_layout.setContentsMargins(0, 0, 0, 6)
        control_layout.setSpacing(4)
        self._control_bar = QWidget()
        self._control_bar.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        self._control_grid = QGridLayout(self._control_bar)
        self._control_grid.setContentsMargins(0, 0, 0, 0)
        self._control_grid.setHorizontalSpacing(10)
        self._control_grid.setVerticalSpacing(4)
        self._controls_mode = None
        self._language_controls = QWidget()
        control_row = QGridLayout(self._language_controls)
        self._language_grid = control_row
        control_row.setContentsMargins(0, 0, 0, 0)
        control_row.setSpacing(6)
        self._source_caption = QLabel(tr('原文语言'))
        control_row.addWidget(self._source_caption, 0, 0)
        self._source_language = QComboBox()
        self._source_language.setMinimumWidth(100)
        self._source_language.setMaximumWidth(130)
        for code, label in SOURCE_LANGUAGES:
            self._source_language.addItem(tr(label), code)
        self._source_language.setCurrentIndex(max(0, self._source_language.findData(self.config.get("source_language", "ja"))))
        self._source_language.setToolTip(tr('其它语言可在设置中接入自定义 OCR'))
        self._source_language.currentIndexChanged.connect(self._change_source_language)
        control_row.addWidget(self._source_language, 0, 1)
        self._language_arrow = QLabel('→')
        self._language_arrow.setProperty('muted', True)
        self._language_arrow.setAccessibleName(tr('翻译方向'))
        control_row.addWidget(self._language_arrow, 0, 2)
        self._target_caption = QLabel(tr('译文'))
        control_row.addWidget(self._target_caption, 0, 3)
        self._target_language = QComboBox()
        self._target_language.setAccessibleName(tr('译文简繁切换'))
        self._target_language.setMinimumWidth(170 if ui_language() == 'en' else 140 if ui_language() == 'ja' else 110)
        self._target_language.setMaximumWidth(200 if ui_language() == 'en' else 160 if ui_language() == 'ja' else 140)
        for code, label in TARGET_LANGUAGES:
            self._target_language.addItem(tr(label), code)
        self._target_language.setCurrentIndex(max(0, self._target_language.findData(self.config.get('target_language', 'zh-Hans'))))
        self._target_language.setToolTip(tr('选择简体中文或繁體中文，自动保存并用于后续翻译。'))
        self._target_language.currentIndexChanged.connect(self._change_target_language)
        control_row.addWidget(self._target_language, 0, 4)
        self._pref_toggle = QToolButton()
        self._pref_toggle.setText(tr('翻译偏好'))
        self._pref_toggle.setCheckable(True)
        self._pref_toggle.setArrowType(Qt.RightArrow)
        self._pref_toggle.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self._pref_toggle.setProperty("role", "quiet")
        self._quick_options = QWidget()
        quick_layout = QHBoxLayout(self._quick_options)
        quick_layout.setContentsMargins(0, 0, 0, 0)
        quick_layout.setSpacing(10)
        self._cuda_toggle = QCheckBox(tr('CUDA 加速'))
        self._cuda_toggle.setChecked(self.config['use_gpu'])
        self._cuda_toggle.setToolTip(tr('下次任务生效。自动检测模式会按 CUDA 是否可用选择模型。'))
        self._cuda_toggle.toggled.connect(self._toggle_cuda)
        cuda_note = tr(
            'CUDA 快速检测器在 GPU 上检测更快，能用笔画像素限定擦除范围。日漫样本中文字框覆盖较少，漏检处可能留字。\n\n'
            '轻量双图检测器在 CPU 上检测更快，日漫样本中文字框覆盖更全。它靠文字框和文字行定位，复杂底纹或描边仍可能漏擦。\n\n'
            '两套方案共用背景修补流程，主要区别在于擦除范围。')
        self._cuda_help = QLabel('?')
        self._cuda_help.setObjectName('cudaHelp')
        self._cuda_help.setFixedSize(18, 18)
        self._cuda_help.setAlignment(Qt.AlignCenter)
        self._cuda_help.setAccessibleName(tr('检测器与修补说明'))
        self._cuda_help.setAccessibleDescription(cuda_note)
        self._cuda_help.setToolTip('<p>' + '</p><p>'.join(escape(cuda_note).split('\n\n')) + '</p>')
        cuda_layout = QHBoxLayout()
        cuda_layout.setSpacing(4)
        cuda_layout.addWidget(self._cuda_toggle)
        cuda_layout.addWidget(self._cuda_help, 0, Qt.AlignVCenter)
        quick_layout.addLayout(cuda_layout)
        quick_layout.addWidget(self._pref_toggle)
        control_row.setColumnStretch(5, 1)
        self._control_divider = QFrame()
        self._control_divider.setObjectName('optionDivider')
        self._control_divider.setFrameShape(QFrame.VLine)
        self._control_divider.setFixedWidth(1)
        self._language_stacked = False
        self._start_btn = QPushButton(tr('开始翻译'))
        self._start_btn.setProperty("role", "primary")
        self._last_usage_report = None
        self._trial_outputs = []
        self._usage_report_timer = QTimer(self)
        self._usage_report_timer.setSingleShot(True)
        self._usage_report_timer.timeout.connect(self._show_usage)
        self._trial_btn = QPushButton(tr('试译'))
        self._trial_btn.setProperty('compact', True)
        self._trial_btn.setToolTip(tr('先翻译队列开头的 1–3 页，查看效果和消耗'))
        self._trial_btn.clicked.connect(self._start_trial)
        self._usage_btn = QPushButton(tr('消耗'), self)
        self._usage_btn.setProperty('compact', True)
        self._usage_btn.setToolTip(tr('查看本次翻译 token 用量并设置估算单价'))
        self._usage_btn.clicked.connect(self._show_usage)
        self._usage_btn.setEnabled(False)
        self._usage_btn.hide()
        self._task_menu_btn = QToolButton()
        self._task_menu_btn.setText(tr('任务'))
        self._task_menu_btn.setProperty('compact', True)
        self._task_menu_btn.setProperty('role', 'utility')
        self._task_menu_btn.setProperty('menuButton', True)
        self._task_menu_btn.setPopupMode(QToolButton.InstantPopup)
        self._task_menu = QMenu(self._task_menu_btn)
        self._task_menu.setToolTipsVisible(True)
        self._task_work_info = self._task_menu.addAction(tr('未启用作品术语库'))
        self._task_work_info.setEnabled(False)
        self._task_terms_action = self._task_menu.addAction(tr('作品术语库'), self._edit_terminology)
        self._task_menu.addSeparator()
        self._task_usage_action = self._task_menu.addAction(tr('翻译消耗'), self._show_usage)
        self._task_usage_action.setEnabled(False)
        self._task_menu_btn.setMenu(self._task_menu)
        self._run_controls = QWidget()
        run_row = QHBoxLayout(self._run_controls)
        run_row.setContentsMargins(0, 0, 0, 0)
        run_row.setSpacing(6)
        for button in (self._task_menu_btn, self._trial_btn, self._start_btn):
            run_row.addWidget(button)
        self._output_controls = QWidget()
        output_row = QHBoxLayout(self._output_controls)
        output_row.setContentsMargins(0, 0, 0, 0)
        output_row.setSpacing(6)
        self._output_label = QLabel(tr('输出目录'))
        output_row.addWidget(self._output_label)
        self._output_dir_input = QLineEdit(str(self.config.get("page_output_dir", "")))
        self._output_dir_input.setMinimumWidth(100)
        self._output_dir_input.setCursorPosition(len(self._output_dir_input.text()))
        self._output_dir_input.setToolTip(self._output_dir_input.text())
        self._output_dir_input.textChanged.connect(self._output_dir_input.setToolTip)
        self._browse_output_btn = QPushButton(tr('浏览'))
        self._browse_output_btn.setProperty("compact", True)
        self._browse_output_btn.clicked.connect(self._browse_output_dir)
        output_row.addWidget(self._output_dir_input, 1)
        output_row.addWidget(self._browse_output_btn)
        control_layout.addWidget(self._control_bar)
        self._font_picker = TranslationFontPicker(self.config)
        self._font_picker.selection_changed.connect(self._change_translation_font)
        self._pref_container = QScrollArea()
        self._pref_container.setObjectName('prefContainer')
        self._pref_container.setWidgetResizable(True)
        self._pref_container.setFrameShape(QFrame.NoFrame)
        self._pref_container.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._pref_container.setVisible(False)
        pref_content = QWidget()
        pref_content.setObjectName('prefContent')
        self._pref_content = pref_content
        self._pref_container.setWidget(pref_content)
        pref_layout = QVBoxLayout(pref_content)
        pref_layout.setContentsMargins(0, 10, 0, 4)
        pref_layout.setSpacing(10)
        pref_layout.addWidget(self._font_picker)

        left_panel = QWidget()
        left_layout = QVBoxLayout(left_panel)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(8)
        color_row = QHBoxLayout()
        color_label = QLabel(tr('文字颜色'))
        color_label.setMinimumWidth(76)
        color_row.addWidget(color_label)
        self._translation_color = TextColorPicker(self.config.get('text_color'))
        self._translation_color.setAccessibleName(tr('译文默认文字颜色'))
        self._translation_color.color_changed.connect(self._change_translation_color)
        color_row.addWidget(self._translation_color)
        color_row.addStretch(1)
        left_layout.addLayout(color_row)
        alignment_row = QHBoxLayout()
        alignment_label = QLabel(tr('竖排列对齐'))
        alignment_label.setMinimumWidth(76)
        alignment_row.addWidget(alignment_label)
        self._translation_alignment = QComboBox()
        self._translation_alignment.setAccessibleName(tr('译文默认竖排列对齐'))
        self._translation_alignment.setMinimumWidth(140)
        self._translation_alignment.setMaximumWidth(180)
        for value, label in VERTICAL_ALIGNMENTS:
            self._translation_alignment.addItem(tr(label), value)
        self._translation_alignment.setCurrentIndex(self._translation_alignment.findData(self.config['vertical_alignment']))
        self._translation_alignment.setToolTip(tr('自动保存，下次翻译生效；竖排各列按最长列的顶部或底部对齐，整组文字保持居中。横排不受影响。'))
        self._translation_alignment.currentIndexChanged.connect(self._change_translation_alignment)
        alignment_row.addWidget(self._translation_alignment)
        alignment_row.addStretch(1)
        left_layout.addLayout(alignment_row)

        self._retain_translation_context = QCheckBox(tr('保留上下文缓存'))
        self._retain_translation_context.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        self._retain_translation_context.setChecked(self.config.get('retain_translation_context', False))
        self._retain_translation_context.setToolTip(tr('开启后多次翻译沿用同一上下文，并锁定断点续传；仅在任务开始时检查。'))
        left_layout.addWidget(self._retain_translation_context)
        context_hint = QLabel(tr('上下文始终参与翻译。关闭后，下次任务开始前清空前文；缓存仍会保存。'))
        context_hint.setObjectName('translationContextHint')
        context_hint.setWordWrap(True)
        context_hint.setMaximumWidth(520)
        context_hint.setProperty('muted', True)
        left_layout.addWidget(context_hint)

        self._resume_enabled = QCheckBox(tr('断点续传：跳过已完成页面'))
        self._resume_enabled.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        self._resume_enabled.setChecked(self.config.get('resume_enabled', True))
        self._resume_enabled.setToolTip(tr('中断后重新添加原文件并使用同一输出目录，即可继续。取消勾选将从头翻译。'))
        self._resume_enabled.toggled.connect(self._save_translation_preferences)
        left_layout.addWidget(self._resume_enabled)
        self._sync_context_retention()
        self._retain_translation_context.toggled.connect(self._context_retention_changed)

        self._pref_scroll_value = 0
        self._pref_save_error = False
        preference_status = QHBoxLayout()
        self._pref_status = QLabel(tr('设置会自动保存'))
        self._pref_status.setWordWrap(True)
        self._pref_status.setProperty('muted', True)
        self._pref_retry = QPushButton(tr('重试保存'))
        self._pref_retry.setProperty('compact', True)
        self._pref_retry.setVisible(False)
        self._pref_retry.clicked.connect(self._save_translation_preferences)
        preference_status.addWidget(self._pref_status, 1)
        preference_status.addWidget(self._pref_retry)
        left_layout.addLayout(preference_status)
        left_layout.addStretch(1)

        right_panel = QWidget()
        right_layout = QVBoxLayout(right_panel)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(8)
        prompt_panel = QVBoxLayout()
        prompt_panel.setSpacing(4)
        prompt_label = QLabel(tr('背景提示词'))
        prompt_label.setProperty("muted", True)
        self._prompt_input = QPlainTextEdit()
        self._prompt_input.setObjectName('prefInput')
        self._prompt_input.setPlaceholderText(
            tr('可填写故事背景、世界观、人物关系、语气风格等，翻译时会自动附加到提示词中')
        )
        self._prompt_input.setMinimumHeight(62)
        self._prompt_input.setMaximumHeight(72)
        prompt_panel.addWidget(prompt_label)
        prompt_panel.addWidget(self._prompt_input)

        names_panel = QVBoxLayout()
        names_panel.setSpacing(4)
        names_label = QLabel(tr('中文人名（每行一个，AI 会自动对照）'))
        names_label.setProperty("muted", True)
        names_label.setWordWrap(True)
        self._names_input = QPlainTextEdit()
        self._names_input.setObjectName('prefInput')
        self._names_input.setPlaceholderText(tr('例如：\n路飞\n娜美\n索隆'))
        self._names_input.setMinimumHeight(62)
        self._names_input.setMaximumHeight(72)
        names_header = QHBoxLayout()
        names_header.addWidget(names_label, 1)
        self._terminology_btn = QPushButton(tr('作品术语库'))
        self._terminology_btn.setProperty('compact', True)
        self._terminology_btn.clicked.connect(self._edit_terminology)
        names_header.addWidget(self._terminology_btn)
        names_panel.addLayout(names_header)
        names_panel.addWidget(self._names_input)
        self._terminology_summary = QLabel()
        self._terminology_summary.setWordWrap(True)
        self._terminology_summary.setProperty('muted', True)
        self._refresh_terminology_summary()
        names_panel.addWidget(self._terminology_summary)
        right_layout.addLayout(prompt_panel)
        right_layout.addLayout(names_panel)
        right_layout.addStretch(1)

        self._pref_columns = QHBoxLayout()
        self._pref_columns.setSpacing(24)
        self._pref_columns.addWidget(left_panel, 3)
        self._pref_columns.addWidget(right_panel, 2)
        pref_layout.addLayout(self._pref_columns)

        self._prompt_input.setPlainText(self.config.get("translation_prompt", ""))
        self._names_input.setPlainText(self.config.get("chinese_names", ""))
        self._pref_toggle.toggled.connect(self._toggle_preferences)
        self._pref_save_timer = QTimer(self)
        self._pref_save_timer.setSingleShot(True)
        self._pref_save_timer.setInterval(400)
        self._pref_save_timer.timeout.connect(self._save_translation_preferences)
        self._prompt_input.textChanged.connect(self._schedule_save_preferences)
        self._names_input.textChanged.connect(self._schedule_save_preferences)


        control_layout.addWidget(self._pref_container)
        layout.addWidget(control_card)
        self._output_dir_input.editingFinished.connect(self._apply_output_dir)
        self.stage_focus = StageFocus()
        self.stage_label = self.stage_focus._detail
        self._progress_label = QLabel(tr('0 / 0 个文件'))
        self._progress_label.setProperty("muted", True)
        self._page_progress_label = QLabel(tr('页数待确定'))
        self._page_progress_label.setProperty("muted", True)
        progress_header = QHBoxLayout()
        progress_header.addWidget(self.stage_focus, 1)
        progress_header.addWidget(self._page_progress_label)
        progress_header.addWidget(self._progress_label)
        layout.addLayout(progress_header)
        self.step_panel = StepPanel()
        self._sync_step_panel_config()
        layout.addWidget(self.step_panel)
        content_header = QHBoxLayout()
        preview_label = PanelHeading("02", tr('检查结果'))
        content_header.addWidget(preview_label, 1)
        content_header.addWidget(self._elapsed_label)
        self._edit_result_btn = QPushButton(tr('进入精修 →'))
        self._edit_result_btn.setProperty("compact", True)
        self._edit_result_btn.setProperty("role", "chip")
        self._edit_result_btn.clicked.connect(lambda: self.tabs.setCurrentWidget(self.editor_page))
        content_header.addWidget(self._edit_result_btn)
        self._edit_all_btn = QPushButton(tr('一键精修'))
        self._edit_all_btn.setProperty("compact", True)
        self._edit_all_btn.setProperty("role", "chip")
        self._edit_all_btn.clicked.connect(self._open_all_in_editor)
        content_header.addWidget(self._edit_all_btn)
        self._log_toggle = QToolButton()
        self._log_toggle.setText(tr('详细日志'))
        self._log_toggle.setCheckable(True)
        self._log_toggle.setChecked(True)
        self._log_toggle.setArrowType(Qt.DownArrow)
        self._log_toggle.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self._log_toggle.setProperty("role", "quiet")
        self._log_toggle.toggled.connect(self._toggle_log_panel)
        content_header.addWidget(self._log_toggle)
        layout.addLayout(content_header)
        self.preview_tabs = QTabWidget()
        self.preview_tabs.setDocumentMode(True)
        self.original_view = ImagePreview(import_action=True)
        self.original_view.import_requested.connect(self._choose_files)
        self.result_view = ImagePreview(illustration='studio-editor-v1.png')
        self.preview_tabs.addTab(self.original_view, tr('原图'))
        self.preview_tabs.addTab(self.result_view, tr('译图'))
        install_tab_motion(self.preview_tabs)
        self._log_panel = LogPanel(self.diagnostics.log_path)
        self.log_view = self._log_panel.view
        self.work_splitter = QSplitter(Qt.Vertical)
        self.work_splitter.setHandleWidth(8)
        self.work_splitter.setChildrenCollapsible(False)
        self.work_splitter.addWidget(self.preview_tabs)
        self.work_splitter.addWidget(self._log_panel)
        self.work_splitter.setStretchFactor(0, 1)
        self.work_splitter.setStretchFactor(1, 0)
        self.work_splitter.setSizes([420, 220])
        layout.addWidget(self.work_splitter, 1)
        return group

    def _browse_output_dir(self) -> None:
        path = QFileDialog.getExistingDirectory(self, tr('选择输出目录'), self._output_dir_input.text())
        if path:
            self._output_dir_input.setText(path)
            self._apply_output_dir()

    def _apply_output_dir(self) -> None:
        value = self._output_dir_input.text().strip()
        if not value:
            return
        if value == str(self.config.get("page_output_dir", "")):
            return
        self.config["page_output_dir"] = value
        try:
            app_config.save_ai_config({"page_output_dir": value})
        except Exception:
            return
        if hasattr(self, "api_config_page"):
            self.api_config_page._output_input.setText(value)
        self._append_log(tr('输出目录已更新: {_0}', _0=value))

    def _change_source_language(self) -> None:
        language = self._source_language.currentData()
        # Each built-in language has its own automatic model route.
        self.config = save_ai_config({"source_language": language, "ocr_backend": "custom" if language == "custom" else "auto"})
        self.pipeline = None
        self.pipeline_fingerprint = None
        self.api_config_page.load_config(self.config)
        self._append_log(tr('被翻译语言已切换为 {_0}，将在下次翻译时加载对应 OCR。', _0=self._source_language.currentText()))
        if language == "custom":
            self.api_config_page._sections.setCurrentIndex(1)
            self.tabs.setCurrentWidget(self.api_config_page)

    def _change_translation_font(self, reference: str) -> None:
        try:
            updated = save_ai_config({'translation_font': reference})
        except OSError as exc:
            self._font_picker.load_config(self.config)
            self._font_picker.show_error(tr('字体选择未保存：{_0}', _0=exc))
            return
        self.config = updated
        self.editor_page.set_translation_fonts(updated)
        self._append_log(tr('译文字体已保存：{_0}，下次翻译生效。', _0=self._font_picker.combo.currentText()))

    def _sync_cuda_toggle(self) -> None:
        with QSignalBlocker(self._cuda_toggle):
            self._cuda_toggle.setChecked(self.config['use_gpu'])

    def _toggle_cuda(self, enabled: bool) -> None:
        if self.worker is not None or self.warmup_worker is not None:
            self._sync_cuda_toggle()
            return
        try:
            self.config = save_ai_config({'use_gpu': enabled})
        except OSError as exc:
            self._sync_cuda_toggle()
            self._set_status(tr('CUDA 设置未保存'), 'error')
            self._append_log(tr('CUDA 设置未保存：{_0}', _0=exc))
            return
        self.pipeline = None
        self.pipeline_fingerprint = None
        with QSignalBlocker(self.api_config_page._gpu_check):
            self.api_config_page._gpu_check.setChecked(enabled)
        self.editor_page.set_repair_config(self.config)
        message = tr('下次任务将尝试 CUDA 加速') if enabled else tr('下次任务将使用 CPU')
        self._set_status(message, 'ready')
        self._append_log(message)

    def _change_target_language(self) -> None:
        target = self._target_language.currentData()
        try:
            updated = save_ai_config({'target_language': target})
        except OSError as exc:
            self._target_language.blockSignals(True)
            self._target_language.setCurrentIndex(max(0, self._target_language.findData(self.config.get('target_language', 'zh-Hans'))))
            self._target_language.blockSignals(False)
            self._set_status(tr('译文简繁选择未保存'), 'error')
            self._append_log(tr('译文简繁选择未保存：{_0}', _0=exc))
            return
        self.config = updated
        if self.pipeline is not None:
            self.pipeline.target_language = updated['target_language']
        self._font_picker.load_config(updated)
        self._elapsed_label.setText(tr('批量翻译 · 输出{_0}', _0=tr(target_language_name(target))))
        self._append_log(tr('译文已切换为 {_0}，下次翻译生效。', _0=tr(target_language_name(target))))

    def _change_translation_color(self, color) -> None:
        try:
            updated = save_ai_config({'text_color': color or ''})
        except OSError as exc:
            self._translation_color.set_color(self.config.get('text_color'))
            self._set_status(tr('文字颜色未保存'), 'error')
            self._append_log(tr('文字颜色未保存：{error}', error=str(exc)))
            return
        self.config = updated
        if self.pipeline is not None:
            self.pipeline.text_color = updated['text_color']
        self._append_log(tr('译文颜色已保存，下次翻译生效。'))

    def _change_translation_alignment(self) -> None:
        value = self._translation_alignment.currentData()
        try:
            updated = save_ai_config({'vertical_alignment': value})
        except OSError as exc:
            self._translation_alignment.blockSignals(True)
            self._translation_alignment.setCurrentIndex(self._translation_alignment.findData(self.config['vertical_alignment']))
            self._translation_alignment.blockSignals(False)
            self._set_status(tr('竖排列对齐未保存'), 'error')
            self._append_log(tr('竖排列对齐未保存：{_0}', _0=exc))
            return
        self.config = updated
        if self.pipeline is not None:
            self.pipeline.vertical_alignment = updated['vertical_alignment']
        self._append_log(tr('译文竖排列对齐已保存：{_0}，下次翻译生效。', _0=self._translation_alignment.currentText()))

    def _expand_document_paths(self, paths) -> tuple[list[Path], int]:
        documents: list[Path] = []
        skipped = 0
        for raw in paths:
            if not raw:
                continue
            path = Path(raw)
            if path.is_dir():
                try:
                    children = sorted(
                        child
                        for child in path.rglob("*")
                        if child.is_file() and child.suffix.lower() in DOCUMENT_EXTS
                    )
                except OSError:
                    skipped += 1
                    continue
                documents.extend(children)
            elif path.is_file() and path.suffix.lower() in DOCUMENT_EXTS:
                documents.append(path)
            else:
                skipped += 1
        return documents, skipped

    def _add_paths(self, paths) -> None:
        if self.worker is not None and self.worker.isRunning():
            return
        documents, skipped = self._expand_document_paths(paths)
        existing = {
            self.file_list.item(i).data(Qt.UserRole)
            for i in range(self.file_list.count())
        }
        added = 0
        duplicates = 0
        first_added = None
        for path in documents:
            key = str(path.resolve())
            if key in existing:
                duplicates += 1
                continue
            icon = self._thumbnail_icon(path)
            item = QListWidgetItem(icon, path.name)
            item.setData(Qt.UserRole, key)
            item.setData(Qt.UserRole + 1, path.name)
            item.setToolTip(str(path))
            item.setText(tr('○ 等待\n{_0}', _0=path.name))
            item.setSizeHint(QSize(180, 92))
            self.file_list.addItem(item)
            if first_added is None:
                first_added = item
            existing.add(key)
            added += 1
        if added:
            self._append_log(tr('已添加 {_0} 个文件。', _0=added))
            self.file_list.setCurrentItem(first_added)
            self.tabs.setCurrentWidget(self.translate_tab)
        if duplicates or skipped:
            details = []
            if duplicates:
                details.append(tr('{_0} 个重复项', _0=duplicates))
            if skipped:
                details.append(tr('{_0} 个不支持的项目', _0=skipped))
            self._append_log(tr('已跳过{_0}。', _0='、'.join(details)))
        if added and self.step_panel._task_phase != 'idle':
            self.step_panel.reset()
        self._sync_step_panel_queue()
        self._update_actions()

    def _thumbnail_icon(self, path: Path) -> QIcon:
        suffix = path.suffix.lower()
        if suffix in PROJECT_EXTS:
            try:
                preview = render_cbz_preview if suffix == '.cbz' else render_pdf_preview
                return QIcon(QPixmap.fromImage(preview(path, QSize(96, 96))))
            except Exception:
                return QIcon()
        reader = QImageReader(str(path))
        reader.setAutoTransform(True)
        reader.setScaledSize(QSize(96, 96))
        image = reader.read()
        if not image.isNull():
            return QIcon(QPixmap.fromImage(image))
        return QIcon()

    def _choose_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            tr('选择漫画文件'),
            "",
            tr('漫画文件 (*.png *.jpg *.jpeg *.webp *.bmp *.pdf *.cbz);;图片文件 (*.png *.jpg *.jpeg *.webp *.bmp);;PDF 文件 (*.pdf);;CBZ 文件 (*.cbz)'),
        )
        self._add_paths(paths)

    def _choose_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, tr('选择漫画文件夹'), "")
        if not folder:
            return
        self._add_paths([folder])

    def _all_files(self) -> list[Path]:
        return [
            Path(self.file_list.item(i).data(Qt.UserRole))
            for i in range(self.file_list.count())
        ]

    def _on_file_selection(self) -> None:
        items = self.file_list.selectedItems()
        if not items:
            self.original_view.clear(tr('选择文件后显示原图'))
            self.result_view.clear(tr('处理完成后显示译文'))
            self._update_actions()
            return
        key = items[-1].data(Qt.UserRole)
        self.original_view.set_image(key)
        output = self.results.get(key)
        if output:
            self.result_view.set_image(output)
        else:
            self.result_view.clear(tr('处理完成后显示译文'))
        self._update_actions()

    def _remove_selected(self) -> None:
        items = list(self.file_list.selectedItems())
        if not items:
            return
        next_row = min(self.file_list.row(items[0]), self.file_list.count() - len(items) - 1)
        for item in items:
            key = item.data(Qt.UserRole)
            self.results.pop(key, None)
            self.file_list.takeItem(self.file_list.row(item))
        if self.file_list.count():
            self.file_list.setCurrentRow(max(0, next_row))
        else:
            self.original_view.clear(tr('选择文件后显示原图'))
            self.result_view.clear(tr('处理完成后显示译文'))
            self.step_panel.reset()
        if added and self.step_panel._task_phase != 'idle':
            self.step_panel.reset()
        self._sync_step_panel_queue()
        self._update_actions()

    def _clear_files(self) -> None:
        self.file_list.clear()
        self.results.clear()
        self.original_view.clear(tr('选择文件后显示原图'))
        self.result_view.clear(tr('处理完成后显示译文'))
        self.stage_label.setText(tr('尚未开始'))
        self._progress_label.setText(tr('0 / 0 个文件'))
        self._page_progress_label.setText(tr('页数待确定'))
        self.step_panel.reset()
        self._sync_step_panel_queue()
        if self.warmup_worker is None:
            self._set_status(tr('等待任务'), "idle")
        self._update_actions()

    def _set_status(self, text: str, state: str = "idle") -> None:
        self.status_label.setText(text)
        self.status_label.setProperty("state", state)
        self._status_dot.setProperty("state", state)
        refresh_style(self.status_label)
        refresh_style(self._status_dot)
        active_work = state in ('running', 'warming', 'stopping')
        active_prop = 'true' if active_work else 'false'
        if self.status_pill.property('active') != active_prop:
            self.status_pill.setProperty('active', active_prop)
            refresh_style(self.status_pill)
        if hasattr(self, '_status_shimmer'):
            self._status_shimmer.set_active(active_work)
        set_pulse(self._status_dot, state in ('running', 'warming'))
        self.status_label.setAccessibleName(tr(text))
        self.status_pill.setToolTip(tr(text))
        if state not in ('running', 'stopping'):
            self.stage_focus.set_stage('—', text, self.stage_label.text())

    def _update_elapsed(self):
        if self._task_clock.isValid():
            seconds = self._task_clock.elapsed() // 1000
            self._elapsed_label.setText(tr('耗时 {_0:02d}:{_1:02d}', _0=seconds // 60, _1=seconds % 60))

    def _start_warmup(self) -> None:
        self._warmup_timer.stop()
        if self.pipeline is not None or self.warmup_worker is not None:
            return
        self.warmup_worker = BatchWorker(
            [],
            Path(self.config["page_output_dir"]),
            self.config,
            parent=self,
        )
        self._warmup_task_id = self.warmup_worker.task_id
        self.warmup_worker.log.connect(self._append_log)
        self.warmup_worker.log.connect(self._on_warmup_log)
        self.warmup_worker.pipeline_ready.connect(self._on_pipeline_ready)
        self.warmup_worker.finished.connect(self._on_warmup_finished)
        # Let the first paint and normal input handling win over model I/O.
        self.warmup_worker.start(QThread.LowPriority)
        self.stage_label.setText(tr('正在加载本地模型，可先添加待处理文件'))
        self._progress_label.setText(tr('模型预热'))
        self._set_status(tr('模型准备中'), "warming")
        self._update_actions()
        self._append_log(tr('正在预热 AI 管线...'))

    def _on_warmup_log(self, message: str) -> None:
        if message and not message.startswith("["):
            self.stage_label.setText(tr(message))

    def _on_warmup_finished(self, success: int, failed: int) -> None:
        if self.warmup_worker is not None:
            self.warmup_worker.wait()
            self.warmup_worker.deleteLater()
        self.warmup_worker = None
        self._progress_label.setText(tr('0 / 0 个文件'))
        self._page_progress_label.setText(tr('页数待确定'))
        if self.pipeline is None:
            self.stage_label.setText(tr('模型初始化未完成，请在报错日志中查看原因'))
            self._set_status(tr('模型准备失败'), "error")
        else:
            self.stage_label.setText(tr('模型已就绪，添加文件后即可开始'))
            self._set_status(tr('模型已就绪'), "ready")
        self._update_actions()

    def _start_translation(self, checked=False, *, trial_pages=0) -> None:
        if self.worker is not None or self.warmup_worker is not None:
            return
        self._warmup_timer.stop()
        self._stop_requested = False
        files = self._all_files()
        if not files:
            self._set_status(tr('请先添加文件'), "warning")
            return

        self._apply_output_dir()
        self.step_panel.reset()
        self._sync_step_panel_config()
        self._sync_step_panel_queue()
        if not self._save_translation_preferences():
            self._set_status(tr('偏好未保存，请重试'), 'error')
            return
        missing = missing_models(self.config)
        if missing:
            detail = "\n".join(missing)
            QMessageBox.warning(
                self,
                tr('OCR 或模型尚未就绪'),
                tr('请先完成以下配置再开始翻译：\n\n{_0}', _0=detail),
            )
            return

        if (
            not self.config["api_key"]
            or not self.config["api_base_url"]
            or not self.config["translation_model"]
        ):
            QMessageBox.warning(
                self,
                tr('翻译 API 未配置'),
                tr('请先填写 API Key、Base URL 和翻译模型。\n未连接翻译 API 时不会生成伪装成译文的输出文件。'),
            )
            self._set_status(tr('需要配置翻译 API'), "warning")
            self._show_api_config()
            return

        output_dir = Path(self.config["page_output_dir"])
        fingerprint = config_fingerprint(self.config)
        if self.pipeline is None or self.pipeline_fingerprint != fingerprint:
            self.pipeline = None

        self._trial_outputs = []
        worker_config = dict(self.config)
        if trial_pages:
            worker_config.update(trial_page_limit=trial_pages, resume_enabled=False,
                                 retain_translation_context=False)
            output_dir = output_dir / 'trial' / uuid.uuid4().hex[:12]
        for index in range(self.file_list.count() if not trial_pages else 0):
            item = self.file_list.item(index)
            key = item.data(Qt.UserRole)
            item.setText(tr('○ 等待\n{_0}', _0=item.data(Qt.UserRole + 1) or Path(key).name))
            self.results.pop(key, None)

        self.worker = BatchWorker(
            files,
            output_dir,
            worker_config,
            pipeline=self.pipeline,
            parent=self,
        )
        self._active_task_id = self.worker.task_id
        self._celebrated_batch_id = None
        self._warmup_task_id = None
        self.worker.progress.connect(self._on_progress)
        self.worker.log.connect(self._append_log)
        self.worker.stage_event.connect(self._on_stage_event)
        self.worker.workflow_event.connect(self._on_workflow_event)
        self.worker.page_progress.connect(self._on_page_progress)
        self.worker.pipeline_ready.connect(self._on_pipeline_ready)
        self.worker.image_done.connect(self._on_image_done)
        self.worker.image_failed.connect(self._on_image_failed)
        self.worker.finished.connect(self._on_finished)
        self._task_clock.start()
        self._elapsed_timer.start()
        self.worker.start()

        self._progress_label.setText(f'0 / {len(files)}')
        self._page_progress_label.setText(tr('页数待确定'))
        self.stage_label.setText(tr('任务已创建，正在准备第一份文件'))
        self._set_running(True)

    def _start_trial(self):
        if self.worker is not None or self.warmup_worker is not None or not self._all_files():
            return
        dialog = TrialDialog(self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._start_translation(trial_pages=dialog.pages.value())
        dialog.deleteLater()

    def _refresh_terminology_summary(self):
        project = terminology_projects(self.config.get('terminology_projects')).get(
            self.config.get('terminology_project', ''))
        self._terminology_summary.setText(
            tr('当前作品：{_0} · {_1} 个译名 · AI 自动匹配', _0=project['name'], _1=len(project['terms']))
            if project else tr('未启用作品术语库'))
        summary = self._terminology_summary.text()
        self._task_work_info.setText(QFontMetrics(self._task_menu.font()).elidedText(summary, Qt.ElideRight, 420))
        self._task_work_info.setToolTip(summary)
        self._task_menu_btn.setToolTip(summary)

    def _edit_terminology(self):
        if self.worker is not None:
            return
        dialog = TerminologyDialog(self.config, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            try:
                self.config = save_ai_config(dialog.values())
                self._refresh_terminology_summary()
            except OSError as exc:
                QMessageBox.warning(self, tr('保存失败'), str(exc))
        dialog.deleteLater()

    def _pricing_scope(self):
        return hashlib.sha256((str(self.config.get('api_base_url', '')) + '\n'
                               + str(self.config.get('translation_model', ''))).encode()).hexdigest()

    def _show_usage(self):
        if not self._last_usage_report:
            return
        report = self._last_usage_report
        raw = self.config.get('usage_pricing', {})
        pricing = raw if raw.get('scope') == report.get('scope') else {}
        pricing = {**pricing, 'input': nonnegative_number(pricing.get('input')),
                   'output': nonnegative_number(pricing.get('output'))}
        dialog = UsageDialog(report, pricing, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            try:
                self.config = save_ai_config({'usage_pricing': {**dialog.pricing(), 'scope': report.get('scope')}})
            except OSError as exc:
                QMessageBox.warning(self, tr('保存失败'), str(exc))
            if dialog.action == 'edit':
                self._nav_editor.click()
                self.editor_page.request_import(report.get('outputs', []))
            elif dialog.action == 'full':
                self._start_translation()
        dialog.deleteLater()

    def _stop_translation(self) -> None:
        if self.worker and self.worker.isRunning():
            self._stop_requested = True
            self.worker.stop()
            self._stop_btn.setEnabled(False)
            self._set_status(tr('正在停止'), "stopping")
            self.stage_label.setText(tr('正在安全停止当前任务…'))

    def _set_running(self, running: bool) -> None:
        if hasattr(self, '_seasonal_controller'):
            self._seasonal_controller.set_busy(running)
        if running:
            self._star_prompt.dismiss()
            if hasattr(self, '_celebration'):
                self._celebration.dismiss()
            self._set_status(tr('正在翻译'), "running")
            self.stage_focus.set_stage('—', tr('准备处理'), self.stage_label.text())
        self._update_actions()

    def _update_actions(self) -> None:
        running = self.worker is not None
        warming = self.warmup_worker is not None and self.warmup_worker.isRunning()
        count = self.file_list.count()
        selected_count = len(self.file_list.selectedItems())
        self._start_btn.setText(tr('开始翻译（{_0}）', _0=count) if count else tr('开始翻译'))
        self._start_btn.setEnabled(not running and not warming and count > 0)
        self._trial_btn.setEnabled(not running and not warming and count > 0)
        self._usage_btn.setEnabled(not running and bool(self._last_usage_report))
        self._task_menu_btn.setEnabled(not running)
        self._task_terms_action.setEnabled(not running)
        self._task_usage_action.setEnabled(not running and bool(self._last_usage_report))
        self._stop_btn.setVisible(running)
        self._stop_btn.setEnabled(running and not self._stop_requested)
        self._add_btn.setEnabled(not running)
        self._folder_btn.setEnabled(not running)
        self.original_view.import_button.setEnabled(not running)
        self._output_dir_input.setEnabled(not running)
        self._browse_output_btn.setEnabled(not running)
        self._font_picker.setEnabled(not running and not warming)
        self._translation_color.setEnabled(not running and not warming)
        self._pref_container.setEnabled(not running)
        self._settings_btn.setEnabled(not running)
        self._remove_btn.setEnabled(not running and selected_count > 0)
        self._clear_btn.setEnabled(not running and count > 0)
        self.api_config_page.setEnabled(not running and not warming)
        self._source_language.setEnabled(not running and not warming)
        self._cuda_toggle.setEnabled(not running and self.warmup_worker is None)
        self._target_language.setEnabled(not running and not warming)
        self._translation_alignment.setEnabled(not running and not warming)
        self._file_count_label.setText(tr('{_0} 个文件', _0=count))
        compact_pref = self.height() < 680 and self._pref_toggle.isChecked()
        self.step_panel.setVisible((count > 0 or running) and not compact_pref)
        self.stage_focus.setVisible((count > 0 or running or warming) and not compact_pref)
        self._page_progress_label.setVisible((count > 0 or running) and not compact_pref)
        self._progress_label.setVisible((count > 0 or running) and not compact_pref)
        self._file_selection_label.setText(
            tr('已选 {_0} 个', _0=selected_count) if selected_count else tr('支持图片、PDF 与 CBZ')
        )
        selected = self.file_list.selectedItems()
        output = self.results.get(selected[-1].data(Qt.UserRole)) if selected else None
        self._edit_result_btn.setEnabled(bool(output and (
            Path(output).suffix.lower() not in PROJECT_EXTS or project_link_path(output).is_file())))
        self._edit_result_btn.setToolTip(tr('精修已生成的结果') if self._edit_result_btn.isEnabled() else tr('请选择已完成且带精修资料的结果'))
        editable = self._editable_outputs()
        self._edit_all_btn.setEnabled(bool(editable) and not running)
        self._edit_all_btn.setToolTip(
            tr('把上次任务的全部结果加入嵌字精修列表') if editable
            else tr('上次任务还没有可精修的结果'))
        if warming:
            self._start_btn.setToolTip(tr('本地模型正在准备，完成后即可开始'))
        elif not count:
            self._start_btn.setToolTip(tr('请先添加漫画文件'))
        else:
            self._start_btn.setToolTip(tr('开始处理当前列表中的 {_0} 个文件', _0=count))

    def _on_progress(self, done: int, total: int, message: str) -> None:
        self._progress_label.setText(tr('{_0} / {_1} 个文件', _0=done, _1=total))
        self.stage_label.setText(tr(message))

    def _sync_step_panel_config(self) -> None:
        if hasattr(self, 'step_panel'):
            self.step_panel.set_pipeline_config(
                max_workers=int(self.config.get('max_workers') or 4),
                retain_context=bool(self.config.get('retain_translation_context', False)),
                resume_enabled=bool(self.config.get('resume_enabled', True)),
            )

    def _sync_step_panel_queue(self) -> None:
        if hasattr(self, 'step_panel'):
            names = [
                self.file_list.item(i).data(Qt.UserRole + 1) or Path(self.file_list.item(i).data(Qt.UserRole)).name
                for i in range(self.file_list.count())
            ]
            self.step_panel.set_queued_files(len(names), names)

    def _on_workflow_event(self, event) -> None:
        if self.worker is None or event.get('task_id') != self.worker.task_id:
            return
        self.step_panel.consume_workflow_event(event)
        if event.get('type') == 'publish' and event.get('state') == 'running':
            title = tr('打包译文 CBZ') if event.get('output_format') == 'CBZ' else tr('合成译文 PDF')
            self.stage_focus.set_stage('07', title, event.get('document_name', ''))

    def _on_stage_event(self, event) -> None:
        if self.worker is None or event['task_id'] != self.worker.task_id:
            return
        self.step_panel.consume_event(event)
        number = f"{STAGE_ORDER.index(event['stage']) + 1:02d}" if event['stage'] in STAGE_ORDER else '×'
        state_label = {'running': tr('运行中'), 'done': tr('完成'), 'failed': tr('失败'), 'skipped': tr('已跳过'), 'cancelled': tr('已取消')}[event['state']]
        self.stage_focus.set_stage(number, tr(STAGE_LABELS.get(event['stage'], '当前页面')) + ' · ' + state_label, event['page_label'])
        detail = tr(event['message'])
        if (ui_language() != 'zh-CN' and detail == event['message']
                and any('\u3400' <= char <= '\u9fff' for char in detail)):
            # Core libraries retain original diagnostics; UI state uses stable
            # stage/state codes, never guesses translations of arbitrary data.
            detail = f"{event['page_label']} · {state_label}"
        self.stage_label.setText(detail)
        self.stage_label.setToolTip(tr(event['message']))
        index = event['document_index']
        if not self.worker._trial_limit and 0 < index <= self.file_list.count():
            item = self.file_list.item(index - 1)
            state = {'failed': tr('⊠ 失败'), 'cancelled': tr('— 已取消')}.get(event['state'], tr('◉ 处理中'))
            item.setText(f'{state}\n{item.data(Qt.UserRole + 1)}')

    def _on_page_progress(self, done, total):
        self._page_progress_label.setText(tr('已处理 {_0} / {_1} 页', _0=done, _1=total))

    def _on_pipeline_ready(self, pipeline) -> None:
        self.pipeline = pipeline
        self.pipeline_fingerprint = config_fingerprint(self.config)
        self._append_log(tr('AI 模型初始化完成。'))

    def _on_image_done(self, input_path: str, output_path: str) -> None:
        if self.worker is not None and self.worker._trial_limit:
            self._trial_outputs.append(output_path)
            self.result_view.set_image(output_path)
            self.preview_tabs.setCurrentWidget(self.result_view)
            return
        key = str(Path(input_path).resolve())
        self.results[key] = output_path
        current = self._current_result_paths()
        if current:
            self._last_outputs = current
            self._save_last_outputs()
        for i in range(self.file_list.count()):
            item = self.file_list.item(i)
            if item.data(Qt.UserRole) == key:
                item.setText(tr('✓ 完成\n{_0}', _0=item.data(Qt.UserRole + 1) or Path(key).name))
                break

        selected = self.file_list.selectedItems()
        if selected and selected[-1].data(Qt.UserRole) == key:
            self.result_view.set_image(output_path)
            self.preview_tabs.setCurrentWidget(self.result_view)
        if self.worker is None and self.file_list.count() > 0 and len(self.results) >= self.file_list.count():
            self.step_panel.mark_done()
        self._update_actions()

    def _on_image_failed(self, name: str, message: str) -> None:
        self.step_panel.mark_failed()
        if self.worker is not None and self.worker._trial_limit:
            self._append_log(tr('[失败] {_0}: {_1}', _0=name, _1=message))
            return
        for index in range(self.file_list.count()):
            item = self.file_list.item(index)
            original_name = item.data(Qt.UserRole + 1) or Path(item.data(Qt.UserRole)).name
            if original_name == name:
                item.setText(tr('⊠ 失败\n{_0}', _0=original_name))
                item.setToolTip(f'{item.data(Qt.UserRole)}\n{message}')
                break
        self._append_log(tr('[失败] {_0}: {_1}', _0=name, _1=message))

    def _on_finished(self, success: int, failed: int) -> None:
        trial = bool(self.worker is not None and self.worker._trial_limit)
        if self.worker is not None and self.worker.usage_report:
            self._last_usage_report = {**self.worker.usage_report, 'scope': self._pricing_scope()}
            self._usage_btn.setEnabled(True)
        # The terminal signal is emitted as run() returns. Keep the worker until it exits.
        if self.worker is not None:
            self._stop_requested = self._stop_requested or self.worker._is_stopped()
            self.worker.wait()
            self.worker.deleteLater()
            self.worker = None
        current = self._current_result_paths()
        if current:
            self._last_outputs = current
            self._save_last_outputs()
        self._elapsed_timer.stop()
        self._update_elapsed()
        self._set_running(False)
        if trial:
            self.stage_label.setText(tr('试译结束，结果已单独保存。'))
            self._set_status(tr('试译完成') if not failed and not self._stop_requested else tr('试译已结束'),
                             'ready' if not failed and not self._stop_requested else 'warning')
            self._sync_step_panel_queue()
            if failed:
                self.step_panel.mark_failed()
            elif self._stop_requested:
                self.step_panel.mark_cancelled()
            else:
                self.step_panel.mark_done()
            self._usage_report_timer.start(0)
            return
        total_done = success + failed
        if self._stop_requested and total_done < self.file_list.count():
            summary = tr('已停止，完成 {_0} 个文件，失败 {_1} 个文件。', _0=success, _1=failed)
            self.step_panel.mark_cancelled()
            state = "cancelled"
            status = tr('任务已取消')
            for index in range(self.file_list.count()):
                item = self.file_list.item(index)
                if item.data(Qt.UserRole) not in self.results and not item.text().startswith("⊠"):
                    item.setText(tr('— 已取消\n{_0}', _0=item.data(Qt.UserRole + 1)))
        elif failed or total_done < self.file_list.count():
            summary = tr('处理结束：成功 {_0} 个文件，失败 {_1} 个文件。', _0=success, _1=failed)
            self.step_panel.mark_failed()
            state = "error"
            status = tr('部分文件失败')
        else:
            summary = tr('全部完成，共 {_0} 个文件。', _0=success)
            self.step_panel.mark_done()
            state = "success"
            status = tr('全部完成')
        self._set_status(status, state)
        self.stage_label.setText(tr(summary))
        self._append_log(summary)
        self._log_panel.flush_all()
        self._update_actions()
        if failed and total_done == self.file_list.count():
            self._show_issue_prompt()
        if state == 'success' and success > 0 and not self._stop_requested:
            self._trigger_christmas_celebration()
            self._maybe_show_star_prompt()

    def _celebration_anchor_rect(self) -> QRect | None:
        central = self.centralWidget()
        if central is None or not isValid(central):
            return None
        if hasattr(self, '_control_bar') and self._control_bar.isVisible():
            top_left = self._control_bar.mapTo(central, self._control_bar.rect().topLeft())
            return QRect(top_left, self._control_bar.size())
        return None

    def _trigger_christmas_celebration(self) -> bool:
        if not is_christmas_decor() or not hasattr(self, '_celebration'):
            return False
        if self._active_task_id is not None and self._celebrated_batch_id == self._active_task_id:
            return False
        if self._active_task_id is not None:
            self._celebrated_batch_id = self._active_task_id
        return self._celebration.trigger(self._celebration_anchor_rect())

    def _register_snowfall_exclusions(self) -> None:
        self._snowfall.register_exclusion_widget(self._log_panel)
        self._snowfall.register_exclusion_widget(self.error_log_page)
        self._snowfall.register_exclusion_widget(self.editor_page._properties_panel)
        # Plan §4.4: zero snow over Settings form cards across all settings tabs.
        for card in self.api_config_page.findChildren(QFrame, 'settingsCard'):
            self._snowfall.register_exclusion_widget(card)
        for box in self.api_config_page.findChildren(QGroupBox):
            if box.property('card'):
                self._snowfall.register_exclusion_widget(box)
        self._snowfall.register_exclusion_rect_provider(
            'original_preview_page',
            lambda: self.original_view.page_rect_in(self._snowfall),
        )
        self._snowfall.register_exclusion_rect_provider(
            'result_preview_page',
            lambda: self.result_view.page_rect_in(self._snowfall),
        )
        self._snowfall.register_exclusion_rect_provider(
            'editor_canvas_page',
            lambda: self.editor_page.preview.page_rect_in(self._snowfall),
        )
        self.editor_page.set_snowfall_paused_provider(self._snowfall.is_session_paused)
        self.editor_page.snowfall_pause_requested.connect(self._snowfall.set_session_paused)
        self.editor_page.canvas_interaction.connect(lambda: self._snowfall.pause_briefly(180))
        self.original_view.canvas_interaction.connect(lambda: self._snowfall.pause_briefly(180))
        self.result_view.canvas_interaction.connect(lambda: self._snowfall.pause_briefly(180))

    def _sync_window_icon(self) -> None:
        icon_path = (
            skin_asset_path('app-icon', 'comitrans-xmas.ico')
            if is_christmas_decor()
            else None
        ) or app_config.ICON_PATH
        self._active_window_icon_path = icon_path
        self.setWindowIcon(QIcon(str(icon_path)))

    def _position_garland_strip(self) -> None:
        if not isValid(self) or not hasattr(self, '_garland_strip') or not isValid(self._garland_strip):
            return
        central = self.centralWidget()
        if central is None or not isValid(central) or not hasattr(self, '_top_bar') or not isValid(self._top_bar):
            return
        top_rect = self._top_bar.geometry()
        w = max(0, central.width())
        y = max(0, top_rect.bottom())
        height_fn = getattr(self._garland_strip, 'height_for_width', None)
        if callable(height_fn):
            h = int(height_fn(w))
        else:
            h = (
                self._garland_strip.height()
                or self._garland_strip.sizeHint().height()
                or getattr(GarlandStrip, 'HEIGHT', 12)
            )
        self._garland_strip.setGeometry(0, y, w, max(1, h))
        # Sync again if GarlandStrip's resizeEvent adjusted its own responsive height.
        post_h = self._garland_strip.height()
        if post_h > 0 and post_h != h:
            self._garland_strip.setGeometry(0, y, w, post_h)
        self._garland_strip.raise_()
        for overlay_name in ('_snowfall', '_celebration', '_star_prompt', '_seasonal_notice'):
            overlay = getattr(self, overlay_name, None)
            if overlay is not None and isValid(overlay):
                overlay.raise_()

    def eventFilter(self, watched, event) -> bool:
        if isValid(self) and watched in (getattr(self, '_top_bar', None), self.centralWidget()):
            if event.type() in (QEvent.Resize, QEvent.Move, QEvent.Show, QEvent.LayoutRequest):
                self._position_garland_strip()
        return super().eventFilter(watched, event)

    def _sync_festive_shell(self) -> None:
        if not isValid(self):
            return
        festive = is_christmas_decor()
        if hasattr(self, '_topbar_festive_badge') and isValid(self._topbar_festive_badge):
            self._topbar_festive_badge.setVisible(festive)
            self._topbar_festive_badge.update()
        if hasattr(self, '_garland_strip') and isValid(self._garland_strip):
            self._garland_strip.setVisible(festive)
            self._position_garland_strip()
        if hasattr(self, '_top_bar') and isValid(self._top_bar):
            self._top_bar.update()
        for decor_name in ('_drop_zone_decor', '_file_list_festive'):
            decor = getattr(self, decor_name, None)
            if decor is not None and isValid(decor):
                decor.update()
        self._sync_window_icon()
        for overlay_name in ('_snowfall', '_celebration', '_star_prompt', '_seasonal_notice'):
            overlay = getattr(self, overlay_name, None)
            if overlay is not None and isValid(overlay):
                overlay.raise_()

    def _on_festive_theme_changed(self, _mode: str) -> None:
        if not isValid(self):
            return
        self._sync_festive_shell()

    def _apply_seasonal_skin(self, skin_name: str) -> None:
        set_skin(skin_name, app=QApplication.instance())
        self._sync_festive_shell()

    def _persist_seasonal_updates(self, updates: dict) -> None:
        try:
            self.config = save_ai_config(updates)
        except OSError:
            for key, value in updates.items():
                self.config[key] = value

    def _on_seasonal_notice_requested(self, variant: str) -> None:
        if self.isVisible():
            self._seasonal_notice.show_notice(variant)
        else:
            self._pending_seasonal_notice = variant

    def _flush_pending_seasonal_notice(self) -> None:
        variant = self._pending_seasonal_notice
        if variant and isValid(self) and self.isVisible() and isValid(self._seasonal_notice):
            self._pending_seasonal_notice = None
            self._seasonal_notice.show_notice(variant)

    def _on_seasonal_switch_back(self) -> None:
        self._seasonal_controller.dismiss_current_season()

    def _on_seasonal_skin_setting_changed(self, setting: str) -> None:
        self._seasonal_controller.update_config(setting=setting)

    def _on_snowfall_setting_toggled(self, enabled: bool) -> None:
        self._snowfall.set_enabled(bool(enabled))

    def _maybe_show_star_prompt(self):
        if random.random() < STAR_PROMPT_PROBABILITY:
            self._star_prompt.show_prompt()

    def _open_output_dir(self) -> None:
        path = Path(self.config["page_output_dir"])
        path.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def _open_issue(self) -> None:
        url = self.config.get("issue_url", "").strip()
        if not url:
            QMessageBox.information(
                self,
                tr('Issue 链接未配置'),
                tr('请先在 API 配置页填写 Issue 链接，例如：\nhttps://github.com/你的用户名/ComiTrans/issues'),
            )
            return
        QDesktopServices.openUrl(QUrl(url))

    def _show_issue_prompt(self) -> None:
        box = QMessageBox(self)
        box.setWindowTitle(tr('翻译失败'))
        box.setText(
            tr('本次翻译有图片失败。\n建议到 GitHub 提交 Issue，并附带报错日志页生成的诊断提示词。')
        )
        copy_btn = box.addButton(tr('复制诊断提示词'), QMessageBox.ActionRole)
        issue_btn = box.addButton(tr('打开 Issue 页面'), QMessageBox.ActionRole)
        close_btn = box.addButton(tr('关闭'), QMessageBox.RejectRole)
        copy_btn.setProperty('role', 'primary')
        issue_btn.setProperty('role', 'utility')
        close_btn.setProperty('role', 'quiet')
        box.setDefaultButton(copy_btn)
        box.exec()
        clicked = box.clickedButton()
        if clicked is copy_btn:
            self.error_log_page.copy_prompt()
        elif clicked is issue_btn:
            self._open_issue()

    def _show_api_config(self) -> None:
        self.tabs.setCurrentWidget(self.api_config_page)

    def _on_tab_changed(self, index: int) -> None:
        if self._pref_save_timer.isActive():
            self._save_translation_preferences()
        page = self.tabs.widget(index)
        self._nav_auto.setChecked(page is self.translate_tab)
        self._nav_editor.setChecked(page is self.editor_page)
        self._settings_btn.setChecked(page is self.api_config_page)
        self._logs_btn.setChecked(page is self.error_log_page)
        if page is self.error_log_page:
            self.error_log_page.refresh()
        if page is self.editor_page:
            selected = self.file_list.selectedItems()
            if selected and not self._opening_all_results:
                output = self.results.get(selected[-1].data(Qt.UserRole))
                if output:
                    self.editor_page.request_page(output)

    def _show_error_log(self) -> None:
        self.error_log_page.refresh()
        self.tabs.setCurrentWidget(self.error_log_page)

    def _refresh_error_page(self) -> None:
        self.error_log_page.refresh()

    def _load_last_outputs(self) -> list[str]:
        raw = self._ui_settings.value('ui/lastBatchOutputs', '')
        try:
            data = json.loads(raw) if isinstance(raw, str) else raw
        except (TypeError, ValueError):
            return []
        if not isinstance(data, list):
            return []
        return [str(item) for item in data if isinstance(item, str) and item.strip()]

    def _save_last_outputs(self) -> None:
        try:
            self._ui_settings.setValue(
                'ui/lastBatchOutputs', json.dumps(self._last_outputs, ensure_ascii=False))
        except (TypeError, ValueError):
            pass

    def _current_result_paths(self) -> list[str]:
        outputs = []
        for index in range(self.file_list.count()):
            key = self.file_list.item(index).data(Qt.UserRole)
            output = self.results.get(key)
            if output:
                outputs.append(str(output))
        return outputs

    def _editable_outputs(self) -> list[str]:
        outputs, seen = [], set()
        for raw in self._last_outputs:
            path = Path(raw)
            key = str(path)
            if key in seen or not path.exists():
                continue
            if path.suffix.lower() in PROJECT_EXTS and not project_link_path(path).is_file():
                continue
            seen.add(key)
            outputs.append(key)
        return outputs

    def _open_all_in_editor(self) -> None:
        outputs = self._editable_outputs()
        if not outputs:
            return
        # Skip the single-page hand-off in _on_tab_changed so the batch import
        # is not cancelled by a second request_page().
        self._opening_all_results = True
        try:
            self.tabs.setCurrentWidget(self.editor_page)
        finally:
            self._opening_all_results = False
        if self.editor_page.request_import(outputs):
            self._append_log(tr('正在导入 {_0} 个结果到精修列表…', _0=len(outputs)))

    def _toggle_preferences(self, checked: bool) -> None:
        if not checked:
            if self._pref_animation is None:
                self._pref_scroll_value = self._pref_container.verticalScrollBar().value()
            if self._pref_save_timer.isActive():
                self._save_translation_preferences()
        self._pref_toggle.setArrowType(Qt.DownArrow if checked else Qt.RightArrow)
        self._ui_settings.setValue('ui/preferencesVisible', checked)
        self._animate_preferences(checked)

    def _sync_pref_columns(self) -> None:
        if not hasattr(self, '_pref_columns'):
            return
        control_layout = self._control_card.layout()
        margins = control_layout.contentsMargins()
        available_width = (
            self._control_card.contentsRect().width()
            - margins.left()
            - margins.right()
        )
        if available_width <= 0:
            available_width = max(0, self.width() - 320)
        direction = (
            QHBoxLayout.LeftToRight
            if available_width >= 680
            else QHBoxLayout.TopToBottom
        )
        if self._pref_columns.direction() == direction:
            return
        self._pref_columns.setDirection(direction)
        self._pref_content.layout().invalidate()
        self._pref_content.updateGeometry()

    def _pref_target_height(self) -> int:
        self._sync_pref_columns()
        self._pref_content.layout().activate()
        content_height = self._pref_content.sizeHint().height()
        if content_height <= 0:
            content_height = 276
        if self.height() < 760:
            stage_visible = (
                hasattr(self, 'stage_focus')
                and not self.stage_focus.isHidden()
            )
            reserve = 392 + (40 if stage_visible else 0)
            available = max(56, self.height() - reserve)
            return min(max(240, min(content_height + 6, 300)), available)

        cap = min(320, max(220, self.height() - 500))
        return max(220, min(content_height + 6, cap))

    def _unfreeze_pref_content(self) -> None:
        if hasattr(self, '_pref_content'):
            self._pref_content.setMinimumSize(0, 0)
            self._pref_content.setMaximumSize(16777215, 16777215)
        self._pref_container.setWidgetResizable(True)

    def _animate_preferences(self, expand: bool) -> None:
        container = self._pref_container
        previous = self._pref_animation
        if previous is not None:
            self._pref_animation = None
            previous.stop()
            previous.deleteLater()

        start = 0 if container.isHidden() else container.height()
        if start > 10000:
            start = 0
        self._unfreeze_pref_content()
        self._pref_animating = True
        self._apply_compact_layout()
        target = self._pref_target_height() if expand else 0

        if (
            not self.isVisible()
            or reduced_motion()
            or self.height() < 680
            or start == target
        ):
            self._finish_preferences_animation(expand, None)
            return

        container.setFixedHeight(start)
        container.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        container.show()
        if expand:
            container.verticalScrollBar().setValue(self._pref_scroll_value)

        control_layout = self._control_card.layout()
        work_layout = getattr(self, '_work_layout', None)

        animation = QVariantAnimation(self)
        animation.setDuration(230 if expand else 195)
        animation.setStartValue(float(start))
        animation.setEndValue(float(target))
        animation.setEasingCurve(STANDARD)

        def apply_height(value) -> None:
            if self._pref_animation is not animation:
                return
            container.setFixedHeight(max(0, round(float(value))))
            control_layout.activate()
            if work_layout is not None:
                work_layout.activate()

        animation.valueChanged.connect(apply_height)
        animation.finished.connect(
            lambda: self._finish_preferences_animation(expand, animation)
        )
        self._pref_animation = animation
        animation.start()

    def _finish_preferences_animation(self, expand: bool, animation) -> None:
        if self._pref_animation is not animation:
            return
        self._pref_animation = None
        self._pref_animating = False
        if animation is not None:
            animation.deleteLater()

        container = self._pref_container
        self._unfreeze_pref_content()
        container.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        container.setVisible(expand)
        self._apply_compact_layout()
        self._control_card.layout().activate()
        work_layout = getattr(self, '_work_layout', None)
        if work_layout is not None:
            work_layout.activate()
        if expand:
            self._restore_preferences_scroll()

    def _restore_preferences_scroll(self) -> None:
        QTimer.singleShot(0, self, self._apply_preferences_scroll)

    def _apply_preferences_scroll(self) -> None:
        if isValid(self) and isValid(self._pref_container):
            self._pref_container.verticalScrollBar().setValue(self._pref_scroll_value)

    def _toggle_log_panel(self, visible: bool) -> None:
        was_visible = self._log_panel.isVisible()
        if self.isVisible() and was_visible != visible:
            if visible:
                self._log_panel.setVisible(True)
                play_reveal_overlay(self._log_panel, edge='bottom', duration=185)
            else:
                play_slide_overlay(self._log_panel, edge='bottom', duration=160)
                self._log_panel.setVisible(False)
        else:
            self._log_panel.setVisible(visible)
        self._log_toggle.setText(tr('详细日志') if visible else tr('展开日志'))
        self._log_toggle.setArrowType(Qt.DownArrow if visible else Qt.RightArrow)
        self._apply_compact_layout()

    def _apply_compact_layout(self):
        if not hasattr(self, 'preview_tabs'):
            return
        compact = self.height() < 680
        # Leave a useful image viewport; additional preferences scroll inside the foldout.
        expanded = self._pref_toggle.isChecked()
        compact_pref = compact and expanded
        active_items = self.file_list.count() > 0 or self.worker is not None
        warming = getattr(self, 'warmup_worker', None) is not None
        if hasattr(self, 'stage_focus'):
            self.stage_focus.setVisible((active_items or warming) and not compact_pref)
            self._page_progress_label.setVisible(active_items and not compact_pref)
            self._progress_label.setVisible(active_items and not compact_pref)
        if self._pref_animating:
            self._sync_pref_columns()
        else:
            wanted = self._pref_target_height() if expanded else 0
            self._pref_container.setFixedHeight(wanted)
        self._brand_title.setFont(brand_font(28 if self.width() < 960 else 36 if self.width() < 1180 else 40))
        self._header_layout.setContentsMargins(12 if self.width() < 1120 else 20, 8, 12 if self.width() < 1120 else 20, 8)
        self._nav_auto.setText(tr('自动处理') if (self.width() < 1120 or ui_language() != 'zh-CN') else tr('01  自动处理'))
        self._nav_editor.setText(tr('嵌字精修') if (self.width() < 1120 or ui_language() != 'zh-CN') else tr('02  嵌字精修'))
        narrow = self.width() < 1120
        self._more_btn.setVisible(narrow)
        self._output_btn.setVisible(not narrow)
        self._issue_btn.setVisible(not narrow)
        self._settings_btn.setVisible(self.width() >= 960)
        self._logs_btn.setVisible(self.width() >= 960)
        inline = self.width() >= (1580 if ui_language() == 'en' else 1500 if ui_language() == 'ja' else 1420)
        controls_mode = 'inline' if inline else 'narrow' if self.width() < 880 else 'split'
        stacked = controls_mode == 'split' and ui_language() != 'zh-CN'
        if stacked != self._language_stacked:
            self._language_stacked = stacked
            fields = (self._source_caption, self._source_language, self._language_arrow,
                      self._target_caption, self._target_language)
            for widget in fields:
                self._language_grid.removeWidget(widget)
            if stacked:
                self._language_grid.addWidget(self._source_caption, 0, 0)
                self._language_grid.addWidget(self._source_language, 0, 1)
                self._language_grid.addWidget(self._target_caption, 1, 0)
                self._language_grid.addWidget(self._target_language, 1, 1)
                self._language_arrow.setVisible(False)
            else:
                self._language_grid.addWidget(self._source_caption, 0, 0)
                self._language_grid.addWidget(self._source_language, 0, 1)
                self._language_grid.addWidget(self._language_arrow, 0, 2)
                self._language_grid.addWidget(self._target_caption, 0, 3)
                self._language_grid.addWidget(self._target_language, 0, 4)
                self._language_arrow.setVisible(True)
            self._language_grid.setColumnStretch(5, 1)
        if controls_mode != self._controls_mode:
            self._controls_mode = controls_mode
            for widget in (self._language_controls, self._output_controls, self._run_controls,
                           self._quick_options, self._control_divider):
                self._control_grid.removeWidget(widget)
            if inline:
                self._control_grid.addWidget(self._language_controls, 0, 0)
                self._control_grid.addWidget(self._control_divider, 0, 1)
                self._control_grid.addWidget(self._output_controls, 0, 2)
                self._control_grid.addWidget(self._quick_options, 0, 3)
                self._control_grid.addWidget(self._run_controls, 0, 4)
                self._control_divider.setVisible(True)
            elif controls_mode == 'narrow':
                self._control_grid.addWidget(self._language_controls, 0, 0, 1, 5)
                self._control_grid.addWidget(self._quick_options, 1, 0, 1, 3, Qt.AlignLeft)
                self._control_grid.addWidget(self._run_controls, 1, 3, 1, 2, Qt.AlignRight)
                self._control_grid.addWidget(self._output_controls, 2, 0, 1, 5)
                self._control_divider.setVisible(False)
            else:
                self._control_grid.addWidget(self._language_controls, 0, 0, 1, 3)
                self._control_grid.addWidget(self._quick_options, 0, 3, 1, 2, Qt.AlignRight)
                self._control_grid.addWidget(self._output_controls, 1, 0, 1, 3)
                self._control_grid.addWidget(self._run_controls, 1, 3, 1, 2, Qt.AlignRight)
                self._control_divider.setVisible(False)
            self._control_grid.setColumnStretch(1, 0)
            self._control_grid.setColumnStretch(2, 1)
        editing_preferences = self._pref_toggle.isChecked()
        self._output_controls.setVisible(self.height() >= 580)
        if not self._pref_animating or editing_preferences:
            self.step_panel.setVisible((self.file_list.count() > 0 or self.worker is not None)
                                       and not editing_preferences)
        self._elapsed_label.setVisible(not compact and self.width() >= 1200)
        self.step_panel.set_compact(compact)
        self.preview_tabs.setVisible(True)
        if not self._pref_animating or editing_preferences:
            hide_log_for_preferences = editing_preferences and self.height() < 760
            self._log_panel.setVisible(
                self._log_toggle.isChecked() and not hide_log_for_preferences)
            self._log_panel.setMaximumHeight(100 if compact else 16777215)
        self._log_toggle.setToolTip(tr('独立展开或收起详细日志'))
        margin = 12 if self.width() < 1180 else 20
        self._work_layout.setContentsMargins(margin, 8 if compact else 14, margin, 12)
        self._work_layout.setSpacing(4 if compact else 8)
        self._queue_layout.setContentsMargins(16, 8, 16, 16)
        self._queue_layout.setSpacing(8 if compact else 12)
        self._file_selection_label.setVisible(not compact)
        self._drop_hint.setVisible(not compact)
        self._drop_title.setVisible(self.height() >= 580)
        self._position_garland_strip()

    def showEvent(self, event):
        super().showEvent(event)
        apply_window_chrome(self)
        self._apply_compact_layout()
        self._position_garland_strip()
        QTimer.singleShot(0, self, self._apply_deferred_compact_layout)
        if getattr(self, '_pending_seasonal_notice', None):
            QTimer.singleShot(0, self, self._flush_pending_seasonal_notice)
        if not self._warmup_scheduled and self.pipeline is None:
            self._warmup_scheduled = True
            self._warmup_timer.start()

    def _apply_deferred_compact_layout(self) -> None:
        if isValid(self) and isValid(self._pref_container):
            self._apply_compact_layout()
            self._position_garland_strip()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._apply_compact_layout()
        self._position_garland_strip()
        if hasattr(self, '_star_prompt'):
            self._star_prompt.reposition()
        if hasattr(self, '_seasonal_notice'):
            self._seasonal_notice.reposition()

    def _schedule_save_preferences(self) -> None:
        self._pref_status.setText(tr('修改待保存…'))
        self._pref_toggle.setToolTip(tr('修改待保存，收起面板也会立即保存。'))
        self._pref_save_timer.start()

    def _save_translation_preferences(self) -> bool:
        self._pref_save_timer.stop()
        values = {
            'translation_prompt': self._prompt_input.toPlainText().strip(),
            'chinese_names': self._names_input.toPlainText().strip(),
            'resume_enabled': self._resume_enabled.isChecked(),
            'retain_translation_context': self._retain_translation_context.isChecked(),
        }
        try:
            if self._pref_save_error or any(self.config.get(key) != value for key, value in values.items()):
                updated = save_ai_config(values)
                self.config = updated
                if self.pipeline is not None:
                    apply_runtime_settings(self.pipeline, updated)
        except (OSError, ValueError) as exc:
            self._pref_save_error = True
            message = tr('保存失败，修改仍保留：{_0}', _0=exc)
            self._pref_status.setText(message)
            self._pref_toggle.setText(tr('翻译偏好 · 未保存'))
            self._pref_toggle.setToolTip(message)
            self._pref_retry.setVisible(True)
            return False
        self._pref_save_error = False
        self._pref_status.setText(tr('已自动保存'))
        self._pref_toggle.setText(tr('翻译偏好'))
        self._pref_toggle.setToolTip(tr('偏好已保存；展开状态会记住。'))
        self._pref_retry.setVisible(False)
        self._sync_step_panel_config()
        return True

    def _sync_context_retention(self) -> None:
        retain = self._retain_translation_context.isChecked()
        if retain:
            self._resume_enabled.blockSignals(True)
            self._resume_enabled.setChecked(True)
            self._resume_enabled.blockSignals(False)
        self._resume_enabled.setEnabled(not retain)
        self._resume_enabled.setToolTip(
            tr('保留上下文缓存时，断点续传锁定开启。') if retain else
            tr('中断后重新添加原文件并使用同一输出目录，即可继续。取消勾选将从头翻译。'))

    def _context_retention_changed(self) -> None:
        self._sync_context_retention()
        self._save_translation_preferences()

    def _save_api_config(self) -> None:
        if not self._save_translation_preferences():
            return
        updates = self.api_config_page.values()
        errors = validate_ocr_config({**self.config, **updates})
        if errors:
            QMessageBox.warning(self, tr('OCR 配置不完整'), "\n".join(tr(error) for error in errors))
            return
        if updates.get("api_key") and updates["api_key"] == updates.get("translation_model"):
            QMessageBox.warning(
                self,
                tr('API 配置提示'),
                tr('API Key 与模型名相同，看起来把模型名填到了密钥栏。DeepSeek / OpenAI 等平台的密钥通常以 sk- 开头。'),
            )
            return
        try:
            self.config = save_ai_config(updates)
        except OSError as exc:
            QMessageBox.warning(self, tr('设置未保存'), tr('无法保存设置：{error}', error=str(exc)))
            return
        self.api_config_page.load_config(self.config)
        self._sync_cuda_toggle()
        set_reduced_motion(self.config.get('ui_reduced_motion', False))
        self._sync_step_panel_config()
        apply_theme(QApplication.instance(), self.config.get('ui_theme', 'auto'))
        self._seasonal_controller.update_config(
            setting=self.config.get('ui_seasonal_skin', 'auto'),
            dismissed_season=self.config.get('ui_skin_dismissed_season'),
            notice_season=self.config.get('ui_skin_notice_season'),
        )
        self._snowfall.set_enabled(bool(self.config.get('ui_snowfall', True)))
        self._sync_festive_shell()
        self._font_picker.load_config(self.config)
        self._translation_color.set_color(self.config.get('text_color'))
        self.editor_page.set_watermark_enabled(bool(self.config.get("watermark_enabled", True)))
        self.editor_page.set_repair_config(self.config)
        self._source_language.blockSignals(True)
        self._source_language.setCurrentIndex(max(0, self._source_language.findData(self.config.get("source_language", "ja"))))
        self._source_language.blockSignals(False)
        self._target_language.blockSignals(True)
        self._target_language.setCurrentIndex(max(0, self._target_language.findData(self.config['target_language'])))
        self._target_language.blockSignals(False)
        self._translation_alignment.blockSignals(True)
        self._translation_alignment.setCurrentIndex(self._translation_alignment.findData(self.config['vertical_alignment']))
        self._translation_alignment.blockSignals(False)
        self._output_dir_input.setText(self.config.get("page_output_dir", ""))
        self.api_config_page.mark_saved()
        if self.config['ui_language'] != ui_language():
            self.api_config_page._save_status.setText(tr('界面语言已保存，下次启动生效。'))
        fingerprint = config_fingerprint(self.config)
        if self.pipeline and self.pipeline_fingerprint == fingerprint:
            apply_runtime_settings(self.pipeline, self.config)
        else:
            self.pipeline = None
        self._set_status(tr('配置已保存'), "success")
        self._append_log(tr('API 配置已保存，将在下次翻译时生效。'))

    def _append_log(self, message: str) -> None:
        sender = self.sender()
        if isinstance(sender, BatchWorker) and sender.task_id not in (self._active_task_id, self._warmup_task_id):
            return
        self._log_panel.append(message)
        if message.startswith(("[失败]", "[严重错误]", "[失败堆栈]", "[ERROR]")):
            self.diagnostics.add_error(message)
        else:
            self.diagnostics.append(message)
        if self.tabs.currentWidget() is self.error_log_page:
            self._prompt_refresh_timer.start()

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if self.worker is not None and self.worker.isRunning():
            event.ignore()
            return
        if not event.mimeData().hasUrls():
            event.ignore()
            return
        paths = [Path(url.toLocalFile()) for url in event.mimeData().urls()]
        accepted = any(
            path.is_dir() or (path.is_file() and path.suffix.lower() in DOCUMENT_EXTS)
            for path in paths
        )
        if accepted:
            self._drop_zone.setProperty("dragActive", True)
            refresh_style(self._drop_zone)
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragLeaveEvent(self, event) -> None:
        self._drop_zone.setProperty("dragActive", False)
        refresh_style(self._drop_zone)
        event.accept()

    def dropEvent(self, event: QDropEvent) -> None:
        self._drop_zone.setProperty("dragActive", False)
        refresh_style(self._drop_zone)
        paths = [url.toLocalFile() for url in event.mimeData().urls()]
        self._add_paths(paths)
        event.acceptProposedAction()

    def close_for_update(self, launch) -> None:
        self._launch_after_close = launch
        try:
            self.close()
        finally:
            self._launch_after_close = None

    def closeEvent(self, event) -> None:
        self._warmup_timer.stop()
        if (self._pref_save_timer.isActive() or self._pref_save_error) and not self._save_translation_preferences():
            self._set_status(tr('偏好未保存，请重试'), 'error')
            event.ignore()
            return
        launch = getattr(self, '_launch_after_close', None)
        retry_close = (lambda: self.close_for_update(launch)) if launch else self.close
        if not self.editor_page._allow_navigation(retry_close):
            event.ignore()
            return
        if self.worker and self.worker.isRunning():
            answer = QMessageBox.question(
                self,
                tr('退出确认'),
                tr('翻译仍在进行中，退出会中断当前任务。确定退出吗？'),
                QMessageBox.Yes | QMessageBox.No,
            )
            if answer != QMessageBox.Yes:
                event.ignore()
                return
            self.worker.stop()
            self.worker.wait()
        if self.warmup_worker is not None and self.warmup_worker.isRunning():
            self.warmup_worker.wait()
        current = self._current_result_paths()
        if current:
            self._last_outputs = current
            self._save_last_outputs()
        self.error_log_page.shutdown()
        self._log_panel.flush_all()
        self.editor_page.save_ui_state()
        for key, splitter in (("queue", self.queue_splitter), ("previewLog", self.work_splitter)):
            self._ui_settings.setValue(f"ui/{key}", splitter.saveState())
        self._ui_settings.setValue("ui/logVisible", self._log_toggle.isChecked())
        self._ui_settings.setValue("ui/preferencesVisible", self._pref_toggle.isChecked())
        self._star_prompt.dismiss()
        if hasattr(self, '_seasonal_controller'):
            self._seasonal_controller.stop()
        if hasattr(self, '_seasonal_notice'):
            self._seasonal_notice.dismiss()
        if hasattr(self, '_celebration'):
            self._celebration.dismiss()
        if hasattr(self, '_snowfall'):
            self._snowfall.set_enabled(False)
        if getattr(self, '_festive_theme_connected', False):
            self._festive_theme_connected = False
            try:
                theme_changed.changed.disconnect(self._on_festive_theme_changed)
            except (RuntimeError, TypeError):
                pass
        self.editor_page.shutdown_jobs()
        event.accept()
        if launch:
            launch()
