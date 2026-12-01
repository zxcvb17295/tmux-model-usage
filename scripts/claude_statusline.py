#!/usr/bin/env python3
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from datetime import datetime

sys.dont_write_bytecode = True

if __package__:
    from .claude_usage import claude_cache_path, claude_spend_path, parse_claude_quota
    from .quota_common import is_number
else:
    from claude_usage import claude_cache_path, claude_spend_path, parse_claude_quota
    from quota_common import is_number

# /key/info is a LiteLLM proxy endpoint; query it at most once a minute, from any session.
SPEND_INTERVAL = 60
SPEND_TIMEOUT = 3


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
    _write_json(path, {
        "used_percentage": used_percentage,
        "resets_at": resets_at,
        "updated_at": int(time.time()),
    })


def _write_json(path, data):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as stream:
            temporary_path = stream.name
            json.dump(data, stream)
        os.replace(temporary_path, path)
        temporary_path = None
    finally:
        if temporary_path is not None:
            os.unlink(temporary_path)


def _reset_time(value):
    try:
        return int(datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp())
    except (AttributeError, ValueError):
        return None


def fetch_key_spend(base_url, token):
    request = urllib.request.Request(
        base_url.rstrip("/") + "/key/info", headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(request, timeout=SPEND_TIMEOUT) as response:
        data = json.load(response)
    info = data.get("info") if isinstance(data, dict) else None
    if not isinstance(info, dict) or not is_number(info.get("spend")):
        return None
    max_budget = info.get("max_budget")
    return {
        "spend": info["spend"],
        "max_budget": max_budget if is_number(max_budget) else None,
        "resets_at": _reset_time(info.get("budget_reset_at")),
    }


def cache_spend(payload, now=None):
    # Only API-billed sessions: a subscription reports rate_limits, and the default
    # Anthropic endpoint has no /key/info. The token is sent only to the configured proxy.
    data = json.loads(payload)
    if not isinstance(data, dict) or data.get("rate_limits"):
        return
    base_url = os.environ.get("ANTHROPIC_BASE_URL")
    token = os.environ.get("ANTHROPIC_AUTH_TOKEN") or os.environ.get("ANTHROPIC_API_KEY")
    if not base_url or not token:
        return
    now = time.time() if now is None else now
    path = claude_spend_path()
    attempt = path.with_name("claude_spend.attempt")
    try:
        if now - attempt.stat().st_mtime < SPEND_INTERVAL:
            return
    except OSError:
        pass
    attempt.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    attempt.touch()
    os.utime(attempt, (now, now))
    spend = fetch_key_spend(base_url, token)
    if spend is not None:
        _write_json(path, {**spend, "updated_at": int(now)})


def main():
    payload = sys.stdin.buffer.read()
    # A failed cache update must not interrupt the status line.
    for update in (cache_quota, cache_spend):
        try:
            update(payload)
        except (OSError, ValueError, RuntimeError):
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
