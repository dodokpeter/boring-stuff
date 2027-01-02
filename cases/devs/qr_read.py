#! python3
# qrd - read the QR code in an image in the clipboard (a screenshot, a
# picture copied from a browser, Teams or a PDF) and copy its text to the
# clipboard (issue #179). The reverse of `qr`.
#
# qrd    the clipboard image -> the QR code's text in the clipboard
#
# Copied image files (Explorer, Ctrl+C) work too: the first image is read.
# Several QR codes in one image are all read, top to bottom and left to
# right, one per line. A decoded link is only copied, never opened.
#
# The clipboard gets the text exactly as decoded. The printout shows control
# characters and bidi controls as escapes (\r, \x1b, \u202e), so a code can't
# make the console show another text than the one that was copied.

import sys
import unicodedata

import pyperclip
import zxingcpp
from PIL import Image, ImageGrab, UnidentifiedImageError

from core.policy import ensure_allowed
from core.stats import record_usage

NO_IMAGE = "Clipboard holds no image."
NO_CODE = (
    "No QR code found in the image. Crop closer to the code, or copy a bigger, sharper picture of it, and try again."
)
ESCAPED_NOTE = "(contains control characters, shown escaped)"
BIDI_CONTROLS = frozenset("\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")


class QrReadError(Exception):
    """The image can't be read as QR codes with text - the message says why."""


def reading_order(results):
    """`results` top to bottom, then left to right: codes whose middles are
    within half a code's height of each other count as one row."""
    placed = []
    for result in results:
        corners = [result.position.top_left, result.position.top_right]
        corners += [result.position.bottom_right, result.position.bottom_left]
        xs, ys = [point.x for point in corners], [point.y for point in corners]
        placed.append(((min(ys) + max(ys)) / 2, (min(xs) + max(xs)) / 2, max(ys) - min(ys), result))
    placed.sort(key=lambda item: item[0])
    rows = []
    for item in placed:
        if rows and abs(item[0] - rows[-1][0][0]) <= max(item[2], rows[-1][0][2]) / 2:
            rows[-1].append(item)
        else:
            rows.append([item])
    return [item[3] for row in rows for item in sorted(row, key=lambda item: item[1])]


def text_of(result, number):
    """The text of one decoded code. Raises QrReadError for binary data
    that isn't UTF-8 text."""
    if result.content_type == zxingcpp.ContentType.Binary:
        try:
            return bytes(result.bytes).decode("utf-8")
        except UnicodeDecodeError:
            which = f"QR code {number}" if number else "The QR code"
            raise QrReadError(f"{which} holds binary data, not text - nothing was copied.") from None
    return result.text


def decode_image(image):
    """[text of each QR code in `image`], in reading order. Raises
    QrReadError when there is none, or one holds data that isn't text."""
    results = [
        result
        for result in zxingcpp.read_barcodes(image.convert("RGB"), formats=zxingcpp.BarcodeFormat.QRCode)
        if result.valid
    ]
    if not results:
        raise QrReadError(NO_CODE)
    ordered = reading_order(results)
    return [text_of(result, number if len(ordered) > 1 else None) for number, result in enumerate(ordered, 1)]


def clipboard_image(grab=None):
    """The image in the clipboard, or the first copied file that is an
    image; None when there is neither."""
    content = (grab or ImageGrab.grabclipboard)()
    if isinstance(content, Image.Image):
        return content
    if isinstance(content, list):
        for path in content:
            try:
                with Image.open(path) as image:
                    image.load()
                    return image.copy()
            except (OSError, UnidentifiedImageError, ValueError):
                continue  # not an image (UnidentifiedImageError is an OSError), or unreadable
    return None


def printable(text):
    """(`text` safe to print, whether anything in it was escaped). A line
    break (LF or CRLF) stays one, so a vCard is readable: it only moves on to
    a new line, it can't overwrite text. A CR on its own can, so it's escaped."""
    plain = text.replace("\r\n", "\n")
    shown = "".join(
        char.encode("unicode_escape").decode("ascii")
        if char != "\n" and (unicodedata.category(char) == "Cc" or char in BIDI_CONTROLS)
        else char
        for char in plain
    )
    return shown, shown != plain


def main():
    ensure_allowed("qrd")
    record_usage("qrd")
    try:
        image = clipboard_image()
    except OSError as error:  # the clipboard couldn't be read
        print(f"Could not read the clipboard: {error}")
        sys.exit(1)
    if image is None:
        print(NO_IMAGE)
        sys.exit(1)

    try:
        texts = decode_image(image)
    except QrReadError as error:
        print(error)
        sys.exit(1)

    pyperclip.copy("\n".join(texts))
    shown = [printable(text) for text in texts]
    if len(shown) == 1:
        print("QR code decoded and copied to clipboard:")
        print(shown[0][0])
    else:
        print(f"{len(shown)} QR codes decoded and copied to clipboard, one per line:")
        for number, (text, _escaped) in enumerate(shown, 1):
            label = f"{number}. "
            # further lines are indented, so they can't pass for another code
            print(label + text.replace("\n", "\n" + " " * len(label)))
    if any(escaped for _text, escaped in shown):
        print(ESCAPED_NOTE)


if __name__ == "__main__":
    main()
