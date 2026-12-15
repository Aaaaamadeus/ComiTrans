from __future__ import annotations

from comic_translate_core.pipeline_settings import apply_runtime_settings, TranslationSettings
from comic_translate_core.translation_context import TranslationContext
from comic_translate_core.errors import TaskCancelledError, TranslationError
from .i18n import tr

import contextlib
import io
import sys
import traceback
import threading
import uuid
from time import perf_counter
from copy import copy
from comic_translate_core.page_prefetch import PagePrefetch
from comic_translate_core.inference_control import inference_cancellation
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from . import config as app_config
from .pdf_utils import PdfPageRenderer, plan_pdf_pages, RenderedPdfPage
from .cbz import CbzReader, PROJECT_EXTS
from .pdf_project import create_pdf_project, publish_pdf_project, publish_project, write_project_metadata
from .checkpoints import DocumentCheckpoint
from .productivity import UsageMeter, desktop_translation_config
from .desktop_translation import DesktopTranslationMixin
from comic_translate_core.languages import OCR_CONFIG_KEYS
from comic_translate_core.chinese import normalize_target_language
from comic_translate_core.layout_options import normalize_text_color, normalize_vertical_alignment


@dataclass
class _PageJob:
    document: "_DocumentJob"
    input_path: Path
    output_path: Path
    page_number: int = 1
    page_size_points: tuple[float, float] | None = None
    resumed: bool = False
    completed: bool = False


@dataclass
class _DocumentJob:
    index: int
    source_path: Path
    output_path: Path
    is_pdf: bool
    pages: list[_PageJob] = field(default_factory=list)
    error: str = ""
    error_stack: str = ""
    project_dir: Path | None = None
    checkpoint: DocumentCheckpoint | None = None
    error_lock: object = field(default_factory=threading.Lock, repr=False, compare=False)


class QtTextStream(io.TextIOBase):
    """把 worker 里的 print 输出转发成 Qt 日志信号。"""

    def __init__(self, callback):
        super().__init__()
        self._callback = callback
        self._buffers = {}
        self._lock = threading.RLock()

    def write(self, text: str) -> int:
        with self._lock:
            thread_id = threading.get_ident()
            buffer = self._buffers.get(thread_id, "") + text
            while "\n" in buffer:
                line, buffer = buffer.split("\n", 1)
                line = line.rstrip()
                if line:
                    self._callback(line)
            self._buffers[thread_id] = buffer
        return len(text)

    def flush(self) -> None:
        with self._lock:
            for buffer in self._buffers.values():
                if buffer.strip():
                    self._callback(buffer.rstrip())
            self._buffers.clear()


class BatchWorker(QThread):
    progress = Signal(int, int, str)
    log = Signal(str)
    pipeline_ready = Signal(object)
    image_done = Signal(str, str)
    image_failed = Signal(str, str)
    stage_changed = Signal(int, str, str)
    stage_event = Signal(object)
    workflow_event = Signal(object)
    page_progress = Signal(int, int)
    finished = Signal(int, int)

    def __init__(self, files, output_dir, config, pipeline=None, parent=None):
        super().__init__(parent)
        self._files = [Path(f) for f in files]
        self._output_dir = Path(output_dir)
        self._config = dict(config)
        if self._config.get('retain_translation_context', False):
            self._config['resume_enabled'] = True
        self._pipeline = pipeline
        self._stop = False
        self._pause_event = threading.Event()
        self._pause_event.set()
        self._fatal_error = ""
        self._fatal_lock = threading.Lock()
        self._current_index = 0
        self.task_id = uuid.uuid4().hex
        self._stage_context = threading.local()
        self._pdf_renderer = None
        self._cbz_reader = None
        self._reader_document = None
        self._last_page = None
        self._usage_meter = UsageMeter(lambda usage: self._emit_workflow('usage', usage=usage))
        self.usage_report = {}
        self._trial_limit = max(0, min(3, int(self._config.get('trial_page_limit') or 0)))
        if self._trial_limit:
            self._config.update(resume_enabled=False, retain_translation_context=False)

    def stop(self) -> None:
        self._stop = True
        self._pause_event.set()

    def pause(self) -> None:
        self._pause_event.clear()

    def resume(self) -> None:
        self._pause_event.set()

    def is_paused(self) -> bool:
        return not self._pause_event.is_set()

    def _wait_if_paused(self) -> None:
        while not self._pause_event.is_set() and not self._is_stopped():
            self._pause_event.wait(0.1)

    def _is_stopped(self) -> bool:
        return self._stop or bool(self._fatal_error)

    def _emit_stage(self, stage: str, message: str) -> None:
        # Compatibility adapter: the existing pipeline reports completions for
        # these callbacks. Translation also reports requests and continuations.
        state = "done" if stage in {"detect", "ocr", "inpaint", "typeset", "save"} or (stage == "translate" and message == "翻译完成") else "running"
        page = getattr(self._stage_context, "page", None)
        if page is not None:
            if stage == "translate" and getattr(self._stage_context, "blank", False):
                state, message = "skipped", "无可翻译文本，跳过 API 请求"
            self._page_event(stage, state, message)
        index = page.document.index if page is not None else self._current_index
        if stage == "start" and index > 0:
            message = f"{self._files[index - 1].name}: 开始处理"
        display_message = (tr('{_0}: 开始处理', _0=self._files[index - 1].name)
                           if stage == 'start' and index > 0 else tr(message))
        self.stage_changed.emit(index, stage, display_message)
        self._log_pipeline_output(message)

    def _emit_workflow(self, event_type: str, **payload) -> None:
        self.workflow_event.emit({
            "task_id": self.task_id,
            "type": event_type,
            **payload,
        })

    def _page_event(self, stage, state, message):
        page = getattr(self._stage_context, "page", None)
        if page is not None:
            self.stage_event.emit({
                "task_id": self.task_id,
                "page_id": f"{page.document.index}:{page.page_number}",
                "document_index": page.document.index,
                "page_label": self._page_label(page),
                "stage": stage, "state": state, "message": message,
            })

    def _translate_page(self, page, prepared):
        self._stage_context.page = page
        self._stage_context.blank = not any(text.strip() for text in prepared["ocr_texts"])
        try:
            result = self._pipeline.translate_page_batch(prepared["ocr_texts"], prepared["img_cv"])
            self._page_event("translate", "skipped" if self._stage_context.blank else "done", "无可翻译文本，跳过 API 请求" if self._stage_context.blank else "翻译完成")
            return result
        except TaskCancelledError:
            self._page_event('translate', 'cancelled', '已取消')
            raise
        except Exception as exc:
            self._page_event("translate", "failed", str(exc))
            raise

    def _configure_pipeline(self, pipeline) -> None:
        pipeline.usage_meter = self._usage_meter
        pipeline.cancel_callback = self._is_stopped
        pipeline.progress_callback = self._emit_stage
        pipeline.watermark_enabled = bool(self._config.get("watermark_enabled", True))
        pipeline.signature_enabled = bool(self._config.get("signature_enabled", False))
        pipeline.signature_translator = str(self._config.get("signature_translator") or "").strip()
        pipeline.signature_typesetter = str(self._config.get("signature_typesetter") or "").strip()
        pipeline.signature_proofreader = str(self._config.get("signature_proofreader") or "").strip()
        fonts = self._config.get('font_map')
        typesetter = getattr(pipeline, 'typesetter', None)
        fallbacks = tuple(self._config.get('font_fallbacks') or ())
        size = int(self._config.get('font_size') or 16)
        if fonts and typesetter is not None and (
            typesetter.font_map != fonts or typesetter.base_font_size != size
            or getattr(typesetter, 'fallback_fonts', ()) != fallbacks
        ):
            from vertical_typesetter import VerticalTypesetter
            pipeline.typesetter = VerticalTypesetter(fonts, size, fallback_fonts=fallbacks)

    def _log_pipeline_output(self, message):
        page = getattr(self._stage_context, 'page', None)
        self.log.emit(f'[{self._page_label(page)}] {message}' if page is not None else message)

    @contextlib.contextmanager
    def _capture_pipeline_output(self):
        stream = QtTextStream(self._log_pipeline_output)
        old_out, old_err = sys.stdout, sys.stderr
        sys.stdout = stream
        sys.stderr = stream
        try:
            yield
        finally:
            stream.flush()
            sys.stdout = old_out
            sys.stderr = old_err

    def _build_pipeline(self):
        main_dir = str(app_config.MAIN_DIR)
        if main_dir not in sys.path:
            sys.path.insert(0, main_dir)

        self.log.emit("[预热] 开始导入 comic_translator_pipeline")
        from comic_translator_pipeline import ComicTranslatorPipeline
        self.log.emit("[预热] pipeline 导入完成")

        self.log.emit("[预热] 开始实例化 AI 管线")
        with self._capture_pipeline_output():
            class DesktopPipeline(DesktopTranslationMixin, ComicTranslatorPipeline):
                pass
            pipeline = DesktopPipeline(
                det_model_path=self._config["detector_model"],
                cuda_detector_model_path=self._config.get("cuda_detector_model"),
                font_map=self._config["font_map"],
                font_size=self._config["font_size"],
                fallback_fonts=self._config.get('font_fallbacks'),
                use_gpu=self._config["use_gpu"],
                lama_path=self._config["lama_model"],
                ocr_model_path=self._config.get("ocr_model"),
                baberu_ocr_model_path=self._config.get("baberu_ocr_model"),
                ocr_backend=self._config.get("ocr_backend", "auto"),
                ocr_config={key: self._config[key] for key in OCR_CONFIG_KEYS if key in self._config},
                translation_model=self._config["translation_model"],
                api_key=self._config["api_key"],
                api_base_url=self._config["api_base_url"],
                translation_prompt=self._config.get("translation_prompt", ""),
                target_language=self._config.get("target_language", "zh-Hans"),
                vertical_alignment=self._config.get("vertical_alignment", "center"),
                text_color=self._config.get("text_color"),
                chinese_names=self._config.get("chinese_names", ""),
                multimodal=self._config.get("multimodal", False),
                multimodal_font_probe=(self._config.get("multimodal_font_probe", False)
                                       and not self._config.get('translation_font_active', False)),
                disable_thinking=self._config.get("disable_thinking", True),
                thinking_level=self._config.get("thinking_level"),
                temperature=self._config.get("temperature"),
                font_probe_samples=self._config.get("font_probe_samples", 3),
                watermark_enabled=bool(self._config.get("watermark_enabled", True)),
                signature_enabled=bool(self._config.get("signature_enabled", False)),
                signature_translator=self._config.get("signature_translator", ""),
                signature_typesetter=self._config.get("signature_typesetter", ""),
                signature_proofreader=self._config.get("signature_proofreader", ""),
                progress_callback=self._emit_stage,
                cancel_callback=self._is_stopped,
            )
        self.log.emit("[预热] 实例化完成")
        self._apply_api_config(pipeline, self._config)
        return pipeline

    def _make_document_jobs(self) -> list[_DocumentJob]:
        documents: list[_DocumentJob] = []
        pdf_dpi = max(96, min(400, int(self._config.get("pdf_dpi") or 200)))
        for index, input_path in enumerate(self._files, start=1):
            is_pdf = input_path.suffix.lower() == ".pdf"
            suffix = ".pdf" if is_pdf else (input_path.suffix.lower() or ".png")
            document = _DocumentJob(
                index=index,
                source_path=input_path,
                output_path=self._output_dir / f"{input_path.stem}_translated{suffix}",
                is_pdf=is_pdf,
            )
            documents.append(document)
            self._current_index = index

            if self._stop:
                break
            try:
                if not input_path.exists():
                    raise FileNotFoundError(f"文件不存在: {input_path}")
                checkpoint_cfg = self._config
                if index < len(self._files) and (
                    self._config.get("watermark_enabled", True) or self._config.get("signature_enabled", False)
                ):
                    checkpoint_cfg = {**self._config, "_non_last_document": True}
                document.checkpoint = DocumentCheckpoint(input_path, document.output_path, checkpoint_cfg)
                if suffix in PROJECT_EXTS:
                    source_dir = document.checkpoint.project_directory()
                    if source_dir is None:
                        source_dir = create_pdf_project(document.output_path)
                        document.checkpoint.set_project_directory(source_dir)
                    document.project_dir = source_dir
                    kind = suffix[1:].upper()
                    self.log.emit(f"[{kind}] {input_path.name}: 精修资料保存在 {source_dir}")
                    if is_pdf:
                        plan = plan_pdf_pages(input_path, source_dir / "source", dpi=pdf_dpi,
                                              cancel_callback=self._check_cancelled)
                        sizes = [(page.width_points, page.height_points) for page in plan]
                        source_paths = [page.image_path for page in plan]
                    else:
                        with CbzReader(input_path) as reader:
                            sizes = reader.page_sizes(self._check_cancelled)
                        source_paths = [source_dir / "source" / f"page_{n:04d}.png"
                                        for n in range(1, len(sizes) + 1)]
                    write_project_metadata(source_dir, input_path.name, sizes)
                    for number, (source, size) in enumerate(zip(source_paths, sizes), 1):
                        document.pages.append(
                            _PageJob(
                                document=document,
                                input_path=source,
                                output_path=source_dir
                                / "translated"
                                / f"page_{number:04d}.png",
                                page_number=number,
                                page_size_points=size,
                            )
                        )
                    self.log.emit(f"[{kind}] {input_path.name}: 共 {len(document.pages)} 页，将按批次准备原分辨率页图")
                else:
                    document.pages.append(
                        _PageJob(
                            document=document,
                            input_path=input_path,
                            output_path=document.output_path,
                        )
                    )
                for page in document.pages:
                    page.resumed = document.checkpoint.completed(page.page_number, page.output_path)
                resumed = sum(page.resumed for page in document.pages)
                if resumed:
                    self.log.emit(f"[续传] {input_path.name}: 跳过 {resumed}/{len(document.pages)} 页已完成结果")
            except Exception as exc:
                document.error = str(exc)
                document.error_stack = traceback.format_exc().strip()
        self._total_pages = sum(len(document.pages) for document in documents)
        self._total_pages_known = all(not document.error for document in documents)
        if self._trial_limit:
            remaining, sampled = self._trial_limit, []
            for document in documents:
                if remaining <= 0:
                    break
                if document.error:
                    sampled.append(document)
                    continue
                document.pages = document.pages[:remaining]
                remaining -= len(document.pages)
                if document.project_dir is not None:
                    write_project_metadata(document.project_dir, document.source_path.name,
                                           [page.page_size_points for page in document.pages])
                sampled.append(document)
            documents = sampled
        return documents

    def _check_cancelled(self):
        if self._is_stopped():
            raise TaskCancelledError("任务已取消")

    def _close_project_reader(self):
        reader = self._pdf_renderer or self._cbz_reader
        if reader is not None:
            reader.close()
        self._pdf_renderer = self._cbz_reader = self._reader_document = None

    def _ensure_project_page(self, page):
        document = page.document
        if document.project_dir is None:
            return
        self._check_cancelled()
        if self._reader_document is not document:
            self._close_project_reader()
            if document.is_pdf:
                dpi = max(96, min(400, int(self._config.get('pdf_dpi') or 200)))
                self._pdf_renderer = PdfPageRenderer(document.source_path, dpi)
            else:
                self._cbz_reader = CbzReader(document.source_path)
            self._reader_document = document
        started = perf_counter()
        kind = document.source_path.suffix[1:].upper()
        self._page_event('start', 'running', f'正在准备原分辨率 {kind} 页图')
        if document.is_pdf:
            self._pdf_renderer.render(
                RenderedPdfPage(page.page_number - 1, page.input_path, *page.page_size_points),
                reuse_cached=True, cancel_callback=self._check_cancelled)
        else:
            self._cbz_reader.render(page.page_number - 1, page.input_path, self._check_cancelled)
        self.log.emit(f'[耗时] {self._page_label(page)}: {kind} 页图准备 {perf_counter() - started:.2f} 秒')

    @staticmethod
    def _page_label(page: _PageJob) -> str:
        if page.document.project_dir is not None:
            return tr('{_0} 第 {_1}/{_2} 页', _0=page.document.source_path.name,
                      _1=page.page_number, _2=len(page.document.pages))
        return page.document.source_path.name

    @staticmethod
    def _set_document_error(
        document: _DocumentJob, exc: Exception, *, include_stack: bool = True
    ) -> None:
        with document.error_lock:
            if document.error:
                return
            document.error = str(exc) or exc.__class__.__name__
            if include_stack:
                document.error_stack = traceback.format_exc().strip()

    @staticmethod
    def _apply_api_config(pipeline, config) -> None:
        apply_runtime_settings(pipeline, desktop_translation_config(config))

    def _cancel_page(self, page):
        self._page_event('cancelled', 'cancelled', '已取消')
        self.stage_changed.emit(page.document.index, 'cancelled',
                                tr('{_0}: 已取消', _0=self._page_label(page)))

    def _prepare_page(self, page):
        self._wait_if_paused()
        if page.resumed:
            return {'ocr_texts': [], 'context_replay': True}
        if self._is_stopped() or page.document.error:
            return None
        self._stage_context.page = page
        self._stage_context.blank = False
        label = self._page_label(page)
        self.stage_changed.emit(page.document.index, 'start', tr('{_0}: 准备中', _0=label))
        try:
            self._ensure_project_page(page)
            started = perf_counter()
            with inference_cancellation(self._check_cancelled):
                prepared = self._preparation_pipeline.prepare_comic_page(str(page.input_path))
            self.log.emit(f'[耗时] {label}: 检测与 OCR {perf_counter() - started:.2f} 秒')
            return prepared
        except TaskCancelledError:
            if not self._fatal_error:
                self._stop = True
            self._cancel_page(page)
        except Exception as exc:
            self._set_document_error(page.document, exc)
            self._page_event('failure', 'failed', str(exc))
        return None

    def _translate_and_cache(self, page, prepared):
        self._wait_if_paused()
        self._stage_context.page = page
        self._stage_context.blank = not any(text.strip() for text in prepared['ocr_texts'])
        try:
            self._check_cancelled()
            if page.resumed:
                entry = page.document.checkpoint.context_entry(page.page_number)
                if entry is not None:
                    self._remember_translation(page, *entry)
                return None
            if page.document.error:
                return None
            cached = page.document.checkpoint.translation(page.page_number, prepared['ocr_texts'])
            if cached is not None:
                self._remember_translation(page, prepared['ocr_texts'], cached)
                self.log.emit(f'[续传] {self._page_label(page)}: 复用已保存译文')
                self._page_event('translate', 'done', '复用已保存译文')
                return cached
            started = perf_counter()
            result = self._translate_page(page, prepared)
            # Persist a valid paid response even if stop arrived during HTTP.
            page.document.checkpoint.save_translation(page.page_number, prepared['ocr_texts'], result)
            self._remember_translation(page, prepared['ocr_texts'], result)
            self.log.emit(f'[耗时] {self._page_label(page)}: API 翻译 {perf_counter() - started:.2f} 秒')
            return result
        except TaskCancelledError:
            if not self._fatal_error:
                self._stop = True
            self._cancel_page(page)
        except Exception as exc:
            self._set_document_error(page.document, exc, include_stack=not isinstance(exc, TranslationError))
            self._page_event('failure', 'failed', str(exc))
            self.log.emit(f'[失败] {self._page_label(page)}: {exc}')
            if isinstance(exc, TranslationError) and getattr(exc, 'fatal', False):
                with self._fatal_lock:
                    if not self._fatal_error:
                        self._fatal_error = str(exc)
                        self.log.emit('[失败] 翻译服务返回全局配置/账户错误，已停止预取和后续请求。')
        return None

    def _remember_translation(self, page, ocr, texts):
        checkpoint = page.document.checkpoint
        generation = self._translation_context.generation
        if checkpoint.context_recorded(page.page_number, generation):
            return
        self._translation_context.record(checkpoint.context_key(page.page_number),
                                         ocr, texts, self._translation_settings)
        checkpoint.mark_context_recorded(page.page_number, generation)
        self._emit_workflow(
            'context',
            page_id=f'{page.document.index}:{page.page_number}',
            context_entries=len(self._translation_context.entries),
        )

    def _repair_page(self, page, prepared):
        self._stage_context.page = page
        self._stage_context.blank = not any(text.strip() for text in prepared['ocr_texts'])
        self._check_cancelled()
        self._page_event('inpaint', 'running', '正在准备背景修复与排版')
        started = perf_counter()
        with inference_cancellation(self._check_cancelled):
            repaired = self._pipeline.repair_comic_page(prepared)
        self.log.emit(f'[耗时] {self._page_label(page)}: 并行修补 {perf_counter() - started:.2f} 秒')
        self._emit_workflow(
            'repair_ready',
            page_id=f'{page.document.index}:{page.page_number}',
            page_label=self._page_label(page),
            document_index=page.document.index,
        )
        return repaired

    def _finish_page(self, page, prepared, translations):
        self._wait_if_paused()
        self._stage_context.page = page
        self._stage_context.blank = not any(text.strip() for text in prepared['ocr_texts'])
        label = self._page_label(page)
        try:
            self._check_cancelled()
            repair = prepared.pop('repair_future', None)
            if repair is not None:
                prepared['repaired'] = repair.result()
            self._check_cancelled()
            page.output_path.parent.mkdir(parents=True, exist_ok=True)
            if repair is None:
                self._page_event('inpaint', 'running', '正在准备背景修复与排版')
            else:
                self._emit_workflow(
                    'join',
                    page_id=f'{page.document.index}:{page.page_number}',
                    page_label=label,
                    document_index=page.document.index,
                )
            started = perf_counter()
            configured_wm = bool(self._config.get("watermark_enabled", True))
            configured_sig = bool(self._config.get("signature_enabled", False))
            is_last = (page is self._last_page) if self._last_page is not None else True
            self._pipeline.watermark_enabled = configured_wm and is_last
            self._pipeline.signature_enabled = configured_sig and is_last
            try:
                with inference_cancellation(self._check_cancelled):
                    self._pipeline.finish_comic_page(str(page.output_path), prepared, translations)
            finally:
                self._pipeline.watermark_enabled = configured_wm
                self._pipeline.signature_enabled = configured_sig
            self.log.emit(f'[耗时] {label}: 修补、嵌字与保存 {perf_counter() - started:.2f} 秒')
            page.document.checkpoint.mark_completed(page.page_number)
            page.completed = True
            return True
        except TaskCancelledError:
            if not self._fatal_error:
                self._stop = True
            self._cancel_page(page)
        except Exception as exc:
            self._set_document_error(page.document, exc)
            self._page_event('failure', 'failed', str(exc))
        return False

    def run(self) -> None:
        task_started = perf_counter()
        main_dir = str(app_config.MAIN_DIR)
        if main_dir not in sys.path:
            sys.path.insert(0, main_dir)
        try:
            from comic_translator_pipeline import TaskCancelledError
        except Exception as exc:
            stack = traceback.format_exc().strip()
            self.log.emit(f"[严重错误] 无法加载翻译管线: {exc}\n{stack}")
            self.finished.emit(0, len(self._files))
            return

        success_count = 0
        failed_count = 0
        total = len(self._files)

        try:
            if self._pipeline is None:
                self._pipeline = self._build_pipeline()
                self.pipeline_ready.emit(self._pipeline)
            else:
                self._apply_api_config(self._pipeline, self._config)
            self._configure_pipeline(self._pipeline)
            if not self._files:
                self.finished.emit(0, 0)
                return
            self._translation_context = TranslationContext.start(
                (self._output_dir / '.translation-context.json' if self._trial_limit else
                 app_config.PROJECT_ROOT / '.cache' / 'translation-context.json'),
                retain=not self._trial_limit and bool(self._config.get('retain_translation_context', False)))
            self._pipeline.translation_context = self._translation_context
            self._pipeline.translation_context_managed = True
            self._translation_settings = TranslationSettings.from_pipeline(self._pipeline)
            _mask = app_config.mask_api_key(str(self._config.get("api_key") or "")) or "空"
            self.log.emit(
                f"[INFO] 翻译模型: {self._config.get('translation_model', '')}，API Key: {_mask}"
            )
            self._output_dir.mkdir(parents=True, exist_ok=True)
            documents = self._make_document_jobs()
            page_jobs = [page for document in documents for page in document.pages]
            self._last_page = page_jobs[-1] if page_jobs else None
            processing_started = perf_counter()
            completed_pages = sum(page.resumed for page in page_jobs)
            self.page_progress.emit(completed_pages, len(page_jobs))
            max_workers = max(1, int(self._config.get("max_workers") or 4))
            self._emit_workflow(
                'plan',
                max_workers=max_workers,
                retain_context=bool(self._config.get('retain_translation_context', False)),
                context_entries=len(self._translation_context.entries),
                pages=[
                    {
                        'page_id': f'{page.document.index}:{page.page_number}',
                        'page_label': self._page_label(page),
                        'document_index': page.document.index,
                        'document_name': page.document.source_path.name,
                        'page_number': page.page_number,
                        'is_pdf': page.document.is_pdf,
                        'resumed': bool(page.resumed),
                    }
                    for page in page_jobs
                ],
            )

            fork = getattr(self._pipeline, 'fork_preparation', None)
            self._preparation_pipeline = fork() if callable(fork) else copy(self._pipeline)
            self.log.emit(f'[流水线] 在途最多 {max_workers} 页；OCR 后翻译与修补分叉并行，翻译按阅读顺序更新上下文，汇合后嵌字保存。')
            # One output capture owns all cooperating threads. Nesting global
            # stdout redirects across producer/API/consumer threads is unsafe.
            with self._capture_pipeline_output(), PagePrefetch(
                page_jobs, self._prepare_page, self._translate_and_cache,
                capacity=max_workers, cancelled=self._is_stopped,
                close_preparation=self._close_project_reader,
                translation_workers=1,
                repair=self._repair_page if callable(getattr(self._pipeline, 'repair_comic_page', None)) else None,
            ) as pages:
                for page, prepared, future in pages:
                    try:
                        if self._is_stopped():
                            break
                        translations = future.result()
                        if not page.resumed and translations is not None and not self._is_stopped():
                            if self._finish_page(page, prepared, translations):
                                completed_pages += 1
                                self.page_progress.emit(completed_pages, len(page_jobs))
                    finally:
                        prepared = future = translations = None
            self._preparation_pipeline = None
            self._stage_context.page = None
            if self._fatal_error:
                for document in documents:
                    if not document.error and not all(p.resumed or p.completed for p in document.pages):
                        document.error = self._fatal_error

            completed = 0
            for document in documents:
                if self._stop:
                    break
                self._current_index = document.index
                if not document.error and document.project_dir is not None:
                    kind = document.source_path.suffix[1:].upper()
                    self._emit_workflow(
                        'publish',
                        document_index=document.index,
                        document_name=document.source_path.name,
                        output_format=kind,
                        state='running',
                    )
                    try:
                        if document.is_pdf:
                            publish_pdf_project(document.output_path, document.project_dir)
                        else:
                            publish_project(document.output_path, document.project_dir,
                                            cancel_callback=self._check_cancelled)
                        self._emit_workflow(
                            'publish',
                            document_index=document.index,
                            document_name=document.source_path.name,
                            state='done',
                        )
                        self.log.emit(f"[{kind}] {document.source_path.name}: 已生成 {len(document.pages)} 页译文 {kind}")
                    except TaskCancelledError:
                        break
                    except Exception as exc:
                        self._emit_workflow(
                            'publish',
                            document_index=document.index,
                            document_name=document.source_path.name,
                            output_format=kind,
                            state='failed',
                        )
                        self._set_document_error(document, exc)

                completed += 1
                if document.error:
                    failed_count += 1
                    self.image_failed.emit(document.source_path.name, document.error)
                    self.log.emit(f"[失败] {document.source_path.name}: {document.error}")
                    if document.error_stack:
                        self.log.emit(f"[失败堆栈]\n{document.error_stack}")
                    self.progress.emit(completed, total, tr('{_0}: 失败', _0=document.source_path.name))
                else:
                    success_count += 1
                    self.image_done.emit(str(document.source_path), str(document.output_path))
                    self.progress.emit(completed, total, tr('{_0}: 完成', _0=document.source_path.name))
        except Exception as exc:
            failed_count = max(failed_count, total - success_count)
            stack = traceback.format_exc().strip()
            self.log.emit(f"[严重错误] {exc}\n{stack}")

        finally:
            self._preparation_pipeline = None
            self._close_project_reader()
            if self._files:
                pages = locals().get('page_jobs', [])
                self.usage_report = dict(
                    trial=bool(self._trial_limit), model=self._config.get('translation_model', ''),
                    total_pages=getattr(self, '_total_pages', len(pages)), planned_pages=len(pages),
                    total_pages_known=getattr(self, '_total_pages_known', False),
                    completed_pages=sum(page.completed or page.resumed for page in pages),
                    elapsed_seconds=perf_counter() - task_started,
                    processing_seconds=perf_counter() - locals().get('processing_started', task_started),
                    cancelled=self._stop, failed=failed_count or bool(self._fatal_error),
                    usage=self._usage_meter.snapshot(),
                    outputs=[str(doc.output_path) for doc in locals().get('documents', [])
                             if not doc.error and doc.pages and all(page.completed or page.resumed for page in doc.pages)])

        self.finished.emit(success_count, failed_count)
