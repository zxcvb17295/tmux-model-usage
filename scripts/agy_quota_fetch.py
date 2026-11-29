#!/usr/bin/env python3
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from contextlib import suppress
from pathlib import Path

sys.dont_write_bytecode = True

if __package__:
    from .agy_usage import ATTEMPT_NAME, CACHE_NAME, LOCK_NAME, parse_agy_quota
else:
    from agy_usage import ATTEMPT_NAME, CACHE_NAME, LOCK_NAME, parse_agy_quota


def fetch_quota(directory, timeout=30):
    try:
        agy = os.environ.get("TMUX_MODEL_USAGE_AGY_BIN") or shutil.which("agy")
        if not agy:
            fallback = Path.home() / ".local" / "bin" / "agy"
            if not fallback.is_file():
                return
            agy = fallback
        result = subprocess.run(
            [str(Path(agy).absolute()), "-p", "/quota", "--output-format", "json"],
            cwd=directory, timeout=timeout, check=True,
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        )
        quota = parse_agy_quota(json.loads(result.stdout))
        if quota is None:
            return
        remaining, resets_at = quota
        temporary_path = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", dir=directory, delete=False) as stream:
                temporary_path = Path(stream.name)
                json.dump({
                    "remaining_fraction": remaining,
                    "resets_at": resets_at,
                    "fetched_at": time.time(),
                }, stream)
            os.replace(temporary_path, directory / CACHE_NAME)
            temporary_path = None
        finally:
            if temporary_path is not None:
                temporary_path.unlink()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        pass
    finally:
        try:
            (directory / ATTEMPT_NAME).touch(mode=0o600)
        finally:
            with suppress(FileNotFoundError):
                (directory / LOCK_NAME).unlink()


if __name__ == "__main__":
    fetch_quota(Path(sys.argv[1]))
