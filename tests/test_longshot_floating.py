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

    def test_narrow_table_repeated_rules_are_not_filled_as_a_sidebar(self):
        page = self.page[:, :470]
        state = _ColumnState(page[:480].copy())
        for offset in (44, 88, 132, 164):
            self.assertGreater(state.feed(page[offset:offset+480])[0], 0)
        np.testing.assert_array_equal(state.long, page[:644])

    def test_short_scroll_pane_with_large_fixed_sidebar(self):
        def frame(offset):
            image = np.full((480, 960, 3), 255, np.uint8)
            image[:, :300] = self.sidebar
            image[:, 300:480] = self.page[offset:offset+480, :180]
            return image
        state = _ColumnState(frame(0))
        for offset in (44, 88, 108):
            self.assertGreater(state.feed(frame(offset))[0], 0)
        np.testing.assert_array_equal(state.long[:, 300:480], self.page[:588, :180])
        self.assertTrue(np.all(state.long[480:, :300] == 43))

    def test_dual_recovers_dimmed_start_and_scrolls_right_independently(self):
        app = QApplication.instance() or QApplication([])
        clean = np.hstack((self.sidebar, self.page[:480, :300]))
        moved = np.hstack((self.sidebar, self.page[72:552, :300]))
        frames = [(clean * .55).astype(np.uint8), clean, clean, moved]
        with patch('longshot.grab_array', side_effect=frames), patch('longshot.QCursor.setPos'), \
                patch('longshot.C.force_foreground'), patch('longshot.C.exclude_from_capture'):
            bar = LongShotBar(lambda *a: None, lambda: None, QRect(0, 0, 600, 480), app.primaryScreen())
            bar.timer.stop()
            try:
                bar.bcols.click()
                for _ in frames[1:]:
                    bar.grab()
                np.testing.assert_array_equal(bar.long_arr[:, 300:], self.page[:552, :300])
                np.testing.assert_array_equal(bar.long_arr[:480, :300], self.sidebar)
                self.assertTrue(np.all(bar.long_arr[480:, :300] == 43))
            finally:
                bar.cancel()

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

    def test_sidebar_bottom_icons_fill_clean_background_without_vertical_smear(self):
        """Regression: bottom controls/icons in a fixed sidebar must NOT smear vertically."""
        sidebar = self.sidebar.copy()
        # Paint a bright blue button + white icon inside the bottom 24 rows of the sidebar.
        sidebar[-22:-4, 30:140] = (59, 130, 246)
        sidebar[-16:-10, 48:120] = (250, 250, 250)
        sidebar[-20:-6, 170:250] = (239, 68, 68)

        def make_frame(offset):
            pane = np.vstack((self.header, self.page[offset:offset + self.viewport], self.footer))
            return np.hstack((sidebar, pane))

        state = _ColumnState(make_frame(0))
        for offset in (90, 190, 310):
            added, _score = state.feed(make_frame(offset))
            self.assertGreater(added, 0)
        self.assertEqual(len(state.long), 480 + 310)
        # First viewport of sidebar preserved intact; area below it filled uniformly with (43, 43, 43).
        np.testing.assert_array_equal(state.long[:480, :300], sidebar)
        np.testing.assert_array_equal(state.long[480:, :300], np.full((310, 300, 3), 43, np.uint8))

    def test_right_pane_scrolls_despite_sidebar_hover_and_subpixel_jitter(self):
        """Regression: hover highlight or 1px jitter in fixed left sidebar must not break right scroll."""
        def make_frame(offset, hover=False, jitter=False):
            sb = self.sidebar.copy()
            if hover:
                sb[110:142, 16:280] = (64, 72, 92)  # 32px hovered sidebar menu row
            if jitter:
                sb[20, 10] = (90, 90, 90)
                sb[410, 250] = (120, 120, 120)
            pane = np.vstack((self.header, self.page[offset:offset + self.viewport], self.footer))
            return np.hstack((sb, pane))

        state = _ColumnState(make_frame(0))
        self.assertEqual(state.feed(make_frame(88, hover=True, jitter=True))[0], 88)
        self.assertEqual(state.feed(make_frame(196, hover=False, jitter=True))[0], 108)
        self.assertEqual(state.feed(make_frame(290, hover=True, jitter=False))[0], 94)
        self.assertEqual(len(state.long), 480 + 290)
        # Left sidebar never duplicated below row 480.
        np.testing.assert_array_equal(state.long[480:, :300], np.full((290, 300, 3), 43, np.uint8))

    def test_right_pane_blank_margin_snaps_to_sidebar_border(self):
        """Regression: blank white margin between dark sidebar and scrolling text stays white."""
        margin_w = 28
        right_page = np.full((1600, 660, 3), 255, np.uint8)
        right_page[:, margin_w:] = self.page[:, margin_w:]

        def make_frame(offset):
            pane = np.vstack((self.header, right_page[offset:offset + self.viewport], self.footer))
            return np.hstack((self.sidebar, pane))

        state = _ColumnState(make_frame(0))
        self.assertEqual(state.feed(make_frame(110))[0], 110)
        self.assertEqual(state.feed(make_frame(220))[0], 110)
        # Margin x=300..328 below row 480 must remain white (255), not painted sidebar gray (43).
        np.testing.assert_array_equal(state.long[480:480 + 180, 300:300 + margin_w],
                                      np.full((180, margin_w, 3), 255, np.uint8))
        np.testing.assert_array_equal(state.long[480:, :300], np.full((220, 300, 3), 43, np.uint8))

    def test_vertical_longshot_never_autofinishes_on_consecutive_misses(self):
        """Regression: prolonged mismatch frames must not abort longshot mid-scroll."""
        app = QApplication.instance() or QApplication([])
        rng = np.random.default_rng(999)
        bad_frame = rng.integers(0, 256, (480, 960, 3), dtype=np.uint8)
        frames = [self.frame(0), self.frame(90)] + [bad_frame] * (LongShotBar.MISS_LIMIT + 5) + [self.frame(170)]
        finished = []
        with patch('longshot.grab_array', side_effect=frames), patch('longshot.QCursor.setPos'), \
                patch('longshot.C.force_foreground'), patch('longshot.C.exclude_from_capture'):
            bar = LongShotBar(lambda *args, **kwargs: finished.append(args), lambda: None,
                              QRect(0, 0, 960, 480), app.primaryScreen(), lambda *a: None)
            bar.timer.stop()
            try:
                for _ in frames[1:]:
                    bar.grab()
                self.assertTrue(bar.running)
                self.assertFalse(finished)
                # Recovered cleanly after returning to overlapping position.
                self.assertEqual(len(bar.long_arr), 480 + 170)
            finally:
                bar.cancel()

    def test_panel_hides_and_stays_hidden_when_starting_longshot_from_panel(self):
        """Regression: launching longshot from MainPanel must hide panel so it cannot cover target window."""
        from PySide6.QtWidgets import QWidget
        from panel_lifecycle import PanelLaunchSession
        app = QApplication.instance() or QApplication([])
        panel = QWidget()
        panel.show()
        session = PanelLaunchSession(panel)
        try:
            self.assertTrue(panel.isVisible())
            ticket_holder = {}
            bar_holder = {}

            def launch_long():
                ticket_holder["t"] = session.hold()
                if panel.isVisible():
                    panel.hide()

            session.launch(launch_long)
            app.processEvents()
            # Panel is hidden immediately upon clicking longshot (before selection overlay appears).
            self.assertFalse(panel.isVisible())

            # Simulate ShotOverlay closing and start_longshot creating LongShotBar.
            with patch('longshot.grab_array', return_value=self.frame(0)), patch('longshot.QCursor.setPos'), \
                    patch('longshot.C.force_foreground'), patch('longshot.C.exclude_from_capture'):
                bar_holder["bar"] = LongShotBar(lambda *a, **k: None, lambda: None,
                                                QRect(0, 0, 960, 480), app.primaryScreen(), lambda *a: None)
                bar_holder["bar"].timer.stop()
            session.release(ticket_holder["t"])
            app.processEvents()
            # Panel remains hidden while LongShotBar is active.
            self.assertFalse(panel.isVisible())
            bar_holder["bar"].cancel()
            app.processEvents()
            # Panel does not rudely jump back over user's window after finishing.
            self.assertFalse(panel.isVisible())
        finally:
            session.stop()
            panel.close()

    def test_polluted_cold_start_frame_auto_reanchors_before_first_scroll(self):
        """Regression: if Frame 0 catches a fading ShotOverlay mask, auto-reanchor once screen settles."""
        app = QApplication.instance() or QApplication([])
        clean0 = self.frame(0)
        dimmed0 = (clean0.astype(np.float32) * 0.55).astype(np.uint8)
        frames = [dimmed0, clean0, clean0, self.frame(100), self.frame(210)]
        with patch('longshot.grab_array', side_effect=frames), patch('longshot.QCursor.setPos'), \
                patch('longshot.C.force_foreground'), patch('longshot.C.exclude_from_capture'):
            bar = LongShotBar(lambda *a, **k: None, lambda: None,
                              QRect(0, 0, 960, 480), app.primaryScreen(), lambda *a: None)
            bar.timer.stop()
            try:
                for _ in frames[1:]:
                    bar.grab()
                self.assertEqual(len(bar.long_arr), 480 + 210)
                np.testing.assert_array_equal(bar.long_arr[:480, :300], self.sidebar)
                np.testing.assert_array_equal(bar.long_arr[480:, :300], np.full((210, 300, 3), 43, np.uint8))
            finally:
                bar.cancel()


if __name__ == '__main__':
    unittest.main()
