import os
from pathlib import Path
import tempfile
from threading import Event
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QProgressBar, QTableWidget, QWidget

import common as C
from ocr_table import show_table_recognition
from recorder import RecBar, RecordingNotice


class MediaFeedbackTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def wait_for(self, condition):
        for _ in range(120):
            if condition():
                return
            QTest.qWait(20)
        self.fail("operation did not complete")

    def test_table_window_shows_progress_and_reuses_it_for_the_grid(self):
        image = QImage(200, 100, QImage.Format_RGB32)
        image.fill(QColor("white"))
        parent = QWidget()
        release = Event()
        captured = []

        def ocr(path, prefer_pro):
            captured.append(Path(path))
            release.wait(2)
            return {"ok": True, "engine_label": "离线识别"}

        with patch("ocr_engine.recognize_boxes", side_effect=ocr), \
                patch("ocr_table.extract_table_grid", return_value=[["商品", "数量"], ["纸笔", "2"]]):
            dlg = show_table_recognition(image, parent=parent)
            try:
                self.assertTrue(dlg.isVisible())
                self.assertTrue(dlg.findChild(QProgressBar).isVisible())
                self.assertEqual(dlg.findChild(QLabel, "tableRecognitionState").text(), "正在识别表格…")
                release.set()
                self.wait_for(lambda: dlg.findChild(QTableWidget) is not None)
                self.assertTrue(dlg.isVisible())
                self.assertEqual(dlg.findChild(QTableWidget).item(1, 1).text(), "2")
                self.assertFalse(captured[0].exists())
            finally:
                release.set()
                dlg.close()

    def test_table_empty_state_stays_visible_and_can_be_closed(self):
        image = QImage(120, 100, QImage.Format_RGB32)
        image.fill(QColor("white"))
        parent = QWidget()
        with patch("ocr_engine.recognize_boxes", return_value={"ok": True, "lines": []}):
            dlg = show_table_recognition(image, parent=parent, theme="dark")
            try:
                label = dlg.findChild(QLabel, "tableRecognitionState")
                self.wait_for(lambda: label.text() == "没有识别到表格")
                self.assertTrue(dlg.isVisible())
                self.assertFalse(dlg.findChild(QProgressBar).isVisible())
                self.assertIsNone(dlg.findChild(QTableWidget))
            finally:
                dlg.reject()

    def test_plain_recording_ignores_old_star_setting_and_saves_on_finish(self):
        with tempfile.TemporaryDirectory() as directory:
            raw = Path(directory) / "录屏.mp4"
            saved = Path(directory) / "output"
            saved.mkdir()
            raw.write_bytes(b"recording")
            done = []
            with patch.object(C, "load_settings", return_value={"rec_cinema_zoom": True}), \
                    patch.object(C, "videos_dir", return_value=str(saved)), \
                    patch.object(C, "copy_file_to_clipboard") as copy:
                bar = RecBar(lambda p, c: done.append((p, c)), self.fail)
                self.assertFalse(bar.bcinema.isChecked())
                bar.path = bar._temporary_path = str(raw)
                bar.stop()
                self.assertTrue(bar._finishing)
                self.wait_for(lambda: bool(done))
                self.assertEqual(done, [(str(saved / raw.name), False)])
                self.assertEqual((saved / raw.name).read_bytes(), b"recording")
                self.assertFalse(raw.exists())
                copy.assert_not_called()

    def test_hiding_cinema_notice_does_not_interrupt_render_or_save_retry(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            raw, effect = root / "raw.mp4", root / "effect.mp4"
            saved = root / "output"
            saved.mkdir()
            raw.write_bytes(b"raw")
            permit_render = Event()
            render_started = Event()
            done = []

            def render(source, destination, events, **kwargs):
                render_started.set()
                permit_render.wait(2)
                Path(destination).write_bytes(b"effect")
                return True

            class Tracker:
                def stop(self):
                    return {"clicks": []}

            with patch.object(C, "videos_dir", side_effect=[OSError("unavailable"), str(saved)]), \
                    patch.object(C, "clipboard_media_path", return_value=str(effect)), \
                    patch("recorder_cinema.render_cinema_mp4", side_effect=render) as worker:
                screen = self.app.primaryScreen()
                notice = RecordingNotice({"theme": "dark", "toast_corner": "top_left"})
                self.addCleanup(notice.close)
                bar = RecBar(lambda p, c: done.append((p, c)), self.fail, scr=screen, notice=notice)
                bar.bcinema.setChecked(True)
                bar._cinema_tracker = Tracker()
                bar.path = bar._temporary_path = str(raw)
                bar.stop()
                try:
                    self.wait_for(render_started.is_set)
                    self.assertFalse(bar.isVisible())
                    self.assertTrue(notice.isVisible())
                    self.assertEqual(notice.title.text(), "视频合成中")
                    self.assertFalse(notice.actions.isVisible())
                    notice.dismiss.click()
                    self.assertFalse(notice.isVisible())
                    bar.close()
                    self.assertTrue(bar._finishing)
                finally:
                    permit_render.set()
                self.wait_for(lambda: not bar._finishing)
                self.assertTrue(bar._save_pending)
                self.assertTrue(bar.isVisible())
                self.assertTrue(effect.is_file())
                bar.stop()
                notice.dismiss.click()
                self.wait_for(lambda: bool(done))
                self.assertEqual(worker.call_count, 1)
                self.assertEqual((saved / effect.name).read_bytes(), b"effect")
                self.assertTrue(notice.isVisible())
                self.assertTrue(notice.actions.isVisible())
                self.assertEqual(notice.title.text(), "录屏已保存")

    def test_notice_opens_saved_folder_and_copies_the_file_reference(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "录屏.mp4"
            path.touch()
            notice = RecordingNotice({"theme": "dark"})
            try:
                notice.show_saved(str(path))
                with patch("recorder.os.startfile") as open_folder, patch.object(
                        C, "copy_file_to_clipboard", return_value=True) as copy:
                    notice.copy.click()
                    notice.folder.click()
                    open_folder.assert_called_once_with(directory)
                    copy.assert_called_once_with(str(path))
                self.assertEqual(notice.copy.text(), "已复制")
                self.assertTrue(notice.isVisible())
                notice.dismiss.click()
                self.assertFalse(notice.isVisible())
            finally:
                notice.close()

    def test_processing_and_saved_notice_follow_live_corner_setting(self):
        screen = self.app.primaryScreen()
        area = screen.availableGeometry()
        settings = {"theme": "light"}
        notice = RecordingNotice(settings)
        try:
            for corner, _ in C.TOAST_CORNERS:
                settings["toast_corner"] = corner
                notice.show_processing(screen)
                for saved in (False, True):
                    if saved:
                        name = "C:/example/" + "录屏文件名" * 12 + ".mp4"
                        notice.show_saved(name, screen)
                        self.assertEqual(notice.filename.toolTip(), name)
                        self.assertIn("…", notice.filename.text())
                        self.assertTrue(notice.filename.text().endswith(".mp4"))
                        self.assertTrue(notice.copy.isVisible() and notice.folder.isVisible())
                    self.assertEqual(notice.width(), 232 if saved else 180)
                    self.assertGreaterEqual(notice.title.width(),
                                            notice.title.fontMetrics().horizontalAdvance(notice.title.text()))
                    x = area.x() + (24 if corner.endswith("left") else area.width() - notice.width() - 24)
                    y = area.y() + (24 if corner.startswith("top") else area.height() - notice.height() - 24)
                    self.assertEqual((notice.x(), notice.y()), (x, y))
            settings["toast_corner"] = "top_right"
            notice.reposition()
            self.assertEqual(notice.y(), area.y() + 24)
        finally:
            notice.close()

    def test_failed_cinema_render_saves_the_original_and_discards_partial_output(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            raw, effect = root / "raw.mp4", root / "effect.mp4"
            target = root / "output"
            target.mkdir()
            raw.write_bytes(b"complete recording")
            done = []

            def incomplete_render(*args, **kwargs):
                effect.write_bytes(b"partial")
                return False

            with patch.object(C, "videos_dir", return_value=str(target)), \
                    patch.object(C, "clipboard_media_path", return_value=str(effect)), \
                    patch("recorder_cinema.render_cinema_mp4", side_effect=incomplete_render):
                bar = RecBar(lambda p, c: done.append((p, c)), self.fail)
                bar.bcinema.setChecked(True)
                bar._cinema_tracker = type("Tracker", (), {"stop": lambda self: {}})()
                bar.path = bar._temporary_path = str(raw)
                bar.stop()
                self.wait_for(lambda: bool(done))
                self.assertEqual((target / raw.name).read_bytes(), b"complete recording")
                self.assertIn("已保存原始视频", bar.finish_note)
                self.assertFalse(effect.exists())
