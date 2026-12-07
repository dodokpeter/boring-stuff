# A command's global hotkey (issue #109), shown next to its name wherever
# the command is listed: the Explorer menu, the taskbar Jump List and
# Boring admin (issue #112).

from core.configuration.settings import describe_hotkey, read
from core.configuration.user_conf import DEFAULT_CONFIG_NAME, config_directory, yaml_handler

SCRIPT_NAME = "boring-stuff.ahk"  # written by boring-setup hotkeys


def configured_hotkeys():
    """{command: hotkey} from the config. Reads the file without creating
    it; a missing or unreadable config has no hotkeys - a label must never
    be what breaks a setup."""
    try:
        path = config_directory() / DEFAULT_CONFIG_NAME
        if not path.is_file():
            return {}
        value = read(yaml_handler().load(path.read_text(encoding="utf-8")) or {}, "hotkeys")
        return dict(value) if isinstance(value, dict) else {}
    except Exception:  # noqa: BLE001 - see the docstring
        return {}


def active_hotkeys():
    """The hotkeys the menus show: the configured ones once boring-setup
    hotkeys has set them up, none before or after --uninstall."""
    return configured_hotkeys() if (config_directory() / SCRIPT_NAME).is_file() else {}


def hotkey_label(command, hotkeys):
    """ "Ctrl+Alt+S" for a command with a valid hotkey, else None."""
    hotkey = hotkeys.get(command)
    if not hotkey:
        return None
    try:
        return describe_hotkey(hotkey)
    except ValueError:
        return None


def in_parentheses(label, hotkey):
    """ "Boring admin" -> "Boring admin (Ctrl+Alt+B)"; a label already ending
    in parentheses gets it inside them: "Decode base64 (b64d, Ctrl+Alt+D)"."""
    if not hotkey:
        return label
    if label.endswith(")"):
        return f"{label[:-1]}, {hotkey})"
    return f"{label} ({hotkey})"
