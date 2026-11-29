import json
from pathlib import Path

if __package__:
    from .quota_common import is_number, quota_cache_dir
else:
    from quota_common import is_number, quota_cache_dir


def claude_cache_path():
    return quota_cache_dir() / "claude.json"


def parse_claude_quota(data):
    if isinstance(data, dict):
        used_percentage = data.get("used_percentage")
        resets_at = data.get("resets_at")
        if is_number(used_percentage) and is_number(resets_at):
            return used_percentage, resets_at
    return None


def read_claude_primary(now, cache_path=None):
    try:
        path = claude_cache_path() if cache_path is None else Path(cache_path)
        with path.open("rb") as stream:
            quota = parse_claude_quota(json.load(stream))
    except (OSError, ValueError, RuntimeError):
        return None

    if quota is None:
        return None
    used_percentage, resets_at = quota
    if resets_at <= now:
        return 0, None
    return used_percentage, resets_at - now
