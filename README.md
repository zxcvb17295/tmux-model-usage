# tmux-model-usage

tmux-model-usage shows the five-hour subscription usage for Claude Code, Codex, and Antigravity, plus Claude Code's spend through a LiteLLM proxy, in a floating pane at the top right of each eligible tmux window.

```text
╭──────────────────────────────╮
│litellm ██░░░░░░░░ $59.5   29d│
│claude  ███████░░░   68% 1h12m│
│codex   ██░░░░░░░░   18% 3h40m│
│agy     ████░░░░░░   40% 2h05m│
╰──────────────────────────────╯
```
![tmux-model-usage dashboard in the top-right corner of a tmux window](docs/screenshot.png)

## Requirements

- tmux 3.8 or later with floating-pane support (`new-pane`), Python 3 (`python3`), and Bash.
- Claude Code with a subscription that supplies five-hour quota data in the status line, such as Pro or Max.
- Codex CLI used at least once so it can write a session log with quota data.
- Antigravity CLI (`agy`) signed in with a Google account. With `GEMINI_API_KEY` authentication, the `agy` row shows `--` when no account quota is cached.

## Install

### TPM

Add this line to your tmux configuration before the TPM initialization line.

```tmux
set -g @plugin 'zxcvb17295/tmux-model-usage'
```

Reload the configuration and press `prefix + I` (uppercase I) to install.

### Manual

```sh
git clone https://github.com/zxcvb17295/tmux-model-usage.git
```

Add the following to your tmux configuration and reload it. Replace the example path with the location of your clone.

```tmux
run-shell "/path/to/tmux-model-usage/model-usage.tmux"
```

## Usage

Press `prefix + N` (uppercase N) to toggle the dashboard in the current session. While it is on, new windows get a pane automatically. Shared windows and windows smaller than the dashboard pane are skipped. The pane is 32 columns wide and two rows taller than the number of displayed rows (6 rows with the default four data rows).

## Data sources

### Claude Code

The included `scripts/claude_statusline.py` reads `rate_limits.five_hour` from Claude Code's status-line input and saves the used percentage and reset time to `claude.json` in the cache directory. The cache updates whenever Claude Code runs the command with valid quota data. The pane reads it on each redraw.

Set `statusLine.command` in `~/.claude/settings.json`. Merge the `statusLine` entry into your existing settings and replace the example plugin path with yours.

If you have no status-line command, use the adapter on its own.

```json
{
  "statusLine": {
    "type": "command",
    "command": "python3 \"/path/to/tmux-model-usage/scripts/claude_statusline.py\""
  }
}
```

If you already run a status-line program, prepend the adapter to that invocation. The adapter passes the original input to the program. This example uses `~/.claude/statusline.sh` as the existing program.

```json
{
  "statusLine": {
    "type": "command",
    "command": "python3 \"/path/to/tmux-model-usage/scripts/claude_statusline.py\" bash ~/.claude/statusline.sh"
  }
}
```

#### Windows Claude Code with tmux in WSL

If tmux runs in WSL but you start the Windows `claude.exe` from it, Claude Code reads the Windows settings file (`%USERPROFILE%\.claude\settings.json`, or `settings.json` in `CLAUDE_CONFIG_DIR`), not the one in WSL. Add the adapter to that file and run it through `wsl.exe` so that it writes `claude.json` to the WSL cache directory that tmux reads. Replace the example paths with yours.

```json
{
  "statusLine": {
    "type": "command",
    "command": "wsl.exe -e python3 //mnt/c/path/to/tmux-model-usage/scripts/claude_statusline.py"
  }
}
```

Write the WSL path with a leading `//`. On Windows, Claude Code can run the command through Git Bash, which rewrites an argument that starts with `/mnt/...` into a Windows path. Git Bash and cmd both pass `//mnt/...` unchanged, and Linux reads it as `/mnt/...`.

To keep an existing Windows status-line program, append it after the adapter. WSL can run Windows executables, so the adapter can start `powershell.exe` directly.

```json
{
  "statusLine": {
    "type": "command",
    "command": "wsl.exe -e python3 //mnt/c/path/to/tmux-model-usage/scripts/claude_statusline.py powershell.exe -NoProfile -ExecutionPolicy Bypass -File C:/path/to/statusline.ps1"
  }
}
```

Each status-line refresh starts `wsl.exe`, which adds a short delay.

#### API billing through a LiteLLM proxy

When Claude Code is billed per use through a [LiteLLM](https://github.com/BerriAI/litellm) proxy, the status line has no five-hour quota. In that case the adapter queries `GET /key/info` on `ANTHROPIC_BASE_URL` with the session's `ANTHROPIC_AUTH_TOKEN` (or `ANTHROPIC_API_KEY`) at most once every 60 seconds. It saves the key's spend, budget and budget reset time to `claude_spend.json`; the token is never written to disk. The `litellm` row shows the spend, a bar for the share of the budget used and the time until the budget resets:

```text
│litellm █░░░░░░░░░ $29.2   30d│
```

The `claude` row keeps showing the subscription's five-hour quota, so subscription and API sessions can run side by side. Without `ANTHROPIC_BASE_URL`, the adapter makes no query and the `litellm` row shows `--`.

The adapter reads these variables from the environment Claude Code gives the status-line command. With the `wsl.exe` setup above, add them to `WSLENV` so they reach WSL, for example `ANTHROPIC_BASE_URL:ANTHROPIC_AUTH_TOKEN` appended to your existing `WSLENV` value.

### Codex CLI

The pane reads local JSONL logs from `~/.codex/sessions` or `$CODEX_HOME/sessions` on each redraw. It checks the latest three date directories for a `rate_limits.primary` entry with a 300-minute window. Codex CLI updates the source data as it writes session logs.

### Antigravity CLI

While a pane is open and the `agy` row is shown, the plugin runs `agy -p /quota --output-format json` in the background at most once every 60 seconds. It reads the `gemini-5h` quota under Gemini Models, converts remaining capacity to used percentage, and shares the result through `agy.json` in the cache directory. The pane reads that cache on each redraw.

### Cache directory

The default is `${XDG_CACHE_HOME:-~/.cache}/tmux-model-usage`. Set `TMUX_MODEL_USAGE_CACHE_DIR` to override it. Use the same cache directory in the Claude Code and tmux environments so they can share `claude.json`.

## Display

- The percentage is the share **used**. Codex CLI's `/status` reports the share remaining.
- The last column shows the time until the quota resets.
- An expired reset time displays `0%` with no countdown. The unused Antigravity quota (100% remaining) also displays `0%` with no countdown. Claude Code and Codex entries with a future reset time keep their countdown even at `0%`.
- A provider with no usable data displays `--`.
- The `litellm` row shows the dollar spend in place of the percentage. Its bar is the share of the key's budget, or empty when the key has no budget.
- The bar and percentage turn green below 60%, yellow from 60%, and red from 85%. Set `NO_COLOR` in the tmux environment to draw the pane without colors.

## Options

| tmux option | Default | Values | Takes effect |
| --- | --- | --- | --- |
| `@model_usage_key` | `N` | Any tmux key name | When the plugin loads |
| `@model_usage_refresh` | `15` | Positive integer, in seconds | The next time the dashboard opens |
| `@model_usage_rows` | `litellm claude codex agy` | Space-separated row names: `litellm`, `claude`, `codex`, `agy` | The next time the dashboard opens |

Put the settings in `~/.tmux.conf` before the line that loads the plugin, then reload the configuration with `tmux source-file ~/.tmux.conf`. Set them globally with `set -g`.

### `@model_usage_key`

The key pressed after the tmux prefix to toggle the dashboard. The binding is created when the plugin loads, so set the option before loading it.

```tmux
set -g @model_usage_key 'U'   # prefix + U
```

### `@model_usage_refresh`

Seconds between redraws. A missing, zero or non-numeric value uses `15`. The interval is read when the dashboard opens, so toggle it off and on after a change.

```tmux
set -g @model_usage_refresh 30
```

### `@model_usage_rows`

Space-separated row names in display order. A value is required when setting the option; quote it because it contains spaces. The default is `litellm claude codex agy`; an unset or blank option uses all four rows. Unset the option to return to the default four rows. Unknown names are ignored, and duplicates appear only at their first position. If no valid names remain, or the value contains anything other than lowercase English letters and spaces (including uppercase letters, digits, quotes or tabs), all four default rows are used. Only displayed rows read their data sources; omitting `agy` also stops the dashboard from running `agy /quota`. The width stays at 32 columns, and the height is the number of displayed rows plus two. Toggle the dashboard off and on with `prefix + N` after a change.

```tmux
set -g @model_usage_rows 'claude codex'
set -g @model_usage_rows 'codex litellm claude'
set -gu @model_usage_rows   # back to the default four rows
```

### Environment variables

The tmux server starts the dashboard panes. Export the variables below before starting the server, or set them on a running server with `tmux set-environment -g VARIABLE VALUE` and reopen the dashboard. A session-level value takes precedence over the global value. If you set `TMUX_MODEL_USAGE_CACHE_DIR`, also export it with the same value in the environment that starts Claude Code.

| Variable | Default when unset | Description |
| --- | --- | --- |
| `TMUX_MODEL_USAGE_CACHE_DIR` | Cache directory described above | Overrides the Claude and Antigravity cache directory. |
| `TMUX_MODEL_USAGE_AGY_BIN` | `agy` on `PATH`, then `~/.local/bin/agy` | Sets the path to the Antigravity CLI executable. |
| `CODEX_HOME` | `~/.codex` | Codex home directory. The plugin reads its `sessions` subdirectory. |

## Privacy

The plugin reads no login credentials or Keychain entries. It reads Claude's status-line JSON from standard input, Codex's local session JSONL files, and quota JSON returned by the Antigravity CLI. It reads back the cached data from `claude.json`, `claude_spend.json` and `agy.json`. The plugin writes only in the cache directory, where it keeps those three files, temporary files for atomic updates, and `agy.attempt`, `agy.lock` and `claude_spend.attempt` for coordinating queries. The plugin initiates two network queries: Antigravity CLI's `/quota` command, and, for API-billed Claude Code sessions with `ANTHROPIC_BASE_URL` set, `GET /key/info` on that proxy with the session's own token.

## Troubleshooting

- If the `claude` row shows `--`, check that your subscription exposes the five-hour quota in the Claude Code status line. Check the configured adapter path, get a response in Claude Code, and verify that `claude.json` appears in the cache directory that tmux uses. If you run the Windows `claude.exe` from tmux in WSL, configure the Windows settings file as described in [Windows Claude Code with tmux in WSL](#windows-claude-code-with-tmux-in-wsl).
- If the `litellm` row shows `--`, check that `ANTHROPIC_BASE_URL` points at a LiteLLM proxy, that the token reaches the status-line command (see `WSLENV` above for WSL), and that `claude_spend.json` appears in the cache directory within a minute of a response.
- If the `codex` row shows `--`, use Codex CLI and check that tmux can read session logs from `~/.codex/sessions` or `$CODEX_HOME/sessions`. The logs need a primary quota entry with a five-hour window.
- If the `agy` row shows `--`, check that `agy` is available to tmux, or set `TMUX_MODEL_USAGE_AGY_BIN` to its executable path. Sign in with a Google account and verify that `agy -p /quota --output-format json` returns a `gemini-5h` bucket under Gemini Models. Allow time for the query and the next redraw.

## License

[MIT](LICENSE)
