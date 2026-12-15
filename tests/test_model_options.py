from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import QSettings
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel

from comic_translate_core.errors import TranslationError
from comic_translate_core.model_options import (
    TEMPERATURE_DEFAULT_CUSTOM,
    THINKING_DISABLED,
    THINKING_ENABLED,
    THINKING_LEVEL_VALUES,
    normalize_temperature,
    normalize_thinking_level,
    thinking_request_plan,
)
from comic_translate_core.pipeline_settings import TranslationSettings, apply_runtime_settings
from comic_translate_core.translation_format import ResponseFormatCapabilities
from comic_translate_desktop import config
from comic_translate_desktop.i18n import set_ui_language, tr
from comic_translate_desktop.ui.api_config_page import ApiConfigPage
from comic_translate_desktop.ui.main_window import MainWindow
from tests.qt_utils import destroy_widget
from tests.test_translation_errors import _pipeline as bare_pipeline, pipeline_module


def _response(content: str = '{"translations": ["你好"]}', reason: str = 'stop'):
    return SimpleNamespace(
        choices=[SimpleNamespace(finish_reason=reason, message=SimpleNamespace(content=content, refusal=None))]
    )


def _http_error(message: str, status_code: int = 400):
    exc = RuntimeError(message)
    exc.status_code = status_code
    return exc


class ModelOptionsNormalizationTests(unittest.TestCase):
    def test_normalize_temperature_edge_cases(self):
        for empty in (None, '', '   ', 'none', 'NULL', 'Auto', 'default', True, False, float('nan'), float('inf'), 'abc'):
            self.assertIsNone(normalize_temperature(empty), repr(empty))
        self.assertEqual(normalize_temperature(0), 0.0)
        self.assertEqual(normalize_temperature('-0.0'), 0.0)
        self.assertEqual(normalize_temperature(-0.5), 0.0)
        self.assertEqual(normalize_temperature(3.5), 2.0)
        self.assertEqual(normalize_temperature('0.345'), 0.34)
        self.assertEqual(normalize_temperature(0.756), 0.76)

    def test_normalize_thinking_level_aliases_and_legacy_fallback(self):
        self.assertEqual(normalize_thinking_level(None), 'off')
        self.assertEqual(normalize_thinking_level(None, disable_thinking=True), 'off')
        self.assertEqual(normalize_thinking_level(None, disable_thinking=False), 'default')
        self.assertEqual(normalize_thinking_level(False), 'off')
        self.assertEqual(normalize_thinking_level(True), 'default')
        for raw, expected in (
            ('off', 'off'),
            ('NONE', 'off'),
            ('disabled', 'off'),
            ('0', 'off'),
            ('default', 'default'),
            ('auto', 'default'),
            ('low', 'low'),
            ('minimal', 'low'),
            ('medium', 'medium'),
            ('mid', 'medium'),
            ('high', 'high'),
            ('xhigh', 'high'),
            ('max', 'high'),
        ):
            self.assertEqual(normalize_thinking_level(raw), expected, raw)
        self.assertEqual(normalize_thinking_level('unknown', disable_thinking=False), 'default')
        self.assertEqual(normalize_thinking_level('', disable_thinking=True), 'off')

    def test_thinking_request_plan_adapts_by_host_and_level(self):
        self.assertEqual(thinking_request_plan('default', 'https://api.openai.com/v1'), ())
        self.assertEqual(thinking_request_plan('default', 'https://relay.example/v1'), ())

        self.assertEqual(
            thinking_request_plan('off', 'https://api.openai.com/v1'),
            (('reasoning_effort', 'none'),),
        )
        self.assertEqual(
            thinking_request_plan('off', 'https://generativelanguage.googleapis.com/v1beta/openai'),
            (('reasoning_effort', 'none'),),
        )
        self.assertEqual(
            thinking_request_plan('off', 'https://openrouter.ai/api/v1'),
            (('reasoning_effort', 'none'),),
        )
        self.assertEqual(
            thinking_request_plan('off', 'https://ark.cn-beijing.volces.com/api/v3'),
            (('extra_body', THINKING_DISABLED), ('reasoning_effort', 'none')),
        )

        for level in ('low', 'medium', 'high'):
            self.assertEqual(
                thinking_request_plan(level, 'https://api.openai.com/v1'),
                (('reasoning_effort', level),),
            )
            self.assertEqual(
                thinking_request_plan(level, 'https://relay.example/v1'),
                (('reasoning_effort', level), ('extra_body', THINKING_ENABLED)),
            )


class ModelOptionsRequestTests(unittest.TestCase):
    def _make_pipeline(self, base_url: str = 'https://example.invalid/v1', model: str = 'demo-model'):
        pipeline = bare_pipeline('sk-test-key', base_url, model)
        pipeline._translation_capabilities = ResponseFormatCapabilities()
        return pipeline

    def test_temperature_none_omitted_and_zero_or_float_sent(self):
        pipeline = self._make_pipeline()
        client = Mock()
        client.chat.completions.create.return_value = _response()

        with patch.object(pipeline_module, 'OpenAI', return_value=client):
            pipeline.translate_page_batch(['こんにちは'], None)
        self.assertNotIn('temperature', client.chat.completions.create.call_args.kwargs)

        for temp in (0.0, 0.7):
            client.chat.completions.create.reset_mock()
            pipeline.temperature = temp
            with patch.object(pipeline_module, 'OpenAI', return_value=client):
                pipeline.translate_page_batch(['こんにちは'], None)
            sent = client.chat.completions.create.call_args.kwargs
            self.assertIn('temperature', sent)
            self.assertEqual(sent['temperature'], temp)

    def test_temperature_rejection_400_or_422_drops_and_caches_while_401_500_does_not(self):
        for status in (400, 422):
            pipeline = self._make_pipeline()
            pipeline.temperature = 0.3
            pipeline.thinking_level = 'default'
            client = Mock()
            client.chat.completions.create.side_effect = [
                _http_error('invalid parameter: temperature is not supported', status),
                _response(),
                _response(),
            ]
            with patch.object(pipeline_module, 'OpenAI', return_value=client):
                self.assertEqual(pipeline.translate_page_batch(['原文'], None), ['你好'])
                self.assertEqual(pipeline.translate_page_batch(['原文'], None), ['你好'])
            self.assertEqual(client.chat.completions.create.call_count, 3)
            calls = client.chat.completions.create.call_args_list
            self.assertEqual(calls[0].kwargs.get('temperature'), 0.3)
            self.assertNotIn('temperature', calls[1].kwargs)
            self.assertNotIn('temperature', calls[2].kwargs)

        for status in (401, 500):
            pipeline = self._make_pipeline()
            pipeline.temperature = 0.3
            pipeline.thinking_level = 'default'
            client = Mock()
            client.chat.completions.create.side_effect = _http_error('temperature invalid', status)
            with patch.object(pipeline_module, 'OpenAI', return_value=client):
                with self.assertRaises(TranslationError):
                    pipeline.translate_page_batch(['原文'], None)
            self.assertEqual(client.chat.completions.create.call_count, 1)
            self.assertFalse(
                pipeline._translation_capabilities.option_rejected(
                    pipeline.api_base_url, pipeline.translation_model, ('temperature', 'default', 0.3)
                )
            )

    def test_combined_temperature_and_high_thinking_drops_temperature_first(self):
        pipeline = self._make_pipeline('https://api.openai.com/v1', 'o4-mini')
        pipeline.temperature = 0.5
        pipeline.thinking_level = 'high'
        client = Mock()
        client.chat.completions.create.side_effect = [
            _http_error('temperature is not allowed when thinking is enabled', 400),
            _response(),
        ]
        with patch.object(pipeline_module, 'OpenAI', return_value=client):
            result = pipeline.translate_page_batch(['原文'], None)
        self.assertEqual(result, ['你好'])
        calls = client.chat.completions.create.call_args_list
        self.assertEqual(calls[0].kwargs.get('temperature'), 0.5)
        self.assertEqual(calls[0].kwargs.get('reasoning_effort'), 'high')
        self.assertNotIn('temperature', calls[1].kwargs)
        self.assertEqual(calls[1].kwargs.get('reasoning_effort'), 'high')

    def test_thinking_default_omits_all_thinking_params(self):
        pipeline = self._make_pipeline('https://relay.example/v1')
        pipeline.thinking_level = 'default'
        client = Mock()
        client.chat.completions.create.return_value = _response()
        with patch.object(pipeline_module, 'OpenAI', return_value=client):
            pipeline.translate_page_batch(['原文'], None)
        sent = client.chat.completions.create.call_args.kwargs
        self.assertNotIn('extra_body', sent)
        self.assertNotIn('reasoning_effort', sent)

    def test_thinking_off_generic_host_fallback_and_caching(self):
        pipeline = self._make_pipeline('https://relay.example/v1')
        pipeline.thinking_level = 'off'
        client = Mock()
        client.chat.completions.create.side_effect = [
            _http_error('unknown parameter thinking', 400),
            _http_error('unsupported parameter reasoning_effort', 400),
            _response(),
            _response(),
        ]
        with patch.object(pipeline_module, 'OpenAI', return_value=client):
            self.assertEqual(pipeline.translate_page_batch(['原文'], None), ['你好'])
            self.assertEqual(pipeline.translate_page_batch(['原文'], None), ['你好'])
        calls = client.chat.completions.create.call_args_list
        self.assertEqual(len(calls), 4)
        self.assertEqual(calls[0].kwargs.get('extra_body'), THINKING_DISABLED)
        self.assertNotIn('reasoning_effort', calls[0].kwargs)
        self.assertNotIn('extra_body', calls[1].kwargs)
        self.assertEqual(calls[1].kwargs.get('reasoning_effort'), 'none')
        self.assertNotIn('extra_body', calls[2].kwargs)
        self.assertNotIn('reasoning_effort', calls[2].kwargs)
        self.assertNotIn('extra_body', calls[3].kwargs)
        self.assertNotIn('reasoning_effort', calls[3].kwargs)

    def test_thinking_off_openai_and_gemini_sends_reasoning_effort_none_directly(self):
        for url in ('https://api.openai.com/v1', 'https://generativelanguage.googleapis.com/v1beta/openai'):
            pipeline = self._make_pipeline(url)
            pipeline.thinking_level = 'off'
            client = Mock()
            client.chat.completions.create.return_value = _response()
            with patch.object(pipeline_module, 'OpenAI', return_value=client):
                pipeline.translate_page_batch(['原文'], None)
            sent = client.chat.completions.create.call_args.kwargs
            self.assertEqual(sent.get('reasoning_effort'), 'none')
            self.assertNotIn('extra_body', sent)

    def test_thinking_levels_low_medium_high_fallback_and_isolated_cache(self):
        for level in ('low', 'medium', 'high'):
            pipeline = self._make_pipeline('https://relay.example/v1')
            pipeline.thinking_level = level
            client = Mock()
            client.chat.completions.create.side_effect = [
                _http_error('unsupported reasoning_effort', 400),
                _response(),
            ]
            with patch.object(pipeline_module, 'OpenAI', return_value=client):
                self.assertEqual(pipeline.translate_page_batch(['原文'], None), ['你好'])
            calls = client.chat.completions.create.call_args_list
            self.assertEqual(calls[0].kwargs.get('reasoning_effort'), level)
            self.assertEqual(calls[1].kwargs.get('extra_body'), THINKING_ENABLED)
            self.assertNotIn('reasoning_effort', calls[1].kwargs)

        # Rejection on 'low' must not suppress 'high' on the same endpoint/model.
        pipeline = self._make_pipeline('https://relay.example/v1')
        pipeline.thinking_level = 'low'
        client = Mock()
        client.chat.completions.create.side_effect = [
            _http_error('unsupported reasoning_effort', 400),
            _response(),
            _response(),
        ]
        with patch.object(pipeline_module, 'OpenAI', return_value=client):
            pipeline.translate_page_batch(['原文'], None)
            pipeline.thinking_level = 'high'
            pipeline.translate_page_batch(['原文'], None)
        self.assertEqual(client.chat.completions.create.call_args_list[2].kwargs.get('reasoning_effort'), 'high')

    def test_apply_runtime_settings_and_from_pipeline_sync(self):
        pipeline = self._make_pipeline()
        pipeline.disable_thinking = False
        snap = TranslationSettings.from_pipeline(pipeline)
        self.assertEqual(snap.thinking_level, 'default')
        self.assertFalse(snap.disable_thinking)
        self.assertIsNone(snap.temperature)

        apply_runtime_settings(
            pipeline,
            {'thinking_level': 'medium', 'disable_thinking': True, 'temperature': '1.25'},
        )
        self.assertEqual(pipeline.thinking_level, 'medium')
        self.assertFalse(pipeline.disable_thinking)
        self.assertEqual(pipeline.temperature, 1.25)

        apply_runtime_settings(pipeline, {'thinking_level': 'off', 'temperature': None})
        self.assertEqual(pipeline.thinking_level, 'off')
        self.assertTrue(pipeline.disable_thinking)
        self.assertIsNone(pipeline.temperature)


class ModelOptionsConfigAndUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.preferences = tempfile.TemporaryDirectory()
        QSettings.setDefaultFormat(QSettings.IniFormat)
        QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, cls.preferences.name)

    @classmethod
    def tearDownClass(cls):
        cls.preferences.cleanup()

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        for key, value in (('PROJECT_ROOT', self.root), ('CONFIG_PATH', self.root / 'config.yaml')):
            setting = patch.object(config, key, value)
            setting.start()
            self.addCleanup(setting.stop)
        self.addCleanup(set_ui_language, 'zh-CN')
        set_ui_language('zh-CN')

    def test_config_round_trips_clamps_and_clears_temperature_and_migrates_legacy(self):
        defaults = config.load_ai_config()
        self.assertIsNone(defaults['temperature'])
        self.assertEqual(defaults['thinking_level'], 'off')
        self.assertTrue(defaults['disable_thinking'])

        saved = config.save_ai_config({'temperature': 3.2, 'thinking_level': 'high'})
        self.assertEqual(saved['temperature'], 2.0)
        self.assertEqual(saved['thinking_level'], 'high')
        self.assertFalse(saved['disable_thinking'])

        cleared = config.save_ai_config({'temperature': None})
        self.assertIsNone(cleared['temperature'])
        self.assertNotIn('temperature', cleared['raw'])

        # Legacy config.yaml with only disable_thinking=False migrates to 'default'.
        (self.root / 'config.yaml').write_text('disable_thinking: false\n', encoding='utf-8')
        migrated = config.load_ai_config()
        self.assertEqual(migrated['thinking_level'], 'default')
        self.assertFalse(migrated['disable_thinking'])

    def test_api_config_page_defaults_toggles_unsaved_and_round_trip(self):
        page = ApiConfigPage(config.load_ai_config())
        self.addCleanup(destroy_widget, page)

        self.assertFalse(page._temperature_custom.isChecked())
        self.assertFalse(page._temperature_spin.isEnabled())
        self.assertAlmostEqual(page._temperature_spin.value(), TEMPERATURE_DEFAULT_CUSTOM, places=2)
        self.assertEqual(page._thinking_level.currentData(), 'off')
        self.assertEqual(
            [page._thinking_level.itemData(i) for i in range(page._thinking_level.count())],
            list(THINKING_LEVEL_VALUES),
        )
        self.assertEqual(page._save_status.text(), tr('修改后点击保存，下次任务生效'))

        # Enabling custom temperature activates spinbox and marks unsaved.
        page._temperature_custom.setChecked(True)
        self.assertTrue(page._temperature_spin.isEnabled())
        self.assertIn('未保存', page._save_status.text())

        # Editing temperature spinbox alone marks unsaved.
        page.mark_saved()
        page._temperature_spin.setValue(0.85)
        self.assertIn('未保存', page._save_status.text())

        # Changing thinking level marks unsaved.
        page.mark_saved()
        page._thinking_level.setCurrentIndex(page._thinking_level.findData('medium'))
        self.assertIn('未保存', page._save_status.text())

        # Save and reload round-trip.
        saved = config.save_ai_config(page.values())
        self.assertEqual(saved['temperature'], 0.85)
        self.assertEqual(saved['thinking_level'], 'medium')
        self.assertFalse(saved['disable_thinking'])
        page.load_config(saved)
        self.assertTrue(page._temperature_custom.isChecked())
        self.assertTrue(page._temperature_spin.isEnabled())
        self.assertAlmostEqual(page._temperature_spin.value(), 0.85, places=2)
        self.assertEqual(page._thinking_level.currentData(), 'medium')

        # Unchecking custom temperature clears persisted temperature on save.
        page._temperature_custom.setChecked(False)
        self.assertFalse(page._temperature_spin.isEnabled())
        cleared = config.save_ai_config(page.values())
        self.assertIsNone(cleared['temperature'])
        page.load_config(cleared)
        self.assertFalse(page._temperature_custom.isChecked())
        self.assertIsNone(page.values()['temperature'])

    def test_narrow_820_visibility_and_english_japanese_translations(self):
        with patch.object(MainWindow, '_start_warmup'):
            window = MainWindow()
        self.addCleanup(destroy_widget, window)
        window.editor_page._dirty = False
        window.resize(820, 480)
        window.show()
        window._show_api_config()
        QTest.qWait(80)
        page = window.api_config_page
        scroll = page._sections.currentWidget()
        for widget in (page._temperature_custom, page._temperature_spin, page._thinking_level):
            scroll.ensureWidgetVisible(widget, 0, 24)
            self.app.processEvents()
            self.assertTrue(widget.isVisible())
            for point in (widget.rect().topLeft(), widget.rect().bottomRight()):
                self.assertTrue(
                    scroll.viewport().rect().contains(widget.mapTo(scroll.viewport(), point)),
                    widget.text() if hasattr(widget, 'text') else widget.accessibleName(),
                )
                self.assertTrue(
                    window.rect().contains(widget.mapTo(window, point)),
                    widget.text() if hasattr(widget, 'text') else widget.accessibleName(),
                )

        expected = {
            'en': dict(temp_label='Temperature', custom_temp='Custom temperature',
                       thinking_label='Thinking level', off='Off (saves tokens, default)'),
            'ja': dict(temp_label='Temperature', custom_temp='Temperature を指定',
                       thinking_label='思考レベル', off='オフ（トークン節約・既定）'),
        }
        for code, spec in expected.items():
            with self.subTest(language=code):
                set_ui_language(code)
                localized = ApiConfigPage(config.load_ai_config())
                self.addCleanup(destroy_widget, localized)
                labels = [
                    label.text() for label in localized.findChildren(QLabel)
                    if label is not getattr(localized, '_signature_preview', None)
                ]
                self.assertIn(spec['temp_label'], labels)
                self.assertIn(spec['thinking_label'], labels)
                self.assertEqual(localized._temperature_custom.text(), spec['custom_temp'])
                self.assertEqual(localized._thinking_level.itemText(0), spec['off'])
                if code == 'en':
                    for text in labels + [
                        localized._temperature_custom.text(),
                        *(localized._thinking_level.itemText(i) for i in range(localized._thinking_level.count())),
                    ]:
                        self.assertFalse(any('\u3400' <= ch <= '\u9fff' for ch in text), text)


if __name__ == '__main__':
    unittest.main()
