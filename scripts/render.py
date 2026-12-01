#!/usr/bin/env python3
import argparse
import math
import os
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
# 256-color provider labels: Claude orange, Codex teal, Antigravity blue.
NAME_COLORS = {"claude": "1;38;5;209", "codex": "1;38;5;79", "agy": "1;38;5;75"}
DIM = "90"
BAR_WIDTH = 10
NAME_WIDTH = max(map(len, NAMES))


def progress_bar(percent):
    # Fill from the displayed (rounded) percent so "0%" never shows a block.
    percent = percent if isinstance(percent, int) else math.floor(percent + 0.5)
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
    # Fixed-width columns keep the countdowns aligned: percent right-aligned in 4, time in 5.
    line = f"{label} {progress_bar(percent)} {f'{rounded_percent}%':>4}"
    if seconds is not None:
        line += f" {format_time(seconds):>5}"
    return line


CONTENT_WIDTH = len(format_line(max(NAMES, key=len), 100, 4 * 3600 + 59 * 60, NAME_WIDTH))


def paint(code, text):
    return f"\x1b[{code}m{text}\x1b[0m" if text else ""


def level_color(percent):
    if percent >= 85:
        return "31"
    if percent >= 60:
        return "33"
    return "32"


def colorize_line(name, percent, line):
    # line is already padded or cut to the box width; color its parts without changing that width.
    label, rest = line[:NAME_WIDTH], line[NAME_WIDTH:]
    if percent is None:
        return paint(NAME_COLORS[name], label) + paint(DIM, rest)
    level = level_color(percent)
    filled = rest.lstrip(" ").split("░", 1)[0].split(" ", 1)[0]
    head = rest[:len(rest) - len(rest.lstrip(" "))]
    body = rest[len(head) + len(filled):]
    empty = body[:len(body) - len(body.lstrip("░"))]
    tail = body[len(empty):]
    pct, _, after = tail.lstrip(" ").partition(" ")
    gap = tail[:len(tail) - len(tail.lstrip(" "))]
    return (paint(NAME_COLORS[name], label) + head + paint(level, filled) + paint(DIM, empty)
            + gap + paint("1;" + level, pct) + (" " + paint(DIM, after) if _ else ""))


def render_frame(usage, color=False):
    border = "─" * CONTENT_WIDTH
    edge = (lambda text: paint(DIM, text)) if color else (lambda text: text)
    rows = []
    for name in NAMES:
        percent, seconds = usage.get(name) or (None, None)
        line = format_line(name, percent, seconds, NAME_WIDTH)
        line = f"{line:<{CONTENT_WIDTH}.{CONTENT_WIDTH}}"
        if color:
            line = colorize_line(name, percent, line)
        rows.append(edge("│") + line + edge("│"))
    return "\x1b[2J\x1b[H" + "\n".join([edge(f"╭{border}╮"), *rows, edge(f"╰{border}╯")])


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

    color = not os.environ.get("NO_COLOR")
    files_without_primary = set()
    while True:
        now = int(time.time())
        maybe_refresh_agy(now)
        usage = {
            "claude": read_claude_primary(now),
            "codex": read_codex_primary(None, now, files_without_primary=files_without_primary),
            "agy": read_agy_primary(now),
        }
        sys.stdout.write(render_frame(usage, color=color))
        sys.stdout.flush()
        time.sleep(args.refresh)


if __name__ == "__main__":
    main()
