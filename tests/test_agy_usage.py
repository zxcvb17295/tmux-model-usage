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

from scripts import agy_usage
from scripts.agy_quota_fetch import fetch_quota
from scripts.agy_usage import maybe_refresh_agy, parse_agy_quota, read_agy_primary

# Linux stamps file times from a coarse clock, so st_mtime can read a few
# milliseconds earlier than a time.time() taken just before the write (about 6 ms on WSL2).
MTIME_SLACK = 0.05


NOW = 1795950000
RESET = 1795961053


def quota_payload(**changes):
    bucket = {
        "id": "gemini-5h", "window": "5h", "remaining_fraction": 0.75,
        "reset_time": "2026-11-29T14:04:13Z", **changes,
    }
    return {"status": "SUCCESS", "command": {"data": {"groups": [
        {"name": "Claude and GPT models", "buckets": [{**bucket, "id": "3p-5h"}]},
        {"name": "Gemini Models", "buckets": [{**bucket, "id": "gemini-weekly"}, bucket]},
    ]}}}


class ParseTests(unittest.TestCase):
    def test_reads_only_the_gemini_5h_bucket(self):
        self.assertEqual(parse_agy_quota(quota_payload()), (0.75, RESET))

    def test_rejects_first_gemini_5h_bucket_without_timezone(self):
        payload = quota_payload()
        _, gemini = payload["command"]["data"]["groups"]
        valid_bucket = gemini["buckets"][-1]
        gemini["buckets"].insert(0, {**valid_bucket, "reset_time": "2026-11-29T14:04:13"})
        self.assertIsNone(parse_agy_quota(payload))

    def test_rejects_missing_bucket_and_third_party_bucket(self):
        self.assertIsNone(parse_agy_quota(quota_payload(id="3p-5h")))
        payload = quota_payload()
        payload["command"]["data"]["groups"].pop()
        self.assertIsNone(parse_agy_quota(payload))
        self.assertIsNone(parse_agy_quota(quota_payload(window="weekly")))

    def test_rejects_malformed_data(self):
        for payload in (
            [], {"command": None}, {"command": {"data": {"groups": {}}}},
            quota_payload(remaining_fraction="0.75"), quota_payload(remaining_fraction=True),
            quota_payload(remaining_fraction=float("inf")),
            quota_payload(remaining_fraction=float("nan")), quota_payload(reset_time=42),
            quota_payload(reset_time="yesterday"),
            quota_payload(reset_time="2026-11-29T14:04:13"),
        ):
            with self.subTest(payload=payload):
                self.assertIsNone(parse_agy_quota(payload))


class CacheTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.directory = self.root / "cache"
        self.cache = self.directory / "agy.json"
        self.lock = self.directory / "agy.lock"
        self.attempt = self.directory / "agy.attempt"
        self.agy = self.root / "agy"
        self.enter_environment()

    def enter_environment(self):
        environment = patch.dict(os.environ, {
            "TMUX_MODEL_USAGE_CACHE_DIR": str(self.directory),
            "TMUX_MODEL_USAGE_AGY_BIN": str(self.agy),
        })
        environment.start()
        self.addCleanup(environment.stop)
        process = patch.object(agy_usage, "_fetch_process", None)
        process.start()
        self.addCleanup(process.stop)

    def write_cache(self, **changes):
        self.directory.mkdir(exist_ok=True)
        self.cache.write_text(json.dumps({
            "remaining_fraction": 0.75, "resets_at": NOW + 4320,
            "fetched_at": NOW, **changes,
        }))

    def fake_agy(self, body):
        self.agy.write_text(f"#!{sys.executable}\n" + body)
        self.agy.chmod(0o700)

    def test_reads_cached_percentage_and_countdown(self):
        self.write_cache()
        self.assertEqual(read_agy_primary(NOW), (25, 4320))
        self.assertEqual(read_agy_primary(NOW, self.cache), (25, 4320))
        self.write_cache(remaining_fraction=-1)
        self.assertEqual(read_agy_primary(NOW), (100, 4320))

    def test_full_or_expired_quota_has_no_countdown(self):
        for fields in (
            {"remaining_fraction": 1}, {"remaining_fraction": 1.1},
            {"resets_at": 0}, {"resets_at": NOW - 1}, {"resets_at": NOW},
        ):
            with self.subTest(fields=fields):
                self.write_cache(**fields)
                self.assertEqual(read_agy_primary(NOW), (0, None))

    def test_missing_or_invalid_cache(self):
        self.assertIsNone(read_agy_primary(NOW))
        self.directory.mkdir()
        for data in (
            "{broken", "[]", "{}", '{"remaining_fraction": 0.75, "resets_at": 1}',
            '{"remaining_fraction": 0.75, "resets_at": false, "fetched_at": 1}',
            '{"remaining_fraction": NaN, "resets_at": 1, "fetched_at": 1}',
        ):
            with self.subTest(data=data):
                self.cache.write_text(data)
                self.assertIsNone(read_agy_primary(NOW))

    def test_fetch_writes_only_quota_fields_and_records_attempt(self):
        self.directory.mkdir(mode=0o700)
        self.lock.touch()
        self.fake_agy(
            "import os, sys\n"
            "assert sys.argv[1:] == ['-p', '/quota', '--output-format', 'json']\n"
            "assert not sys.stdin.read()\n"
            f"assert os.path.samefile(os.getcwd(), {str(self.directory)!r})\n"
            "print('discarded stderr', file=sys.stderr)\n"
            f"print({json.dumps(quota_payload())!r})\n"
        )
        before = time.time()
        result = subprocess.run(
            [sys.executable, str(agy_usage.FETCH_SCRIPT), str(self.directory)],
            capture_output=True, timeout=5, check=True,
        )
        self.assertEqual((result.stdout, result.stderr), (b"", b""))
        cached = json.loads(self.cache.read_text())
        fetched_at = cached.pop("fetched_at")
        self.assertEqual(cached, {"remaining_fraction": 0.75, "resets_at": RESET})
        self.assertLessEqual(before, fetched_at)
        self.assertLessEqual(fetched_at, self.attempt.stat().st_mtime + MTIME_SLACK)
        self.assertEqual(set(self.directory.iterdir()), {self.cache, self.attempt})

    def test_fetch_failure_keeps_cache_and_releases_lock(self):
        self.write_cache()
        cached = self.cache.read_bytes()
        inode = self.cache.stat().st_ino
        for body in (
            "raise SystemExit(2)\n", "import time; time.sleep(10)\n",
            "print('{broken')\n", "print('{}')\n", None,
        ):
            with self.subTest(body=body):
                if body is None:
                    self.agy.unlink()
                else:
                    self.fake_agy(body)
                self.lock.touch()
                self.attempt.touch()
                os.utime(self.attempt, (1, 1))
                fetch_quota(self.directory, timeout=0.5)
                self.assertEqual(self.cache.read_bytes(), cached)
                self.assertEqual(self.cache.stat().st_ino, inode)
                self.assertGreater(self.attempt.stat().st_mtime, 1)
                self.assertEqual(set(self.directory.iterdir()), {self.cache, self.attempt})

    def test_refresh_respects_most_recent_success_or_attempt(self):
        self.attempt.parent.mkdir()
        self.attempt.touch()
        with patch.object(agy_usage.subprocess, "Popen") as start:
            for fetched_at, attempted_at in ((NOW, NOW - 61), (NOW - 61, NOW), (NOW - 60, NOW - 61)):
                with self.subTest(fetched_at=fetched_at, attempted_at=attempted_at):
                    self.write_cache(fetched_at=fetched_at)
                    os.utime(self.attempt, (attempted_at, attempted_at))
                    maybe_refresh_agy(NOW)
            start.assert_not_called()

    def test_refresh_creates_private_cache_directory_and_starts_detached_worker(self):
        with patch.object(agy_usage.subprocess, "Popen") as start:
            start.return_value.poll.return_value = None
            maybe_refresh_agy(NOW)
            maybe_refresh_agy(NOW)
            start.assert_called_once_with(
                [sys.executable, str(agy_usage.FETCH_SCRIPT), str(self.directory)],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        self.assertTrue(self.lock.is_file())
        self.assertEqual(stat.S_IMODE(self.directory.stat().st_mode), 0o700)

    def test_refresh_replaces_only_stale_lock(self):
        self.directory.mkdir()
        self.lock.write_text("existing")
        with patch.object(agy_usage.subprocess, "Popen") as start:
            os.utime(self.lock, (NOW - 120, NOW - 120))
            maybe_refresh_agy(NOW)
            start.assert_not_called()
            self.assertEqual(self.lock.read_text(), "existing")
            os.utime(self.lock, (NOW - 121, NOW - 121))
            maybe_refresh_agy(NOW)
            start.assert_called_once()
            self.assertEqual(self.lock.read_text(), "")

    def test_spawn_failure_records_attempt_and_releases_lock(self):
        now = time.time()
        with patch.object(agy_usage.subprocess, "Popen", side_effect=OSError) as start:
            maybe_refresh_agy(now)
            maybe_refresh_agy(now + 1)
            start.assert_called_once()
        self.assertFalse(self.lock.exists())
        self.assertGreaterEqual(self.attempt.stat().st_mtime + MTIME_SLACK, now)
