"""Build and position the optional three-line credit signature beside the watermark."""
from __future__ import annotations

import math
import re

from .watermark import watermark_overlay


_COMITRANS_PREFIX_RE = re.compile(r"^\s*comitrans\s*\+\s*", re.IGNORECASE)


def _clean_signature_value(value) -> str:
    if value in (None, "", "none", "None"):
        return ""
    return str(value).strip()


def normalize_typesetter_suffix(value) -> str:
    """Strip whitespace and any redundant leading 'ComiTrans+' prefix."""
    cleaned = _clean_signature_value(value)
    if not cleaned:
        return ""
    stripped = _COMITRANS_PREFIX_RE.sub("", cleaned).strip()
    if stripped.lower() == "comitrans":
        return ""
    return stripped


def format_signature_text(config: dict, *, translation_model: str = "") -> str:
    """Format the 3-line horizontal signature block for translation, typesetting, and proofreading."""
    translator = (
        _clean_signature_value(config.get("signature_translator"))
        or _clean_signature_value(translation_model)
        or _clean_signature_value(config.get("translation_model"))
        or "AI"
    )
    typesetter_suffix = normalize_typesetter_suffix(config.get("signature_typesetter"))
    typesetter = f"ComiTrans+{typesetter_suffix}" if typesetter_suffix else "ComiTrans"
    proofreader = _clean_signature_value(config.get("signature_proofreader")) or typesetter_suffix
    return f"翻译：{translator}\n嵌字：{typesetter}\n校对：{proofreader}"


def _estimate_line_width(line: str, font_size: int) -> float:
    return sum(font_size * (0.62 if ord(ch) < 128 else 1.05) for ch in line)


def build_signature_item(
    page_size: tuple[int, int],
    text: str,
    *,
    index: int = 0,
    typesetter=None,
    style: str = "dialogue",
    text_color: str | None = None,
    has_watermark: bool = True,
) -> dict:
    """Create a single left-aligned horizontal layout item sitting to the left of the watermark."""
    page_width, page_height = page_size
    short_edge = min(page_size)
    font_size = max(10, min(26, round(short_edge * 0.013)))
    lines = text.splitlines() or [text]

    max_line_w = 0.0
    if typesetter is not None:
        try:
            font = typesetter._get_font_object(style, font_size)
            max_line_w = max(typesetter._font_advance(font, line) for line in lines)
        except Exception:
            max_line_w = 0.0
    if max_line_w <= 0:
        max_line_w = max(_estimate_line_width(line, font_size) for line in lines)

    right_margin = max(1, round(short_edge * 0.020))
    bottom_margin = max(1, round(short_edge * 0.016))
    gap = max(6, round(short_edge * 0.010))

    if min(page_size) >= 8:
        wm_layer, wm_x, wm_y = watermark_overlay(page_size)
        wm_width, wm_height = wm_layer.width, wm_layer.height
    else:
        wm_x = page_width - right_margin
        wm_width = max(1, round(page_width * 0.14))
        wm_height = max(1, round(page_height * 0.04))
        wm_y = page_height - bottom_margin - wm_height

    line_spacing = max(1, int(font_size * 0.1))
    total_h = len(lines) * font_size + max(0, len(lines) - 1) * line_spacing
    box_h = min(max(16, page_height - bottom_margin * 2), total_h)

    desired_w = max(wm_width, math.ceil(max_line_w) + max(8, font_size))
    if has_watermark and min(page_size) >= 8:
        x2 = max(16, wm_x - gap)
        max_box_w = max(16, x2 - right_margin)
        box_w = min(max_box_w, desired_w)
        x1 = max(4, x2 - box_w)
        y2 = max(box_h + 4, min(page_height - 2, wm_y + wm_height + max(1, round(font_size * 0.1))))
    else:
        x2 = max(16, page_width - right_margin)
        box_w = min(max(16, page_width - right_margin * 2), desired_w)
        x1 = max(4, x2 - box_w)
        y2 = max(box_h + 4, page_height - bottom_margin)
    y1 = max(4, y2 - box_h)

    return {
        "index": index,
        "source_text": "署名",
        "original_region": None,
        "source_language": "zh",
        "ocr_backend": "",
        "ocr_confidence": None,
        "box": [x1, y1, x2, y2],
        "mask_box": [x1, y1, x2, y2],
        "text": text,
        "style": style,
        "direction": 0,
        "horizontal_alignment": "left",
        "font_size": font_size,
        "rendered_font_size": None,
        "non_bubble": True,
        "emphasis": 0.0,
        "vertical_alignment": "center",
        "text_color": text_color,
        "text_effect": "outlined",
        "manual_layout": True,
        "offset_x": 0,
        "offset_y": 0,
        "mask_width": x2 - x1,
        "mask_height": y2 - y1,
        "is_signature": True,
    }
