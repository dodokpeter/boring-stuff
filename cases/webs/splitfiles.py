#! python3
# splitfiles - split a large file into parts, dispatching on file type.
# The counterpart of joinfiles: it produces the pieces joinfiles can put
# back together.
#
# splitfiles <file.mp4>          prompt for the part length in minutes
# splitfiles <file.mp4> -m 45    split into 45-minute parts, no prompt
# splitfiles <file.pdf>          prompt for the pages per part
# splitfiles <file.pdf> -p 20    split into 20-page parts, no prompt
#
# .mp4 and .pdf are registered (SPLITTERS below) - any other extension
# prints a clear "unsupported file type" message and exits non-zero.
# Adding a new type later means adding one entry to SPLITTERS, not
# reworking main().
#
# .pdf is split via pypdf (issue #74), with the same "no tiny trailing
# part" idea as mp4: a remainder under 1/6 of the part size (the same
# ratio as 5 of 30 minutes) is folded into the previous part, so a
# 21-page PDF in 10-page parts becomes 10 + 11 pages, not 10 + 10 + 1.
#
# mp4 is split via ffmpeg's segment muxer with stream copy (-c copy) - no
# re-encoding, so even a very large file splits in seconds with zero
# quality loss. The trade-off, accepted: stream copy can only cut on
# keyframes, so each part is the requested length +/- a few seconds, not
# frame-exact.
#
# Cut points are computed up front from the real duration (read via
# ffprobe) and handed to the segment muxer via -segment_times, rather than
# using a fixed -segment_time and fixing up a short trailing part
# afterwards - see plan_parts() for the "no tiny trailing part" rule: a
# remainder under MIN_PART_MINUTES is folded into the previous part
# instead of becoming its own file.

import argparse
import subprocess
import sys
from pathlib import Path

from core.configuration.settings import read, setting
from core.configuration.user_conf import load_config
from core.policy import ensure_allowed
from core.programs import require_program
from core.stats import record_usage

DEFAULT_MINUTES = setting("splitfiles.minutes").default
MIN_PART_MINUTES = 5
DEFAULT_PDF_PAGES = setting("splitfiles.pdf_pages_per_part").default


def load_splitfiles_setting(key):
    """splitfiles.* settings are optional preferences (like
    daterename's format) - a missing key just falls back to its default instead of being
    prompted for and persisted."""
    return read(load_config(None), key)


def load_default_minutes():
    return load_splitfiles_setting("splitfiles.minutes")


def load_default_pdf_pages():
    return load_splitfiles_setting("splitfiles.pdf_pages_per_part")


def prompt_for_positive_int(question, default, unit):
    while True:
        answer = input(f"{question} [{default}]: ").strip()
        if not answer:
            return default
        try:
            value = int(answer)
        except ValueError:
            value = 0
        if value > 0:
            return value
        print(f"Enter a positive whole number of {unit}.")


def prompt_for_minutes(default_minutes):
    return prompt_for_positive_int("Part length in minutes", default_minutes, "minutes")


def prompt_for_pdf_pages(default_pages):
    return prompt_for_positive_int("Pages per part", default_pages, "pages")


def format_duration(seconds):
    """Round to the nearest whole minute, half up - plain round() uses
    banker's rounding, which would display a real 2:30 file as "2m"
    instead of "3m" (found for real while manually verifying against an
    actual video)."""
    whole_minutes, leftover_seconds = divmod(seconds, 60)
    total_minutes = int(whole_minutes) + (1 if leftover_seconds >= 30 else 0)
    hours, minutes = divmod(total_minutes, 60)
    if hours:
        return f"{hours}h {minutes:02d}m"
    return f"{minutes}m"


def get_duration_seconds(path):
    result = subprocess.run(
        [
            require_program("ffprobe", "winget install Gyan.FFmpeg"),
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return float(result.stdout.strip())


def plan_parts(duration_seconds, minutes):
    """The length (in seconds) of every part, in order - or [] if the file
    is already short enough that nothing needs splitting. Every part but
    the last is exactly `minutes` long; a remainder under MIN_PART_MINUTES
    is folded into the last part instead of becoming its own tiny file
    (see the module docstring)."""
    return plan_sizes(duration_seconds, minutes * 60, MIN_PART_MINUTES * 60)


def plan_sizes(total, length, min_part):
    """Shared by plan_parts() (seconds) and plan_pdf_parts() (pages): the
    size of every part, in order, or [] if `total` doesn't need
    splitting. Every part but the last is `length`; a remainder under
    `min_part` is folded into the last part."""
    full_parts = int(total // length)
    if full_parts == 0:
        return []

    remainder = total - full_parts * length
    if remainder >= min_part:
        parts = [length] * full_parts + [remainder]
    else:
        parts = [length] * (full_parts - 1) + [length + remainder]

    return parts if len(parts) > 1 else []


def run_ffmpeg_segment(path, cut_points, output_pattern):
    subprocess.run(
        [
            require_program("ffmpeg", "winget install Gyan.FFmpeg"),
            "-y",
            "-i",
            str(path),
            "-map",
            "0",
            "-c",
            "copy",
            "-f",
            "segment",
            "-segment_times",
            ",".join(str(round(cut_point)) for cut_point in cut_points),
            "-reset_timestamps",
            "1",
            "-segment_start_number",
            "1",
            str(output_pattern),
        ],
        check=True,
    )


def split_mp4(path, minutes):
    duration = get_duration_seconds(path)
    parts = plan_parts(duration, minutes)

    if not parts:
        print(f"{path.name} - {format_duration(duration)} - nothing to split.")
        return

    cut_points = [sum(parts[:i]) for i in range(1, len(parts))]
    print(
        f"{path.name} - {format_duration(duration)} -> {len(parts)} parts of {minutes} min "
        f"(last part {format_duration(parts[-1])})"
    )

    output_dir = path.parent / f"{path.stem} - parts"
    output_dir.mkdir(exist_ok=True)
    # ffmpeg interprets percent signs in the entire path, including the folder.
    prefix = str(output_dir / f"{path.stem} - part").replace("%", "%%")
    output_pattern = Path(f"{prefix} %02d{path.suffix}")
    run_ffmpeg_segment(path, cut_points, output_pattern)
    print(f"Wrote {len(parts)} parts into {output_dir}")


def plan_pdf_parts(page_count, pages_per_part):
    """Page count of every part, or [] if nothing needs splitting - a
    remainder under 1/6 of a part is folded into the previous one (see the
    module docstring)."""
    return plan_sizes(page_count, pages_per_part, pages_per_part / 6)


def read_pdf(path):
    """Open `path` with pypdf, or exit with a message if it is
    password-protected or not a readable PDF."""
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(str(path))
        if reader.is_encrypted and not reader.decrypt(""):
            print(f"{path.name} is password-protected - cannot split it.")
            sys.exit(1)
        return reader
    except PdfReadError as error:
        print(f"{path.name} is not a readable PDF ({error}).")
        sys.exit(1)


def split_pdf(path, pages_per_part):
    from pypdf import PdfWriter

    reader = read_pdf(path)
    page_count = len(reader.pages)
    parts = plan_pdf_parts(page_count, pages_per_part)

    if not parts:
        print(f"{path.name} - {page_count} pages - nothing to split.")
        return

    print(
        f"{path.name} - {page_count} pages -> {len(parts)} parts of {pages_per_part} pages "
        f"(last part {parts[-1]} pages)"
    )

    output_dir = path.parent / f"{path.stem} - parts"
    output_dir.mkdir(exist_ok=True)
    start = 0
    for number, size in enumerate(parts, start=1):
        writer = PdfWriter()
        for page in reader.pages[start : start + size]:
            writer.add_page(page)
        with open(output_dir / f"{path.stem} - part {number:02d}{path.suffix}", "wb") as out:
            writer.write(out)
        start += size
    print(f"Wrote {len(parts)} parts into {output_dir}")


class Splitter:
    """How one file type is split: the CLI option that sets the part size,
    and how to prompt for it when the option is not given."""

    def __init__(self, split, option, prompt, load_default):
        self.split = split
        self.option = option
        self.prompt = prompt
        self.load_default = load_default


# Functions are looked up at call time (not bound here), so tests can
# monkeypatch them at module level.
SPLITTERS = {
    ".mp4": Splitter(
        lambda path, size: split_mp4(path, size),
        "minutes",
        lambda default: prompt_for_minutes(default),
        lambda: load_default_minutes(),
    ),
    ".pdf": Splitter(
        lambda path, size: split_pdf(path, size),
        "pages",
        lambda default: prompt_for_pdf_pages(default),
        lambda: load_default_pdf_pages(),
    ),
}


def main(argv=None):
    ensure_allowed("splitfiles")
    record_usage("splitfiles")
    parser = argparse.ArgumentParser(description="Split a large file into shorter parts, dispatching on file type")
    parser.add_argument("path", nargs="+", help="the file to split")
    parser.add_argument("-m", "--minutes", type=int, help="video: part length in minutes - skips the prompt")
    parser.add_argument("-p", "--pages", type=int, help="PDF: pages per part - skips the prompt")
    args = parser.parse_args(argv)
    path = Path(" ".join(args.path))

    if not path.is_file():
        print(f"'{path}' is not a file.")
        sys.exit(1)

    splitter = SPLITTERS.get(path.suffix.lower())
    if splitter is None:
        supported = ", ".join(sorted(SPLITTERS))
        print(f"Unsupported file type '{path.suffix}' - splitfiles supports: {supported}")
        sys.exit(1)

    for option in ("minutes", "pages"):
        if option != splitter.option and getattr(args, option) is not None:
            print(f"--{option} does not apply to {path.suffix.lower()} files - use --{splitter.option}.")
            sys.exit(1)

    size = getattr(args, splitter.option)
    if size is not None and size <= 0:
        print(f"{splitter.option.capitalize()} must be a positive whole number.")
        sys.exit(1)

    if size is None:
        size = splitter.prompt(splitter.load_default())
    splitter.split(path, size)


if __name__ == "__main__":
    main()
