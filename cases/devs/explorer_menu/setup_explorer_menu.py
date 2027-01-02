#! python3
# One-time setup for the "Boring" File Explorer right-click submenu:
#   - on files: move-to (share/output), daterename, plus negative, shrink,
#     mp4to3, splitfiles (.mp4, .pdf), email-extract, summarizator (documents),
#     epubconvert (.epub) and
#     daterename --exif, which only appear on their relevant extensions - see
#     FILE_ONLY_ITEMS_BY_EXTENSION below
#     (.msg also gets daterename --sent)
#   - on folders: move-to (share/output), makezip, joinfiles, daterename
#     (all three modes) and email-extract
#   - a "Boring - Summarize" shortcut in the user's "Send to" menu, which
#     summarizes every selected file into one summary (issue #85)
# Registered under HKCU (not HKLM/HKCR machine-wide), so no admin
# elevation is needed. Uses the same "B"-lettered icon as the taskbar
# shortcut (core/icon.py) - generated fresh (or regenerated) on every run.
#
# Windows 11's redesigned context menu hides classic entries like these
# under "Show more options" (or Shift+right-click) by default - a known,
# accepted limitation (see issue #58), not a bug in this script.
#
# Per-extension items are registered under
# HKCU\...\Classes\SystemFileAssociations\<ext>\shell, not directly under
# HKCU\...\Classes\<ext>\shell. Confirmed for real: when an extension has
# its own ProgID (e.g. .mp4 -> "VLC.mp4", whatever app is set as the
# default handler), Explorer builds that file's context menu by merging
# verbs from the ProgID, from SystemFileAssociations\<ext>, from "*", and
# from AllFilesystemObjects - never from "<ext>\shell" itself. A verb
# registered there sits in the registry looking correct (and passing a
# test that only checks the key exists) but never actually appears in
# the real menu. This bit mp4to3's entry silently since issue #58, and
# was only caught when splitfiles's entry didn't show up either - see
# issue #67.
#
# Every item starts a .bat launcher, written to ~/.boring-stuff/wrappers/
# and pointing at the commands of the Python that runs this setup
# (core/wrappers.py, issue #115) - so it works from a git clone and after
# `uv tool install`. Re-run it after moving or reinstalling Boring Stuff.
#
# An item shows its command's global hotkey, if it has one (issue #112);
# boring-setup hotkeys refreshes the labels.
#
# Run: boring-setup explorer-menu
# Run with --uninstall to remove the registered menu and launchers again.

import argparse
import os
import sys
import winreg
from pathlib import Path

from core.hotkey_labels import active_hotkeys, hotkey_label, in_parentheses
from core.icon import generate_icon
from core.wrappers import Wrapper, missing_commands, remove_wrappers, wrapper_path, write_wrappers

ICON_PATH = Path.home() / ".boring-stuff" / "boring.ico"

SUBMENU_NAME = "Boring"
SUBMENU_LABEL = "Boring"

# Image extensions "daterename --exif" shows up on - the formats that
# carry EXIF capture dates (see issue #75).
EXIF_EXTENSIONS = [".jpg", ".jpeg", ".heic", ".tif", ".tiff"]

# Document types "summarizator" can read (its EXTRACTORS - see issue #80).
SUMMARIZE_EXTENSIONS = [
    ".txt", ".md", ".pdf", ".docx", ".msg", ".eml", ".html", ".htm", ".rtf",
    # issue #81
    ".srt", ".vtt", ".log", ".csv", ".json", ".xml", ".yaml", ".yml", ".xlsx", ".odt", ".pptx",
    # issue #82
    ".epub",
]  # fmt: skip

# Pictures and videos "shrink" makes a smaller copy of (issue #76) - its
# IMAGE_EXTENSIONS and VIDEO_EXTENSIONS.
SHRINK_EXTENSIONS = [".jpg", ".jpeg", ".png", ".webp", ".heic", ".mp4", ".mov"]

# Books "epubconvert" turns into PDF and Markdown (issue #143).
EPUB_EXTENSIONS = [".epub"]

# Extensions "negative" shows up on - a reasonable common set, not
# exhaustive of everything Pillow can actually open (see issue #58).
NEGATIVE_EXTENSIONS = [".jpg", ".jpeg", ".png", ".bmp", ".gif"]

# "Send to" passes all the selected files to one process (the Boring menu
# starts one process per file), and is offered on every file type - so this
# is the way to summarize a mixed selection into one summary (issue #85).
SENDTO_DIR = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming")) / "Microsoft" / "Windows" / "SendTo"
SENDTO_LABEL = "Boring - Summarize"
SENDTO_BAT = "run_summarizator_many.bat"

# Shared by both the "*" (every file) and "Directory" (every folder)
# registrations - same two commands, same .bat wrappers either way.
MOVE_ITEMS = [
    ("MoveToShare", "Move to share", "run_move_to_share.bat"),
    ("MoveToOutput", "Move to output", "run_move_to_output.bat"),
]

DATE_RENAME_ITEM = ("DateRename", "Rename with date", "run_daterename.bat")
DATE_RENAME_EXIF_ITEM = ("DateRenameExif", "Rename with photo date (EXIF)", "run_daterename_exif.bat")

DATE_RENAME_SENT_ITEM = ("DateRenameSent", "Rename with date (sent)", "run_daterename_sent.bat")
EMAIL_EXTRACT_ITEM = ("EmailExtract", "Extract email (email-extract)", "run_email_extract_file.bat")

# Every file gets the move items plus "Rename with date".
FILE_ITEMS = MOVE_ITEMS + [DATE_RENAME_ITEM]

# Folders get the move items plus makezip, joinfiles, the daterename modes
# and email-extract (both email items work on every .msg in the folder) -
# a separate list, since "*" (files) must not get makezip or joinfiles (it
# joins a folder's files), and the EXIF and email items on files are limited
# to their extensions.
DIRECTORY_ITEMS = MOVE_ITEMS + [
    ("MakeZip", "Make a zip version", "run_makezip.bat"),
    ("Joinfiles", "Join files (joinfiles)", "run_joinfiles.bat"),
    DATE_RENAME_ITEM,
    DATE_RENAME_EXIF_ITEM,
    DATE_RENAME_SENT_ITEM,
    EMAIL_EXTRACT_ITEM,
]


# extension -> list of (subkey_name, label, bat_filename) - file-only
# items, scoped to where they're actually useful.
# An extension can appear in more than one group (.jpg gets both
# negative and the EXIF rename), so the lists are merged, not overwritten.
def build_file_only_items():
    groups = [
        ([".mp4"], ("Mp4to3", "Extract mp3 (mp4to3)", "run_mp4to3.bat")),
        ([".mp4", ".pdf"], ("Splitfiles", "Split into parts (splitfiles)", "run_splitfiles.bat")),
        ([".msg"], DATE_RENAME_SENT_ITEM),
        ([".msg"], EMAIL_EXTRACT_ITEM),
        (SUMMARIZE_EXTENSIONS, ("Summarizator", "Summarize (summarizator)", "run_summarizator.bat")),
        (NEGATIVE_EXTENSIONS, ("Negative", "Invert to negative", "run_negative.bat")),
        (SHRINK_EXTENSIONS, ("Shrink", "Shrink for sharing", "run_shrink.bat")),
        (EPUB_EXTENSIONS, ("EpubConvert", "Convert to PDF and Markdown", "run_epubconvert.bat")),
        (EXIF_EXTENSIONS, DATE_RENAME_EXIF_ITEM),
    ]
    items = {}
    for extensions, item in groups:
        for extension in extensions:
            items.setdefault(extension, []).append(item)
    return items


FILE_ONLY_ITEMS_BY_EXTENSION = build_file_only_items()

# The launcher behind each item, by its file name.
WRAPPERS = [
    Wrapper("run_move_to_share.bat", "move-to", '-s "%~1"', title="move-to -s"),
    Wrapper("run_move_to_output.bat", "move-to", '-o "%~1"', title="move-to -o"),
    Wrapper("run_daterename.bat", "daterename", '"%~1"'),
    Wrapper("run_daterename_exif.bat", "daterename", '--exif "%~1"', title="daterename --exif"),
    Wrapper("run_daterename_sent.bat", "daterename", '--sent "%~1"', title="daterename --sent"),
    Wrapper("run_makezip.bat", "makezip", '"%~1"'),
    Wrapper("run_joinfiles.bat", "joinfiles", '"%~1"'),
    Wrapper("run_mp4to3.bat", "mp4to3", '"%~1"'),
    Wrapper("run_splitfiles.bat", "splitfiles", '"%~1"'),
    Wrapper("run_email_extract_file.bat", "email-extract", '"%~1"'),
    Wrapper("run_negative.bat", "negative", '"%~1"'),
    Wrapper("run_shrink.bat", "shrink", '"%~1"'),
    Wrapper("run_epubconvert.bat", "epubconvert", '"%~1"'),
    Wrapper(
        "run_summarizator.bat",
        "summarizator",
        '--collect "%~1"',
        comments=(
            "Explorer starts this once per selected file - the first one collects the",
            "other paths, the rest hand theirs over and exit with code 3 (see issue #85).",
        ),
        handed_over_exit_code=3,
    ),
    Wrapper(
        SENDTO_BAT,
        "summarizator",
        "%*",
        comments=('"Send to" target: all selected files arrive as arguments of one call.',),
    ),
]


def typed_submenu_name():
    """Verb key for the per-extension submenu. It must differ from
    SUBMENU_NAME: when "*" and SystemFileAssociations\\<ext> both have a
    "Boring" key, Explorer merges them into a single menu entry that takes
    its label from one key and its items from the other - so a .jpg showed
    only the "*" items, never "Invert to negative" (confirmed for real)."""
    return f"{SUBMENU_NAME}ByType"


def applies_to_all_except(extensions):
    """AQS filter for a verb's AppliesTo value - hides the "*" submenu on
    extensions that get their own (complete) per-extension submenu, so
    those files show exactly one "Boring" entry."""
    clauses = " OR ".join(f"System.FileExtension:={extension}" for extension in extensions)
    return f"NOT ({clauses})"


WRAPPERS_BY_FILE = {wrapper.file_name: wrapper for wrapper in WRAPPERS}


def item_label(label, bat_filename, hotkeys):
    """The item's label, with its command's hotkey if it has one (issue
    #112) - only for an item that runs the command as the hotkey does, not
    a variant with an option of its own (move-to -s, daterename --exif)."""
    wrapper = WRAPPERS_BY_FILE.get(bat_filename)
    if wrapper is None or wrapper.title:
        return label
    return in_parentheses(label, hotkey_label(wrapper.command, hotkeys))


def register_boring_submenu(class_key_path, items, verb_name=None, applies_to=None, hotkeys=None):
    """Create HKCU\\Software\\Classes\\<class_key_path>\\shell\\<verb_name>
    (default SUBMENU_NAME) as a cascading submenu labelled SUBMENU_LABEL,
    containing `items` - a list of (subkey_name, label, bat_filename) -
    each pointing at its .bat wrapper. MUIVerb + an empty SubCommands value
    is the standard registry mechanism for a cascading (as opposed to
    single-click) shell verb. `applies_to` sets an optional AppliesTo
    filter on it. `hotkeys` ({command: hotkey}) adds each command's hotkey
    to its label."""
    submenu_key_path = f"Software\\Classes\\{class_key_path}\\shell\\{verb_name or SUBMENU_NAME}"
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, submenu_key_path) as submenu_key:
        winreg.SetValueEx(submenu_key, "MUIVerb", 0, winreg.REG_SZ, SUBMENU_LABEL)
        winreg.SetValueEx(submenu_key, "SubCommands", 0, winreg.REG_SZ, "")
        # Without this, Explorer hides the submenu when more than 15 files are
        # selected. Confirmed for real: it is needed only here, not on the
        # items inside (issue #188).
        winreg.SetValueEx(submenu_key, "MultiSelectModel", 0, winreg.REG_SZ, "Player")
        winreg.SetValueEx(submenu_key, "Icon", 0, winreg.REG_SZ, str(ICON_PATH))
        if applies_to:
            winreg.SetValueEx(submenu_key, "AppliesTo", 0, winreg.REG_SZ, applies_to)

    for subkey_name, label, bat_filename in items:
        item_key_path = f"{submenu_key_path}\\shell\\{subkey_name}"
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, item_key_path) as item_key:
            winreg.SetValueEx(item_key, "MUIVerb", 0, winreg.REG_SZ, item_label(label, bat_filename, hotkeys or {}))
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, f"{item_key_path}\\command") as command_key:
            bat_path = wrapper_path(bat_filename)
            winreg.SetValueEx(command_key, None, 0, winreg.REG_SZ, f'"{bat_path}" "%1"')


def system_file_association_key(extension):
    """SystemFileAssociations\\<ext> is the merge point Explorer actually
    reads for a per-extension verb, regardless of which app is the
    extension's default handler - see the module docstring."""
    return f"SystemFileAssociations\\{extension}"


def sendto_shortcut_path():
    return SENDTO_DIR / f"{SENDTO_LABEL}.lnk"


def create_sendto_shortcut():
    """A .lnk in the Send to folder pointing at the .bat wrapper, with the
    Boring icon - built with IShellLink, like setup_taskbar_icon.py."""
    import pythoncom
    from win32com.shell import shell

    link = pythoncom.CoCreateInstance(
        shell.CLSID_ShellLink, None, pythoncom.CLSCTX_INPROC_SERVER, shell.IID_IShellLinkW
    )
    link.SetPath(str(wrapper_path(SENDTO_BAT)))
    link.SetIconLocation(str(ICON_PATH), 0)
    link.SetWorkingDirectory(str(Path.home()))
    link.SetDescription("Summarize the selected files into one summary (summarizator)")
    SENDTO_DIR.mkdir(parents=True, exist_ok=True)
    link.QueryInterface(pythoncom.IID_IPersistFile).Save(str(sendto_shortcut_path()), True)


def remove_sendto_shortcut():
    sendto_shortcut_path().unlink(missing_ok=True)


def register_all():
    generate_icon(ICON_PATH)
    write_wrappers(WRAPPERS)
    # Start clean, so keys from an older layout (e.g. the colliding
    # per-extension "Boring" key - see typed_submenu_name()) or from
    # since-removed items don't linger after a re-run.
    remove_registrations()
    hotkeys = active_hotkeys()
    register_boring_submenu(
        "*", FILE_ITEMS, applies_to=applies_to_all_except(FILE_ONLY_ITEMS_BY_EXTENSION), hotkeys=hotkeys
    )
    register_boring_submenu("Directory", DIRECTORY_ITEMS, hotkeys=hotkeys)
    for extension, items in FILE_ONLY_ITEMS_BY_EXTENSION.items():
        # The "*" submenu is hidden on these extensions, so this one
        # carries the general file items too.
        register_boring_submenu(
            system_file_association_key(extension), FILE_ITEMS + items, verb_name=typed_submenu_name(), hotkeys=hotkeys
        )
    create_sendto_shortcut()


def is_registered():
    """Whether the Boring menu is set up - boring-setup hotkeys refreshes it
    only then (issue #112)."""
    try:
        winreg.OpenKey(winreg.HKEY_CURRENT_USER, f"Software\\Classes\\Directory\\shell\\{SUBMENU_NAME}").Close()
        return True
    except OSError:
        return False


def delete_key_tree(root, path):
    """Recursively delete a registry key and everything under it - winreg
    has no built-in recursive delete. Safe to call on a key that doesn't
    exist (no-op)."""
    try:
        with winreg.OpenKey(root, path) as key:
            while True:
                try:
                    subkey_name = winreg.EnumKey(key, 0)
                except OSError:
                    break
                delete_key_tree(root, f"{path}\\{subkey_name}")
        winreg.DeleteKey(root, path)
    except FileNotFoundError:
        pass


def remove_registrations():
    delete_key_tree(winreg.HKEY_CURRENT_USER, f"Software\\Classes\\*\\shell\\{SUBMENU_NAME}")
    delete_key_tree(winreg.HKEY_CURRENT_USER, f"Software\\Classes\\Directory\\shell\\{SUBMENU_NAME}")
    for extension in FILE_ONLY_ITEMS_BY_EXTENSION:
        key = system_file_association_key(extension)
        delete_key_tree(winreg.HKEY_CURRENT_USER, f"Software\\Classes\\{key}\\shell\\{typed_submenu_name()}")
        # The per-extension submenu used to share the "*" key name - see
        # typed_submenu_name().
        delete_key_tree(winreg.HKEY_CURRENT_USER, f"Software\\Classes\\{key}\\shell\\{SUBMENU_NAME}")
        # Clean up a menu registered under the old, pre-#67-fix location
        # too, for anyone who ran this script before the fix.
        delete_key_tree(winreg.HKEY_CURRENT_USER, f"Software\\Classes\\{extension}\\shell\\{SUBMENU_NAME}")


def uninstall():
    remove_registrations()
    remove_sendto_shortcut()
    remove_wrappers(WRAPPERS)
    print(f"Removed the '{SUBMENU_LABEL}' Explorer context menu and the '{SENDTO_LABEL}' Send to shortcut.")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Set up (or remove) the 'Boring' Explorer right-click submenu")
    parser.add_argument(
        "--uninstall", action="store_true", help="remove the registered menu and launchers instead of installing them"
    )
    args = parser.parse_args(argv)

    if args.uninstall:
        uninstall()
        return

    missing = missing_commands(wrapper.command for wrapper in WRAPPERS)
    if missing:
        print(f"Not installed: {', '.join(missing)} - run uv sync (or reinstall Boring Stuff) first.")
        sys.exit(1)

    register_all()
    print(f"Registered the '{SUBMENU_LABEL}' Explorer context menu (files and folders).")
    print(f"Added '{SENDTO_LABEL}' to the 'Send to' menu.")
    print("On Windows 11, look under 'Show more options' (or Shift+right-click) - see issue #58.")


if __name__ == "__main__":
    main()
