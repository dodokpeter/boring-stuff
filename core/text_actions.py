# Text actions (issue #121): the commands that take text and give text
# (or, for a QR code, an image - issue #178) back, registered once so a GUI can run them on any text in-process - the
# Text actions palette lists them - while each command's own CLI entry
# point keeps reading and writing the clipboard as before.
#
# A new text transform gets an entry in all_actions() from the start.

from dataclasses import dataclass, field


class TextActionError(Exception):
    """The text can't be transformed - the message says why, ready to show."""


@dataclass(frozen=True)
class Result:
    text: str  # "" when the result is an image
    notes: tuple = field(default_factory=tuple)  # what was repaired on the way, if anything
    warnings: tuple = field(default_factory=tuple)  # worth a look, nothing changed (a repeated JSON key)
    image: object = None  # a Pillow image instead of text (a QR code): it goes to the clipboard as an image


@dataclass(frozen=True)
class TextAction:
    name: str  # unique id, e.g. "json-minify"
    title: str  # shown in the palette
    command: str  # the boring command it belongs to: policy and usage go by it
    run: object  # text -> Result; raises TextActionError


def all_actions():
    """Every text action, in the order the palette lists them. The command
    modules are imported here, not at the top: they import this module."""
    from cases.devs import base64_clip, json_pretty, qr_clip

    def pretty(text):
        return Result(*json_pretty.format_json(text))

    def minify(text):
        return Result(*json_pretty.format_json(text, minify=True))

    return [
        TextAction("b64d", "Decode base64", "b64d", lambda text: Result(base64_clip.decode(text))),
        TextAction("b64e", "Encode base64", "b64e", lambda text: Result(base64_clip.encode(text))),
        TextAction("qr", "QR code from text", "qr", lambda text: Result("", image=qr_clip.make_qr(text))),
        TextAction("json-pretty", "Pretty-print JSON", "json-pretty", pretty),
        TextAction("json-minify", "Minify JSON", "json-pretty", minify),
    ]


def available_actions():
    """The text actions whose command isn't switched off on this device."""
    from core.policy import disabled_commands

    disabled = disabled_commands()
    return [action for action in all_actions() if action.command not in disabled]
