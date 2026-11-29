import json
import math
import os
import stat
from itertools import islice
from pathlib import Path


BLOCK_SIZE = 64 * 1024
YEAR = "[0-9]" * 4
MONTH_OR_DAY = "[0-9]" * 2


def _named_directories(parent, pattern):
    try:
        return sorted((path for path in parent.glob(pattern) if path.is_dir()), reverse=True)
    except OSError:
        return []


def _date_directories(sessions_dir):
    for year in _named_directories(sessions_dir, YEAR):
        for month in _named_directories(year, MONTH_OR_DAY):
            yield from _named_directories(month, MONTH_OR_DAY)


def _session_files(sessions_dir):
    files = []
    for day in islice(_date_directories(sessions_dir), 3):
        for path in day.glob("*.jsonl"):
            try:
                metadata = path.stat()
            except OSError:
                continue
            if stat.S_ISREG(metadata.st_mode):
                files.append((path, metadata.st_mtime_ns, metadata.st_size))
    return sorted(files, key=lambda entry: (entry[1], entry[0]), reverse=True)


def _reverse_lines(stream):
    position = stream.seek(0, os.SEEK_END)
    fragments = []
    while position:
        size = min(position, BLOCK_SIZE)
        position -= size
        stream.seek(position)
        block = stream.read(size)
        if len(block) != size:
            raise OSError("Session file was truncated while reading")
        first, *lines = block.split(b"\n")
        if lines:
            # Join the line crossing the block boundary before the complete lines.
            fragments.append(lines.pop())
            yield b"".join(reversed(fragments))
            yield from reversed(lines)
            fragments.clear()
        fragments.append(first)
    if fragments:
        yield b"".join(reversed(fragments))


def _is_number(value):
    return type(value) is int or (type(value) is float and math.isfinite(value))


def _parse_primary(line):
    if b'"rate_limits"' not in line:
        return None
    try:
        event = json.loads(line)
    except (ValueError, RecursionError):
        return None
    if not isinstance(event, dict) or event.get("type") != "event_msg":
        return None
    payload = event.get("payload")
    if not isinstance(payload, dict) or payload.get("type") != "token_count":
        return None
    limits = payload.get("rate_limits")
    if not isinstance(limits, dict):
        return None
    primary = limits.get("primary")
    if not isinstance(primary, dict) or primary.get("window_minutes") != 300:
        return None
    used_percent = primary.get("used_percent")
    resets_at = primary.get("resets_at")
    if _is_number(used_percent) and _is_number(resets_at):
        return used_percent, resets_at, primary["window_minutes"]
    return None


def read_latest_primary(sessions_dir=None, *, files_without_primary=None):
    """Return the newest quota fields and optionally remember fully scanned misses."""
    try:
        if sessions_dir is None:
            codex_home = os.environ.get("CODEX_HOME")
            home = Path(codex_home) if codex_home else Path.home() / ".codex"
            sessions_dir = home / "sessions"
        files = _session_files(Path(sessions_dir))
    except (OSError, RuntimeError):
        if files_without_primary is not None:
            files_without_primary.clear()
        return None

    if files_without_primary is not None:
        files_without_primary.intersection_update(files)

    for file_key in files:
        if files_without_primary is not None and file_key in files_without_primary:
            continue
        path, _, _ = file_key
        try:
            with path.open("rb") as stream:
                for line in _reverse_lines(stream):
                    primary = _parse_primary(line)
                    if primary is not None:
                        return primary
        except OSError:
            continue
        if files_without_primary is not None:
            files_without_primary.add(file_key)
    return None


def read_codex_primary(sessions_dir, now, *, files_without_primary=None):
    primary = read_latest_primary(sessions_dir, files_without_primary=files_without_primary)
    if primary is None:
        return None
    used_percent, resets_at, _ = primary
    if resets_at <= now:
        return 0, None
    return used_percent, resets_at - now
