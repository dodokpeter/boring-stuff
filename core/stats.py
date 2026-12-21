# Records and aggregates per-command usage, one JSON line per invocation,
# in ~/.boring-stuff/usage.jsonl. Every registered boring-stuff command
# calls record_usage() near the top of its main() - see issue #52 - except
# the test-only `noop`, which must never appear in `stats`.
#
# Retention: record_usage() appends one line, then prunes anything older
# than RETENTION_WEEKS calendar weeks - but only when the file's first entry
# is that old, so about once a week - with an atomic rewrite. Many commands
# started at once (10 photos sent to a Boring item in Explorer) take turns
# through usage.jsonl.lock, so no entry is lost (on Windows two appends can
# land on the same spot otherwise) and a reader never sees it half-written. The file stays self-bounded without a
# separate scheduled/background process (this repo has none of its own).

import contextlib
import json
import os
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

from core.configuration.user_conf import write_atomically

USAGE_FILE_NAME = "usage.jsonl"
LOCK_FILE_NAME = "usage.jsonl.lock"
LOCK_SECONDS = 5
RETENTION_WEEKS = 10


def usage_file_path():
    directory = Path.home() / ".boring-stuff"
    directory.mkdir(parents=True, exist_ok=True)
    return directory / USAGE_FILE_NAME


@contextlib.contextmanager
def usage_lock():
    """One command at a time writes usage.jsonl. Waits up to LOCK_SECONDS,
    then raises OSError (the entry is then not recorded) - on every
    platform, so a stopped command holding the lock never blocks the others."""
    fd = os.open(usage_file_path().with_name(LOCK_FILE_NAME), os.O_RDWR | os.O_CREAT, 0o644)
    try:
        if sys.platform == "win32":
            import msvcrt

            def try_lock():
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)

            def unlock():
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            def try_lock():
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

            def unlock():
                fcntl.flock(fd, fcntl.LOCK_UN)

        deadline = time.monotonic() + LOCK_SECONDS
        while True:
            try:
                try_lock()
                break
            except OSError:  # held by another command (BlockingIOError is one)
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.01)  # msvcrt's LK_LOCK would wait a whole second between tries
        try:
            yield
        finally:
            unlock()
    finally:
        os.close(fd)


def week_start(dt):
    """The Monday (a date, not a datetime) of dt's calendar week."""
    day = dt.date() if isinstance(dt, datetime) else dt
    return day - timedelta(days=day.weekday())


def read_usage_entries():
    """Return [(command, datetime), ...] from usage.jsonl, oldest first.
    Malformed lines are skipped rather than raising - a corrupted usage
    log must never take down the `stats` command."""
    path = usage_file_path()
    if not path.is_file():
        return []

    entries = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            record = json.loads(line)
            entries.append((record["command"], datetime.fromisoformat(record["timestamp"])))
        except (json.JSONDecodeError, KeyError, ValueError):
            continue
    return entries


def usage_line(command, timestamp):
    return json.dumps({"command": command, "timestamp": timestamp.isoformat()}) + "\n"


def write_usage_entries(entries):
    """Replace usage.jsonl with `entries`, atomically."""
    write_atomically(usage_file_path(), "".join(usage_line(command, timestamp) for command, timestamp in entries))


def append_usage_entry(command, timestamp):
    """Add one line at the end: one short write in append mode, so commands
    running at the same time each keep their line."""
    with open(usage_file_path(), "a", encoding="utf-8", newline="\n") as handle:
        handle.write(usage_line(command, timestamp))


def oldest_entry_time():
    """The timestamp of the file's first readable entry, or None when it
    has none (missing, or still being written by another command)."""
    try:
        with open(usage_file_path(), encoding="utf-8") as handle:
            for line in handle:
                try:
                    return datetime.fromisoformat(json.loads(line)["timestamp"])
                except (ValueError, KeyError, TypeError):
                    continue  # a damaged line: it goes at the next prune
    except OSError:
        pass
    return None


def retention_cutoff(now):
    """The first day kept: the last RETENTION_WEEKS calendar weeks, counting
    the week `now` falls in as one of them."""
    return week_start(now) - timedelta(weeks=RETENTION_WEEKS - 1)


def prune_old_entries(entries, now=None):
    """Keep only entries from the last RETENTION_WEEKS calendar weeks."""
    cutoff = retention_cutoff(now or datetime.now())
    return [entry for entry in entries if entry[1].date() >= cutoff]


def record_usage(command_name):
    """Record one invocation of `command_name`. Best-effort: any failure
    (disk full, permissions, a corrupted existing file, ...) is swallowed
    so usage tracking can never break the command actually being run."""
    try:
        now = datetime.now()
        with usage_lock():
            append_usage_entry(command_name, now)
            oldest = oldest_entry_time()
            if oldest is not None and oldest.date() < retention_cutoff(now):
                write_usage_entries(prune_old_entries(read_usage_entries(), now))
    except Exception:  # noqa: BLE001 - tracking must never break the real command
        pass


def count_by_command(entries):
    counts = {}
    for command, _timestamp in entries:
        counts[command] = counts.get(command, 0) + 1
    return counts


def top_commands(entries, limit=None):
    """[(command, count), ...] sorted by count desc, then name asc."""
    ranked = sorted(count_by_command(entries).items(), key=lambda item: (-item[1], item[0]))
    return ranked[:limit] if limit else ranked


def group_by_week(entries):
    """{week_start_date: [(command, datetime), ...]}."""
    groups = {}
    for command, timestamp in entries:
        groups.setdefault(week_start(timestamp), []).append((command, timestamp))
    return groups
