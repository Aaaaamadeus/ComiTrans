from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from tests.qt_utils import destroy_widget
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageChops

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "comic-translate-ai/main"))

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication
from comic_translate_core.page_store import page_meta_path, read_page_meta
from comic_translate_core.signature import build_signature_item, format_signature_text, normalize_typesetter_suffix
from comic_translate_core.watermark import (
    WATERMARK_FILL_ALPHA, WATERMARK_STROKE_ALPHA, apply_watermark, watermark_overlay,
)
from comic_translate_desktop import config as app_config
from comic_translate_desktop.pdf_utils import build_pdf_from_images, render_pdf_pages
from comic_translate_desktop.ui.api_config_page import ApiConfigPage
from comic_translate_desktop.ui.editor_page import EditorPage
from comic_translate_desktop.ui.main_window import MainWindow
from comic_translate_desktop.worker import BatchWorker
from comic_translator_pipeline import ComicTranslatorPipeline
from vertical_typesetter import VerticalTypesetter


class _BlankPipeline(ComicTranslatorPipeline):
    """Exercise the real output stages without loading models or contacting an API."""

    def __init__(self):
        self.multimodal = False
        self.progress_callback = self.cancel_callback = None

    def prepare_comic_page(self, path):
        with Image.open(path) as image:
            pixels = np.asarray(image.convert("RGB"))[:, :, ::-1].copy()
        return dict(img_cv=pixels, bubbles_data=[], bubble_metadata=[], ocr_texts=[])


class WatermarkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.settings_dir = tempfile.TemporaryDirectory()
        QSettings.setDefaultFormat(QSettings.IniFormat)
        QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, cls.settings_dir.name)

    @classmethod
    def tearDownClass(cls):
        cls.settings_dir.cleanup()

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        config_patch = patch.object(app_config, "CONFIG_PATH", self.root / "config.yaml")
        config_patch.start()
        self.addCleanup(config_patch.stop)

    def assert_corner_only(self, original, marked):
        self.assertEqual(original.size, marked.size)
        self.assertEqual(original.mode, marked.mode)
        bounds = ImageChops.difference(original.convert("RGB"), marked.convert("RGB")).getbbox()
        self.assertIsNotNone(bounds)
        x1, y1, x2, y2 = bounds
        self.assertGreater(x1, original.width * .80)
        self.assertGreater(y1, original.height * .85)
        self.assertLess(x2, original.width)
        self.assertLess(y2, original.height)

    def test_opacity_constants_reflect_two_step_increase(self):
        self.assertEqual(WATERMARK_FILL_ALPHA, 192)
        self.assertEqual(WATERMARK_STROKE_ALPHA, 222)

    def test_disabled_is_pixel_identical_and_does_not_load_font(self):
        source = Image.new("RGBA", (1200, 1800), (50, 80, 110, 160))
        with patch("comic_translate_core.watermark.ImageFont.truetype", side_effect=AssertionError):
            self.assertIs(apply_watermark(source, enabled=False), source)

    def test_enabled_preserves_source_and_stays_in_corner_on_light_and_dark_pages(self):
        for mode, color in (("RGB", "white"), ("RGB", "black"), ("RGBA", "#12345680"), ("L", 180)):
            for size in ((1220, 1750), (1750, 1220), (200, 300)):
                with self.subTest(mode=mode, color=color, size=size):
                    original = Image.new(mode, size, color)
                    before = original.tobytes()
                    marked = apply_watermark(original)
                    self.assertEqual(original.tobytes(), before)
                    self.assert_corner_only(original, marked)

    def test_small_and_extreme_aspect_ratios_do_not_clip_or_fail(self):
        for size in ((1, 1), (8, 8), (20, 1000), (4000, 20)):
            with self.subTest(size=size):
                image = Image.new("RGB", size, "white")
                marked = apply_watermark(image, enabled=True)
                self.assertEqual(marked.size, size)
                self.assertEqual(marked.getpixel((size[0] - 1, size[1] - 1)), (255, 255, 255))

    def test_config_defaults_on_in_first_tab_and_round_trips_both_settings(self):
        self.assertTrue(app_config.load_ai_config()["watermark_enabled"])
        page = ApiConfigPage({})
        self.addCleanup(destroy_widget, page)
        self.assertTrue(page._watermark_check.isChecked())
        self.assertTrue(page._sections.widget(0).isAncestorOf(page._watermark_check))
        self.assertFalse(page._sections.widget(2).isAncestorOf(page._watermark_check))
        for enabled in (True, False):
            page._watermark_check.setChecked(enabled)
            app_config.save_ai_config(page.values())
            loaded = app_config.load_ai_config()
            self.assertEqual(loaded["watermark_enabled"], enabled)
            page.load_config(loaded)
            self.assertEqual(page._watermark_check.isChecked(), enabled)

    def run_worker(self, sources, output, pipeline, *, enabled=None, extra_config=None):
        files = sources if isinstance(sources, (list, tuple)) else [sources]
        config = dict(api_key="", api_base_url="", translation_model="gemini-2.5-flash", pdf_dpi=96)
        if enabled is not None:
            config['watermark_enabled'] = enabled
        if extra_config:
            config.update(extra_config)
        worker = BatchWorker(files, output, config, pipeline=pipeline)
        summary, errors = [], []
        worker.finished.connect(lambda success, failure: summary.append((success, failure)))
        worker.image_failed.connect(lambda name, message: errors.append((name, message)))
        worker.run()
        self.assertEqual(errors, [])
        self.assertEqual(summary, [(len(files), 0)])

    def test_worker_updates_reused_pipeline_and_keeps_clean_base_unmarked(self):
        source = self.root / "page.png"
        image = Image.new("RGB", (600, 900), "white")
        image.save(source)
        before = source.read_bytes()
        pipeline = _BlankPipeline()
        for enabled in (None, False, True):
            out = self.root / str(enabled)
            self.run_worker(source, out, pipeline, enabled=enabled)
            with Image.open(out / "page_translated.png") as result:
                if enabled is not False:
                    self.assert_corner_only(image, result)
                else:
                    self.assertEqual(result.tobytes(), image.tobytes())
            with Image.open(self.root / f"{enabled}_cleaned/page_translated_cleaned.png") as clean:
                self.assertEqual(clean.tobytes(), image.tobytes())
            self.assertEqual(source.read_bytes(), before)

    def test_batch_marks_only_last_image_and_records_page_meta(self):
        sources = []
        for idx in range(1, 4):
            path = self.root / f"p{idx}.png"
            Image.new("RGB", (600, 900), "white").save(path)
            sources.append(path)
        out = self.root / "batch_out"
        pipeline = _BlankPipeline()
        self.run_worker(sources, out, pipeline, enabled=True)
        for idx in range(1, 4):
            result_path = out / f"p{idx}_translated.png"
            layout_path = self.root / "batch_out_layout" / f"p{idx}_translated_layout.json"
            meta = read_page_meta(layout_path)
            with Image.open(result_path) as result:
                if idx < 3:
                    self.assertEqual(result.tobytes(), Image.new("RGB", (600, 900), "white").tobytes())
                    self.assertFalse(meta["watermark_enabled"])
                else:
                    self.assert_corner_only(Image.new("RGB", (600, 900), "white"), result)
                    self.assertTrue(meta["watermark_enabled"])

    def test_pdf_marks_only_last_page_and_preserves_page_sizes(self):
        paths = [self.root / "portrait.png", self.root / "landscape.png"]
        sizes = [(360, 540), (540, 360)]
        for path, size in zip(paths, sizes):
            Image.new("RGB", size, "white").save(path)
        source = self.root / "comic.pdf"
        build_pdf_from_images(paths, sizes, source)
        self.run_worker(source, self.root / "output", _BlankPipeline())
        pages = render_pdf_pages(self.root / "output/comic_translated.pdf", self.root / "rendered", dpi=96)
        self.assertEqual(len(pages), 2)
        for index, (page, size) in enumerate(zip(pages, sizes)):
            self.assertAlmostEqual(page.width_points, size[0], delta=1.5)
            self.assertAlmostEqual(page.height_points, size[1], delta=1.5)
            with Image.open(page.image_path) as result:
                blank = Image.new(result.mode, result.size, "white")
                if index == 0:
                    self.assertEqual(result.tobytes(), blank.tobytes())
                else:
                    self.assert_corner_only(blank, result)

    def test_editor_toggle_preserves_drafts_and_repeated_saves_do_not_accumulate(self):
        output = self.root / "output/page.png"
        clean = self.root / "output_cleaned/page_cleaned.png"
        layout = self.root / "output_layout/page_layout.json"
        for path in (output, clean, layout):
            path.parent.mkdir()
        image = Image.new("RGB", (600, 900), "white")
        image.save(output)
        image.save(clean)
        layout.write_text(json.dumps([dict(box=[30, 30, 130, 300], text="", custom_metadata="keep")]), encoding="utf-8")
        app_config.save_ai_config({'watermark_enabled': False})
        editor = EditorPage()
        self.addCleanup(destroy_widget, editor)
        editor.load_page(output)
        editor._text_input.setPlainText("保留修改")
        editor.set_watermark_enabled(True)
        self.assertEqual(editor.items[0]["text"], "保留修改")
        editor._text_input.setPlainText("")
        self.assertTrue(editor.save_image())
        first = output.read_bytes()
        editor.render()
        editor._dirty = True
        self.assertTrue(editor.save_image())
        self.assertEqual(output.read_bytes(), first)
        editor.set_watermark_enabled(False)
        self.assertTrue(editor.save_image())
        with Image.open(output) as result:
            self.assertEqual(result.tobytes(), image.tobytes())
        self.assertEqual(json.loads(layout.read_text(encoding="utf-8"))[0]["custom_metadata"], "keep")

    def test_saving_settings_updates_editor_without_reloading_models(self):
        with patch.object(MainWindow, "_start_warmup"):
            window = MainWindow()
        self.addCleanup(destroy_widget, window)
        pipeline = _BlankPipeline()
        window.pipeline = pipeline
        window.pipeline_fingerprint = app_config.config_fingerprint(window.config)
        for enabled in (False, True):
            window.api_config_page._watermark_check.setChecked(enabled)
            window._save_api_config()
            self.assertEqual(app_config.load_ai_config()["watermark_enabled"], enabled)
            self.assertEqual(window.editor_page.config["watermark_enabled"], enabled)
            self.assertIs(window.pipeline, pipeline)

    def test_editor_per_page_watermark_toggle_and_persistence_even_without_bubbles(self):
        sources = []
        for idx in (1, 2):
            path = self.root / f"zero_{idx}.png"
            Image.new("RGB", (600, 900), "white").save(path)
            sources.append(path)
        out = self.root / "editor_out"
        self.run_worker(sources, out, _BlankPipeline(), enabled=True)
        p1_out = out / "zero_1_translated.png"
        p2_out = out / "zero_2_translated.png"

        editor = EditorPage()
        self.addCleanup(destroy_widget, editor)
        self.assertTrue(editor.load_page(p1_out))
        self.assertFalse(editor._watermark_btn.isChecked())
        editor._watermark_btn.setChecked(True)
        self.assertTrue(editor._dirty)
        self.assertTrue(editor.save_image())
        self.assertTrue(read_page_meta(self.root / "editor_out_layout" / "zero_1_translated_layout.json")["watermark_enabled"])
        with Image.open(p1_out) as marked_p1:
            self.assert_corner_only(Image.new("RGB", (600, 900), "white"), marked_p1)

        self.assertTrue(editor.load_page(p2_out))
        self.assertTrue(editor._watermark_btn.isChecked())
        editor._watermark_btn.setChecked(False)
        self.assertTrue(editor._dirty)
        self.assertTrue(editor.save_image())
        self.assertFalse(read_page_meta(self.root / "editor_out_layout" / "zero_2_translated_layout.json")["watermark_enabled"])
        with Image.open(p2_out) as clean_p2:
            self.assertEqual(clean_p2.tobytes(), Image.new("RGB", (600, 900), "white").tobytes())

        # Re-open both pages to confirm per-page metadata survives reload.
        reloaded = EditorPage()
        self.addCleanup(destroy_widget, reloaded)
        self.assertTrue(reloaded.load_page(p1_out))
        self.assertTrue(reloaded._watermark_btn.isChecked())
        self.assertTrue(reloaded.load_page(p2_out))
        self.assertFalse(reloaded._watermark_btn.isChecked())

    def test_signature_formatting_and_config_round_trip(self):
        self.assertEqual(normalize_typesetter_suffix("ComiTrans+小白"), "小白")
        self.assertEqual(normalize_typesetter_suffix("  comitrans + Alice "), "Alice")
        self.assertEqual(
            format_signature_text({"translation_model": "gemini-2.5-pro"}),
            "翻译：gemini-2.5-pro\n嵌字：ComiTrans\n校对：",
        )
        self.assertEqual(
            format_signature_text({
                "translation_model": "gemini-2.5-pro",
                "signature_translator": "阿明",
                "signature_typesetter": "ComiTrans+阿红",
                "signature_proofreader": "",
            }),
            "翻译：阿明\n嵌字：ComiTrans+阿红\n校对：阿红",
        )
        defaults = app_config.load_ai_config()
        self.assertFalse(defaults["signature_enabled"])
        page = ApiConfigPage({})
        self.addCleanup(destroy_widget, page)
        self.assertFalse(page._signature_check.isChecked())
        self.assertFalse(page._signature_fields.isEnabled())
        page._signature_check.setChecked(True)
        self.assertTrue(page._signature_fields.isEnabled())
        page._signature_translator_input.setText("人工润色")
        page._signature_typesetter_input.setText("阿绿")
        page._signature_proofreader_input.setText("阿蓝")
        app_config.save_ai_config(page.values())
        loaded = app_config.load_ai_config()
        self.assertTrue(loaded["signature_enabled"])
        self.assertEqual(loaded["signature_translator"], "人工润色")
        self.assertEqual(loaded["signature_typesetter"], "阿绿")
        self.assertEqual(loaded["signature_proofreader"], "阿蓝")
        page.load_config(loaded)
        self.assertTrue(page._signature_check.isChecked())
        self.assertTrue(page._signature_fields.isEnabled())
        self.assertIn("翻译：人工润色", page._signature_preview.text())
        self.assertIn("嵌字：ComiTrans+阿绿", page._signature_preview.text())
        self.assertIn("校对：阿蓝", page._signature_preview.text())

    def test_signature_bubble_only_on_last_page_left_aligned_and_editable(self):
        font_path = str(ROOT / "comic-translate-ai/font_file/CN/special/LXGWWenKai-Regular.ttf")
        font_map = {style: font_path for style in ("dialogue",)}
        sources = []
        for idx in (1, 2):
            path = self.root / f"sig_{idx}.png"
            Image.new("RGB", (836, 1200), "white").save(path)
            sources.append(path)
        pipeline = _BlankPipeline()
        pipeline.typesetter = VerticalTypesetter(font_map, 16)
        pipeline.translation_model = "gemini-2.5-flash"
        out = self.root / "sig_out"
        self.run_worker(
            sources,
            out,
            pipeline,
            enabled=True,
            extra_config={
                "signature_enabled": True,
                "signature_translator": "",
                "signature_typesetter": "星火",
                "signature_proofreader": "",
            },
        )
        p1_layout = json.loads((self.root / "sig_out_layout" / "sig_1_translated_layout.json").read_text(encoding="utf-8"))
        p2_layout = json.loads((self.root / "sig_out_layout" / "sig_2_translated_layout.json").read_text(encoding="utf-8"))
        self.assertEqual(p1_layout, [])
        self.assertEqual(len(p2_layout), 1)
        sig = p2_layout[0]
        self.assertTrue(sig["is_signature"])
        self.assertEqual(sig["direction"], 0)
        self.assertEqual(sig["horizontal_alignment"], "left")
        self.assertLessEqual(sig["font_size"], 14)
        self.assertEqual(sig["text"], "翻译：gemini-2.5-flash\n嵌字：ComiTrans+星火\n校对：星火")
        wm_layer, wm_x, wm_y = watermark_overlay((836, 1200))
        self.assertLess(sig["box"][2], wm_x)
        self.assertLessEqual(abs(sig["box"][3] - (wm_y + wm_layer.height)), 3)

        # Verify left-alignment and bottom-flush alignment on rendered pixels beside watermark.
        with Image.open(out / "sig_2_translated.png") as marked_p2:
            arr = np.asarray(marked_p2.crop(tuple(sig["box"])).convert("L"))
            dark_cols = np.where(arr.min(axis=0) < 200)[0]
            dark_rows = np.where(arr.min(axis=1) < 200)[0]
            self.assertGreater(len(dark_cols), 0)
            self.assertGreater(len(dark_rows), 0)
            self.assertLess(int(dark_cols[0]), 16)
            sig_bottom_y = sig["box"][1] + int(dark_rows[-1])
            self.assertLessEqual(abs(sig_bottom_y - (wm_y + wm_layer.height)), 3)

        # Verify EditorPage loads and preserves left-aligned edits.
        editor = EditorPage()
        self.addCleanup(destroy_widget, editor)
        self.assertTrue(editor.load_page(out / "sig_2_translated.png"))
        self.assertEqual(len(editor.items), 1)
        editor._text_input.setPlainText("翻译：人工\n嵌字：ComiTrans+星火\n校对：夜猫")
        self.assertTrue(editor.save_image())
        saved_layout = json.loads((self.root / "sig_out_layout" / "sig_2_translated_layout.json").read_text(encoding="utf-8"))
        self.assertEqual(saved_layout[0]["horizontal_alignment"], "left")
        self.assertEqual(saved_layout[0]["text"], "翻译：人工\n嵌字：ComiTrans+星火\n校对：夜猫")


if __name__ == "__main__":
    unittest.main()
