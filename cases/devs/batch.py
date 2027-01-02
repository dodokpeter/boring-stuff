#! python3
# batch - run a queued list of commands from <cloud.folder>/toProcess.txt,
# one at a time, sequentially (the next command starts only after the
# previous one has fully exited - no parallelism, no background spawning).
# Each command's line is removed from the queue as it completes (success or
# failure), so a re-run picks up where the last one stopped rather than
# re-running everything.
#
# batch             run the queue
# batch --dry-run   list what would run, without touching anything -
#                   no execution, no queue rewrite, no log files
#
# Blank lines and lines starting with "#" are skipped, so the queue file
# can carry comments/spacing. A failing command is logged and the run
# continues with the next line - it does not stop the batch.
#
# Only listed boring-stuff commands run (issue #107). The queue lives in a
# cloud-synced folder, so whoever can write to that folder must not be able
# to run anything else on this PC: a line is split into words without a
# shell (no pipes, redirects, "&" or %VARIABLES%), its first word must be on
# QUEUEABLE (yt, summarizator, noop) - a command only gets there once its
# arguments are known to be safe from someone else's hands - and that
# command is started from this project's own scripts folder, never looked up
# on PATH. Any other line is not run; it is logged as a failure with the
# reason. NEVER_QUEUEABLE commands change this PC or start batch again, so
# they are never added. Each queued command runs with BORING_STUFF_IN_BATCH
# set, and batch and batch-schedule --run refuse to start when it is, so a
# queued run can never start another one. A queued summarizator reads only
# files inside the cloud folder, and a queued yt uses no browser cookies.
#
# Logging, per calendar day, in <cloud.folder>/logs/ (created if missing,
# always appended to, never truncated):
#   <yyyy-mm-dd>_processed.txt      one line per command that exited 0
#   <yyyy-mm-dd>_errors.txt         one line per command that failed
#                                   (verbatim, so it can be renamed to
#                                   toProcess.txt to retry just the
#                                   failures)
#   <yyyy-mm-dd>_errors_logs.txt    a diagnostics block per failed command
#                                   (timestamp, command, exit code, stderr,
#                                   and stdout when non-empty) - nothing is
#                                   written here for successful commands
#
# Configuration: uses the same cloud.folder as move-to/yt -c
# (core/cloud.py) - no separate config of its own.

import argparse
import os
import shlex
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from importlib import metadata
from pathlib import Path

from core.addons import DISTRIBUTION
from core.batch_guard import IN_BATCH, inside_batch
from core.cloud import load_cloud_folder
from core.configuration.user_conf import MissingConfigError
from core.policy import ensure_allowed
from core.stats import record_usage

QUEUE_FILE_NAME = "toProcess.txt"
LOGS_FOLDER_NAME = "logs"
# The commands a queue line may start - an explicit list, not every command:
# their arguments come from whoever can write to the cloud folder.
QUEUEABLE = frozenset({"yt", "summarizator", "noop"})
# Never on the list: they start batch again or change this PC (move-to -s
# moves local files into the cloud folder, background the wallpaper, ...).
NEVER_QUEUEABLE = frozenset(
    {"batch", "batch-schedule", "boring-setup", "boring-addon", "config-backup", "prune-branches", "background"}
)


def read_queue(queue_path):
    """Return the pending command lines from queue_path (blank lines and
    lines starting with "#" already dropped), or None if the file doesn't
    exist."""
    if not queue_path.is_file():
        return None

    lines = []
    for raw_line in queue_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        lines.append(line)
    return lines


def without_line(queue_path, line):
    """The latest text of the queue without one occurrence of `line`, or None
    if there is nothing to remove."""
    try:
        with queue_path.open(encoding="utf-8", newline="") as f:
            lines = f.read().splitlines(keepends=True)
    except FileNotFoundError:
        return None

    for index, raw in enumerate(lines):
        if raw.strip() == line:
            del lines[index]
            return "".join(lines)
    return None


def remove_completed_line(queue_path, line):
    """Remove one occurrence from the latest queue. The run uses its
    original list, so lines added while a command ran wait for next time.

    The queue is rewritten atomically - written to a temp file in the same
    directory, then moved into place with os.replace (atomic on Windows for
    a same-volume move), so a crash mid-write leaves either the old or the
    new content, never a truncated file.

    The rewrite is retried a few times on PermissionError - on Windows
    it can transiently fail (antivirus/indexer briefly holding the
    just-written temp file) even though nothing is actually wrong; this
    has been observed for real, not just theorized."""
    tmp_path = queue_path.with_suffix(queue_path.suffix + ".tmp")
    staged = False
    attempts = 5
    for attempt in range(1, attempts + 1):
        try:
            # A sync or edit may have changed the file during the retry delay.
            text = without_line(queue_path, line)
            if text is None:
                if staged:
                    tmp_path.unlink(missing_ok=True)
                return
            tmp_path.write_text(text, encoding="utf-8", newline="")
            staged = True
            tmp_path.replace(queue_path)
            return
        except PermissionError:
            if attempt == attempts:
                raise
            time.sleep(0.05)


def remove_completed_lines(queue_path, lines):
    """Remove the lines of finished commands. Returns (the lines that are
    still in the queue, why): someone may have saved the file in another
    encoding meanwhile, or another program may hold it."""
    left, reason = [], None
    for line in lines:
        try:
            remove_completed_line(queue_path, line)
        except UnicodeDecodeError:
            left.append(line)
            reason = "it is no longer saved as UTF-8"
        except OSError as error:
            left.append(line)
            reason = str(error)
    return left, reason


def log_paths(logs_dir, date_str):
    return {
        "processed": logs_dir / f"{date_str}_processed.txt",
        "errors": logs_dir / f"{date_str}_errors.txt",
        "errors_logs": logs_dir / f"{date_str}_errors_logs.txt",
    }


def append_line(path, line):
    with path.open("a", encoding="utf-8") as f:
        f.write(f"{line}\n")


def append_error_diagnostics(path, line, result, timestamp):
    if isinstance(result, Refused):
        with path.open("a", encoding="utf-8") as f:
            f.write(f"[{timestamp}] {line}\nnot run: {result.reason}\n\n")
        return
    parts = [f"[{timestamp}] {line}", f"exit code: {result.returncode}", "stderr:", result.stderr or "(empty)"]
    if result.stdout:
        parts.append("stdout:")
        parts.append(result.stdout)
    with path.open("a", encoding="utf-8") as f:
        f.write("\n".join(parts) + "\n\n")


@dataclass(frozen=True)
class Refused:
    """A queue line that is not run, and why."""

    reason: str
    returncode = None


def queueable_commands():
    """Names of the commands a queue line may start: those on QUEUEABLE
    that are installed console commands of this project."""
    names = set()
    for entry in metadata.entry_points(group="console_scripts"):
        if entry.dist is not None and entry.dist.name == DISTRIBUTION:
            names.add(entry.name)
    return (names & QUEUEABLE) - NEVER_QUEUEABLE


def scripts_folder():
    """The folder this project's command executables live in - the one the
    running Python is in (.venv/Scripts on Windows, .venv/bin elsewhere)."""
    return Path(sys.executable).parent


def find_executable(name):
    """The full path of command `name` in this project's scripts folder, or
    None. Never searches PATH or the current directory (shutil.which would
    look in the current directory first on Windows)."""
    candidate = scripts_folder() / (f"{name}.exe" if sys.platform == "win32" else name)
    return str(candidate) if candidate.is_file() else None


def split_line(line):
    """The words of a queue line, the way cmd.exe would see them: quotes
    group words with spaces and are then removed; backslashes stay as they
    are, so Windows paths work. ValueError for an unclosed quote."""
    words = []
    for word in shlex.split(line, posix=False):
        if len(word) >= 2 and word[0] == word[-1] and word[0] in "\"'":
            word = word[1:-1]
        words.append(word)
    return words


def resolve_line(line):
    """The argument list to run for a queue line, or Refused with the
    reason it is not run."""
    try:
        words = split_line(line)
    except ValueError:
        return Refused("can't read the line (an unclosed quote?)")
    if not words:
        return Refused("empty line")
    name = words[0]
    if name in NEVER_QUEUEABLE:
        return Refused(f"{name} can't be queued - it starts batch again or changes this PC")
    if name not in queueable_commands():
        allowed = ", ".join(sorted(QUEUEABLE))
        return Refused(f"'{name}' can't run from the queue - only these commands do: {allowed}")
    executable = find_executable(name)
    if executable is None:
        return Refused(f"'{name}' is not installed in {scripts_folder()} - run uv sync")
    return [executable, *words[1:]]


def run_command_line(line):
    """Run one queue line - a boring-stuff command, without a shell -
    capturing its output rather than streaming it. Returns the completed
    process, or Refused if the line isn't run at all."""
    args = resolve_line(line)
    if isinstance(args, Refused):
        return args
    return subprocess.run(
        args,
        capture_output=True,
        text=True,
        env={**os.environ, IN_BATCH: "1"},
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def process_queue_file(cloud_folder, dry_run=False):
    """Run the queue at <cloud_folder>/toProcess.txt. Returns a process
    exit code (0 on success, including "nothing to do"; 1 also if a finished
    command could not be removed from the queue)."""
    queue_path = cloud_folder / QUEUE_FILE_NAME
    lines = read_queue(queue_path)

    if lines is None:
        print(f"No queue file found at {queue_path}")
        return 1

    if not lines:
        print("Nothing to do - toProcess.txt has no pending commands.")
        return 0

    if dry_run:
        print("Would run, in order:")
        for line in lines:
            args = resolve_line(line)
            note = f"    <- not run: {args.reason}" if isinstance(args, Refused) else ""
            print(f"  {line}{note}")
        return 0

    logs_dir = cloud_folder / LOGS_FOLDER_NAME
    logs_dir.mkdir(parents=True, exist_ok=True)

    finished = []  # not removed from the queue yet
    for line in lines:
        print(f"Running: {line}")
        result = run_command_line(line)

        now = datetime.now()
        paths = log_paths(logs_dir, now.strftime("%Y-%m-%d"))
        if result.returncode == 0:
            print("  ok (exit 0)")
            append_line(paths["processed"], line)
        else:
            if isinstance(result, Refused):
                print(f"  not run: {result.reason}")
            else:
                print(f"  failed (exit {result.returncode})")
            append_line(paths["errors"], line)
            append_error_diagnostics(paths["errors_logs"], line, result, now.strftime("%Y-%m-%d %H:%M:%S"))

        # After the log, so a queue that can't be rewritten loses no result.
        # The ones left before are tried again: the file may be fine by now.
        finished, reason = remove_completed_lines(queue_path, [*finished, line])
        if finished:
            print(f"  {QUEUE_FILE_NAME} can't be updated: {reason}")

    if finished:
        warning = (
            f"{QUEUE_FILE_NAME} can't be updated: {reason}. These commands have finished but are still in it, "
            "and would run again - delete them there:\n" + "\n".join(f"  {line}" for line in finished)
        )
        print(warning)
        # A scheduled run has no window to print to.
        append_line(paths["errors_logs"], f"[{now.strftime('%Y-%m-%d %H:%M:%S')}] {warning}\n")
        return 1
    return 0


def main(argv=None):
    ensure_allowed("batch")
    if inside_batch():
        print("batch can't start from a queued command - it would run the queue again.")
        sys.exit(1)
    record_usage("batch")
    parser = argparse.ArgumentParser(description="Run a queued list of commands from the cloud folder")
    parser.add_argument("--dry-run", action="store_true", help="list what would run, without touching anything")
    args = parser.parse_args(argv)

    try:
        cloud_folder = load_cloud_folder()
    except MissingConfigError as e:
        print(e)
        sys.exit(1)

    if not cloud_folder.is_dir():
        print(f"Configured cloud folder is not accessible: {cloud_folder}")
        sys.exit(1)

    sys.exit(process_queue_file(cloud_folder, dry_run=args.dry_run))


if __name__ == "__main__":
    main()
