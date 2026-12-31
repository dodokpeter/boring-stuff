# Which boring-stuff commands may run on this device (issue #103). The
# `policy.disabled` list in ~/.boring-stuff/BoringStuff.yml names the
# commands that are switched off - by default it's empty and everything
# runs. Boring admin edits the list; every command calls ensure_allowed()
# first thing in its main().
#
# A convenience switch for following a company policy, not a security
# control: whoever can edit the YAML can switch a command back on.

import importlib.util
import re
import sys
from importlib import metadata
from pathlib import Path

from core.addons import command_distributions
from core.configuration.settings import ALWAYS_ALLOWED_COMMAND, read
from core.configuration.user_conf import DEFAULT_CONFIG_NAME, config_directory, yaml_handler

NOT_ALLOWED = "not allowed to run on this device"
ALWAYS_ALLOWED = frozenset({ALWAYS_ALLOWED_COMMAND})  # the way back - it can't switch itself off
HIDDEN = frozenset({"noop"})  # test-only, never listed (see cases/devs/noop.py)


def installed_commands():
    """{command name: "module:function"} of every installed boring-stuff
    command, console and windowed, sorted by name - with the commands of
    the addons (core/addons.py)."""
    commands = {}
    distributions = command_distributions()
    for group in ("console_scripts", "gui_scripts"):
        for entry in metadata.entry_points(group=group):
            if entry.dist is not None and entry.dist.name in distributions and entry.name not in HIDDEN:
                commands[entry.name] = entry.value
    return dict(sorted(commands.items()))


def windowed_commands():
    """The names of the commands that open a window of their own
    ([project.gui-scripts]) and are started without a console."""
    distributions = command_distributions()
    return {
        entry.name
        for entry in metadata.entry_points(group="gui_scripts")
        if entry.dist is not None and entry.dist.name in distributions
    }


def command_description(target, limit=110):
    """A one-line description of the command at `target` ("module:function"):
    the first sentence of its module's opening comment, without the leading
    "name - ". Empty if there is none."""
    try:
        spec = importlib.util.find_spec(target.split(":")[0])
        lines = Path(spec.origin).read_text(encoding="utf-8").splitlines()
    except Exception:  # noqa: BLE001 - finding an addon's module can run its code
        return ""
    block = []
    for line in lines:
        if line.startswith("#!"):
            continue
        if not line.startswith("#"):
            if block:
                break
            continue
        text = line.lstrip("#").strip()
        if not text and block:
            break
        block.append(text)
    text = " ".join(part for part in block if part)
    text = re.sub(r"^[\w /-]+ - ", "", text)  # "b64d / b64e - ..."
    text = re.split(r"(?<=[.:])\s", text, maxsplit=1)[0].rstrip(":")
    text = text[:1].upper() + text[1:]
    return text if len(text) <= limit else text[: limit - 3].rstrip() + "..."


def disabled_commands():
    """The commands switched off in the config. Reads the file without
    creating it; a missing or unreadable config disables nothing - the policy
    check must never be what breaks a command."""
    try:
        path = config_directory() / DEFAULT_CONFIG_NAME
        if not path.is_file():
            return set()
        config = yaml_handler().load(path.read_text(encoding="utf-8"))
        value = read(config or {}, "policy.disabled")
        if not isinstance(value, (list, tuple)):
            return set()
        return {str(name).strip() for name in value} - ALWAYS_ALLOWED
    except Exception:  # noqa: BLE001 - see the docstring
        return set()


def is_allowed(command):
    return command not in disabled_commands()


def ensure_allowed(command, window=False):
    """Stop here - message and exit code 1 - if `command` is switched off on
    this device. `window=True` for a windowed app, which has no console: the
    message is shown in a message box."""
    if is_allowed(command):
        return
    message = f"{command}: {NOT_ALLOWED}"
    if sys.stderr is not None:  # None in a windowed (pythonw) process
        print(message, file=sys.stderr)
    if window:
        show_message_box(message)
    raise SystemExit(1)


def show_message_box(message):
    try:
        from tkinter import Tk, messagebox

        root = Tk()
        root.withdraw()
        messagebox.showerror("Boring Stuff", message, parent=root)
        root.destroy()
    except Exception:  # noqa: BLE001 - no Tk: stderr is all there is
        pass
