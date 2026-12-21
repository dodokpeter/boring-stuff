#! python3
# qr - turn the clipboard's text into a QR code and put the QR image back
# in the clipboard, ready to paste into Outlook, Word, Teams or an image
# editor (issue #178). Also in the Text actions palette as "QR code from text".
#
# qr     the clipboard text (a URL, a Wi-Fi string, any text) -> QR image
#
# The image is black on white with the standard 4-module quiet zone, 10 px
# per module, error correction M (or higher when it fits in the same size).
# Nothing is written to disk. After it, the clipboard holds an image, not
# text - so Text actions shows no actions until text is copied again.

import io
import sys
import time

import pyperclip
import segno
from PIL import Image

from core.policy import ensure_allowed
from core.stats import record_usage
from core.text_actions import TextActionError

SCALE = 10  # pixels per module: sharp when pasted into a document
QUIET_ZONE = 4  # modules of white around the code, as the standard asks
ERROR_LEVEL = "m"
MAX_BYTES = 2331  # what the largest QR code holds as bytes at level M
CLIPBOARD_ATTEMPTS = 10  # another program may hold the clipboard for a moment
CLIPBOARD_WAIT = 0.1


def make_qr(text):
    """A Pillow image (RGB) of the QR code of `text`. Raises
    TextActionError when there is no text or it doesn't fit in a QR code."""
    if not text:
        raise TextActionError("There is no text to turn into a QR code.")
    try:
        # UTF-8 for anything beyond ASCII: phone scanners read it as UTF-8
        # (segno would pick ISO-8859-1 for "é", which some misread)
        code = segno.make(text, error=ERROR_LEVEL, micro=False, encoding="utf-8")
    except segno.DataOverflowError:
        size = len(text.encode("utf-8"))
        raise TextActionError(
            f"The text is too long for a QR code: {len(text):,} characters ({size:,} bytes). "
            f"A QR code holds at most about {MAX_BYTES:,} bytes of text (error correction M)."
        ) from None
    buffer = io.BytesIO()
    code.save(buffer, kind="png", scale=SCALE, border=QUIET_ZONE, dark="black", light="white")
    buffer.seek(0)
    with Image.open(buffer) as image:
        return image.convert("RGB")


def dib_bytes(image):
    """The image as CF_DIB clipboard data: a BMP file without its 14-byte
    file header."""
    buffer = io.BytesIO()
    image.convert("RGB").save(buffer, "BMP")
    return buffer.getvalue()[14:]


def copy_image(image, attempts=CLIPBOARD_ATTEMPTS, wait=CLIPBOARD_WAIT, sleep=time.sleep):
    """Put `image` in the Windows clipboard (CF_DIB), replacing what is
    there. Raises OSError when the clipboard stays busy or can't take the
    image (the clipboard may then be empty)."""
    import pywintypes
    import win32clipboard

    data = dib_bytes(image)
    for attempt in range(attempts):
        try:
            win32clipboard.OpenClipboard()
        except pywintypes.error as error:
            if attempt == attempts - 1:
                raise OSError(f"The clipboard is in use by another program: {error.strerror}") from None
            sleep(wait)
            continue
        try:
            win32clipboard.EmptyClipboard()
            win32clipboard.SetClipboardData(win32clipboard.CF_DIB, data)
            return
        except pywintypes.error as error:  # not an OSError: say it the way the callers show errors
            raise OSError(f"Could not put the QR code in the clipboard: {error.strerror}") from error
        finally:
            win32clipboard.CloseClipboard()


def main():
    ensure_allowed("qr")
    record_usage("qr")
    text = pyperclip.paste()
    if not text:
        print("Clipboard is empty or contains no text.")
        sys.exit(1)

    try:
        image = make_qr(text)
        copy_image(image)
    except (TextActionError, OSError) as error:
        print(error)
        sys.exit(1)

    print(f"QR code of {len(text):,} characters copied to clipboard.")


if __name__ == "__main__":
    main()
