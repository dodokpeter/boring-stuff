#! python3
# joinfiles - join every file of one supported type in a folder into one,
# in filename order.
#
# joinfiles <folder>
#
# Dispatches on file type (JOINERS below):
#   .m4a -> joined.m4a, via ffmpeg's concat demuxer with stream copy (no
#           re-encoding). That's fast and lossless but requires all inputs
#           to share a compatible codec/sample rate/channel layout; if they
#           don't, ffmpeg's own error is what you see - there's no
#           automatic re-encoding fallback. See issue #64 for other choices
#           considered and explicitly deferred.
#   .pdf -> joined.pdf, via pypdf (pure Python, no external binary) - all
#           pages of every PDF, in order. See issue #74.
#
# A folder holding files of more than one supported type is refused with a
# message rather than guessing which ones were meant.

import argparse
import subprocess
import tempfile
from pathlib import Path

from core.policy import ensure_allowed
from core.programs import require_program
from core.stats import record_usage

# ffmpeg on system path - see mp4to3.py for setup notes.

OUTPUT_STEM = "joined"


def output_name(extension):
    return f"{OUTPUT_STEM}{extension}"


def find_input_files(folder, extension=".m4a"):
    """Every `extension` file directly in `folder`, alphabetical by
    filename, excluding a previous run's own output - so re-running
    joinfiles on the same folder doesn't fold last run's joined file back
    into the next one."""
    return sorted(
        (
            f
            for f in folder.iterdir()
            if f.is_file() and f.suffix.lower() == extension and f.name.lower() != output_name(extension)
        ),
        key=lambda f: f.name,
    )


def escape_concat_path(path):
    """Escape a path for ffmpeg's concat-list single-quoted format."""
    return str(path.resolve()).replace("'", "'\\''")


def write_concat_list(files, list_path):
    lines = [f"file '{escape_concat_path(f)}'" for f in files]
    list_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def join_files(files, output_path):
    """Concatenate `files` into `output_path` via ffmpeg's concat demuxer
    with stream copy (-c copy)."""
    with tempfile.NamedTemporaryFile(mode="w", suffix=".txt", delete=False) as tmp:
        list_path = Path(tmp.name)
    try:
        write_concat_list(files, list_path)
        subprocess.run(
            [
                require_program("ffmpeg", "winget install Gyan.FFmpeg"),
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(list_path),
                "-c",
                "copy",
                "-y",
                str(output_path),
            ],
            check=True,
        )
    finally:
        list_path.unlink(missing_ok=True)


def join_pdfs(files, output_path):
    """Append every page of every PDF in `files`, in order, into
    `output_path`."""
    from pypdf import PdfWriter

    writer = PdfWriter()
    for f in files:
        writer.append(str(f))
    with open(output_path, "wb") as out:
        writer.write(out)
    writer.close()


# Looked up at call time (not bound here), so tests can monkeypatch the
# module-level join functions.
JOINERS = {
    ".m4a": lambda files, output_path: join_files(files, output_path),
    ".pdf": lambda files, output_path: join_pdfs(files, output_path),
}


def main(argv=None):
    ensure_allowed("joinfiles")
    record_usage("joinfiles")
    supported = ", ".join(sorted(JOINERS))
    parser = argparse.ArgumentParser(description=f"Join every file of one type ({supported}) in a folder into one")
    parser.add_argument("path", nargs="+", help=f"a folder containing {supported} files")
    args = parser.parse_args(argv)
    folder = Path(" ".join(args.path))

    if not folder.is_dir():
        print(f"'{folder}' is not a folder.")
        return

    files_by_type = {ext: find_input_files(folder, ext) for ext in JOINERS}
    present = [ext for ext, files in files_by_type.items() if files]

    if len(present) > 1:
        print(
            f"'{folder}' contains more than one supported file type ({', '.join(present)}) - "
            "move the files to join into a folder of their own."
        )
        return

    extension = present[0] if present else None
    files = files_by_type[extension] if extension else []
    if len(files) < 2:
        print(f"Found {len(files)} {extension or supported} file(s) in '{folder}' - need at least 2 to join.")
        return

    output_path = folder / output_name(extension)
    for f in files:
        print(f.name)
    JOINERS[extension](files, output_path)
    print(f"Joined {len(files)} files into {output_path}")


if __name__ == "__main__":
    main()
