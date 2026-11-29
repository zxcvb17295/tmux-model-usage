#!/usr/bin/env python3
import argparse
import math
import sys
import time


DEMO = (
    ("claude", 68, 72 * 60),
    ("codex", 18, 220 * 60),
    ("agy", None, None),
)
BAR_WIDTH = 8


def progress_bar(percent):
    filled = math.ceil(min(100, max(0, percent)) * BAR_WIDTH / 100)
    return "▓" * filled + "░" * (BAR_WIDTH - filled)


def format_time(seconds):
    hours, minutes = divmod(max(0, seconds) // 60, 60)
    if hours >= 24:
        days, hours = divmod(hours, 24)
        return f"{days}d{hours}h"
    if hours:
        return f"{hours}h{minutes:02d}m"
    return f"{minutes}m"


def format_line(name, percent, seconds, name_width):
    label = f"{name:<{name_width}}"
    if percent is None or seconds is None:
        return f"{label} --"
    rounded_percent = math.floor(percent + 0.5)
    return f"{label} {progress_bar(percent)} {rounded_percent}% {format_time(seconds)}"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--demo", action="store_true", required=True)
    parser.add_argument("--size", action="store_true")
    parser.add_argument("--refresh", type=int, default=15)
    args = parser.parse_args()
    if args.refresh <= 0:
        parser.error("--refresh must be positive")

    name_width = max(len(name) for name, _, _ in DEMO)
    lines = [format_line(name, percent, seconds, name_width) for name, percent, seconds in DEMO]
    width = max(map(len, lines))
    border = "─" * width
    box = [f"╭{border}╮", *(f"│{line:<{width}}│" for line in lines), f"╰{border}╯"]
    if args.size:
        print(width + 2, len(box))
        return

    frame = "\x1b[2J\x1b[H" + "\n".join(box)
    while True:
        sys.stdout.write(frame)
        sys.stdout.flush()
        time.sleep(args.refresh)


if __name__ == "__main__":
    main()
