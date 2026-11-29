import unittest

from scripts.render import format_line, format_time, progress_bar


class RenderTests(unittest.TestCase):
    def test_bar_endpoints_and_overflow(self):
        for percent, expected in ((0, 0), (50, 4), (100, 8), (125, 8)):
            with self.subTest(percent=percent):
                self.assertEqual(progress_bar(percent), "▓" * expected + "░" * (8 - expected))

    def test_time_formats(self):
        for seconds, expected in ((4320, "1h12m"), (2700, "45m"), (187200, "2d4h")):
            with self.subTest(seconds=seconds):
                self.assertEqual(format_time(seconds), expected)

    def test_names_and_demo_bars(self):
        self.assertEqual(format_line("claude", 68, 4320, 6), "claude ▓▓▓▓▓▓░░ 68% 1h12m")
        self.assertEqual(format_line("codex", 18, 13200, 6), "codex  ▓▓░░░░░░ 18% 3h40m")

    def test_rounds_percentage_half_up(self):
        self.assertEqual(format_line("codex", 18.5, 13200, 6), "codex  ▓▓░░░░░░ 19% 3h40m")

    def test_missing_data(self):
        self.assertEqual(format_line("agy", None, None, 6), "agy    --")
        self.assertEqual(format_line("agy", 18, None, 6), "agy    --")
