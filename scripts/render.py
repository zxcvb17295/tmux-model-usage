#!/usr/bin/env python3
import argparse
import math
import sys
import time

# Keep the plugin directory free of bytecode when tmux launches this script.
sys.dont_write_bytecode = True

if __package__:
    from .agy_usage import maybe_refresh_agy, read_agy_primary
    from .claude_usage import read_claude_primary
    from .codex_usage import read_codex_primary
else:
    from agy_usage import maybe_refresh_agy, read_agy_primary
    from claude_usage import read_claude_primary
    from codex_usage import read_codex_primary


NAMES = ("claude", "codex", "agy")
BAR_WIDTH = 10
NAME_WIDTH = max(map(len, NAMES))


def progress_bar(percent):
    filled = math.ceil(min(100, max(0, percent)) * BAR_WIDTH / 100)
    return "█" * filled + "░" * (BAR_WIDTH - filled)


def format_time(seconds):
    hours, minutes = divmod(max(0, int(seconds)) // 60, 60)
    if hours >= 24:
        days, hours = divmod(hours, 24)
        return f"{days}d{hours}h"
    if hours:
        return f"{hours}h{minutes:02d}m"
    return f"{minutes}m"


def format_line(name, percent, seconds, name_width):
    label = f"{name:<{name_width}}"
    if percent is None:
        return f"{label} --"
    rounded_percent = percent if isinstance(percent, int) else math.floor(percent + 0.5)
    line = f"{label} {progress_bar(percent)} {rounded_percent}%"
    if seconds is not None:
        line += f" {format_time(seconds)}"
    return line


CONTENT_WIDTH = len(format_line(max(NAMES, key=len), 100, 4 * 3600 + 59 * 60, NAME_WIDTH))


def render_frame(usage):
    border = "─" * CONTENT_WIDTH
    rows = []
    for name in NAMES:
        percent, seconds = usage.get(name) or (None, None)
        line = format_line(name, percent, seconds, NAME_WIDTH)
        rows.append(f"│{line:<{CONTENT_WIDTH}.{CONTENT_WIDTH}}│")
    return "\x1b[2J\x1b[H" + "\n".join([f"╭{border}╮", *rows, f"╰{border}╯"])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--size", action="store_true")
    parser.add_argument("--refresh", type=int, default=15)
    args = parser.parse_args()
    if args.refresh <= 0:
        parser.error("--refresh must be positive")

    if args.size:
        print(CONTENT_WIDTH + 2, len(NAMES) + 2)
        return

    files_without_primary = set()
    while True:
        now = int(time.time())
        maybe_refresh_agy(now)
        usage = {
            "claude": read_claude_primary(now),
            "codex": read_codex_primary(None, now, files_without_primary=files_without_primary),
            "agy": read_agy_primary(now),
        }
        sys.stdout.write(render_frame(usage))
        sys.stdout.flush()
        time.sleep(args.refresh)


if __name__ == "__main__":
    main()
