#! python3
# config-backup - back up and restore the boring-stuff settings through the
# cloud folder (issue #77), so a new computer doesn't have to answer every
# config prompt again and a lost ~/.boring-stuff loses nothing.
#
# config-backup                         copy BoringStuff.yml and usage.jsonl to
#                                       <cloud.folder>/config-backup/<computer>/
# config-backup --list                  the backups, by computer and date
# config-backup --restore               copy this computer's newest backup back
# config-backup --restore --from PC2    ... or another computer's
#
# Each backup is a timestamped copy (BoringStuff_2026-11-30_03-00-00.yml,
# usage_2026-11-30_03-00-00.jsonl) plus a "latest" copy of each file
# (BoringStuff_latest.yml, usage_latest.jsonl). Only the newest KEEP
# timestamped copies of each file are kept per computer. Every computer has
# its own subfolder, so two machines never overwrite each other's backups.
#
# --restore saves the current local files as BoringStuff.yml.bak /
# usage.jsonl.bak first and asks before overwriting anything. A restored
# config may name another computer's paths (cloud.folder, wallpaper folder) -
# check it in Boring admin afterwards.
#
# Runs nightly if you put `config-backup` in <cloud.folder>/toProcess.txt
# (see batch / batch-schedule). Configuration: the same cloud.folder as
# move-to/shared-drive/yt -c (core/cloud.py).

import argparse
import os
import platform
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

from core.cloud import load_cloud_folder
from core.configuration.user_conf import (
    DEFAULT_CONFIG_NAME,
    MissingConfigError,
    config_directory,
    write_atomically,
    yaml_handler,
)
from core.policy import ensure_allowed
from core.stats import USAGE_FILE_NAME, record_usage

BACKUP_FOLDER_NAME = "config-backup"
KEEP = 5
STAMP_FORMAT = "%Y-%m-%d_%H-%M-%S"
STAMP_PATTERN = r"\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}"
LATEST = "latest"
FILES = (DEFAULT_CONFIG_NAME, USAGE_FILE_NAME)  # the config first: it's what a backup is for


class BackupError(Exception):
    """A backup or restore that can't be done - the message is for the user."""


def computer_name():
    """This computer's name, safe as a folder name."""
    name = os.environ.get("COMPUTERNAME") or platform.node() or "unknown-computer"
    return re.sub(r'[\\/:*?"<>|\s]+', "_", name.strip()) or "unknown-computer"


def backup_name(file_name, stamp):
    """BoringStuff.yml + "2026-11-30_03-00-00" -> BoringStuff_2026-11-30_03-00-00.yml"""
    path = Path(file_name)
    return f"{path.stem}_{stamp}{path.suffix}"


def stamped_backups(folder, file_name):
    """{stamp: path} of the timestamped copies of `file_name` in `folder`,
    oldest first."""
    path = Path(file_name)
    pattern = re.compile(rf"^{re.escape(path.stem)}_({STAMP_PATTERN}){re.escape(path.suffix)}$")
    found = {}
    if folder.is_dir():
        for entry in folder.iterdir():
            match = pattern.match(entry.name)
            if match and entry.is_file():
                found[match.group(1)] = entry
    return dict(sorted(found.items()))


def backup(local_folder, backup_folder, now=None, keep=KEEP):
    """Copy the local files to `backup_folder`: a timestamped copy and a
    latest copy of each, then drop all but the newest `keep` timestamped
    copies. Returns the timestamped copies made."""
    if not (local_folder / DEFAULT_CONFIG_NAME).is_file():
        raise BackupError(f"Nothing to back up - {local_folder / DEFAULT_CONFIG_NAME} doesn't exist.")
    stamp = (now or datetime.now()).strftime(STAMP_FORMAT)
    backup_folder.mkdir(parents=True, exist_ok=True)
    made = []
    for file_name in FILES:
        source = local_folder / file_name
        if not source.is_file():
            continue
        copy = backup_folder / backup_name(file_name, stamp)
        shutil.copy2(source, copy)
        shutil.copy2(source, backup_folder / backup_name(file_name, LATEST))
        made.append(copy)
        for old in list(stamped_backups(backup_folder, file_name).values())[:-keep]:
            old.unlink()
    return made


def computers(root):
    """The computer subfolders of the backup root, sorted by name."""
    if not root.is_dir():
        return []
    return sorted((entry for entry in root.iterdir() if entry.is_dir()), key=lambda entry: entry.name.lower())


def newest_backup(folder):
    """(stamp, {file name: path}) of the newest config backup in `folder`,
    with the usage file of the same moment if there is one. None if the
    folder holds no config backup."""
    configs = stamped_backups(folder, DEFAULT_CONFIG_NAME)
    if configs:
        stamp = list(configs)[-1]
        files = {DEFAULT_CONFIG_NAME: configs[stamp]}
        usage = folder / backup_name(USAGE_FILE_NAME, stamp)
        if usage.is_file():
            files[USAGE_FILE_NAME] = usage
        return stamp, files
    latest = folder / backup_name(DEFAULT_CONFIG_NAME, LATEST)  # timestamped copies deleted by hand
    if latest.is_file():
        files = {DEFAULT_CONFIG_NAME: latest}
        usage = folder / backup_name(USAGE_FILE_NAME, LATEST)
        if usage.is_file():
            files[USAGE_FILE_NAME] = usage
        return LATEST, files
    return None


def check_config(path):
    """Refuse a backup that isn't a readable YAML mapping - restoring it
    would break every command."""
    try:
        data = yaml_handler().load(path.read_text(encoding="utf-8"))
    except Exception as error:  # noqa: BLE001 - any parse error means the same
        raise BackupError(f"{path} is not a readable config ({error}).") from error
    if data is not None and not isinstance(data, dict):
        raise BackupError(f"{path} is not a readable config (not a mapping of settings).")


def restore(files, local_folder):
    """Copy the backup `files` into `local_folder`, saving each local file
    that would be overwritten as <name>.bak first. Returns the .bak files."""
    check_config(files[DEFAULT_CONFIG_NAME])
    local_folder.mkdir(parents=True, exist_ok=True)
    saved = []
    for file_name, source in files.items():
        target = local_folder / file_name
        if target.is_file():
            bak = local_folder / f"{file_name}.bak"
            shutil.copy2(target, bak)
            saved.append(bak)
        write_atomically(target, source.read_text(encoding="utf-8"))
    return saved


def describe_stamp(stamp):
    if stamp == LATEST:
        return "latest copy"
    return datetime.strptime(stamp, STAMP_FORMAT).strftime("%Y-%m-%d %H:%M:%S")


def list_backups(root, this_computer):
    """Print the backups by computer, newest first."""
    folders = computers(root)
    if not folders:
        print(f"No backups yet in {root}.")
        return
    print(f"Backups in {root}:")
    for folder in folders:
        marker = "  (this computer)" if folder.name == this_computer else ""
        print(f"\n{folder.name}{marker}")
        stamps = list(stamped_backups(folder, DEFAULT_CONFIG_NAME))
        if not stamps and newest_backup(folder):
            stamps = [LATEST]
        if not stamps:
            print("  no backups")
        for stamp in reversed(stamps):
            print(f"  {describe_stamp(stamp)}")


def confirm(question):
    """True only for an explicit yes; no terminal attached means no."""
    try:
        answer = input(f"{question} [y/N]: ")
    except EOFError:
        return False
    return answer.strip().lower() in ("y", "yes")


def run_restore(root, source_computer, local_folder):
    folder = root / source_computer
    found = newest_backup(folder)
    if found is None:
        available = ", ".join(entry.name for entry in computers(root)) or "none"
        raise BackupError(
            f"No backup of {source_computer} in {root}. Computers with backups: {available}."
            " Pick one with --from <computer>."
        )
    stamp, files = found
    names = " and ".join(files)
    print(f"Restore {names} from {source_computer}, {describe_stamp(stamp)}, into {local_folder}.")
    print("The current local files are saved as .bak first.")
    if not confirm("Overwrite the local settings?"):
        print("Nothing restored.")
        return False
    saved = restore(files, local_folder)
    for bak in saved:
        print(f"Saved the previous file as {bak}")
    print(f"Restored {names}.")
    if source_computer != computer_name():
        print("The restored config came from another computer - check its folders in Boring admin.")
    return True


def build_parser():
    parser = argparse.ArgumentParser(
        prog="config-backup",
        description="Back up the boring-stuff settings to the cloud folder, list the backups, or restore one.",
    )
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--restore", action="store_true", help="copy the newest backup back into ~/.boring-stuff")
    action.add_argument("--list", action="store_true", help="show the backups by computer and date")
    parser.add_argument(
        "--from",
        dest="source",
        metavar="COMPUTER",
        help="with --restore: the computer whose backup to restore (default: this one)",
    )
    return parser


def main(argv=None):
    ensure_allowed("config-backup")
    record_usage("config-backup")
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.source and not args.restore:
        parser.error("--from only goes with --restore")

    try:
        cloud_folder = load_cloud_folder()
    except MissingConfigError as error:
        print(error)
        sys.exit(1)
    if not cloud_folder.is_dir():
        print(f"Configured cloud folder is not accessible: {cloud_folder}")
        sys.exit(1)

    root = cloud_folder / BACKUP_FOLDER_NAME
    this_computer = computer_name()
    local_folder = config_directory()
    try:
        if args.list:
            list_backups(root, this_computer)
        elif args.restore:
            run_restore(root, args.source or this_computer, local_folder)
        else:
            made = backup(local_folder, root / this_computer)
            print(f"Backed up {' and '.join(path.name for path in made)} to {root / this_computer}")
    except (BackupError, OSError) as error:
        print(error)
        sys.exit(1)


if __name__ == "__main__":
    main()
