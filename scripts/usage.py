#!/usr/bin/env python3
"""Summarise local AI model token usage for the tmux status line.

Providers:
  claude  - Claude Code logs: ~/.claude/projects/**/*.jsonl
            (also $CLAUDE_CONFIG_DIR/projects if set)
  codex   - OpenAI Codex CLI logs: ~/.codex/sessions/**/*.jsonl
  custom  - any shell command whose stdout is appended as-is
"""
import argparse
import datetime as dt
import glob
import json
import os
import re
import subprocess
import sys


def period_start(period):
    now = dt.datetime.now().astimezone()
    if period == "today":
        return now.replace(hour=0, minute=0, second=0, microsecond=0)
    if period == "week":
        d = now - dt.timedelta(days=now.weekday())
        return d.replace(hour=0, minute=0, second=0, microsecond=0)
    if period == "month":
        return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    m = re.fullmatch(r"(\d+)([hd])", period)
    if m:
        n, unit = int(m.group(1)), m.group(2)
        return now - (dt.timedelta(hours=n) if unit == "h" else dt.timedelta(days=n))
    raise SystemExit(f"unknown period: {period}")


def parse_ts(s):
    try:
        return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
    except Exception:
        return None


def recent_files(patterns, since):
    cutoff = since.timestamp() - 60
    for pat in patterns:
        for f in glob.iglob(os.path.expanduser(pat), recursive=True):
            try:
                if os.path.getmtime(f) >= cutoff:
                    yield f
            except OSError:
                pass


def short_model(name):
    n = name.lower()
    n = re.sub(r"^(anthropic/|openai/)", "", n)
    n = re.sub(r"^claude-", "", n)
    n = re.sub(r"-\d{8}$", "", n)          # drop date suffix
    n = re.sub(r"-(\d+)-(\d+)$", r"-\1.\2", n)  # opus-4-5 -> opus-4.5
    return n


def claude_usage(since, count_cache):
    dirs = ["~/.claude/projects/**/*.jsonl", "~/.config/claude/projects/**/*.jsonl"]
    if os.environ.get("CLAUDE_CONFIG_DIR"):
        for d in os.environ["CLAUDE_CONFIG_DIR"].split(","):
            dirs.append(os.path.join(d, "projects/**/*.jsonl"))
    totals, seen = {}, set()
    for f in recent_files(dirs, since):
        try:
            fh = open(f, encoding="utf-8", errors="ignore")
        except OSError:
            continue
        with fh:
            for line in fh:
                if '"usage"' not in line:
                    continue
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                msg = e.get("message") or {}
                u = msg.get("usage")
                model = msg.get("model")
                if not u or not model or model == "<synthetic>":
                    continue
                ts = parse_ts(e.get("timestamp", ""))
                if not ts or ts < since:
                    continue
                key = (msg.get("id"), e.get("requestId"))
                if key[0] and key in seen:
                    continue
                seen.add(key)
                tok = u.get("input_tokens", 0) + u.get("output_tokens", 0)
                if count_cache:
                    tok += u.get("cache_creation_input_tokens", 0)
                    tok += u.get("cache_read_input_tokens", 0)
                m = short_model(model)
                totals[m] = totals.get(m, 0) + tok
    return totals


def codex_usage(since, count_cache):
    home = os.environ.get("CODEX_HOME", "~/.codex")
    totals = {}
    for f in recent_files([os.path.join(home, "sessions/**/*.jsonl")], since):
        model, prev = "codex", None
        try:
            fh = open(f, encoding="utf-8", errors="ignore")
        except OSError:
            continue
        with fh:
            for line in fh:
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                p = e.get("payload") or {}
                if p.get("model"):
                    model = p["model"]
                if p.get("type") != "token_count":
                    continue
                info = p.get("info") or {}
                cur = info.get("total_token_usage")
                if not cur:
                    continue
                ts = parse_ts(e.get("timestamp", ""))
                base = prev or {}
                prev = cur
                if not ts or ts < since:
                    continue
                def tot(x):
                    t = x.get("input_tokens", 0) + x.get("output_tokens", 0)
                    if not count_cache:
                        t -= x.get("cached_input_tokens", 0)
                    return t
                delta = max(tot(cur) - tot(base), 0)
                m = short_model(model)
                totals[m] = totals.get(m, 0) + delta
    return totals


def human(n):
    for div, suf in ((1e9, "B"), (1e6, "M"), (1e3, "k")):
        if n >= div:
            v = n / div
            return (f"{v:.1f}" if v < 100 else f"{v:.0f}") + suf
    return str(int(n))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--providers", default="claude,codex")
    ap.add_argument("--period", default="today")
    ap.add_argument("--count-cache", action="store_true")
    ap.add_argument("--custom-cmd", default="")
    ap.add_argument("--sep", default=" · ")
    ap.add_argument("--group-sep", default=" │ ")
    ap.add_argument("--icons", default="claude=󰚩 ,codex= ")
    ap.add_argument("--model-style", default="")
    ap.add_argument("--value-style", default="#[bold]")
    ap.add_argument("--reset-style", default="#[nobold]")
    ap.add_argument("--max-models", type=int, default=3)
    a = ap.parse_args()

    since = period_start(a.period)
    icons = dict(kv.split("=", 1) for kv in a.icons.split(",") if "=" in kv)
    fns = {"claude": claude_usage, "codex": codex_usage}
    groups = []
    for p in [x.strip() for x in a.providers.split(",") if x.strip()]:
        if p == "custom":
            if a.custom_cmd:
                try:
                    out = subprocess.run(a.custom_cmd, shell=True, capture_output=True,
                                         text=True, timeout=10).stdout.strip()
                    if out:
                        groups.append(out)
                except Exception:
                    pass
            continue
        fn = fns.get(p)
        if not fn:
            continue
        try:
            totals = fn(since, a.count_cache)
        except Exception:
            totals = {}
        if not totals:
            continue
        items = sorted(totals.items(), key=lambda kv: -kv[1])[: a.max_models]
        parts = [f"{a.model_style}{m} {a.value_style}{human(t)}{a.reset_style}" for m, t in items]
        groups.append(icons.get(p, "") + a.sep.join(parts))
    print(a.group_sep.join(groups) if groups else "no usage")


if __name__ == "__main__":
    sys.exit(main())
