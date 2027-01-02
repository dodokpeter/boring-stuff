#! python3
# daterename - prefix files with their date, keeping the original name:
#   IMG_4821.jpg  ->  2026-09-26_14-05-33_IMG_4821.jpg
#
# daterename <file|folder>             date = file modification time (default)
# daterename --created <file|folder>   date = file creation time
# daterename --exif <file|folder>      date = EXIF DateTimeOriginal (photos);
#                                       files without it fall back to the
#                                       modification time and are counted
#                                       in the summary
# daterename --sent <file|folder>      date = when the .msg email was sent;
#                                       on a folder, only .msg files are
#                                       renamed. An email without a sent date
#                                       is left alone (issue #188)
# daterename --dry-run ...             print "old -> new", rename nothing
#
# On a folder, every file directly in it is renamed (not recursively).
# Modification time is the default because Windows resets a file's
# creation time when it's copied - a photo downloaded from a phone gets
# the download date as its creation time.
#
# Idempotent: a file whose name already starts with a date prefix is
# skipped, so running it twice never double-prefixes. A name that's
# already taken gets a "(1)", "(2)", ... suffix (same as clipsave/move-to)
# - nothing is ever overwritten. The prefix format is an optional
# preference, daterename.format in BoringStuff.yml. See issue #75.

import argparse
import sys
from datetime import datetime
from pathlib import Path

from core.configuration.settings import read, setting
from core.configuration.user_conf import load_config
from core.files import unique_path
from core.policy import ensure_allowed
from core.stats import record_usage

DEFAULT_FORMAT = setting("daterename.format").default

# Windows Explorer housekeeping files - renaming them would break the
# folder's view settings / thumbnail cache.
SKIPPED_NAMES = {"desktop.ini", "thumbs.db"}

EXIF_IFD = 0x8769
EXIF_DATETIME_ORIGINAL = 36867
EXIF_DATE_FORMAT = "%Y:%m:%d %H:%M:%S"

SOURCE_MODIFIED = "modified"
SOURCE_CREATED = "created"
SOURCE_EXIF = "exif"
SOURCE_SENT = "sent"


class NoSentDate(Exception):
    """The email was never sent (a draft), so it has no sent date."""


def load_format():
    """daterename.format is an optional preference - a missing key just
    falls back to DEFAULT_FORMAT instead of being prompted for."""
    return read(load_config(None), "daterename.format")


def has_date_prefix(name, date_format):
    """True if `name` already starts with "<date in date_format>_". Each
    "_" is tried, because a date's length can vary ("%d %B %Y": "05 May
    2026" is shorter than "05 September 2026")."""
    position = name.find("_")
    while position > 0:
        try:
            datetime.strptime(name[:position], date_format)
            return True
        except ValueError:
            position = name.find("_", position + 1)
    return False


def modified_time(path):
    return datetime.fromtimestamp(path.stat().st_mtime)


def created_time(path):
    stat = path.stat()
    # st_birthtime is the real creation time (Windows, macOS, newer
    # Linux); st_ctime is the creation time on Windows anyway.
    return datetime.fromtimestamp(getattr(stat, "st_birthtime", stat.st_ctime))


def exif_time(path):
    """The photo's EXIF DateTimeOriginal, or None if the file isn't an
    image Pillow can read or has no such tag."""
    from PIL import Image

    try:
        with Image.open(path) as image:
            value = image.getexif().get_ifd(EXIF_IFD).get(EXIF_DATETIME_ORIGINAL)
    except (OSError, ValueError):  # not an image Pillow can read (UnidentifiedImageError is an OSError)
        return None
    if not value:
        return None
    try:
        return datetime.strptime(str(value).strip("\x00 "), EXIF_DATE_FORMAT)
    except ValueError:
        return None


def is_email(path):
    return path.suffix.lower() == ".msg"


def sent_time(path):
    """When the .msg email was sent, in local time. Raises NoSentDate for a
    draft or an empty date, and OSError for a file that can't be read as an
    email."""
    import extract_msg
    from extract_msg.null_date import NullDate

    try:
        message = extract_msg.Message(str(path), delayAttachments=True)
        try:
            sent = message.date
        finally:
            message.close()  # Windows can't rename an open file
    except Exception as error:  # extract_msg raises many types for a broken file
        raise OSError(f"can't be read as an email: {error}") from error
    # An empty date is a NullDate (year 4500), or the start of Windows time.
    if sent is None or isinstance(sent, NullDate) or sent.year <= 1601:
        raise NoSentDate
    return sent.astimezone().replace(tzinfo=None) if sent.tzinfo else sent


def date_for(path, source):
    """Return (date, used_fallback) for `path` under the given source."""
    if source == SOURCE_SENT:
        return sent_time(path), False
    if source == SOURCE_CREATED:
        return created_time(path), False
    if source == SOURCE_EXIF:
        taken = exif_time(path)
        if taken is not None:
            return taken, False
        return modified_time(path), True
    return modified_time(path), False


def files_to_rename(target, source=SOURCE_MODIFIED):
    if target.is_file():
        return [target]
    return sorted(
        (
            p
            for p in target.iterdir()
            if p.is_file() and p.name.lower() not in SKIPPED_NAMES and (source != SOURCE_SENT or is_email(p))
        ),
        key=lambda p: p.name.lower(),
    )


def rename_files(files, source, date_format, dry_run=False):
    """Rename `files` and return a summary dict with renamed / skipped /
    failed / exif_fallback / no_sent_date counts."""
    summary = {"renamed": 0, "skipped": 0, "failed": 0, "exif_fallback": 0, "no_sent_date": 0}
    for path in files:
        if has_date_prefix(path.name, date_format):
            print(f"Skipped (already dated): {path.name}")
            summary["skipped"] += 1
            continue
        try:
            date, used_fallback = date_for(path, source)
            target = unique_path(path.with_name(f"{date.strftime(date_format)}_{path.name}"))
            if not dry_run:
                path.rename(target)
        except NoSentDate:
            print(f"Not renamed (no sent date): {path.name}")
            summary["no_sent_date"] += 1
            continue
        except OSError as error:
            print(f"Failed: {path.name} ({error})")
            summary["failed"] += 1
            continue
        if used_fallback:
            summary["exif_fallback"] += 1
        print(f"{path.name} -> {target.name}")
        summary["renamed"] += 1
    return summary


def format_summary(summary, dry_run=False):
    verb = "Would rename" if dry_run else "Renamed"
    text = f"{verb} {summary['renamed']}, skipped {summary['skipped']}, failed {summary['failed']}."
    if summary["exif_fallback"]:
        noun = "file" if summary["exif_fallback"] == 1 else "files"
        text += f"\n{summary['exif_fallback']} {noun} without EXIF, used file modification time."
    if summary["no_sent_date"]:
        noun = "email" if summary["no_sent_date"] == 1 else "emails"
        text += f"\n{summary['no_sent_date']} {noun} without a sent date, not renamed."
    return text


def main(argv=None):
    ensure_allowed("daterename")
    record_usage("daterename")
    parser = argparse.ArgumentParser(description="Prefix files with their date, keeping the original name")
    source_group = parser.add_mutually_exclusive_group()
    source_group.add_argument("--created", action="store_true", help="use the file creation time")
    source_group.add_argument("--exif", action="store_true", help="use the photo EXIF date (else modification time)")
    source_group.add_argument(
        "--sent", action="store_true", help="use the date a .msg email was sent (only .msg files)"
    )
    parser.add_argument("--dry-run", action="store_true", help="print the new names without renaming anything")
    parser.add_argument("path", nargs="+", help="a file, or a folder whose files to rename")
    args = parser.parse_args(argv)

    target = Path(" ".join(args.path)).resolve()
    if not target.exists():
        print(f"'{target}' does not exist.")
        sys.exit(1)

    if args.sent:
        source = SOURCE_SENT
    else:
        source = SOURCE_CREATED if args.created else SOURCE_EXIF if args.exif else SOURCE_MODIFIED
    if source == SOURCE_SENT and target.is_file() and not is_email(target):
        print(f"'{target}' is not a .msg file.")
        sys.exit(1)
    summary = rename_files(files_to_rename(target, source), source, load_format(), dry_run=args.dry_run)
    print(format_summary(summary, dry_run=args.dry_run))
    if summary["failed"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
