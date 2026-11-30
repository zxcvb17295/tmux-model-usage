import json
import os
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.claude_statusline import cache_quota
from scripts.claude_usage import read_claude_primary


NOW = 1795950000
STATUSLINE = Path(__file__).resolve().parents[1] / "scripts" / "claude_statusline.py"


def status_payload(used=23.5, resets=NOW + 4320):
    return json.dumps({
        "session_id": "private",
        "transcript_path": "/private/transcript.jsonl",
        "cwd": "/private/project",
        "rate_limits": {
            "five_hour": {"used_percentage": used, "resets_at": resets},
            "seven_day": {"used_percentage": 41.2, "resets_at": NOW + 86400},
        },
    }).encode() + b"\r\n\t"


class StatuslineTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.cache = self.root / "override" / "claude.json"
        self.env = {**os.environ, "TMUX_MODEL_USAGE_CACHE_DIR": str(self.cache.parent)}
        self.forwarded = self.root / "forwarded"
        self.command = (sys.executable, "-c", """
import sys
from pathlib import Path
Path(sys.argv[1]).write_bytes(sys.stdin.buffer.read())
sys.stdout.buffer.write(b'hello\\n')
sys.stderr.buffer.write(b'child stderr\\n')
sys.exit(3)
""", str(self.forwarded))

    def run_statusline(self, payload, *command):
        return subprocess.run([sys.executable, str(STATUSLINE), *command], input=payload,
                              capture_output=True, env=self.env, timeout=5)

    def assert_forwarded(self, payload):
        result = self.run_statusline(payload, *self.command)
        self.assertEqual(result.returncode, 3)
        self.assertEqual(result.stdout, b"hello\n")
        self.assertEqual(result.stderr, b"child stderr\n")
        self.assertEqual(self.forwarded.read_bytes(), payload)

    def test_writes_only_quota_fields_and_passes_through_child_io(self):
        before = int(time.time())
        self.assert_forwarded(status_payload())
        cached = json.loads(self.cache.read_bytes())
        updated_at = cached.pop("updated_at")
        self.assertLessEqual(before, updated_at)
        self.assertLessEqual(updated_at, int(time.time()))
        self.assertEqual(cached, {"used_percentage": 23.5, "resets_at": NOW + 4320})
        self.assertEqual(list(self.cache.parent.iterdir()), [self.cache])
        self.assertEqual(stat.S_IMODE(self.cache.parent.stat().st_mode), 0o700)

    def test_bad_input_preserves_cache_and_is_forwarded(self):
        self.cache.parent.mkdir()
        self.cache.write_bytes(status_payload())
        before = self.cache.stat()
        invalid_payloads = (
            b"{broken\xff", b"[]", b"{}", b'{"rate_limits": null}',
            b'{"rate_limits":{"seven_day":{"used_percentage":20,"resets_at":100}}}',
            b'{"rate_limits":{"five_hour":{"used_percentage":20}}}',
            status_payload(used=True), status_payload(resets=True),
            status_payload(used=float("nan")), status_payload(resets=float("inf")),
        )
        for payload in invalid_payloads:
            with self.subTest(payload=payload):
                self.assert_forwarded(payload)
                self.assertEqual(self.cache.read_bytes(), status_payload())
                after = self.cache.stat()
                self.assertEqual((after.st_ino, after.st_mtime_ns), (before.st_ino, before.st_mtime_ns))

    def test_replace_failure_cleans_temporary_file_and_preserves_forwarding(self):
        self.cache.mkdir(parents=True)
        self.assert_forwarded(status_payload())
        self.assertTrue(self.cache.is_dir())
        self.assertEqual(list(self.cache.parent.iterdir()), [self.cache])

    def cached(self):
        return {key: value for key, value in json.loads(self.cache.read_bytes()).items() if key != "updated_at"}

    def test_stale_session_does_not_overwrite_newer_quota(self):
        self.assert_forwarded(status_payload(used=4))
        for payload in (status_payload(used=0), status_payload(used=50, resets=NOW + 4320 - 18000)):
            with self.subTest(payload=payload):
                self.assert_forwarded(payload)
                self.assertEqual(self.cached(), {"used_percentage": 4, "resets_at": NOW + 4320})

    def test_higher_usage_or_new_window_overwrites(self):
        self.assert_forwarded(status_payload(used=4))
        for used, resets in ((4, NOW + 4320), (7.5, NOW + 4320), (0, NOW + 4320 + 18000)):
            with self.subTest(used=used, resets=resets):
                self.assert_forwarded(status_payload(used=used, resets=resets))
                self.assertEqual(self.cached(), {"used_percentage": used, "resets_at": resets})

    def test_no_command_writes_cache_and_exits_silently(self):
        result = self.run_statusline(status_payload())
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, b"", b""))
        self.assertTrue(self.cache.is_file())

    def test_missing_command_returns_127(self):
        result = self.run_statusline(status_payload(), str(self.root / "missing"))
        self.assertEqual((result.returncode, result.stdout), (127, b""))
        self.assertTrue(result.stderr.startswith(b"Status line command not found:"))
        self.assertEqual(len(result.stderr.splitlines()), 1)

    def test_cache_directory_precedence_and_empty_values(self):
        override = str(self.cache.parent)
        xdg = self.root / "xdg"
        default = self.root / "home" / ".cache" / "tmux-model-usage" / "claude.json"
        for cache_dir, xdg_dir, expected in (
            (override, str(xdg), self.cache),
            ("", str(xdg), xdg / "tmux-model-usage" / "claude.json"),
            ("", "", default),
            (None, None, default),
        ):
            with self.subTest(cache_dir=cache_dir, xdg_dir=xdg_dir):
                for name, value in (("TMUX_MODEL_USAGE_CACHE_DIR", cache_dir), ("XDG_CACHE_HOME", xdg_dir)):
                    if value is None:
                        self.env.pop(name, None)
                    else:
                        self.env[name] = value
                with patch.dict(os.environ, self.env, clear=True), \
                     patch.object(Path, "home", return_value=self.root / "home"):
                    cache_quota(status_payload())
                    self.assertEqual(read_claude_primary(NOW), (23.5, 4320))
                self.assertEqual(list(self.root.rglob("claude.json")), [expected])
                expected.unlink()


class ClaudeUsageTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.cache = Path(temporary.name) / "claude.json"
        environment = patch.dict(os.environ, {"TMUX_MODEL_USAGE_CACHE_DIR": str(self.cache.parent)})
        environment.start()
        self.addCleanup(environment.stop)

    def test_active_quota_and_explicit_path(self):
        alternate = self.cache.with_name("alternate.json")
        alternate.write_text(json.dumps({"used_percentage": 23.5, "resets_at": NOW + 4320.5}))
        self.assertEqual(read_claude_primary(NOW, alternate), (23.5, 4320.5))

    def test_at_or_after_reset(self):
        self.cache.write_text(json.dumps({"used_percentage": 23.5, "resets_at": NOW}))
        self.assertEqual(read_claude_primary(NOW), (0, None))
        self.assertEqual(read_claude_primary(NOW + 1), (0, None))

    def test_missing_corrupt_or_invalid_cache(self):
        self.assertIsNone(read_claude_primary(NOW))
        for content in (b"{broken\xff", b"[]", b"{}", b'{"used_percentage": 23.5}',
                        b'{"used_percentage": true, "resets_at": 1}',
                        b'{"used_percentage": 23.5, "resets_at": false}',
                        b'{"used_percentage": 23.5, "resets_at": "soon"}',
                        b'{"used_percentage": NaN, "resets_at": 1}',
                        b'{"used_percentage": 23.5, "resets_at": Infinity}'):
            with self.subTest(content=content):
                self.cache.write_bytes(content)
                self.assertIsNone(read_claude_primary(NOW))
