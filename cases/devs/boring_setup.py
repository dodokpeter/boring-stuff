#! python3
# boring-setup - set up (or remove) the Windows integration: the taskbar
# icon with its Jump List, and the Boring submenu in the Explorer
# right-click menu (issue #115).
#
# boring-setup taskbar                    taskbar icon + Jump List
# boring-setup taskbar --uninstall        remove them again
# boring-setup explorer-menu              Explorer menu + "Send to" shortcut
# boring-setup explorer-menu --uninstall  remove them again
# boring-setup hotkeys                    global hotkeys from the `hotkeys`
#                                         setting (AutoHotkey v2, issue #109)
# boring-setup hotkeys --uninstall        remove them again
# boring-setup vocab                      the morning vocab-digest task
#                                         (issue #125)
# boring-setup vocab --uninstall          remove it again
# boring-setup leadsAT                    the daily leadsAT task (issue #163)
# boring-setup leadsAT --uninstall        remove it again
# boring-setup leadsSK                    the daily leadsSK task (issue #168)
# boring-setup leadsSK --uninstall        remove it again
# boring-setup leadsESA                   the daily leadsESA task (issue #170)
# boring-setup leadsESA --uninstall       remove it again
#
# An addon (boring-addon) can add targets of its own; boring-setup --help
# lists them all.
#
# Works the same from a git clone and after `uv tool install`: the setup
# points at the commands installed beside this one (core/wrappers.py). Re-run
# it after moving or reinstalling Boring Stuff. Windows only.

import argparse
import sys

from core.addons import SETUP_TARGETS as TARGETS
from core.addons import load_addons
from core.policy import ensure_allowed
from core.stats import record_usage


def run_setup(target, uninstall):
    """Run the setup script for `target`. Imported only here: they need
    pywin32/winreg, which exist only on Windows."""
    arguments = ["--uninstall"] if uninstall else []
    if target not in TARGETS:
        load_addons().setup_targets()[target](arguments)
        return
    if target == "taskbar":
        from cases.devs.taskbar import setup_taskbar_icon as setup
    elif target == "explorer-menu":
        from cases.devs.explorer_menu import setup_explorer_menu as setup
    elif target == "hotkeys":
        from cases.devs.hotkeys import setup_hotkeys as setup
    elif target in ("leadsAT", "leadsSK", "leadsESA"):
        from cases.webs import leads_at_schedule

        leads_at_schedule.main(arguments, country=leads_at_schedule.COUNTRIES[target])
        return
    else:
        from cases.vocab import schedule as setup
    setup.main(arguments)


def main(argv=None):
    ensure_allowed("boring-setup")
    record_usage("boring-setup")
    parser = argparse.ArgumentParser(
        description="Set up (or remove) the taskbar icon, the Explorer menu, the global hotkeys "
        "the morning vocabulary email, the daily tender drafts (leadsAT, leadsSK, leadsESA) or what an addon adds"
    )
    targets = (*TARGETS, *load_addons().setup_targets())
    parser.add_argument("target", choices=targets, help="what to set up")
    parser.add_argument("--uninstall", action="store_true", help="remove it instead of setting it up")
    args = parser.parse_args(argv)

    if sys.platform != "win32":
        print("boring-setup works on Windows only.")
        sys.exit(1)

    run_setup(args.target, args.uninstall)


if __name__ == "__main__":
    main()
