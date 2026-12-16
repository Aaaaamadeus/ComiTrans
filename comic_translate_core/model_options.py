"""Shared model temperature and thinking level normalization and request planning."""
from __future__ import annotations

import math
from urllib.parse import urlparse

TEMPERATURE_MIN = 0.0
TEMPERATURE_MAX = 2.0
TEMPERATURE_DEFAULT_CUSTOM = 0.3

THINKING_LEVELS = (
    ('off', '关闭（省 token，默认）'),
    ('default', '模型默认（不传参数）'),
    ('low', '低（轻量思考）'),
    ('medium', '中（均衡思考）'),
    ('high', '高（深度思考）'),
)
THINKING_LEVEL_VALUES = tuple(code for code, _ in THINKING_LEVELS)

THINKING_DISABLED = {'thinking': {'type': 'disabled'}}
THINKING_ENABLED = {'thinking': {'type': 'enabled'}}

_REASONING_EFFORT_HOSTS = (
    'api.openai.com',
    'generativelanguage.googleapis.com',
    'openrouter.ai',
)

_TEMPERATURE_EMPTY = frozenset({'', 'none', 'null', 'auto', 'default'})

_THINKING_ALIASES = {
    'off': 'off',
    'none': 'off',
    'disabled': 'off',
    'disable': 'off',
    'false': 'off',
    '0': 'off',
    'default': 'default',
    'auto': 'default',
    'low': 'low',
    'minimal': 'low',
    'medium': 'medium',
    'mid': 'medium',
    'high': 'high',
    'xhigh': 'high',
    'max': 'high',
}


def normalize_temperature(value) -> float | None:
    """Normalize optional sampling temperature to [0.0, 2.0] with 2 decimals, or None."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, str):
        text = value.strip().lower()
        if text in _TEMPERATURE_EMPTY:
            return None
        try:
            number = float(text)
        except ValueError:
            return None
    elif isinstance(value, (int, float)):
        number = float(value)
    else:
        return None
    if not math.isfinite(number):
        return None
    clamped = max(TEMPERATURE_MIN, min(TEMPERATURE_MAX, number))
    rounded = round(clamped, 2)
    return 0.0 if rounded == 0.0 else rounded


def normalize_thinking_level(value, *, disable_thinking=None) -> str:
    """Normalize thinking level string/bool with legacy disable_thinking fallback."""
    if isinstance(value, bool):
        return 'off' if not value else 'default'
    if value is not None:
        text = str(value).strip().lower()
        if text in _THINKING_ALIASES:
            return _THINKING_ALIASES[text]
    if disable_thinking is None:
        return 'off'
    return 'off' if bool(disable_thinking) else 'default'


def _is_reasoning_effort_host(api_base_url: str = '') -> bool:
    host = (urlparse(api_base_url or '').hostname or '').lower()
    if not host:
        return False
    return any(host == target or host.endswith(f'.{target}') for target in _REASONING_EFFORT_HOSTS)


def thinking_request_plan(thinking_level: str, api_base_url: str = '') -> tuple[tuple[str, object], ...]:
    """Return ordered OpenAI SDK parameter fallbacks for the requested thinking level."""
    level = normalize_thinking_level(thinking_level)
    if level == 'default':
        return ()
    reasoning_first = _is_reasoning_effort_host(api_base_url)
    if level == 'off':
        if reasoning_first:
            return (('reasoning_effort', 'none'),)
        return (
            ('extra_body', dict(THINKING_DISABLED)),
            ('reasoning_effort', 'none'),
        )
    if reasoning_first:
        return (('reasoning_effort', level),)
    return (
        ('reasoning_effort', level),
        ('extra_body', dict(THINKING_ENABLED)),
    )
