from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

import yaml
from comic_translate_core.detector_paths import LEGACY_PATH, SPLIT_PATH, REGION_FILE, LINE_FILE
from comic_translate_core.chinese import normalize_target_language
from comic_translate_core.layout_options import normalize_text_color, normalize_vertical_alignment
from comic_translate_core.windows_install import data_directory
from comic_translate_core.model_options import normalize_temperature, normalize_thinking_level
from .i18n import normalize_ui_language
from comic_translate_core.languages import (
    OCR_DEFAULTS, OCR_CONFIG_KEYS, effective_ocr_backend, source_language, validate_ocr_config,
)


if getattr(sys, "frozen", False):
    INSTALL_ROOT = Path(sys.executable).resolve().parent
    PROJECT_ROOT = data_directory(INSTALL_ROOT)
    AI_ROOT = Path(getattr(sys, "_MEIPASS", INSTALL_ROOT)) / "comic-translate-ai"
else:
    PROJECT_ROOT = Path(__file__).resolve().parents[1]
    AI_ROOT = PROJECT_ROOT / "comic-translate-ai"
MAIN_DIR = AI_ROOT / "main"
MODELS_ROOT = PROJECT_ROOT / "comic-translate-ai" / "models"
BUNDLED_MODELS_ROOT = AI_ROOT / "models" if getattr(sys, "frozen", False) else None
PAGE_BASE = PROJECT_ROOT if getattr(sys, "frozen", False) else AI_ROOT
ICON_PATH = Path(getattr(sys, "_MEIPASS", PROJECT_ROOT)) / "assets" / "ComiTrans.ico"
if getattr(sys, "frozen", False):
    CONFIG_PATH = PROJECT_ROOT / "config.yaml"
    DEFAULT_OUTPUT_DIR = PROJECT_ROOT / "page" / "output_page_output"
else:
    CONFIG_PATH = MAIN_DIR / "config.yaml"
    DEFAULT_OUTPUT_DIR = AI_ROOT / "page" / "output_page_output"

FONT_KEYS = {
    "dialogue": "font_dialogue",
    "bold_dialogue": "font_bold_dialogue",
    "radiating": "font_radiating",
    "handwriting": "font_handwriting",
    "seto": "font_seto",
    "tegaki_851": "font_tegaki_851",
    "thought": "font_thought",
    "whisper": "font_whisper",
    "serious": "font_serious",
    "narration": "font_narration",
    "sfx": "font_sfx",
    "lxgw_marker": "font_lxgw_marker",
    "cute": "font_cute",
    "next_preview": "font_next_preview",
    "title": "font_title",
}
FONT_DEFAULTS = {
    "dialogue": "font_file/CN/special/LXGWWenKai-Regular.ttf",
    "bold_dialogue": "font_file/CN/SourceHanSansSC-Heavy-2.otf",
    "radiating": "font_file/CN/special/SmileySans-Oblique.ttf",
    "handwriting": "font_file/CN/setofont.ttf",
    "seto": "font_file/CN/setofont.ttf",
    "tegaki_851": "font_file/CN/special/851tegaki_zatsu_normal_0883.ttf",
    "thought": "font_file/CN/SourceHanSerifCN-Regular-1.otf",
    "whisper": "font_file/CN/special/KleeOne-Regular.ttf",
    "serious": "font_file/CN/SourceHanSerifCN-Regular-1.otf",
    "narration": "font_file/CN/special/LXGWWenKai-Regular.ttf",
    "sfx": "font_file/CN/special/SmileySans-Oblique.ttf",
    "lxgw_marker": "font_file/CN/special/LXGWMarkerGothic-Regular.ttf",
    "cute": "font_file/CN/special/KleeOne-Regular.ttf",
    "next_preview": "font_file/CN/special/KleeOne-Regular.ttf",
    "title": "font_file/CN/SourceHanSansSC-Heavy-2.otf",
}

# Relative defaults for the model files exposed by the detailed settings page.
# `detector_model` keeps its own legacy-aware resolution in `_detector_path`.
MODEL_DEFAULTS = {
    "lama_model": "manga-lama/lama-manga-dynamic.onnx",
    "charspot_ocr_model": "charspot-small",
    "ocr_model": "manga-ocr-onnx",
    "baberu_ocr_model": "baberu-ocr",
}

# Bounds for the tuning knobs on the detailed settings page. Values written by
# hand in config.yaml are clamped here so the worker never receives unsafe input.
ADVANCED_LIMITS = {
    "font_size": (8, 96, 16),
    "font_probe_samples": (1, 5, 3),
    "max_workers": (1, 16, 4),
    "pdf_dpi": (96, 400, 200),
}
SEASONAL_SKIN_MODES = ("auto", "on", "off")
_NULLABLE_CONFIG_KEYS = frozenset({"ui_skin_dismissed_season", "ui_skin_notice_season"})


def normalize_seasonal_skin(value: Any) -> str:
    """Normalize seasonal skin preference to 'auto' | 'on' | 'off'."""
    if isinstance(value, bool):
        return "on" if value else "off"
    text = str(value or "").strip().lower()
    return text if text in SEASONAL_SKIN_MODES else "auto"


def normalize_season_year(value: Any) -> int | None:
    """Normalize a stored seasonal year marker to an int year or None."""
    if value in (None, "", "none", "None") or isinstance(value, bool):
        return None
    try:
        year = int(value)
    except (TypeError, ValueError):
        return None
    return year if 1970 <= year <= 9999 else None


def load_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            return yaml.safe_load(f) or {}
    except Exception:
        return {}


def _clean_text(value: Any) -> str:
    if value in (None, "", "none", "None"):
        return ""
    return str(value).strip()


def _clamped_int(value: Any, key: str) -> int:
    """Read an integer tuning knob and keep it inside its documented range."""
    low, high, default = ADVANCED_LIMITS[key]
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, number))


def _resolve_path(value: Any, default: str | Path, base: Path | None = None) -> Path:
    base = base or AI_ROOT
    raw = str(value).strip() if value else ""
    if not raw or raw in ("none", "None"):
        return base / default
    path = Path(raw).expanduser()
    if not path.is_absolute():
        if base.name == "models" and path.parts and path.parts[0] == "models":
            path = Path(*path.parts[1:])
        path = base / path
    return path


def _resolve_model_path(value: Any, default: str | Path) -> Path:
    """Resolve bundled models after an install moves, preserving custom paths."""
    path = _resolve_path(value, default, base=MODELS_ROOT)
    if BUNDLED_MODELS_ROOT is None:
        return path
    setting = Path(_clean_text(value))
    if not setting.is_absolute() and (setting.parts[:1] == ('models',) or setting == LEGACY_PATH):
        relative = setting if setting == LEGACY_PATH else Path(*setting.parts[1:])
        if relative != Path('.') and '..' not in relative.parts:
            bundled = BUNDLED_MODELS_ROOT / relative
            if bundled.exists():
                return bundled
    if path.is_relative_to(MODELS_ROOT):
        relative = path.relative_to(MODELS_ROOT)
    else:
        # Settings pages used to save absolute paths inside the old PyInstaller
        # bundle. Recognize that layout without redirecting unrelated custom models.
        parts = path.parts
        marker = ('_internal', 'comic-translate-ai', 'models')
        for index in range(len(parts) - 2):
            if tuple(part.casefold() for part in parts[index:index + 3]) == marker:
                relative = Path(*parts[index + 3:])
                break
        else:
            return path
    if relative == Path('.') or '..' in relative.parts:
        return path
    bundled = BUNDLED_MODELS_ROOT / relative
    try:
        if (not _clean_text(value) or not path.exists()) and bundled.exists():
            return bundled
    except OSError:
        pass
    return path


def _model_path_setting(value: Any, default: str | Path) -> Any:
    """Persist installed resources relative to the current application's AI root."""
    text = _clean_text(value)
    if not text or text.casefold() == 'auto':
        return value
    path = Path(text).expanduser()
    if not path.is_absolute():
        return path.as_posix()

    def reference(relative):
        # The historical "models/<legacy>" spelling means automatic selection.
        # Keep an explicit legacy detector selection explicit after serialization.
        if Path(default) == SPLIT_PATH and relative == LEGACY_PATH:
            return relative.as_posix()
        return (Path('models') / relative).as_posix()

    for root in (BUNDLED_MODELS_ROOT, AI_ROOT / 'models'):
        if root is not None and path.is_relative_to(root):
            relative = path.relative_to(root)
            if relative != Path('.') and '..' not in relative.parts:
                return reference(relative)
    resolved = _resolve_model_path(value, default)
    if BUNDLED_MODELS_ROOT is not None and resolved.is_relative_to(BUNDLED_MODELS_ROOT):
        relative = resolved.relative_to(BUNDLED_MODELS_ROOT)
        if relative != Path('.') and '..' not in relative.parts:
            return reference(relative)
    # Missing legacy defaults in the writable profile are still relative settings;
    # user-selected external models keep their own paths.
    if path == MODELS_ROOT / default and not path.exists():
        return (Path('models') / default).as_posix()
    return value


def load_ai_config() -> dict[str, Any]:
    raw = load_yaml(CONFIG_PATH)
    font_map = {}
    for style, key in FONT_KEYS.items():
        font_map[style] = str(_resolve_path(raw.get(key), FONT_DEFAULTS[style]))
    style_font_map = dict(font_map)
    font_fallbacks = list(dict.fromkeys([
        *style_font_map.values(),
        *(str(AI_ROOT / path) for path in FONT_DEFAULTS.values()),
    ]))
    translation_font = ''
    translation_font_active = False
    if _clean_text(raw.get('translation_font')):
        from .font_library import inspect_font, resolve_font_reference
        translation_font = str(resolve_font_reference(_clean_text(raw['translation_font'])))
        try:
            inspect_font(translation_font)
            translation_font_active = True
            font_map = {style: translation_font for style in FONT_KEYS}
        except Exception:
            pass  # Keep usable built-in fonts when an imported file is missing/corrupt.
    ocr_backend = str(raw.get("ocr_backend") or "auto").strip().lower()
    ui_theme = str(raw.get("ui_theme") or "auto").strip().lower()
    if ui_theme not in ("auto", "light", "dark"):
        ui_theme = "auto"
    ocr_config = {key: raw.get(key, default) for key, default in OCR_DEFAULTS.items()}
    ocr_config["source_language"] = str(raw.get("source_language") or "ja").strip().lower()
    use_gpu = bool(raw.get("use_gpu", True))
    thinking_level = normalize_thinking_level(
        raw.get("thinking_level"),
        disable_thinking=raw.get("disable_thinking", True),
    )
    temperature = normalize_temperature(raw.get("temperature"))
    detector_setting = detector_model_setting(raw.get("detector_model"))
    detector_path = _detector_path(detector_setting)
    legacy = _resolve_model_path(None, LEGACY_PATH)
    cuda_detector = (legacy if use_gpu and detector_setting == "auto"
                     and detector_path != legacy and _model_file_exists(legacy) else None)

    return {
        **ocr_config,
        "ui_language": normalize_ui_language(raw.get("ui_language")),
        "ui_language_selected": bool(raw.get("ui_language_selected", False)),
        "ui_theme": ui_theme,
        "ui_reduced_motion": bool(raw.get("ui_reduced_motion", False)),
        "ui_seasonal_skin": normalize_seasonal_skin(raw.get("ui_seasonal_skin", "auto")),
        "ui_snowfall": bool(raw.get("ui_snowfall", True)),
        "ui_skin_dismissed_season": normalize_season_year(raw.get("ui_skin_dismissed_season")),
        "ui_skin_notice_season": normalize_season_year(raw.get("ui_skin_notice_season")),
        "api_key": _clean_text(raw.get("api_key")),
        "api_base_url": _clean_text(raw.get("api_base_url")),
        "translation_model": _clean_text(raw.get("translation_model")) or "gemini-2.5-flash",
        "target_language": normalize_target_language(raw.get("target_language")),
        "vertical_alignment": normalize_vertical_alignment(raw.get("vertical_alignment")),
        "text_color": normalize_text_color(raw.get("text_color")),
        "translation_prompt": str(raw.get("translation_prompt") or ""),
        "chinese_names": str(raw.get("chinese_names") or ""),
        "terminology_project": str(raw.get("terminology_project") or ""),
        "terminology_projects": raw.get("terminology_projects") if isinstance(raw.get("terminology_projects"), dict) else {},
        "usage_pricing": raw.get("usage_pricing") if isinstance(raw.get("usage_pricing"), dict) else {},
        "font_size": _clamped_int(raw.get("font_size"), "font_size"),
        "multimodal": bool(raw.get("multimodal", False)),
        # 实验开关：多模态下是否让 AI 参与字体族判别（默认关闭，见 docs/FONT_STYLE_STRATEGY.md §4.14）
        "multimodal_font_probe": bool(raw.get("multimodal_font_probe", False)),
        # 关闭思考模式可显著省 token（翻译 completion 214→51，见 §4.15），默认开启
        "disable_thinking": thinking_level == "off",
        "thinking_level": thinking_level,
        "temperature": temperature,
        "font_probe_samples": _clamped_int(raw.get("font_probe_samples"), "font_probe_samples"),
        "watermark_enabled": bool(raw.get("watermark_enabled", True)),
        "signature_enabled": bool(raw.get("signature_enabled", False)),
        "signature_translator": _clean_text(raw.get("signature_translator")),
        "signature_typesetter": _clean_text(raw.get("signature_typesetter")),
        "signature_proofreader": _clean_text(raw.get("signature_proofreader")),
        "max_workers": _clamped_int(raw.get("max_workers"), "max_workers"),
        "pdf_dpi": _clamped_int(raw.get("pdf_dpi"), "pdf_dpi"),
        "resume_enabled": bool(raw.get("resume_enabled", True)),
        "retain_translation_context": bool(raw.get("retain_translation_context", False)),
        "issue_url": str(raw.get("issue_url") or ""),
        "use_gpu": use_gpu,
        "font_map": font_map,
        "style_font_map": style_font_map,
        "font_fallbacks": font_fallbacks,
        "translation_font": translation_font,
        "translation_font_active": translation_font_active,
        "detector_model": str(detector_path),
        "detector_model_setting": detector_setting,
        "cuda_detector_model": str(cuda_detector) if cuda_detector else None,
        "lama_model": str(_resolve_model_path(raw.get("lama_model"), MODEL_DEFAULTS["lama_model"])),
        "ocr_backend": ocr_backend,
        "charspot_ocr_model": str(_resolve_model_path(raw.get("charspot_ocr_model"), MODEL_DEFAULTS["charspot_ocr_model"])),
        "ocr_model": str(_resolve_model_path(raw.get("ocr_model"), MODEL_DEFAULTS["ocr_model"])),
        "baberu_ocr_model": str(_resolve_model_path(raw.get("baberu_ocr_model"), MODEL_DEFAULTS["baberu_ocr_model"])),
        "korean_ocr_model": str(_resolve_model_path(raw.get("korean_ocr_model"), "ppocr/korean_PP-OCRv5_rec_mobile.onnx")),
        "english_ocr_model": str(_resolve_model_path(raw.get("english_ocr_model"), "ppocr/en_PP-OCRv5_rec_mobile.onnx")),
        "page_input_dir": str(_resolve_path(raw.get("page_input_dir"), "page/test", base=PAGE_BASE)),
        "page_output_dir": str(_resolve_path(raw.get("page_output_dir"), "page/output_page_output", base=PAGE_BASE)),
        "page_test_output_dir": str(_resolve_path(raw.get("page_test_output_dir"), "page/test_output", base=PAGE_BASE)),
        "raw": raw,
    }


def save_ai_config(updates: dict[str, Any]) -> dict[str, Any]:
    raw = load_yaml(CONFIG_PATH)
    for key, value in updates.items():
        if key in ("temperature", "thinking_level", "disable_thinking"):
            continue
        if key == "ui_seasonal_skin" and value is not None:
            raw[key] = normalize_seasonal_skin(value)
        elif key in _NULLABLE_CONFIG_KEYS:
            raw[key] = normalize_season_year(value)
        elif value is not None:
            raw[key] = value
    defaults = {'detector_model': SPLIT_PATH, **MODEL_DEFAULTS,
                'korean_ocr_model': 'ppocr/korean_PP-OCRv5_rec_mobile.onnx',
                'english_ocr_model': 'ppocr/en_PP-OCRv5_rec_mobile.onnx'}
    for key, default in defaults.items():
        if key in raw:
            raw[key] = _model_path_setting(raw[key], default)
    if "temperature" in updates:
        temperature = normalize_temperature(updates["temperature"])
        if temperature is None:
            raw.pop("temperature", None)
        else:
            raw["temperature"] = temperature
    if updates.get("thinking_level") is not None:
        level = normalize_thinking_level(
            updates["thinking_level"],
            disable_thinking=updates.get("disable_thinking"),
        )
        raw["thinking_level"] = level
        if "disable_thinking" in updates and updates["disable_thinking"] is not None:
            raw["disable_thinking"] = bool(updates["disable_thinking"])
        else:
            raw["disable_thinking"] = (level == "off")
    elif "disable_thinking" in updates and updates["disable_thinking"] is not None:
        disabled = bool(updates["disable_thinking"])
        raw["disable_thinking"] = disabled
        raw["thinking_level"] = "off" if disabled else "default"
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        yaml.safe_dump(raw, f, allow_unicode=True, sort_keys=False, default_flow_style=False)
    return load_ai_config()


def mask_api_key(api_key: str) -> str:
    if not api_key:
        return ""
    if len(api_key) <= 8:
        return "***"
    return f"{api_key[:4]}{'*' * (len(api_key) - 8)}{api_key[-4:]}"


def config_fingerprint(config: dict[str, Any]) -> tuple:
    return (
        config["use_gpu"],
        config["detector_model"],
        config.get("cuda_detector_model"),
        config["lama_model"],
        config["ocr_backend"],
        config["ocr_model"],
        config["baberu_ocr_model"],
        config.get("charspot_ocr_model"),
        tuple(config.get(key, OCR_DEFAULTS.get(key, "")) for key in OCR_CONFIG_KEYS),
    )


def _manga_ocr_complete(path: Path) -> bool:
    return path.is_dir() and all(
        (path / name).exists()
        for name in ("encoder_model.onnx", "decoder_model.onnx", "tokenizer.json")
    )


def _baberu_ocr_complete(path: Path) -> bool:
    onnx_dir = path / "onnx"
    return path.is_dir() and (
        (onnx_dir / "vision_fp16.onnx").exists()
        or (onnx_dir / "vision_int4.onnx").exists()
    ) and all(
        (path / name).exists()
        for name in (
            "onnx/decoder_prefill_int8.onnx",
            "onnx/decoder_step_int8.onnx",
            "tokenizer/vocab.json",
        )
    )


def detector_model_setting(value):
    # Older installations saved this relative default even without a user choice.
    # Absolute paths and other custom paths stay explicit.
    setting = _clean_text(value)
    if (not setting or setting.lower() in ("auto", "none")
            or Path(setting) == Path("models") / LEGACY_PATH):
        return "auto"
    return setting


def _model_file_exists(path):
    try:
        return path.is_file()
    except OSError:
        # Leave diagnostics to missing_models; an unavailable candidate must
        # not prevent the workbench from starting or using another detector.
        return False


def _detector_path(value):
    setting = detector_model_setting(value)
    if setting != "auto":
        return _resolve_model_path(setting, SPLIT_PATH)
    for root in (BUNDLED_MODELS_ROOT, MODELS_ROOT):
        if root is not None:
            new = root / SPLIT_PATH
            if _model_file_exists(new) and _model_file_exists(new.with_name(LINE_FILE)):
                return new
    old = _resolve_model_path(None, LEGACY_PATH)
    return old if _model_file_exists(old) else _resolve_model_path(None, SPLIT_PATH)


def model_defaults() -> dict[str, str]:
    """Absolute built-in model locations, used for path reset and comparisons."""
    return {
        "detector_model": str(_detector_path(None)),
        **{key: str(_resolve_model_path(None, path))
           for key, path in MODEL_DEFAULTS.items()},
    }


def missing_models(config: dict[str, Any]) -> list[str]:
    missing = validate_ocr_config(config)
    try:
        return _check_model_paths(config, missing)
    except PermissionError as exc:
        missing.append(f"模型读取权限不足：{exc.filename or exc}")
        return missing


def _check_model_paths(config: dict[str, Any], missing: list[str]) -> list[str]:
    for key in ("detector_model", "lama_model"):
        path = Path(config[key])
        if not path.exists():
            missing.append(f"{key}: {path}")
    detector = Path(config["detector_model"])
    if detector.name == REGION_FILE and not detector.with_name(LINE_FILE).is_file():
        missing.append(f"detector_model: {detector.with_name(LINE_FILE)}")
    backend = effective_ocr_backend(config)
    if backend == "custom":
        return missing
    if backend == "ppocr":
        key = "korean_ocr_model" if source_language(config) == "ko" else "english_ocr_model"
        if not Path(config.get(key) or "").is_file():
            missing.append(f"{key}: {config.get(key, '')}（请运行 scripts/download_ocr_models.py）")
        return missing
    charspot_path = Path(config.get("charspot_ocr_model") or _resolve_model_path(None, "charspot-small"))
    charspot_ok = all((charspot_path / name).is_file() for name in ("model.onnx", "config.json", "vocab.json"))
    if backend == "charspot":
        if not charspot_ok:
            missing.append(f"CharSpot Small: {charspot_path}（请安装本版模型包）")
        return missing
    if backend == "auto" and charspot_ok:
        return missing
    manga_path = Path(config["ocr_model"])
    baberu_path = Path(config["baberu_ocr_model"])
    manga_ok = _manga_ocr_complete(manga_path)
    baberu_ok = _baberu_ocr_complete(baberu_path)
    if backend == "baberu" and not baberu_ok:
        missing.append(f"baberu_ocr_model: {baberu_path} (模型文件不完整)")
    elif backend in ("manga", "manga-ocr") and not manga_ok:
        missing.append(f"ocr_model: {manga_path} (manga-ocr 模型文件不完整)")
    elif backend == "auto" and not (baberu_ok or manga_ok):
        missing.append(
            f"OCR: 请安装 CharSpot Small ({charspot_path})，或提供完整的旧日语模型。"
        )
    return missing
