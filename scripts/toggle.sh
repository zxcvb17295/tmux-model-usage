#!/usr/bin/env bash
set -e

CURRENT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
script="$CURRENT_DIR/toggle.sh"
hook=@model_usage_watch

# Both run-shell callers expand tmux formats before invoking the shell.
script="${script//#/##}"
shell_quote="'\\''"
printf -v quoted_script "'%s'" "${script//\'/$shell_quote}"
command="bash $quoted_script #{q:session_id} --toggle #{q:client_name}"

if [ "${1:-}" = --bind ]; then
  key="$(tmux show-option -gqv @model_usage_key)"
  tmux bind-key -- "${key:-N}" run-shell -b "$command"
  exit
fi

session="${1:?expected a tmux session ID}"
mode="${2:-}"
previous=
client=
if [ "$mode" = --sync ]; then
  previous="${3:-}"
else
  client="${3:-}"
fi
owner_filter="#{==:#{@model_usage_owner},$session}"
# run-shell expands the format without dispatching an after-command hook.
owner_check="printf '%s' '#{S:#{?#{==:#{session_id},$session},1,}}'"
lock="model-usage-$session"
observer_option=@model_usage_observer

# A linked window is visited once per session. Only numeric tmux metadata is printed.
remove_owned_panes() {
  local selection="$1" owned pane window linked count seen=" "
  local row="#{?$owner_filter,#{pane_id} #{window_id} #{window_linked} #{window_panes}\\n,}"
  local panes="#{P:$row,$row}"
  owned="$(tmux run-shell "printf '%b' '#{S:#{W:$panes,$panes}}'")"
  while read -r pane window linked count; do
    [[ -n "$pane" && "$seen" != *" $pane "* ]] || continue
    seen="$seen$pane "
    if [[ "$selection" = all || "$linked" = 1 || "$count" = 1 || $'\n'"$windows"$'\n' != *$'\n'"$window"$'\n'* ]]; then
      tmux kill-pane -t "$pane" 2>/dev/null || true
    else
      # A floating pane keeps its offset when the window resizes; pin it back to the corner.
      tmux move-pane -t "$pane" -P top-right 2>/dev/null || true
    fi
  done <<< "$owned"
}

if [ "$mode" = --watch ]; then
  exec python3 "$CURRENT_DIR/watch.py" "$session" "$3" "$CURRENT_DIR/toggle.sh" "$owner_check"
fi
if [ "$mode" = --cleanup ]; then
  remove_owned_panes all
  exit
fi

# The key binding and the monitor run as separate tmux jobs.
tmux wait-for -L "$lock"
trap 'tmux wait-for -U "$lock"' EXIT

close_dashboard() {
  local observer owner_present
  if ! owner_present="$(tmux run-shell "$owner_check" 2>/dev/null)" || [ "$owner_present" != 1 ]; then
    remove_owned_panes all
    return
  fi
  observer="$(tmux show-option -qv -t "$session" "$observer_option")"
  tmux set-option -qu -t "$session" @model_usage_on
  tmux set-hook -u -t "$session" -B "$hook"
  tmux set-option -qu -t "$session" "$hook"
  if [ -n "$observer" ]; then
    tmux set-option -qu -t "$session" "$observer_option"
    tmux wait-for -S "$observer"
  fi
  remove_owned_panes all
}

# One line from the snapshot below: window ID, size, linked flag, and "n" plus one "x" per dashboard.
open_window() {
  local window window_width window_height linked existing pane
  read -r window window_width window_height linked existing <<< "$1" || return 0
  local target="$session:$window"
  if [[ "$linked" = 1 || "$existing" != n || " $previous " == *" $window="* ]] ||
    [ "$window_width" -lt "$width" ] || [ "$window_height" -lt "$height" ]; then
    return 0
  fi

  # Focus never stays on the dashboard. Once it is the last pane, close it instead:
  # last-pane would fail with "no last pane" when the work pane exits.
  pane="$(tmux new-pane -dA -B none -x "$width" -y "$height" \
    -X "$((window_width - width))" -Y 0 -t "$target" -P -F '#{pane_id}' \
    -e PYTHONIOENCODING=utf-8 python3 "$CURRENT_DIR/render.py" --refresh "$refresh" --rows "$rows")" || return 1
  if ! tmux select-pane -d -t "$pane" ';' \
    set-hook -p -t "$pane" window-pane-changed \
      "if-shell -F -t '$pane' '#{==:#{window_panes},1}' \"kill-pane -t '$pane'\" \"last-pane -Z -t '$pane'\"" ';' \
    set-option -p -t "$pane" @model_usage_owner "$session" ';' \
    set-option -p -t "$pane" @model_usage 1; then
    tmux kill-pane -t "$pane"
    return 1
  fi
}

# Read the switch, refresh interval, rows and windows in one run-shell format expansion:
# unlike show-option, list-windows, display-message and list-panes, it fires no after-* hook.
# Formats resolve @options like show-option -A; only validated values reach the shell.
dashboard_marks='#{P:#{?#{==:#{@model_usage},1},x,},#{?#{==:#{@model_usage},1},x,}}'
window_row="#{window_id} #{window_width} #{window_height} #{window_linked} n$dashboard_marks\\n"
session_row="#{?#{==:#{session_id},$session},#{?#{==:#{@model_usage_on},1},1,0} #{?#{m/r:^0*[1-9][0-9]*$,#{@model_usage_refresh}},#{@model_usage_refresh},15} #{?#{m/r:^[a-z ]*$,#{@model_usage_rows}},#{@model_usage_rows},}\\n#{W:$window_row,$window_row},}"
snapshot="$(tmux run-shell "printf '%b' '#{S:$session_row,$session_row}'")"
{
  read -r on refresh rows && [ -n "$on" ] || exit 0
  window_rows="$(cat)"
} <<< "$snapshot"
if [ "$mode" = --sync ]; then
  [ "$on" = 1 ] || exit 0
elif [ "$on" = 1 ]; then
  close_dashboard
  exit
fi

size="$(python3 "$CURRENT_DIR/render.py" --size --rows "$rows")"
read -r width height <<< "$size"

# A work pane may disappear in the same sample that first sees its dashboard.
# The size makes a resize trigger a sync, which moves the dashboard back to the corner.
window_state='#{window_id}=#{window_linked}/#{&&:#{==:#{window_panes},1},#{==:#{@model_usage},1}}/#{window_width}x#{window_height} '
topology="#{W:$window_state,$window_state}"
if [ "$mode" != --sync ]; then
  initial_windows="$(tmux display-message -p -t "$session" "$topology")"
fi
windows="$(cut -d ' ' -f 1 <<< "$window_rows")"
if [ "$mode" = --sync ]; then
  remove_owned_panes stale
fi
while read -r row; do
  [ -n "$row" ] || continue
  if ! open_window "$row"; then
    [ "$mode" = --sync ] || close_dashboard
    exit 1
  fi
done <<< "$window_rows"
[ "$mode" != --sync ] || exit 0
if [ -z "$(tmux list-panes -s -t "$session" -f "$owner_filter" -F '#{pane_id}')" ]; then
  message='Model usage: no dashboard opened. Windows are shared or too small.'
  if [ -n "$client" ]; then
    tmux display-message -c "$client" -t "$session" "$message"
  else
    printf '%s\n' "$message" >&2
  fi
  exit
fi

# Monitor windows in this session without shadowing its inherited hooks.
# A delayed scan covers changes before tmux takes its first monitor sample.
# Monitor commands expand formats before parsing, and run-shell expands them again.
command="bash $quoted_script '$session' --sync"
initial_sync="$command '$initial_windows'"
observer="model-usage-observer-$session-$$"
observe="bash $quoted_script '$session' --watch '$observer'"
command="${command//#/##}"
command="${command//\\/\\\\}"
command="${command//\"/\\\"}"
command="${command//\$/\\\$}"
if ! tmux set-hook -t "$session" -B "$hook::$topology" \
  "run-shell -b \"$command '#{hook_last}'\"" ';' \
  set-option -t "$session" @model_usage_on 1 ';' \
  set-option -t "$session" "$observer_option" "$observer" ';' \
  run-shell -b -t "$session" "$observe" ';' \
  run-shell -b -d 1.1 -t "$session" "$initial_sync"; then
  close_dashboard
  exit 1
fi
