import json
import threading
import time
import unittest
from unittest.mock import patch

from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from comic_translate_desktop.ui.editor_page import save_editor_files
from tests import test_editor_live_preview as fixtures


class EditorHistoryTests(unittest.TestCase):
    setUpClass = classmethod(fixtures.EditorLivePreviewTests.setUpClass.__func__)
    tearDownClass = classmethod(fixtures.EditorLivePreviewTests.tearDownClass.__func__)
    setUp = fixtures.EditorLivePreviewTests.setUp
    page = fixtures.EditorLivePreviewTests.page
    editor = fixtures.EditorLivePreviewTests.editor
    canvas_editor = fixtures.EditorLivePreviewTests.canvas_editor
    destroy_editor = staticmethod(fixtures.EditorLivePreviewTests.destroy_editor)

    def wait(self, condition):
        deadline = time.monotonic() + 5
        while not condition() and time.monotonic() < deadline:
            QTest.qWait(10)
        self.assertTrue(condition())

    def test_undo_and_redo_follow_text_geometry_and_background_in_order(self):
        output, _ = self.page()
        editor = self.canvas_editor(output)
        old_text = editor.items[0]['text']
        old_color = editor._cleaned_image.getpixel((10, 10))
        editor._text_input.setPlainText('第一处修改')
        self.assertTrue(editor.apply_changes())
        editor._offset_x.setValue(12)
        self.assertTrue(editor.apply_changes())
        editor._apply_background_patch((10, 10, 30, 30), Image.new('RGB', (20, 20), 'black'), '')
        self.assertTrue(editor._undo_edit_action.isEnabled())
        QTest.keyClick(editor.preview._label, Qt.Key_Z, Qt.ControlModifier)
        self.assertEqual(editor._cleaned_image.getpixel((10, 10)), old_color)
        self.assertEqual(editor.items[0]['offset_x'], 12)
        self.assertTrue(editor.undo_edit())
        self.assertEqual(editor.items[0]['offset_x'], 0)
        self.assertEqual(editor.items[0]['text'], '第一处修改')
        self.assertTrue(editor.undo_edit())
        self.assertEqual(editor.items[0]['text'], old_text)
        self.assertFalse(editor._dirty)
        self.assertFalse(editor.undo_edit())
        self.assertTrue(editor.redo_edit())
        self.assertTrue(editor.redo_edit())
        self.assertTrue(editor.redo_edit())
        self.assertEqual(editor._cleaned_image.getpixel((10, 10)), (0, 0, 0))
        self.assertTrue(editor.save_image())
        self.assertFalse(editor.undo_edit())
        self.assertFalse(editor.redo_edit())

    def test_editing_after_a_background_save_preserves_the_saved_boundary(self):
        output, layout = self.page()
        editor = self.editor(output)
        editor._text_input.setPlainText('保存时的版本')
        started, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)

        def save(*args):
            started.set()
            release.wait(5)
            return save_editor_files(*args)

        with patch('comic_translate_desktop.ui.editor_page.save_editor_files', side_effect=save):
            try:
                self.assertTrue(editor.request_save())
                self.wait(started.is_set)
                editor._text_input.setPlainText('保存过程中修改')
                self.assertTrue(editor.apply_changes())
            finally:
                release.set()
            self.wait(lambda: not editor._save_jobs.busy)
        self.assertEqual(json.loads(layout.read_text(encoding='utf-8'))[0]['text'], '保存时的版本')
        self.assertTrue(editor.undo_edit())
        self.assertEqual(editor.items[0]['text'], '保存时的版本')
        self.assertFalse(editor.undo_edit())
        self.assertFalse(editor._dirty)

    def test_added_bubble_undo_updates_list_and_allows_a_new_edit(self):
        output, _ = self.page()
        editor = self.editor(output)
        editor._add_bubble_from_canvas((80, 80, 160, 160))
        self.assertEqual(editor.block_list.count(), 2)
        self.assertTrue(editor.undo_edit())
        self.assertEqual(editor.block_list.count(), 1)
        self.assertTrue(editor.redo_edit())
        self.assertEqual(editor.block_list.count(), 2)
        self.assertTrue(editor.undo_edit())
        editor._text_input.setPlainText('新的历史分支')
        self.assertTrue(editor.apply_changes())
        self.assertFalse(editor.redo_edit())
