import fcntl
import json
import os
import subprocess
import sys
from contextlib import suppress
from datetime import datetime
from pathlib import Path

if __package__:
    from .quota_common import is_number, quota_cache_dir
else:
    from quota_common import is_number, quota_cache_dir


CACHE_NAME = "agy.json"
ATTEMPT_NAME = "agy.attempt"
LOCK_NAME = "agy.lock"
REFRESH_INTERVAL = 60
STALE_LOCK_AGE = 120
FETCH_SCRIPT = Path(__file__).with_name("agy_quota_fetch.py").resolve()
_fetch_process = None


def parse_agy_quota(payload):
    value = payload
    for key in ("command", "data", "groups"):
        if not isinstance(value, dict):
            return None
        value = value.get(key)
    if not isinstance(value, list):
        return None
    for group in value:
        if not isinstance(group, dict) or group.get("name") != "Gemini Models":
            continue
        buckets = group.get("buckets")
        if not isinstance(buckets, list):
            return None
        for bucket in buckets:
            if not isinstance(bucket, dict) or bucket.get("id") != "gemini-5h" or bucket.get("window") != "5h":
                continue
            remaining = bucket.get("remaining_fraction")
            reset_time = bucket.get("reset_time")
            if not is_number(remaining) or not isinstance(reset_time, str):
                return None
            try:
                iso_time = reset_time[:-1] + "+00:00" if reset_time.endswith("Z") else reset_time
                reset = datetime.fromisoformat(iso_time)
                if reset.tzinfo is not None:
                    return remaining, reset.timestamp()
                return None
            except (OSError, OverflowError, ValueError):
                return None
    return None


def _read_cache(path):
    try:
        with path.open("rb") as stream:
            data = json.load(stream)
    except (OSError, ValueError, RuntimeError):
        return None
    if isinstance(data, dict):
        quota = tuple(data.get(key) for key in ("remaining_fraction", "resets_at", "fetched_at"))
        if all(is_number(value) for value in quota):
            return quota
    return None


def read_agy_primary(now, cache_path=None):
    try:
        path = quota_cache_dir() / CACHE_NAME if cache_path is None else Path(cache_path)
        quota = _read_cache(path)
    except (OSError, ValueError, RuntimeError):
        return None
    if quota is None:
        return None
    remaining, resets_at, _ = quota
    if remaining >= 1 or resets_at <= now:
        return 0, None
    return min(100, max(0, (1 - remaining) * 100)), resets_at - now


def _mtime(path):
    try:
        return path.stat().st_mtime
    except FileNotFoundError:
        return float("-inf")


def _refresh_due(directory, now):
    quota = _read_cache(directory / CACHE_NAME)
    fetched_at = quota[2] if quota is not None else float("-inf")
    attempted_at = _mtime(directory / ATTEMPT_NAME)
    return max(fetched_at, attempted_at) < now - REFRESH_INTERVAL


def maybe_refresh_agy(now):
    global _fetch_process
    try:
        if _fetch_process is not None:
            if _fetch_process.poll() is None:
                return
            _fetch_process = None

        directory = quota_cache_dir().absolute()
        if not _refresh_due(directory, now):
            return
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        lock = directory / LOCK_NAME
        directory_fd = os.open(directory, os.O_RDONLY)
        try:
            # Serialize stale-lock removal and acquisition across renderers.
            fcntl.flock(directory_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            lock_time = _mtime(lock)
            if lock_time >= now - STALE_LOCK_AGE:
                return
            if lock_time != float("-inf"):
                with suppress(FileNotFoundError):
                    lock.unlink()
            if not _refresh_due(directory, now):
                return
            os.close(os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
            try:
                _fetch_process = subprocess.Popen(
                    [sys.executable, str(FETCH_SCRIPT), str(directory)],
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
            except (OSError, ValueError, RuntimeError):
                try:
                    (directory / ATTEMPT_NAME).touch(mode=0o600)
                finally:
                    lock.unlink()
        finally:
            os.close(directory_fd)
    except (OSError, ValueError, RuntimeError):
        # Cache and process failures must leave the dashboard running.
        pass
