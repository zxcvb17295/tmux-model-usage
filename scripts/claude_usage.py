import json
import os
from pathlib import Path

if __package__:
    from .quota_common import is_number
else:
    from quota_common import is_number


def claude_cache_path():
    override = os.environ.get("TMUX_MODEL_USAGE_CACHE_DIR")
    if override:
        return Path(override) / "claude.json"
    xdg_cache = os.environ.get("XDG_CACHE_HOME")
    cache_home = Path(xdg_cache) if xdg_cache else Path.home() / ".cache"
    return cache_home / "tmux-model-usage" / "claude.json"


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
