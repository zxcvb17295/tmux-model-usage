import json
import os
from pathlib import Path

if __package__:
    from .quota_common import is_number, quota_cache_dir
else:
    from quota_common import is_number, quota_cache_dir


def claude_cache_path():
    return quota_cache_dir() / "claude.json"


def claude_spend_path():
    return quota_cache_dir() / "claude_spend.json"


def _read_json(path):
    try:
        with Path(path).open("rb") as stream:
            data = json.load(stream)
    except (OSError, ValueError, RuntimeError):
        return None
    return data if isinstance(data, dict) else None


def parse_claude_spend(data):
    # API-billed sessions: spend so far, the budget it counts against, and when the budget resets.
    if not isinstance(data, dict) or not is_number(data.get("spend")):
        return None
    max_budget = data.get("max_budget")
    resets_at = data.get("resets_at")
    return (data["spend"],
            max_budget if is_number(max_budget) and max_budget > 0 else None,
            resets_at if is_number(resets_at) else None)


def read_claude_spend(now, cache_path=None):
    """Return (percent of budget, seconds until reset, spend), or None without spend data."""
    spend = parse_claude_spend(_read_json(claude_spend_path() if cache_path is None else cache_path))
    if spend is None:
        return None
    amount, max_budget, resets_at = spend
    percent = amount * 100 / max_budget if max_budget else 0
    return percent, resets_at - now if resets_at and resets_at > now else None, amount


def claude_active_account():
    # A file naming the account new sessions use, "api" or "sub" (for example the one an
    # account switcher writes). Sessions of both kinds can run at once, so it settles the row.
    path = os.environ.get("TMUX_MODEL_USAGE_CLAUDE_ACTIVE")
    if not path:
        return None
    try:
        account = Path(path).expanduser().read_text(encoding="utf-8").strip()
    except (OSError, ValueError):
        return None
    return account if account in ("api", "sub") else None


def read_claude(now):
    account = claude_active_account()
    if account == "api":
        return read_claude_spend(now)
    if account == "sub":
        return read_claude_primary(now)
    # Otherwise whichever billing mode reported last wins: the subscription quota or the API spend.
    quota, spend = _read_json(claude_cache_path()), _read_json(claude_spend_path())
    updated = [data.get("updated_at") if data and is_number(data.get("updated_at")) else 0
               for data in (quota, spend)]
    if spend is not None and updated[1] >= updated[0]:
        usage = read_claude_spend(now)
        if usage is not None:
            return usage
    return read_claude_primary(now)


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
