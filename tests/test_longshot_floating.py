import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np
from PySide6.QtCore import QRect
from PySide6.QtWidgets import QApplication

from longshot import LongShotBar, _ColumnState


def table_page(height=1600, width=960):
    page = np.full((height, width, 3), 255, np.uint8)
    rng = np.random.default_rng(311)
    for y in range(0, height - 43, 44):
        page[y] = (221, 230, 250)
        for x, span in ((24, 175), (480, 34), (650, 64), (755, 125)):
            # Repeated table rules and link columns outweigh the distinct glyphs.
            glyphs = rng.integers(0, 2, (11, span), dtype=np.uint8) if x < 755 else None
            if glyphs is None:
                glyphs = np.tile(np.arange(span) % 5 < 2, (11, 1))
            page[y + 16:y + 27, x:x + span][glyphs != 0] = (45, 60, 115)
    return page


class FloatingControlTests(unittest.TestCase):
    def setUp(self):
        self.page = table_page()
        self.height = 480

    def frame(self, offset, *, animate=False):
        frame = self.page[offset:offset + self.height].copy()
        yy, xx = np.ogrid[:54, :54]
        button = (yy - 27)**2 + (xx - 27)**2 < 26**2
        frame[-70:-16, -65:-11][button] = (147, 147, 147)
        frame[-50:-43, -43:-32] = (248, 248, 248)
        if animate:
            frame[-50:-43, -43:-32] = (245, 245, 245)
        return frame

    def test_fixed_corner_button_appears_once_in_single_column_export(self):
        app = QApplication.instance() or QApplication([])
        frames = [self.frame(offset) for offset in (0, 19, 57, 163, 429, 560)]
        delivered = []
        with patch('longshot.grab_array', side_effect=frames), patch('longshot.QCursor.setPos'), \
                patch('longshot.C.force_foreground'), patch('longshot.C.exclude_from_capture'):
            bar = LongShotBar(lambda *args, **kwargs: None, lambda: None,
                              QRect(0, 0, 960, self.height), app.primaryScreen(),
                              lambda image, count: delivered.append(image))
            bar.timer.stop()
            try:
                for _ in frames[1:]:
                    bar.grab()
                bar.edit()
            finally:
                bar.cancel()
        expected = self.page[:1040].copy()
        expected[-self.height:] = frames[-1]
        np.testing.assert_array_equal(delivered[0], expected)

    def test_going_back_and_holding_at_bottom_does_not_repeat_rows(self):
        state = _ColumnState(self.frame(0))
        state.feed(self.frame(120))
        state.feed(self.frame(290))
        for offset in (220, 80, 289, 290, 290):
            state.feed(self.frame(offset, animate=True))
            self.assertEqual(len(state.long), 770)
        state.feed(self.frame(395))
        self.assertEqual(len(state.long), 875)

    def test_animated_bottom_does_not_override_verified_table_motion(self):
        rng = np.random.default_rng(44)

        def frame(offset):
            current = self.frame(offset)
            current[-64:, 120:600] = rng.integers(0, 256, (64, 480, 3), dtype=np.uint8)
            return current

        state = _ColumnState(frame(0))
        for offset in (90, 180, 270):
            self.assertEqual(state.feed(frame(offset))[0], 90)
        self.assertEqual(len(state.long), 750)
        np.testing.assert_array_equal(state.long[:, :100], self.page[:750, :100])


class NestedScrollTests(unittest.TestCase):
    def setUp(self):
        height, width = 480, 300
        self.header = np.full((64, 660, 3), 39, np.uint8)
        self.footer = np.full((32, 660, 3), 32, np.uint8)
        self.viewport = height - len(self.header) - len(self.footer)
        self.page = table_page()[:, :660]
        self.sidebar = np.full((height, width, 3), 43, np.uint8)
        rng = np.random.default_rng(73)
        for y in range(42, height - 46, 32):
            ink = rng.choice([43, 218], (18, width - 54, 1))
            self.sidebar[y:y + 18, 24:-30] = ink
        self.sidebar[-1] = 81  # one-pixel border must not extend into the padding

    def frame(self, offset, right_sidebar=False):
        pane = np.vstack((self.header, self.page[offset:offset + self.viewport], self.footer))
        return np.hstack((pane, self.sidebar) if right_sidebar else (self.sidebar, pane))

    def test_fixed_side_panel_is_preserved_once_on_either_edge(self):
        app = QApplication.instance() or QApplication([])
        for right in (False, True):
            with self.subTest(right_sidebar=right):
                frames = [self.frame(offset, right) for offset in (0, 28, 101, 169, 289, 289)]
                delivered = []
                with patch('longshot.grab_array', side_effect=frames), patch('longshot.QCursor.setPos'), \
                        patch('longshot.C.force_foreground'), patch('longshot.C.exclude_from_capture'):
                    bar = LongShotBar(lambda *args, **kwargs: None, lambda: None,
                                      QRect(0, 0, 960, 480), app.primaryScreen(),
                                      lambda image, count: delivered.append(image))
                    bar.timer.stop()
                    try:
                        for _ in frames[1:]:
                            bar.grab()
                        bar.edit()
                    finally:
                        bar.cancel()
                pane = np.vstack((self.header, self.page[:self.viewport + 289], self.footer))
                fixed = np.vstack((self.sidebar, np.full((289, 300, 3), 43, np.uint8)))
                expected = np.hstack((pane, fixed) if right else (fixed, pane))
                np.testing.assert_array_equal(delivered[0], expected)

    def test_pane_repaint_and_backtracking_do_not_append_rows(self):
        state = _ColumnState(self.frame(0))
        self.assertEqual(state.feed(self.frame(105))[0], 105)
        saved = state.long.copy()
        repainted = self.frame(105)
        repainted[120:148, 385:560] = (21, 29, 43)
        for sample in (self.frame(57), repainted, self.frame(105)):
            self.assertLessEqual(state.feed(sample)[0], 0)
            np.testing.assert_array_equal(state.long, saved)
        self.assertEqual(state.feed(self.frame(170))[0], 65)


if __name__ == '__main__':
    unittest.main()
