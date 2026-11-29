import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import call, patch

from scripts.codex_usage import BLOCK_SIZE, read_codex_primary


NOW = 1795950000


def event(percent=18.5, resets_at=NOW + 13200, window=300):
    primary = {"used_percent": percent, "resets_at": resets_at, "window_minutes": window}
    return {"type": "event_msg", "payload": {"type": "token_count", "rate_limits": {"primary": primary}}}


class CodexUsageTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)
        self.sessions = self.home / "sessions"

    def write_log(self, *records, day="2026/11/29", name="rollout-1.jsonl", mtime=NOW):
        path = self.sessions / day / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(row if isinstance(row, str) else json.dumps(row) for row in records))
        os.utime(path, (mtime, mtime))
        return path

    def test_active_5h_quota(self):
        self.write_log(event(resets_at=NOW + 13200.5))
        self.assertEqual(read_codex_primary(self.sessions, NOW), (18.5, 13200.5))

    def test_at_or_after_reset(self):
        for resets_at in (NOW, NOW - 1):
            with self.subTest(resets_at=resets_at):
                self.write_log(event(resets_at=resets_at))
                self.assertEqual(read_codex_primary(self.sessions, NOW), (0, None))

    def test_missing_or_empty_sessions_directory(self):
        self.assertIsNone(read_codex_primary(self.sessions, NOW))
        self.sessions.mkdir()
        self.assertIsNone(read_codex_primary(self.sessions, NOW))

    def test_uses_mtime_across_dates_and_skips_unusable_files(self):
        self.write_log(event(22), day="2026/11/28", mtime=NOW + 1)
        self.write_log(event(43), mtime=NOW)
        self.write_log({"type": "event_msg", "payload": {"type": "token_count"}}, mtime=NOW + 2,
                       name="rollout-2.jsonl")
        self.assertEqual(read_codex_primary(self.sessions, NOW), (22, 13200))

    def test_last_valid_event_wins(self):
        self.write_log(event(42), event(25), "")
        self.assertEqual(read_codex_primary(self.sessions, NOW), (25, 13200))

    def test_skips_json_parsing_for_lines_without_rate_limits(self):
        self.write_log(event(25), {"payload": "x" * BLOCK_SIZE}, "{truncated", "")
        with patch("scripts.codex_usage.json.loads", wraps=json.loads) as loads:
            self.assertEqual(read_codex_primary(self.sessions, NOW), (25, 13200))
        loads.assert_called_once_with(json.dumps(event(25)).encode())

    def test_skips_unchanged_misses_and_rereads_valid_file(self):
        valid = self.write_log(event(42))
        missed = self.write_log("{}", name="rollout-2.jsonl", mtime=NOW + 1)
        state = set()
        with patch.object(Path, "open", autospec=True, side_effect=Path.open) as open_path:
            self.assertEqual(read_codex_primary(self.sessions, NOW, files_without_primary=state), (42, 13200))
            self.assertEqual(open_path.call_args_list, [call(missed, "rb"), call(valid, "rb")])
            open_path.reset_mock()
            self.assertEqual(read_codex_primary(self.sessions, NOW + 13200, files_without_primary=state), (0, None))
            open_path.assert_called_once_with(valid, "rb")

    def test_rereads_miss_when_mtime_or_size_changes(self):
        valid_record = json.dumps(event(42))
        for changed_field in ("mtime", "size"):
            with self.subTest(changed_field=changed_field):
                state = set()
                original = "x" * len(valid_record) if changed_field == "mtime" else "{}"
                path = self.write_log(original)
                self.assertIsNone(read_codex_primary(self.sessions, NOW, files_without_primary=state))

                if changed_field == "mtime":
                    self.write_log(valid_record, mtime=NOW + 1)
                else:
                    with path.open("a") as stream:
                        stream.write("\n" + valid_record)
                    os.utime(path, (NOW, NOW))

                self.assertEqual(read_codex_primary(self.sessions, NOW, files_without_primary=state), (42, 13200))
                self.assertEqual(state, set())

    def test_discards_miss_outside_latest_three_dates(self):
        old = self.write_log("{}", day="2026/11/26")
        state = set()
        self.assertIsNone(read_codex_primary(self.sessions, NOW, files_without_primary=state))
        metadata = old.stat()
        self.assertEqual(state, {(old, metadata.st_mtime_ns, metadata.st_size)})

        for day in ("2026/11/29", "2026/11/28", "2026/11/27"):
            (self.sessions / day).mkdir(parents=True)
        self.assertIsNone(read_codex_primary(self.sessions, NOW, files_without_primary=state))
        self.assertEqual(state, set())

    def test_invalid_records_are_skipped(self):
        null = event()
        null["payload"]["rate_limits"]["primary"] = None
        missing = event()
        del missing["payload"]["rate_limits"]["primary"]["resets_at"]
        secondary_only = event()
        limits = secondary_only["payload"]["rate_limits"]
        limits["secondary"] = limits.pop("primary")
        self.write_log(event(25), "{truncated", null, missing, event(window=10080), event(True),
                       event(resets_at="soon"), event(float("nan")), secondary_only, {"payload": []}, [])
        self.assertEqual(read_codex_primary(self.sessions, NOW), (25, 13200))

    def test_only_three_latest_date_directories_including_empty_ones(self):
        self.write_log(event(), day="2025/12/31", mtime=NOW + 1)
        for day in ("2026/02/01", "2026/01/04", "2026/01/03"):
            (self.sessions / day).mkdir(parents=True)
        self.assertIsNone(read_codex_primary(self.sessions, NOW))
        self.write_log(event(42), day="2026/01/03")
        self.assertEqual(read_codex_primary(self.sessions, NOW), (42, 13200))

    def test_prefers_codex_home(self):
        self.write_log(event(66))
        with patch.dict(os.environ, {"CODEX_HOME": str(self.home)}), patch.object(
            Path, "home", side_effect=AssertionError("used default home")
        ):
            self.assertEqual(read_codex_primary(None, NOW), (66, 13200))

    def test_defaults_to_dot_codex_in_home(self):
        self.sessions = self.home / ".codex" / "sessions"
        self.write_log(event(66))
        with patch.dict(os.environ, clear=True), patch.object(Path, "home", return_value=self.home):
            self.assertEqual(read_codex_primary(None, NOW), (66, 13200))

    def test_empty_codex_home_defaults_to_dot_codex_in_home(self):
        self.sessions = self.home / ".codex" / "sessions"
        self.write_log(event(66))
        with patch.dict(os.environ, {"CODEX_HOME": ""}), patch.object(Path, "home", return_value=self.home):
            self.assertEqual(read_codex_primary(None, NOW), (66, 13200))

    def test_stops_after_first_tail_block_when_it_contains_a_match(self):
        path = self.write_log("x" * (BLOCK_SIZE * 3), event(37))
        with path.open("rb") as stream, patch.object(Path, "open", return_value=stream):
            with patch.object(stream, "read", wraps=stream.read) as read:
                self.assertEqual(read_codex_primary(self.sessions, NOW), (37, 13200))
            read.assert_called_once_with(BLOCK_SIZE)

    def test_reads_a_record_across_block_boundaries(self):
        record = event(39)
        record["payload"]["info"] = "x" * (BLOCK_SIZE * 2)
        self.write_log(event(15), record, "{truncated", "")
        self.assertEqual(read_codex_primary(self.sessions, NOW), (39, 13200))

    def test_falls_back_if_newest_file_cannot_be_opened(self):
        self.write_log(event(17))
        unreadable = self.write_log(event(31), name="rollout-2.jsonl", mtime=NOW + 1)
        open_path = Path.open

        def fail_on_newest(path, *args, **kwargs):
            if path == unreadable:
                raise PermissionError
            return open_path(path, *args, **kwargs)

        with patch.object(Path, "open", fail_on_newest):
            self.assertEqual(read_codex_primary(self.sessions, NOW), (17, 13200))
