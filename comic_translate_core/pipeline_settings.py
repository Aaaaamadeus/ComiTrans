"""Runtime options that do not require rebuilding inference models."""
from dataclasses import dataclass, fields

from .chinese import normalize_target_language
from .layout_options import normalize_text_color, normalize_vertical_alignment
from .model_options import normalize_temperature, normalize_thinking_level


@dataclass(frozen=True)
class TranslationSettings:
    api_key: str = ''
    api_base_url: str = ''
    translation_model: str = ''
    translation_prompt: str = ''
    chinese_names: str = ''
    source_language_name: str = '日语'
    target_language: str = 'zh-Hans'
    multimodal: bool = False
    disable_thinking: bool = True
    thinking_level: str = 'off'
    temperature: float | None = None

    @classmethod
    def from_pipeline(cls, pipeline):
        raw_level = getattr(pipeline, 'thinking_level', None)
        raw_disable = getattr(pipeline, 'disable_thinking', None)
        if raw_level is not None and str(raw_level).strip() != '':
            level = normalize_thinking_level(raw_level)
        else:
            level = normalize_thinking_level(
                None,
                disable_thinking=True if raw_disable is None else bool(raw_disable),
            )
        temp = normalize_temperature(getattr(pipeline, 'temperature', None))
        values = {
            field.name: getattr(pipeline, field.name, field.default)
            for field in fields(cls)
            if field.name not in ('thinking_level', 'disable_thinking', 'temperature')
        }
        values['thinking_level'] = level
        values['disable_thinking'] = (level == 'off')
        values['temperature'] = temp
        return cls(**values)


def apply_runtime_settings(pipeline, config):
    for field in fields(TranslationSettings):
        if field.name not in ('source_language_name', 'thinking_level', 'disable_thinking', 'temperature'):
            setattr(pipeline, field.name, config.get(field.name, field.default))
    level = normalize_thinking_level(
        config.get('thinking_level'),
        disable_thinking=config.get('disable_thinking', True),
    )
    pipeline.thinking_level = level
    pipeline.disable_thinking = (level == 'off')
    pipeline.temperature = normalize_temperature(config.get('temperature'))
    pipeline.target_language = normalize_target_language(config.get('target_language'))
    pipeline.text_color = normalize_text_color(config.get('text_color'))
    pipeline.vertical_alignment = normalize_vertical_alignment(config.get('vertical_alignment'))
    pipeline.multimodal_font_probe = bool(config.get('multimodal_font_probe', False)
                                          and not config.get('translation_font_active', False))
    pipeline.font_probe_samples = int(config.get('font_probe_samples') or 3)
    pipeline.watermark_enabled = bool(config.get('watermark_enabled', True))
    pipeline.signature_enabled = bool(config.get('signature_enabled', False))
    pipeline.signature_translator = str(config.get('signature_translator') or '').strip()
    pipeline.signature_typesetter = str(config.get('signature_typesetter') or '').strip()
    pipeline.signature_proofreader = str(config.get('signature_proofreader') or '').strip()
