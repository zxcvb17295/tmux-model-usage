#!/usr/bin/env bash
# Called from the status line via #(...). Returns cached output quickly and
# refreshes the cache in the background, so tmux never blocks on log parsing.
CURRENT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

opt() {
  local v
  v="$(tmux show-option -gqv "$1")"
  [ -n "$v" ] && echo "$v" || echo "$2"
}

ttl="$(opt @model_usage_cache_ttl 30)"
cache="${TMPDIR:-/tmp}/tmux-model-usage-$(id -u).cache"
lock="$cache.lock"

refresh() {
  local args=(
    --providers "$(opt @model_usage_providers 'claude,codex')"
    --period    "$(opt @model_usage_period today)"
    --max-models "$(opt @model_usage_max_models 3)"
    --icons     "$(opt @model_usage_icons 'claude=󰚩 ,codex= ')"
    --custom-cmd "$(opt @model_usage_custom_cmd '')"
  )
  [ "$(opt @model_usage_count_cache off)" = "on" ] && args+=(--count-cache)
  python3 "$CURRENT_DIR/usage.py" "${args[@]}" > "$cache.tmp" 2>/dev/null \
    && mv -f "$cache.tmp" "$cache"
}

now=$(date +%s)
mtime=$(stat -c %Y "$cache" 2>/dev/null || stat -f %m "$cache" 2>/dev/null || echo 0)

if [ ! -s "$cache" ]; then
  refresh
elif [ $((now - mtime)) -ge "$ttl" ] && mkdir "$lock" 2>/dev/null; then
  ( refresh; rmdir "$lock" ) >/dev/null 2>&1 &
fi

prefix="$(opt @model_usage_prefix '')"
suffix="$(opt @model_usage_suffix '')"
printf '%s%s%s' "$prefix" "$(cat "$cache" 2>/dev/null)" "$suffix"
