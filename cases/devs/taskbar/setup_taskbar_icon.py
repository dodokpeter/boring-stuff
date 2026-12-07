#! python3
# One-time setup for a "Boring" taskbar shortcut:
#   - generates a B-lettered icon
#   - creates Boring.lnk, whose default target runs clipsave
#   - registers a Jump List (right-click menu) with Boring admin, Text
#     actions (issue #123) and the b64d/b64e/background/json-pretty/json-pretty -m/email-extract tasks,
#     each with its command's global hotkey if it has one (issue #112)
#
# The .bat launchers it starts are written to ~/.boring-stuff/wrappers/ and
# point at the commands of the Python that runs this setup (core/wrappers.py,
# issue #115) - so it works from a git clone and after `uv tool install`.
#
# Run: boring-setup taskbar
# Then: open the folder it prints, right-click Boring.lnk, "Pin to taskbar".
# Safe to re-run any time to refresh the icon, the launchers or the Jump
# List tasks - and needed again after moving or reinstalling Boring Stuff.
#
# Run with --uninstall to remove the shortcut, icon, launchers and Jump List
# again.

import argparse
import os
import shutil
import sys
from pathlib import Path

import pythoncom
import win32com.propsys.propsys as propsys
import win32com.propsys.pscon as pscon
import win32com.shell.shell as shell
import win32com.shell.shellcon as shellcon

from core.hotkey_labels import active_hotkeys, hotkey_label, in_parentheses
from core.icon import generate_icon as _generate_icon
from core.wrappers import Wrapper, command_path, missing_commands, remove_wrappers, wrapper_path, write_wrappers

APP_ID = "BoringStuff.Launcher"
DATA_DIR = Path.home() / ".boring-stuff"
ICON_PATH = DATA_DIR / "boring.ico"
SHORTCUT_PATH = DATA_DIR / "Boring.lnk"
# Pinning copies Boring.lnk here; the pinned icon runs the copy, not Boring.lnk.
PINNED_DIR = (
    Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    / "Microsoft"
    / "Internet Explorer"
    / "Quick Launch"
    / "User Pinned"
    / "TaskBar"
)
PINNED_SHORTCUT_PATH = PINNED_DIR / "Boring.lnk"
CMD_EXE = r"C:\Windows\System32\cmd.exe"

# The console commands start through a .bat launcher, which keeps the window
# open to read the output. Windowed apps ([project.gui-scripts]) start
# straight from their .exe, with no console.
WRAPPERS = [
    Wrapper("run_clipsave.bat", "clipsave"),
    Wrapper("run_b64d.bat", "b64d"),
    Wrapper("run_b64e.bat", "b64e"),
    Wrapper("run_background.bat", "background"),
    Wrapper("run_json_pretty.bat", "json-pretty"),
    Wrapper("run_json_minify.bat", "json-pretty", "-m", title="json-pretty -m"),
    Wrapper("run_email_extract.bat", "email-extract"),
]

# (display title in the Jump List, .bat or .exe to run, hover-tooltip command)
TASKS = [
    ("Boring admin", "boring-admin.exe", "boring-admin"),
    ("Text actions", "text-actions.exe", "text-actions"),  # windows first, then single commands
    ("Decode base64 (b64d)", "run_b64d.bat", "b64d"),
    ("Encode base64 (b64e)", "run_b64e.bat", "b64e"),
    ("Set background", "run_background.bat", "background"),
    ("Pretty-print JSON", "run_json_pretty.bat", "json-pretty"),
    ("Minify JSON", "run_json_minify.bat", "json-pretty -m"),
    ("Extract email content", "run_email_extract.bat", "email-extract"),
]


def needed_commands():
    """Every command the shortcut and the Jump List start."""
    exes = [target.removesuffix(".exe") for _title, target, _tip in TASKS if target.endswith(".exe")]
    return [wrapper.command for wrapper in WRAPPERS] + exes


def generate_icon():
    _generate_icon(ICON_PATH)


def make_link(target, description=None):
    """A shell link that runs `target`: a .bat launcher through cmd.exe, or
    a command's .exe directly."""
    link = pythoncom.CoCreateInstance(
        shell.CLSID_ShellLink, None, pythoncom.CLSCTX_INPROC_SERVER, shell.IID_IShellLinkW
    )
    if target.lower().endswith(".exe"):
        link.SetPath(str(command_path(target.removesuffix(".exe"))))
    else:
        link.SetPath(CMD_EXE)
        link.SetArguments(f'/c "{wrapper_path(target)}"')
    link.SetIconLocation(str(ICON_PATH), 0)
    link.SetWorkingDirectory(str(Path.home()))
    if description:
        # Shown as the hover tooltip in Explorer/the taskbar Jump List.
        link.SetDescription(description)
    return link


def set_title(link, title):
    store = link.QueryInterface(propsys.IID_IPropertyStore)
    store.SetValue(pscon.PKEY_Title, propsys.PROPVARIANTType(title))
    store.Commit()


def create_main_shortcut():
    link = make_link("run_clipsave.bat")
    link.SetDescription("Boring - clipsave")
    persist = link.QueryInterface(pythoncom.IID_IPersistFile)
    persist.Save(str(SHORTCUT_PATH), True)

    store = propsys.SHGetPropertyStoreFromParsingName(
        str(SHORTCUT_PATH), None, shellcon.GPS_READWRITE, propsys.IID_IPropertyStore
    )
    store.SetValue(pscon.PKEY_AppUserModel_ID, propsys.PROPVARIANTType(APP_ID))
    store.Commit()


def app_id_of(shortcut_path):
    store = propsys.SHGetPropertyStoreFromParsingName(
        str(shortcut_path), None, shellcon.GPS_DEFAULT, propsys.IID_IPropertyStore
    )
    return store.GetValue(pscon.PKEY_AppUserModel_ID).GetValue()


def refresh_pinned_shortcut():
    """If Boring is already pinned, update the pinned copy too - otherwise
    a re-run (after moving or reinstalling Boring Stuff) would leave the
    pinned icon starting the old launcher. Only a copy with our app id is
    replaced. Returns whether it was."""
    if not PINNED_SHORTCUT_PATH.is_file() or app_id_of(PINNED_SHORTCUT_PATH) != APP_ID:
        return False
    shutil.copyfile(SHORTCUT_PATH, PINNED_SHORTCUT_PATH)
    return True


def task_title(title, command, hotkeys):
    """The task's title, with its command's hotkey if it has one (issue
    #112) - not for a variant with an option of its own (json-pretty -m)."""
    if " " in command:
        return title
    return in_parentheses(title, hotkey_label(command, hotkeys))


def make_task_collection(entries):
    collection = pythoncom.CoCreateInstance(
        shell.CLSID_EnumerableObjectCollection, None, pythoncom.CLSCTX_INPROC_SERVER, shell.IID_IObjectCollection
    )
    for title, target, description in entries:
        task_link = make_link(target, description=description)
        set_title(task_link, title)
        collection.AddObject(task_link)
    return collection.QueryInterface(shell.IID_IObjectArray)


def register_jump_list():
    dest_list = pythoncom.CoCreateInstance(
        shell.CLSID_DestinationList, None, pythoncom.CLSCTX_INPROC_SERVER, shell.IID_ICustomDestinationList
    )
    dest_list.SetAppID(APP_ID)
    dest_list.BeginList()
    hotkeys = active_hotkeys()
    entries = [(task_title(title, tip, hotkeys), target, tip) for title, target, tip in TASKS]
    dest_list.AddUserTasks(make_task_collection(entries))
    dest_list.CommitList()


def uninstall():
    """Remove the registered Jump List, the pinned shortcut, the launchers
    and the generated icon. Deliberately does not touch BoringStuff.yml - removing
    someone's actual config (Pinterest board, wallpaper folder, etc.) is a
    separate decision, not a side effect of removing a taskbar shortcut.
    Windows has no supported API to un-pin a taskbar icon programmatically,
    so that step stays manual."""
    dest_list = pythoncom.CoCreateInstance(
        shell.CLSID_DestinationList, None, pythoncom.CLSCTX_INPROC_SERVER, shell.IID_ICustomDestinationList
    )
    dest_list.DeleteList(APP_ID)

    for path in (SHORTCUT_PATH, ICON_PATH):
        path.unlink(missing_ok=True)
    remove_wrappers(WRAPPERS)

    print("Removed the Jump List registration, shortcut, launchers and icon.")
    print("If it's still pinned, right-click it in the taskbar and choose 'Unpin from taskbar' to finish removing it.")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Set up (or remove) the Boring taskbar shortcut")
    parser.add_argument(
        "--uninstall",
        action="store_true",
        help="remove the shortcut, icon, launchers and Jump List instead of installing them",
    )
    args = parser.parse_args(argv)

    if args.uninstall:
        uninstall()
        return

    missing = missing_commands(needed_commands())
    if missing:
        print(f"Not installed: {', '.join(missing)} - run uv sync (or reinstall Boring Stuff) first.")
        sys.exit(1)

    generate_icon()
    write_wrappers(WRAPPERS)
    create_main_shortcut()
    register_jump_list()

    print(f"Shortcut created: {SHORTCUT_PATH}")
    if refresh_pinned_shortcut():
        print("Updated the pinned taskbar icon too.")
    else:
        print("Right-click it in Explorer and choose 'Pin to taskbar' to finish setup.")
    print(
        "Left-click on the pinned icon runs clipsave; right-click shows the "
        "Boring admin/Text actions/b64d/b64e/background/json-pretty/email-extract menu."
    )


if __name__ == "__main__":
    main()
