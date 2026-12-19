#! python3
# json-pretty - pretty-print (or minify) the clipboard's JSON text, in
# place - result goes straight back onto the clipboard.
#
# json-pretty            pretty-print (2-space indent)
# json-pretty --minify   minify (no whitespace)
# json-pretty --strict   no automatic repairs (see below)
#
# Text that isn't valid JSON is first repaired where the mistake is a
# well-known one (Jira/Confluence markup, trailing commas, comments, single
# quotes, ... - see cases/devs/json_repair.py, issue #95). A repair is never
# silent: the console says REPAIRED: and lists what was changed.
#
# Text that isn't valid JSON is reported with an upper-case "ERROR:", the
# line and column with a ^ marker, and a plain-language hint for common
# causes (Jira markup, single quotes, trailing commas, ...) - the clipboard
# is left unchanged - also when the repairs didn't help. See issue #93.
#
# Nothing in the data is changed on the way (issue #149): numbers are kept
# exactly as written (1e400 or 12345678901234567.89 stay as they are; NaN
# and Infinity aren't JSON and are reported), a key repeated in one object
# is kept twice and a NOTE: says so, and text like "Žilina" stays as it is.

import argparse
import json
import re
import sys
import uuid

import pyperclip

from cases.devs.json_repair import repair
from core.policy import ensure_allowed
from core.stats import record_usage
from core.text_actions import TextActionError

# Characters of the offending line shown on each side of the error position.
CONTEXT_CHARS = 40

# (pattern, hint) - checked against the whole clipboard text; every match
# is listed. The patterns are heuristics: they say what the text looks like,
# not that it's certainly the cause.
HINTS = [
    (
        re.compile(r"^\s*\{\{.*\}\}\s*$|\\[{}\[\]]", re.DOTALL),
        "It looks like Jira/Confluence markup: text wrapped in {{ ... }}, or escaped "
        "brackets like \\{ - copy the JSON without the formatting, or remove the markup.",
    ),
    (
        re.compile(r"'[^'\n]*'\s*:|:\s*'[^'\n]*'"),
        "Single quotes ('...') are used for keys or strings - JSON needs double quotes (\"...\").",
    ),
    (
        re.compile(r",\s*[}\]]"),
        "There is a trailing comma before } or ] - JSON doesn't allow a comma after the last item.",
    ),
    (
        re.compile(r"(^|[\s,{\[])//|/\*"),
        "There are comments (// or /* */) - JSON doesn't allow comments.",
    ),
    (
        re.compile(r"[{,]\s*[A-Za-z_$][\w$]*\s*:"),
        'A key is not in quotes - in JSON every key must be in double quotes ("key": ...).',
    ),
    (
        re.compile(r"[:\[,]\s*(True|False|None)\s*[,}\]]"),
        "True / False / None are Python values - JSON uses true / false / null.",
    ),
]

JSON_START = re.compile(r'\s*[\[{"\-0-9tfn]')


def location(text, error):
    """The error's line, shortened around the position, and a ^ under it."""
    lines = text.splitlines() or [""]
    line = lines[min(error.lineno, len(lines)) - 1]
    column = error.colno - 1
    start = max(0, column - CONTEXT_CHARS)
    end = column + CONTEXT_CHARS
    shown = line[start:end]
    prefix = "..." if start > 0 else ""
    suffix = "..." if end < len(line) else ""
    return f"  {prefix}{shown}{suffix}\n  {' ' * (len(prefix) + column - start)}^"


def hints(text, error):
    found = [hint for pattern, hint in HINTS if pattern.search(text)]
    if error.msg == "Extra data":
        found.append(
            "There is more text after the first complete JSON value - several JSON values, "
            "or extra text after the JSON."
        )
    if not JSON_START.match(text):
        found.append("The text doesn't start like JSON - is there something before the { or [ ?")
    return found


def explain(text, error):
    """The message for text that json.loads() rejected with `error`."""
    lines = [
        "ERROR: The clipboard does not contain valid JSON - nothing was changed.",
        "",
        f"Line {error.lineno}, column {error.colno}: {error.msg}",
        location(text, error),
    ]
    found = hints(text, error)
    if found:
        lines.append("")
        lines.append("Likely cause:" if len(found) == 1 else "Likely causes:")
        lines.extend(f"  - {hint}" for hint in found)
    return "\n".join(lines)


class Pairs(dict):
    """A JSON object with its keys in order, a repeated key included: the
    encoder writes what items() returns, so nothing is dropped."""

    def __init__(self, pairs):
        super().__init__(pairs)
        self.pairs = pairs

    def items(self):
        return self.pairs


LONE_SURROGATE = re.compile(r"[\ud800-\udfff]")


def escape_surrogates(text):
    """A lone surrogate (JSON cut inside an emoji: "\\ud83d") written back as
    the \\uXXXX escape it was: it can't be printed or used as text."""
    return LONE_SURROGATE.sub(lambda match: f"\\u{ord(match.group()):04x}", text)


class NotJsonValue(Exception):
    """NaN or Infinity: Python reads them, JSON has no such values."""


class Loader:
    """json.loads() that changes nothing: a number with a fraction or an
    exponent is kept as its own text (a float would round it, or turn 1e400
    into Infinity), NaN and Infinity are refused - they aren't JSON - and a
    repeated key is kept and remembered."""

    def __init__(self):
        self.marker = f"number-{uuid.uuid4().hex}-"  # stands in for a number until it's written back
        self.numbers = []
        self.repeated = []

    def number(self, text):
        self.numbers.append(text)
        return f"{self.marker}{len(self.numbers) - 1}"

    def constant(self, name):
        raise NotJsonValue(f"{name} is not a JSON value - JSON has no NaN or Infinity.")

    def pairs(self, pairs):
        seen = set()
        for key, _value in pairs:
            if key in seen and key not in self.repeated:
                self.repeated.append(key)
            seen.add(key)
        return Pairs(pairs)

    def load(self, text):
        return json.loads(text, parse_float=self.number, parse_constant=self.constant, object_pairs_hook=self.pairs)

    def dump(self, data, minify):
        options = {"separators": (",", ":")} if minify else {"indent": 2}
        text = escape_surrogates(json.dumps(data, ensure_ascii=False, allow_nan=False, **options))
        return re.sub(rf'"{self.marker}(\d+)"', lambda match: self.numbers[int(match.group(1))], text)

    def warnings(self):
        return tuple(
            f'the key "{escape_surrogates(key)}" is used more than once in one object - every one is kept'
            for key in self.repeated
        )


def constant_error(error):
    """The message for NaN or Infinity in the text."""
    return "\n".join(["ERROR: The clipboard does not contain valid JSON - nothing was changed.", "", str(error)])


def format_json(text, minify=False, strict=False):
    """(formatted JSON, repair notes, warnings) for `text`: pretty-printed
    with a 2-space indent, or minified, with nothing in the data changed.
    Well-known mistakes are repaired first unless `strict` - the notes list
    them; the warnings say what is worth a look (a repeated key). Raises
    TextActionError with the explain() message if the text isn't
    (repairable) JSON."""
    notes = ()
    loader = Loader()
    try:
        try:
            data = loader.load(text)
        except json.JSONDecodeError as e:
            repaired = None if strict else repair(text)
            if repaired is None:
                raise TextActionError(explain(text, e)) from e
            loader = Loader()
            data = loader.load(repaired.text)
            notes = tuple(repaired.notes)
    except NotJsonValue as e:
        raise TextActionError(constant_error(e)) from e
    return loader.dump(data, minify), notes, loader.warnings()


def main(argv=None):
    ensure_allowed("json-pretty")
    record_usage("json-pretty")
    parser = argparse.ArgumentParser(description="Pretty-print or minify the clipboard's JSON text")
    parser.add_argument("-m", "--minify", action="store_true", help="minify instead of pretty-printing")
    parser.add_argument(
        "--strict", action="store_true", help="don't repair well-known mistakes (Jira markup, trailing commas, ...)"
    )
    args = parser.parse_args(argv)

    text = pyperclip.paste()
    if not text or not text.strip():
        print("ERROR: The clipboard is empty or contains no text - nothing was changed.")
        sys.exit(1)

    try:
        formatted, notes, warnings = format_json(text, minify=args.minify, strict=args.strict)
    except TextActionError as e:
        print(e)
        sys.exit(1)
    if notes:
        print("REPAIRED: the clipboard was not valid JSON - fixed before formatting:")
        for note in notes:
            print(f"  - {note}")
        print()
    for warning in warnings:
        print(f"NOTE: {warning}")
    if warnings:
        print()

    pyperclip.copy(formatted)
    action = "Minified" if args.minify else "Pretty-printed"
    print(f"{action} and copied to clipboard:")
    print(formatted)


if __name__ == "__main__":
    main()
