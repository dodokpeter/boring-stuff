# Starting other programs safely (not a command).
#
# A program started by its bare name ("ffmpeg", "git") is looked up by
# Windows in the current folder first - and the current folder is often a
# downloaded or synced one (Explorer starts our commands in the folder of
# the clicked file). So programs are always started by their full path:
#
#   find_program(name)     the full path of name.exe on PATH, or None
#   require_program(name)  the same, or ProgramNotFound (a FileNotFoundError)
#   system_program(name)   a Windows program from %SystemRoot%\System32
#
# The PATH search skips the current folder and relative PATH entries, and
# on Windows accepts only name.exe - never a .bat or .cmd, which cmd.exe
# would run.

import os
import sys
from pathlib import Path

WINDOWS = sys.platform == "win32"


class ProgramNotFound(FileNotFoundError):
    """A program is not on PATH - the message says which, ready to show."""


def program_file_name(name):
    return f"{name}.exe" if WINDOWS else name


def find_program(name, path=None):
    """The full path of program `name` in a PATH folder, or None. Never the
    current folder or a relative PATH entry; on Windows only `name`.exe."""
    try:
        current = Path.cwd().resolve()
    except OSError:
        current = None
    file_name = program_file_name(name)
    entries = os.environ.get("PATH", "") if path is None else path
    for entry in entries.split(os.pathsep):
        entry = entry.strip().strip('"')
        if not entry or not Path(entry).is_absolute():
            continue
        folder = Path(entry)
        try:
            if folder.resolve() == current:
                continue
        except OSError:
            continue
        candidate = folder / file_name
        if candidate.is_file() and (WINDOWS or os.access(candidate, os.X_OK)):
            return str(candidate)
    return None


def require_program(name, install_hint=""):
    """The full path of program `name` (see find_program), or
    ProgramNotFound saying it isn't on PATH."""
    found = find_program(name)
    if found is None:
        message = f"{name} was not found on PATH"
        raise ProgramNotFound(f"{message} - {install_hint}" if install_hint else f"{message}.")
    return found


def system_folder():
    """%SystemRoot%\\System32 - where Windows keeps schtasks, ping, ..."""
    return Path(os.environ.get("SystemRoot") or r"C:\Windows") / "System32"


def system_program(name):
    """The full path of Windows program `name` in System32."""
    return str(system_folder() / f"{name}.exe")
