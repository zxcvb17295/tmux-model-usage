import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from scripts import render
from scripts.render import format_line, format_time, progress_bar


class RenderTests(unittest.TestCase):
    def test_bar_endpoints_and_overflow(self):
        for percent, expected in ((0, 0), (0.3, 0), (0.6, 1), (24, 3), (50, 5), (100, 10), (125, 10)):
            with self.subTest(percent=percent):
                self.assertEqual(progress_bar(percent), "█" * expected + "░" * (10 - expected))

    def test_time_formats(self):
        for seconds, expected in ((4320, "1h12m"), (2700, "45m"), (187200, "2d4h"),
                                  (9 * 86400 + 23 * 3600, "9d23h"), (30 * 86400 + 14 * 3600, "30d"),
                                  (365 * 86400, "365d")):
            with self.subTest(seconds=seconds):
                self.assertEqual(format_time(seconds), expected)

    def test_codex_line(self):
        self.assertEqual(format_line("codex", 24, 12420, 6), "codex  ███░░░░░░░   24% 3h27m")

    def test_rounds_percentage_half_up(self):
        self.assertEqual(format_line("codex", 18.5, 13200, 6), "codex  ██░░░░░░░░   19% 3h40m")

    def test_missing_data(self):
        rows = render.render_frame({}).splitlines()[1:-1]
        self.assertEqual([row[1:-1].rstrip() for row in rows], ["claude --", "codex  --", "agy    --"])

    def test_expired_data(self):
        self.assertEqual(format_line("codex", 0, None, 6), "codex  ░░░░░░░░░░    0%")

    def test_agy_line(self):
        for quota, expected in (
            ((25, 4320), "agy    ███░░░░░░░   25% 1h12m"),
            ((0, None), "agy    ░░░░░░░░░░    0%"),
            (None, "agy    --"),
        ):
            with self.subTest(quota=quota):
                row = render.render_frame({"agy": quota}).splitlines()[3]
                self.assertEqual(len(row), 31)
                self.assertEqual(row[1:-1].rstrip(), expected)

    def test_size_fits_widest_line_without_reading_sessions(self):
        with patch("sys.argv", ["render.py", "--size"]), redirect_stdout(io.StringIO()) as out:
            with patch.object(render, "read_codex_primary", side_effect=AssertionError("read sessions")), \
                 patch.object(render, "read_claude", side_effect=AssertionError("read cache")):
                render.main()
        self.assertEqual(out.getvalue(), "31 5\n")
        rows = render.render_frame({"codex": (100, 17940)}).split("\x1b[H", 1)[1].splitlines()
        self.assertEqual(len(rows), 5)
        self.assertTrue(all(len(row) == 31 for row in rows))
        self.assertEqual(rows[2], "│codex  ██████████  100% 4h59m│")

    def test_long_lines_are_truncated_to_box_width(self):
        row = render.render_frame({"codex": (12500, 17940)}).splitlines()[2]
        self.assertEqual(row, "│codex  ██████████ 12500% 4h59│")

    def test_color_keeps_visible_text_and_width(self):
        import re
        for usage in ({}, {"claude": (23.5, 4320), "codex": (70, 13200), "agy": (90, None)},
                      {"codex": (12500, 17940)}):
            with self.subTest(usage=usage):
                plain = render.render_frame(usage)
                colored = render.render_frame(usage, color=True)
                self.assertNotEqual(plain, colored)
                self.assertEqual(re.sub(r"\x1b\[[0-9;]*m", "", colored), plain)

    def test_spend_line_shows_amount_and_days(self):
        for usage, expected in (
            ((9.74, 30 * 86400 + 14 * 3600, 29.22), "claude █░░░░░░░░░ $29.2   30d"),
            ((0.1, 7200, 0.3), "claude ░░░░░░░░░░ $0.30 2h00m"),
            ((97.3, 59, 291.9), "claude ██████████  $292    0m"),
            ((0, None, 1234), "claude ░░░░░░░░░░ $1.2k"),
        ):
            with self.subTest(usage=usage):
                row = render.render_frame({"claude": usage}).splitlines()[1]
                self.assertEqual(len(row), 31)
                self.assertEqual(row[1:-1].rstrip(), expected)
        import re
        colored = render.render_frame({"claude": (9.74, 86400, 29.22)}, color=True)
        self.assertEqual(re.sub(r"\[[0-9;]*m", "", colored), render.render_frame({"claude": (9.74, 86400, 29.22)}))

    def test_claude_option_accepts_only_known_accounts(self):
        for output, expected in (("api", "api"), ("sub\n", "sub"), ("", None), ("other", None)):
            with self.subTest(output=output), patch.object(render.subprocess, "run") as run:
                run.return_value.stdout = output
                self.assertEqual(render.read_claude_option(), expected)
        with patch.object(render.subprocess, "run", side_effect=FileNotFoundError):
            self.assertIsNone(render.read_claude_option())

    def test_money_formats(self):
        for amount, expected in ((0, "$0.00"), (9.99, "$9.99"), (9.996, "$10.0"), (99.94, "$99.9"),
                                 (99.96, "$100"), (999.4, "$999"), (999.6, "$1.0k"), (12345, "$12k")):
            with self.subTest(amount=amount):
                self.assertEqual(render.format_money(amount), expected)
                self.assertLessEqual(len(expected), 5)

    def test_bar_color_follows_usage_level(self):
        self.assertEqual([render.level_color(p) for p in (0, 59, 60, 84, 85, 100)],
                         ["32", "32", "33", "33", "31", "31"])

    def test_each_provider_displays_its_own_quota(self):
        for claude, codex, expected in (
            ((23.5, 4320), (18, 13200), ("claude ███░░░░░░░   24% 1h12m", "codex  ██░░░░░░░░   18% 3h40m")),
            ((0, None), None, ("claude ░░░░░░░░░░    0%", "codex  --")),
            (None, (0, None), ("claude --", "codex  ░░░░░░░░░░    0%")),
        ):
            with self.subTest(claude=claude, codex=codex):
                frame = render.render_frame({"claude": claude, "codex": codex})
                rows = frame.split("\x1b[H", 1)[1].splitlines()
                self.assertEqual([len(row) for row in rows], [31] * 5)
                self.assertEqual([row[1:-1].rstrip() for row in rows[1:4]], [*expected, "agy    --"])
