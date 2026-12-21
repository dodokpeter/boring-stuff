#! python3
# One-time setup for a "Boring" taskbar shortcut:
#   - generates a B-lettered icon
#   - creates Boring.lnk, whose default target runs clipsave
#   - registers a Jump List (right-click menu) with Boring admin, Text
#     actions (issue #123) and the b64d/b64e/qr/qrd/background/json-pretty/json-pretty -m/email-extract tasks,
#     each with its command's global hotkey if it has one (issue #112)
#   - below a separator, last week's 3 most-used commands, refreshed every
#     Monday by a scheduled task it registers (weekly_top.py, issue #53)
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
# Run with --uninstall to remove the shortcut, icon, launchers, Jump List
# and the weekly task again.

import argparse
import os
import shutil
import sys
from importlib.metadata import entry_points
from pathlib import Path

import pythoncom
import win32com.propsys.propsys as propsys
import win32com.propsys.pscon as pscon
import win32com.shell.shell as shell
import win32com.shell.shellcon as shellcon

from cases.devs.taskbar import weekly_top
from core.hotkey_labels import active_hotkeys, hotkey_label, in_parentheses
from core.icon import generate_icon as _generate_icon
from core.wrappers import (
    Wrapper,
    command_path,
    missing_commands,
    remove_wrappers,
    wrapper_path,
    wrappers_folder,
    write_wrappers,
)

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
    Wrapper("run_qr.bat", "qr"),
    Wrapper("run_qrd.bat", "qrd"),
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
    ("QR code from clipboard (qr)", "run_qr.bat", "qr"),
    ("Read QR code from clipboard (qrd)", "run_qrd.bat", "qrd"),
    ("Set background", "run_background.bat", "background"),
    ("Pretty-print JSON", "run_json_pretty.bat", "json-pretty"),
    ("Minify JSON", "run_json_minify.bat", "json-pretty -m"),
    ("Extract email content", "run_email_extract.bat", "email-extract"),
]

TOP_WRAPPER_PREFIX = "top_"  # launchers for the weekly top commands (issue #53)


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
    for entry in entries:
        if entry is None:
            collection.AddObject(make_separator())
            continue
        title, target, description = entry
        task_link = make_link(target, description=description)
        set_title(task_link, title)
        collection.AddObject(task_link)
    return collection.QueryInterface(shell.IID_IObjectArray)


def make_separator():
    link = pythoncom.CoCreateInstance(
        shell.CLSID_ShellLink, None, pythoncom.CLSCTX_INPROC_SERVER, shell.IID_IShellLinkW
    )
    store = link.QueryInterface(propsys.IID_IPropertyStore)
    store.SetValue(pscon.PKEY_AppUserModel_IsDestListSeparator, propsys.PROPVARIANTType(True))
    store.Commit()
    return link


def gui_commands():
    """The windowed apps ([project.gui-scripts]): started from their .exe."""
    return {entry.name for entry in entry_points(group="gui_scripts") if entry.value.startswith("cases.")}


def top_target(command, gui):
    if command in gui:
        return f"{command}.exe"
    return f"{TOP_WRAPPER_PREFIX}{command}.bat"


def jump_list_entries(hotkeys, top, gui):
    """(title, target, tooltip) of every task, None for the separator: the
    fixed tasks, without the ones that are among `top`, then `top` - each
    command shows up once (issue #53)."""
    titles = {tip: title for title, _target, tip in TASKS}
    entries = [(task_title(title, tip, hotkeys), target, tip) for title, target, tip in TASKS if tip not in top]
    if top:
        entries.append(None)
        for command in top:
            title = task_title(titles.get(command, command), command, hotkeys)
            entries.append((title, top_target(command, gui), command))
    return entries


def write_top_wrappers(top, gui):
    """Launchers for the top commands that run in a console - the old
    ones go."""
    for old in wrappers_folder().glob(f"{TOP_WRAPPER_PREFIX}*.bat"):
        old.unlink(missing_ok=True)
    write_wrappers([Wrapper(top_target(command, gui), command) for command in top if command not in gui])


def register_jump_list(top=None):
    """Register the Jump List; `top` defaults to the saved weekly top
    commands."""
    top = weekly_top.saved_top() if top is None else top
    gui = gui_commands()
    write_top_wrappers(top, gui)
    dest_list = pythoncom.CoCreateInstance(
        shell.CLSID_DestinationList, None, pythoncom.CLSCTX_INPROC_SERVER, shell.IID_ICustomDestinationList
    )
    dest_list.SetAppID(APP_ID)
    dest_list.BeginList()
    entries = jump_list_entries(active_hotkeys(), top, gui)
    dest_list.AddUserTasks(make_task_collection(entries))
    dest_list.CommitList()


def uninstall():
    """Remove the registered Jump List, the pinned shortcut, the launchers
    and the generated icon. Deliberately does not touch BoringStuff.yml - removing
    someone's actual config (wallpaper folder, cloud folder, etc.) is a
    separate decision, not a side effect of removing a taskbar shortcut.
    Windows has no supported API to un-pin a taskbar icon programmatically,
    so that step stays manual."""
    dest_list = pythoncom.CoCreateInstance(
        shell.CLSID_DestinationList, None, pythoncom.CLSCTX_INPROC_SERVER, shell.IID_ICustomDestinationList
    )
    dest_list.DeleteList(APP_ID)

    for path in (SHORTCUT_PATH, ICON_PATH):
        path.unlink(missing_ok=True)
    write_top_wrappers([], set())
    remove_wrappers(WRAPPERS)
    weekly_top.remove_task()
    weekly_top.remove_state()

    print("Removed the Jump List registration, shortcut, launchers, icon and the weekly task.")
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
    try:
        weekly_top.install_task()
        weekly = "Every Monday the last items of the Jump List become last week's 3 most-used commands."
    except RuntimeError as error:
        weekly = f"Couldn't register the weekly Jump List task: {error}"

    print(f"Shortcut created: {SHORTCUT_PATH}")
    if refresh_pinned_shortcut():
        print("Updated the pinned taskbar icon too.")
    else:
        print("Right-click it in Explorer and choose 'Pin to taskbar' to finish setup.")
    print(
        "Left-click on the pinned icon runs clipsave; right-click shows the "
        "Boring admin/Text actions/b64d/b64e/qr/qrd/background/json-pretty/email-extract menu."
    )
    print(weekly)


if __name__ == "__main__":
    main()
