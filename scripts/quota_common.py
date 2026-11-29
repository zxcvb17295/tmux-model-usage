import math
import os
from pathlib import Path


def quota_cache_dir():
    override = os.environ.get("TMUX_MODEL_USAGE_CACHE_DIR")
    if override:
        return Path(override)
    xdg_cache = os.environ.get("XDG_CACHE_HOME")
    cache_home = Path(xdg_cache) if xdg_cache else Path.home() / ".cache"
    return cache_home / "tmux-model-usage"


def is_number(value):
    return type(value) is int or (type(value) is float and math.isfinite(value))
