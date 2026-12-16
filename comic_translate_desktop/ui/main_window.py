from __future__ import annotations
from ..i18n import tr, ui_language

from html import escape
from pathlib import Path
import json
import random
import hashlib
import uuid

from PySide6.QtCore import (
    QElapsedTimer,
    QEvent,
    QRect,
    QRectF,
    QSettings,
    QSignalBlocker,
    QSize,
    Qt,
    QThread,
    QTimer,
    QUrl,
)
from PySide6.QtGui import (
    QColor,
    QDesktopServices,
    QDragEnterEvent,
    QDropEvent,
    QFontMetrics,
    QIcon,
    QImageReader,
    QPainter,
    QPen,
    QPixmap,
)
from shiboken6 import isValid
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLayout,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from comic_translate_core.pipeline_settings import apply_runtime_settings
from .. import config as app_config
from ..config import config_fingerprint, missing_models, save_ai_config
from ..productivity import nonnegative_number, terminology_projects
from .workflow_dialogs import TerminologyDialog, TrialDialog, UsageDialog
from comic_translate_core.languages import SOURCE_LANGUAGES, validate_ocr_config
from comic_translate_core.chinese import TARGET_LANGUAGES, target_language_name
from comic_translate_core.layout_options import VERTICAL_ALIGNMENTS
from ..diagnostics import Diagnostics
from ..pdf_utils import _open_pdf, render_pdf_preview
from ..cbz import PROJECT_EXTS, render_cbz_preview
from ..pdf_project import project_link_path
from ..worker import BatchWorker
from .api_config_page import ApiConfigPage
from .color_picker import TextColorPicker
from .editor_page import EditorPage
from .error_log_page import ErrorLogPage
from .festive import (
    CelebrationOverlay,
    GarlandStrip,
    SnowfallOverlay,
    attach_brand_ornament,
    is_christmas_decor,
)
from .font_picker import TranslationFontPicker
from .halftone import COMPACT_BREAKPOINT, draw_tone
from .inspector_widgets import CollapsibleSection, ElidedPathLineEdit
from .log_panel import LogPanel
from .manga_components import (
    FestiveBadgeIcon,
    PanelHeading,
    StageFocus,
    attach_festive_list_overlay,
    draw_holly_sprig,
    draw_santa_hat,
)
from .motion import (
    SlidingNavUnderline,
    StatusShimmerOverlay,
    install_list_motion,
    install_stack_motion,
    install_tab_motion,
    play_reveal_overlay,
    play_slide_overlay,
    reduced_motion,
    set_pulse,
    set_reduced_motion,
)
from .preview import ImagePreview
from .seasonal import SeasonalNoticeCard, SeasonalSkinController, desired_skin_name
from .star_prompt import STAR_PROMPT_PROBABILITY, StarPrompt
from .step_panel import STAGE_LABELS, STAGE_ORDER, StepPanel
from .theme import (
    apply_theme,
    brand_font,
    color,
    connect_theme_changed,
    refresh_style,
    set_skin,
    set_themed_icon,
    skin_asset_path,
    theme_changed,
)
from .window_chrome import apply_window_chrome, watch_window_chrome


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
        connect_theme_changed(self, self._refresh)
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


class BrandTopBar(QFrame):
    """Top bar with subtle halftone accent near the brand logo, or snow-eave edge in Christmas skin."""

    def paintEvent(self, event):
        super().paintEvent(event)
        w, h = self.width(), self.height()
        if is_christmas_decor():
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
            return
        if w < 320 or h < 24:
            return
        painter = QPainter(self)
        tone_w = min(132, max(64, int(w * 0.10)))
        draw_tone(
            painter,
            QRectF(0, 0, tone_w, h - 1),
            compact=w < COMPACT_BREAKPOINT,
            profile='quiet',
            direction='left',
        )
        painter.end()


def _sanitize_warmup_message(message: str) -> str:
    """Map raw warmup log lines to clean status text without leaking internal paths."""
    lower = message.lower()
    if 'comic text detector' in lower or 'detector' in lower or '检测' in message:
        return tr('正在加载文字检测模型…')
    if 'lama' in lower or '修补' in message or '修复' in message:
        return tr('正在加载背景修复模型…')
    if 'ocr' in lower or 'baberu' in lower or 'charspot' in lower or '识别' in message:
        return tr('正在加载文字识别模型…')
    if '嵌字' in message or 'typeset' in lower:
        return tr('正在初始化嵌字引擎…')
    if '管线' in message or '预热' in message or '实例化' in message or '导入' in message:
        return tr('正在初始化本地模型…')
    if any(marker in message for marker in (':\\', ':/', '_internal', '.onnx', '.pt', '.pth')) or '/' in message:
        return tr('正在加载本地模型…')
    return tr(message)


def _count_file_pages(path: Path) -> int:
    if path.suffix.lower() != '.pdf':
        return 1
    try:
        doc = _open_pdf(path)
    except Exception:
        return 1
    try:
        return max(1, doc.pageCount())
    finally:
        doc.close()


def _spinner_icon(angle_deg: int) -> QIcon:
    pix = QPixmap(16, 16)
    pix.fill(Qt.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.Antialiasing)
    pen = QPen(QColor(color('disabled')), 2.0, Qt.SolidLine, Qt.RoundCap)
    painter.setPen(pen)
    painter.drawArc(QRectF(2.5, 2.5, 11.0, 11.0), -angle_deg * 16, 250 * 16)
    painter.end()
    return QIcon(pix)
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
        self._inspector_user_choice = None
        self._inspector_narrow_override = False
        self._stop_requested = False
        self._trial_mode = False
        self._completed_flash = False
        self._unread_log_errors = 0
        self._page_done_count = 0
        self._page_total_count = 0
        self._spinner_angle = 0
        self._active_task_id = None
        self._warmup_task_id = None
        self._task_clock = QElapsedTimer()
        self._elapsed_timer = QTimer(self)
        self._elapsed_timer.setInterval(1000)
        self._elapsed_timer.timeout.connect(self._update_elapsed)
        self._spinner_timer = QTimer(self)
        self._spinner_timer.setInterval(110)
        self._spinner_timer.timeout.connect(self._step_start_spinner)
        self._complete_flash_timer = QTimer(self)
        self._complete_flash_timer.setSingleShot(True)
        self._complete_flash_timer.setInterval(2400)
        self._complete_flash_timer.timeout.connect(self._clear_complete_flash)
        self._nav_sync_timer = QTimer(self)
        self._nav_sync_timer.setSingleShot(True)
        self._nav_sync_timer.setInterval(0)
        self._nav_sync_timer.timeout.connect(self._sync_nav_underline)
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
        top_bar = BrandTopBar()
        top_bar.setObjectName("topBar")
        self._top_bar = top_bar
        header = QHBoxLayout(top_bar)
        self._header_layout = header
        header.setContentsMargins(20, 8, 20, 8)
        header.setSpacing(8)
        title = QLabel('ComiTrans')
        title.setObjectName("brandTitle")
        self._brand_title = title
        title.setFont(brand_font(38))
        title.setContentsMargins(0, 0, 12, 0)
        self._brand_ornament = attach_brand_ornament(title)
        header.addWidget(title)
        header.addSpacing(8)
        self._nav_auto = QPushButton(tr('自动处理'))
        self._nav_editor = QPushButton(tr('嵌字精修'))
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
        self.status_pill.setMinimumWidth(88)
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
        self._settings_btn = QPushButton(tr('设置'))
        self._logs_btn = QPushButton(tr('诊断'))
        self._output_btn = QPushButton(tr('输出目录'))
        for button, tooltip in (
            (self._settings_btn, tr('翻译服务、OCR、模型与默认输出')),
            (self._logs_btn, tr('日志文件与 AI 诊断')),
            (self._output_btn, tr('打开输出目录')),
        ):
            button.setProperty("role", "quiet")
            button.setProperty("compact", True)
            button.setToolTip(tooltip)
            button.setAccessibleName(tooltip)
            header.addWidget(button)
        self._settings_btn.setCheckable(True)
        self._logs_btn.setCheckable(True)
        self._more_btn = QToolButton()
        self._more_btn.setObjectName("moreBtn")
        self._more_btn.setText('⋯')
        self._more_btn.setToolTip(tr('更多操作'))
        self._more_btn.setAccessibleName(tr('更多操作'))
        self._more_btn.setProperty("role", "quiet")
        self._more_btn.setProperty("compact", True)
        self._more_btn.setPopupMode(QToolButton.InstantPopup)
        more_menu = QMenu(self._more_btn)
        self._more_settings_action = more_menu.addAction(tr('设置'), self._show_api_config)
        self._more_logs_action = more_menu.addAction(tr('诊断'), self._show_error_log)
        self._more_output_action = more_menu.addAction(tr('打开输出目录'), self._open_output_dir)
        self._more_issue_action = more_menu.addAction(tr('反馈问题'), self._open_issue)
        self._more_btn.setMenu(more_menu)
        header.addWidget(self._more_btn)
        root.addWidget(top_bar)
        self._garland_strip = GarlandStrip(central)
        self._garland_strip.setVisible(is_christmas_decor())
        root.addWidget(self._garland_strip)
        self.tabs = QStackedWidget()
        self.translate_tab = QWidget()
        auto_layout = QVBoxLayout(self.translate_tab)
        auto_layout.setContentsMargins(0, 0, 0, 0)
        auto_layout.setSpacing(0)
        self.queue_splitter = QSplitter(Qt.Horizontal)
        self.queue_splitter.setHandleWidth(4)
        self.queue_splitter.setChildrenCollapsible(False)
        self.queue_splitter.addWidget(self._build_file_panel())
        self.queue_splitter.addWidget(self._build_work_panel())
        self.queue_splitter.addWidget(self._build_settings_panel())
        self.queue_splitter.setStretchFactor(0, 0)
        self.queue_splitter.setStretchFactor(1, 1)
        self.queue_splitter.setStretchFactor(2, 0)
        self.queue_splitter.setSizes([240, 864, 336])

        self._log_panel = LogPanel(self.diagnostics.log_path)
        self.log_view = self._log_panel.view
        self._log_panel.collapse_requested.connect(lambda: self._log_toggle.setChecked(False))

        self.work_splitter = QSplitter(Qt.Vertical)
        self.work_splitter.setHandleWidth(6)
        self.work_splitter.setChildrenCollapsible(False)
        self.work_splitter.addWidget(self.queue_splitter)
        self.work_splitter.addWidget(self._log_panel)
        self.work_splitter.setStretchFactor(0, 1)
        self.work_splitter.setStretchFactor(1, 0)
        self.work_splitter.setSizes([640, 200])
        auto_layout.addWidget(self.work_splitter, 1)

        self._bottom_bar = self._build_bottom_bar()
        self._refresh_terminology_summary()
        auto_layout.addWidget(self._bottom_bar)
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
        self._start_btn.clicked.connect(self._on_start_btn_clicked)
        self._trial_btn.clicked.connect(self._start_trial_translation)
        self._stop_btn.clicked.connect(self._stop_translation)

        log_state = self._ui_settings.value("ui/logDrawerVisible", False, type=bool)
        self._log_toggle.blockSignals(True)
        self._log_toggle.setChecked(log_state)
        self._log_toggle.blockSignals(False)
        self._log_panel.setVisible(log_state)
        self._update_log_toggle_text()

        saved_inspector = self._ui_settings.value("ui/inspectorVisible")
        if saved_inspector is None:
            inspector_visible = self.width() >= 980
        else:
            inspector_visible = str(saved_inspector).lower() in ('1', 'true', 'yes')
            self._inspector_user_choice = inspector_visible
        self._pref_toggle.blockSignals(True)
        self._pref_toggle.setChecked(inspector_visible)
        self._pref_toggle.blockSignals(False)
        self._settings_panel.setVisible(inspector_visible)
        for key, splitter in (("queueColumns", self.queue_splitter), ("drawerLog", self.work_splitter)):
            state = self._ui_settings.value(f"ui/{key}")
            if state is not None:
                splitter.restoreState(state)
        self._apply_compact_layout()

    def _build_file_panel(self) -> QWidget:
        group = QFrame()
        group.setObjectName("queuePanel")
        group.setMinimumWidth(200)
        group.setMaximumWidth(300)
        layout = QVBoxLayout(group)
        layout.setContentsMargins(14, 10, 14, 12)
        layout.setSpacing(8)
        self._queue_layout = layout
        head_row = QHBoxLayout()
        head_row.setContentsMargins(0, 0, 0, 0)
        head_row.setSpacing(6)
        heading = PanelHeading("", tr('漫画队列'), sidebar=True)
        head_row.addWidget(heading, 1)
        self._file_count_label = QLabel(tr('0 个文件'))
        self._file_count_label.setProperty("muted", True)
        head_row.addWidget(self._file_count_label, 0, Qt.AlignVCenter)
        layout.addLayout(head_row)
        self._drop_zone = QFrame()
        self._drop_zone.setObjectName("dropZone")
        self._drop_zone.setProperty("dragActive", False)
        drop = QVBoxLayout(self._drop_zone)
        drop.setContentsMargins(8, 10, 8, 10)
        drop.setSpacing(6)
        label = QLabel(tr('拖入漫画或文件夹'))
        self._drop_title = label
        label.setObjectName("dropTitle")
        label.setAlignment(Qt.AlignCenter)
        drop.addWidget(label)
        self._add_btn = QPushButton(tr('添加文件'))
        set_themed_icon(self._add_btn, 'plus')
        self._add_btn.setProperty('role', 'secondary')
        self._add_btn.setProperty('compact', True)
        self._folder_btn = QPushButton(tr('添加文件夹'))
        set_themed_icon(self._folder_btn, 'folder')
        self._folder_btn.setProperty("role", "secondary")
        self._folder_btn.setProperty("compact", True)
        drop.addWidget(self._add_btn)
        drop.addWidget(self._folder_btn)
        hint = QLabel('PNG / JPG / WEBP / BMP / PDF / CBZ')
        hint.setObjectName("dropHint")
        hint.setAlignment(Qt.AlignCenter)
        hint.setWordWrap(True)
        self._drop_hint = hint
        drop.addWidget(hint)
        layout.addWidget(self._drop_zone)
        self._drop_zone_decor = _DropZoneDecorOverlay(self._drop_zone, group)
        self.file_list = QListWidget()
        self.file_list.setIconSize(QSize(44, 58))
        self.file_list.setWordWrap(True)
        self.file_list.setTextElideMode(Qt.ElideMiddle)
        self.file_list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.file_list.setAccessibleName(tr('漫画文件队列'))
        self.file_list.itemSelectionChanged.connect(self._on_file_selection)
        install_list_motion(self.file_list)
        self._file_list_festive = attach_festive_list_overlay(self.file_list, hat_corner='top-left')
        layout.addWidget(self.file_list, 1)

        buttons = QHBoxLayout()
        buttons.setSpacing(6)
        self._remove_btn = QPushButton(tr('移除选中'))
        self._clear_btn = QPushButton(tr('清空'))
        for button in (self._remove_btn, self._clear_btn):
            button.setProperty("compact", True)
            button.setProperty("role", "secondary")
            buttons.addWidget(button, 1)
        layout.addLayout(buttons)
        self._remove_btn.clicked.connect(self._remove_selected)
        self._clear_btn.clicked.connect(self._clear_files)
        return group

    def _build_work_panel(self) -> QWidget:
        group = QFrame()
        group.setObjectName("workPanel")
        group.setMinimumWidth(260)
        layout = QVBoxLayout(group)
        layout.setContentsMargins(16, 10, 16, 10)
        layout.setSpacing(8)
        self._work_layout = layout

        # Compatibility attributes preserved for status/i18n synchronization without duplicating UI chrome.
        self._elapsed_label = QLabel(tr('批量翻译 · 输出{_0}', _0=tr(target_language_name(self.config.get('target_language')))))
        self._elapsed_label.setVisible(False)
        self.stage_focus = StageFocus(group)
        self.stage_focus.setVisible(False)
        self.stage_label = self.stage_focus._detail
        self._progress_label = QLabel(tr('0 / 0 个文件'))
        self._progress_label.setVisible(False)
        self._page_progress_label = QLabel(tr('页数待确定'))
        self._page_progress_label.setVisible(False)

        self.step_panel = StepPanel()
        self.step_panel.set_compact(True)
        self.step_panel.setVisible(False)
        self._sync_step_panel_config()
        layout.addWidget(self.step_panel)

        preview_header = QFrame()
        preview_header.setObjectName("previewHeader")
        preview_header.setFixedHeight(40)
        header_row = QHBoxLayout(preview_header)
        header_row.setContentsMargins(0, 0, 0, 0)
        header_row.setSpacing(4)
        self._preview_orig_btn = QPushButton(tr('原图'))
        self._preview_result_btn = QPushButton(tr('译图'))
        self._preview_nav_group = QButtonGroup(preview_header)
        self._preview_nav_group.setExclusive(True)
        for idx, btn in enumerate((self._preview_orig_btn, self._preview_result_btn)):
            btn.setCheckable(True)
            btn.setProperty("role", "nav")
            self._preview_nav_group.addButton(btn, idx)
            header_row.addWidget(btn)
        self._preview_orig_btn.setChecked(True)
        self._preview_nav_underline = SlidingNavUnderline(
            preview_header, [self._preview_orig_btn, self._preview_result_btn]
        )
        header_row.addStretch(1)
        self._edit_result_btn = QPushButton(tr('进入精修'))
        self._edit_result_btn.setProperty("compact", True)
        self._edit_result_btn.setProperty("role", "secondary")
        self._edit_result_btn.clicked.connect(lambda: self.tabs.setCurrentWidget(self.editor_page))
        header_row.addWidget(self._edit_result_btn, 0, Qt.AlignVCenter)
        self._edit_all_btn = QPushButton(tr('一键精修'))
        self._edit_all_btn.setProperty("compact", True)
        self._edit_all_btn.setProperty("role", "secondary")
        self._edit_all_btn.clicked.connect(self._open_all_in_editor)
        header_row.addWidget(self._edit_all_btn, 0, Qt.AlignVCenter)
        layout.addWidget(preview_header)

        self.preview_tabs = QTabWidget()
        self.preview_tabs.setDocumentMode(True)
        self.preview_tabs.tabBar().hide()
        self._preview_nav_group.idClicked.connect(self.preview_tabs.setCurrentIndex)
        self.original_view = ImagePreview(import_action=True, import_role='secondary')
        self.original_view.import_requested.connect(self._choose_files)
        self.result_view = ImagePreview(illustration='studio-editor-v1.png')
        self.preview_tabs.addTab(self.original_view, tr('原图'))
        self.preview_tabs.addTab(self.result_view, tr('译图'))
        self.preview_tabs.currentChanged.connect(self._on_preview_tab_changed)
        layout.addWidget(self.preview_tabs, 1)
        return group

    def _on_preview_tab_changed(self, index: int) -> None:
        if hasattr(self, '_preview_orig_btn'):
            (self._preview_orig_btn if index == 0 else self._preview_result_btn).setChecked(True)

    def _build_settings_panel(self) -> QWidget:
        panel = QFrame()
        panel.setObjectName("settingsInspector")
        panel.setMinimumWidth(304)
        panel.setMaximumWidth(400)
        self._settings_panel = panel
        outer = QVBoxLayout(panel)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self._pref_container = QScrollArea()
        self._pref_container.setWidgetResizable(True)
        self._pref_container.setFrameShape(QFrame.NoFrame)
        self._pref_container.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        pref_content = QWidget()
        self._pref_container.setWidget(pref_content)
        pref_layout = QVBoxLayout(pref_content)
        pref_layout.setContentsMargins(10, 8, 10, 10)
        pref_layout.setSpacing(8)

        # 1. Language & Output
        self._section_language = CollapsibleSection(tr('语言与输出'), expanded=True)
        self._source_language = QComboBox()
        for code, label in SOURCE_LANGUAGES:
            self._source_language.addItem(tr(label), code)
        self._source_language.setCurrentIndex(max(0, self._source_language.findData(self.config.get("source_language", "ja"))))
        self._source_language.setToolTip(tr('其它语言可在设置中接入自定义 OCR'))
        self._source_language.currentIndexChanged.connect(self._change_source_language)
        self._section_language.add_row(tr('原文语言'), self._source_language)

        self._target_language = QComboBox()
        self._target_language.setAccessibleName(tr('译文简繁切换'))
        for code, label in TARGET_LANGUAGES:
            self._target_language.addItem(tr(label), code)
        self._target_language.setCurrentIndex(max(0, self._target_language.findData(self.config.get('target_language', 'zh-Hans'))))
        self._target_language.setToolTip(tr('选择简体中文或繁體中文，自动保存并用于后续翻译。'))
        self._target_language.currentIndexChanged.connect(self._change_target_language)
        self._section_language.add_row(tr('译文语言'), self._target_language)

        output_widget = QWidget()
        output_row = QHBoxLayout(output_widget)
        output_row.setContentsMargins(0, 0, 0, 0)
        output_row.setSpacing(6)
        self._output_dir_input = ElidedPathLineEdit(str(self.config.get("page_output_dir", "")))
        self._output_dir_input.setMinimumWidth(80)
        self._output_dir_input.editingFinished.connect(self._apply_output_dir)
        self._browse_output_btn = QPushButton(tr('浏览'))
        self._browse_output_btn.setProperty("role", "secondary")
        self._browse_output_btn.setProperty("compact", True)
        self._browse_output_btn.clicked.connect(self._browse_output_dir)
        output_row.addWidget(self._output_dir_input, 1)
        output_row.addWidget(self._browse_output_btn)
        self._section_language.add_row(tr('输出目录'), output_widget)
        pref_layout.addWidget(self._section_language)

        # 2. Font & Typography
        self._section_typography = CollapsibleSection(tr('字体与排版'), expanded=True)
        self._font_picker = TranslationFontPicker(self.config)
        self._font_picker.selection_changed.connect(self._change_translation_font)
        self._section_typography.add_widget(self._font_picker)
        self._translation_color = TextColorPicker(self.config.get('text_color'))
        self._translation_color.setAccessibleName(tr('译文默认文字颜色'))
        self._translation_color.color_changed.connect(self._change_translation_color)
        self._section_typography.add_row(tr('文字颜色'), self._translation_color)

        self._translation_alignment = QComboBox()
        self._translation_alignment.setAccessibleName(tr('译文默认竖排对齐'))
        for value, label in VERTICAL_ALIGNMENTS:
            self._translation_alignment.addItem(tr(label), value)
        self._translation_alignment.setCurrentIndex(self._translation_alignment.findData(self.config['vertical_alignment']))
        self._translation_alignment.setToolTip(tr('自动保存，下次翻译生效；竖排各列按最长列的顶部或底部对齐，整组文字保持居中。横排不受影响。'))
        self._translation_alignment.currentIndexChanged.connect(self._change_translation_alignment)
        self._section_typography.add_row(tr('竖排对齐'), self._translation_alignment)
        pref_layout.addWidget(self._section_typography)

        # 3. Translation Context
        self._section_context = CollapsibleSection(tr('翻译上下文'), expanded=True)
        prompt_label = QLabel(tr('背景提示词'))
        prompt_label.setProperty("muted", True)
        self._prompt_input = QPlainTextEdit()
        self._prompt_input.setObjectName('prefInput')
        self._prompt_input.setPlaceholderText(
            tr('可填写故事背景、世界观、人物关系、语气风格等，翻译时会自动附加到提示词中')
        )
        self._prompt_input.setMinimumHeight(60)
        self._prompt_input.setMaximumHeight(80)
        self._section_context.add_widget(prompt_label)
        self._section_context.add_widget(self._prompt_input)

        names_header = QHBoxLayout()
        names_header.setContentsMargins(0, 0, 0, 0)
        names_header.setSpacing(6)
        names_label = QLabel(tr('人名对照（每行一个）'))
        names_label.setProperty("muted", True)
        names_header.addWidget(names_label, 1)
        self._terminology_btn = QPushButton(tr('作品术语库'))
        self._terminology_btn.setProperty('role', 'secondary')
        self._terminology_btn.setProperty('compact', True)
        self._terminology_btn.clicked.connect(self._edit_terminology)
        names_header.addWidget(self._terminology_btn)
        names_header_widget = QWidget()
        names_header_widget.setLayout(names_header)
        self._names_input = QPlainTextEdit()
        self._names_input.setObjectName('prefInput')
        self._names_input.setPlaceholderText(tr('每行一个人名，按译文简繁填写，例如：\n路飞\n娜美\n索隆'))
        self._names_input.setMinimumHeight(60)
        self._names_input.setMaximumHeight(80)
        self._terminology_summary = QLabel()
        self._terminology_summary.setWordWrap(True)
        self._terminology_summary.setProperty('muted', True)
        self._section_context.add_widget(names_header_widget)
        self._section_context.add_widget(self._names_input)
        self._section_context.add_widget(self._terminology_summary)
        pref_layout.addWidget(self._section_context)

        # 4. Advanced (collapsed by default)
        self._section_advanced = CollapsibleSection(tr('高级'), expanded=False)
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
        cuda_layout.setContentsMargins(0, 0, 0, 0)
        cuda_layout.setSpacing(6)
        cuda_layout.addWidget(self._cuda_toggle)
        cuda_layout.addWidget(self._cuda_help, 0, Qt.AlignVCenter)
        cuda_layout.addStretch(1)
        self._section_advanced.add_layout(cuda_layout)

        self._device_status_label = QLabel(tr('设备状态将在模型加载后显示'))
        self._device_status_label.setObjectName('deviceSummary')
        self._device_status_label.setWordWrap(True)
        self._section_advanced.add_widget(self._device_status_label)

        self._device_warning_label = QLabel()
        self._device_warning_label.setObjectName('deviceWarning')
        self._device_warning_label.setWordWrap(True)
        self._device_warning_label.setVisible(False)
        self._section_advanced.add_widget(self._device_warning_label)

        self._retain_translation_context = QCheckBox(tr('保留上下文缓存'))
        self._retain_translation_context.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        self._retain_translation_context.setChecked(self.config.get('retain_translation_context', False))
        self._retain_translation_context.setToolTip(tr('开启后多次翻译沿用同一上下文，并锁定断点续传；仅在任务开始时检查。'))
        self._section_advanced.add_widget(self._retain_translation_context)

        context_hint = QLabel(tr('上下文始终参与翻译。关闭后，下次任务开始前清空前文；缓存仍会保存。'))
        context_hint.setObjectName('translationContextHint')
        context_hint.setWordWrap(True)
        context_hint.setProperty('muted', True)
        self._section_advanced.add_widget(context_hint)

        self._resume_enabled = QCheckBox(tr('断点续传：跳过已完成页面'))
        self._resume_enabled.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        self._resume_enabled.setChecked(self.config.get('resume_enabled', True))
        self._resume_enabled.setToolTip(tr('中断后重新添加原文件并使用同一输出目录，即可继续。取消勾选将从头翻译。'))
        self._resume_enabled.toggled.connect(self._save_translation_preferences)
        self._section_advanced.add_widget(self._resume_enabled)
        self._sync_context_retention()
        self._retain_translation_context.toggled.connect(self._context_retention_changed)
        pref_layout.addWidget(self._section_advanced)
        pref_layout.addStretch(1)

        self._prompt_input.setPlainText(self.config.get("translation_prompt", ""))
        self._names_input.setPlainText(self.config.get("chinese_names", ""))
        self._pref_save_timer = QTimer(self)
        self._pref_save_timer.setSingleShot(True)
        self._pref_save_timer.setInterval(400)
        self._pref_save_timer.timeout.connect(self._save_translation_preferences)
        self._prompt_input.textChanged.connect(self._schedule_save_preferences)
        self._names_input.textChanged.connect(self._schedule_save_preferences)

        outer.addWidget(self._pref_container, 1)

        footer = QFrame()
        footer.setObjectName("inspectorFooter")
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(14, 8, 14, 8)
        footer_layout.setSpacing(8)
        self._pref_scroll_value = 0
        self._pref_save_error = False
        self._pref_status = QLabel(tr('设置已自动保存'))
        self._pref_status.setWordWrap(True)
        self._pref_status.setProperty('muted', True)
        self._pref_retry = QPushButton(tr('重试保存'))
        self._pref_retry.setProperty('role', 'secondary')
        self._pref_retry.setProperty('compact', True)
        self._pref_retry.setVisible(False)
        self._pref_retry.clicked.connect(self._save_translation_preferences)
        footer_layout.addWidget(self._pref_status, 1)
        footer_layout.addWidget(self._pref_retry)
        outer.addWidget(footer)
        return panel

    def _build_bottom_bar(self) -> QWidget:
        bar = QFrame()
        bar.setObjectName("bottomActionBar")
        bar.setFixedHeight(56)
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(16, 8, 16, 8)
        layout.setSpacing(10)

        self._bottom_status_dot = QLabel()
        self._bottom_status_dot.setObjectName('statusDot')
        self._bottom_status_dot.setFixedSize(8, 8)
        self._bottom_status_dot.setProperty('state', 'idle')
        layout.addWidget(self._bottom_status_dot)

        self._bottom_status_btn = QPushButton(tr('就绪'))
        self._bottom_status_btn.setObjectName('bottomStatusBtn')
        self._bottom_status_btn.setCursor(Qt.PointingHandCursor)
        self._bottom_status_btn.setToolTip(tr('点击展开或收起日志抽屉'))
        self._bottom_status_btn.clicked.connect(lambda: self._log_toggle.toggle())
        layout.addWidget(self._bottom_status_btn)

        self._bottom_progress = QProgressBar()
        self._bottom_progress.setObjectName('bottomProgressBar')
        self._bottom_progress.setFixedWidth(120)
        self._bottom_progress.setTextVisible(False)
        self._bottom_progress.setVisible(False)
        layout.addWidget(self._bottom_progress)

        self._log_toggle = QPushButton(tr('日志 ▴'))
        self._log_toggle.setCheckable(True)
        self._log_toggle.setChecked(False)
        self._log_toggle.setProperty("role", "quiet")
        self._log_toggle.setProperty("compact", True)
        self._log_toggle.setToolTip(tr('展开或收起底部日志抽屉'))
        self._log_toggle.toggled.connect(self._toggle_log_panel)
        layout.addWidget(self._log_toggle)

        layout.addStretch(1)

        self._pref_toggle = QPushButton(tr('翻译偏好'))
        self._pref_toggle.setCheckable(True)
        self._pref_toggle.setProperty("role", "quiet")
        self._pref_toggle.setProperty("compact", True)
        self._pref_toggle.toggled.connect(self._toggle_preferences)
        layout.addWidget(self._pref_toggle)

        self._last_usage_report = None
        self._trial_outputs = []
        self._usage_report_timer = QTimer(self)
        self._usage_report_timer.setSingleShot(True)
        self._usage_report_timer.timeout.connect(self._show_usage)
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
        self._task_trial_action = self._task_menu.addAction(tr('多页试译…'), self._start_trial)
        self._task_menu.addSeparator()
        self._task_usage_action = self._task_menu.addAction(tr('翻译消耗'), self._show_usage)
        self._task_usage_action.setEnabled(False)
        self._task_menu_btn.setMenu(self._task_menu)
        layout.addWidget(self._task_menu_btn)

        self._trial_btn = QPushButton(tr('试译'))
        self._trial_btn.setProperty("role", "secondary")
        self._trial_btn.setToolTip(tr('仅翻译当前选中的一页'))
        layout.addWidget(self._trial_btn)

        self._stop_btn = QPushButton(tr('停止'))
        self._stop_btn.setProperty("role", "quiet")
        self._stop_btn.setToolTip(tr('请求停止，等待后台安全收尾'))
        self._stop_btn.setVisible(False)
        layout.addWidget(self._stop_btn)

        self._start_btn = QPushButton(tr('开始翻译'))
        self._start_btn.setProperty("role", "primary")
        layout.addWidget(self._start_btn)
        return bar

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
        self._append_log(tr('译文竖排对齐已保存：{_0}，下次翻译生效。', _0=self._translation_alignment.currentText()))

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
            pages = _count_file_pages(path)
            item = QListWidgetItem(icon, path.name)
            item.setData(Qt.UserRole, key)
            item.setData(Qt.UserRole + 1, path.name)
            item.setData(Qt.UserRole + 2, pages)
            item.setData(Qt.UserRole + 3, 'pending')
            item.setToolTip(str(path))
            item.setText(self._format_queue_item(path.name, pages, 'pending'))
            item.setSizeHint(QSize(180, 68))
            self.file_list.addItem(item)
            if first_added is None:
                first_added = item
            existing.add(key)
            added += 1
        if added:
            self._completed_flash = False
            self._complete_flash_timer.stop()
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

    @staticmethod
    def _format_queue_item(name: str, pages: int, state_key: str) -> str:
        state_labels = {
            'pending': tr('待处理'),
            'running': tr('进行中'),
            'done': tr('完成'),
            'failed': tr('失败'),
            'cancelled': tr('已取消'),
        }
        label = state_labels.get(state_key, tr('待处理'))
        return tr('{_0}\n{_1} 页 · {_2}', _0=name, _1=pages, _2=label)

    def _set_item_state(self, item: QListWidgetItem, state_key: str) -> None:
        name = item.data(Qt.UserRole + 1) or Path(item.data(Qt.UserRole)).name
        pages = int(item.data(Qt.UserRole + 2) or 1)
        item.setData(Qt.UserRole + 3, state_key)
        item.setText(self._format_queue_item(name, pages, state_key))

    def _total_queue_pages(self) -> int:
        return sum(int(self.file_list.item(i).data(Qt.UserRole + 2) or 1) for i in range(self.file_list.count()))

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
            self.original_view.clear(tr('拖入漫画或文件夹'))
            self.result_view.clear(tr('等待翻译结果'))
            self.step_panel.reset()
        self._completed_flash = False
        self._complete_flash_timer.stop()
        if self.step_panel._task_phase != 'idle':
            self.step_panel.reset()
        self._sync_step_panel_queue()
        self._update_actions()

    def _clear_files(self) -> None:
        self.file_list.clear()
        self.results.clear()
        self.original_view.clear(tr('拖入漫画或文件夹'))
        self.result_view.clear(tr('等待翻译结果'))
        self.stage_label.setText(tr('尚未开始'))
        self._progress_label.setText(tr('0 / 0 个文件'))
        self._page_progress_label.setText(tr('页数待确定'))
        self._completed_flash = False
        self._complete_flash_timer.stop()
        self.step_panel.reset()
        self._sync_step_panel_queue()
        if self.warmup_worker is None:
            self._set_status(tr('就绪'), "idle")
        self._update_actions()

    def _set_status(self, text: str, state: str = "idle") -> None:
        self.status_label.setText(text)
        self.status_label.setProperty("state", state)
        self._status_dot.setProperty("state", state)
        refresh_style(self.status_label)
        refresh_style(self._status_dot)
        if hasattr(self, '_bottom_status_dot'):
            self._bottom_status_dot.setProperty("state", state)
            refresh_style(self._bottom_status_dot)
            set_pulse(self._bottom_status_dot, state in ('running', 'warming'))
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
        self._refresh_bottom_status(text, state)

    def _refresh_bottom_status(self, text: str | None = None, state: str | None = None) -> None:
        if not hasattr(self, '_bottom_status_btn'):
            return
        status_text = text if text is not None else self.status_label.text()
        if state == 'running' or (
            self.worker is not None
            and (not hasattr(self.worker, 'is_paused') or not self.worker.is_paused())
            and not self._stop_requested
        ):
            done = self._page_done_count
            total = self._page_total_count
            if total > 0:
                msg = tr('第 {_0}/{_1} 页', _0=done, _1=total)
                if done > 0 and done < total and self._task_clock.isValid():
                    elapsed_s = self._task_clock.elapsed() / 1000.0
                    eta_s = max(1, round(elapsed_s * (total - done) / done))
                    msg += tr(' · 预计剩余 {_0:02d}:{_1:02d}', _0=eta_s // 60, _1=eta_s % 60)
                self._bottom_status_btn.setText(msg)
                return
        self._bottom_status_btn.setText(status_text)

    def _update_elapsed(self):
        if self._task_clock.isValid():
            seconds = self._task_clock.elapsed() // 1000
            self._elapsed_label.setText(tr('耗时 {_0:02d}:{_1:02d}', _0=seconds // 60, _1=seconds % 60))
            if self.worker is not None and (not hasattr(self.worker, 'is_paused') or not self.worker.is_paused()):
                self._refresh_bottom_status(state='running')

    def _step_start_spinner(self) -> None:
        warming = self.warmup_worker is not None and self.warmup_worker.isRunning()
        if not warming:
            self._spinner_timer.stop()
            self._start_btn.setIcon(QIcon())
            return
        self._spinner_angle = (self._spinner_angle + 30) % 360
        self._start_btn.setIcon(_spinner_icon(self._spinner_angle))
        self._start_btn.setIconSize(QSize(14, 14))

    def _clear_complete_flash(self) -> None:
        self._completed_flash = False
        self._update_actions()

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
        self.stage_label.setText(tr('正在加载本地模型…'))
        self._progress_label.setText(tr('模型预热'))
        self._bottom_progress.setRange(0, 0)
        self._bottom_progress.setVisible(True)
        self._set_status(tr('模型准备中'), "warming")
        if not reduced_motion():
            self._spinner_timer.start()
        self._update_actions()
        self._append_log(tr('正在预热 AI 管线...'))

    def _on_warmup_log(self, message: str) -> None:
        if message:
            clean = _sanitize_warmup_message(message)
            self.stage_label.setText(clean)
            if self.warmup_worker is not None:
                self._bottom_status_btn.setText(clean)

    def _on_warmup_finished(self, success: int, failed: int) -> None:
        if self.warmup_worker is not None:
            self.warmup_worker.wait()
            self.warmup_worker.deleteLater()
        self.warmup_worker = None
        self._spinner_timer.stop()
        self._start_btn.setIcon(QIcon())
        self._bottom_progress.setVisible(False)
        self._progress_label.setText(tr('0 / 0 个文件'))
        self._page_progress_label.setText(tr('页数待确定'))
        if self.pipeline is None:
            self.stage_label.setText(tr('模型初始化未完成，请打开日志或诊断查看原因'))
            self._set_status(tr('模型准备失败'), "error")
        else:
            self.stage_label.setText(tr('模型已就绪，添加文件后即可开始'))
            self._set_status(tr('就绪'), "ready")
        self._update_actions()

    def _on_start_btn_clicked(self) -> None:
        if self.worker is not None and self.worker.isRunning():
            if self.worker.is_paused():
                self.worker.resume()
                self._set_status(tr('正在翻译'), "running")
            else:
                self.worker.pause()
                self._set_status(tr('已暂停'), "warning")
            self._update_actions()
            return
        self._completed_flash = False
        self._complete_flash_timer.stop()
        self._start_translation()

    def _start_trial_translation(self) -> None:
        selected = self.file_list.selectedItems()
        if not selected:
            return
        target = Path(selected[-1].data(Qt.UserRole))
        self._start_translation(files_override=[target], trial=True)

    def _start_translation(self, files_override: list[Path] | bool | None = None, *, trial: bool = False, trial_pages: int = 0) -> None:
        if isinstance(files_override, bool):
            files_override = None
        if self.worker is not None or self.warmup_worker is not None:
            return
        self._warmup_timer.stop()
        self._stop_requested = False
        self._completed_flash = False
        self._complete_flash_timer.stop()
        self._trial_mode = bool(trial)
        files = list(files_override) if files_override is not None else self._all_files()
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
        target_keys = {str(path.resolve()) for path in files}
        self._worker_file_keys = [str(path.resolve()) for path in files]
        if not trial_pages:
            for index in range(self.file_list.count()):
                item = self.file_list.item(index)
                key = item.data(Qt.UserRole)
                if key in target_keys:
                    self._set_item_state(item, 'pending')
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
        self._page_done_count = 0
        self._page_total_count = 0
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

        self._bottom_progress.setRange(0, 0)
        self._bottom_progress.setVisible(True)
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
            self._update_actions()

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
        running = self.worker is not None and (not hasattr(self.worker, 'isRunning') or self.worker.isRunning())
        warming = self.warmup_worker is not None and self.warmup_worker.isRunning()
        count = self.file_list.count()
        selected_count = len(self.file_list.selectedItems())
        total_pages = self._total_queue_pages()
        if running:
            paused = self.worker.is_paused() if hasattr(self.worker, 'is_paused') else False
            self._start_btn.setText(tr('继续') if paused else tr('暂停'))
            self._start_btn.setEnabled(not self._stop_requested)
            self._start_btn.setToolTip(tr('继续当前翻译任务') if paused else tr('暂停当前翻译任务'))
        elif warming:
            self._start_btn.setText(tr('模型准备中…'))
            self._start_btn.setEnabled(False)
            self._start_btn.setToolTip(tr('本地模型正在准备，完成后即可开始'))
        elif self._completed_flash and count > 0:
            self._start_btn.setText(tr('已完成 ✓'))
            self._start_btn.setEnabled(True)
            self._start_btn.setToolTip(tr('翻译已完成；点击可重新开始'))
        elif count > 0:
            self._start_btn.setText(tr('开始翻译（{_0} 页）', _0=total_pages))
            self._start_btn.setEnabled(True)
            self._start_btn.setToolTip(tr('开始处理当前队列中的 {_0} 页', _0=total_pages))
        else:
            self._start_btn.setText(tr('开始翻译'))
            self._start_btn.setEnabled(False)
            self._start_btn.setToolTip(tr('请先添加漫画'))

        self._trial_btn.setEnabled(not running and not warming and selected_count > 0)
        self._trial_btn.setToolTip(
            tr('仅翻译当前选中的一页') if selected_count > 0 else tr('请先在队列中选择一页')
        )
        self._usage_btn.setEnabled(not running and bool(self._last_usage_report))
        self._task_menu_btn.setEnabled(not running)
        self._task_terms_action.setEnabled(not running)
        self._task_trial_action.setEnabled(not running and not warming and count > 0)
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
        self.step_panel.setVisible(running)
        self.preview_tabs.tabBar().setEnabled(count > 0)
        if hasattr(self, '_preview_orig_btn'):
            self._preview_orig_btn.setEnabled(count > 0)
            self._preview_result_btn.setEnabled(count > 0)

        selected = self.file_list.selectedItems()
        output = self.results.get(selected[-1].data(Qt.UserRole)) if selected else None
        can_edit_single = bool(output and (
            Path(output).suffix.lower() not in PROJECT_EXTS or project_link_path(output).is_file()))
        self._edit_result_btn.setEnabled(can_edit_single)
        self._edit_result_btn.setVisible(can_edit_single)
        self._edit_result_btn.setToolTip(tr('精修已生成的结果') if can_edit_single else tr('请选择已完成且带精修资料的结果'))
        editable = self._editable_outputs()
        can_edit_all = bool(editable) and not running
        self._edit_all_btn.setEnabled(can_edit_all)
        self._edit_all_btn.setVisible(bool(editable))
        self._edit_all_btn.setToolTip(
            tr('把上次任务的全部结果加入嵌字精修列表') if editable
            else tr('上次任务还没有可精修的结果'))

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
        if not getattr(self.worker, '_trial_limit', 0):
            keys = getattr(self, '_worker_file_keys', None)
            target_key = keys[index - 1] if keys and 0 < index <= len(keys) else None
            for row in range(self.file_list.count()):
                item = self.file_list.item(row)
                if (target_key is not None and item.data(Qt.UserRole) == target_key) or (
                    target_key is None and row == index - 1
                ):
                    state_key = {'failed': 'failed', 'cancelled': 'cancelled'}.get(event['state'], 'running')
                    self._set_item_state(item, state_key)
                    break

    def _on_page_progress(self, done, total):
        self._page_done_count = done
        self._page_total_count = total
        self._page_progress_label.setText(tr('已处理 {_0} / {_1} 页', _0=done, _1=total))
        if total > 0:
            self._bottom_progress.setRange(0, total)
            self._bottom_progress.setValue(min(done, total))
        self._refresh_bottom_status()

    @staticmethod
    def _provider_label(providers) -> str:
        return 'CUDA' if any('CUDA' in p for p in providers) else 'CPU'

    def _update_device_status(self, pipeline) -> None:
        if not hasattr(self, '_device_status_label') or pipeline is None:
            return
        stages = []
        cpu_fallbacks = []
        det = getattr(pipeline, 'detector', None)
        det_session = getattr(det, 'session', None)
        if det_session is not None and hasattr(det_session, 'get_providers'):
            dev = self._provider_label(det_session.get_providers())
            stages.append(tr('检测: {_0}', _0=dev))
            if dev == 'CPU':
                cpu_fallbacks.append(tr('检测'))
        ocr_engine = getattr(pipeline, 'ocr_engine', None)
        ocr_rec = getattr(ocr_engine, 'recognizer', None) if ocr_engine is not None else None
        ocr_providers = []
        if ocr_rec is not None:
            for value in vars(ocr_rec).values():
                if hasattr(value, 'get_providers'):
                    ocr_providers.extend(value.get_providers())
        if ocr_providers:
            dev = self._provider_label(ocr_providers)
            stages.append(f'OCR: {dev}')
            ocr_cpu_expected = (
                getattr(pipeline, 'ocr_backend_active', '') == 'charspot'
                or getattr(ocr_rec, 'vision_name', '') == 'vision_int4.onnx'
            )
            if dev == 'CPU' and not ocr_cpu_expected:
                cpu_fallbacks.append('OCR')
        inp = getattr(pipeline, 'inpainter', None)
        inp_sess = getattr(inp, 'onnx_session', None)
        if inp_sess is not None and hasattr(inp_sess, 'get_providers'):
            dev = self._provider_label(inp_sess.get_providers())
            stages.append(tr('修复: {_0}', _0=dev))
            if dev == 'CPU':
                cpu_fallbacks.append(tr('背景修复'))
        summary = ' · '.join(stages) if stages else tr('本地模型已就绪')
        self._device_status_label.setText(tr('运行设备：{_0}', _0=summary))
        if self.config.get('use_gpu', True) and cpu_fallbacks:
            self._device_warning_label.setText(
                tr('已开启 CUDA 加速，但 {_0} 已回退到 CPU 运行（请检查显卡驱动或 CUDA/cuDNN）',
                   _0='、'.join(cpu_fallbacks))
            )
            self._device_warning_label.setVisible(True)
        else:
            self._device_warning_label.setVisible(False)

    def _on_pipeline_ready(self, pipeline) -> None:
        self.pipeline = pipeline
        self.pipeline_fingerprint = config_fingerprint(self.config)
        self._update_device_status(pipeline)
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
                self._set_item_state(item, 'done')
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
                self._set_item_state(item, 'failed')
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
        trial_mode = self._trial_mode
        self._trial_mode = False
        target_keys = set(getattr(self, '_worker_file_keys', []) or [])
        expected_total = len(target_keys) if trial_mode and target_keys else self.file_list.count()
        current = self._current_result_paths()
        if current:
            self._last_outputs = current
            self._save_last_outputs()
        self._elapsed_timer.stop()
        self._bottom_progress.setVisible(False)
        self._update_elapsed()
        if trial:
            self._set_running(False)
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
        if self._stop_requested and total_done < expected_total:
            summary = tr('已停止，完成 {_0} 个文件，失败 {_1} 个文件。', _0=success, _1=failed)
            self.step_panel.mark_cancelled()
            state = "cancelled"
            status = tr('任务已取消')
            for index in range(self.file_list.count()):
                item = self.file_list.item(index)
                key = item.data(Qt.UserRole)
                if trial_mode and target_keys and key not in target_keys:
                    continue
                if key not in self.results and item.data(Qt.UserRole + 3) != 'failed':
                    self._set_item_state(item, 'cancelled')
        elif failed or total_done < expected_total:
            summary = tr('处理结束：成功 {_0} 个文件，失败 {_1} 个文件。', _0=success, _1=failed)
            self.step_panel.mark_failed()
            state = "error"
            status = tr('部分文件失败')
        else:
            summary = tr('全部完成，共 {_0} 个文件。', _0=success)
            self.step_panel.mark_done()
            state = "success"
            status = tr('全部完成')
            if success > 0:
                self._completed_flash = True
                self._complete_flash_timer.start()
                if self.results:
                    selected = self.file_list.selectedItems()
                    key = selected[-1].data(Qt.UserRole) if selected else None
                    out = self.results.get(key) if key else next(iter(self.results.values()), None)
                    if out:
                        self.result_view.set_image(out)
                        self.preview_tabs.setCurrentWidget(self.result_view)
        self._set_running(False)
        self._set_status(status, state)
        self.stage_label.setText(tr(summary))
        self._append_log(summary)
        self._log_panel.flush_all()
        self._update_actions()
        if failed and total_done == expected_total:
            self._show_issue_prompt()
        if state == 'success' and success > 0 and not self._stop_requested:
            self._trigger_christmas_celebration()
            self._maybe_show_star_prompt()

    def _celebration_anchor_rect(self) -> QRect | None:
        central = self.centralWidget()
        if central is None or not isValid(central):
            return None
        for attr in ('_bottom_bar', '_control_bar'):
            bar = getattr(self, attr, None)
            if bar is not None and isValid(bar) and bar.isVisible():
                top_left = bar.mapTo(central, bar.rect().topLeft())
                return QRect(top_left, bar.size())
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
        self._snowfall.register_exclusion_widget(self._settings_panel)
        self._snowfall.register_exclusion_widget(self._bottom_bar)
        self._snowfall.register_exclusion_widget(self._log_panel)
        self._snowfall.register_exclusion_widget(self.error_log_page)
        self._snowfall.register_exclusion_widget(self.editor_page._properties_panel)
        format_painter = getattr(self.editor_page, '_format_painter_panel', None)
        if format_painter is not None:
            self._snowfall.register_exclusion_widget(format_painter)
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

    def _visible_garland_height(self) -> int:
        garland = getattr(self, '_garland_strip', None)
        if garland is None or not isValid(garland) or garland.isHidden():
            return 0
        height_fn = getattr(garland, 'height_for_width', None)
        if callable(height_fn):
            return max(0, int(height_fn(self.width())))
        return max(0, garland.height() or garland.sizeHint().height())

    def _sync_garland_visibility(self) -> None:
        if not isValid(self) or not hasattr(self, '_garland_strip') or not isValid(self._garland_strip):
            return
        on_diagnosis = (
            hasattr(self, 'tabs')
            and hasattr(self, 'error_log_page')
            and self.tabs.currentWidget() is self.error_log_page
        )
        show_garland = is_christmas_decor() and not on_diagnosis
        was_visible = not self._garland_strip.isHidden()
        self._garland_strip.setVisible(show_garland)
        if show_garland:
            self._garland_strip.update()
        if was_visible != show_garland:
            self._apply_compact_layout()

    def _sync_festive_shell(self) -> None:
        if not isValid(self):
            return
        festive = is_christmas_decor()
        if hasattr(self, '_topbar_festive_badge') and isValid(self._topbar_festive_badge):
            self._topbar_festive_badge.setVisible(festive)
            self._topbar_festive_badge.update()
        self._sync_garland_visibility()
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
        self._sync_garland_visibility()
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
            self._pref_scroll_value = self._pref_container.verticalScrollBar().value()
            if self._pref_save_timer.isActive():
                self._save_translation_preferences()
        self._inspector_user_choice = bool(checked)
        self._ui_settings.setValue('ui/inspectorVisible', bool(checked))
        self._settings_panel.setVisible(bool(checked))
        if checked:
            self._restore_preferences_scroll()
        self._apply_compact_layout()

    def _restore_preferences_scroll(self) -> None:
        QTimer.singleShot(0, self, self._apply_preferences_scroll)

    def _apply_preferences_scroll(self) -> None:
        if isValid(self) and isValid(self._pref_container):
            self._pref_container.verticalScrollBar().setValue(self._pref_scroll_value)

    def _update_log_toggle_text(self) -> None:
        if not hasattr(self, '_log_toggle'):
            return
        visible = self._log_toggle.isChecked()
        if visible:
            self._unread_log_errors = 0
            self._log_toggle.setText(tr('日志 ▾'))
        elif self._unread_log_errors > 0:
            self._log_toggle.setText(tr('日志 ▴ ({_0})', _0=self._unread_log_errors))
        else:
            self._log_toggle.setText(tr('日志 ▴'))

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
        self._ui_settings.setValue('ui/logDrawerVisible', bool(visible))
        self._update_log_toggle_text()
        self._apply_compact_layout()

    def _apply_compact_layout(self):
        if not hasattr(self, 'preview_tabs'):
            return
        compact = self.height() < 640
        self._brand_title.setFont(brand_font(28 if self.width() < 960 else 34 if self.width() < 1180 else 38))
        self._header_layout.setContentsMargins(12 if self.width() < 1120 else 20, 6, 12 if self.width() < 1120 else 20, 6)
        self._nav_auto.setText(tr('自动处理'))
        self._nav_editor.setText(tr('嵌字精修'))
        show_settings = self.width() >= 960
        show_output = self.width() >= 1060
        self._settings_btn.setVisible(show_settings)
        self._logs_btn.setVisible(show_settings)
        self._output_btn.setVisible(show_output)
        self._more_btn.setVisible(True)
        if hasattr(self, '_more_settings_action'):
            self._more_settings_action.setVisible(not show_settings)
            self._more_logs_action.setVisible(not show_settings)
            self._more_output_action.setVisible(not show_output)

        if self._inspector_user_choice is None:
            want_inspector = self.width() >= 980
            if self._pref_toggle.isChecked() != want_inspector:
                self._pref_toggle.blockSignals(True)
                self._pref_toggle.setChecked(want_inspector)
                self._pref_toggle.blockSignals(False)
            self._settings_panel.setVisible(want_inspector)

        self.step_panel.set_compact(True)
        self.preview_tabs.setVisible(True)
        self._log_panel.setMaximumHeight(130 if compact else 280)
        margin = 10 if self.width() < 1120 else 16
        self._work_layout.setContentsMargins(margin, 6 if compact else 10, margin, 8)
        self._work_layout.setSpacing(6)
        self._queue_layout.setContentsMargins(12, 8, 12, 10)
        self._queue_layout.setSpacing(6 if compact else 8)
        self._drop_hint.setVisible(not compact)
        self._drop_title.setVisible(self.height() >= 560)
        if hasattr(self, '_nav_underline') and hasattr(self, '_nav_sync_timer'):
            self._nav_sync_timer.start()

    def _sync_nav_underline(self) -> None:
        if hasattr(self, '_nav_underline') and isValid(self._nav_underline):
            self._nav_underline.sync_immediately()
        if hasattr(self, '_preview_nav_underline') and isValid(self._preview_nav_underline):
            self._preview_nav_underline.sync_immediately()

    def showEvent(self, event):
        super().showEvent(event)
        apply_window_chrome(self)
        self._apply_compact_layout()
        QTimer.singleShot(0, self, self._apply_deferred_compact_layout)
        if getattr(self, '_pending_seasonal_notice', None):
            QTimer.singleShot(0, self, self._flush_pending_seasonal_notice)
        if not self._warmup_scheduled and self.pipeline is None:
            self._warmup_scheduled = True
            self._warmup_timer.start()

    def _apply_deferred_compact_layout(self) -> None:
        if isValid(self) and isValid(self._pref_container):
            self._apply_compact_layout()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._apply_compact_layout()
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
        self._pref_status.setText(tr('设置已自动保存'))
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
            if not self._log_toggle.isChecked():
                self._unread_log_errors += 1
                self._update_log_toggle_text()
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
        self._nav_sync_timer.stop()
        self._spinner_timer.stop()
        self._complete_flash_timer.stop()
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
        for key, splitter in (("queueColumns", self.queue_splitter), ("drawerLog", self.work_splitter)):
            self._ui_settings.setValue(f"ui/{key}", splitter.saveState())
        self._ui_settings.setValue("ui/logDrawerVisible", self._log_toggle.isChecked())
        if self._inspector_user_choice is not None:
            self._ui_settings.setValue("ui/inspectorVisible", self._inspector_user_choice)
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
