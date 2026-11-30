#!/usr/bin/env python3
import json
import os
import subprocess
import sys
import tempfile
import time

sys.dont_write_bytecode = True

if __package__:
    from .claude_usage import claude_cache_path, parse_claude_quota
else:
    from claude_usage import claude_cache_path, parse_claude_quota


def _cached_quota(path):
    try:
        with path.open("rb") as stream:
            return parse_claude_quota(json.load(stream))
    except (OSError, ValueError, RuntimeError):
        return None


def _is_stale(quota, cached):
    # Several Claude Code sessions share this cache, and an idle one keeps reporting the
    # quota from its last API response. Usage only grows within a window, so a lower
    # percentage for the same window, or an earlier window, is older data.
    if cached is None:
        return False
    used_percentage, resets_at = quota
    cached_used, cached_resets = cached
    return resets_at < cached_resets or (resets_at == cached_resets and used_percentage < cached_used)


def cache_quota(payload):
    data = json.loads(payload)
    limits = data.get("rate_limits") if isinstance(data, dict) else None
    quota = parse_claude_quota(limits.get("five_hour")) if isinstance(limits, dict) else None
    if quota is None:
        return

    used_percentage, resets_at = quota
    path = claude_cache_path()
    if _is_stale(quota, _cached_quota(path)):
        return
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as stream:
            temporary_path = stream.name
            json.dump({
                "used_percentage": used_percentage,
                "resets_at": resets_at,
                "updated_at": int(time.time()),
            }, stream)
        os.replace(temporary_path, path)
        temporary_path = None
    finally:
        if temporary_path is not None:
            os.unlink(temporary_path)


def main():
    payload = sys.stdin.buffer.read()
    try:
        cache_quota(payload)
    except (OSError, ValueError, RuntimeError):
        # A failed cache update must not interrupt the status line.
        pass

    command = sys.argv[1:]
    if not command:
        return 0
    try:
        return subprocess.run(command, input=payload).returncode
    except FileNotFoundError:
        print(f"Status line command not found: {command[0]!r}", file=sys.stderr)
        return 127


if __name__ == "__main__":
    sys.exit(main())
