#! python3
# The .bat launchers the taskbar Jump List and the Explorer menu start
# (issue #115). Each one runs a boring-stuff command in a console window,
# then keeps the window open for a minute so its output can be read.
#
# They are written when the taskbar or the Explorer menu is set up, into
# ~/.boring-stuff/wrappers/, and point at the command's .exe in the folder
# of the Python that runs the setup: .venv\Scripts in a git clone, the
# tool's own folder after `uv tool install`. So the same setup works for
# both installs - nothing in it refers to the repo.

import sys
from dataclasses import dataclass, field
from pathlib import Path

from core.configuration.user_conf import config_directory

WRAPPERS_FOLDER_NAME = "wrappers"
CLOSE_AFTER_SECONDS = 60


@dataclass(frozen=True)
class Wrapper:
    """One launcher: <file_name> runs `<command> <arguments>`.

    arguments is cmd.exe text, so it can use "%~1" (the file Explorer
    passes) or %* (every file). title defaults to the command. A command
    that exits with handed_over_exit_code closes its window at once."""

    file_name: str
    command: str
    arguments: str = ""
    title: str = ""
    comments: tuple = field(default=())
    handed_over_exit_code: int | None = None


def scripts_folder():
    """The folder this project's command executables live in - the one the
    running Python is in."""
    return Path(sys.executable).parent


def command_path(name):
    """The full path of command `name` in this project's scripts folder."""
    return scripts_folder() / (f"{name}.exe" if sys.platform == "win32" else name)


def wrappers_folder():
    return config_directory() / WRAPPERS_FOLDER_NAME


def wrapper_path(file_name):
    return wrappers_folder() / file_name


def render(wrapper):
    """The text of the .bat file for `wrapper`, with CRLF line endings."""
    executable = str(command_path(wrapper.command)).replace("%", "%%")
    run = f'"{executable}"'
    if wrapper.arguments:
        run += f" {wrapper.arguments}"
    # chcp 65001: cmd.exe reads the rest of the file as UTF-8, so a path
    # with é or č in it (a profile like Ľubomír) runs as written
    lines = ["@echo off", "chcp 65001 >nul", f"title Boring - {wrapper.title or wrapper.command}"]
    lines += [f"rem {comment}" for comment in wrapper.comments]
    lines.append(run)
    if wrapper.handed_over_exit_code is not None:
        lines.append(f"if %errorlevel%=={wrapper.handed_over_exit_code} exit /b 0")
    lines += [
        "echo.",
        f"echo Closing in {CLOSE_AFTER_SECONDS} seconds...",
        f"%SystemRoot%\\System32\\PING.EXE -n {CLOSE_AFTER_SECONDS + 1} 127.0.0.1 >nul",
    ]
    return "\r\n".join(lines) + "\r\n"


def missing_commands(names):
    """The commands among `names` that aren't installed in the scripts
    folder."""
    return sorted({name for name in names if not command_path(name).is_file()})


def write_wrappers(wrappers):
    """Write every wrapper into the wrappers folder, replacing older ones.
    They are UTF-8 (without a BOM, which cmd.exe would try to run): each
    switches its console to UTF-8 on its second line, so any path works -
    the OEM code page can't hold č or Ľ. Returns the written paths."""
    folder = wrappers_folder()
    folder.mkdir(parents=True, exist_ok=True)
    paths = []
    for wrapper in wrappers:
        path = folder / wrapper.file_name
        path.write_bytes(render(wrapper).encode("utf-8"))
        paths.append(path)
    return paths


def remove_wrappers(wrappers):
    """Delete these wrappers, and the wrappers folder once it's empty."""
    folder = wrappers_folder()
    for wrapper in wrappers:
        (folder / wrapper.file_name).unlink(missing_ok=True)
    try:
        folder.rmdir()
    except OSError:
        pass  # missing, or still holds the other setup's wrappers
