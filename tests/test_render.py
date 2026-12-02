import io
import re
import unittest
from contextlib import redirect_stdout
from unittest.mock import DEFAULT, patch

from scripts import render
from scripts.render import format_line, format_time, progress_bar


def strip_color(text):
    return re.sub(r"\x1b\[[0-9;]*m", "", text)


class RenderTests(unittest.TestCase):
    def test_parse_rows(self):
        for value, expected in (
            ("", render.NAMES),
            ("   ", render.NAMES),
            ("claude codex", ("claude", "codex")),
            ("codex litellm claude", ("codex", "litellm", "claude")),
            ("claude foo codex", ("claude", "codex")),
            ("codex claude codex", ("codex", "claude")),
            ("foo bar", render.NAMES),
            ("  claude   codex  ", ("claude", "codex")),
        ):
            with self.subTest(value=value):
                self.assertEqual(render.parse_rows(value), expected)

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
        self.assertEqual([row[1:-1].rstrip() for row in rows],
                         ["litellm --", "claude  --", "codex   --", "agy     --"])

    def test_expired_data(self):
        self.assertEqual(format_line("codex", 0, None, 6), "codex  ░░░░░░░░░░    0%")

    def test_agy_line(self):
        for quota, expected in (
            ((25, 4320), "agy     ███░░░░░░░   25% 1h12m"),
            ((0, None), "agy     ░░░░░░░░░░    0%"),
            (None, "agy     --"),
        ):
            with self.subTest(quota=quota):
                row = render.render_frame({"agy": quota}).splitlines()[4]
                self.assertEqual(len(row), 32)
                self.assertEqual(row[1:-1].rstrip(), expected)

    def test_size_fits_widest_line_without_reading_sessions(self):
        with patch("sys.argv", ["render.py", "--size"]), redirect_stdout(io.StringIO()) as out:
            with patch.object(render, "read_codex_primary", side_effect=AssertionError("read sessions")), \
                 patch.object(render, "read_claude_primary", side_effect=AssertionError("read cache")), \
                 patch.object(render, "read_claude_spend", side_effect=AssertionError("read cache")), \
                 patch.object(render, "read_agy_primary", side_effect=AssertionError("read cache")), \
                 patch.object(render, "maybe_refresh_agy", side_effect=AssertionError("refresh quota")):
                render.main()
        self.assertEqual(out.getvalue(), "32 6\n")
        rows = render.render_frame({"codex": (100, 17940)}).split("\x1b[H", 1)[1].splitlines()
        self.assertEqual(len(rows), 6)
        self.assertTrue(all(len(row) == 32 for row in rows))
        self.assertEqual(rows[3], "│codex   ██████████  100% 4h59m│")

    def test_size_with_selected_rows_does_not_read_data(self):
        for value, expected in (("claude codex", "32 4\n"),
                                ("codex litellm claude", "32 5\n"),
                                ("claude", "32 3\n"),
                                ("foo bar", "32 6\n"), ("", "32 6\n")):
            with self.subTest(value=value), \
                 patch("sys.argv", ["render.py", "--size", "--rows", value]), \
                 redirect_stdout(io.StringIO()) as out, \
                 patch.multiple(render, read_claude_spend=DEFAULT, read_claude_primary=DEFAULT,
                                read_codex_primary=DEFAULT, read_agy_primary=DEFAULT,
                                maybe_refresh_agy=DEFAULT) as sources:
                render.main()
                self.assertEqual(out.getvalue(), expected)
                for source in sources.values():
                    source.assert_not_called()

    def test_selected_rows_keep_order_and_match_size(self):
        usage = {"litellm": (20, 86400, 60.0), "claude": (23.5, 4320),
                 "codex": (70, 13200), "agy": (90, None)}
        for value in ("claude codex", "codex litellm claude", "agy", "foo bar"):
            with self.subTest(value=value), \
                 patch("sys.argv", ["render.py", "--size", "--rows", value]), \
                 redirect_stdout(io.StringIO()) as out:
                render.main()
                width, height = map(int, out.getvalue().split())
                selected = render.parse_rows(value)
                for color in (False, True):
                    frame = strip_color(render.render_frame(usage, color=color, rows=selected))
                    lines = frame.split("\x1b[H", 1)[1].splitlines()
                    self.assertEqual(height, len(selected) + 2)
                    self.assertEqual(len(lines), height)
                    self.assertTrue(all(len(line) == width for line in lines))
                    self.assertEqual(tuple(line[1:].split()[0] for line in lines[1:-1]), selected)

    def test_main_reads_only_selected_sources(self):
        readers = {"litellm": "read_claude_spend", "claude": "read_claude_primary",
                   "codex": "read_codex_primary", "agy": "read_agy_primary"}
        for value in ("claude codex", "claude", "litellm", "codex", "agy", ""):
            with self.subTest(value=value), \
                 patch("sys.argv", ["render.py", "--rows", value]), \
                 redirect_stdout(io.StringIO()) as out, \
                 patch.object(render, "quiet_input", return_value=(None, None)), \
                 patch.object(render.time, "time", return_value=1000), \
                 patch.object(render, "wait", side_effect=RuntimeError("stop redraw")) as wait, \
                 patch.multiple(render, read_claude_spend=DEFAULT, read_claude_primary=DEFAULT,
                                read_codex_primary=DEFAULT, read_agy_primary=DEFAULT,
                                maybe_refresh_agy=DEFAULT) as sources:
                for source in sources.values():
                    source.return_value = None
                with self.assertRaisesRegex(RuntimeError, "stop redraw"):
                    render.main()
                selected = render.parse_rows(value)
                for name, reader in readers.items():
                    if name not in selected:
                        sources[reader].assert_not_called()
                    elif name == "codex":
                        sources[reader].assert_called_once_with(None, 1000, files_without_primary=set())
                    else:
                        sources[reader].assert_called_once_with(1000)
                if "agy" in selected:
                    sources["maybe_refresh_agy"].assert_called_once_with(1000)
                else:
                    sources["maybe_refresh_agy"].assert_not_called()
                wait.assert_called_once_with(15, None)
                self.assertIn(render.render_frame({}, rows=selected), strip_color(out.getvalue()))

    def test_long_lines_are_truncated_to_box_width(self):
        row = render.render_frame({"codex": (12500, 17940)}).splitlines()[3]
        self.assertEqual(row, "│codex   ██████████ 12500% 4h59│")

    def test_color_keeps_visible_text_and_width(self):
        for usage in ({}, {"claude": (23.5, 4320), "litellm": (20, 86400, 60.0), "codex": (70, 13200),
                           "agy": (90, None)},
                      {"codex": (12500, 17940)}):
            with self.subTest(usage=usage):
                plain = render.render_frame(usage)
                colored = render.render_frame(usage, color=True)
                self.assertNotEqual(plain, colored)
                self.assertEqual(strip_color(colored), plain)

    def test_litellm_line_shows_spend_and_days(self):
        for usage, expected in (
            ((9.74, 30 * 86400 + 14 * 3600, 29.22), "litellm █░░░░░░░░░ $29.2   30d"),
            ((0.1, 7200, 0.3), "litellm ░░░░░░░░░░ $0.30 2h00m"),
            ((97.3, 59, 291.9), "litellm ██████████  $292    0m"),
            ((0, None, 1234), "litellm ░░░░░░░░░░ $1.2k"),
        ):
            with self.subTest(usage=usage):
                row = render.render_frame({"litellm": usage}).splitlines()[1]
                self.assertEqual(len(row), 32)
                self.assertEqual(row[1:-1].rstrip(), expected)
        usage = {"litellm": (9.74, 86400, 29.22)}
        self.assertEqual(strip_color(render.render_frame(usage, color=True)), render.render_frame(usage))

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
            ((23.5, 4320), (18, 13200), ("claude  ███░░░░░░░   24% 1h12m", "codex   ██░░░░░░░░   18% 3h40m")),
            ((0, None), None, ("claude  ░░░░░░░░░░    0%", "codex   --")),
            (None, (0, None), ("claude  --", "codex   ░░░░░░░░░░    0%")),
        ):
            with self.subTest(claude=claude, codex=codex):
                frame = render.render_frame({"claude": claude, "codex": codex})
                rows = frame.split("\x1b[H", 1)[1].splitlines()
                self.assertEqual([len(row) for row in rows], [32] * 6)
                self.assertEqual([row[1:-1].rstrip() for row in rows[1:5]],
                                 ["litellm --", *expected, "agy     --"])
