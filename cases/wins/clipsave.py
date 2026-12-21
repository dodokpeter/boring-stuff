#! python3
# clipsave - Save clipboard content to a timestamped file/copy in your
# Downloads folder. Auto-detects the type, no prompt needed:
#   - image                -> <timestamp>.png
#   - text                 -> <timestamp>.txt
#   - a copied file        -> <timestamp> <original name> (copied as-is)
#   - a copied folder      -> <timestamp> <folder name>.zip
#
# clipsave

import os
import shutil
import sys
import zipfile
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageGrab

from core.files import unique_path
from core.policy import ensure_allowed
from core.stats import record_usage


def report_saved(action, path):
    print(f"{action}: {path.name}")
    print(f"Folder: {path.parent}")


def get_clipboard_text():
    import tkinter as tk

    root = tk.Tk()
    root.withdraw()
    try:
        return root.clipboard_get()
    except tk.TclError:
        return None
    finally:
        root.destroy()


def zip_folder(source, archive):
    """Zip `source` into `archive` as "<folder name>/...". Returns the
    files and folders that couldn't be read (a file another program has
    locked, such as NTUSER.DAT in a home folder): they are left out and the
    rest is zipped. The archive is never added to itself: a copied folder
    can hold Downloads (your home folder, say), and shutil.make_archive
    would then zip the growing archive into itself until the disk is full.
    If the archive can't be written (a full disk), the partial one is
    deleted and the error raised."""
    skip = os.path.normcase(os.path.abspath(archive))
    unreadable = []
    try:
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
            for folder, dirs, files in os.walk(source, onerror=lambda error: unreadable.append(error.filename)):
                dirs.sort()
                relative = Path(source.name) / Path(folder).relative_to(source)
                if folder != str(source):
                    zf.write(folder, relative.as_posix())
                for name in sorted(files):
                    path = os.path.join(folder, name)
                    if os.path.normcase(os.path.abspath(path)) == skip:
                        continue
                    try:
                        with open(path, "rb"):
                            pass  # can it be read at all? ZipFile.write would raise half-way
                    except OSError:
                        unreadable.append(path)
                        continue
                    zf.write(path, (relative / name).as_posix())
    except BaseException:
        Path(archive).unlink(missing_ok=True)
        raise
    return unreadable


def report_unreadable(unreadable, shown=10):
    if not unreadable:
        return
    print(f"Left out {len(unreadable)} that could not be read (in use or not allowed):")
    for path in unreadable[:shown]:
        print(f"  {path}")
    if len(unreadable) > shown:
        print(f"  ... and {len(unreadable) - shown} more")


def save_clipboard_files(paths, downloads, timestamp):
    saved_any = False
    for raw_path in paths:
        source = Path(raw_path)
        if not source.exists():
            print(f"Skipping '{source}': no longer exists.")
            continue

        if source.is_dir():
            archive_path = unique_path(downloads / f"{timestamp} {source.name}.zip")
            try:
                unreadable = zip_folder(source, archive_path)
            except OSError as error:
                print(f"Could not zip '{source}': {error}")
                continue
            report_saved("Zipped folder", archive_path)
            report_unreadable(unreadable)
        else:
            dest = unique_path(downloads / f"{timestamp} {source.name}")
            shutil.copy2(source, dest)
            report_saved("Copied file", dest)
        saved_any = True

    return saved_any


def main():
    ensure_allowed("clipsave")
    record_usage("clipsave")
    downloads = Path.home() / "Downloads"
    downloads.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y-%m-%d %H-%M-%S")

    clip_content = ImageGrab.grabclipboard()

    if isinstance(clip_content, Image.Image):
        path = unique_path(downloads / f"{timestamp}.png")
        clip_content.save(path)
        report_saved("Saved image", path)
        return

    if isinstance(clip_content, list) and clip_content:
        if save_clipboard_files(clip_content, downloads, timestamp):
            return

    text = get_clipboard_text()
    if text:
        path = unique_path(downloads / f"{timestamp}.txt")
        path.write_text(text, encoding="utf-8")
        report_saved("Saved text", path)
        return

    print("Clipboard is empty or contains unsupported content.")
    sys.exit(1)


if __name__ == "__main__":
    main()
