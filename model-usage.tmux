#!/usr/bin/env bash
# tmux-model-usage: show AI model token usage in a fixed place on the status
# bar. Everything is set with -g (global), so it stays put across every
# session and window.
CURRENT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SCRIPT="$CURRENT_DIR/scripts/usage.sh"
chmod +x "$SCRIPT" "$CURRENT_DIR/scripts/usage.py" 2>/dev/null

opt() {
  local v
  v="$(tmux show-option -gqv "$1")"
  [ -n "$v" ] && echo "$v" || echo "$2"
}

INTERP="#($SCRIPT)"
position="$(opt @model_usage_position line)"   # line | right | left | manual
align="$(opt @model_usage_align right)"         # for position=line: left|centre|right
style="$(opt @model_usage_style 'fg=colour245')"
line="$(opt @model_usage_line 1)"               # which status line (1 = second)

# 1) Anything placed manually with #{model_usage} works in every position.
for o in status-left status-right "status-format[0]" "status-format[1]" "status-format[2]"; do
  cur="$(tmux show-option -gqv "$o")"
  case "$cur" in
    *'#{model_usage}'*) tmux set-option -gq "$o" "${cur//\#\{model_usage\}/$INTERP}" ;;
  esac
done

case "$position" in
  right)
    cur="$(tmux show-option -gqv status-right)"
    case "$cur" in *"$SCRIPT"*) ;; *)
      tmux set-option -gq status-right "#[$style]$INTERP#[default] $cur"
      tmux set-option -gq status-right-length "$(opt @model_usage_length 120)" ;;
    esac ;;
  left)
    cur="$(tmux show-option -gqv status-left)"
    case "$cur" in *"$SCRIPT"*) ;; *)
      tmux set-option -gq status-left "$cur#[$style]$INTERP#[default] "
      tmux set-option -gq status-left-length "$(opt @model_usage_length 120)" ;;
    esac ;;
  line)
    # A dedicated status line that is independent of the window list.
    need=$((line + 1))
    curlines="$(tmux show-option -gqv status)"
    [ "$curlines" = "on" ] && curlines=1
    if [ "${curlines:-1}" -lt "$need" ] 2>/dev/null; then
      tmux set-option -gq status "$need"
    fi
    tmux set-option -gq "status-format[$line]" "#[align=$align,$style]$INTERP"
    ;;
  manual) ;;
esac

# Refresh often enough for the cache to roll over (the script itself is cached).
interval="$(tmux show-option -gqv status-interval)"
want="$(opt @model_usage_interval 15)"
if [ -z "$interval" ] || [ "$interval" -eq 0 ] || [ "$interval" -gt "$want" ]; then
  tmux set-option -gq status-interval "$want"
fi
