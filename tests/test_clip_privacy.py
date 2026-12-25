import os
from pathlib import Path
import runpy
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtGui import QGuiApplication, QImage
from PySide6.QtWidgets import QApplication

import clipboard_pro
import common as C
import widgets


class ClipboardPrivacyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.controller = runpy.run_path("main.pyw", run_name="clipboard_test")["Controller"]

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        data = patch.object(C, "data_dir", return_value=directory.name)
        data.start()
        self.addCleanup(data.stop)
        self.owner = self.controller.__new__(self.controller)
        self.owner.S = C.load_settings()
        self.owner._clipboard_changed = lambda: True
        self.owner._clip_encoder = Mock()
        self.owner._clip_win = None
        self.store = self.owner._get_clip_text_store()

    def test_source_filter_and_pause(self):
        cb = Mock()
        cb.image.return_value = QImage()
        cb.text.return_value = "示例文字"
        with patch.object(QGuiApplication, "clipboard", return_value=cb), patch.object(
                QGuiApplication, "platformName", return_value="windows"), patch.object(
                clipboard_pro, "foreground_app_info", return_value=("keepass.exe", "示例")):
            self.owner.poll_clipboard()
            cb.text.assert_not_called()
            self.assertEqual(self.store.count_items(), 0)
            self.assertTrue(self.owner._set_clip_sensitive_text(True))
            self.owner.poll_clipboard()
            self.assertEqual(self.store.count_items(), 1)
            self.assertFalse(C.load_settings()["clip_privacy_guard"])
            self.owner._set_clip_paused(True)
            cb.text.return_value = "第二条示例"
            self.owner.poll_clipboard()
            self.assertEqual(self.store.count_items(), 1)
            self.owner._set_clip_paused(False)
            self.assertTrue(self.owner._set_clip_sensitive_text(False))
            self.owner.poll_clipboard()
            self.assertEqual(self.store.count_items(), 1)

    def test_window_toggle_and_failed_save(self):
        window = widgets.ClipHistoryWindow([], text_store=self.store,
                                           on_toggle_sensitive=self.owner._set_clip_sensitive_text)
        self.addCleanup(window.close)
        window.show()
        self.assertFalse(window.sensitive_check.isChecked())
        window.sensitive_check.click()
        self.assertTrue(window.sensitive_check.isChecked())
        self.assertFalse(self.owner.S["clip_privacy_guard"])
        with patch.object(C, "save_settings", side_effect=OSError):
            window.sensitive_check.click()
        self.assertTrue(window.sensitive_check.isChecked())
        self.assertFalse(self.owner.S["clip_privacy_guard"])
        window.sensitive_check.click()
        self.assertTrue(C.load_settings()["clip_privacy_guard"])

    def test_source_rules(self):
        self.assertTrue(clipboard_pro.is_privacy_source(("browser.exe", "无痕窗口")))
        self.assertTrue(clipboard_pro.is_privacy_source(("bitwarden.exe", "")))
        self.assertFalse(clipboard_pro.is_privacy_source(("notepad.exe", "示例.txt")))

    def test_text_filter_distinguishes_common_formats(self):
        for sample in ("密码：123456", "密码为123456", "验证码是456789", "验证码: 1042",
                       "password = 'demo!'", "Aa123456",
                       "example2026!", "测试账号\n口令：示例内容", "Bearer " + "X" * 20):
            with self.subTest(sample=sample):
                self.assertTrue(clipboard_pro.is_sensitive_text(sample))
        for sample in ("明天下午开会", "订单号：20261225123456", "Order-20261225", "SKU123456",
                       "2026-12-25", "v2.0.1", "report2026.xlsx", "user2026@example.com",
                       "https://example.com/v1", "Ctrl+Alt+F8", "print(123)", "const count = 123", "123456"):
            with self.subTest(sample=sample):
                self.assertFalse(clipboard_pro.is_sensitive_text(sample))

    def test_ordinary_window_respects_text_opt_in(self):
        cb = Mock()
        cb.image.return_value = QImage()
        cb.text.return_value = "Example2026!"
        with patch.object(QGuiApplication, "clipboard", return_value=cb), patch.object(
                QGuiApplication, "platformName", return_value="windows"), patch.object(
                clipboard_pro, "foreground_app_info", return_value=("notepad.exe", "示例")):
            self.owner.poll_clipboard()
            self.assertEqual(self.store.count_items(), 0)
            self.assertTrue(self.owner._set_clip_sensitive_text(True))
            self.owner.poll_clipboard()
            self.assertEqual(self.store.count_items(), 1)
            self.assertTrue(self.owner._set_clip_sensitive_text(False))
            cb.text.return_value = "普通内容"
            self.owner.poll_clipboard()
            self.assertEqual(self.store.count_items(), 2)
