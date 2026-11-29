#!/usr/bin/env python3
import subprocess
import sys


def main(session, channel, toggle_script, owner_check):
    # An unattached control client outlives its owner session without affecting sizing.
    with subprocess.Popen(
        ["tmux", "-C", "wait-for", channel],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    ) as observer:
        for line in observer.stdout:
            if not (line.startswith("%begin ") or line == "%sessions-changed\n"):
                continue
            owner = subprocess.run(
                ["tmux", "run-shell", owner_check],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
            )
            if owner.returncode == 0 and not owner.stdout.strip():
                subprocess.run(["bash", toggle_script, session, "--cleanup"])
                subprocess.run(
                    ["tmux", "wait-for", "-S", channel], stderr=subprocess.DEVNULL
                )
                break


if __name__ == "__main__":
    main(*sys.argv[1:])
