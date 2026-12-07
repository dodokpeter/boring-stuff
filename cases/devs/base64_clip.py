#! python3
# b64d / b64e - base64 decode/encode the clipboard's text and write the
# result straight back to the clipboard. No files, no arguments.
#
# b64d   decode clipboard text from base64
# b64e   encode clipboard text into base64

import base64
import binascii
import sys

import pyperclip

from core.policy import ensure_allowed
from core.stats import record_usage
from core.text_actions import TextActionError

INVALID_BASE64 = "Clipboard content is not valid base64: {}"
NOT_UTF8 = "Decoded successfully, but the result isn't valid UTF-8 text - can't place it on the clipboard."


def decode(text):
    """Base64 `text` (line breaks and spaces are ignored) decoded to text.
    Raises TextActionError if it isn't base64 or the result isn't UTF-8."""
    condensed = "".join(text.split())
    try:
        decoded_bytes = base64.b64decode(condensed, validate=True)
    except binascii.Error as e:
        raise TextActionError(INVALID_BASE64.format(e)) from e
    try:
        return decoded_bytes.decode("utf-8")
    except UnicodeDecodeError as e:
        raise TextActionError(NOT_UTF8) from e


def encode(text):
    return base64.b64encode(text.encode("utf-8")).decode("ascii")


def main_decode():
    ensure_allowed("b64d")
    record_usage("b64d")
    text = pyperclip.paste()
    if not text:
        print("Clipboard is empty or contains no text.")
        sys.exit(1)

    try:
        decoded_text = decode(text)
    except TextActionError as e:
        print(e)
        sys.exit(1)

    pyperclip.copy(decoded_text)
    print("Decoded and copied to clipboard:")
    print(decoded_text)


def main_encode():
    ensure_allowed("b64e")
    record_usage("b64e")
    text = pyperclip.paste()
    if not text:
        print("Clipboard is empty or contains no text.")
        sys.exit(1)

    encoded_text = encode(text)

    pyperclip.copy(encoded_text)
    print("Encoded and copied to clipboard:")
    print(encoded_text)
