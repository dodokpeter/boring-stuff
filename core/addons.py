# Addons (issue #190): commands from other repositories, installed into the
# same Python environment by `boring-addon` (cases/devs/boring_addon.py).
#
# An addon is a Python package that announces itself in its pyproject.toml:
#
#   [project.entry-points."boring_stuff.addons"]
#   hello = "hello_addon.addon:ADDON"
#
# ADDON is an Addon (below). Its module must import only from core, and not
# one of the addon's commands: a command reads its settings when it is
# imported, which is too early here.
#
# Which commands an addon has comes from the package metadata alone. Its
# code is loaded only when something needs its settings, section titles or
# setup targets, so an addon that doesn't work can't break another command:
# it is reported and skipped.

import sys
from dataclasses import dataclass, field
from importlib import metadata

GROUP = "boring_stuff.addons"
DISTRIBUTION = "boring-stuff"
# What boring-setup sets up itself. An addon can't use these names, nor
# "batch", which new-computer.ps1 gives to batch-schedule.
SETUP_TARGETS = ("taskbar", "explorer-menu", "hotkeys", "vocab", "leadsAT", "leadsSK", "leadsESA")


@dataclass(frozen=True)
class Addon:
    """What an addon adds, besides its commands.

    settings: Setting objects (core/configuration/settings.py)
    sections: {first part of a setting's key: title in Boring admin}
    setup_targets: {boring-setup target: function(argv)}, where argv is
    [] or ["--uninstall"]"""

    settings: tuple = ()
    sections: dict = field(default_factory=dict)
    setup_targets: dict = field(default_factory=dict)


@dataclass
class Loaded:
    addons: dict = field(default_factory=dict)  # package name -> Addon
    problems: dict = field(default_factory=dict)  # package name -> why it was skipped

    def settings(self):
        return tuple(setting for addon in self.addons.values() for setting in addon.settings)

    def sections(self):
        return {key: title for addon in self.addons.values() for key, title in addon.sections.items()}

    def setup_targets(self):
        return {name: run for addon in self.addons.values() for name, run in addon.setup_targets.items()}


def installed_entries():
    """The entry point of every installed addon, sorted by package name."""
    entries = [entry for entry in metadata.entry_points(group=GROUP) if entry.dist is not None]
    return sorted((entry for entry in entries if entry.dist.name != DISTRIBUTION), key=lambda entry: entry.dist.name)


def command_distributions():
    """The packages whose commands are Boring Stuff commands: this project
    and the installed addons."""
    return {DISTRIBUTION, *(entry.dist.name for entry in installed_entries())}


def overlaps(first, second):
    """True if one key path is the other or lies inside it."""
    length = min(len(first), len(second))
    return first[:length] == second[:length]


def check(addon, loaded):
    """Raise ValueError if `addon` isn't valid, or uses a name that Boring
    Stuff or an addon in `loaded` already has."""
    from core.configuration.settings import SETTINGS, Setting  # settings imports this module

    if not isinstance(addon, Addon):
        raise ValueError("its entry point is not a core.addons.Addon")
    taken = [setting.path for setting in (*SETTINGS, *loaded.settings())]
    for setting in addon.settings:
        if not isinstance(setting, Setting):
            raise ValueError(f"{setting!r} is not a Setting")
        if any(overlaps(setting.path, path) for path in taken):
            raise ValueError(f"the setting '{setting.key}' already exists")
        if not setting.required:
            setting.validate(setting.default)
        taken.append(setting.path)
    own = {setting.path[0] for setting in addon.settings}
    others = {setting.path[0] for setting in (*SETTINGS, *loaded.settings())}
    for section in addon.sections:
        if section in others:
            raise ValueError(f"the section '{section}' already exists")
        if section not in own:
            raise ValueError(f"the section '{section}' has no settings")
    for target, run in addon.setup_targets.items():
        if target in (*SETUP_TARGETS, "batch", *loaded.setup_targets()):
            raise ValueError(f"the boring-setup target '{target}' already exists")
        if not callable(run):
            raise ValueError(f"the boring-setup target '{target}' is not a function")


_loaded = None


def load_addons(warn=True):
    """Load every installed addon, once. One that can't be loaded is left
    out, with the reason in `problems` and, with warn, on stderr."""
    global _loaded
    if _loaded is not None:
        return _loaded
    # Set before loading: an addon that asks for a setting while it is being
    # imported gets the ones loaded so far, not an endless loop.
    _loaded = Loaded()
    for entry in installed_entries():
        name = entry.dist.name
        try:
            addon = entry.load()
            check(addon, _loaded)
            _loaded.addons[name] = addon
        except (Exception, SystemExit) as error:  # noqa: BLE001 - someone else's code
            _loaded.problems[name] = f"{type(error).__name__}: {error}" if str(error) else type(error).__name__
            if warn and sys.stderr is not None:  # None in a windowed (pythonw) process
                print(f"Addon {name} skipped - {_loaded.problems[name]}", file=sys.stderr)
    return _loaded


def forget_loaded():
    """Load the addons again the next time they are needed."""
    global _loaded
    _loaded = None
