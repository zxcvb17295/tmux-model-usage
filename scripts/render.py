#!/usr/bin/env python3
import argparse
import math
import os
import select
import subprocess
import sys
import time

# Keep the plugin directory free of bytecode when tmux launches this script.
sys.dont_write_bytecode = True

if __package__:
    from .agy_usage import maybe_refresh_agy, read_agy_primary
    from .claude_usage import read_claude
    from .codex_usage import read_codex_primary
else:
    from agy_usage import maybe_refresh_agy, read_agy_primary
    from claude_usage import read_claude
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
        # The time column holds five characters, so ten days or more drop the hours.
        return f"{days}d" if days >= 10 else f"{days}d{hours}h"
    if hours:
        return f"{hours}h{minutes:02d}m"
    return f"{minutes}m"


def format_money(amount):
    # Five columns, the width of the percent column: $9.99, $29.2, $292, $1.2k.
    if amount < 9.995:
        return f"${amount:.2f}"
    if amount < 99.95:
        return f"${amount:.1f}"
    if amount < 999.5:
        return f"${amount:.0f}"
    return f"${amount / 1000:.1f}k" if amount < 9950 else f"${amount / 1000:.0f}k"


def format_line(name, percent, seconds, name_width, amount=None):
    label = f"{name:<{name_width}}"
    if percent is None:
        return f"{label} --"
    if amount is not None:
        value = format_money(amount)
    else:
        rounded_percent = percent if isinstance(percent, int) else math.floor(percent + 0.5)
        value = f"{rounded_percent}%"
    # Fixed-width columns keep every row aligned: percent or spend right-aligned in 5, time in 5.
    line = f"{label} {progress_bar(percent)} {value:>5}"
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
        percent, seconds, *amount = usage.get(name) or (None, None)
        line = format_line(name, percent, seconds, NAME_WIDTH, *amount)
        line = f"{line:<{CONTENT_WIDTH}.{CONTENT_WIDTH}}"
        if color:
            line = colorize_line(name, percent, line)
        rows.append(edge("│") + line + edge("│"))
    return "\x1b[2J\x1b[H" + "\n".join([edge(f"╭{border}╮"), *rows, edge(f"╰{border}╯")])


# The alternate screen keeps redraws out of the scrollback. Mouse reporting hands wheel and
# drag events to this process, so tmux does not enter copy mode and scroll the box.
TERMINAL_SETUP = "[?1049h[?1000h"
TERMINAL_RESET = "[?1000l[?1049l"


# run-shell expands the format without firing an after-* hook, and only "api" or "sub"
# ever reaches the shell.
CLAUDE_OPTION = ("printf '%s' '#{?#{||:#{==:#{@model_usage_claude},api},#{==:#{@model_usage_claude},sub}},"
                 "#{@model_usage_claude},}'")


def read_claude_option():
    try:
        result = subprocess.run(["tmux", "run-shell", CLAUDE_OPTION], stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, timeout=2)
    except (OSError, subprocess.SubprocessError):
        return None
    account = result.stdout.strip()
    return account if account in ("api", "sub") else None


def quiet_input():
    # Mouse reports arrive on stdin; turning echo off keeps them from being drawn.
    try:
        import termios
        import tty
    except ImportError:
        return None, None
    try:
        fd = sys.stdin.fileno()
        saved = termios.tcgetattr(fd)
        tty.setcbreak(fd)
    except (OSError, ValueError, termios.error):
        return None, None
    return fd, lambda: termios.tcsetattr(fd, termios.TCSADRAIN, saved)


def wait(seconds, fd):
    # Sleep while discarding input, so unread mouse reports do not pile up.
    deadline = time.monotonic() + seconds
    while fd is not None:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return fd
        if select.select([fd], [], [], remaining)[0] and not os.read(fd, 4096):
            fd = None
    time.sleep(max(0, deadline - time.monotonic()))
    return None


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
    fd, restore = quiet_input()
    sys.stdout.write(TERMINAL_SETUP)
    try:
        while True:
            now = int(time.time())
            maybe_refresh_agy(now)
            usage = {
                "claude": read_claude(now, read_claude_option()),
                "codex": read_codex_primary(None, now, files_without_primary=files_without_primary),
                "agy": read_agy_primary(now),
            }
            sys.stdout.write(render_frame(usage, color=color))
            sys.stdout.flush()
            fd = wait(args.refresh, fd)
    finally:
        sys.stdout.write(TERMINAL_RESET)
        sys.stdout.flush()
        if restore:
            restore()


if __name__ == "__main__":
    main()
