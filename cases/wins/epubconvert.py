#! python3
# epubconvert - convert an EPUB book to PDF and Markdown with calibre, next to
# the book: book.epub -> book.pdf and book.md (issue #143).
#
# epubconvert <book.epub> [...]     both files
# epubconvert --pdf <book.epub>     only the PDF
# epubconvert --md <book.epub>      only the Markdown
#
# The conversion is calibre's ebook-convert (installed by the new-computer
# setup: winget install calibre.calibre). The PDF is A4, with calibre's
# default font size, its chapters as bookmarks. The Markdown is text only,
# without images. An existing file is never overwritten: the new one gets
# "(1)", "(2)", ... The book is never touched.

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from core.files import unique_path
from core.policy import ensure_allowed
from core.stats import record_usage

CALIBRE_PATH = Path(r"C:\Program Files\Calibre2\ebook-convert.exe")  # where the calibre installer puts it
EXECUTABLE = "ebook-convert.exe" if sys.platform == "win32" else "ebook-convert"
PDF_OPTIONS = ["--paper-size", "a4"]
MARKDOWN_OPTIONS = ["--txt-output-formatting", "markdown", "--txt-output-encoding", "utf-8", "--newline", "unix"]
SHOWN_ERROR_LINES = 5


class ConversionError(Exception):
    """A conversion failed - the message says why, ready to show."""


def find_ebook_convert():
    """calibre's ebook-convert: its install folder first, then the PATH
    folders. Unlike shutil.which on Windows, the current folder is never
    searched - it is the book's folder when started from Explorer - and only
    the program itself counts, never a .bat or .cmd with the same name."""
    if CALIBRE_PATH.is_file():
        return str(CALIBRE_PATH)
    current = Path.cwd().resolve()
    for entry in os.environ.get("PATH", "").split(os.pathsep):
        folder = Path(entry.strip().strip('"'))
        if not entry.strip() or not folder.is_absolute() or folder.resolve() == current:
            continue
        candidate = folder / EXECUTABLE
        if candidate.is_file():
            return str(candidate)
    raise ConversionError("calibre's ebook-convert was not found - install calibre: winget install calibre.calibre")


def error_message(output):
    """The end of calibre's output - its last lines say what went wrong."""
    if "DRM" in output:
        return "the book is protected by DRM, which calibre can't convert."
    lines = [line for line in output.splitlines() if line.strip()]
    return "\n".join(lines[-SHOWN_ERROR_LINES:]) or "calibre stopped without saying why."


def convert(book, extension):
    """Convert `book` to a new file next to it: ".pdf" or ".md". calibre
    writes into a temporary folder first, so a file already next to the
    book is never overwritten. Returns the new file's path."""
    calibre_extension, options = (".pdf", PDF_OPTIONS) if extension == ".pdf" else (".txt", MARKDOWN_OPTIONS)
    with tempfile.TemporaryDirectory() as folder:
        output = Path(folder) / f"book{calibre_extension}"
        program = find_ebook_convert()
        try:
            result = subprocess.run(
                [program, str(book), str(output), *options],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
        except OSError as error:
            raise ConversionError(f"could not start calibre: {error}") from error
        if result.returncode != 0 or not output.is_file():
            raise ConversionError(error_message((result.stdout or "") + "\n" + (result.stderr or "")))
        target = unique_path(book.with_suffix(extension))
        try:
            shutil.move(output, target)
        except OSError as error:
            raise ConversionError(f"could not save {target.name}: {error}") from error
    return target


def main(argv=None):
    ensure_allowed("epubconvert")
    record_usage("epubconvert")
    parser = argparse.ArgumentParser(description="Convert an EPUB book to PDF and Markdown (with calibre)")
    parser.add_argument("books", nargs="+", type=Path, help="one or more .epub files")
    only = parser.add_mutually_exclusive_group()
    only.add_argument("--pdf", action="store_true", help="make only the PDF")
    only.add_argument("--md", action="store_true", help="make only the Markdown")
    args = parser.parse_args(argv)
    extensions = [".pdf"] if args.pdf else [".md"] if args.md else [".pdf", ".md"]

    failed = False
    for book in args.books:
        if not book.is_file() or book.suffix.lower() != ".epub":
            print(f"'{book}' is not an .epub file.")
            failed = True
            continue
        for extension in extensions:
            print(f"{book.name}: converting to {extension[1:].upper()} ...", flush=True)
            try:
                target = convert(book, extension)
            except ConversionError as error:
                print(f"{book.name}: not converted to {extension[1:].upper()} - {error}")
                failed = True
                continue
            print(f"{book.name}: saved {target.name}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
